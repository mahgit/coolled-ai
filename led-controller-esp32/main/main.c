#include <inttypes.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "aws_iot_config.h"
#include "coolled_ble.h"
#include "coolled_mqtt.h"
#include "esp_event.h"
#include "esp_log.h"
#include "esp_netif.h"
#include "esp_wifi.h"
#include "mqtt_client.h"
#include "nvs_flash.h"
#include "sdkconfig.h"

#ifdef AWS_IOT_USE_CERT_BUNDLE
#ifndef CONFIG_MBEDTLS_CERTIFICATE_BUNDLE
#error "Enable the ESP-IDF certificate bundle or configure an AWS IoT root CA path"
#endif
#include "esp_crt_bundle.h"
#endif

#include "freertos/FreeRTOS.h"
#include "freertos/event_groups.h"
#include "freertos/queue.h"
#include "freertos/task.h"

extern const uint8_t aws_iot_client_certificate_start[]
    asm("_binary_aws_iot_client_certificate_start");
extern const uint8_t aws_iot_private_key_start[]
    asm("_binary_aws_iot_private_key_start");
#ifndef AWS_IOT_USE_CERT_BUNDLE
extern const uint8_t aws_iot_root_ca_start[]
    asm("_binary_aws_iot_root_ca_start");
#endif

static const char *TAG = "led_controller";
static EventGroupHandle_t s_wifi_event_group;
static unsigned int s_wifi_retry_count;
static char s_publish_topic[160];
static char s_command_topic[160];
static char s_text_topic[160];
static char s_animation_topic[160];
static char s_control_topic[160];
static char s_mqtt_uri[192];
static QueueHandle_t s_command_queue;

static coolled_mqtt_buffer_t s_command_buffer;
static uint8_t s_received_command;

typedef struct {
    char *json;
    uint8_t command;
} queued_command_t;

static void command_worker(void *arg)
{
    (void)arg;
    queued_command_t command;
    while (xQueueReceive(s_command_queue, &command, portMAX_DELAY) == pdTRUE) {
        if (command.command == 0) {
            coolled_control_t control;
            bool valid = coolled_control_json(command.json, &control);
            free(command.json);
            if (valid && !coolled_ble_control(&control)) {
                ESP_LOGE(TAG, "CoolLED control failed");
            }
            continue;
        }
        uint8_t *payload = NULL;
        size_t length = 0;
        coolled_settings_t settings = {0};
        bool valid = command.command == 2 ?
            coolled_render_json(command.json, &payload, &length, &settings) :
            coolled_animation_json(command.json, &payload, &length, &settings);
        free(command.json);
        if (valid) {
            if (!coolled_ble_send(payload, length, command.command, &settings)) {
                ESP_LOGE(TAG, "CoolLED command 0x%02x failed", command.command);
            }
        }
        free(payload);
    }
}

static void receive_command_fragment(const esp_mqtt_event_handle_t event)
{
    if (event->current_data_offset == 0) {
        bool is_control = event->topic && event->topic_len >= 0 &&
            (size_t)event->topic_len == strlen(s_control_topic) &&
            memcmp(event->topic, s_control_topic, event->topic_len) == 0;
        bool is_animation = event->topic && event->topic_len >= 0 &&
            (size_t)event->topic_len == strlen(s_animation_topic) &&
            memcmp(event->topic, s_animation_topic, event->topic_len) == 0;
        s_received_command = is_control ? 0 : is_animation ? 4 : 2;
    }
    const char *topic = s_received_command == 0 ? s_control_topic :
        s_received_command == 4 ? s_animation_topic : s_text_topic;
    size_t max_json = s_received_command == 4 ?
        COOLLED_MAX_ANIMATION_JSON : s_received_command == 0 ?
        COOLLED_MAX_CONTROL_JSON : COOLLED_MAX_TEXT_JSON;
    coolled_mqtt_result_t result = coolled_mqtt_fragment(
        &s_command_buffer, topic, event->topic, event->topic_len,
        event->data, event->data_len, event->total_data_len,
        event->current_data_offset, max_json);
    if (result == COOLLED_MQTT_IGNORE) {
        if (event->current_data_offset == 0) {
            ESP_LOGI(TAG, "Received command (%d bytes)", event->data_len);
        }
        return;
    }
    if (result == COOLLED_MQTT_INVALID) {
        ESP_LOGE(TAG, "Invalid MQTT command fragment or insufficient memory");
        return;
    }
    if (result == COOLLED_MQTT_INCOMPLETE) {
        return;
    }
    if (s_command_queue == NULL) {
        ESP_LOGE(TAG, "CoolLED command support is unavailable");
        coolled_mqtt_reset(&s_command_buffer);
        return;
    }
    queued_command_t command = {s_command_buffer.data, s_received_command};
    s_command_buffer.data = NULL;
    coolled_mqtt_reset(&s_command_buffer);
    if (xQueueSend(s_command_queue, &command, 0) != pdTRUE) {
        ESP_LOGE(TAG, "CoolLED command queue is full");
        free(command.json);
    }
}

#define WIFI_CONNECTED_BIT BIT0
static void wifi_event_handler(void *arg, esp_event_base_t event_base,
                               int32_t event_id, void *event_data)
{
    (void)arg;

    if (event_base == WIFI_EVENT && event_id == WIFI_EVENT_STA_START) {
        ESP_ERROR_CHECK(esp_wifi_connect());
    } else if (event_base == WIFI_EVENT && event_id == WIFI_EVENT_STA_DISCONNECTED) {
        const wifi_event_sta_disconnected_t *disconnect_event = event_data;
        xEventGroupClearBits(s_wifi_event_group, WIFI_CONNECTED_BIT);
        ++s_wifi_retry_count;
        ESP_LOGW(TAG, "Wi-Fi disconnected (reason %d); reconnect attempt %u",
                 disconnect_event->reason, s_wifi_retry_count);
        ESP_ERROR_CHECK(esp_wifi_connect());
    } else if (event_base == IP_EVENT && event_id == IP_EVENT_STA_GOT_IP) {
        s_wifi_retry_count = 0;
        xEventGroupSetBits(s_wifi_event_group, WIFI_CONNECTED_BIT);
        ESP_LOGI(TAG, "Wi-Fi connected");
    }
}

static void wifi_init(void)
{
    const size_t ssid_length = strlen(CONFIG_LED_WIFI_SSID);
    const size_t password_length = strlen(CONFIG_LED_WIFI_PASSWORD);
    if (ssid_length == 0 || ssid_length >= sizeof(((wifi_config_t *)0)->sta.ssid)) {
        ESP_LOGE(TAG, "Set a valid Wi-Fi SSID with idf.py menuconfig");
        abort();
    }
    if (password_length >= sizeof(((wifi_config_t *)0)->sta.password)) {
        ESP_LOGE(TAG, "Wi-Fi password is too long");
        abort();
    }

    s_wifi_event_group = xEventGroupCreate();
    if (s_wifi_event_group == NULL) {
        ESP_LOGE(TAG, "Could not create Wi-Fi event group");
        abort();
    }

    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    esp_netif_create_default_wifi_sta();

    wifi_init_config_t init_config = WIFI_INIT_CONFIG_DEFAULT();
    ESP_ERROR_CHECK(esp_wifi_init(&init_config));
    ESP_ERROR_CHECK(esp_event_handler_register(
        WIFI_EVENT, ESP_EVENT_ANY_ID, &wifi_event_handler, NULL));
    ESP_ERROR_CHECK(esp_event_handler_register(
        IP_EVENT, IP_EVENT_STA_GOT_IP, &wifi_event_handler, NULL));

    wifi_config_t wifi_config = {0};
    memcpy(wifi_config.sta.ssid, CONFIG_LED_WIFI_SSID, ssid_length);
    memcpy(wifi_config.sta.password, CONFIG_LED_WIFI_PASSWORD, password_length);
    wifi_config.sta.threshold.authmode =
        password_length == 0 ? WIFI_AUTH_OPEN : WIFI_AUTH_WPA2_PSK;

    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));
    ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_STA, &wifi_config));
    ESP_ERROR_CHECK(esp_wifi_start());
}

static void mqtt_event_handler(void *handler_args, esp_event_base_t base,
                               int32_t event_id, void *event_data)
{
    (void)handler_args;
    (void)base;
    esp_mqtt_event_handle_t event = event_data;

    switch ((esp_mqtt_event_id_t)event_id) {
    case MQTT_EVENT_CONNECTED: {
        ESP_LOGI(TAG, "Connected to AWS IoT Core");
        const int message_id =
            esp_mqtt_client_subscribe(event->client, s_command_topic, 1);
        if (message_id < 0) {
            ESP_LOGE(TAG, "Could not subscribe to %s", s_command_topic);
        } else {
            ESP_LOGI(TAG, "Subscribed to %s (message id %d)",
                     s_command_topic, message_id);
        }
        const int text_message_id =
            esp_mqtt_client_subscribe(event->client, s_text_topic, 1);
        if (text_message_id < 0) {
            ESP_LOGE(TAG, "Could not subscribe to %s", s_text_topic);
        } else {
            ESP_LOGI(TAG, "Subscribed to %s (message id %d)",
                     s_text_topic, text_message_id);
        }
        const int animation_message_id =
            esp_mqtt_client_subscribe(event->client, s_animation_topic, 1);
        if (animation_message_id < 0) {
            ESP_LOGE(TAG, "Could not subscribe to %s", s_animation_topic);
        } else {
            ESP_LOGI(TAG, "Subscribed to %s (message id %d)",
                     s_animation_topic, animation_message_id);
        }
        const int control_message_id =
            esp_mqtt_client_subscribe(event->client, s_control_topic, 1);
        if (control_message_id < 0) {
            ESP_LOGE(TAG, "Could not subscribe to %s", s_control_topic);
        } else {
            ESP_LOGI(TAG, "Subscribed to %s (message id %d)",
                     s_control_topic, control_message_id);
        }

        char payload[192];
        const int payload_length = snprintf(
            payload, sizeof(payload),
            "{\"thing_name\":\"%s\",\"status\":\"online\"}", AWS_IOT_THING_NAME);
        if (payload_length < 0 || (size_t)payload_length >= sizeof(payload)) {
            ESP_LOGE(TAG, "Could not format online status");
            break;
        }
        const int publish_id = esp_mqtt_client_publish(
            event->client, s_publish_topic, payload, payload_length, 1, 0);
        if (publish_id < 0) {
            ESP_LOGE(TAG, "Could not publish online status");
        } else {
            ESP_LOGI(TAG, "Published online status (message id %d)", publish_id);
        }
        break;
    }
    case MQTT_EVENT_DISCONNECTED:
        coolled_mqtt_reset(&s_command_buffer);
        ESP_LOGW(TAG, "Disconnected from AWS IoT Core");
        break;
    case MQTT_EVENT_DATA:
        receive_command_fragment(event);
        break;
    case MQTT_EVENT_ERROR:
        if (event->error_handle != NULL) {
            ESP_LOGE(TAG,
                     "MQTT error type %d, TLS error 0x%x, socket errno %d, "
                     "connection return code 0x%x",
                     event->error_handle->error_type,
                     event->error_handle->esp_tls_last_esp_err,
                     event->error_handle->esp_transport_sock_errno,
                     event->error_handle->connect_return_code);
        } else {
            ESP_LOGE(TAG, "MQTT error without error details");
        }
        break;
    default:
        break;
    }
}

static void mqtt_start(void)
{
    const int uri_length = snprintf(
        s_mqtt_uri, sizeof(s_mqtt_uri), "mqtts://%s:8883", AWS_IOT_ENDPOINT);
    const int publish_topic_length = snprintf(
        s_publish_topic, sizeof(s_publish_topic),
        "devices/%s/telemetry", AWS_IOT_THING_NAME);
    const int command_topic_length = snprintf(
        s_command_topic, sizeof(s_command_topic),
        "devices/%s/commands", AWS_IOT_THING_NAME);
    const int text_topic_length = snprintf(
        s_text_topic, sizeof(s_text_topic),
        "devices/%s/commands/text", AWS_IOT_THING_NAME);
    const int animation_topic_length = snprintf(
        s_animation_topic, sizeof(s_animation_topic),
        "devices/%s/commands/anim", AWS_IOT_THING_NAME);
    const int control_topic_length = snprintf(
        s_control_topic, sizeof(s_control_topic),
        "devices/%s/commands/control", AWS_IOT_THING_NAME);
    if (uri_length < 0 || (size_t)uri_length >= sizeof(s_mqtt_uri) ||
        publish_topic_length < 0 ||
        (size_t)publish_topic_length >= sizeof(s_publish_topic) ||
        command_topic_length < 0 ||
        (size_t)command_topic_length >= sizeof(s_command_topic) ||
        text_topic_length < 0 ||
        (size_t)text_topic_length >= sizeof(s_text_topic) ||
        animation_topic_length < 0 ||
        (size_t)animation_topic_length >= sizeof(s_animation_topic) ||
        control_topic_length < 0 ||
        (size_t)control_topic_length >= sizeof(s_control_topic)) {
        ESP_LOGE(TAG, "AWS IoT endpoint or thing name is too long");
        abort();
    }

    const esp_mqtt_client_config_t mqtt_config = {
        .broker.address.uri = s_mqtt_uri,
#ifdef AWS_IOT_USE_CERT_BUNDLE
        .broker.verification.crt_bundle_attach = esp_crt_bundle_attach,
#else
        .broker.verification.certificate =
            (const char *)aws_iot_root_ca_start,
#endif
        .credentials.client_id = AWS_IOT_THING_NAME,
        .credentials.authentication.certificate =
            (const char *)aws_iot_client_certificate_start,
        .credentials.authentication.key = (const char *)aws_iot_private_key_start,
    };
    esp_mqtt_client_handle_t client = esp_mqtt_client_init(&mqtt_config);
    if (client == NULL) {
        ESP_LOGE(TAG, "Could not initialize MQTT client");
        abort();
    }
    ESP_ERROR_CHECK(esp_mqtt_client_register_event(
        client, ESP_EVENT_ANY_ID, mqtt_event_handler, NULL));
    ESP_ERROR_CHECK(esp_mqtt_client_start(client));
}

void app_main(void)
{
    esp_err_t nvs_result = nvs_flash_init();
    if (nvs_result == ESP_ERR_NVS_NO_FREE_PAGES ||
        nvs_result == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_ERROR_CHECK(nvs_flash_erase());
        nvs_result = nvs_flash_init();
    }
    ESP_ERROR_CHECK(nvs_result);

    esp_err_t ble_result = coolled_ble_init();
    if (ble_result != ESP_OK) {
        ESP_LOGE(TAG, "CoolLED BLE unavailable: %s", esp_err_to_name(ble_result));
    } else {
        s_command_queue = xQueueCreate(4, sizeof(queued_command_t));
    }
    if (ble_result == ESP_OK && s_command_queue == NULL) {
        ESP_LOGE(TAG, "Could not create CoolLED worker");
    } else if (s_command_queue != NULL &&
               xTaskCreate(command_worker, "coolled_worker", 24576, NULL, 5, NULL) != pdPASS) {
        ESP_LOGE(TAG, "Could not create CoolLED worker");
        vQueueDelete(s_command_queue);
        s_command_queue = NULL;
    }
    wifi_init();
    xEventGroupWaitBits(s_wifi_event_group, WIFI_CONNECTED_BIT,
                        pdFALSE, pdTRUE, portMAX_DELAY);
    mqtt_start();
}

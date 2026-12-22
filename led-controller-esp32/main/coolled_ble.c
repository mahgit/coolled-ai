#include "coolled_ble.h"

#include <stdatomic.h>
#include <string.h>

#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/event_groups.h"
#include "host/ble_hs.h"
#include "host/util/util.h"
#include "nimble/nimble_port.h"
#include "nimble/nimble_port_freertos.h"

static const char *TAG = "coolled_ble";
static EventGroupHandle_t events;
static uint8_t own_addr_type;
static atomic_uint_least16_t conn_handle = BLE_HS_CONN_HANDLE_NONE;
static uint16_t service_start, service_end, char_end, cccd_handle;
static atomic_uint_least16_t char_handle;
static atomic_uint_least16_t expected_ack;
static atomic_uchar expected_command;
static atomic_bool animation_transfer;
static atomic_bool active;
static atomic_uint_least32_t generation;

enum {
    READY = BIT0,
    CONNECTED = BIT1,
    COMPLETED = BIT2,
    FAILED = BIT3,
    DISCONNECTED = BIT4,
    ACK = BIT5,
};

static int gap_event(struct ble_gap_event *event, void *arg);

static bool wait_for(EventBits_t wanted, int timeout_ms)
{
    EventBits_t bits = xEventGroupWaitBits(events, wanted | FAILED | DISCONNECTED,
                                            pdTRUE, pdFALSE, pdMS_TO_TICKS(timeout_ms));
    if (!(bits & wanted) || (bits & (FAILED | DISCONNECTED))) {
        ESP_LOGE(TAG, "BLE operation failed or timed out (events 0x%lx)",
                 (unsigned long)bits);
        return false;
    }
    return true;
}

static void reset_cb(int reason)
{
    ESP_LOGE(TAG, "BLE host reset: %d", reason);
    xEventGroupClearBits(events, READY);
    xEventGroupSetBits(events, FAILED);
}

static void sync_cb(void)
{
    int rc = ble_hs_util_ensure_addr(0);
    if (!rc) {
        rc = ble_hs_id_infer_auto(0, &own_addr_type);
    }
    if (rc) {
        ESP_LOGE(TAG, "Cannot initialize BLE address: %d", rc);
        xEventGroupSetBits(events, FAILED);
    } else {
        xEventGroupSetBits(events, READY);
    }
}

static void host_task(void *arg)
{
    (void)arg;
    nimble_port_run();
    nimble_port_freertos_deinit();
}

esp_err_t coolled_ble_init(void)
{
    events = xEventGroupCreate();
    if (!events) {
        return ESP_ERR_NO_MEM;
    }
    esp_err_t err = nimble_port_init();
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "NimBLE initialization failed: %s", esp_err_to_name(err));
        return err;
    }
    ble_hs_cfg.reset_cb = reset_cb;
    ble_hs_cfg.sync_cb = sync_cb;
    nimble_port_freertos_init(host_task);
    EventBits_t bits = xEventGroupWaitBits(events, READY | FAILED, pdFALSE, pdFALSE,
                                            pdMS_TO_TICKS(10000));
    return (bits & READY) ? ESP_OK : ESP_FAIL;
}

static bool starts_with(const uint8_t *name, size_t length, const char *prefix)
{
    size_t n = strlen(prefix);
    return length >= n && memcmp(name, prefix, n) == 0;
}

static void parse_ack(const struct os_mbuf *om)
{
    uint8_t frame[32];
    size_t len = OS_MBUF_PKTLEN(om);
    if (len < 4 || len > sizeof(frame) || os_mbuf_copydata(om, 0, len, frame) != 0 ||
        !coolled_ack(frame, len, expected_command, expected_ack)) {
        ESP_LOGE(TAG, "Unexpected data acknowledgement");
        xEventGroupSetBits(events, FAILED);
        return;
    }
    xEventGroupSetBits(events, ACK);
}

static int gap_event(struct ble_gap_event *event, void *arg)
{
    if ((uintptr_t)arg != atomic_load(&generation)) {
        if (event->type == BLE_GAP_EVENT_CONNECT && event->connect.status == 0) {
            ble_gap_terminate(event->connect.conn_handle, BLE_ERR_REM_USER_CONN_TERM);
        }
        return 0;
    }
    switch (event->type) {
    case BLE_GAP_EVENT_DISC: {
        struct ble_hs_adv_fields fields;
        if (!active || ble_hs_adv_parse_fields(&fields, event->disc.data,
                                                event->disc.length_data) ||
            !fields.name || !fields.name_is_complete ||
            !starts_with(fields.name, fields.name_len, "CoolLED")) {
            break;
        }
        if (starts_with(fields.name, fields.name_len, "CoolLEDU") ||
            starts_with(fields.name, fields.name_len, "CoolLEDM") ||
            starts_with(fields.name, fields.name_len, "CoolLED536")) {
            ESP_LOGE(TAG, "First CoolLED device uses an unsupported protocol");
            ble_gap_disc_cancel();
            xEventGroupSetBits(events, FAILED);
            break;
        }
        if (fields.mfg_data && fields.mfg_data_len >= 13 &&
            (fields.mfg_data[8] != 16 ||
             (fields.mfg_data[11] != 1 && fields.mfg_data[11] != 2))) {
            ESP_LOGE(TAG, "CoolLED panel is not a 16-row colour panel");
            ble_gap_disc_cancel();
            xEventGroupSetBits(events, FAILED);
            break;
        }
        if (animation_transfer && fields.mfg_data && fields.mfg_data_len >= 13 &&
            (((unsigned)fields.mfg_data[9] << 8) | fields.mfg_data[10]) != 64) {
            ESP_LOGE(TAG, "Animation requires a 64-column panel");
            ble_gap_disc_cancel();
            xEventGroupSetBits(events, FAILED);
            break;
        }
        if (!fields.mfg_data || fields.mfg_data_len < 13) {
            ESP_LOGW(TAG, "Panel dimensions unavailable; assuming a compatible panel");
        }
        ESP_LOGI(TAG, "Found %.*s", fields.name_len, fields.name);
        int rc = ble_gap_disc_cancel();
        if (!rc) {
            rc = ble_gap_connect(own_addr_type, &event->disc.addr, 15000, NULL,
                                 gap_event, arg);
        }
        if (rc) {
            ESP_LOGE(TAG, "Cannot connect to CoolLED: %d", rc);
            xEventGroupSetBits(events, FAILED);
        }
        break;
    }
    case BLE_GAP_EVENT_DISC_COMPLETE:
        if (active && event->disc_complete.reason != BLE_HS_EPREEMPTED) {
            ESP_LOGE(TAG, "CoolLED scan ended without a device");
            xEventGroupSetBits(events, FAILED);
        }
        break;
    case BLE_GAP_EVENT_CONNECT:
        if (event->connect.status) {
            ESP_LOGE(TAG, "Connection failed: %d", event->connect.status);
            xEventGroupSetBits(events, FAILED);
        } else if (!active) {
            ble_gap_terminate(event->connect.conn_handle, BLE_ERR_REM_USER_CONN_TERM);
        } else {
            conn_handle = event->connect.conn_handle;
            xEventGroupSetBits(events, CONNECTED);
        }
        break;
    case BLE_GAP_EVENT_DISCONNECT:
        conn_handle = BLE_HS_CONN_HANDLE_NONE;
        xEventGroupSetBits(events, DISCONNECTED);
        break;
    case BLE_GAP_EVENT_NOTIFY_RX:
        if (active && event->notify_rx.attr_handle == char_handle) {
            parse_ack(event->notify_rx.om);
        }
        break;
    default:
        break;
    }
    return 0;
}

static int service_cb(uint16_t conn, const struct ble_gatt_error *error,
                      const struct ble_gatt_svc *service, void *arg)
{
    (void)arg;
    if (!active || conn != conn_handle) {
        return 0;
    }
    if (!error->status && service) {
        if (!service_start) {
            service_start = service->start_handle;
            service_end = service->end_handle;
        }
    } else if (error->status == BLE_HS_EDONE && service_start) {
        xEventGroupSetBits(events, COMPLETED);
    } else {
        ESP_LOGE(TAG, "Service discovery failed: %d", error->status);
        xEventGroupSetBits(events, FAILED);
    }
    return 0;
}

static int characteristic_cb(uint16_t conn, const struct ble_gatt_error *error,
                             const struct ble_gatt_chr *chr, void *arg)
{
    (void)arg;
    if (!active || conn != conn_handle) {
        return 0;
    }
    if (!error->status && chr) {
        if (char_handle && !char_end && chr->def_handle > char_handle) {
            char_end = chr->def_handle - 1;
        }
        if (!char_handle && ble_uuid_u16(&chr->uuid.u) == 0xfff1 &&
            (chr->properties & BLE_GATT_CHR_PROP_NOTIFY) &&
            (chr->properties & BLE_GATT_CHR_PROP_WRITE_NO_RSP)) {
            char_handle = chr->val_handle;
        }
    } else if (error->status == BLE_HS_EDONE && char_handle) {
        if (!char_end) {
            char_end = service_end;
        }
        xEventGroupSetBits(events, COMPLETED);
    } else {
        ESP_LOGE(TAG, "Characteristic discovery failed: %d", error->status);
        xEventGroupSetBits(events, FAILED);
    }
    return 0;
}

static int descriptor_cb(uint16_t conn, const struct ble_gatt_error *error,
                         uint16_t chr, const struct ble_gatt_dsc *dsc, void *arg)
{
    (void)chr;
    (void)arg;
    if (!active || conn != conn_handle) {
        return 0;
    }
    if (!error->status && dsc) {
        if (ble_uuid_u16(&dsc->uuid.u) == BLE_GATT_DSC_CLT_CFG_UUID16) {
            cccd_handle = dsc->handle;
        }
    } else if (error->status == BLE_HS_EDONE && cccd_handle) {
        xEventGroupSetBits(events, COMPLETED);
    } else {
        ESP_LOGE(TAG, "Descriptor discovery failed: %d", error->status);
        xEventGroupSetBits(events, FAILED);
    }
    return 0;
}

static int subscribe_cb(uint16_t conn, const struct ble_gatt_error *error,
                        struct ble_gatt_attr *attr, void *arg)
{
    (void)attr;
    (void)arg;
    if (!active || conn != conn_handle) {
        return 0;
    }
    if (error->status) {
        ESP_LOGE(TAG, "Notification subscription failed: %d", error->status);
        xEventGroupSetBits(events, FAILED);
    } else {
        xEventGroupSetBits(events, COMPLETED);
    }
    return 0;
}

static bool start_operation(int rc)
{
    if (rc) {
        ESP_LOGE(TAG, "Could not start GATT operation: %d", rc);
        return false;
    }
    return wait_for(COMPLETED, 10000);
}

static bool write_frame(const uint8_t *frame, size_t length)
{
    for (size_t offset = 0; offset < length; offset += 20) {
        size_t count = length - offset < 20 ? length - offset : 20;
        int rc = ble_gattc_write_no_rsp_flat(conn_handle, char_handle, frame + offset, count);
        if (rc) {
            ESP_LOGE(TAG, "BLE write failed: %d", rc);
            return false;
        }
        vTaskDelay(pdMS_TO_TICKS(15) + 2);
        if (xEventGroupGetBits(events) & (FAILED | DISCONNECTED)) {
            ESP_LOGE(TAG, "BLE disconnected during transfer");
            return false;
        }
    }
    return true;
}

static bool write_setting(uint8_t command, uint8_t value)
{
    uint8_t data[] = {command, value};
    uint8_t frame[12];
    return write_frame(frame, coolled_frame(data, sizeof(data), frame));
}

static bool send(const uint8_t *payload, size_t length, uint8_t command,
                 const coolled_settings_t *settings, const coolled_control_t *control)
{
    bool ok = false;
    if (control ? (control->count == 0 || control->count > 4) :
        ((command != 2 && command != 4) || !settings ||
         !payload || length == 0 || length > UINT16_MAX)) {
        ESP_LOGE(TAG, "Invalid CoolLED transfer");
        return false;
    }
    if (!(xEventGroupGetBits(events) & READY) || conn_handle != BLE_HS_CONN_HANDLE_NONE) {
        ESP_LOGE(TAG, "BLE host is not ready");
        return false;
    }
    xEventGroupClearBits(events, CONNECTED | COMPLETED | FAILED | DISCONNECTED | ACK);
    service_start = service_end = char_handle = char_end = cccd_handle = 0;
    uint32_t current_generation = atomic_fetch_add(&generation, 1) + 1;
    expected_command = command;
    animation_transfer = command == 4;
    active = true;
    struct ble_gap_disc_params params = {0};
    params.passive = 0;
    int rc = BLE_HS_EPREEMPTED;
    for (int attempt = 0; attempt < 10 && (rc == BLE_HS_EPREEMPTED || rc == BLE_HS_EALREADY);
         ++attempt) {
        if (attempt) {
            vTaskDelay(pdMS_TO_TICKS(200));
        }
        rc = ble_gap_disc(own_addr_type, 20000, &params, gap_event,
                          (void *)(uintptr_t)current_generation);
    }
    if (rc) {
        ESP_LOGE(TAG, "Could not start BLE scan: %d", rc);
        goto done;
    }
    if (!wait_for(CONNECTED, 36000)) {
        ESP_LOGE(TAG, "CoolLED not found or connection failed");
        goto done;
    }
    if (!start_operation(ble_gattc_disc_svc_by_uuid(
            conn_handle, BLE_UUID16_DECLARE(0xfff0), service_cb, NULL)) ||
        !start_operation(ble_gattc_disc_all_chrs(conn_handle, service_start, service_end,
                                                 characteristic_cb, NULL))) {
        goto done;
    }
    if (control) {
        for (size_t i = 0; i < control->count; ++i) {
            if (!write_setting(control->commands[i][0], control->commands[i][1])) {
                goto done;
            }
        }
        ESP_LOGI(TAG, "Control commands sent (no device acknowledgement)");
        ok = true;
        goto done;
    }
    if (!start_operation(ble_gattc_disc_all_dscs(conn_handle, char_handle, char_end,
                                                 descriptor_cb, NULL))) {
        goto done;
    }
    const uint8_t enable[] = {1, 0};
    if (!start_operation(ble_gattc_write_flat(conn_handle, cccd_handle, enable,
                                              sizeof(enable), subscribe_cb, NULL))) {
        goto done;
    }
    if (!write_setting(8, settings->brightness) ||
        (command == 2 && (!write_setting(6, settings->mode) ||
                          !write_setting(7, settings->speed)))) {
        goto done;
    }
    for (size_t index = 0; index * 128 < length; ++index) {
        uint8_t frame[280];
        expected_ack = index;
        xEventGroupClearBits(events, ACK);
        size_t frame_length = coolled_chunk(command, payload, length, index, frame);
        if (!frame_length || !write_frame(frame, frame_length) || !wait_for(ACK, 5000)) {
            ESP_LOGE(TAG, "Data chunk %u failed", (unsigned)index);
            goto done;
        }
    }
    ESP_LOGI(TAG, "Data transfer acknowledged");
    ok = true;
done:
    active = false;
    rc = ble_gap_disc_cancel();
    if (rc && rc != BLE_HS_EALREADY) {
        ESP_LOGE(TAG, "Could not stop scanning: %d", rc);
        ok = false;
    }
    rc = ble_gap_conn_cancel();
    if (rc && rc != BLE_HS_EALREADY) {
        ESP_LOGE(TAG, "Could not cancel connection attempt: %d", rc);
        ok = false;
    }
    if (conn_handle != BLE_HS_CONN_HANDLE_NONE) {
        xEventGroupClearBits(events, DISCONNECTED);
        rc = ble_gap_terminate(conn_handle, BLE_ERR_REM_USER_CONN_TERM);
        if (rc || !(xEventGroupWaitBits(events, DISCONNECTED, pdTRUE, pdFALSE,
                                        pdMS_TO_TICKS(5000)) & DISCONNECTED)) {
            ESP_LOGE(TAG, "Could not disconnect from CoolLED: %d", rc);
            ok = false;
        }
    }
    return ok;
}

bool coolled_ble_send(const uint8_t *payload, size_t length,
                      uint8_t command, const coolled_settings_t *settings)
{
    return send(payload, length, command, settings, NULL);
}

bool coolled_ble_control(const coolled_control_t *control)
{
    if (!control) {
        ESP_LOGE(TAG, "Invalid CoolLED control");
        return false;
    }
    return send(NULL, 0, 0, NULL, control);
}

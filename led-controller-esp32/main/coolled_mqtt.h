#pragma once

#include <stdbool.h>
#include <stddef.h>

#define COOLLED_MAX_TEXT_JSON 4096
#define COOLLED_MAX_ANIMATION_JSON 18528
#define COOLLED_MAX_CONTROL_JSON 4096

typedef struct {
    char *data;
    size_t received;
    size_t total;
    bool active;
} coolled_mqtt_buffer_t;

typedef enum {
    COOLLED_MQTT_IGNORE,
    COOLLED_MQTT_INCOMPLETE,
    COOLLED_MQTT_COMPLETE,
    COOLLED_MQTT_INVALID
} coolled_mqtt_result_t;

coolled_mqtt_result_t coolled_mqtt_fragment(
    coolled_mqtt_buffer_t *buffer, const char *expected_topic,
    const char *topic, int topic_len, const char *data, int data_len,
    int total_len, int offset, size_t max_json);
void coolled_mqtt_reset(coolled_mqtt_buffer_t *buffer);

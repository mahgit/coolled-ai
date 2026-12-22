#include "coolled_mqtt.h"

#include <stdlib.h>
#include <string.h>

void coolled_mqtt_reset(coolled_mqtt_buffer_t *buffer)
{
    free(buffer->data);
    buffer->data = NULL;
    buffer->active = false;
    buffer->received = buffer->total = 0;
}

coolled_mqtt_result_t coolled_mqtt_fragment(
    coolled_mqtt_buffer_t *buffer, const char *expected_topic,
    const char *topic, int topic_len, const char *data, int data_len,
    int total_len, int offset, size_t max_json)
{
    if (offset == 0) {
        coolled_mqtt_reset(buffer);
        if (topic_len < 0 || !topic || (size_t)topic_len != strlen(expected_topic) ||
            memcmp(topic, expected_topic, topic_len) != 0) {
            return COOLLED_MQTT_IGNORE;
        }
        if (total_len <= 0 || (size_t)total_len > max_json) {
            return COOLLED_MQTT_INVALID;
        }
        buffer->data = malloc((size_t)total_len + 1);
        if (!buffer->data) {
            return COOLLED_MQTT_INVALID;
        }
        buffer->total = total_len;
        buffer->active = true;
    }
    if (!buffer->active) {
        return COOLLED_MQTT_IGNORE;
    }
    if (data_len < 0 || offset < 0 || total_len < 0 ||
        (size_t)offset != buffer->received || (size_t)total_len != buffer->total ||
        (size_t)data_len > buffer->total - buffer->received ||
        (data_len > 0 && (!data || memchr(data, '\0', data_len)))) {
        coolled_mqtt_reset(buffer);
        return COOLLED_MQTT_INVALID;
    }
    if (data_len > 0) {
        memcpy(buffer->data + buffer->received, data, data_len);
    }
    buffer->received += data_len;
    if (buffer->received != buffer->total) {
        return COOLLED_MQTT_INCOMPLETE;
    }
    buffer->active = false;
    buffer->data[buffer->total] = '\0';
    return COOLLED_MQTT_COMPLETE;
}

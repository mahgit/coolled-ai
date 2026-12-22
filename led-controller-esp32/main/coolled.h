#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define COOLLED_ANIMATION_MAX_FRAMES 32

typedef struct {
    uint8_t mode;
    uint8_t speed;
    uint8_t brightness;
} coolled_settings_t;

typedef struct {
    uint8_t commands[4][2];
    size_t count;
} coolled_control_t;

bool coolled_render_json(const char *json, uint8_t **payload, size_t *length,
                         coolled_settings_t *settings);
bool coolled_animation_json(const char *json, uint8_t **payload, size_t *length,
                            coolled_settings_t *settings);
bool coolled_control_json(const char *json, coolled_control_t *control);

size_t coolled_frame(const uint8_t *payload, size_t length, uint8_t *out);
size_t coolled_chunk(uint8_t command, const uint8_t *data, size_t length,
                     size_t index, uint8_t *out);
bool coolled_ack(const uint8_t *frame, size_t length, uint8_t command, uint16_t index);

#pragma once

#include "coolled.h"
#include "esp_err.h"

esp_err_t coolled_ble_init(void);
bool coolled_ble_send(const uint8_t *payload, size_t length,
                      uint8_t command, const coolled_settings_t *settings);
bool coolled_ble_control(const coolled_control_t *control);

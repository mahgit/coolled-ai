#include "coolled.h"

#include <limits.h>
#include <string.h>

size_t coolled_frame(const uint8_t *payload, size_t length, uint8_t *out)
{
    size_t pos = 0;
    out[pos++] = 1;
    for (size_t i = 0; i < length + 2; ++i) {
        uint8_t b = i == 0 ? length >> 8 : i == 1 ? length : payload[i - 2];
        if (b >= 1 && b <= 3) {
            out[pos++] = 2;
            b ^= 4;
        }
        out[pos++] = b;
    }
    out[pos++] = 3;
    return pos;
}

size_t coolled_chunk(uint8_t command, const uint8_t *data, size_t length,
                     size_t index, uint8_t *out)
{
    uint8_t packet[136];
    if (length > UINT16_MAX || index >= (length + 127) / 128) {
        return 0;
    }
    size_t offset = index * 128;
    size_t count = length - offset;
    if (count > 128) {
        count = 128;
    }
    packet[0] = command;
    packet[1] = 0;
    packet[2] = length >> 8;
    packet[3] = length;
    packet[4] = index >> 8;
    packet[5] = index;
    packet[6] = count;
    memcpy(packet + 7, data + offset, count);
    uint8_t checksum = 0;
    for (size_t i = 1; i < 7 + count; ++i) {
        checksum ^= packet[i];
    }
    packet[7 + count] = checksum;
    return coolled_frame(packet, count + 8, out);
}

bool coolled_ack(const uint8_t *frame, size_t length, uint8_t command, uint16_t index)
{
    uint8_t decoded[7];
    size_t n = 0;
    if (length < 4 || frame[0] != 1 || frame[length - 1] != 3) {
        return false;
    }
    for (size_t i = 1; i < length - 1; ++i) {
        uint8_t b = frame[i];
        if (b == 2) {
            if (++i >= length - 1 || frame[i] < 5 || frame[i] > 7) {
                return false;
            }
            b = frame[i] ^ 4;
        } else if (b == 1 || b == 3) {
            return false;
        }
        if (n == sizeof(decoded)) {
            return false;
        }
        decoded[n++] = b;
    }
    return n == sizeof(decoded) && decoded[0] == 0 && decoded[1] == 5 &&
           decoded[2] == command && decoded[3] == 0 &&
           (((uint16_t)decoded[4] << 8) | decoded[5]) == index;
}

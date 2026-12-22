#include "coolled.h"

#include <ctype.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>

#include "cJSON.h"
#include "esp_log.h"
#include "ft2build.h"
#include FT_FREETYPE_H

extern const uint8_t coolled_font_start[] asm("_binary_coolled_font_start");
extern const uint8_t coolled_font_end[] asm("_binary_coolled_font_end");

static const char *TAG = "coolled";
enum { PANEL_HEIGHT = 16, MAX_COLUMNS = 4096, HEADER_SIZE = 107 };

static const char *const modes[] = {
    "static", "left", "right", "up", "down", "snow", "picture", "laser"
};
static const uint8_t mode_values[] = {1, 2, 3, 4, 5, 6, 7, 8};

static bool utf8_next(const char **text, uint32_t *cp)
{
    const unsigned char *p = (const unsigned char *)*text;
    unsigned n;
    uint32_t value;
    if (*p < 0x80) {
        n = 1;
        value = *p;
    } else if (*p >= 0xc2 && *p <= 0xdf) {
        n = 2;
        value = *p & 0x1f;
    } else if (*p >= 0xe0 && *p <= 0xef) {
        n = 3;
        value = *p & 0x0f;
    } else if (*p >= 0xf0 && *p <= 0xf4) {
        n = 4;
        value = *p & 7;
    } else {
        return false;
    }
    for (unsigned i = 1; i < n; ++i) {
        if (p[i] == 0 || (p[i] & 0xc0) != 0x80) {
            return false;
        }
        value = (value << 6) | (p[i] & 0x3f);
    }
    if ((n == 3 && value < 0x800) || (n == 4 && value < 0x10000) ||
        (value >= 0xd800 && value <= 0xdfff) || value > 0x10ffff) {
        return false;
    }
    *text += n;
    *cp = value;
    return true;
}

static bool number(const cJSON *root, const char *name, int def, int min, int max,
                   int *result)
{
    const cJSON *item = cJSON_GetObjectItemCaseSensitive(root, name);
    if (item == NULL) {
        *result = def;
        return true;
    }
    if (!cJSON_IsNumber(item) || item->valuedouble < min ||
        item->valuedouble > max || item->valuedouble != item->valueint) {
        ESP_LOGE(TAG, "Invalid %s", name);
        return false;
    }
    *result = item->valueint;
    return true;
}

static bool choice(const cJSON *root, const char *name, const char *const *names,
                   const uint8_t *values, size_t count, uint8_t def, uint8_t *result)
{
    const cJSON *item = cJSON_GetObjectItemCaseSensitive(root, name);
    if (item == NULL) {
        *result = def;
        return true;
    }
    if (cJSON_IsString(item)) {
        for (size_t i = 0; i < count; ++i) {
            if (strcmp(item->valuestring, names[i]) == 0) {
                *result = values[i];
                return true;
            }
        }
    }
    ESP_LOGE(TAG, "Invalid %s", name);
    return false;
}

static bool safe_json(const char *json)
{
    bool in_string = false;
    unsigned depth = 0;
    for (const char *p = json; *p; ++p) {
        if (in_string) {
            if (*p == '"') {
                in_string = false;
            } else if (*p == '\\') {
                ++p;
                if (!*p || (*p == 'u' && strncmp(p + 1, "0000", 4) == 0)) {
                    return false;
                }
            }
        } else if (*p == '"') {
            in_string = true;
        } else if (*p == '{' || *p == '[') {
            if (++depth > 2) {
                return false;
            }
        } else if (*p == '}' || *p == ']') {
            if (depth == 0) {
                return false;
            }
            --depth;
        }
    }
    return !in_string && depth == 0;
}

static cJSON *parse_object(const char *json)
{
    if (!safe_json(json)) {
        ESP_LOGE(TAG, "JSON contains a NUL escape or invalid nesting");
        return NULL;
    }
    const char *end = NULL;
    cJSON *root = cJSON_ParseWithOpts(json, &end, false);
    while (end && isspace((unsigned char)*end)) {
        ++end;
    }
    if (!cJSON_IsObject(root) || !end || *end) {
        ESP_LOGE(TAG, "Invalid JSON object");
        cJSON_Delete(root);
        return NULL;
    }
    const cJSON *item;
    cJSON_ArrayForEach(item, root) {
        for (const cJSON *other = item->next; other; other = other->next) {
            if (strcmp(item->string, other->string) == 0) {
                ESP_LOGE(TAG, "Duplicate JSON attribute");
                cJSON_Delete(root);
                return NULL;
            }
        }
    }
    return root;
}

bool coolled_control_json(const char *json, coolled_control_t *control)
{
    coolled_control_t result = {0};
    cJSON *root = parse_object(json);
    if (!root) return false;
    const cJSON *item;
    cJSON_ArrayForEach(item, root) {
        if (strcmp(item->string, "speed") != 0 &&
            strcmp(item->string, "brightness") != 0 &&
            strcmp(item->string, "switch") != 0 &&
            strcmp(item->string, "mode") != 0) {
            ESP_LOGE(TAG, "Unknown control attribute: %s", item->string);
            goto invalid_control;
        }
    }
    int value;
    if (cJSON_HasObjectItem(root, "speed")) {
        if (!number(root, "speed", 0, 0, 255, &value)) goto invalid_control;
        result.commands[result.count][0] = 7;
        result.commands[result.count++][1] = value;
    }
    if (cJSON_HasObjectItem(root, "brightness")) {
        if (!number(root, "brightness", 0, 0, 100, &value)) goto invalid_control;
        int scaled = value * 255;
        int raw = scaled / 100;
        int remainder = scaled % 100;
        if (remainder > 50 || (remainder == 50 && (raw & 1))) ++raw;
        result.commands[result.count][0] = 8;
        result.commands[result.count++][1] = raw;
    }
    item = cJSON_GetObjectItemCaseSensitive(root, "switch");
    if (item) {
        if (!cJSON_IsNumber(item) || !isfinite(item->valuedouble)) {
            ESP_LOGE(TAG, "Invalid switch");
            goto invalid_control;
        }
        result.commands[result.count][0] = 9;
        result.commands[result.count++][1] = item->valuedouble != 0;
    }
    if (cJSON_HasObjectItem(root, "mode")) {
        uint8_t mode;
        if (!choice(root, "mode", modes, mode_values, 8, 1, &mode)) goto invalid_control;
        result.commands[result.count][0] = 6;
        result.commands[result.count++][1] = mode;
    }
    if (!result.count) {
        ESP_LOGE(TAG, "Control command must contain at least one attribute");
        goto invalid_control;
    }
    cJSON_Delete(root);
    *control = result;
    return true;
invalid_control:
    cJSON_Delete(root);
    return false;
}

static int base64_value(char c)
{
    if (c >= 'A' && c <= 'Z') return c - 'A';
    if (c >= 'a' && c <= 'z') return c - 'a' + 26;
    if (c >= '0' && c <= '9') return c - '0' + 52;
    if (c == '+') return 62;
    if (c == '/') return 63;
    return -1;
}

bool coolled_animation_json(const char *json, uint8_t **payload, size_t *length,
                            coolled_settings_t *settings)
{
    enum { PLANE_SIZE = 128, FRAME_SIZE = 384, ENCODED_SIZE = 512, HEADER = 27 };
    *payload = NULL;
    *length = 0;
    cJSON *root = parse_object(json);
    if (!root) return false;
    const cJSON *frames = cJSON_GetObjectItemCaseSensitive(root, "frames");
    int count = cJSON_IsArray(frames) ? cJSON_GetArraySize(frames) : 0;
    int interval, brightness;
    if (cJSON_HasObjectItem(root, "speed")) {
        ESP_LOGE(TAG, "Animation uses interval, not speed");
        cJSON_Delete(root);
        return false;
    }
    if (count < 1 || count > COOLLED_ANIMATION_MAX_FRAMES ||
        !number(root, "interval", 512, 0, 65535, &interval) ||
        !number(root, "brightness", 100, 0, 255, &brightness)) {
        ESP_LOGE(TAG, "Invalid animation frames, interval or brightness");
        cJSON_Delete(root);
        return false;
    }
    size_t size = HEADER + (size_t)count * FRAME_SIZE;
    uint8_t *result = calloc(1, size);
    if (!result) {
        ESP_LOGE(TAG, "Out of memory building animation");
        cJSON_Delete(root);
        return false;
    }
    result[24] = count;
    result[25] = interval >> 8;
    result[26] = interval;
    int index = 0;
    const cJSON *frame;
    cJSON_ArrayForEach(frame, frames) {
        if (!cJSON_IsString(frame) || strlen(frame->valuestring) != ENCODED_SIZE) {
            ESP_LOGE(TAG, "Animation frame must be 512 Base64 characters");
            goto invalid_animation;
        }
        for (size_t pos = 0; pos < ENCODED_SIZE; pos += 4) {
            int a = base64_value(frame->valuestring[pos]);
            int b = base64_value(frame->valuestring[pos + 1]);
            int c = base64_value(frame->valuestring[pos + 2]);
            int d = base64_value(frame->valuestring[pos + 3]);
            if (a < 0 || b < 0 || c < 0 || d < 0) {
                ESP_LOGE(TAG, "Invalid Base64 animation frame");
                goto invalid_animation;
            }
            uint8_t decoded[] = {(a << 2) | (b >> 4), (b << 4) | (c >> 2),
                                 (c << 6) | d};
            for (size_t j = 0; j < sizeof(decoded); ++j) {
                size_t source = pos / 4 * 3 + j;
                size_t channel = source / PLANE_SIZE;
                size_t offset = source % PLANE_SIZE;
                result[HEADER + (channel * count + index) * PLANE_SIZE + offset] =
                    decoded[j];
            }
        }
        ++index;
    }
    cJSON_Delete(root);
    settings->brightness = brightness;
    *payload = result;
    *length = size;
    return true;
invalid_animation:
    free(result);
    cJSON_Delete(root);
    return false;
}

static bool render(const char *text, int font_size, uint8_t color, uint8_t shadow,
                   bool has_shadow, uint8_t **payload, size_t *length)
{
    FT_Library library = NULL;
    FT_Face face = NULL;
    uint16_t *columns = NULL;
    uint8_t *result = NULL;
    bool ok = false;
    uint32_t codepoints[255];
    size_t chars = 0;
    const char *p = text;
    while (*p) {
        if (chars == 255 || !utf8_next(&p, &codepoints[chars])) {
            ESP_LOGE(TAG, "Text must be valid UTF-8 and at most 255 characters");
            return false;
        }
        ++chars;
    }
    if (FT_Init_FreeType(&library) ||
        FT_New_Memory_Face(library, coolled_font_start,
                           coolled_font_end - coolled_font_start, 0, &face) ||
        FT_Set_Pixel_Sizes(face, 0, font_size)) {
        ESP_LOGE(TAG, "Cannot load embedded font");
        goto done;
    }
    int width = 0;
    FT_UInt previous = 0;
    for (size_t i = 0; i < chars; ++i) {
        FT_UInt glyph = FT_Get_Char_Index(face, codepoints[i]);
        if (!glyph || FT_Load_Glyph(face, glyph, FT_LOAD_DEFAULT)) {
            ESP_LOGE(TAG, "Font does not contain U+%04lX", (unsigned long)codepoints[i]);
            goto done;
        }
        if (previous && FT_HAS_KERNING(face)) {
            FT_Vector delta;
            if (FT_Get_Kerning(face, previous, glyph, FT_KERNING_DEFAULT, &delta)) {
                ESP_LOGE(TAG, "Could not read kerning");
                goto done;
            }
            width += delta.x >> 6;
        }
        width += face->glyph->advance.x >> 6;
        if (width < 0 || width > MAX_COLUMNS - 2) {
            ESP_LOGE(TAG, "Rendered text is too wide");
            goto done;
        }
        previous = glyph;
    }
    width += has_shadow ? 2 : 1;
    columns = calloc(width, sizeof(*columns));
    if (columns == NULL) {
        ESP_LOGE(TAG, "Out of memory rendering text");
        goto done;
    }
    int ascent = (face->size->metrics.ascender + 63) >> 6;
    int descent = -(face->size->metrics.descender >> 6);
    int top = PANEL_HEIGHT > ascent + descent ? (PANEL_HEIGHT - ascent - descent) / 2 : 0;
    int x = 0;
    previous = 0;
    for (size_t i = 0; i < chars; ++i) {
        FT_UInt glyph = FT_Get_Char_Index(face, codepoints[i]);
        if (previous && FT_HAS_KERNING(face)) {
            FT_Vector delta;
            if (FT_Get_Kerning(face, previous, glyph, FT_KERNING_DEFAULT, &delta)) {
                ESP_LOGE(TAG, "Could not read kerning");
                goto done;
            }
            x += delta.x >> 6;
        }
        if (FT_Load_Glyph(face, glyph, FT_LOAD_DEFAULT) ||
            FT_Render_Glyph(face->glyph, FT_RENDER_MODE_MONO)) {
            ESP_LOGE(TAG, "Could not render glyph");
            goto done;
        }
        FT_GlyphSlot slot = face->glyph;
        FT_Bitmap *bitmap = &slot->bitmap;
        for (unsigned row = 0; row < bitmap->rows; ++row) {
            int y = top + ascent - slot->bitmap_top + (int)row;
            if (y < 0 || y >= PANEL_HEIGHT) {
                continue;
            }
            const uint8_t *line = bitmap->buffer +
                (bitmap->pitch >= 0 ? row * bitmap->pitch :
                 (bitmap->rows - 1 - row) * -bitmap->pitch);
            for (unsigned col = 0; col < bitmap->width; ++col) {
                int px = x + slot->bitmap_left + (int)col;
                if (px >= 0 && px < width && (line[col / 8] & (0x80 >> (col % 8)))) {
                    columns[px] |= (uint16_t)1 << (15 - y);
                }
            }
        }
        x += slot->advance.x >> 6;
        previous = glyph;
    }
    size_t plane_size = (size_t)width * 2;
    *length = HEADER_SIZE + 3 * plane_size;
    result = calloc(1, *length);
    if (result == NULL) {
        ESP_LOGE(TAG, "Out of memory building text payload");
        goto done;
    }
    result[24] = chars;
    memset(result + 25, '0', chars < 80 ? chars : 80);
    result[105] = (3 * plane_size) >> 8;
    result[106] = 3 * plane_size;
    for (int channel = 0; channel < 3; ++channel) {
        uint8_t mask = 1 << (2 - channel);
        for (int col = 0; col < width; ++col) {
            uint16_t fg = columns[col];
            uint16_t sh = has_shadow && col > 0 ? columns[col - 1] >> 1 : 0;
            uint16_t pixels = ((color & mask) ? fg : 0) |
                              ((shadow & mask) ? (sh & ~fg) : 0);
            size_t pos = HEADER_SIZE + channel * plane_size + col * 2;
            result[pos] = pixels >> 8;
            result[pos + 1] = pixels;
        }
    }
    *payload = result;
    result = NULL;
    ok = true;
done:
    free(result);
    free(columns);
    if (face) {
        FT_Done_Face(face);
    }
    if (library) {
        FT_Done_FreeType(library);
    }
    return ok;
}

bool coolled_render_json(const char *json, uint8_t **payload, size_t *length,
                         coolled_settings_t *settings)
{
    static const char *const colors[] = {
        "white", "red", "green", "blue", "yellow", "cyan", "magenta"
    };
    static const uint8_t color_values[] = {7, 4, 2, 1, 6, 3, 5};
    *payload = NULL;
    *length = 0;
    cJSON *root = parse_object(json);
    if (!root) return false;
    const cJSON *text = cJSON_GetObjectItemCaseSensitive(root, "text");
    const cJSON *font = cJSON_GetObjectItemCaseSensitive(root, "font");
    uint8_t color, shadow;
    int speed, brightness, font_size;
    bool valid = cJSON_IsString(text) &&
        (!font || (cJSON_IsString(font) && strcmp(font->valuestring, "embedded") == 0)) &&
        choice(root, "mode", modes, mode_values, 8, 1, &settings->mode) &&
        choice(root, "color", colors, color_values, 7, 2, &color) &&
        choice(root, "shadow-color", colors, color_values, 7, 0, &shadow) &&
        number(root, "speed", 127, 0, 255, &speed) &&
        number(root, "brightness", 255, 0, 255, &brightness) &&
        number(root, "font-size", 12, 1, 64, &font_size);
    if (!valid) {
        ESP_LOGE(TAG, "Invalid text command (text required; font must be 'embedded')");
        cJSON_Delete(root);
        return false;
    }
    settings->speed = speed;
    settings->brightness = brightness;
    bool ok = render(text->valuestring, font_size, color, shadow,
                     cJSON_HasObjectItem(root, "shadow-color"), payload, length);
    cJSON_Delete(root);
    return ok;
}

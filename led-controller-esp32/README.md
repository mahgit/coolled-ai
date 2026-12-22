# AWS IoT Core ESP-IDF client

This project connects an ESP32 to AWS IoT Core over MQTT/TLS using the device
certificate issued by `mqtt-broker`. It publishes an online status to
`devices/<thing-name>/telemetry` and subscribes to
`devices/<thing-name>/commands`, `devices/<thing-name>/commands/text` and
`devices/<thing-name>/commands/anim`, and `devices/<thing-name>/commands/control`.

The text topic accepts UTF-8 JSON, for example:

```json
{"text":"Hello","mode":"left","speed":127,"color":"green","shadow-color":"blue","font-size":12,"brightness":255}
```

`text` is required. The optional `mode` is `static` (default), `left`, `right`,
`up`, `down`, `snow`, `picture` or `laser`; `speed` and `brightness` are
integers from 0 to 255, defaulting to 127 and 255. `color` defaults to `green`.
It and the optional `shadow-color` accept `white`, `red`, `green`, `blue`,
`yellow`, `cyan` and `magenta`. Without `shadow-color` no shadow is drawn.
`font-size` defaults to 12 and must be 1–64. `font` may be omitted or set to
`embedded`; paths on the MQTT publisher are not accessible to the ESP32.
The firmware uses the font selected at build time.

### Control

Publish a UTF-8 JSON object to `devices/<thing-name>/commands/control`:

```json
{"speed":127,"brightness":50,"switch":1,"mode":"left"}
```

Specify one or more attributes; omitted settings are not changed. `speed` is
an integer from 0 to 255 (higher is faster). `brightness` is an integer
percentage from 0 to 100, converted to a device value from 0 to 255 by rounding
to nearest, with ties to even. This differs from the text and animation topics,
which use device brightness values directly. Zero brightness may not fully turn
the display off. `switch` is a number: zero turns the display off and any finite
nonzero value turns it on. `mode` is one of `static`, `left`, `right`, `up`,
`down`, `snow`, `picture` or `laser`.

All attributes are validated before sending; unknown attributes, duplicates,
invalid values and empty objects are rejected and logged. The JSON is limited
to 4096 bytes. When several settings are provided they are sent in the order
speed, brightness, switch, mode over one BLE connection. These commands do not
have device ACK verification; a successful write does not confirm the panel
applied them. Later text or animation messages can overwrite settings they send.

### Animation

Publish UTF-8 JSON to `devices/<thing-name>/commands/anim`:

```json
{"frames":["<base64 frame 1>","<base64 frame 2>"],"interval":512,"brightness":100}
```

`frames` is required and contains 1–32 frames in playback order. Each frame is
exactly 384 bytes, encoded as a standard Base64 string of 512 characters (no
padding). The JSON message is limited to 18,528 bytes. These firmware limits
bound ESP32 heap use; the device's actual capacity and available heap may be
lower. `interval` is an optional integer frame interval in milliseconds
(0–65535, default 512). `brightness` is an optional integer from 0 to 255,
defaulting to 100. The previous animation attribute `speed` is rejected; use
`interval` instead. The text topic's `speed` attribute is unchanged.

Each frame represents exactly 64×16 pixels, encoded as 128 bytes of R, then
128 of G, then 128 of B. Within each plane, columns go left to right; each
column is two bytes, top eight pixels first, with the top pixel in bit 7.
Each channel is either on or off, allowing black and seven colours. The ESP32
reorders frames into the colour-major format required by CoolLED; do not send
PNG bytes or pre-chunk the data. The following publisher-side example converts
PNG files to the JSON payload (requires Pillow). Transparent pixels are
composited over black and channels are thresholded at 128:

```python
import base64
import json
import sys
from PIL import Image

frames = []
for path in sys.argv[1:]:
    with Image.open(path) as image:
        image = image.convert("RGBA")
        if image.size != (64, 16):
            raise ValueError(f"{path}: expected 64x16")
        background = Image.new("RGBA", image.size, (0, 0, 0, 255))
        image = Image.alpha_composite(background, image).convert("RGB")
        pixels = image.load()
        frame = bytearray()
        for channel in range(3):
            for x in range(64):
                for y0 in (0, 8):
                    byte = 0
                    for y in range(y0, y0 + 8):
                        byte = (byte << 1) | (pixels[x, y][channel] >= 128)
                    frame.append(byte)
        frames.append(base64.b64encode(frame).decode("ascii"))
if not 1 <= len(frames) <= 32:
    raise ValueError("expected 1–32 PNG files")
print(json.dumps({"frames": frames, "interval": 512}, separators=(",", ":")))
```

Save the output and publish it as the MQTT payload. Animation sets panel-wide
brightness before the transfer, but does not send text MODE/SPEED settings. When advertisement
dimensions are available, a width other than 64 is rejected; otherwise a
64×16 colour panel is assumed.

The first device advertising a complete name starting with `CoolLED` is used.
The implemented protocol targets the 16-row, seven-colour CoolLEDX/basic
protocol tested in `test/hw_check.py`; M, U, UX and 536 families are rejected.
When the matching advertisement contains panel information, incompatible
height or colour type is rejected; otherwise a 16-row colour panel is assumed.
Text is limited to 255 Unicode characters, a rendered width of 4096 columns and
4096 bytes of JSON. Characters absent from the embedded font are rejected.
Text, animation and control messages share a queue (up to four waiting); failures,
insufficient memory and queue overflow are reported in the device log. Each
text or animation transfer subscribes to notifications, checks each chunk
acknowledgement, then disconnects; control commands do not subscribe for ACKs.

## Configure and flash

Install/activate ESP-IDF. 

Use a restrictive umask before running menuconfig or building, then set the
Wi-Fi SSID, Wi-Fi password, and three required AWS IoT file paths under
**LED Controller**:

```sh
umask 077
idf.py menuconfig
```

Required paths:

- Device metadata JSON produced by `mqtt-broker`, containing the endpoint and thing name.
- Client certificate PEM, containing the public key.
- Client private key PEM.
- A TrueType/OpenType font to embed. Use a font you are licensed to embed and
  distribute. 

Alternatively, `LED_FONT_PATH` overrides the menuconfig font path at build
time. Changing the file rebuilds the embedded font. The path is not a
runtime font selector.

The defaults target a **4MB flash** with a single **3MB application**
partition; there is no OTA slot. Existing `sdkconfig` files are not overridden
by `sdkconfig.defaults`: set **Serial flasher config > Flash size** to 4 MB,
**Partition Table > Custom partition table CSV** to `partitions.csv`, and
enable **Bluetooth > NimBLE** and size-oriented compiler optimization.
Confirm the physical flash capacity before
flashing. Changing partitions may require migrating data or erasing flash.
The build fails if the firmware and font exceed the application partition.
For reference, an ESP-IDF 6.3-dev build with the Ricty Diminished Discord font
and a nonempty Wi-Fi SSID produced a 3,032,400-byte application, leaving
113,328 bytes in the 3MB partition. Sizes vary with configuration and
credentials. BLE operation and available runtime heap still require testing
on the actual device.

There are no default certificate or key file names. Empty or missing paths
cause an error when building. After upgrading from the directory-based
configuration, set all three required file paths in menuconfig.

The server root CA path is optional. When it is empty, the ESP-IDF certificate
bundle verifies the server; enable **Component config > mbedTLS > Certificate
Bundle** and ensure the selected bundle includes the CA needed for your AWS
IoT endpoint (the full default bundle includes Amazon Root CA 1). Alternatively,
set the root CA path to an appropriate PEM, such as
[Amazon Root CA 1](https://www.amazontrust.com/repository/AmazonRootCA1.pem).

All paths entered in menuconfig can be absolute or relative. Relative paths,
including the individual certificate and key paths, are resolved against the
ESP-IDF project directory (`led-controller-esp32/`), **not** against the
shell's working directory. For example, if the
project is `/work/led-controller-esp32` and the certificate field is
`../iot-credentials/my-device.pem`, the resolved path is
`/work/iot-credentials/my-device.pem`. Menuconfig does not expand `~` or
environment variables.

Then build, flash, and monitor (optionally specify the serial port):

```sh
idf.py -p /dev/ttyUSB0 build flash monitor
```

Alternatively, explicitly specify the three required paths to `connect.sh`:

```sh
./connect.sh --device-json "$HOME/iot-credentials/esp32-001/device.json" \
  --certificate "$HOME/iot-credentials/esp32-001/certificate.pem" \
  --private-key "$HOME/iot-credentials/esp32-001/private.key" \
  --port /dev/ttyUSB0
```

Add `--root-ca FILE` to use a specific root CA instead of the bundle.
These script options override the menuconfig file paths; omitting `--root-ca`
selects the bundle even if a CA path is saved in menuconfig. Relative paths passed
to `connect.sh` are resolved against the shell's current working directory. Its
`--menuconfig` option remains available and also requires the three paths. The
script uses a separate `build-connect/` directory, so its overrides do not affect
a subsequent direct `idf.py build`.

CMake reads the device endpoint and thing name from `device.json` and embeds
the device certificate, private key, and selected server trust material into
the firmware.
`connect.sh` sets a restrictive umask automatically. Keep the project and its
build directories private. Do not commit credentials, `sdkconfig`, or firmware images.
The Wi-Fi password is stored in the ignored local `sdkconfig` file.

The attached AWS IoT policy must authorize the thing-name client ID and the
publish/subscribe topics above. Existing AWS IoT policies are not changed
automatically; add subscribe and receive permission for the `/commands/text`,
`/commands/anim` and `/commands/control` topics before using them.

The protocol framing test can be run on the host without hardware:

```sh
cc -std=c11 -Wall -Wextra -Werror -I main main/coolled_protocol.c \
  tests/test_coolled_protocol.c -o /tmp/coolled-protocol-test
/tmp/coolled-protocol-test
cc -std=c11 -Wall -Wextra -Werror -I main main/coolled_mqtt.c \
  tests/test_coolled_mqtt.c -o /tmp/coolled-mqtt-test
/tmp/coolled-mqtt-test
```

On Linux, after ESP-IDF has downloaded the managed components, the JSON and
rendering test can be run with the selected Japanese-capable font and the
system FreeType runtime:

```sh
export LED_FONT_PATH=/path/to/font.ttf
cc -std=gnu11 -Wall -Wextra -Werror -I tests/host -I main \
  -I managed_components/espressif__freetype/freetype/include \
  -I managed_components/espressif__cjson/cJSON \
  "-DTEST_FONT_PATH=\"$LED_FONT_PATH\"" tests/host/font.S main/coolled.c \
  tests/test_coolled_render.c managed_components/espressif__cjson/cJSON/cJSON.c \
  -l:libfreetype.so.6 -lm -o /tmp/coolled-render-test
/tmp/coolled-render-test
```

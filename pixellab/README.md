# Exporting CoolLED animation JSON

Convert one or more already reduced 64×16 PNG frames to JSON. List files in
playback order; the default frame interval is 512 ms:

```sh
uv run python animation_to_json.py frame-01.png frame-02.png \
  --interval 250 --output animation.json
```

Alternatively, put one image path per line in a UTF-8 list file, then pass it
with `--list`. Relative image paths are resolved from the list file's directory;
blank lines and lines starting with `#` are ignored:

```text
frame-01.png
frame-02.png
```

```sh
uv run python animation_to_json.py --list frames.txt --output animation.json
```

Omit `--output` to write the JSON to standard output. The script accepts 1–32
PNG files, composites transparency over black, and thresholds each RGB channel
at 128 to match the firmware payload format. Pillow is provided by the root
uv workspace dependencies. The JSON uses the `interval` field for the frame
delay.

The current ESP32 receiver reads this value from `speed`, not `interval`. Since
this script emits `interval` only, the receiver will use its default 512 ms
until its JSON handling is updated.

## Running the Lambda pipeline locally

`lambda_local.py` runs the same processing as `lambda_handler.py` (text prompts →
first frame → animation → 64×16 panel frames → MQTT JSON) and writes the
verification files to a directory instead of S3. The file names are fixed, so each
run overwrites the previous one. `PIXELLAB_API_KEY` is read from the environment or
`.env`.

```sh
uv run python lambda_local.py "red car" --action "drives to the right" \
  --frames 8 --output-dir out
```

This writes `first-frame.png`, `animation-original.gif`, `animation-panel.gif` and
`animation.json` (the MQTT payload) under `out/`.
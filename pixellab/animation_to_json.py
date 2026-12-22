"""Convert 64x16 PNG frames to the CoolLED animation MQTT JSON payload."""

from __future__ import annotations

import argparse
import base64
import json
import sys
from pathlib import Path

from PIL import Image

PANEL_SIZE = (64, 16)
MIN_FRAMES = 1
MAX_FRAMES = 32
DEFAULT_INTERVAL = 512
MAX_INTERVAL = 65535


def encode_image(image: Image.Image) -> str:
    """Encode one 64x16 image as a base64 CoolLED RGB-plane frame."""
    if image.size != PANEL_SIZE:
        raise ValueError(f"expected 64x16, got {image.width}x{image.height}")

    rgba_image = image.convert("RGBA")
    background = Image.new("RGBA", PANEL_SIZE, (0, 0, 0, 255))
    rgb_image = Image.alpha_composite(background, rgba_image).convert("RGB")

    pixels = rgb_image.load()
    frame = bytearray()
    for channel in range(3):
        for x in range(PANEL_SIZE[0]):
            for y0 in (0, 8):
                byte = 0
                for y in range(y0, y0 + 8):
                    byte = (byte << 1) | (pixels[x, y][channel] >= 128)
                frame.append(byte)
    return base64.b64encode(frame).decode("ascii")


def encode_frame(path: Path) -> str:
    """Encode one 64x16 PNG as a base64 CoolLED RGB-plane frame."""
    with Image.open(path) as opened_image:
        if opened_image.format != "PNG":
            raise ValueError(f"{path}: expected a PNG image")
        if opened_image.size != PANEL_SIZE:
            raise ValueError(f"{path}: expected 64x16, got {opened_image.width}x{opened_image.height}")
        return encode_image(opened_image)


def read_image_list(list_path: Path) -> list[Path]:
    """Read one image path per line; relative entries are based on the list file."""
    try:
        lines = list_path.read_text(encoding="utf-8-sig").splitlines()
    except (OSError, UnicodeError) as error:
        raise ValueError(f"cannot read image list {list_path}: {error}") from error

    image_paths = []
    for line in lines:
        entry = line.strip()
        if not entry or entry.startswith("#"):
            continue
        path = Path(entry)
        if not path.is_absolute():
            path = list_path.parent / path
        image_paths.append(path)
    return image_paths


def validate_payload_limits(frame_count: int, interval: int) -> None:
    if not MIN_FRAMES <= frame_count <= MAX_FRAMES:
        raise ValueError(f"expected 1–32 PNG files, got {frame_count}")
    if not 0 <= interval <= MAX_INTERVAL:
        raise ValueError("interval must be an integer from 0 to 65535")


def create_payload(image_paths: list[Path], interval: int = DEFAULT_INTERVAL) -> dict[str, object]:
    """Create the JSON-compatible payload after validating firmware limits."""
    validate_payload_limits(len(image_paths), interval)
    return {"frames": [encode_frame(path) for path in image_paths], "interval": interval}


def create_payload_from_images(
    images: list[Image.Image], interval: int = DEFAULT_INTERVAL
) -> dict[str, object]:
    """Create the payload from in-memory 64x16 images."""
    validate_payload_limits(len(images), interval)
    return {"frames": [encode_image(image) for image in images], "interval": interval}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "images",
        nargs="*",
        type=Path,
        help="PNG frames in playback order (use --list instead to read paths from a file)",
    )
    parser.add_argument(
        "--list",
        type=Path,
        help="UTF-8 file containing one PNG path per line; relative paths use the list file's directory",
    )
    parser.add_argument(
        "--interval",
        type=int,
        default=DEFAULT_INTERVAL,
        help=f"Frame interval in milliseconds, 0–{MAX_INTERVAL} (default: {DEFAULT_INTERVAL})",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        help="Output JSON file (default: write to stdout)",
    )
    args = parser.parse_args()

    if bool(args.images) == (args.list is not None):
        parser.error("provide PNG paths as arguments or use --list FILE, but not both")

    try:
        image_paths = read_image_list(args.list) if args.list is not None else args.images
        payload = create_payload(image_paths, args.interval)
    except ValueError as error:
        parser.error(str(error))

    output = json.dumps(payload, separators=(",", ":")) + "\n"
    if args.output is None or args.output == Path("-"):
        sys.stdout.write(output)
    else:
        args.output.write_text(output, encoding="utf-8")


if __name__ == "__main__":
    main()

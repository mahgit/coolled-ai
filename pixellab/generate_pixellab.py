"""Generate PixelLab pixel art and a CoolLED-compatible image."""

from __future__ import annotations

import argparse
import base64
import binascii
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from io import BytesIO
from pathlib import Path
from typing import Literal

from PIL import Image, ImageColor, ImageOps

from image_size import format_size, parse_size, validate_size

from dotenv import load_dotenv
load_dotenv()

API_URL = "https://api.pixellab.ai/v2"
SOURCE_SIZE = (256, 64)
PANEL_SIZE = (64, 16)
ImageModel = Literal["pro", "pixen", "pixflux", "bitforge"]
IMAGE_MODELS = ("pro", "pixen", "pixflux", "bitforge")
PALETTE = [
    "#000000", "#ff0000", "#00ff00", "#0000ff",
    "#ffff00", "#00ffff", "#ff00ff", "#ffffff",
]


def request_json(
    path: str, api_key: str, body: dict[str, object] | None = None
) -> dict:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = urllib.request.Request(
        API_URL + path,
        data=data,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            result = json.load(response)
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace").replace(api_key, "[redacted]")
        raise RuntimeError(f"PixelLab HTTP {error.code}: {detail}") from None
    except urllib.error.URLError as error:
        raise RuntimeError(f"PixelLab connection failed: {error.reason}") from error
    if not isinstance(result, dict):
        raise RuntimeError("PixelLab returned a non-object JSON response.")
    return result


def decode_image(encoded: str) -> Image.Image:
    if encoded.startswith("data:"):
        try:
            encoded = encoded.split(",", maxsplit=1)[1]
        except IndexError as error:
            raise RuntimeError("PixelLab returned an invalid image data URI.") from error
    try:
        image_bytes = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError) as error:
        raise RuntimeError("PixelLab returned invalid base64 image data.") from error
    try:
        with Image.open(BytesIO(image_bytes)) as image:
            image.load()
            return image.copy()
    except OSError as error:
        raise RuntimeError("PixelLab returned invalid image data.") from error


def wait_for_images(api_key: str, job_id: str, timeout: float = 600) -> list[Image.Image]:
    deadline = time.monotonic() + timeout
    path = "/background-jobs/" + urllib.parse.quote(job_id, safe="")
    while time.monotonic() < deadline:
        result = request_json(path, api_key)
        status = result.get("status")
        if status == "completed":
            last_response = result.get("last_response")
            images = last_response.get("images") if isinstance(last_response, dict) else None
            if not isinstance(images, list) or not images:
                raise RuntimeError("PixelLab completed without an image in last_response.images.")
            decoded = []
            for index, image in enumerate(images, start=1):
                encoded = image.get("base64") if isinstance(image, dict) else None
                if not isinstance(encoded, str):
                    raise RuntimeError(f"PixelLab returned image {index} without base64 data.")
                decoded.append(decode_image(encoded))
            return decoded
        if status == "failed":
            raise RuntimeError(f"PixelLab job failed: {result.get('last_response')}")
        if status != "processing":
            raise RuntimeError(f"Unexpected PixelLab job status: {status!r}")
        time.sleep(min(5, max(0, deadline - time.monotonic())))
    raise TimeoutError(f"PixelLab job {job_id} did not complete within {timeout:g}s.")


def panel_image(image: Image.Image, output_size: tuple[int, int] = PANEL_SIZE) -> Image.Image:
    validate_size(output_size)
    rgba = image.convert("RGBA")
    background = Image.new("RGBA", rgba.size, (0, 0, 0, 255))
    opaque = Image.alpha_composite(background, rgba).convert("RGB")
    resized = ImageOps.fit(opaque, output_size, method=Image.Resampling.NEAREST)
    threshold = [0 if value < 128 else 255 for value in range(256)]
    return Image.merge("RGB", tuple(channel.point(threshold) for channel in resized.split()))


def validate_pixflux_size(api_size: tuple[int, int]) -> None:
    if not (
        16 <= api_size[0] <= 400
        and 16 <= api_size[1] <= 400
        and 1024 <= api_size[0] * api_size[1] <= 160000
    ):
        raise ValueError(
            "Pixflux requires sides from 16 to 400 pixels and an area from 1024 to 160000 pixels."
        )


def validate_generation_size(api_size: tuple[int, int], model: ImageModel) -> None:
    if model == "pro":
        if not (16 <= api_size[0] <= 792 and 16 <= api_size[1] <= 688):
            raise ValueError("PixelLab Pro image sides must be at least 16 and at most 792x688.")
    elif model == "pixflux":
        validate_pixflux_size(api_size)
    elif model == "pixen":
        width, height = api_size
        if not (
            16 <= width <= 768 and 16 <= height <= 768
            and width % 4 == 0 and height % 4 == 0
            and width * height <= 512 * 512
            and (min(width, height) >= 32 or width == height)
        ):
            raise ValueError(
                "Pixen requires sides from 16 to 768, divisible by 4, area at most 512x512, "
                "and a square image if either side is below 32."
            )
    elif model == "bitforge":
        if not all(16 <= side <= 200 for side in api_size):
            raise ValueError("Bitforge requires image sides from 16 to 200 pixels.")
    else:
        raise ValueError(f"Unknown PixelLab image model: {model!r}.")


def request_images(
    prompt: str,
    api_key: str,
    seed: int | None = None,
    *,
    api_size: tuple[int, int] = SOURCE_SIZE,
    model: ImageModel = "pro",
) -> list[Image.Image]:
    """Generate images with PixelLab and return them in memory."""
    if not prompt.strip():
        raise ValueError("Prompt must not be empty.")
    if not api_key.strip():
        raise ValueError("PIXELLAB_API_KEY is missing or empty.")
    validate_generation_size(api_size, model)
    body: dict[str, object] = {
        "description": prompt,
        "image_size": {"width": api_size[0], "height": api_size[1]},
        "no_background": False,
    }
    if model == "pro":
        body["target_palette"] = {"colors": PALETTE}
    elif model in ("pixflux", "bitforge"):
        palette = Image.new("RGB", (len(PALETTE), 1))
        palette.putdata([ImageColor.getrgb(color) for color in PALETTE])
        palette_buffer = BytesIO()
        palette.save(palette_buffer, format="PNG")
        body["color_image"] = {
            "type": "base64",
            "base64": base64.b64encode(palette_buffer.getvalue()).decode("ascii"),
            "format": "png",
        }
    if seed is not None:
        body["seed"] = seed
    if model == "pro":
        result = request_json("/generate-image-v2", api_key, body)
        job_id = result.get("background_job_id")
        if not isinstance(job_id, str) or not job_id:
            raise RuntimeError("PixelLab did not return a background job ID.")
        print(f"PixelLab job: {job_id}; initial usage: {result.get('usage')}", flush=True)
        images = wait_for_images(api_key, job_id)
    else:
        if model == "pixen":
            print("Pixen does not support a forced palette; panel colors are converted after generation.", flush=True)
        result = request_json(f"/create-image-{model}", api_key, body)
        image_data = result.get("image")
        encoded = image_data.get("base64") if isinstance(image_data, dict) else None
        if not isinstance(encoded, str):
            raise RuntimeError("PixelLab returned an image without base64 data.")
        print(f"PixelLab image usage: {result.get('usage')}", flush=True)
        images = [decode_image(encoded)]
    return images


def generate(
    prompt: str,
    output_dir: Path,
    api_key: str,
    seed: int | None = None,
    *,
    api_size: tuple[int, int] = SOURCE_SIZE,
    output_size: tuple[int, int] = PANEL_SIZE,
    model: ImageModel = "pro",
) -> None:
    validate_size(output_size)
    images = request_images(prompt, api_key, seed, api_size=api_size, model=model)

    output_dir.mkdir(parents=True, exist_ok=True)
    for index, image in enumerate(images, start=1):
        suffix = "" if index == 1 else f"-{index:02d}"
        original_path = output_dir / f"pixellab-original{suffix}.png"
        image.save(original_path, format="PNG")
        print(f"Saved original {image.width}x{image.height}: {original_path}")
        if image.size != api_size:
            print(
                f"Warning: PixelLab returned {image.width}x{image.height}, not "
                f"{format_size(api_size)}; the panel image may be center-cropped."
            )
        output_path = output_dir / f"pixellab-{format_size(output_size)}{suffix}.png"
        panel_image(image, output_size).save(output_path, format="PNG")
        print(f"Saved {format_size(output_size)} panel image: {output_path}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prompt", help="Description of the image to generate")
    parser.add_argument("--output-dir", type=Path, default=Path("."))
    parser.add_argument("--seed", type=int, help="Optional non-negative seed")
    parser.add_argument("--api-size", type=parse_size, default=SOURCE_SIZE, help="PixelLab image size (default: 256x64)")
    parser.add_argument("--output-size", type=parse_size, default=PANEL_SIZE, help="Panel image size (default: 64x16)")
    parser.add_argument("--with-model", choices=IMAGE_MODELS, default="pro", help="Image generation model (default: pro)")
    args = parser.parse_args()
    if args.seed is not None and args.seed < 0:
        parser.error("--seed must be non-negative")
    generate(
        args.prompt, args.output_dir, os.environ.get("PIXELLAB_API_KEY", ""), args.seed,
        api_size=args.api_size, output_size=args.output_size, model=args.with_model,
    )


if __name__ == "__main__":
    main()

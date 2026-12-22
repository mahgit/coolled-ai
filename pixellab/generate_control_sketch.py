"""Generate a 64x16, seven-color CoolLED image with Bedrock Control Sketch."""

from __future__ import annotations

import argparse
import base64
import binascii
import json
import math
from io import BytesIO
from pathlib import Path

import boto3
from PIL import Image, ImageOps

from image_size import parse_size

from dotenv import load_dotenv
load_dotenv()

MODEL_ID = "us.stability.stable-image-control-sketch-v1:0"
PANEL_SIZE = (64, 16)
MIN_IMAGE_SIDE = 64
MIN_ASPECT_RATIO = 1 / 2.5
MAX_ASPECT_RATIO = 2.5
MAX_INPUT_PIXELS = 9_437_184
BLACK = (0, 0, 0)


def _fit_model_input(
    base_image: Image.Image,
    padding_color: tuple[int, int, int],
) -> Image.Image:
    """Pad an image to Control Sketch's minimum dimensions and aspect ratio."""
    width, height = base_image.size
    scale = max(1.0, MIN_IMAGE_SIDE / width, MIN_IMAGE_SIDE / height)
    scaled_width = max(MIN_IMAGE_SIDE, math.ceil(width * scale))
    scaled_height = max(MIN_IMAGE_SIDE, math.ceil(height * scale))
    model_width = scaled_width
    model_height = scaled_height

    if model_width / model_height > MAX_ASPECT_RATIO:
        model_height = math.ceil(model_width / MAX_ASPECT_RATIO)
    elif model_width / model_height < MIN_ASPECT_RATIO:
        model_width = math.ceil(model_height * MIN_ASPECT_RATIO)

    if model_width * model_height > MAX_INPUT_PIXELS:
        raise ValueError(
            f"Model input is too large ({model_width}x{model_height}; "
            f"maximum {MAX_INPUT_PIXELS} pixels)."
        )

    scaled_image = base_image.resize(
        (scaled_width, scaled_height),
        Image.Resampling.NEAREST,
    )
    canvas = Image.new("RGB", (model_width, model_height), padding_color)
    left = (model_width - scaled_width) // 2
    top = (model_height - scaled_height) // 2
    canvas.paste(scaled_image, (left, top))
    return canvas


def create_model_input(
    input_size: tuple[int, int] = PANEL_SIZE,
    sketch_path: Path | None = None,
) -> Image.Image:
    """Create a blank canvas or prepare a supplied sketch for Control Sketch."""
    width, height = input_size
    if width <= 0 or height <= 0:
        raise ValueError("Input width and height must be positive.")

    if sketch_path is None:
        base_image = Image.new("RGB", input_size, BLACK)
        return _fit_model_input(base_image, BLACK)

    with Image.open(sketch_path) as opened_image:
        rgba_image = opened_image.convert("RGBA")
        white_background = Image.new("RGBA", rgba_image.size, (255, 255, 255, 255))
        opaque_image = Image.alpha_composite(white_background, rgba_image).convert("RGB")

    fitted_sketch = ImageOps.contain(
        opaque_image,
        input_size,
        method=Image.Resampling.NEAREST,
    )
    base_image = Image.new("RGB", input_size, (255, 255, 255))
    left = (width - fitted_sketch.width) // 2
    top = (height - fitted_sketch.height) // 2
    base_image.paste(fitted_sketch, (left, top))
    return _fit_model_input(base_image, (255, 255, 255))


def crop_resize_and_quantize(
    image: Image.Image,
    output_size: tuple[int, int] = PANEL_SIZE,
) -> Image.Image:
    """Center-crop to the requested ratio, resize, and map each channel to one bit."""
    output_width, output_height = output_size
    if output_width <= 0 or output_height <= 0:
        raise ValueError("Output width and height must be positive.")
    output_aspect_ratio = output_width / output_height

    width, height = image.size
    if width / height > output_aspect_ratio:
        crop_width = round(height * output_aspect_ratio)
        left = (width - crop_width) // 2
        image = image.crop((left, 0, left + crop_width, height))
    else:
        crop_height = round(width / output_aspect_ratio)
        top = (height - crop_height) // 2
        image = image.crop((0, top, width, top + crop_height))

    image = image.convert("RGB").resize(output_size, Image.Resampling.LANCZOS)
    threshold = [0 if value < 128 else 255 for value in range(256)]
    channels = [channel.point(threshold) for channel in image.split()]
    return Image.merge("RGB", channels)


def generate(
    prompt: str,
    output_path: Path,
    *,
    region: str = "us-west-2",
    control_strength: float | None = None,
    seed: int | None = None,
    input_size: tuple[int, int] = PANEL_SIZE,
    output_size: tuple[int, int] = PANEL_SIZE,
    sketch_path: Path | None = None,
    negative_prompt: str | None = None,
) -> None:
    if not prompt.strip():
        raise ValueError("Prompt must not be empty.")
    if control_strength is None:
        control_strength = 0.7 if sketch_path is not None else 0.0
    if not 0.0 <= control_strength <= 1.0:
        raise ValueError("control_strength must be between 0.0 and 1.0.")

    sketch_buffer = BytesIO()
    create_model_input(input_size, sketch_path).save(sketch_buffer, format="PNG")
    sketch_base64 = base64.b64encode(sketch_buffer.getvalue()).decode("ascii")

    request_body: dict[str, object] = {
        "image": sketch_base64,
        "prompt": prompt,
        "control_strength": control_strength,
        "style_preset": "pixel-art",
        "output_format": "png",
    }
    if negative_prompt and negative_prompt.strip():
        request_body["negative_prompt"] = negative_prompt
    if seed is not None:
        request_body["seed"] = seed

    if sketch_path is None:
        print(
            "Warning: the black base image provides no composition guidance; "
            "object counts and placement may vary. Use --sketch for tighter control."
        )

    client = boto3.client("bedrock-runtime", region_name=region)
    response = client.invoke_model(
        modelId=MODEL_ID,
        contentType="application/json",
        accept="application/json",
        body=json.dumps(request_body),
    )
    result: dict[str, object] = json.loads(response["body"].read())

    finish_reasons = result.get("finish_reasons")
    if isinstance(finish_reasons, list):
        failures = [reason for reason in finish_reasons if reason is not None]
        if failures:
            raise RuntimeError(f"Bedrock image generation failed: {failures}")

    images = result.get("images")
    if not isinstance(images, list) or not images or not isinstance(images[0], str):
        raise RuntimeError("Bedrock response did not contain a generated image.")

    try:
        image_bytes = base64.b64decode(images[0], validate=True)
    except (binascii.Error, ValueError) as error:
        raise RuntimeError("Bedrock returned invalid base64 image data.") from error

    with Image.open(BytesIO(image_bytes)) as generated_image:
        panel_image = crop_resize_and_quantize(generated_image, output_size)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    panel_image.save(output_path, format="PNG")
    print(f"Saved {output_size[0]}x{output_size[1]} image to {output_path}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate a seven-color image using Bedrock Control Sketch."
    )
    parser.add_argument("prompt", help="Description of the image to generate")
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("coolled-64x16.png"),
        help="Output PNG path (default: coolled-64x16.png)",
    )
    parser.add_argument("--region", default="us-west-2", help="AWS Region")
    parser.add_argument(
        "--input-size",
        type=parse_size,
        default=PANEL_SIZE,
        metavar="WIDTHxHEIGHT",
        help="Resolution of the black base canvas (default: 64x16)",
    )
    parser.add_argument(
        "--sketch",
        type=Path,
        help="Optional line sketch image to guide the composition",
    )
    parser.add_argument(
        "--output-size",
        type=parse_size,
        default=PANEL_SIZE,
        metavar="WIDTHxHEIGHT",
        help="Resolution of the saved image (default: 64x16)",
    )
    parser.add_argument(
        "--control-strength",
        type=float,
        help="Sketch influence from 0.0 to 1.0 (default: 0.7 with --sketch, otherwise 0.0)",
    )
    parser.add_argument(
        "--negative-prompt",
        help="Elements to avoid, for example 'multiple cars, collage, repeated objects'",
    )
    parser.add_argument("--seed", type=int, help="Optional seed for repeatable output")
    args = parser.parse_args()

    generate(
        args.prompt,
        args.output,
        region=args.region,
        control_strength=args.control_strength,
        seed=args.seed,
        input_size=args.input_size,
        output_size=args.output_size,
        sketch_path=args.sketch,
        negative_prompt=args.negative_prompt,
    )


if __name__ == "__main__":
    main()

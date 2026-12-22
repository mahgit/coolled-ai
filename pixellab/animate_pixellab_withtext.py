"""Generate a PixelLab animation from a text description and an action."""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from PIL import Image

from animate_pixellab import animate, validate_animation_size
from generate_pixellab import (
    IMAGE_MODELS, PANEL_SIZE, SOURCE_SIZE, ImageModel, generate, validate_generation_size,
)
from image_size import parse_size, validate_size

from dotenv import load_dotenv
load_dotenv()

DEFAULT_OUTPUT_DIR = Path("pixellab-text-animation")


def validate_text_animation_request(
    prompt: str,
    action: str,
    api_key: str,
    *,
    frame_count: int,
    seed: int | None,
    api_size: tuple[int, int],
    output_size: tuple[int, int],
    model: ImageModel,
) -> None:
    if not api_key.strip():
        raise ValueError("PIXELLAB_API_KEY is missing or empty.")
    if not prompt.strip():
        raise ValueError("Prompt must not be empty.")
    if not action.strip() or len(action) > 1000:
        raise ValueError("Action must contain 1 to 1000 characters.")
    if frame_count < 4 or frame_count > 16 or frame_count % 2:
        raise ValueError("frame_count must be an even number from 4 to 16.")
    if seed is not None and seed < 0:
        raise ValueError("seed must be non-negative.")
    validate_animation_size(api_size, frame_count)
    validate_size(output_size)
    validate_generation_size(api_size, model)


def animate_with_text(
    prompt: str,
    action: str,
    output_dir: Path,
    api_key: str,
    *,
    frame_count: int = 8,
    seed: int | None = None,
    api_size: tuple[int, int] = SOURCE_SIZE,
    output_size: tuple[int, int] = PANEL_SIZE,
    output_gif: bool = False,
    model: ImageModel = "pro",
) -> list[Image.Image]:
    validate_text_animation_request(
        prompt, action, api_key, frame_count=frame_count, seed=seed,
        api_size=api_size, output_size=output_size, model=model,
    )
    initial_dir = output_dir / "first-frame"
    generate(
        prompt, initial_dir, api_key, seed, api_size=api_size,
        output_size=output_size, model=model,
    )
    return animate(
        initial_dir / "pixellab-original.png",
        output_dir,
        api_key,
        action=action,
        frame_count=frame_count,
        seed=seed,
        output_size=output_size,
        output_gif=output_gif,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prompt", help="Description of the image to generate")
    parser.add_argument("--action", required=True, help="Description of the motion")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--frames", type=int, default=8, help="Even frame count from 4 to 16")
    parser.add_argument("--seed", type=int, help="Optional non-negative seed for both stages")
    parser.add_argument("--api-size", type=parse_size, default=SOURCE_SIZE, help="PixelLab image size (default: 256x64)")
    parser.add_argument("--output-size", type=parse_size, default=PANEL_SIZE, help="Panel frame size (default: 64x16)")
    parser.add_argument("--with-animate-gif", action="store_true", help="Save original and panel animated GIFs")
    parser.add_argument("--with-model", choices=IMAGE_MODELS, default="pro", help="Image generation model (default: pro)")
    args = parser.parse_args()
    animate_with_text(
        args.prompt,
        args.action,
        args.output_dir,
        os.environ.get("PIXELLAB_API_KEY", ""),
        frame_count=args.frames,
        seed=args.seed,
        api_size=args.api_size,
        output_size=args.output_size,
        output_gif=args.with_animate_gif,
        model=args.with_model,
    )


if __name__ == "__main__":
    main()

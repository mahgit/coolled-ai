"""Generate a PixelLab animation from an existing image."""

from __future__ import annotations

import argparse
import base64
import os
import time
import urllib.parse
from io import BytesIO
from pathlib import Path

from PIL import Image

from generate_pixellab import PANEL_SIZE, decode_image, panel_image, request_json
from image_size import format_size, parse_size, validate_size

from dotenv import load_dotenv
load_dotenv()

DEFAULT_INPUT = Path("pixellab-output/pixellab-original.png")
DEFAULT_OUTPUT_DIR = Path("pixellab-animation")
DEFAULT_ACTION = (
    "The red car moves smoothly from the left to the right across the scene. "
    "Keep the camera and background completely still. Preserve the same car, "
    "its shape, red color, size, and pixel-art style in every frame."
)


def wait_for_frames(api_key: str, job_id: str, timeout: float = 600) -> list[Image.Image]:
    deadline = time.monotonic() + timeout
    path = "/background-jobs/" + urllib.parse.quote(job_id, safe="")
    while time.monotonic() < deadline:
        result = request_json(path, api_key)
        status = result.get("status")
        if status == "completed":
            last_response = result.get("last_response")
            images = last_response.get("images") if isinstance(last_response, dict) else None
            if not isinstance(images, list) or not images:
                raise RuntimeError("PixelLab completed without animation frames.")
            frames: list[Image.Image] = []
            for index, frame_data in enumerate(images):
                if not isinstance(frame_data, dict) or not isinstance(frame_data.get("base64"), str):
                    raise RuntimeError(f"PixelLab returned invalid animation frame {index + 1}.")
                frames.append(decode_image(frame_data["base64"]))
            return frames
        if status == "failed":
            raise RuntimeError(f"PixelLab animation job failed: {result.get('last_response')}")
        if status != "processing":
            raise RuntimeError(f"Unexpected PixelLab job status: {status!r}")
        time.sleep(min(3, max(0, deadline - time.monotonic())))
    raise TimeoutError(f"PixelLab job {job_id} did not complete within {timeout:g}s.")


def validate_animation_size(api_size: tuple[int, int], frame_count: int) -> None:
    validate_size(api_size)
    if max(api_size) > 256:
        raise ValueError("PixelLab Animate with Text V3 supports images up to 256x256.")
    if api_size[0] * api_size[1] * frame_count > 524288:
        raise ValueError("PixelLab animation size and frame count exceed the 524288 pixel budget.")


def request_animation(
    first_frame: Image.Image,
    api_key: str,
    *,
    action: str = DEFAULT_ACTION,
    frame_count: int = 8,
    seed: int | None = None,
) -> list[Image.Image]:
    """Animate an in-memory first frame with PixelLab and return the frames."""
    if not api_key.strip():
        raise ValueError("PIXELLAB_API_KEY is missing or empty.")
    if not action.strip():
        raise ValueError("Action must not be empty.")
    if frame_count < 4 or frame_count > 16 or frame_count % 2:
        raise ValueError("frame_count must be an even number from 4 to 16.")
    validate_animation_size(first_frame.size, frame_count)
    image_buffer = BytesIO()
    first_frame.convert("RGBA").save(image_buffer, format="PNG")

    body: dict[str, object] = {
        "first_frame": {
            "type": "base64",
            "base64": base64.b64encode(image_buffer.getvalue()).decode("ascii"),
            "format": "png",
        },
        "action": action,
        "frame_count": frame_count,
        "no_background": False,
    }
    if seed is not None:
        if seed < 0:
            raise ValueError("seed must be non-negative.")
        body["seed"] = seed

    result = request_json("/animate-with-text-v3", api_key, body)
    job_id = result.get("background_job_id")
    if not isinstance(job_id, str) or not job_id:
        raise RuntimeError("PixelLab did not return an animation job ID.")
    print(
        f"PixelLab animation job: {job_id}; initial usage: {result.get('usage')}",
        flush=True,
    )
    frames = wait_for_frames(api_key, job_id)
    if not frames:
        raise RuntimeError("PixelLab returned no animation frames.")
    frame_size = frames[0].size
    if any(frame.size != frame_size for frame in frames):
        raise RuntimeError("PixelLab returned animation frames with inconsistent sizes.")
    return frames


def animate(
    input_path: Path,
    output_dir: Path,
    api_key: str,
    *,
    action: str = DEFAULT_ACTION,
    frame_count: int = 8,
    seed: int | None = None,
    output_size: tuple[int, int] = PANEL_SIZE,
    output_gif: bool = False,
) -> list[Image.Image]:
    if not api_key.strip():
        raise ValueError("PIXELLAB_API_KEY is missing or empty.")
    if not action.strip():
        raise ValueError("Action must not be empty.")
    if frame_count < 4 or frame_count > 16 or frame_count % 2:
        raise ValueError("frame_count must be an even number from 4 to 16.")
    validate_size(output_size)
    if not input_path.is_file():
        raise FileNotFoundError(f"Input image not found: {input_path}")

    with Image.open(input_path) as image:
        first_frame = image.convert("RGBA")
    frames = request_animation(
        first_frame, api_key, action=action, frame_count=frame_count, seed=seed
    )
    frame_size = frames[0].size

    original_dir = output_dir / f"original_{format_size(frame_size)}"
    original_dir.mkdir(parents=True, exist_ok=True)
    panel_frames: list[Image.Image] = []
    for index, frame in enumerate(frames, start=1):
        filename = f"frame-{index:02}.png"
        frame.save(original_dir / filename, format="PNG")
        panel_frame = panel_image(frame, output_size)
        panel_frame.save(output_dir / filename, format="PNG")
        panel_frames.append(panel_frame)

    print(f"Saved {len(frames)} frames at {frame_size[0]}x{frame_size[1]} to {original_dir}")
    print(f"Saved {len(panel_frames)} {format_size(output_size)} panel frames to {output_dir}")
    if output_gif:
        duration_ms = 250
        frames[0].save(
            original_dir / "pixellab-animation.gif",
            save_all=True,
            append_images=frames[1:],
            duration=duration_ms,
            loop=0,
            optimize=False,
        )
        panel_gif_path = output_dir / f"pixellab-animation-{format_size(output_size)}.gif"
        panel_frames[0].save(
            panel_gif_path,
            save_all=True,
            append_images=panel_frames[1:],
            duration=duration_ms,
            loop=0,
            optimize=False,
        )
        print(f"Saved {format_size(output_size)} panel animation to {panel_gif_path}")
    return frames


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--action", default=DEFAULT_ACTION)
    parser.add_argument("--frames", type=int, default=8, help="Even frame count from 4 to 16")
    parser.add_argument("--seed", type=int, help="Optional non-negative seed")
    parser.add_argument("--output-size", type=parse_size, default=PANEL_SIZE, help="Panel frame size (default: 64x16)")
    parser.add_argument("--with-animate-gif", action="store_true", help="Save original and panel animated GIFs")
    args = parser.parse_args()
    animate(
        args.input,
        args.output_dir,
        os.environ.get("PIXELLAB_API_KEY", ""),
        action=args.action,
        frame_count=args.frames,
        seed=args.seed,
        output_size=args.output_size,
        output_gif=args.with_animate_gif,
    )


if __name__ == "__main__":
    main()

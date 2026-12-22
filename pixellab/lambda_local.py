"""Run the Lambda pipeline locally and save the verification files to a directory.

Same processing as lambda_handler.py (text prompts -> first frame -> animation ->
64x16 panel frames -> MQTT JSON), but the outputs are written under --output-dir
with fixed names instead of S3, overwriting the previous run:

    first-frame.png, animation-original.gif, animation-panel.gif, animation.json
"""

from __future__ import annotations

import argparse
from pathlib import Path

from animation_to_json import DEFAULT_INTERVAL
from generate_pixellab import IMAGE_MODELS
from image_size import format_size
from lambda_handler import (
    DEFAULT_FRAME_COUNT, AnimationRequest, build_debug_files, create_animation, get_api_key,
)

DEFAULT_OUTPUT_DIR = Path("pixellab-lambda-output")


def save_local_outputs(output_dir: Path, request: AnimationRequest, api_key: str) -> list[Path]:
    result = create_animation(request, api_key)
    output_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for name, (body, _) in build_debug_files(result, request.interval).items():
        path = output_dir / name
        path.write_bytes(body)
        paths.append(path)
    print(
        f"Saved {len(result.frames)} frames "
        f"({format_size(result.frames[0].size)} -> {format_size(result.panel_frames[0].size)}):"
    )
    for path in paths:
        print(f"  {path}")
    return paths


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image_prompt", help="Text prompt for the first frame")
    parser.add_argument("--action", required=True, help="Text prompt describing the motion")
    parser.add_argument("--frames", type=int, default=DEFAULT_FRAME_COUNT, help="Even frame count from 4 to 16")
    parser.add_argument("--seed", type=int, help="Optional non-negative seed for both stages")
    parser.add_argument("--interval", type=int, default=DEFAULT_INTERVAL, help="Frame interval in milliseconds, 0-65535")
    parser.add_argument("--with-model", choices=IMAGE_MODELS, default="pro", help="Image generation model (default: pro)")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    args = parser.parse_args()

    request = AnimationRequest(
        args.image_prompt, args.action, args.frames, args.seed, args.interval, args.with_model,
    )
    try:
        save_local_outputs(args.output_dir, request, get_api_key())
    except ValueError as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()

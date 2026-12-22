"""AWS Lambda entry point: text prompts -> CoolLED animation MQTT payload.

Everything stays in memory. Intermediate images are written to S3 only when
DEBUG_S3_BUCKET is set, always under fixed keys so each run overwrites the last.

Event (a JSON object, or an API Gateway-style event whose "body" is that JSON):
    image_prompt   text prompt for the first frame           (required)
    action_prompt  text prompt describing the motion         (required)
    frame_count    even number from 4 to 16                  (default 8)
    seed           non-negative integer                      (optional)
    interval       frame interval in ms, 0-65535             (default 512)
    model          pro | pixen | pixflux | bitforge          (default pro)

Environment:
    PIXELLAB_API_KEY            PixelLab API key, or
    PIXELLAB_API_KEY_SECRET_ID  Secrets Manager secret (plain string) holding it
    DEBUG_S3_BUCKET             enables saving verification files to S3
    DEBUG_S3_PREFIX             key prefix for those files (default "debug/")
"""

from __future__ import annotations

import argparse
import json
import logging
import os
from dataclasses import dataclass
from io import BytesIO
from typing import Any

from PIL import Image

from animate_pixellab import request_animation
from animate_pixellab_withtext import validate_text_animation_request
from animation_to_json import (
    DEFAULT_INTERVAL, create_payload_from_images, validate_payload_limits,
)
from generate_pixellab import (
    IMAGE_MODELS, PANEL_SIZE, SOURCE_SIZE, ImageModel, panel_image, request_images,
)

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

DEFAULT_FRAME_COUNT = 8
DEFAULT_DEBUG_PREFIX = "debug/"
_api_key_cache: str | None = None


@dataclass(frozen=True)
class AnimationRequest:
    image_prompt: str
    action_prompt: str
    frame_count: int = DEFAULT_FRAME_COUNT
    seed: int | None = None
    interval: int = DEFAULT_INTERVAL
    model: ImageModel = "pro"

    @classmethod
    def from_event(cls, event: dict[str, Any]) -> AnimationRequest:
        body = event.get("body")
        if isinstance(body, str):
            try:
                event = json.loads(body)
            except ValueError as error:
                raise ValueError("body must be valid JSON.") from error
        if not isinstance(event, dict):
            raise ValueError("The request must be a JSON object.")

        for key in ("image_prompt", "action_prompt"):
            if not isinstance(event.get(key), str):
                raise ValueError(f"{key} must be a string.")
        integers: dict[str, Any] = {}
        for key, default in (
            ("frame_count", DEFAULT_FRAME_COUNT), ("seed", None), ("interval", DEFAULT_INTERVAL),
        ):
            value = event.get(key, default)
            if value is not None and (isinstance(value, bool) or not isinstance(value, int)):
                raise ValueError(f"{key} must be an integer.")
            integers[key] = value
        model = event.get("model", "pro")
        if model not in IMAGE_MODELS:
            raise ValueError(f"model must be one of {', '.join(IMAGE_MODELS)}.")
        return cls(event["image_prompt"], event["action_prompt"], model=model, **integers)


@dataclass(frozen=True)
class AnimationResult:
    first_frame: Image.Image
    frames: list[Image.Image]
    panel_frames: list[Image.Image]
    payload: dict[str, object]


def create_animation(request: AnimationRequest, api_key: str) -> AnimationResult:
    """Generate the first frame and animation, reduce them for the panel, build the JSON."""
    validate_text_animation_request(
        request.image_prompt, request.action_prompt, api_key,
        frame_count=request.frame_count, seed=request.seed,
        api_size=SOURCE_SIZE, output_size=PANEL_SIZE, model=request.model,
    )
    # Fail before any paid PixelLab call if the payload could not be built afterwards.
    validate_payload_limits(request.frame_count, request.interval)
    first_frame = request_images(
        request.image_prompt, api_key, request.seed, api_size=SOURCE_SIZE, model=request.model,
    )[0]
    frames = request_animation(
        first_frame, api_key, action=request.action_prompt,
        frame_count=request.frame_count, seed=request.seed,
    )
    panel_frames = [panel_image(frame, PANEL_SIZE) for frame in frames]
    payload = create_payload_from_images(panel_frames, request.interval)
    return AnimationResult(first_frame, frames, panel_frames, payload)


def _png_bytes(image: Image.Image) -> bytes:
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _gif_bytes(frames: list[Image.Image], interval: int) -> bytes:
    buffer = BytesIO()
    frames[0].save(
        buffer, format="GIF", save_all=True, append_images=frames[1:],
        duration=interval, loop=0, optimize=False,
    )
    return buffer.getvalue()


def build_debug_files(result: AnimationResult, interval: int) -> dict[str, tuple[bytes, str]]:
    """Verification files as {fixed name: (body, content type)}; shared by S3 and local saving."""
    return {
        "first-frame.png": (_png_bytes(result.first_frame), "image/png"),
        "animation-original.gif": (_gif_bytes(result.frames, interval), "image/gif"),
        "animation-panel.gif": (_gif_bytes(result.panel_frames, interval), "image/gif"),
        "animation.json": (
            json.dumps(result.payload, separators=(",", ":")).encode("utf-8"), "application/json",
        ),
    }


def save_debug_outputs(
    s3_client: Any, bucket: str, prefix: str, result: AnimationResult, interval: int
) -> list[str]:
    """Upload verification files under fixed keys, overwriting the previous run."""
    if prefix and not prefix.endswith("/"):
        prefix += "/"
    keys = []
    for name, (body, content_type) in build_debug_files(result, interval).items():
        key = prefix + name
        s3_client.put_object(Bucket=bucket, Key=key, Body=body, ContentType=content_type)
        keys.append(key)
    return keys


def get_api_key() -> str:
    global _api_key_cache
    if _api_key_cache is None:
        api_key = os.environ.get("PIXELLAB_API_KEY", "")
        secret_id = os.environ.get("PIXELLAB_API_KEY_SECRET_ID")
        if not api_key.strip() and secret_id:
            import boto3

            secret = boto3.client("secretsmanager").get_secret_value(SecretId=secret_id)
            api_key = secret.get("SecretString", "")
        _api_key_cache = api_key.strip()
    return _api_key_cache


def handler(event: dict[str, Any], context: object = None, *, s3_client: Any = None) -> dict[str, Any]:
    request = AnimationRequest.from_event(event)
    result = create_animation(request, get_api_key())

    debug_s3 = None
    bucket = os.environ.get("DEBUG_S3_BUCKET")
    if bucket:
        prefix = os.environ.get("DEBUG_S3_PREFIX", DEFAULT_DEBUG_PREFIX)
        try:
            if s3_client is None:
                import boto3

                s3_client = boto3.client("s3")
            keys = save_debug_outputs(s3_client, bucket, prefix, result, request.interval)
            debug_s3 = {"bucket": bucket, "keys": keys}
        except Exception:
            # The S3 copy is only for verification; never lose the payload because of it.
            logger.exception("Failed to save debug outputs to s3://%s/%s", bucket, prefix)
    return {"payload": result.payload, "debug_s3": debug_s3}


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the Lambda handler locally.")
    parser.add_argument("event", help="Request JSON, e.g. '{\"image_prompt\": \"...\", \"action_prompt\": \"...\"}'")
    args = parser.parse_args()
    try:
        event = json.loads(args.event)
        if not isinstance(event, dict):
            raise ValueError("The request must be a JSON object.")
        response = handler(event)
    except ValueError as error:
        parser.error(str(error))
    print(json.dumps(response, separators=(",", ":")))


if __name__ == "__main__":
    main()

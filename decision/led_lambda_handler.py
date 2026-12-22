import os
from typing import Any

import boto3

from led_control import led_control


def handler(event: dict[str, Any], context: object) -> dict:
    if not isinstance(event, dict):
        raise ValueError("The request must be a JSON object.")
    prompt = event.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("prompt must be a non-empty string.")

    secret = boto3.client("secretsmanager").get_secret_value(
        SecretId=os.environ["TYPESAFE_API_KEY_SECRET_ID"],
    )
    api_key = secret.get("SecretString")
    if not isinstance(api_key, str) or not api_key.strip():
        raise ValueError("The TypeSafe secret must contain a non-empty plain text API key.")
    return led_control(prompt, api_key.strip())

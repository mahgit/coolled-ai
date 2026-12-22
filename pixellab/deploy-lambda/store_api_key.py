"""`.env` の PIXELLAB_API_KEY を Secrets Manager に登録 (無ければ作成、あれば更新) する。"""

import argparse
from typing import Any

import boto3

from settings import load_api_key, load_settings


def store_api_key(client: Any, secret_name: str, api_key: str) -> str:
    """登録して "created" か "updated" を返す。"""
    try:
        client.put_secret_value(SecretId=secret_name, SecretString=api_key)
        return "updated"
    except client.exceptions.ResourceNotFoundException:
        client.create_secret(
            Name=secret_name, SecretString=api_key, Description="PixelLab API key",
        )
        return "created"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--region", help="AWS リージョン (既定は AWS 設定に従う)")
    args = parser.parse_args()
    secret_name = load_settings().secret_name
    try:
        api_key = load_api_key()
    except ValueError as error:
        parser.error(str(error))
    client = boto3.client("secretsmanager", region_name=args.region)
    result = store_api_key(client, secret_name, api_key)
    print(f"Secret {secret_name} を{'作成' if result == 'created' else '更新'}しました")


if __name__ == "__main__":
    main()

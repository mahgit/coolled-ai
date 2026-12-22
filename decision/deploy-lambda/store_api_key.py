import argparse
import os
from pathlib import Path
from typing import Any

import boto3
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
DEFAULT_SECRET_NAME = "typesafe/api-key"

load_dotenv(ROOT / ".env")
load_dotenv(ROOT.parent / ".env")


def store_api_key(client: Any, secret_name: str, api_key: str) -> str:
    """登録して "created" か "updated" を返す。"""
    try:
        client.put_secret_value(SecretId=secret_name, SecretString=api_key)
        return "updated"
    except client.exceptions.ResourceNotFoundException:
        client.create_secret(Name=secret_name, SecretString=api_key, Description="TypeSafe API key")
        return "created"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--region", help="AWS リージョン (既定は AWS 設定に従う)")
    parser.add_argument(
        "--secret-name", default=DEFAULT_SECRET_NAME,
        help=f"シークレット名 (既定 {DEFAULT_SECRET_NAME})。デプロイ時の -c secretName と合わせる",
    )
    args = parser.parse_args()
    api_key = os.environ.get("TYPESAFE_API_KEY", "").strip()
    if not api_key:
        parser.error("TYPESAFE_API_KEY が .env または環境変数にありません")
    client = boto3.client("secretsmanager", region_name=args.region)
    result = store_api_key(client, args.secret_name, api_key)
    print(f"Secret {args.secret_name} を{'作成' if result == 'created' else '更新'}しました")


if __name__ == "__main__":
    main()

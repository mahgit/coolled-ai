"""`.env` から設定を読み込む (CDK / スクリプト共通)。

このディレクトリの `.env` を優先し、無ければ `pixellab/.env` も参照する
(既存の PIXELLAB_API_KEY をそのまま使えるようにするため)。
"""

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
PIXELLAB_DIR = ROOT.parent
IMAGE_DOCKERFILE = "lambda-image/Dockerfile"
load_dotenv(ROOT / ".env")
load_dotenv(PIXELLAB_DIR / ".env")

DEFAULT_SECRET_NAME = "pixellab/api-key"


@dataclass(frozen=True)
class Settings:
    secret_name: str


def load_settings() -> Settings:
    return Settings(secret_name=os.environ.get("PIXELLAB_SECRET_NAME") or DEFAULT_SECRET_NAME)


def load_api_key() -> str:
    api_key = os.environ.get("PIXELLAB_API_KEY", "").strip()
    if not api_key:
        raise ValueError("PIXELLAB_API_KEY が .env または環境変数にありません")
    return api_key

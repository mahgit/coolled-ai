import os
from pathlib import Path

from aws_cdk import (
    CfnOutput, Duration, IgnoreMode, RemovalPolicy, Stack,
    aws_ecr_assets as ecr_assets,
    aws_lambda as lambda_,
    aws_s3 as s3,
    aws_secretsmanager as secretsmanager,
)
from constructs import Construct

from settings import IMAGE_DOCKERFILE, PIXELLAB_DIR, Settings

DEBUG_PREFIX = "debug/"


def _dockerignore_patterns(source_dir: Path) -> list[str]:
    lines = (source_dir / (IMAGE_DOCKERFILE + ".dockerignore")).read_text(encoding="utf-8").splitlines()
    return [line.strip() for line in lines if line.strip() and not line.lstrip().startswith("#")]


class PixelLabAnimationStack(Stack):
    def __init__(
        self, scope: Construct, construct_id: str, *, settings: Settings,
        source_dir: Path = PIXELLAB_DIR, **kwargs: object,
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)

        # API キーは CDK では扱わない。store_api_key.py が .env から登録した値を参照するだけ
        secret = secretsmanager.Secret.from_secret_name_v2(self, "ApiKeySecret", settings.secret_name)

        # 動作確認用。固定キーで上書きされるだけなので、スタック削除時に中身ごと消す
        debug_bucket = s3.Bucket(
            self, "DebugBucket",
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            enforce_ssl=True,
            encryption=s3.BucketEncryption.S3_MANAGED,
            auto_delete_objects=True,
            removal_policy=RemovalPolicy.DESTROY,
        )

        proxy_args = {
            "HTTP_PROXY": os.environ.get("http_proxy") or os.environ.get("HTTP_PROXY"),
            "HTTPS_PROXY": os.environ.get("https_proxy") or os.environ.get("HTTPS_PROXY"),
        }
        function = lambda_.DockerImageFunction(
            self, "AnimationFunction",
            code=lambda_.DockerImageCode.from_image_asset(
                str(source_dir),
                file=IMAGE_DOCKERFILE,
                # CDK は Dockerfile.dockerignore を読まないため、同じ許可リストを明示して .env 等を除外する
                exclude=_dockerignore_patterns(source_dir),
                ignore_mode=IgnoreMode.DOCKER,
                platform=ecr_assets.Platform.LINUX_AMD64,
                build_args={name: value for name, value in proxy_args.items() if value},
            ),
            architecture=lambda_.Architecture.X86_64,
            memory_size=512,
            # PixelLab の待機が画像生成とアニメーションの 2 段階 (各最大 600 秒) あるため上限まで取る
            timeout=Duration.minutes(15),
            environment={
                "PIXELLAB_API_KEY_SECRET_ID": settings.secret_name,
                "DEBUG_S3_BUCKET": debug_bucket.bucket_name,
                "DEBUG_S3_PREFIX": DEBUG_PREFIX,
            },
        )
        secret.grant_read(function)
        debug_bucket.grant_put(function, DEBUG_PREFIX + "*")

        CfnOutput(self, "FunctionName", value=function.function_name)
        CfnOutput(self, "FunctionArn", value=function.function_arn)
        CfnOutput(self, "DebugBucketName", value=debug_bucket.bucket_name)

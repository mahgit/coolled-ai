import os
from pathlib import Path

from aws_cdk import (
    CfnOutput, Duration, IgnoreMode, Stack,
    aws_ecr_assets as ecr_assets,
    aws_iam as iam,
    aws_lambda as lambda_,
    aws_secretsmanager as secretsmanager,
)
from constructs import Construct


SOURCE_DIR = Path(__file__).resolve().parent.parent
DOCKERFILE = "lambda-image/Dockerfile"
MODEL_ID = "amazon.nova-micro-v1:0"
PROFILE_ID = "apac." + MODEL_ID


class DecisionStack(Stack):
    def __init__(self, scope: Construct, construct_id: str, *, secret_name: str, **kwargs: object) -> None:
        super().__init__(scope, construct_id, **kwargs)

        secret = secretsmanager.Secret.from_secret_name_v2(self, "TypeSafeSecret", secret_name)
        patterns = (SOURCE_DIR / (DOCKERFILE + ".dockerignore")).read_text(encoding="utf-8").splitlines()
        proxy_args = {
            "HTTP_PROXY": os.environ.get("http_proxy") or os.environ.get("HTTP_PROXY"),
            "HTTPS_PROXY": os.environ.get("https_proxy") or os.environ.get("HTTPS_PROXY"),
        }
        function = lambda_.DockerImageFunction(
            self, "Function",
            code=lambda_.DockerImageCode.from_image_asset(
                str(SOURCE_DIR), file=DOCKERFILE,
                exclude=[line.strip() for line in patterns if line.strip() and not line.lstrip().startswith("#")],
                ignore_mode=IgnoreMode.DOCKER,
                platform=ecr_assets.Platform.LINUX_AMD64,
                build_args={name: value for name, value in proxy_args.items() if value},
            ),
            architecture=lambda_.Architecture.X86_64,
            memory_size=512,
            timeout=Duration.minutes(5),
            environment={"TYPESAFE_API_KEY_SECRET_ID": secret_name},
        )
        secret.grant_read(function)
        function.add_to_role_policy(iam.PolicyStatement(
            actions=["bedrock:InvokeModel"],
            resources=[
                f"arn:{self.partition}:bedrock:{self.region}:{self.account}:inference-profile/{PROFILE_ID}",
                f"arn:{self.partition}:bedrock:*::foundation-model/{MODEL_ID}",
            ],
        ))
        CfnOutput(self, "FunctionName", value=function.function_name)
        CfnOutput(self, "FunctionArn", value=function.function_arn)

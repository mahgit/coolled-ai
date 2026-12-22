import base64
import hashlib
import json
import logging
import os
import re
import uuid

import boto3
from botocore.exceptions import ClientError


logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)
client = boto3.client("stepfunctions")
s3_client = boto3.client("s3")
workflow_arn = os.environ["WORKFLOW_ARN"]
devices = json.loads(os.environ["DEVICES"])
animation_bucket = os.environ["ANIMATION_BUCKET"]
animation_prefix = os.environ["ANIMATION_PREFIX"]
MAX_ANIMATION_BYTES = 4 * 1024 * 1024
execution_prefix = workflow_arn.replace(":stateMachine:", ":execution:") + ":"


def response(status: int, body: dict) -> dict:
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json", "Cache-Control": "no-store"},
        "body": json.dumps(body, ensure_ascii=False),
    }


def load_animation(output: str, started_at) -> dict:
    """Return the generated GIF as a data URL, but only from the pinned bucket and this run's output."""
    try:
        animation = json.loads(output).get("animation")
    except (ValueError, AttributeError):
        return {}
    if not isinstance(animation, dict):
        return {}
    key = animation.get("key")
    if (
        animation.get("bucket") != animation_bucket or not isinstance(key, str)
        or not key.startswith(animation_prefix) or ".." in key or not key.endswith(".gif")
    ):
        return {"animationError": "アニメーションの保存先が不正です。"}
    try:
        head = s3_client.head_object(Bucket=animation_bucket, Key=key)
        # The key is overwritten on every run; reject an image left over from a previous one.
        if head["LastModified"] < started_at:
            return {"animationError": "アニメーションが更新されていません。"}
        if head["ContentLength"] > MAX_ANIMATION_BYTES:
            return {"animationError": "アニメーションが大きすぎます。"}
        body = s3_client.get_object(Bucket=animation_bucket, Key=key, IfMatch=head["ETag"])["Body"].read()
    except ClientError:
        logger.exception("Failed to read the animation from S3")
        return {"animationError": "アニメーションを取得できませんでした。"}
    return {"animation": "data:image/gif;base64," + base64.b64encode(body).decode("ascii")}


def main(event: dict, context: object) -> dict:
    claims = event.get("requestContext", {}).get("authorizer", {}).get("claims", {})
    subject = claims.get("sub", "")
    if not isinstance(subject, str) or not subject:
        return response(401, {"error": "認証情報が無効です。"})
    owner = hashlib.sha256(subject.encode("utf-8")).hexdigest()[:32]

    try:
        body = json.loads(event.get("body") or "")
    except (ValueError, TypeError):
        return response(400, {"error": "JSON を指定してください。"})
    if not isinstance(body, dict):
        return response(400, {"error": "JSON オブジェクトを指定してください。"})

    try:
        if event.get("resource") == "/api/executions":
            prompt = body.get("prompt")
            if not isinstance(prompt, str) or not prompt.strip():
                return response(400, {"error": "入力指示を指定してください。"})
            if body.get("device") not in devices:
                return response(400, {"error": "MQTT 制御デバイスが不正です。"})
            payload = json.dumps({"prompt": prompt, "device": body["device"]}, ensure_ascii=False, separators=(",", ":"))
            if len(payload.encode("utf-8")) > 262144:
                return response(400, {"error": "入力は 256 KiB 以下にしてください。"})
            name = owner + "_" + uuid.uuid4().hex
            client.start_execution(stateMachineArn=workflow_arn, name=name, input=payload)
            return response(200, {"executionId": name})

        if event.get("resource") == "/api/executions/status":
            execution_id = body.get("executionId")
            if not isinstance(execution_id, str) or not re.fullmatch(owner + r"_[0-9a-f]{32}", execution_id):
                return response(404, {"error": "実行が見つかりません。"})
            result = client.describe_execution(executionArn=execution_prefix + execution_id)
            output = {"status": result["status"]}
            if "output" in result:
                output["output"] = result["output"]
                if result["status"] == "SUCCEEDED":
                    output.update(load_animation(result["output"], result["startDate"]))
            if "error" in result:
                output["error"] = result["error"]
            if "cause" in result:
                output["cause"] = result["cause"]
            return response(200, output)
        return response(404, {"error": "不明なエンドポイントです。"})
    except ClientError as exc:
        logger.exception("Step Functions request failed: %s", exc.response["Error"].get("Code"))
        return response(502, {"error": "Step Functions の呼び出しに失敗しました。CloudWatch Logs を確認してください。"})

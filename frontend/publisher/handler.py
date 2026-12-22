import json
import logging
import os
import re

import boto3


logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

MAX_PAYLOAD_BYTES = 131072
devices = json.loads(os.environ["DEVICES"])
topic_pattern = re.compile(
    r"devices/(" + "|".join(re.escape(device) for device in devices) + r")/commands/(text|control|anim)"
)
_data_client = None


def data_client():
    global _data_client
    if _data_client is None:
        endpoint = boto3.client("iot").describe_endpoint(endpointType="iot:Data-ATS")["endpointAddress"]
        _data_client = boto3.client("iot-data", endpoint_url="https://" + endpoint)
    return _data_client


def main(event: dict, context: object) -> dict:
    topic = event.get("topic") if isinstance(event, dict) else None
    payload = event.get("payload") if isinstance(event, dict) else None
    if not isinstance(topic, str) or not topic_pattern.fullmatch(topic):
        raise ValueError("topic must be devices/<device>/commands/(text|control|anim) for an allowed device.")
    if not isinstance(payload, str) or not payload:
        raise ValueError("payload must be a non-empty string.")
    body = payload.encode("utf-8")
    if len(body) > MAX_PAYLOAD_BYTES:
        raise ValueError("payload must be 128 KiB or smaller.")
    data_client().publish(topic=topic, qos=1, payload=body)
    logger.info("Published %d bytes to %s", len(body), topic)
    return {"topic": topic, "bytes": len(body)}

import os
import boto3

PROMPT="""
入力文から、LEDに表示する対象のテキストだけを抽出してください。

・表示方向、速度、色、点滅などの操作指示と、表示を依頼する表現を除いてください。
・表示対象の表記や句読点は保持し、訂正、要約、補完、言い換えをしないでください。
・言い直しがある場合は、最後に確定した表示内容を採用してください。
・表示対象が特定できない場合は、何も出力しないでください。
・抽出したテキストだけを出力してください。説明、前置き、引用符、見出し、コードブロックは付けないでください。

入力文:
{prompt}
"""

import dotenv
dotenv.load_dotenv()

BEDROCK_MODEL = os.getenv("BEDROCK_MODEL", "apac.amazon.nova-micro-v1:0")
PROMPT = os.getenv("PROMPT", PROMPT)

def payload_text(prompt: str, text_json : dict):
    if not prompt or not text_json:
        return "No prompt or text provided."

    text_json["text"] = _describe_text(prompt)

    return text_json

def _describe_text(prompt: str) -> str:
    instruction = PROMPT.format(prompt=prompt)
    client = boto3.client("bedrock-runtime")
    response = client.converse(
        modelId=BEDROCK_MODEL,
        messages=[{"role": "user", "content": [{"text": instruction}]}],
    )

    if response.get("stopReason") != "end_turn":
        raise RuntimeError(f"Bedrock text extraction stopped: {response.get('stopReason')}")

    try:
        content = response["output"]["message"]["content"]
    except (KeyError, TypeError) as error:
        raise RuntimeError("Bedrock response did not contain message content.") from error

    if not isinstance(content, list) or not content:
        raise RuntimeError("Bedrock response did not contain text content.")
    if not all(isinstance(block, dict) and isinstance(block.get("text"), str) for block in content):
        raise RuntimeError("Bedrock response contained non-text content.")
    return "".join(block["text"] for block in content)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("prompt", nargs="?")
    args = parser.parse_args()

    if not args.prompt:
        parser.print_help()
        exit(1)

    decision_json = payload_text(args.prompt, {"mode" : "test"})
    print(decision_json)

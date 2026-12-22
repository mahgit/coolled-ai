import os
import boto3

PROMPT_INITIAL_FRAME="""
入力文から、PixelLabでアニメーションの最初のフレームを生成するための画像生成プロンプトを作成してください。

・動きそのものではなく、動き始める時点の静止画として、主題、姿勢、向き、配置を記述してください。
・主題の色、形、数、外見、背景、画風など、指定された視覚的な特徴を保持してください。方向も被写体の向きや配置に関係する場合は保持してください。
・指定された動きから自然に導ける開始時の姿勢は記述して構いませんが、指定のない人物や物、場面の詳細は追加しないでください。
・小さな横長LEDパネルでも判別しやすい、簡潔なピクセルアートの構図にしてください。ただし、入力文で明示された構図や画風を優先してください。
・フレーム数、再生速度、更新間隔、点滅、パネルの操作など、静止画像に不要な再生・制御指示は除いてください。
・画像内に表示する文字が明示されている場合は、その文字の表記と句読点を変更せず保持してください。文字の追加はしないでください。
・言い直しがある場合は、最後に確定した内容を採用してください。描く対象が特定できない場合は、何も出力しないでください。
・画像生成プロンプトは英語で簡潔に出力し、画像内の指定文字は原文のままにしてください。説明、前置き、見出し、コードブロックは付けないでください。

入力文:
{prompt}
"""
PROMPT_ANIMATION_FRAME="""
入力文から、PixelLabで初期フレームをアニメーション化するための動作プロンプトを作成してください。

・初期フレームに描かれた対象がどのように動くかを簡潔に記述してください。指定された動作、方向、速さ、順序、繰り返し、点滅などの視覚的な変化を保持してください。
・指定された動きや変化に必要な対象や色などの特徴を保持してください。画像の説明だけにせず、何がどのように変化するかを記述してください。
・入力文で明示された変化を除き、初期フレームの対象の外見、色、数、背景、画風がフレーム間で一貫するようにしてください。カメラや背景の動きが指定されている場合は、それを優先してください。
・入力文にない動作、方向、対象、場面の変化を追加しないでください。動きが指定されていない場合は、初期フレームの内容を静止したまま保持するように記述してください。
・フレーム数、再生間隔、パネルの操作など、別途設定する再生・制御指示は除いてください。ただし、アニメーションの動きや点滅そのものは除かないでください。
・言い直しがある場合は、最後に確定した内容を採用してください。対象が特定できない場合は、何も出力しないでください。
・動作プロンプトだけを英語で簡潔に出力してください。画像内の文字が明示されている場合は、その表記と句読点を原文のまま保持してください。説明、前置き、見出し、コードブロックは付けないでください。

入力文:
{prompt}
"""

import dotenv
dotenv.load_dotenv()

BEDROCK_MODEL = os.getenv("BEDROCK_MODEL", "apac.amazon.nova-micro-v1:0")
PROMPT_INITIAL_FRAME = os.getenv("PROMPT_INITIAL_FRAME", PROMPT_INITIAL_FRAME)
PROMPT_ANIMATION_FRAME = os.getenv("PROMPT_ANIMATION_FRAME", PROMPT_ANIMATION_FRAME)

def payload_pixel(prompt: str, pixel_json : dict):
    if not prompt or not pixel_json:
        return "No prompt or text provided."

    pixel_json["prompt_initial_frame"] = _invoke_model(PROMPT_INITIAL_FRAME.format(prompt=prompt))
    pixel_json["prompt_animation_frame"] = _invoke_model(PROMPT_ANIMATION_FRAME.format(prompt=prompt))

    return pixel_json



def _invoke_model(instruction: str) -> str:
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

    decision_json = payload_pixel(args.prompt, {"mode" : "test"})
    print(decision_json)

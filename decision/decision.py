import os

from dotenv import load_dotenv
load_dotenv()

MAX_LEVEL = int(os.getenv("MAX_LEVEL", 255))
# PixelLab accepts only even frame counts from 4 to 16.
MIN_FRAME = 4
MAX_FRAME = 16
FRAME_LEVELS = (4, 6, 8, 12, 16)
FRAME_LABELS = ("Very few", "Few", "Normal", "Many", "Very many")
THRESHLD_TEXT = float(os.getenv("THRESHLD_TEXT", 0.7))
THRESHOLD_COMMAND = float(os.getenv("THRESHOLD_COMMAND", 0.7))
THRESHOLD_PIXEL = float(os.getenv("THRESHOLD_PIXEL", 0.7))

from typesafe_sdk import Choice, Noul, Score, TypeSafeClient


def frames_from_score(score: float, levels: tuple[int, ...] = FRAME_LEVELS) -> int:
    """Interpolate the expected score (0 to len(levels) - 1) between levels and round to an even frame count."""
    position = min(max(score, 0), len(levels) - 1)
    index = min(int(position), len(levels) - 2)
    frames = levels[index] + (position - index) * (levels[index + 1] - levels[index])
    return min(max(2 * round(frames / 2), MIN_FRAME), MAX_FRAME)

def level_from_score(score: float, num_levels: int) -> int:
    """Map an expected score (0 to num_levels - 1) onto 0..MAX_LEVEL.

    The 0..MAX_LEVEL range is split into num_levels equal bins and the score
    is placed at the top of its bin: (score + 1) / num_levels * (MAX_LEVEL + 1) - 1.
    The lowest level therefore stays above 0 (a dark text is still visible,
    a slow scroll still moves) and the highest level reaches MAX_LEVEL.
    """
    level = int((score + 1) / num_levels * (MAX_LEVEL + 1) - 1)
    return min(max(level, 0), MAX_LEVEL)

def decision_text(prompt: str, api_key: str | None = None):
    with TypeSafeClient(model="jev-latest", api_key=api_key) as client:
        response = client.system_one(
            state=prompt,
            questions={
                "is_text" : Noul(
                    instructions=(
                        "Is the user requesting a text message to be displayed?\n"
                        "(JP: テキストメッセージを表示することを要求しているか？)"
                    ),
                ),
                "mode": Choice(
                    instructions=(
                        "Which direction should the text message move? If unspecified, choose left.\n"
                        "(JP: テキストメッセージの表示方向はどれを要求しているか？未指定の場合は left)"
                    ),
                    criteria={
                        "static": "Static",
                        "left": "Scroll left",
                        "right": "Scroll right",
                        "up": "Scroll upward",
                        "down": "Scroll downward",
                        "snow": "Display like falling snow",
                        "picture" : "Display like a movie",
                        "laser": "Laser effect",
                    },
                ),
                "brightness": Score(
                    instructions=(
                        "How bright should the text message be? If unspecified, use normal brightness.\n"
                        "(JP: テキストメッセージ表示の明るさはどれくらいか？未指定時は普通)"
                    ),
                    criteria=[
                        "Dark",
                        "Normal",
                        "Bright",
                        "Very bright",
                        "Extremely bright"
                    ],
                ),
                "speed": Score(
                    instructions=(
                        "How fast should the text message move? If unspecified, use normal speed.\n"
                        "(JP: テキストメッセージの表示速度はどれくらいか？未指定時は普通)"
                    ),
                    criteria=[
                        "Very slow",
                        "Slow",
                        "Somewhat slow",
                        "Normal",
                        "Somewhat fast",
                        "Fast",
                        "Very fast",
                    ],
                ),
                "is_shadow": Noul(
                    instructions=(
                        "Is the user requesting a shadow behind the text message?\n"
                        "(JP: テキストメッセージに影を付けることを要求しているか？)"
                    ),
                ),
                "color": Choice(
                    instructions=(
                        "Which color is requested for the text message? If unspecified, choose white.\n"
                        "(JP: テキストメッセージの色はどれを要求しているか？未指定の場合は白)"
                    ),
                    criteria={
                        "white": "White",
                        "red": "Red",
                        "green": "Green",
                        "blue": "Blue",
                        "yellow": "Yellow",
                        "cyan": "Cyan",
                        "magenta": "Magenta"
                    },
                ),
                "shadow-color": Choice(
                    instructions=(
                        "Which color is requested for the shadow? If unspecified, choose cyan.\n"
                        "(JP: 影の色はどれを要求しているか？未指定の場合は水色)"
                    ),
                    criteria={
                        "white": "White",
                        "red": "Red",
                        "green": "Green",
                        "blue": "Blue",
                        "yellow": "Yellow",
                        "cyan": "Cyan",
                        "magenta": "Magenta"
                    },
                ),
                "font-size" : Choice(
                    instructions=(
                        "What font size is requested for the text message? If unspecified, choose medium.\n"
                        "(JP: テキストメッセージのフォントサイズはどれを要求しているか？未指定の場合は中)"
                    ),
                    criteria={
                        "12": "Very Small",
                        "14": "Small",
                        "16": "Medium",
                        "18": "Large",
                        "20": "Very Large",
                    },
                )
            },
        )

        # print(f"is_text : {response.nouls['is_text'].noul}")
        # print(f"is_shadow : {response.nouls['is_shadow'].noul}")
        # print(f"brightness : {response.scores['brightness'].score}")
        # print(f"num_brightness : {len(response.scores['brightness'].legend)}")
        # print(f"speed : {response.scores['speed'].score}")
        # print(f"color : {response.choices['color'].choice}")
        # print(f"mode : {response.choices['mode'].choice}")
        # print(f"shadow-color : {response.choices['shadow-color'].choice}")
        # print(f"font-size : {response.choices['font-size'].choice}")

        text_json = {}
        if response.nouls["is_text"].noul > float(THRESHLD_TEXT):
            num_brightness = len(response.scores['brightness'].legend)
            num_speed = len(response.scores['speed'].legend)
            text_json = {
                "color" : response.choices["color"].choice,
                "mode" : response.choices["mode"].choice,
                "speed" : level_from_score(response.scores["speed"].score, num_speed),
                "brightness" : level_from_score(response.scores["brightness"].score, num_brightness),
                "font-size" : int(response.choices["font-size"].choice),
            }
            if response.nouls["is_shadow"].noul > 0.5:
                text_json["shadow-color"] = response.choices["shadow-color"].choice

        return text_json, response.nouls["is_text"].noul


def decision_command(prompt: str, api_key: str | None = None) -> dict:
    with TypeSafeClient(model="jev-latest", api_key=api_key) as client:
        response = client.system_one(
            state=prompt,
            questions={
                "is_command": Noul(
                    instructions=(
                        "Is the user requesting control of the LED panel?\n"
                        "(JP: LEDパネルの制御を要求しているか？)"
                    ),
                ),
                "switch": Noul(
                    instructions=(
                        "Is the user requesting that the LED panel be turned off?\n"
                        "(JP: LEDパネルを消灯させるか？)"
                    ),
                ),
                "brightness": Score(
                    instructions=(
                        "How bright should the LED panel be? If unspecified, use normal brightness.\n"
                        "(JP: 明るさはどれくらいか？未指定時は普通)"
                    ),
                    criteria=[
                        "Dark",
                        "Normal",
                        "Bright",
                        "Very bright",
                        "Extremely bright"
                    ],
                ),
            }
        )

        # print(f"is_command : {response.nouls['is_command'].noul}")
        # print(f"switch : {response.nouls['switch'].noul}")
        # print(f"brightness : {response.scores['brightness'].score}")
        # print(f"num_brightness : {len(response.scores['brightness'].legend)}")

        command_json = {}
        if response.nouls["is_command"].noul > THRESHOLD_COMMAND:
            command_json = {
                "switch": 0 if response.nouls["switch"].noul > 0.5 else 1,
                "brightness": level_from_score(response.scores["brightness"].score, len(response.scores["brightness"].legend))
            }

        return command_json, response.nouls["is_command"].noul


def decision_pixel(prompt: str, api_key: str | None = None) -> dict:
    with TypeSafeClient(model="jev-latest", api_key=api_key) as client:
        response = client.system_one(
            state=prompt,
            questions={
                "is_pixel": Noul(
                    instructions=(
                        "Is the user requesting an animation or individual pixels rather than text? "
                        "If it is neither a text display nor a control command, this is likely the requested task.\n"
                        "(JP: テキストではなくアニメーションまたは個別ピクセルの表示を要求しているか？"
                        "テキスト表示でもなく制御コマンドでもない場合はこの要求の可能性が高い。)"
                    ),
                ),
                "pixel_model": Choice(
                    instructions=(
                        "Choose the most suitable model to fulfill the request.\n"
                        "(JP: 要求を満たすための適切なモデルを選択する。)"
                    ),
                    criteria={
                        "pro" : "High-definition, high-performance model: Suitable for a wide range of uses, including generating copyrighted material.",
                        "pixen" : "Fast, general-purpose standard model supporting a wide range of sizes.",
                        "pixflux" : "High-definition, medium-to-large model focused on text: Specialized in generating simple characters, items, and backgrounds (single images) from text prompts.",
                        "bitforge" : "Small-to-medium model focused on style consistency: Specialized in generating assets that match the style and colors of a reference image.",
                    }
                ),
                "interval": Choice(
                    instructions=(
                        "What update interval should the animation use? If unspecified, use the normal interval.\n"
                        "(JP: アニメーションの更新間隔はどれくらいか？未指定時は普通)"
                    ),
                    criteria={
                        "50" : "Very short (50 ms)",
                        "100" : "Short (100 ms)",
                        "250" : "Somewhat short (250 ms)",
                        "500" : "Normal (500 ms)",
                        "1000" : "Somewhat long (1 sec)",
                        "2000" : "Long (2 sec)",
                        "5000" : "Very long (5 sec)"
                    },
                ),
                "frames": Score(
                    instructions=(
                        "How many frames are needed for the animation? Typically, 4 seconds at 500 ms intervals "
                        "requires 8 frames. The maximum is 16 frames.\n"
                        "(JP: アニメーションのフレーム数はどれくらい必要か？通常は500ミリ秒間隔で"
                        "4秒描画なら8フレーム。ただし最大16フレームの制約あり。)"
                    ),
                    criteria=[f"{label} ({frames} frames)" for label, frames in zip(FRAME_LABELS, FRAME_LEVELS)],
                )
            }
        )

        # print(f"is_pixel: {response.nouls['is_pixel'].noul}")
        # print(f"pixel_model: {response.choices['pixel_model'].probabilities}")
        # print(f"pixel_model: {response.choices['pixel_model'].choice}")
        # print(f"interval: {response.choices['interval'].choice}")
        # print(f"frames: {response.scores['frames'].score}")

        pixel_json = {}
        if response.nouls["is_pixel"].noul > THRESHOLD_PIXEL:
            pixel_json = {
                "pixel_model": response.choices["pixel_model"].choice,
                "interval": response.choices["interval"].choice,
                "frames": frames_from_score(response.scores["frames"].score),
                "pixel_model_prob": response.choices["pixel_model"].probabilities,
            }

        return pixel_json, response.nouls["is_pixel"].noul


def decision(prompt: str, api_key: str | None = None) -> dict:
    text_json, is_text_noul = decision_text(prompt, api_key)
    command_json, is_command_noul = decision_command(prompt, api_key)
    pixel_json, is_pixel_noul = decision_pixel(prompt, api_key)
    return {
        "text": text_json,
        "command": command_json,
        "pixel": pixel_json,
        "is_text_noul": is_text_noul,
        "is_command_noul": is_command_noul,
        "is_pixel_noul": is_pixel_noul,
    }


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("prompt", nargs="?")
    args = parser.parse_args()

    if not args.prompt:
        parser.print_help()
        exit(1)

    decision_json = decision(args.prompt)
    print(decision_json)

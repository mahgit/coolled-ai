import os

import dotenv
dotenv.load_dotenv()

from decision import decision
from payload_pixel import payload_pixel
from payload_text import payload_text

def led_control(prompt: str, api_key: str | None = None) -> dict:
    decision_json = decision(prompt, api_key)
    if decision_json.get("text", {}):
        decision_json["text"] = payload_text(prompt, decision_json["text"])
    if decision_json.get("pixel", {}):
        decision_json["pixel"] = payload_pixel(prompt, decision_json["pixel"])
    return decision_json


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("prompt", nargs="?")
    args = parser.parse_args()

    if not args.prompt:
        parser.print_help()
        exit(1)

    decision_json = led_control(args.prompt)
    print(decision_json)
TOPIC_PREFIX = "devices/"
ANIMATION_FILE = "animation-panel.gif"

LAMBDA_RETRY = [{
    "ErrorEquals": [
        "Lambda.ServiceException", "Lambda.AWSLambdaException",
        "Lambda.SdkClientException", "Lambda.TooManyRequestsException",
    ],
    "IntervalSeconds": 2,
    "MaxAttempts": 3,
    "BackoffRate": 2,
}]


def build_definition(decision_arn: str, pixellab_arn: str, publisher_arn: str) -> dict:
    """Decide with the decision Lambda, then publish at most one MQTT message (text > command > pixel)."""

    def invoke(function_arn: str, payload: dict | str, timeout: int, assign: dict, next_state: str) -> dict:
        return {
            "Type": "Task",
            "Resource": "arn:aws:states:::lambda:invoke",
            "Arguments": {"FunctionName": function_arn, "Payload": payload},
            "Assign": assign,
            "Retry": LAMBDA_RETRY,
            "TimeoutSeconds": timeout,
            "Next": next_state,
        }

    def publish(kind: str, message: str, next_state: str) -> dict:
        topic = "{% '" + TOPIC_PREFIX + "' & $device & '/commands/" + kind + "' %}"
        return invoke(
            publisher_arn,
            {"topic": topic, "payload": message},
            60,
            {"topic": topic},
            next_state,
        )

    def has(attribute: str) -> str:
        return "{% $exists($decision." + attribute + ") and $boolean($decision." + attribute + ") %}"

    states = {
        "Initialize": {
            "Type": "Pass",
            "Assign": {
                "device": "{% $states.input.device %}",
                "prompt": "{% $states.input.prompt %}",
                "topic": "{% null %}",
                "animation": "{% null %}",
            },
            "Next": "Decide",
        },
        "Decide": invoke(
            decision_arn, {"prompt": "{% $prompt %}"}, 330,
            {"decision": "{% $states.result.Payload %}"}, "Route",
        ),
        "Route": {
            "Type": "Choice",
            "Choices": [
                {"Condition": has("text"), "Next": "PublishText"},
                {"Condition": has("command"), "Next": "PublishCommand"},
                {"Condition": has("pixel"), "Next": "GenerateAnimation"},
            ],
            "Default": "Finish",
        },
        "PublishText": publish("text", "{% $string($decision.text) %}", "Finish"),
        "PublishCommand": publish("control", "{% $string($decision.command) %}", "Finish"),
        "GenerateAnimation": invoke(
            pixellab_arn,
            "{% $merge([{'image_prompt': $decision.pixel.prompt_initial_frame, "
            "'action_prompt': $decision.pixel.prompt_animation_frame}, "
            # decision already returns an even count from 4 to 16; clamp again in case it changes
            "$exists($decision.pixel.frames) ? "
            "{'frame_count': $min([16, $max([4, 2 * $floor($decision.pixel.frames / 2)])])}, "
            "$exists($decision.pixel.interval) ? {'interval': $number($decision.pixel.interval)}, "
            "$exists($decision.pixel.pixel_model) ? {'model': $decision.pixel.pixel_model}]) %}",
            960,
            {
                "pixellab": "{% $states.result.Payload %}",
                "animation": "{% $exists($states.result.Payload.debug_s3.keys) ? {"
                "'bucket': $states.result.Payload.debug_s3.bucket, "
                "'key': $states.result.Payload.debug_s3.keys[$contains($, '" + ANIMATION_FILE + "')]} : null %}",
            },
            "PublishAnimation",
        ),
        "PublishAnimation": publish("anim", "{% $string($pixellab.payload) %}", "Finish"),
        "Finish": {
            "Type": "Pass",
            "Output": "{% {'decision': $decision, 'topic': $topic, 'animation': $animation} %}",
            "End": True,
        },
    }
    return {"QueryLanguage": "JSONata", "StartAt": "Initialize", "States": states}

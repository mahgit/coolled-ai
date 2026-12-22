import os

import boto3
from botocore.exceptions import BotoCoreError, ClientError


def lookup(stack_name: str, output_key: str, client=None) -> str:
    """Read an output of an already deployed CloudFormation stack."""
    if client is None:
        region = os.environ.get("CDK_DEFAULT_REGION") or os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION")
        client = boto3.client("cloudformation", region_name=region)
    try:
        stacks = client.describe_stacks(StackName=stack_name)["Stacks"]
    except (ClientError, BotoCoreError) as exc:
        raise ValueError(f"Could not read stack {stack_name}: {exc}") from exc
    for output in stacks[0].get("Outputs", []):
        if output["OutputKey"] == output_key:
            return output["OutputValue"]
    raise ValueError(f"Stack {stack_name} has no output {output_key}. Redeploy it or pass the value with -c.")


def resolve(context, name: str, stack_context: str, stack_default: str, output_key: str, client=None) -> str:
    """Use -c <name>=... if given, otherwise the output of the stack named by -c <stack_context> (or its default)."""
    value = context(name)
    if value is not None:
        return value
    return lookup(context(stack_context) or stack_default, output_key, client)

"""Register an AWS IoT device or update an existing IoT policy."""

import argparse
import json
import os
from pathlib import Path
import re
import sys

import boto3
from botocore.exceptions import BotoCoreError, ClientError


def aws_name(value: str) -> str:
    if not re.fullmatch(r"[a-zA-Z0-9:_-]{1,128}", value):
        raise argparse.ArgumentTypeError(
            "must be 1-128 ASCII letters, digits, colon, underscore, or hyphen"
        )
    return value


def ensure_exists(client, describe, create, parameter: str, name: str) -> None:
    try:
        getattr(client, describe)(**{parameter: name})
    except ClientError as error:
        if error.response["Error"]["Code"] != "ResourceNotFoundException":
            raise
        try:
            getattr(client, create)(**{parameter: name})
        except ClientError as create_error:
            if create_error.response["Error"]["Code"] != "ResourceAlreadyExistsException":
                raise
            getattr(client, describe)(**{parameter: name})


def write_private_file(path: Path, content: str) -> None:
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as file:
        file.write(content)


def read_policy_document(policy_file: Path) -> str:
    document = policy_file.read_text(encoding="utf-8")
    try:
        parsed = json.loads(document)
    except json.JSONDecodeError as error:
        raise ValueError(f"Invalid policy JSON in {policy_file}: {error}") from error
    if not isinstance(parsed, dict):
        raise ValueError(f"Policy JSON in {policy_file} must be an object")
    return document


def policy_to_create(client, policy_name: str, policy_file: Path | None) -> str | None:
    try:
        client.get_policy(policyName=policy_name)
    except ClientError as error:
        if error.response["Error"]["Code"] != "ResourceNotFoundException":
            raise
        if policy_file is None:
            raise ValueError(
                f"Policy {policy_name!r} does not exist; provide --policy-file to create it"
            ) from error
        return read_policy_document(policy_file)
    if policy_file is not None:
        print(f"Policy {policy_name!r} already exists; --policy-file is ignored.", file=sys.stderr)
    return None


def create_policy(client, policy_name: str, document: str) -> None:
    try:
        client.create_policy(policyName=policy_name, policyDocument=document)
    except ClientError as error:
        if error.response["Error"]["Code"] != "ResourceAlreadyExistsException":
            raise
        client.get_policy(policyName=policy_name)
        print(
            f"Policy {policy_name!r} was created concurrently; existing policy is used "
            "and --policy-file is ignored.",
            file=sys.stderr,
        )


def register_device(
    client, *, thing_name: str, thing_type: str, thing_group: str,
    output_dir: Path, policy_name: str | None, policy_file: Path | None = None,
) -> dict[str, str]:
    if policy_file is not None and not policy_name:
        raise ValueError("--policy-file requires --policy-name")
    # Validate read-only prerequisites before creating resources.
    endpoint = client.describe_endpoint(endpointType="iot:Data-ATS")["endpointAddress"]
    policy_document = policy_to_create(client, policy_name, policy_file) if policy_name else None
    try:
        client.describe_thing(thingName=thing_name)
    except ClientError as error:
        if error.response["Error"]["Code"] != "ResourceNotFoundException":
            raise
    else:
        raise ValueError(f"Thing already exists: {thing_name}; choose a new name")

    output_dir.mkdir(mode=0o700, parents=False, exist_ok=True)
    if next(output_dir.iterdir(), None) is not None:
        raise FileExistsError(f"Output directory is not empty: {output_dir}")

    if policy_name and policy_document is not None:
        create_policy(client, policy_name, policy_document)
    ensure_exists(client, "describe_thing_type", "create_thing_type", "thingTypeName", thing_type)
    ensure_exists(client, "describe_thing_group", "create_thing_group", "thingGroupName", thing_group)
    client.create_thing(thingName=thing_name, thingTypeName=thing_type)
    client.add_thing_to_thing_group(thingName=thing_name, thingGroupName=thing_group)

    certificate = client.create_keys_and_certificate(setAsActive=False)
    certificate_id = certificate["certificateId"]
    certificate_arn = certificate["certificateArn"]
    print(f"Created inactive certificate: {certificate_id}", file=sys.stderr)
    write_private_file(output_dir / "private.key", certificate["keyPair"]["PrivateKey"])
    write_private_file(output_dir / "certificate.pem", certificate["certificatePem"])
    result = {
        "thing_name": thing_name,
        "thing_type": thing_type,
        "thing_group": thing_group,
        "endpoint": endpoint,
        "certificate_id": certificate_id,
        "certificate_arn": certificate_arn,
    }
    write_private_file(output_dir / "device.json", json.dumps(result, indent=2) + "\n")
    client.attach_thing_principal(thingName=thing_name, principal=certificate_arn)
    if policy_name:
        client.attach_policy(policyName=policy_name, target=certificate_arn)
    client.update_certificate(certificateId=certificate_id, newStatus="ACTIVE")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--thing-name", type=aws_name)
    parser.add_argument("--thing-type", type=aws_name)
    parser.add_argument("--thing-group", type=aws_name)
    parser.add_argument("--output-dir", type=Path,
                        help="new or empty credential directory; its parent must exist")
    parser.add_argument("--policy-name", help="AWS IoT policy to attach")
    parser.add_argument("--policy-file", type=Path,
                        help="policy JSON used to create the policy, or update it with --overwrite")
    parser.add_argument(
        "--overwrite", action="store_true",
        help="update only the existing policy using --policy-name and --policy-file",
    )
    parser.add_argument("--region", help="AWS region (otherwise use the AWS SDK configuration)")
    parser.add_argument("--profile", help="AWS profile (otherwise use the AWS SDK configuration)")
    args = parser.parse_args()

    if args.overwrite:
        if not args.policy_name or args.policy_file is None:
            parser.error("--overwrite requires --policy-name and --policy-file")
        if any((args.thing_name, args.thing_type, args.thing_group, args.output_dir)):
            print(
                "Warning: --thing-name, --thing-type, --thing-group and --output-dir "
                "are ignored with --overwrite; only the policy is updated.",
                file=sys.stderr,
            )
    else:
        missing = [
            option for option, value in (
                ("--thing-name", args.thing_name), ("--thing-type", args.thing_type),
                ("--thing-group", args.thing_group), ("--output-dir", args.output_dir),
            ) if value is None
        ]
        if missing:
            parser.error(f"registration requires {', '.join(missing)}")

    try:
        session = boto3.Session(profile_name=args.profile, region_name=args.region)
        client = session.client("iot")
        if args.overwrite:
            document = read_policy_document(args.policy_file)
            response = client.create_policy_version(
                policyName=args.policy_name, policyDocument=document, setAsDefault=True,
            )
            print(json.dumps({
                "policy_name": args.policy_name,
                "policy_version_id": response["policyVersionId"],
            }, indent=2))
            return 0
        result = register_device(
            client, thing_name=args.thing_name, thing_type=args.thing_type,
            thing_group=args.thing_group, output_dir=args.output_dir,
            policy_name=args.policy_name, policy_file=args.policy_file,
        )
    except (BotoCoreError, ClientError, OSError, ValueError) as error:
        if args.overwrite:
            print(f"Policy update failed: {error}", file=sys.stderr)
            print("Check the policy's versions in AWS before retrying.", file=sys.stderr)
        else:
            print(f"Registration failed: {error}", file=sys.stderr)
            print(
                "Resources or credential files may have been created. Check the thing, "
                "certificate ID above, and output directory before retrying; see README.",
                file=sys.stderr,
            )
        return 1

    if not args.policy_name:
        print("Warning: no IoT policy attached; MQTT access is not authorized.", file=sys.stderr)
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())

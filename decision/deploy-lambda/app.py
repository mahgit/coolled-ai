import os

import aws_cdk as cdk

from decision_stack import DecisionStack


app = cdk.App()
secret_name = app.node.try_get_context("secretName")
if not isinstance(secret_name, str) or not secret_name.strip():
    raise ValueError("Specify the existing secret name with -c secretName=...")

DecisionStack(
    app, "LedDecisionStack", secret_name=secret_name,
    env=cdk.Environment(
        account=os.environ.get("CDK_DEFAULT_ACCOUNT"),
        region=os.environ.get("CDK_DEFAULT_REGION"),
    ),
)
app.synth()

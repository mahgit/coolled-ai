import os

import aws_cdk as cdk

from pixellab_stack import PixelLabAnimationStack
from settings import load_settings

app = cdk.App()
PixelLabAnimationStack(
    app,
    "PixelLabAnimationStack",
    settings=load_settings(),
    env=cdk.Environment(
        account=os.environ.get("CDK_DEFAULT_ACCOUNT"),
        region=os.environ.get("AWS_REGION") or os.environ.get("CDK_DEFAULT_REGION"),
    ),
)
app.synth()

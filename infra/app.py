#!/usr/bin/env python3
import os

import aws_cdk as cdk

from suraksha_stack import SurakshaStack

app = cdk.App()
SurakshaStack(
    app,
    # The deployed stack keeps its id: renaming it would build a second stack and a new API URL.
    "AllyStack",
    env=cdk.Environment(
        account=os.getenv("CDK_DEFAULT_ACCOUNT"),
        region=os.getenv("CDK_DEFAULT_REGION", "us-east-1"),
    ),
)
app.synth()

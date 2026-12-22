import json
import re
from pathlib import Path

import aws_cdk as cdk
from aws_cdk import (
    aws_apigateway as apigateway,
    aws_cloudfront as cloudfront,
    aws_cloudfront_origins as origins,
    aws_cognito as cognito,
    aws_iam as iam,
    aws_lambda as lambda_,
    aws_s3 as s3,
    aws_s3_deployment as s3_deployment,
    aws_stepfunctions as sfn,
)
from constructs import Construct

from stack_outputs import lookup, resolve
from workflow import build_definition


ROOT = Path(__file__).parent
# MQTT control devices selectable in the UI. A device name is the AWS IoT thing name used in its topics.
DEVICES = ["ESP32-WROOM-32D"]
# Must match DEBUG_PREFIX in pixellab/deploy-lambda/pixellab_stack.py.
ANIMATION_PREFIX = "debug/"
LAMBDA_ARN = r"arn:(aws|aws-us-gov|aws-cn):lambda:([a-z0-9-]+):(\d{12}):function:[A-Za-z0-9_-]+"


class FrontendStack(cdk.Stack):
    def __init__(
        self, scope: Construct, construct_id: str, *,
        decision_arn: str, pixellab_arn: str, animation_bucket: str, **kwargs: object,
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)

        pool = cognito.UserPool(
            self, "Users",
            self_sign_up_enabled=False,
            sign_in_aliases=cognito.SignInAliases(email=True),
            feature_plan=cognito.FeaturePlan.ESSENTIALS,
            mfa=cognito.Mfa.OPTIONAL,
            mfa_second_factor=cognito.MfaSecondFactor(otp=True, sms=False),
            account_recovery=cognito.AccountRecovery.EMAIL_ONLY,
            removal_policy=cdk.RemovalPolicy.RETAIN,
        )
        domain_prefix = f"decision-{self.account}-{self.region}"
        pool.add_domain(
            "LoginDomain",
            cognito_domain=cognito.CognitoDomainOptions(domain_prefix=domain_prefix),
            managed_login_version=cognito.ManagedLoginVersion.NEWER_MANAGED_LOGIN,
        )

        publisher = lambda_.Function(
            self, "MqttPublisher",
            runtime=lambda_.Runtime.PYTHON_3_12,
            handler="handler.main",
            code=lambda_.Code.from_asset(str(ROOT / "publisher"), exclude=["__pycache__", "*.pyc"]),
            environment={"DEVICES": json.dumps(DEVICES)},
            timeout=cdk.Duration.seconds(30),
        )
        publisher.add_to_role_policy(iam.PolicyStatement(
            actions=["iot:DescribeEndpoint"], resources=["*"],
        ))
        publisher.add_to_role_policy(iam.PolicyStatement(
            actions=["iot:Publish"],
            resources=[
                self.format_arn(service="iot", resource="topic", resource_name=f"devices/{device}/commands/*")
                for device in DEVICES
            ],
        ))

        workflow_role = iam.Role(self, "WorkflowRole", assumed_by=iam.ServicePrincipal("states.amazonaws.com"))
        workflow_role.add_to_policy(iam.PolicyStatement(
            actions=["lambda:InvokeFunction"],
            resources=[decision_arn, pixellab_arn, publisher.function_arn],
        ))
        workflow = sfn.CfnStateMachine(
            self, "Workflow",
            role_arn=workflow_role.role_arn,
            definition=build_definition(decision_arn, pixellab_arn, publisher.function_arn),
            state_machine_type="STANDARD",
        )
        workflow_arn = workflow.attr_arn

        handler = lambda_.Function(
            self, "ApiHandler",
            runtime=lambda_.Runtime.PYTHON_3_12,
            handler="handler.main",
            code=lambda_.Code.from_asset(str(ROOT / "backend"), exclude=["__pycache__", "*.pyc"]),
            environment={
                "WORKFLOW_ARN": workflow_arn,
                "DEVICES": json.dumps(DEVICES),
                "ANIMATION_BUCKET": animation_bucket,
                "ANIMATION_PREFIX": ANIMATION_PREFIX,
            },
            timeout=cdk.Duration.seconds(15),
        )
        handler.add_to_role_policy(iam.PolicyStatement(
            actions=["s3:GetObject"], resources=[f"arn:{self.partition}:s3:::{animation_bucket}/{ANIMATION_PREFIX}*"],
        ))
        handler.add_to_role_policy(iam.PolicyStatement(
            actions=["states:StartExecution"], resources=[workflow_arn],
        ))
        handler.add_to_role_policy(iam.PolicyStatement(
            actions=["states:DescribeExecution"],
            resources=[
                self.format_arn(
                    service="states", resource="execution",
                    resource_name=f"{workflow.attr_name}:*", arn_format=cdk.ArnFormat.COLON_RESOURCE_NAME,
                ),
            ],
        ))

        api = apigateway.RestApi(self, "Api", deploy_options=apigateway.StageOptions(stage_name="prod"))
        authorizer = apigateway.CognitoUserPoolsAuthorizer(self, "Authorizer", cognito_user_pools=[pool])
        executions = api.root.add_resource("api").add_resource("executions")
        for resource in (executions, executions.add_resource("status")):
            resource.add_method(
                "POST", apigateway.LambdaIntegration(handler),
                authorization_type=apigateway.AuthorizationType.COGNITO,
                authorizer=authorizer,
            )

        bucket = s3.Bucket(
            self, "Site",
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            enforce_ssl=True,
            auto_delete_objects=True,
            removal_policy=cdk.RemovalPolicy.DESTROY,
        )
        distribution = cloudfront.Distribution(
            self, "Distribution",
            default_root_object="index.html",
            default_behavior=cloudfront.BehaviorOptions(
                origin=origins.S3BucketOrigin.with_origin_access_control(bucket),
                viewer_protocol_policy=cloudfront.ViewerProtocolPolicy.REDIRECT_TO_HTTPS,
            ),
            additional_behaviors={
                "api/*": cloudfront.BehaviorOptions(
                    origin=origins.HttpOrigin(
                        f"{api.rest_api_id}.execute-api.{self.region}.{self.url_suffix}",
                        origin_path="/prod",
                    ),
                    viewer_protocol_policy=cloudfront.ViewerProtocolPolicy.HTTPS_ONLY,
                    allowed_methods=cloudfront.AllowedMethods.ALLOW_ALL,
                    cache_policy=cloudfront.CachePolicy.CACHING_DISABLED,
                    origin_request_policy=cloudfront.OriginRequestPolicy.ALL_VIEWER_EXCEPT_HOST_HEADER,
                )
            },
        )
        site_url = f"https://{distribution.distribution_domain_name}"
        client = pool.add_client(
            "BrowserClient",
            generate_secret=False,
            o_auth=cognito.OAuthSettings(
                flows=cognito.OAuthFlows(authorization_code_grant=True),
                scopes=[cognito.OAuthScope.OPENID, cognito.OAuthScope.EMAIL],
                callback_urls=[site_url + "/"],
                logout_urls=[site_url + "/"],
            ),
        )
        cognito.CfnManagedLoginBranding(
            self, "LoginBranding",
            user_pool_id=pool.user_pool_id,
            client_id=client.user_pool_client_id,
            use_cognito_provided_values=True,
        )
        config = (
            "window.APP_CONFIG = "
            + cdk.Stack.of(self).to_json_string({
                "clientId": client.user_pool_client_id,
                "loginUrl": f"https://{domain_prefix}.auth.{self.region}.amazoncognito.com"
                + (".cn" if self.partition == "aws-cn" else ""),
                "redirectUri": site_url + "/",
                "devices": DEVICES,
            })
            + ";\n"
        )
        s3_deployment.BucketDeployment(
            self, "DeploySite",
            sources=[
                s3_deployment.Source.asset(str(ROOT / "site")),
                s3_deployment.Source.data("config.js", config),
            ],
            destination_bucket=bucket,
            # Without this, browsers heuristically cache app.js and keep running a previous version after a deploy.
            cache_control=[s3_deployment.CacheControl.no_cache()],
            distribution=distribution,
            distribution_paths=["/*"],
        )
        cdk.CfnOutput(self, "WorkflowArn", value=workflow_arn)
        cdk.CfnOutput(self, "WebsiteUrl", value=site_url)
        cdk.CfnOutput(self, "UserPoolId", value=pool.user_pool_id)
        cdk.CfnOutput(self, "UserPoolClientId", value=client.user_pool_client_id)


app = cdk.App()


def lambda_arn(name: str, value: object) -> re.Match:
    match = re.fullmatch(LAMBDA_ARN, value) if isinstance(value, str) else None
    if not match:
        raise ValueError(f"{name} must be an unqualified Lambda function ARN (arn:aws:lambda:<region>:<account>:function:<name>).")
    return match


context = app.node.try_get_context
decision = lambda_arn("decisionFunctionArn", resolve(context, "decisionFunctionArn", "decisionStack", "LedDecisionStack", "FunctionArn"))
pixellab = lambda_arn(
    "pixellabFunctionArn", resolve(context, "pixellabFunctionArn", "pixellabStack", "PixelLabAnimationStack", "FunctionArn"),
)
if decision.groups()[:3] != pixellab.groups()[:3]:
    raise ValueError("The decision and PixelLab functions must be in the same partition, region and account.")
animation_bucket = context("animationBucket") or lookup(
    context("pixellabStack") or "PixelLabAnimationStack", "DebugBucketName",
)
if not isinstance(animation_bucket, str) or not re.fullmatch(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]", animation_bucket):
    raise ValueError("animationBucket must be the PixelLab DebugBucketName.")
FrontendStack(
    app, "DecisionFrontendStack",
    decision_arn=decision.group(0), pixellab_arn=pixellab.group(0), animation_bucket=animation_bucket,
    env=cdk.Environment(account=decision.group(3), region=decision.group(2)),
)
app.synth()

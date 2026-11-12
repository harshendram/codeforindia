"""Suraksha on AWS.

Edge          Amplify Hosting (Next.js) → Amazon Cognito → API Gateway HTTP API (JWT authorizer)
Compute       AWS Lambda — FastAPI behind the Lambda Web Adapter (container), worker, escalation steps
Reasoning     Amazon Bedrock (Amazon Nova) with a second-region failover; OpenAI as the backup provider
Voice         Sarvam Saaras (STT) and Bulbul (TTS) with Amazon Polly / Transcribe as fallbacks
Data          Amazon DynamoDB, single table, PITR on, daily AWS Backup
Workflow      AWS Step Functions (STANDARD) with `waitForTaskToken` for the family escalation chain
Schedule      Amazon EventBridge, one-minute sweep (reminders, medicine follow-ups, check-ins)
Outreach      Web Push (VAPID); Twilio WhatsApp; SMS by Twilio or Amazon SNS; calls by Twilio or
              Amazon Connect (contact flow + acknowledgement Lambda, opt-in)
Documents     Amazon S3 (7-day lifecycle) -> Amazon Textract -> Amazon Comprehend Medical
Analytics     Amazon Aurora Serverless v2 (PostgreSQL) through the RDS Data API (opt-in)
Durability    SQS dead-letter queue for the worker; failed outreach and workflows raise alarms
Observability CloudWatch metrics, alarms → SNS ops topic, a dashboard; AWS X-Ray on every function

Secrets (VAPID keys, device key, reply-token HMAC, Sarvam / OpenAI / Twilio credentials) live in one
AWS Secrets Manager bundle written by suraksha/scripts/put_secrets.py before the first deploy —
CloudFormation cannot write secret values.

Construct ids and physical names that still say "Ally" belong to resources that are already
deployed; renaming them would make CloudFormation replace the table, user pool and API.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from aws_cdk import CfnOutput, Duration, Fn, RemovalPolicy, Stack
from aws_cdk import aws_apigatewayv2 as apigw
from aws_cdk import aws_apigatewayv2_authorizers as authorizers
from aws_cdk import aws_apigatewayv2_integrations as integrations
from aws_cdk import aws_backup as backup
from aws_cdk import aws_cloudwatch as cw
from aws_cdk import aws_cloudwatch_actions as cw_actions
from aws_cdk import aws_cognito as cognito
from aws_cdk import aws_connect as connect
from aws_cdk import aws_dynamodb as dynamodb
from aws_cdk import aws_ec2 as ec2
from aws_cdk import aws_ecr_assets as ecr_assets
from aws_cdk import aws_events as events
from aws_cdk import aws_events_targets as targets
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_logs as logs
from aws_cdk import aws_rds as rds
from aws_cdk import aws_s3 as s3
from aws_cdk import aws_secretsmanager as secretsmanager
from aws_cdk import aws_sns as sns
from aws_cdk import aws_sqs as sqs
from aws_cdk import aws_stepfunctions as sfn
from constructs import Construct

import connect_flow
from escalation_asl import definition

SURAKSHA_DIR = str(Path(__file__).resolve().parent.parent / "suraksha")
SECRET_NAME = "suraksha/runtime"

#: Routes that cannot carry a Cognito JWT. Each is authenticated inside the app instead.
PUBLIC_ROUTES: tuple[tuple[str, apigw.HttpMethod], ...] = (
    ("/health", apigw.HttpMethod.GET),
    ("/health/deep", apigw.HttpMethod.GET),
    ("/suraksha/push/vapid-public-key", apigw.HttpMethod.GET),
    ("/suraksha/watch", apigw.HttpMethod.POST),  # device key
    ("/suraksha/watch/voice", apigw.HttpMethod.POST),  # device key
    ("/suraksha/watch/pending", apigw.HttpMethod.GET),  # device key
    ("/suraksha/guard/call", apigw.HttpMethod.GET),  # device key (the gate handset)
    ("/suraksha/escalations/reply", apigw.HttpMethod.POST),  # HMAC reply token
    ("/suraksha/twilio/voice/ack", apigw.HttpMethod.POST),  # Twilio signature + HMAC reply token
    ("/suraksha/twilio/inbound", apigw.HttpMethod.POST),  # Twilio signature
    ("/suraksha/twilio/status", apigw.HttpMethod.POST),  # Twilio signature
)


class SurakshaStack(Stack):
    def __init__(self, scope: Construct, construct_id: str, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        ctx = self.node.try_get_context
        model_id = ctx("bedrockModelId") or "us.amazon.nova-2-lite-v1:0"
        failover_region = ctx("bedrockFailoverRegion") or ""
        web_origins = [o for o in (ctx("webOrigins") or "http://localhost:3000").split(",") if o]
        contact_timeout = int(ctx("escalationContactTimeout") or 180)
        investigation_window = str(ctx("investigationWindowMin") or 15)
        # New accounts have a total concurrency limit of 10, which rejects reserved/provisioned
        # concurrency. Both are opt-in once a quota increase is approved.
        provisioned = int(ctx("provisionedConcurrency") or 0)
        worker_reserved = ctx("workerReservedConcurrency")
        arm = (ctx("architecture") or "arm64") == "arm64"
        architecture = lambda_.Architecture.ARM_64 if arm else lambda_.Architecture.X86_64
        platform = ecr_assets.Platform.LINUX_ARM64 if arm else ecr_assets.Platform.LINUX_AMD64

        # ---- data ---------------------------------------------------------------------------
        table = dynamodb.Table(
            self,
            "AllyTable",
            table_name="Suraksha",
            partition_key=dynamodb.Attribute(name="pk", type=dynamodb.AttributeType.STRING),
            sort_key=dynamodb.Attribute(name="sk", type=dynamodb.AttributeType.STRING),
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
            time_to_live_attribute="ttl",
            point_in_time_recovery_specification=dynamodb.PointInTimeRecoverySpecification(point_in_time_recovery_enabled=True),
            removal_policy=RemovalPolicy.RETAIN,
        )
        table.add_global_secondary_index(
            index_name="gsi1",
            partition_key=dynamodb.Attribute(name="gsi1pk", type=dynamodb.AttributeType.STRING),
            sort_key=dynamodb.Attribute(name="gsi1sk", type=dynamodb.AttributeType.STRING),
        )

        # PITR rewinds to any second in the last 35 days; AWS Backup keeps restorable copies that
        # survive the table itself being deleted.
        backup.BackupPlan(
            self,
            "SurakshaBackupPlan",
            backup_plan_name="SurakshaDaily",
            backup_plan_rules=[
                backup.BackupPlanRule(
                    rule_name="DailyRetain35Days",
                    schedule_expression=events.Schedule.cron(hour="3", minute="0"),
                    delete_after=Duration.days(35),
                    start_window=Duration.hours(1),
                    completion_window=Duration.hours(3),
                )
            ],
        ).add_selection("SurakshaTableSelection", resources=[backup.BackupResource.from_dynamo_db_table(table)])

        # ---- durability and alerting ----------------------------------------------------------
        # A failed one-minute sweep lands here instead of vanishing, and raises an alarm.
        worker_dlq = sqs.Queue(
            self,
            "WorkerDlq",
            queue_name="suraksha-worker-dlq",
            retention_period=Duration.days(14),
            enforce_ssl=True,
        )
        ops_topic = sns.Topic(self, "OpsTopic", topic_name="suraksha-ops", display_name="Suraksha operations")

        # ---- documents ------------------------------------------------------------------------
        # Prescriptions too large (or too many pages) for a synchronous Textract read are staged
        # here. Only the medicines Suraksha proposes are kept; the file itself is gone in 7 days.
        documents = s3.Bucket(
            self,
            "DocumentsBucket",
            encryption=s3.BucketEncryption.S3_MANAGED,
            enforce_ssl=True,
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            lifecycle_rules=[
                s3.LifecycleRule(
                    prefix="prescriptions/",
                    expiration=Duration.days(7),
                    abort_incomplete_multipart_upload_after=Duration.days(1),
                )
            ],
            removal_policy=RemovalPolicy.RETAIN,
        )

        # ---- identity -----------------------------------------------------------------------
        pool = cognito.UserPool(
            self,
            "AllyUsers",
            user_pool_name="ally-family",
            self_sign_up_enabled=False,
            sign_in_aliases=cognito.SignInAliases(username=True),
            custom_attributes={
                "parent_id": cognito.StringAttribute(mutable=True, min_len=1, max_len=40),
                "member_id": cognito.StringAttribute(mutable=True, min_len=1, max_len=40),
            },
            password_policy=cognito.PasswordPolicy(min_length=10),
            account_recovery=cognito.AccountRecovery.NONE,
            removal_policy=RemovalPolicy.RETAIN,
        )
        client = pool.add_client(
            "AllyWeb",
            auth_flows=cognito.AuthFlow(user_srp=True, user_password=True),
            generate_secret=False,
            id_token_validity=Duration.hours(1),
            access_token_validity=Duration.hours(1),
            refresh_token_validity=Duration.days(30),
            read_attributes=cognito.ClientAttributes()
            .with_standard_attributes(preferred_username=True)
            .with_custom_attributes("parent_id", "member_id"),
        )
        for group in ("parent", "family"):
            cognito.CfnUserPoolGroup(self, f"Group{group.title()}", user_pool_id=pool.user_pool_id, group_name=group)

        # ---- compute ------------------------------------------------------------------------
        common_env = {
            "SURAKSHA_TABLE": table.table_name,
            "BEDROCK_MODEL_ID": model_id,
            "BEDROCK_FAILOVER_REGION": failover_region,
            "SURAKSHA_LLM_PROVIDER": ctx("llmProvider") or "bedrock",
            "SURAKSHA_OPENAI_MODEL": ctx("openaiModel") or "gpt-4o-mini",
            "SURAKSHA_FALLBACK_PROVIDER": ctx("llmFallback") or "openai",
            "SURAKSHA_SECRET_NAME": SECRET_NAME,
            "SURAKSHA_STT_PROVIDER": ctx("sttProvider") or "sarvam",
            "SURAKSHA_OUTREACH_MODE": ctx("outreachMode") or "auto",
            "ESCALATION_CONTACT_TIMEOUT": str(contact_timeout),
            "INVESTIGATION_WINDOW_MIN": investigation_window,
            "WAKE_GRACE_MIN": str(ctx("wakeGraceMin") or 15),
            "PUBLIC_WEB_URL": web_origins[-1],
            "SURAKSHA_SMS_PROVIDER": ctx("smsProvider") or "twilio",
            "SURAKSHA_VOICE_PROVIDER": ctx("voiceProvider") or "twilio",
            "SNS_SENDER_ID": ctx("snsSenderId") or "",
            "SNS_ENTITY_ID": ctx("snsEntityId") or "",
            "SNS_TEMPLATE_ID": ctx("snsTemplateId") or "",
            "OPS_TOPIC_ARN": ops_topic.topic_arn,
            "DOCUMENTS_BUCKET": documents.bucket_name,
            "CORS_ORIGINS": ",".join(web_origins),
        }

        def image(target: str, cmd: list[str] | None = None) -> lambda_.DockerImageCode:
            return lambda_.DockerImageCode.from_image_asset(
                SURAKSHA_DIR, target=target, platform=platform, cmd=cmd, exclude=[".venv", "tests", ".env"]
            )

        escalation_fn = lambda_.DockerImageFunction(
            self,
            "EscalationStepFn",
            code=image("worker", ["lambda_escalation.handler"]),
            architecture=architecture,
            memory_size=1024,
            timeout=Duration.seconds(30),
            environment=common_env,
            tracing=lambda_.Tracing.ACTIVE,
            log_group=logs.LogGroup(self, "EscalationStepLogs", retention=logs.RetentionDays.TWO_WEEKS),
        )

        state_machine = sfn.StateMachine(
            self,
            "FamilyEscalation",
            state_machine_name="AllyFamilyEscalation",
            state_machine_type=sfn.StateMachineType.STANDARD,
            definition_body=sfn.DefinitionBody.from_string(
                json.dumps(definition(escalation_fn.function_arn, contact_timeout, contact_timeout))
            ),
            logs=sfn.LogOptions(
                destination=logs.LogGroup(self, "EscalationLogs", retention=logs.RetentionDays.TWO_WEEKS),
                level=sfn.LogLevel.ERROR,
            ),
            tracing_enabled=True,
            timeout=Duration.hours(2),
        )
        escalation_fn.grant_invoke(state_machine)

        runtime_env = {**common_env, "SURAKSHA_STATE_MACHINE_ARN": state_machine.state_machine_arn}

        api_fn = lambda_.DockerImageFunction(
            self,
            "ApiFn",
            code=image("api"),
            architecture=architecture,
            memory_size=2048,
            timeout=Duration.seconds(29),
            environment=runtime_env,
            tracing=lambda_.Tracing.ACTIVE,
            log_group=logs.LogGroup(self, "ApiLogs", retention=logs.RetentionDays.TWO_WEEKS),
        )
        worker_fn = lambda_.DockerImageFunction(
            self,
            "WorkerFn",
            code=image("worker", ["lambda_worker.handler"]),
            architecture=architecture,
            memory_size=1024,
            timeout=Duration.seconds(60),
            reserved_concurrent_executions=int(worker_reserved) if worker_reserved else None,
            environment=runtime_env,
            tracing=lambda_.Tracing.ACTIVE,
            dead_letter_queue=worker_dlq,
            log_group=logs.LogGroup(self, "WorkerLogs", retention=logs.RetentionDays.TWO_WEEKS),
        )
        functions = (api_fn, worker_fn, escalation_fn)

        # ---- permissions --------------------------------------------------------------------
        model_regions = [self.region, *([failover_region] if failover_region else [])]
        bedrock = iam.PolicyStatement(
            actions=["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"],
            resources=[
                *(f"arn:aws:bedrock:{region}:{self.account}:inference-profile/{model_id}" for region in model_regions),
                f"arn:aws:bedrock:*::foundation-model/{model_id.split('.', 1)[1]}",
            ],
        )
        voice = iam.PolicyStatement(actions=["polly:SynthesizeSpeech", "transcribe:StartStreamTranscription"], resources=["*"])
        runtime_secret = secretsmanager.Secret.from_secret_name_v2(self, "RuntimeSecret", SECRET_NAME)
        # SendTaskSuccess is authorised by the task token itself; the resource cannot be narrowed
        # without a dependency cycle between the function and the state machine.
        task_tokens = iam.PolicyStatement(actions=["states:SendTaskSuccess", "states:SendTaskFailure"], resources=["*"])
        executions = iam.PolicyStatement(
            actions=["states:StopExecution", "states:DescribeExecution"],
            resources=[f"arn:aws:states:{self.region}:{self.account}:execution:AllyFamilyEscalation:*"],
        )
        for fn in functions:
            table.grant_read_write_data(fn)
            for statement in (bedrock, task_tokens):
                fn.add_to_role_policy(statement)
            runtime_secret.grant_read(fn)
        # Prescriptions: Textract reads the page (from bytes or from the documents bucket) and
        # Comprehend Medical finds the medicines. Neither supports resource-level permissions.
        reading = iam.PolicyStatement(
            actions=[
                "textract:AnalyzeDocument",
                "textract:StartDocumentAnalysis",
                "textract:GetDocumentAnalysis",
                "comprehendmedical:DetectEntitiesV2",
            ],
            resources=["*"],
        )
        # SMS to a phone number is an SNS publish with no topic, so it cannot be narrowed further.
        sms = iam.PolicyStatement(actions=["sns:Publish"], resources=["*"])
        for fn in functions:
            fn.add_to_role_policy(sms)
            ops_topic.grant_publish(fn)
        for fn in (api_fn, worker_fn):
            fn.add_to_role_policy(reading)
            documents.grant_read_write(fn)
        for fn in (api_fn, escalation_fn):
            fn.add_to_role_policy(voice)  # the escalation call script is synthesised there too
        for fn in (api_fn, worker_fn):
            state_machine.grant_start_execution(fn)
            fn.add_to_role_policy(executions)

        # ---- api ----------------------------------------------------------------------------
        api_target: lambda_.IFunction = api_fn
        if provisioned > 0:
            api_target = lambda_.Alias(
                self,
                "ApiLive",
                alias_name="live",
                version=api_fn.current_version,
                provisioned_concurrent_executions=provisioned,
            )
        integration = integrations.HttpLambdaIntegration("ApiIntegration", api_target)
        jwt = authorizers.HttpJwtAuthorizer(
            "CognitoJwt",
            jwt_issuer=f"https://cognito-idp.{self.region}.amazonaws.com/{pool.user_pool_id}",
            jwt_audience=[client.user_pool_client_id],
        )
        http_api = apigw.HttpApi(
            self,
            "AllyHttpApi",
            api_name="suraksha",
            cors_preflight=apigw.CorsPreflightOptions(
                allow_origins=web_origins,
                allow_methods=[apigw.CorsHttpMethod.GET, apigw.CorsHttpMethod.POST, apigw.CorsHttpMethod.DELETE],
                # the watch and the gate handset authenticate with a device key, not a JWT
                allow_headers=["authorization", "content-type", "x-suraksha-device-key", "x-dev-member"],
                max_age=Duration.hours(1),
            ),
        )
        public = apigw.HttpNoneAuthorizer()
        for path, method in PUBLIC_ROUTES:
            http_api.add_routes(path=path, methods=[method], integration=integration, authorizer=public)
        http_api.add_routes(
            path="/{proxy+}",
            methods=[apigw.HttpMethod.GET, apigw.HttpMethod.POST, apigw.HttpMethod.DELETE],
            integration=integration,
            authorizer=jwt,
        )
        stage = http_api.default_stage.node.default_child  # type: ignore[union-attr]
        stage.add_property_override("DefaultRouteSettings", {"ThrottlingBurstLimit": 40, "ThrottlingRateLimit": 20})

        # Twilio signs webhooks over the public URL it called, and calls back to it; every function
        # that builds such a URL needs to know it. A custom domain can override it.
        public_api_url = ctx("publicApiUrl") or http_api.api_endpoint
        # The acknowledgement Lambda resumes a workflow with its task token alone, so it gets the
        # common environment without the state machine ARN — which would make the stack circular.
        ack_fn = self._connect_calls(ctx, functions, image, architecture, common_env, table, runtime_secret, task_tokens)
        self._impact_warehouse(ctx, worker_fn)
        for fn in functions:
            fn.add_environment("PUBLIC_API_URL", public_api_url)

        # ---- schedule -----------------------------------------------------------------------
        events.Rule(
            self,
            "EveryMinuteSweep",
            schedule=events.Schedule.rate(Duration.minutes(1)),
            targets=[targets.LambdaFunction(worker_fn, retry_attempts=0)],
        )

        # ---- observability ------------------------------------------------------------------
        def suraksha_metric(name: str, statistic: str = "Sum") -> cw.Metric:
            return cw.Metric(namespace="Suraksha", metric_name=name, statistic=statistic, period=Duration.minutes(5))

        llm_errors = suraksha_metric("LLMError")
        llm_degraded = suraksha_metric("LLMDegraded")
        outreach_failed = suraksha_metric("OutreachFailed")

        def alarm(construct_id: str, *, metric: cw.IMetric, threshold: float, description: str) -> cw.Alarm:
            created = cw.Alarm(
                self,
                construct_id,
                metric=metric,
                threshold=threshold,
                evaluation_periods=1,
                treat_missing_data=cw.TreatMissingData.NOT_BREACHING,
                alarm_description=description,
            )
            created.add_alarm_action(cw_actions.SnsAction(ops_topic))
            return created

        alarm(
            "LlmErrorsAlarm",
            metric=llm_errors,
            threshold=1,
            description="Model calls are failing; Suraksha shows an explicit error instead of replies.",
        )
        alarm(
            "LlmDegradedAlarm",
            metric=llm_degraded,
            threshold=3,
            description="Turns are repeatedly answered by a backup (second region or OpenAI); the primary is degraded.",
        )
        alarm(
            "ApiErrorsAlarm",
            metric=api_fn.metric_errors(period=Duration.minutes(5)),
            threshold=5,
            description="The API function is throwing; check the ApiLogs log group.",
        )
        alarm(
            "EscalationFailuresAlarm",
            metric=state_machine.metric_failed(period=Duration.minutes(5)),
            threshold=1,
            description="A family escalation did not complete. Someone may not have been contacted.",
        )
        alarm(
            "OutreachFailedAlarm",
            metric=outreach_failed,
            threshold=1,
            description="A WhatsApp, SMS or call could not be sent. Check Twilio credentials and sender numbers.",
        )
        alarm(
            "WorkerDlqAlarm",
            metric=worker_dlq.metric_approximate_number_of_messages_visible(),
            threshold=1,
            description="A one-minute sweep failed; reminders and check-ins may be late.",
        )

        dash = cw.Dashboard(self, "AllyDashboard", dashboard_name="Suraksha")
        dash.add_widgets(
            cw.GraphWidget(
                title="API latency (p90) & errors",
                left=[api_fn.metric_duration(statistic="p90")],
                right=[api_fn.metric_errors()],
            ),
            cw.GraphWidget(
                title="Model latency (ms), errors & degraded turns",
                left=[suraksha_metric("LLMLatency", statistic="p90")],
                right=[llm_errors, llm_degraded],
            ),
            cw.GraphWidget(
                title="Family escalations",
                left=[state_machine.metric_started(), state_machine.metric_succeeded(), state_machine.metric_failed()],
            ),
            cw.GraphWidget(
                title="Outreach (WhatsApp / SMS / calls)",
                left=[suraksha_metric("Outreach")],
                right=[outreach_failed, worker_dlq.metric_approximate_number_of_messages_visible()],
            ),
        )

        CfnOutput(self, "ApiUrl", value=http_api.api_endpoint)
        CfnOutput(self, "UserPoolId", value=pool.user_pool_id)
        CfnOutput(self, "UserPoolClientId", value=client.user_pool_client_id)
        CfnOutput(self, "StateMachineArn", value=state_machine.state_machine_arn)
        CfnOutput(self, "TableName", value=table.table_name)
        CfnOutput(self, "OpsTopicArn", value=ops_topic.topic_arn)
        CfnOutput(self, "DocumentsBucketName", value=documents.bucket_name)
        if ack_fn is not None:
            CfnOutput(self, "ConnectAckFunction", value=ack_fn.function_name)

    # ---- Amazon Connect (opt-in: -c connectInstanceArn=arn:aws:connect:...:instance/...) -----------

    def _connect_calls(
        self,
        ctx: Any,
        functions: tuple[lambda_.Function, ...],
        image: Any,
        architecture: lambda_.Architecture,
        env: dict[str, str],
        table: dynamodb.Table,
        runtime_secret: secretsmanager.ISecret,
        task_tokens: iam.PolicyStatement,
    ) -> lambda_.Function | None:
        """Escalation calls through Amazon Connect instead of Twilio.

        Deploys the contact flow (infra/connect_flow.py), the Lambda it invokes when the person presses
        1, the instance integration that lets the flow call it, and the outbound-call permission.
        """
        instance_arn = ctx("connectInstanceArn")
        if not instance_arn:
            return None
        ack_fn = lambda_.DockerImageFunction(
            self,
            "ConnectAckFn",
            code=image("worker", ["lambda_connect.handler"]),
            architecture=architecture,
            memory_size=512,
            timeout=Duration.seconds(8),
            environment=env,
            tracing=lambda_.Tracing.ACTIVE,
            log_group=logs.LogGroup(self, "ConnectAckLogs", retention=logs.RetentionDays.TWO_WEEKS),
        )
        table.grant_read_write_data(ack_fn)
        runtime_secret.grant_read(ack_fn)
        ack_fn.add_to_role_policy(task_tokens)
        ack_fn.add_permission(
            "ConnectInvoke",
            principal=iam.ServicePrincipal("connect.amazonaws.com"),
            source_arn=instance_arn,
        )
        connect.CfnIntegrationAssociation(
            self,
            "ConnectAckIntegration",
            instance_id=instance_arn,
            integration_type="LAMBDA_FUNCTION",
            integration_arn=ack_fn.function_arn,
        )
        flow = connect.CfnContactFlow(
            self,
            "EscalationCallFlow",
            instance_arn=instance_arn,
            name="Suraksha escalation call",
            type="CONTACT_FLOW",
            description="Speaks the escalation script and turns 'press 1' into an accepted escalation.",
            content=json.dumps(connect_flow.definition(ack_fn.function_arn), ensure_ascii=False),
        )
        # arn:aws:connect:region:account:instance/<instance-id>/contact-flow/<flow-id>
        flow_id = Fn.select(3, Fn.split("/", flow.attr_contact_flow_arn))
        instance_id = Fn.select(1, Fn.split("/", instance_arn))
        outbound = iam.PolicyStatement(actions=["connect:StartOutboundVoiceContact"], resources=[f"{instance_arn}/contact/*"])
        for fn in functions:
            fn.add_environment("CONNECT_INSTANCE_ID", instance_id)
            fn.add_environment("CONNECT_CONTACT_FLOW_ID", flow_id)
            fn.add_environment("CONNECT_SOURCE_PHONE", ctx("connectSourcePhone") or "")
            fn.add_to_role_policy(outbound)
        CfnOutput(self, "ConnectContactFlowId", value=flow_id)
        return ack_fn

    # ---- Aurora Serverless v2 impact warehouse (opt-in: -c analytics=true) -------------------------

    def _impact_warehouse(self, ctx: Any, worker_fn: lambda_.Function) -> None:
        """Programme-wide, de-identified daily impact rows (suraksha/analytics/warehouse.py).

        The worker reaches the cluster through the RDS Data API - HTTPS and IAM - so it stays out of
        the VPC, and the VPC needs no NAT gateway: the database subnets are fully isolated.
        """
        if str(ctx("analytics") or "").lower() not in ("1", "true", "yes"):
            return
        vpc = ec2.Vpc(
            self,
            "AnalyticsVpc",
            max_azs=2,
            nat_gateways=0,
            subnet_configuration=[
                ec2.SubnetConfiguration(name="database", subnet_type=ec2.SubnetType.PRIVATE_ISOLATED, cidr_mask=24)
            ],
        )
        cluster = rds.DatabaseCluster(
            self,
            "ImpactWarehouse",
            engine=rds.DatabaseClusterEngine.aurora_postgres(version=rds.AuroraPostgresEngineVersion.VER_16_6),
            writer=rds.ClusterInstance.serverless_v2("writer"),
            serverless_v2_min_capacity=0.5,
            serverless_v2_max_capacity=2,
            vpc=vpc,
            vpc_subnets=ec2.SubnetSelection(subnet_type=ec2.SubnetType.PRIVATE_ISOLATED),
            enable_data_api=True,
            default_database_name="suraksha_impact",
            credentials=rds.Credentials.from_generated_secret("suraksha_admin"),
            storage_encrypted=True,
            removal_policy=RemovalPolicy.SNAPSHOT,
        )
        cluster.grant_data_api_access(worker_fn)
        worker_fn.add_environment("ANALYTICS_CLUSTER_ARN", cluster.cluster_arn)
        worker_fn.add_environment("ANALYTICS_SECRET_ARN", cluster.secret.secret_arn if cluster.secret else "")
        worker_fn.add_environment("ANALYTICS_DATABASE", "suraksha_impact")
        CfnOutput(self, "ImpactWarehouseArn", value=cluster.cluster_arn)

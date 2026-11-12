"""The AWS-native routes to a person: Amazon SNS for SMS and Amazon Connect for phone calls, plus
the SNS operations topic every serious failure is mirrored to.

These sit beside Twilio in `notify.outreach`, which chooses a provider per channel
(`SURAKSHA_SMS_PROVIDER`, `SURAKSHA_VOICE_PROVIDER`). Request building is separate from sending, so a
dry run builds exactly what a live send would.

India specifics: transactional SMS to Indian numbers must carry the sender's DLT entity id and the
registered template id (TRAI rules); SNS passes them through as `AWS.MM.SMS.EntityId` and
`AWS.MM.SMS.TemplateId`.

Amazon Connect places the call with the script, its language and a signed acknowledgement token as
contact attributes. The contact flow (infra/connect_flow.py) speaks the script with Polly and, when
the person presses 1, invokes `lambda_connect.handler`, which accepts the escalation with that token.
"""

from __future__ import annotations

import asyncio
from functools import lru_cache
from typing import Any

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from config import (
    AWS_REGION,
    CONNECT_CONTACT_FLOW_ID,
    CONNECT_INSTANCE_ID,
    CONNECT_SOURCE_PHONE,
    OPS_TOPIC_ARN,
    SNS_ENTITY_ID,
    SNS_SENDER_ID,
    SNS_TEMPLATE_ID,
)
from core.log import log

_BOTO = Config(retries={"mode": "standard", "max_attempts": 3}, connect_timeout=5, read_timeout=10)
#: Contact attributes are strings of at most 32 KB in total; the script is kept well under.
MAX_SCRIPT_CHARS = 1000


class AwsChannelError(Exception):
    """SNS or Connect refused or could not be reached. Safe to log."""


@lru_cache(maxsize=1)
def _sns() -> Any:
    return boto3.client("sns", region_name=AWS_REGION, config=_BOTO)


@lru_cache(maxsize=1)
def _connect() -> Any:
    return boto3.client("connect", region_name=AWS_REGION, config=_BOTO)


def sns_ready() -> bool:
    """SNS needs no credentials of its own: the function's IAM role is enough."""
    return True


def connect_ready() -> bool:
    return bool(CONNECT_INSTANCE_ID and CONNECT_CONTACT_FLOW_ID)


# ---- request building ---------------------------------------------------------------------


def sms_request(to: str, body: str) -> dict[str, Any]:
    attributes: dict[str, dict[str, str]] = {
        # Transactional, so SNS never drops it for cost reasons.
        "AWS.SNS.SMS.SMSType": {"DataType": "String", "StringValue": "Transactional"},
    }
    if SNS_SENDER_ID:
        attributes["AWS.SNS.SMS.SenderID"] = {"DataType": "String", "StringValue": SNS_SENDER_ID}
    if to.startswith("+91"):
        if SNS_ENTITY_ID:
            attributes["AWS.MM.SMS.EntityId"] = {"DataType": "String", "StringValue": SNS_ENTITY_ID}
        if SNS_TEMPLATE_ID:
            attributes["AWS.MM.SMS.TemplateId"] = {"DataType": "String", "StringValue": SNS_TEMPLATE_ID}
    return {"PhoneNumber": to, "Message": body[:1400], "MessageAttributes": attributes}


def call_request(to: str, script: str, language: str, ack_token: str | None) -> dict[str, Any]:
    attributes = {
        "suraksha_script": script[:MAX_SCRIPT_CHARS],
        "suraksha_language": language if language in ("hi-IN", "en-IN") else "en-IN",
        "suraksha_wants_ack": "true" if ack_token else "false",
    }
    if ack_token:
        attributes["suraksha_ack_token"] = ack_token
    request: dict[str, Any] = {
        "InstanceId": CONNECT_INSTANCE_ID,
        "ContactFlowId": CONNECT_CONTACT_FLOW_ID,
        "DestinationPhoneNumber": to,
        "Attributes": attributes,
    }
    if CONNECT_SOURCE_PHONE:
        request["SourcePhoneNumber"] = CONNECT_SOURCE_PHONE
    return request


# ---- sending ------------------------------------------------------------------------------


async def send_sms(request: dict[str, Any]) -> str:
    """Publish one SMS. Returns the SNS message id."""
    try:
        response = await asyncio.to_thread(lambda: _sns().publish(**request))
    except (ClientError, BotoCoreError) as exc:
        raise AwsChannelError(f"SNS: {exc}") from exc
    return str(response.get("MessageId", ""))


async def start_call(request: dict[str, Any]) -> str:
    """Place one outbound call through Amazon Connect. Returns the contact id."""
    if not connect_ready():
        raise AwsChannelError("Amazon Connect is not configured (CONNECT_INSTANCE_ID / CONNECT_CONTACT_FLOW_ID)")
    try:
        response = await asyncio.to_thread(lambda: _connect().start_outbound_voice_contact(**request))
    except (ClientError, BotoCoreError) as exc:
        raise AwsChannelError(f"Connect: {exc}") from exc
    return str(response.get("ContactId", ""))


async def publish_ops(subject: str, message: str) -> bool:
    """Mirror an operational event to the ops topic. Never raises: alerting must not break care."""
    if not OPS_TOPIC_ARN:
        return False
    try:
        await asyncio.to_thread(lambda: _sns().publish(TopicArn=OPS_TOPIC_ARN, Subject=subject[:99], Message=message[:4000]))
    except (ClientError, BotoCoreError) as exc:
        log("ops_publish_failed", error=str(exc))
        return False
    return True

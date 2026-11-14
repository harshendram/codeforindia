"""The AWS-native routes: SMS through Amazon SNS, calls through Amazon Connect, alerts to the ops topic."""

import asyncio

import pytest
from botocore.exceptions import ClientError

import lambda_connect
from escalation import service, steps
from notify import aws_channels, outreach


class FakeSns:
    def __init__(self, fail: bool = False) -> None:
        self.published: list[dict] = []
        self.fail = fail

    def publish(self, **kwargs):
        if self.fail and "PhoneNumber" in kwargs:
            raise ClientError({"Error": {"Code": "InvalidParameter", "Message": "bad number"}}, "Publish")
        self.published.append(kwargs)
        return {"MessageId": f"sns-{len(self.published)}"}


class FakeConnect:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    def start_outbound_voice_contact(self, **kwargs):
        self.calls.append(kwargs)
        return {"ContactId": f"contact-{len(self.calls)}"}


@pytest.fixture
def aws_routes(monkeypatch):
    """SNS for SMS, Connect for voice, an ops topic, and no Twilio at all."""
    sns, connect = FakeSns(), FakeConnect()
    monkeypatch.setattr(aws_channels, "_sns", lambda: sns)
    monkeypatch.setattr(aws_channels, "_connect", lambda: connect)
    monkeypatch.setattr(aws_channels, "CONNECT_INSTANCE_ID", "instance-1")
    monkeypatch.setattr(aws_channels, "CONNECT_CONTACT_FLOW_ID", "flow-1")
    monkeypatch.setattr(aws_channels, "CONNECT_SOURCE_PHONE", "+18005550100")
    monkeypatch.setattr(aws_channels, "OPS_TOPIC_ARN", "arn:aws:sns:us-east-1:123456789012:suraksha-ops")
    monkeypatch.setattr(aws_channels, "SNS_ENTITY_ID", "1101234567890123456")
    monkeypatch.setattr(aws_channels, "SNS_TEMPLATE_ID", "1107000000000000001")
    monkeypatch.setattr(outreach, "SMS_PROVIDER", "sns")
    monkeypatch.setattr(outreach, "VOICE_PROVIDER", "connect")
    return sns, connect


def test_aws_routes_alone_make_outreach_live(aws_routes):
    """SNS and Connect authenticate with the function's IAM role: no Twilio account is needed."""
    assert outreach.mode() == "live"
    assert outreach.available("sms") and outreach.available("voice")
    assert not outreach.available("whatsapp")


def test_indian_sms_carries_the_dlt_registration(aws_routes):
    request = aws_channels.sms_request("+919845012345", "Amma needs you")
    attrs = request["MessageAttributes"]
    assert attrs["AWS.SNS.SMS.SMSType"]["StringValue"] == "Transactional"
    assert attrs["AWS.MM.SMS.EntityId"]["StringValue"] == "1101234567890123456"
    assert attrs["AWS.MM.SMS.TemplateId"]["StringValue"] == "1107000000000000001"
    assert "AWS.MM.SMS.EntityId" not in aws_channels.sms_request("+14155550100", "hi")["MessageAttributes"]


@pytest.mark.asyncio
async def test_without_twilio_family_is_texted_through_sns(seeded, repo, aws_routes):
    sns, _ = aws_routes
    results = await outreach.send_message(
        "amma", to="+919845012345", body="Please call Amma", member_id="rahul", purpose="test", related_id="r1"
    )
    assert [(r.channel, r.provider, r.status) for r in results] == [("sms", "sns", "queued")]
    assert sns.published[0]["PhoneNumber"] == "+919845012345"
    assert repo.list_outreach("amma", "2000-01-01T00:00:00Z")[0]["provider"] == "sns"


@pytest.mark.asyncio
async def test_a_call_through_connect_carries_the_script_and_the_ack_token(seeded, aws_routes):
    _, connect = aws_routes
    result = await outreach.place_call(
        "amma",
        to="+919845012345",
        say="अम्मा गिर गई हैं।",
        language="hi-IN",
        member_id="rahul",
        purpose="escalation_ask",
        related_id="esc#1",
        ack_token="signed.token",
    )
    assert result.provider == "connect" and result.provider_id == "contact-1"
    call = connect.calls[0]
    assert call["InstanceId"] == "instance-1" and call["ContactFlowId"] == "flow-1"
    assert call["Attributes"]["suraksha_script"] == "अम्मा गिर गई हैं।"
    assert call["Attributes"]["suraksha_ack_token"] == "signed.token"
    assert call["Attributes"]["suraksha_language"] == "hi-IN"


@pytest.mark.asyncio
async def test_a_refused_sms_is_failed_and_reaches_the_ops_topic(seeded, repo, aws_routes, monkeypatch):
    failing = FakeSns(fail=True)
    monkeypatch.setattr(aws_channels, "_sns", lambda: failing)
    results = await outreach.send_message(
        "amma", to="+919845012345", body="hi", member_id="rahul", purpose="test", related_id="r1"
    )
    assert results[-1].status == "failed" and "bad number" in (results[-1].error or "")
    assert failing.published and failing.published[0]["TopicArn"].endswith("suraksha-ops")


@pytest.mark.asyncio
async def test_dry_run_builds_the_aws_request_but_sends_nothing(seeded, aws_routes, monkeypatch):
    sns, _ = aws_routes
    monkeypatch.setattr(outreach, "OUTREACH_MODE", "dry_run")
    results = await outreach.send_message(
        "amma", to="+919845012345", body="hi", member_id="rahul", purpose="test", related_id="r1"
    )
    assert results[0].status == "simulated" and results[0].provider_id.startswith("SIM-")
    assert sns.published == []


@pytest.mark.asyncio
async def test_an_escalation_start_is_mirrored_to_ops(seeded, repo, sfn, pushes, aws_routes):
    sns, _ = aws_routes
    alert = {"id": "al1", "created_at": "2026-09-18T03:30:00Z", "kind": "fall", "status": "investigating"}
    repo.put_alert("amma", alert)
    await service.start("amma", alert, "critical", call_first="rahul")
    assert any("critical escalation started" in m.get("Subject", "") for m in sns.published)


def test_pressing_one_on_a_connect_call_accepts(seeded, repo, sfn, pushes, aws_routes):
    """The contact-flow Lambda runs its own event loop, as it does in Lambda, so this test is sync."""
    repo.update_member("amma", "rahul", phone="+919845012345")
    alert = {"id": "al1", "created_at": "2026-09-18T03:30:00Z", "kind": "no_wake", "status": "investigating"}
    repo.put_alert("amma", alert)

    async def ask_rahul() -> None:
        esc = await service.start("amma", alert, "high")
        state = await steps.init({"parent_id": "amma", "esc_id": esc["id"]})
        await steps.ask_contact({**state, "token": "tok-rahul"})

    asyncio.run(ask_rahul())
    _, connect = aws_routes
    token = connect.calls[-1]["Attributes"]["suraksha_ack_token"]

    event = {"Details": {"ContactData": {"Attributes": {"suraksha_ack_token": token}}, "Parameters": {"digits": "1"}}}
    assert lambda_connect.handler(event, None) == {"result": "accepted"}
    assert sfn.success and sfn.success[0][0] == "tok-rahul"
    # The same token cannot be used twice.
    assert lambda_connect.handler(event, None) == {"result": "already_covered"}


def test_connect_ignores_other_keys_and_forged_tokens(seeded):
    other_key = {"Details": {"ContactData": {"Attributes": {"suraksha_ack_token": "x.y"}}, "Parameters": {"digits": "2"}}}
    assert lambda_connect.handler(other_key, None) == {"result": "not_accepted"}
    forged = {"Details": {"ContactData": {"Attributes": {"suraksha_ack_token": "x.y"}}, "Parameters": {"digits": "1"}}}
    assert lambda_connect.handler(forged, None) == {"result": "invalid"}

"""Offline fixtures: moto DynamoDB, a frozen IST clock, no network (push/SFN/LLM are faked per test)."""

from __future__ import annotations

import os
from datetime import datetime
from typing import Any

os.environ.update(
    {
        "AWS_ACCESS_KEY_ID": "testing",
        "AWS_SECRET_ACCESS_KEY": "testing",
        "AWS_SESSION_TOKEN": "testing",
        "AWS_DEFAULT_REGION": "us-east-1",
        "AWS_REGION": "us-east-1",
        "SURAKSHA_TABLE": "AllyTest",
        "SURAKSHA_HMAC_SECRET": "test-secret",
        "SURAKSHA_DEVICE_KEY": "device-key",
        "SURAKSHA_STATE_MACHINE_ARN": "",
        "SURAKSHA_VAPID_PRIVATE_KEY": "",
        "SURAKSHA_SECRET_NAME": "",
    }
)

import boto3
import pytest
from moto import mock_aws

from core import clock
from policy import consent
from store import repo as repo_mod


@pytest.fixture(autouse=True)
def aws():
    with mock_aws():
        ddb = boto3.resource("dynamodb", region_name="us-east-1")
        table = ddb.create_table(
            TableName="AllyTest",
            KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}, {"AttributeName": "sk", "KeyType": "RANGE"}],
            AttributeDefinitions=[
                {"AttributeName": "pk", "AttributeType": "S"},
                {"AttributeName": "sk", "AttributeType": "S"},
                {"AttributeName": "gsi1pk", "AttributeType": "S"},
                {"AttributeName": "gsi1sk", "AttributeType": "S"},
            ],
            GlobalSecondaryIndexes=[
                {
                    "IndexName": "gsi1",
                    "KeySchema": [
                        {"AttributeName": "gsi1pk", "KeyType": "HASH"},
                        {"AttributeName": "gsi1sk", "KeyType": "RANGE"},
                    ],
                    "Projection": {"ProjectionType": "ALL"},
                }
            ],
            BillingMode="PAY_PER_REQUEST",
        )
        repo_mod.set_repo(repo_mod.Repo(table))
        consent._cache.clear()
        yield
        repo_mod.set_repo(None)


@pytest.fixture(autouse=True)
def frozen_clock():
    clock.set_now(datetime.fromisoformat("2026-09-18T09:00:00+05:30"))
    yield
    clock.set_now(None)


@pytest.fixture
def repo() -> repo_mod.Repo:
    return repo_mod.get_repo()


@pytest.fixture
def seeded(repo) -> dict[str, Any]:
    profile = {
        "name": "Amma",
        "language": "hi-IN",
        "baseline": {"wake_window": ["06:30", "07:45"], "vocal_baseline": {"avg_words_per_min": 105}},
    }
    repo.put_profile("amma", profile)
    for m in [
        {"id": "rahul", "name": "Rahul", "relation": "son", "role": "child", "order": 1},
        {"id": "priya", "name": "Priya", "relation": "daughter", "role": "child", "order": 2},
        {"id": "sunita", "name": "Sunita aunty", "relation": "neighbour", "role": "neighbour", "order": 3},
        {"id": "ramesh", "name": "Ramesh", "relation": "society security", "role": "guard", "order": 0},
    ]:
        repo.put_member("amma", m)
    return profile


@pytest.fixture
def pushes(monkeypatch) -> list[dict[str, Any]]:
    sent: list[dict[str, Any]] = []

    async def fake_send(parent_id: str, audience: str, payload: dict[str, Any]) -> dict[str, Any]:
        sent.append({"audience": audience, **payload})
        return {"sent": 1, "failed": 0}

    from notify import push

    monkeypatch.setattr(push, "send", fake_send)
    return sent


@pytest.fixture
def tool_ctx():
    """Build the ToolContext a Strands agent would hand a companion tool."""
    from types import SimpleNamespace

    from agents.companion import RunEffects

    def make(source: str = "text", tool_use_id: str = "tu-1") -> SimpleNamespace:
        return SimpleNamespace(
            invocation_state={
                "parent_id": "amma",
                "principal": ("Parent", "amma"),
                "language": "hi-IN",
                "effects": RunEffects(),
                "source": source,
            },
            tool_use={"toolUseId": tool_use_id, "name": "tool", "input": {}},
        )

    return make


@pytest.fixture
def twilio(monkeypatch) -> list[tuple[str, dict[str, str]]]:
    """Live outreach against a fake Twilio: every POST is recorded and answered like Twilio would."""
    from notify import outreach

    sent: list[tuple[str, dict[str, str]]] = []

    async def fake_post(resource: str, form: dict[str, str]) -> dict[str, Any]:
        sent.append((resource, form))
        prefix = "CA" if resource == "Calls" else "SM"
        return {"sid": f"{prefix}{len(sent):032d}", "status": "queued"}

    secrets = {
        "TWILIO_ACCOUNT_SID": "AC" + "0" * 32,
        "TWILIO_AUTH_TOKEN": "test-token",
        "TWILIO_WHATSAPP_FROM": "whatsapp:+14155238886",
        "TWILIO_SMS_FROM": "+15005550006",
        "TWILIO_VOICE_FROM": "+15005550006",
    }
    monkeypatch.setattr(outreach, "secret", lambda name: secrets.get(name, ""))
    monkeypatch.setattr(outreach, "OUTREACH_MODE", "live")
    monkeypatch.setattr(outreach, "_twilio_post", fake_post)
    return sent


class FakeSfn:
    def __init__(self) -> None:
        self.success: list[tuple[str, str]] = []
        self.stopped: list[str] = []
        self.started: list[dict[str, Any]] = []
        self.timed_out_tokens: set[str] = set()

    def send_task_success(self, taskToken: str, output: str) -> None:
        from botocore.exceptions import ClientError

        if taskToken in self.timed_out_tokens:
            raise ClientError({"Error": {"Code": "TaskTimedOut", "Message": "timed out"}}, "SendTaskSuccess")
        self.success.append((taskToken, output))

    def stop_execution(self, executionArn: str, cause: str) -> None:
        self.stopped.append(executionArn)

    def start_execution(self, stateMachineArn: str, name: str, input: str) -> dict[str, Any]:
        self.started.append({"name": name, "input": input})
        return {"executionArn": f"arn:aws:states:us-east-1:1:execution:esc:{name}"}


@pytest.fixture
def sfn(monkeypatch) -> FakeSfn:
    fake = FakeSfn()
    from escalation import service

    monkeypatch.setattr(service, "_sfn", lambda: fake)
    monkeypatch.setattr(service, "STATE_MACHINE_ARN", "arn:aws:states:us-east-1:1:stateMachine:esc")
    return fake

"""Bedrock is primary; a second region covers a regional outage, and OpenAI covers the rest.

None of them ever hides an outage: when every link fails, the caller gets an LLMError.
"""

import pytest
from botocore.exceptions import ClientError
from strands.types.exceptions import StructuredOutputException

from agents.schemas import HealthProbe
from core.errors import LLMError
from llm import bedrock as llm


class FakeAgent:
    """Stands in for a Strands agent: succeeds or fails depending on the model it was built with."""

    def __init__(self, *, model, **_kwargs):
        self.model = model

    async def invoke_async(self, prompt, **_kwargs):
        if isinstance(self.model, Exception):
            raise self.model
        return type("R", (), {"structured_output": self.model, "stop_reason": "end_turn", "metrics": None})()


@pytest.fixture
def agent(monkeypatch):
    monkeypatch.setattr(llm, "Agent", FakeAgent)


def throttled() -> ClientError:
    return ClientError({"Error": {"Code": "ThrottlingException", "Message": "slow down"}}, "Converse")


def chain(monkeypatch, *links):
    """links[i] is (name, result, regional_only); result is a model instance or an Exception."""
    monkeypatch.setattr(
        llm,
        "providers",
        lambda: [llm.Provider(name, (lambda _t, r=result: r), regional_only=regional) for name, result, regional in links],
    )


def names() -> list[str]:
    return [provider.name for provider in llm.providers()]


async def test_bedrock_answers_and_the_backup_is_never_called(agent, monkeypatch):
    calls: list[str] = []

    def build(name, value):
        def make(_temp):
            calls.append(name)
            return value

        return make

    monkeypatch.setattr(
        llm,
        "providers",
        lambda: [
            llm.Provider("bedrock", build("bedrock", HealthProbe(ok=True, word="ready"))),
            llm.Provider("openai", build("openai", HealthProbe(ok=True, word="backup"))),
        ],
    )
    out = await llm.structured("probe", "sys", "hi", HealthProbe)
    assert out.word == "ready" and calls == ["bedrock"]


async def test_openai_answers_when_bedrock_is_blocked(agent, monkeypatch):
    chain(
        monkeypatch,
        ("bedrock", StructuredOutputException("Operation not allowed"), False),
        ("openai", HealthProbe(ok=True, word="backup"), False),
    )
    out = await llm.structured("probe", "sys", "hi", HealthProbe)
    assert out.word == "backup"


async def test_a_throttled_region_is_retried_in_the_second_region(agent, monkeypatch):
    chain(
        monkeypatch,
        ("bedrock", throttled(), False),
        ("bedrock@us-west-2", HealthProbe(ok=True, word="west"), True),
        ("openai", HealthProbe(ok=True, word="backup"), False),
    )
    out = await llm.structured("probe", "sys", "hi", HealthProbe)
    assert out.word == "west"


async def test_a_bad_request_skips_the_second_region(agent, monkeypatch):
    """A request that is wrong in one region is wrong in every region; go straight to the backup."""
    chain(
        monkeypatch,
        ("bedrock", StructuredOutputException("no tool call"), False),
        ("bedrock@us-west-2", AssertionError("must not be tried"), True),
        ("openai", HealthProbe(ok=True, word="backup"), False),
    )
    out = await llm.structured("probe", "sys", "hi", HealthProbe)
    assert out.word == "backup"


async def test_when_every_provider_fails_suraksha_says_so(agent, monkeypatch):
    chain(
        monkeypatch,
        ("bedrock", StructuredOutputException("bedrock down"), False),
        ("openai", StructuredOutputException("openai down"), False),
    )
    with pytest.raises(LLMError):
        await llm.structured("probe", "sys", "hi", HealthProbe)


def test_regional_failures_are_recognised():
    assert llm.is_regional_failure(throttled())
    server = ClientError({"Error": {"Code": "Boom"}, "ResponseMetadata": {"HTTPStatusCode": 503}}, "Converse")
    assert llm.is_regional_failure(server)
    bad = ClientError({"Error": {"Code": "ValidationException"}, "ResponseMetadata": {"HTTPStatusCode": 400}}, "Converse")
    assert not llm.is_regional_failure(bad)


async def test_the_second_region_joins_the_chain_only_when_configured(monkeypatch):
    monkeypatch.setattr(llm, "LLM_PROVIDER", "bedrock")
    monkeypatch.setattr(llm, "FALLBACK_PROVIDER", "none")
    monkeypatch.setattr(llm, "BEDROCK_FAILOVER_REGION", "us-west-2")
    assert names() == ["bedrock", "bedrock@us-west-2"]
    monkeypatch.setattr(llm, "BEDROCK_FAILOVER_REGION", "")
    assert names() == ["bedrock"]


async def test_the_backup_can_be_turned_off(monkeypatch):
    monkeypatch.setattr(llm, "LLM_PROVIDER", "bedrock")
    monkeypatch.setattr(llm, "FALLBACK_PROVIDER", "none")
    monkeypatch.setattr(llm, "BEDROCK_FAILOVER_REGION", "")
    monkeypatch.setattr(llm, "secret", lambda name: "sk-test" if name == "OPENAI_API_KEY" else "")
    assert names() == ["bedrock"]


async def test_a_backup_that_is_the_primary_is_not_a_backup(monkeypatch):
    """Setting both to the same provider left Suraksha with no second chance at all."""
    monkeypatch.setattr(llm, "LLM_PROVIDER", "openai")
    monkeypatch.setattr(llm, "FALLBACK_PROVIDER", "openai")
    monkeypatch.setattr(llm, "secret", lambda name: "sk-test" if name == "OPENAI_API_KEY" else "")
    assert llm.fallback_available() is False
    assert names() == ["openai"]


async def test_backup_is_off_without_a_key(monkeypatch):
    monkeypatch.setattr(llm, "LLM_PROVIDER", "bedrock")
    monkeypatch.setattr(llm, "FALLBACK_PROVIDER", "openai")
    monkeypatch.setattr(llm, "BEDROCK_FAILOVER_REGION", "")
    monkeypatch.setattr(llm, "secret", lambda _name: "")
    assert llm.fallback_available() is False
    assert names() == ["bedrock"]


async def test_backup_can_be_disabled_entirely(monkeypatch):
    monkeypatch.setattr(llm, "LLM_PROVIDER", "openai")
    monkeypatch.setattr(llm, "FALLBACK_PROVIDER", "none")
    monkeypatch.setattr(llm, "secret", lambda _name: "a-key")
    assert names() == ["openai"]


async def test_bedrock_remains_available_as_backup(monkeypatch):
    monkeypatch.setattr(llm, "LLM_PROVIDER", "openai")
    monkeypatch.setattr(llm, "FALLBACK_PROVIDER", "bedrock")
    monkeypatch.setattr(llm, "secret", lambda name: "sk-test" if name == "OPENAI_API_KEY" else "")
    assert llm.fallback_available() is True
    assert names() == ["openai", "bedrock"]

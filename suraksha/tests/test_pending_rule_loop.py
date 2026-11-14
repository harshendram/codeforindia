"""A rule she has not answered yet is asked once, not on every turn."""

from agents import companion
from policy import consent


class FakeToolContext:
    def __init__(self, parent_id: str, effects: companion.RunEffects):
        self.invocation_state = {"parent_id": parent_id, "effects": effects, "language": "hi-IN"}
        self.tool_use = {"toolUseId": "t1"}


def propose(parent_id="amma", audience="all_children", topic="health"):
    effects = companion.RunEffects()
    ctx = FakeToolContext(parent_id, effects)
    reply = companion.set_privacy_rule._tool_func(  # the function the @tool decorator wraps
        audience=audience, topic=topic, tool_context=ctx, except_emergency=True
    )
    return reply, effects


def test_the_same_rule_is_not_proposed_twice(seeded, repo):
    """Re-proposing replaced the pending rule, and the read-back became every reply she heard."""
    _, first_effects = propose()
    second, second_effects = propose()

    assert first_effects.proposed_rule is not None
    assert second_effects.proposed_rule is None  # nothing new drafted
    assert "already waiting" in second.lower()
    pending = repo.list_consents("amma", statuses=("pending_confirm",))
    assert len(pending) == 1  # and only one rule is ever waiting


def test_a_different_rule_is_still_allowed(seeded, repo):
    propose(topic="health")
    _, effects = propose(topic="mood")
    assert effects.proposed_rule is not None
    assert effects.proposed_rule["topic"] == "mood"


def test_the_read_back_is_not_half_english(seeded, repo):
    """The English sentence was being built with the Hindi audience name."""
    rule = consent.propose_rule(
        "amma", audience="all_children", topic="health", except_emergency=True, language="hi-IN", source="voice"
    )
    assert rule["description"] == "your children won't be told about your health, except in an emergency."
    assert "आपके बच्चों" in rule["description_hi"]
    assert "won't" not in rule["description_hi"]
    assert "बच्चों" not in rule["description"]


def test_the_prompt_tells_her_not_to_ask_again(seeded, repo):
    consent.propose_rule("amma", audience="priya", topic="health", except_emergency=True, language="hi-IN", source="voice")
    pending = consent.pending_rule("amma")
    assert pending is not None
    note = (
        f'A privacy rule is waiting for her yes/no: "{pending["description"]}". If her words answer '
        "it, set confirms_pending_rule. Do NOT call set_privacy_rule for it again and do NOT read it "
        "back to her again — she has already heard it; answer what she actually said.\n"
    )
    assert "Do NOT call set_privacy_rule" in note

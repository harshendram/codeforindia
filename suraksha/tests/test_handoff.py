"""The handoff note: what the person walking into her home is told, and what they are not."""

import pytest

from agents import handoff
from agents.schemas import HandoffNote
from core.errors import LLMError
from policy import consent
from store.repo import get_repo


@pytest.fixture
def written(monkeypatch):
    """The model only joins the facts; every test asserts on the facts it was given."""
    seen: list[str] = []

    async def fake_structured(task, system, prompt, model, **kwargs):
        seen.append(prompt)
        return HandoffNote(
            headline="She may have fallen at 21:57",
            what_happened="Her watch detected a fall and she said she could not get up.",
            checks=["Can she stand?", "Is she hurt?"],
        )

    monkeypatch.setattr(handoff, "structured", fake_structured)
    return seen


def a_fall_escalation(repo, *, fall_answer="could_not_get_up", severity="critical", timeline=None):
    alert = {
        "id": "alert-1",
        "kind": "fall",
        "created_at": "2026-09-18T16:27:00Z",
        "status": "escalating",
        "tier": 2,
        "fall_answer": fall_answer,
        "judgment": {"severity": severity, "reasons": ["She said she cannot get up"], "confidence": 0.9},
    }
    repo.put_alert("amma", alert)
    esc = {
        "id": "esc-1",
        "alert_id": "alert-1",
        "alert_created_at": alert["created_at"],
        "severity": severity,
        "status": "asking",
        "timeline": timeline if timeline is not None else [{"at": alert["created_at"], "event": "started"}],
    }
    repo.put_escalation("amma", esc)
    return alert, esc


async def test_a_child_is_told_what_happened_and_what_she_said(seeded, repo, written):
    a_fall_escalation(repo)
    note = await handoff.note("amma", "esc-1", viewer_id="rahul")

    assert note["headline"] and note["checks"]
    facts = " ".join(note["facts"])
    assert "possible fall" in facts and "could not" in facts
    assert note["emergency_number"] == "112"
    assert note["written_by"] == "suraksha"


async def test_the_neighbour_sees_the_emergency_and_not_her_medicines(seeded, repo, written):
    """Sunita is let in only by the critical-emergency branch of the base policy, for safety only."""
    repo.put_reminder(
        "amma",
        {"id": "r1", "text": "BP tablet", "status": "active", "due_at": "2026-09-18T03:30:00Z", "kind": "time"},
    )
    a_fall_escalation(repo, timeline=[{"at": "2026-09-18T16:29:00Z", "event": "neighbour_asked"}])

    neighbour = await handoff.note("amma", "esc-1", viewer_id="sunita")
    child = await handoff.note("amma", "esc-1", viewer_id="rahul")

    assert any("possible fall" in line for line in neighbour["facts"])  # she can help
    assert not any("BP tablet" in line for line in neighbour["facts"])  # she is not her nurse
    assert neighbour["withheld"]
    assert any("BP tablet" in line for line in child["facts"])


async def test_a_rule_amma_set_removes_the_health_line_for_that_child(seeded, repo, written):
    """Her voice rule governs the emergency screen too, not just the dashboard."""
    rule = consent.propose_rule(
        "amma", audience="priya", topic="health", except_emergency=False, language="hi-IN", source="voice"
    )
    consent.confirm_rule("amma", rule["id"], True)
    a_fall_escalation(repo)

    priya = await handoff.note("amma", "esc-1", viewer_id="priya")
    rahul = await handoff.note("amma", "esc-1", viewer_id="rahul")

    assert any("keeps her health" in line for line in priya["withheld"])
    assert not rahul["withheld"]
    assert any("possible fall" in line for line in priya["facts"])  # safety is never withheld


async def test_her_conversation_is_never_in_the_note(seeded, repo, written):
    repo.add_turn("amma", "parent", "मैं उठ नहीं पा रही हूँ", source="watch_voice")
    a_fall_escalation(repo)

    note = await handoff.note("amma", "esc-1", viewer_id="rahul")
    assert not any("उठ नहीं" in line for line in note["facts"])
    assert not any("उठ नहीं" in prompt for prompt in written)


async def test_silence_is_reported_as_silence(seeded, repo, written):
    a_fall_escalation(repo, fall_answer="no_answer")
    note = await handoff.note("amma", "esc-1", viewer_id="rahul")
    assert any("did not answer" in line for line in note["facts"])


async def test_the_records_get_through_even_when_the_model_is_down(seeded, repo, monkeypatch):
    async def down(*args, **kwargs):
        raise LLMError("every provider failed")

    monkeypatch.setattr(handoff, "structured", down)
    a_fall_escalation(repo)

    note = await handoff.note("amma", "esc-1", viewer_id="rahul")
    assert note["written_by"] == "records"
    assert note["facts"] and note["headline"]


async def test_the_audit_log_shows_what_each_reader_was_shown(seeded, repo, written):
    a_fall_escalation(repo, timeline=[{"at": "2026-09-18T16:29:00Z", "event": "neighbour_asked"}])
    await handoff.note("amma", "esc-1", viewer_id="sunita")

    rows = get_repo().list_audit("amma")
    decisions = {(r.get("principal_id"), r.get("topic")): r.get("decision") for r in rows}
    assert decisions.get(("sunita", "safety")) == "allow"
    assert decisions.get(("sunita", "health")) == "deny"

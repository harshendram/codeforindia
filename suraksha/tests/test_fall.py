"""Falls from the Wear OS detector: ask her first, then escalate fast if she cannot answer."""

from datetime import timedelta

import pytest

from agents import companion, orchestrator
from agents.schemas import CompanionReply, DeviationJudgment
from core import clock
from policy import consent
from policy.tiers import decide
from scoring import judge


@pytest.fixture
def judged(monkeypatch):
    seen: list[dict] = []

    async def fake_judge(**kwargs):
        seen.append(kwargs)
        return DeviationJudgment(
            concerning=True,
            severity="high",
            confidence=0.7,
            reasons=["no answer after a possible fall"],
            suggested_next="escalate",
        )

    monkeypatch.setattr(judge, "judge", fake_judge)
    return seen


async def test_fall_asks_her_first_and_does_not_escalate_yet(seeded, repo, pushes, sfn):
    out = await orchestrator.on_watch("amma", "fall")
    assert out["fall"] and out["asked_parent"]

    msg = pushes[-1]
    assert msg["audience"] == "parent" and msg["type"] == "investigation"
    assert "गिर" in msg["body"]  # asked in her language
    assert "उठ सकती हैं" in msg["body"]  # "can you get up?", not a vague "are you alright?"
    assert not sfn.started  # family is not contacted yet

    inv = repo.open_investigation("amma")
    assert inv["reason"] == "fall"
    # minutes, not the quarter hour a late wake-up gets
    assert clock.parse_iso(inv["due_at"]) - clock.now() <= timedelta(minutes=2)
    assert repo.list_alerts("amma")[0]["kind"] == "fall"


async def test_duplicate_fall_signals_ask_once(seeded, repo, pushes, sfn):
    await orchestrator.on_watch("amma", "fall")
    second = await orchestrator.on_watch("amma", "fall")
    assert second["skipped"] == "duplicate"
    assert len([p for p in pushes if p["type"] == "investigation"]) == 1


async def test_a_repeated_fall_still_speaks_on_her_wrist(seeded, repo, pushes, sfn):
    """One alert per ten-minute window, but never a silent watch.

    The dedupe key is a ten-minute bucket, so every fall after the first returned no `say` at all
    and the watch simply said nothing — which looks exactly like the fall going unnoticed.
    """
    first = await orchestrator.on_watch("amma", "fall")
    second = await orchestrator.on_watch("amma", "fall")

    assert first["say"] and first["listen"] is True
    assert second["skipped"] == "duplicate"
    assert second["say"] == first["say"]  # she is asked again
    assert second["listen"] is True  # and the watch records her answer
    assert len(repo.list_alerts("amma")) == 1  # without opening a second alert


async def test_a_fall_during_an_escalation_still_asks_her(seeded, repo, pushes, sfn, monkeypatch, judged):
    """Family are already being called; she falls again. The watch must not go quiet on her."""
    await orchestrator.on_watch("amma", "fall")
    inv = repo.open_investigation("amma")
    clock.set_now(clock.now() + timedelta(minutes=3))
    await orchestrator.investigation_timeout("amma", inv)
    assert repo.active_escalation_id("amma")

    clock.set_now(clock.now() + timedelta(minutes=11))  # past the dedupe window, so this is its own fall
    again = await orchestrator.on_watch("amma", "fall")
    assert again["skipped"] == "already_escalating"
    assert again["say"] and again["listen"] is True


async def test_no_answer_after_a_fall_escalates_as_critical(seeded, repo, pushes, sfn, judged):
    await orchestrator.on_watch("amma", "fall")
    inv = repo.open_investigation("amma")
    clock.set_now(clock.now() + timedelta(minutes=3))

    result = await orchestrator.investigation_timeout("amma", inv)
    assert result["escalated"] is True
    assert judged[0]["after_fall"] is True
    esc = repo.list_escalations("amma")[0]
    assert esc["severity"] == "critical"  # the judge said high; policy floors a silent fall at critical


async def test_critical_fall_lets_suraksha_ask_the_neighbour_after_the_children_time_out(seeded, repo):
    """The base Cedar policy already allows this; a fall is what produces the critical severity."""
    allowed = consent.authorize(
        "amma",
        principal=("Neighbour", "sunita"),
        action="contact_neighbour",
        topic="safety",
        requested_by="Suraksha::coordinator",
        context={"severity": "critical", "escalation_timed_out": True},
    )
    assert allowed.allowed


async def test_she_says_she_is_fine_so_nobody_is_called(seeded, repo, pushes, sfn, monkeypatch):
    async def fake_respond(parent_id, text, *, investigating, source, reason=None, heard_language=None, closing=False, **_kw):
        reply = CompanionReply(say="अच्छा हुआ।", language="hi-IN", parent_says_okay=True)
        return reply, companion.RunEffects(), type("G", (), {"denied_tools": []})()

    monkeypatch.setattr(companion, "respond", fake_respond)
    await orchestrator.on_watch("amma", "fall")
    result = await orchestrator.on_parent_turn("amma", "मैं ठीक हूँ, बस थोड़ा फिसल गई", source="voice")

    assert result.get("resolved") and not sfn.started
    assert repo.open_investigation("amma") is None
    assert repo.list_alerts("amma")[0]["status"] == "resolved"


async def test_she_says_she_cannot_get_up_so_her_family_is_called(seeded, repo, pushes, sfn, monkeypatch, judged):
    """A bare "no" trips no keyword gate, so policy — not the model — has to escalate it."""

    async def fake_respond(parent_id, text, *, investigating, source, reason=None, heard_language=None, closing=False, **_kw):
        assert reason == "fall"  # the companion is told which question it just asked
        reply = CompanionReply(say="मैं परिवार को बता रही हूँ।", language="hi-IN", parent_reports_unwell=True)
        return reply, companion.RunEffects(), type("G", (), {"denied_tools": []})()

    monkeypatch.setattr(companion, "respond", fake_respond)
    await orchestrator.on_watch("amma", "fall")
    result = await orchestrator.on_parent_turn("amma", "नहीं", source="watch_voice")

    assert result["escalated"] is True
    assert repo.list_escalations("amma")[0]["severity"] == "critical"


async def test_an_unclear_answer_after_a_fall_still_brings_the_family(seeded, repo, pushes, sfn, monkeypatch, judged):
    """She mumbles something that is neither yes nor a symptom. On the floor, that is not a no-op."""

    async def fake_respond(parent_id, text, *, investigating, source, reason=None, heard_language=None, closing=False, **_kw):
        # Neither flag set: the model could not tell, so it must not be the one deciding.
        return CompanionReply(say="अच्छा।", language="hi-IN"), companion.RunEffects(), type("G", (), {"denied_tools": []})()

    monkeypatch.setattr(companion, "respond", fake_respond)
    await orchestrator.on_watch("amma", "fall")
    result = await orchestrator.on_parent_turn("amma", "पता नहीं", source="watch_voice")

    assert result["escalated"] is True
    assert repo.open_investigation("amma") is None  # not left hanging either


async def test_watch_im_okay_button_also_clears_a_fall(seeded, repo, pushes, sfn):
    await orchestrator.on_watch("amma", "fall")
    out = await orchestrator.on_watch("amma", "im_okay")
    assert out["investigation_closed"] is True
    assert repo.open_investigation("amma") is None


def test_tier_policy_for_falls():
    quiet = decide(None, parent_name="Amma", no_response=True, after_fall=True)
    assert quiet.escalate and quiet.severity == "critical"
    hurt = decide(
        DeviationJudgment(concerning=True, severity="low", confidence=0.3, reasons=[], suggested_next="ask_parent"),
        parent_name="Amma",
        parent_reports_unwell=True,
        after_fall=True,
    )
    assert hurt.escalate and hurt.severity == "critical"


async def test_im_okay_closes_an_alert_whose_escalation_already_finished(seeded, repo, pushes, sfn):
    """Nobody confirmed and the workflow ended; she then says she is fine, so it must not stay open."""
    await orchestrator.on_watch("amma", "fall")
    alert = repo.list_alerts("amma")[0]
    repo.update_alert("amma", alert, status="escalating")  # workflow ran to the end, lock released

    out = await orchestrator.on_watch("amma", "im_okay")
    assert out["alert_resolved"] is True
    assert repo.list_alerts("amma")[0]["status"] == "resolved"
    assert repo.open_alert("amma") is None

"""She falls, she says she cannot get up, and Suraksha rings whoever is actually nearest.

Three fixed beats, in this order, because a fall is the one moment that must not be improvised:
the question on her wrist, the sentence naming who is coming, and the call itself. Nothing is
asked after the third.
"""

import pytest

from agents import fall, guard_call, orchestrator
from core import clock, nearby


@pytest.fixture
def fallen(monkeypatch, seeded, repo, pushes):
    """A fall has been detected and she has been asked whether she can get up.

    Her children's phones report where they are, the way the real seed does: Rahul is in town
    tonight even though he lives in Pune, and Priya is across the city.
    """
    repo.put_profile("amma", {**seeded, "address": "Flat 302, Shanti Apartments, Jayanagar"})
    now = clock.iso(clock.now())
    repo.put_member(
        "amma",
        {
            **(repo.get_member("amma", "rahul") or {}),
            "name_hi": "राहुल",
            "phone": "+919845000001",
            "current_location": {"distance_km": 2.1, "updated_at": now},
        },
    )
    repo.put_member(
        "amma",
        {
            **(repo.get_member("amma", "priya") or {}),
            "name_hi": "प्रिया",
            "phone": "+919845000002",
            "current_location": {"distance_km": 18.4, "updated_at": now},
        },
    )

    async def no_workflow(parent_id, alert, severity, *, call_first=None):
        """Record the escalation the way the state machine would, without Step Functions."""
        esc = {
            "id": "esc1",
            "alert_id": alert["id"],
            "alert_created_at": alert["created_at"],
            "severity": severity,
            "status": "asking",
            "token_version": 1,
            "created_at": clock.iso(clock.now()),
            "timeline": [],
            "contacted": [],
            "current_contact": call_first,
        }
        if call_first:
            esc["call_first"] = call_first
        repo.put_escalation("amma", esc)
        repo.acquire_escalation_lock("amma", "esc1")
        return esc

    monkeypatch.setattr(orchestrator.escalation, "start", no_workflow)
    return repo


def cannot_get_up(monkeypatch):
    """Nothing to fake: the fall script never asks a model anything.

    This makes any model call from here an error, so the path cannot quietly grow one back.
    """

    async def no_model(*args, **kwargs):
        raise AssertionError("the fall script must not call a model")

    monkeypatch.setattr(orchestrator.companion, "respond", no_model)
    monkeypatch.setattr(orchestrator, "_judge_or_none", no_model)


def test_the_nearest_child_is_the_one_who_is_called(fallen):
    """Rahul lives in Pune and Priya in Bengaluru — but tonight Rahul is the one two km away."""
    nearest = nearby.nearest_family("amma")
    assert nearest["id"] == "rahul" and nearest["distance_km"] == pytest.approx(2.1)


@pytest.mark.asyncio
async def test_the_wrist_question_is_fixed_hindi(fallen):
    body = await orchestrator.on_possible_fall("amma", clock.now())
    assert body["say"].endswith("लगता है आप गिर गई हैं। क्या आप उठ सकती हैं?")
    assert body["listen"] is True  # her answer is the whole point of asking


@pytest.mark.asyncio
async def test_she_is_told_who_was_checked_and_who_is_being_called(fallen, monkeypatch):
    await orchestrator.on_possible_fall("amma", clock.now())
    cannot_get_up(monkeypatch)

    result = await orchestrator.on_parent_turn("amma", "मैं उठ नहीं पा रही", source="watch_voice", turn=1)

    say = result["say"]
    assert "मैंने आपकी जगह देख ली है" in say  # the location was checked
    assert "राहुल" in say and "बेटे" in say  # and her son is the nearest
    assert "2 किलोमीटर" in say
    assert "फ़ोन कर रही हूँ" in say  # and she is being told the call is going now
    assert result["language"] == "hi-IN"  # so the Devanagari is not read by an English voice


@pytest.mark.asyncio
async def test_nothing_is_asked_after_that(fallen, monkeypatch):
    await orchestrator.on_possible_fall("amma", clock.now())
    cannot_get_up(monkeypatch)
    result = await orchestrator.on_parent_turn("amma", "मैं उठ नहीं पा रही", source="watch_voice", turn=1)
    assert result["listen"] is False  # the watch stops; the call is what happens next
    assert result["escalated"] is True


@pytest.mark.asyncio
async def test_his_phone_is_the_one_that_rings(fallen, monkeypatch):
    """The handset used to ring only for a guard, so a call to her son rang nowhere."""
    await orchestrator.on_possible_fall("amma", clock.now())
    cannot_get_up(monkeypatch)
    await orchestrator.on_parent_turn("amma", "मैं उठ नहीं पा रही", source="watch_voice", turn=1)

    call = await guard_call.ringing("amma")
    assert call["ringing"] is True
    assert call["recipient_name"] == "Rahul" and call["recipient_role"] == "child"
    assert "राहुल" in call["say"]  # he is greeted by name
    assert any("cannot get up" in line for line in call["facts"])


@pytest.mark.asyncio
async def test_he_is_told_where_she_is(fallen, monkeypatch):
    """Cedar permits her children her location in a critical emergency — he has to reach her."""
    await orchestrator.on_possible_fall("amma", clock.now())
    cannot_get_up(monkeypatch)
    await orchestrator.on_parent_turn("amma", "मैं उठ नहीं पा रही", source="watch_voice", turn=1)

    call = await guard_call.ringing("amma")
    assert call["address"]


@pytest.mark.asyncio
async def test_she_says_she_can_get_up_and_nobody_is_called(fallen, monkeypatch):
    await orchestrator.on_possible_fall("amma", clock.now())
    cannot_get_up(monkeypatch)

    result = await orchestrator.on_parent_turn("amma", "हाँ, मैं उठ सकती हूँ", source="watch_voice", turn=1)

    assert result["escalated"] is False and result["resolved"] is True
    assert result["listen"] is False  # she is not questioned further either way
    assert "मैं यहीं हूँ" in result["say"]
    assert fallen.active_escalation_id("amma") is None


def test_a_stale_location_does_not_decide_who_is_nearest(fallen):
    """Two kilometres away at lunchtime says nothing about tonight."""
    from datetime import timedelta

    old = clock.iso(clock.now() - timedelta(hours=5))
    fallen.update_member("amma", "rahul", current_location={"distance_km": 2.1, "updated_at": old})
    assert nearby.nearest_family("amma")["id"] == "priya"


@pytest.mark.asyncio
async def test_she_is_not_promised_a_call_that_cannot_ring(fallen, monkeypatch):
    """No phone number on file: she is told he has been messaged, never that he is being called."""
    fallen.update_member("amma", "rahul", phone=None)
    await orchestrator.on_possible_fall("amma", clock.now())
    cannot_get_up(monkeypatch)
    result = await orchestrator.on_parent_turn("amma", "मैं उठ नहीं पा रही", source="watch_voice", turn=1)
    assert "संदेश भेजा है" in result["say"] and "फ़ोन कर रही" not in result["say"]


@pytest.mark.asyncio
async def test_silence_is_not_read_as_reassurance(fallen):
    """Anything the keywords cannot read as "I'm fine" gets her someone at the door."""
    assert fall.reads_as_okay("") is False
    assert fall.reads_as_okay("......") is False
    assert fall.reads_as_okay("मैं उठ नहीं पा रही") is False
    assert fall.reads_as_okay("I can't get up") is False
    assert fall.reads_as_okay("हाँ ठीक हूँ") is True
    assert fall.reads_as_okay("yes I can get up") is True

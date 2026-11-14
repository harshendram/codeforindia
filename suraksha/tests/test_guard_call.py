"""The call to the guard: it rings only for him, and it says only what he needs."""

import pytest

from agents import guard_call
from escalation import tokens


@pytest.fixture(autouse=True)
def spoken(monkeypatch):
    async def fake_tts(text, language):
        return {"audio_base64": "QUJD", "mime_type": "audio/mpeg", "text": text, "language": language}

    monkeypatch.setattr(guard_call.speech, "synthesize", fake_tts)


def asking(repo, contact: str, *, severity: str = "critical", fall_answer: str = "could_not_get_up"):
    repo.put_alert(
        "amma",
        {
            "id": "alert-1",
            "kind": "fall",
            "created_at": "2026-09-19T06:20:33Z",
            "status": "escalating",
            "fall_answer": fall_answer,
        },
    )
    repo.put_escalation(
        "amma",
        {
            "id": "esc-1",
            "alert_id": "alert-1",
            "severity": severity,
            "status": "asking",
            "current_contact": contact,
            "token_version": 1,
            "timeline": [],
            "created_at": "2026-09-19T06:20:33Z",
        },
    )
    repo.acquire_escalation_lock("amma", "esc-1")


async def test_the_handset_rings_when_suraksha_is_asking_the_guard(seeded, repo):
    asking(repo, "ramesh")
    call = await guard_call.ringing("amma", speak=True)

    assert call["ringing"] is True
    assert call["guard_name"] == "Ramesh"
    assert "गिर" in call["say"] and "उठ नहीं" in call["say"]  # what happened, in his language
    assert call["tts"]["audio_base64"]  # he hears it when he picks up
    assert tokens.verify(call["reply_token"])["contact"] == "ramesh"


async def test_the_ring_itself_costs_no_speech(seeded, repo, monkeypatch):
    """Ten seconds of synthesis on every 2.5s poll left the handset behind the escalation."""
    spoke: list[str] = []

    async def fake_tts(text, language):
        spoke.append(text)
        return {"audio_base64": "QUJD", "mime_type": "audio/mpeg", "text": text, "language": language}

    monkeypatch.setattr(guard_call.speech, "synthesize", fake_tts)
    asking(repo, "ramesh")

    ring = await guard_call.ringing("amma")
    assert ring["ringing"] is True and "tts" not in ring and spoke == []

    picked_up = await guard_call.ringing("amma", speak=True)
    assert picked_up["tts"]["audio_base64"] and len(spoke) == 1


async def test_it_rings_for_whoever_is_being_called(seeded, repo):
    """It used to ring only for a guard, so a fall that called her son rang nowhere."""
    asking(repo, "rahul")
    call = await guard_call.ringing("amma")
    assert call["ringing"] is True and call["recipient_name"] == "Rahul"


async def test_it_does_not_ring_for_somebody_off_the_roster(seeded, repo):
    asking(repo, "stranger")
    assert (await guard_call.ringing("amma"))["ringing"] is False


async def test_it_does_not_ring_when_nothing_is_happening(seeded, repo):
    assert (await guard_call.ringing("amma"))["ringing"] is False


async def test_he_is_told_where_she_is(seeded, repo):
    repo.put_profile("amma", {**repo.get_profile("amma"), "address": "Flat 3B, Shanti Apartments"})
    asking(repo, "ramesh")
    call = await guard_call.ringing("amma")

    assert "Flat 3B" in call["address"]
    assert any("Flat 3B" in line for line in call["facts"])
    assert "Flat 3B" in call["say"]


async def test_he_is_never_told_what_is_wrong_with_her(seeded, repo):
    repo.put_reminder("amma", {"id": "r1", "text": "BP tablet", "status": "active", "kind": "time"})
    asking(repo, "ramesh")
    call = await guard_call.ringing("amma")

    assert not any("BP tablet" in line for line in call["facts"])
    assert call["withheld"]  # and the screen says so, rather than hiding the hole


async def test_a_quieter_alert_never_rings_him(seeded, repo):
    """Cedar only opens for him at critical severity, so a medium alert cannot call a stranger."""
    asking(repo, "ramesh", severity="medium")
    call = await guard_call.ringing("amma")

    assert call["ringing"] is True  # the workflow asked, but…
    assert call["facts"] == [] and not call["address"]  # …Cedar gave him nothing to be told

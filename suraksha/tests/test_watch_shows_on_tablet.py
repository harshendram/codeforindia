"""A conversation held on her wrist appears on her tablet as it happens.

The watch and the tablet write to the same conversation, so the turns were already shared. What the
tablet could not tell was where a turn was spoken, or that one was going on right now — which is
what lets it say "अभी घड़ी पर बातचीत हो रही है" instead of looking idle while she is talking.
"""

import pytest

from agents import orchestrator
from core import clock


@pytest.fixture
def watch(monkeypatch, seeded, repo, pushes):
    from agents import companion
    from agents.schemas import CompanionReply

    repo.put_reminder(
        "amma",
        {"id": "r1", "text": "बीपी की गोली लेना", "kind": "after_wake", "recurrence": "daily", "status": "active"},
    )

    async def fake_respond(parent_id, text, **kwargs):
        say = "बीपी की गोली ले ली आपने?" if not text else "अच्छा है। कुछ खाया आपने?"
        return CompanionReply(say=say, language="hi-IN"), companion.RunEffects(), type("G", (), {"denied_tools": []})()

    async def no_judge(*args, **kwargs):
        return None

    monkeypatch.setattr(orchestrator.companion, "respond", fake_respond)
    monkeypatch.setattr(orchestrator, "_judge_or_none", no_judge)
    return repo


@pytest.mark.asyncio
async def test_wrist_turns_reach_the_tablet_marked_as_hers(watch):
    await orchestrator.on_parent_turn("amma", "", source="watch_voice", turn=0)
    await orchestrator.on_parent_turn("amma", "हाँ, ले ली", source="watch_voice", turn=1)

    state = orchestrator.snapshot("amma", viewer="parent")
    said = state["transcript"]
    assert [t["speaker"] for t in said] == ["suraksha", "parent", "suraksha"]
    assert all(t["on_watch"] for t in said)  # every one of them was spoken on her wrist
    assert state["watch_live"] is True  # so the tablet says so rather than looking idle


@pytest.mark.asyncio
async def test_the_tablet_does_not_claim_a_conversation_that_has_ended(watch, monkeypatch):
    await orchestrator.on_parent_turn("amma", "", source="watch_voice", turn=0)

    later = clock.now() + __import__("datetime").timedelta(seconds=orchestrator.WATCH_LIVE_SEC + 30)
    monkeypatch.setattr(clock, "now", lambda: later)
    assert orchestrator.snapshot("amma", viewer="parent")["watch_live"] is False


@pytest.mark.asyncio
async def test_a_turn_typed_on_the_tablet_is_not_marked_as_the_watch(seeded, repo, pushes, monkeypatch):
    from agents import companion
    from agents.schemas import CompanionReply

    async def fake_respond(parent_id, text, **kwargs):
        return (
            CompanionReply(say="ठीक है अम्मा।", language="hi-IN"),
            companion.RunEffects(),
            type("G", (), {"denied_tools": []})(),
        )

    monkeypatch.setattr(companion, "respond", fake_respond)
    await orchestrator.on_parent_turn("amma", "मैंने चाय पी ली", source="tablet_text")

    state = orchestrator.snapshot("amma", viewer="parent")
    assert not any(t["on_watch"] for t in state["transcript"])
    assert state["watch_live"] is False


def test_family_still_never_see_her_conversation(seeded, repo):
    state = orchestrator.snapshot("amma", viewer="family")
    assert state["transcript"] == []
    assert "watch_live" not in state


@pytest.mark.asyncio
async def test_the_fall_question_counts_as_the_watch(watch):
    """It is posted to her tablet as well, but her wrist is where she heard it and answered it."""
    from proactive import channel

    await orchestrator.on_possible_fall("amma", clock.now())
    channel.claim("amma", "parent")  # the tablet picks the message up and it becomes a turn

    state = orchestrator.snapshot("amma", viewer="parent")
    asked = [t for t in state["transcript"] if "उठ सकती" in t["text"]]
    assert asked and all(t["on_watch"] for t in asked)


@pytest.mark.asyncio
async def test_an_ordinary_tablet_message_is_not_the_watch(watch):
    """A morning note she was never asked about on her wrist must not claim to be from it."""
    from proactive import channel

    await channel.post("amma", audience="parent", kind="morning", body="सुप्रभात अम्मा।", related_id="m1")
    channel.claim("amma", "parent")

    state = orchestrator.snapshot("amma", viewer="parent")
    assert not any(t["on_watch"] for t in state["transcript"] if "सुप्रभात" in t["text"])

"""When no model can answer, the wrist check-in is still three fixed beats (agents/checkin.py).

The companion agent holds the wrist check-in normally (see test_watch_voice.py). These tests make
every model call fail and check that she still gets a complete, gentle check-in: asked about her
medicine by name, then whether she has eaten, then let go — and that a clear "yes" about her
medicine is still recorded.
"""

import pytest

from agents import checkin, orchestrator
from core.errors import LLMError


@pytest.fixture
def watch(monkeypatch, seeded, repo, pushes):
    """A watch check-in with her real reminder in place, and every model call failing."""
    repo.put_profile("amma", {**seeded, "name_hi": "अम्मा"})  # as the real seed has her
    repo.put_reminder(
        "amma",
        {"id": "r1", "text": "बीपी की गोली लेना", "kind": "after_wake", "recurrence": "daily", "status": "active"},
    )

    async def model_down(*args, **kwargs):
        raise LLMError("down", detail="test")

    async def no_judge(*args, **kwargs):
        return None

    monkeypatch.setattr(orchestrator.companion, "respond", model_down)
    monkeypatch.setattr(orchestrator, "_judge_or_none", no_judge)
    return repo


async def beat(text: str, turn: int) -> dict:
    return await orchestrator.on_parent_turn("amma", text, source="watch_voice", turn=turn)


@pytest.mark.asyncio
async def test_it_opens_by_asking_about_her_tablet_by_name(watch):
    """ "बीपी की गोली", from her own reminder — not "दवा"."""
    first = await beat("", 0)
    assert "बीपी की गोली ले ली आपने?" in first["say"]
    assert "अम्मा" in first["say"]
    assert first["listen"] is True
    assert first["offline"] is True


@pytest.mark.asyncio
async def test_the_greeting_follows_the_clock(watch):
    for hour, word in ((9, "सुप्रभात"), (14, "नमस्ते"), (20, "शुभ संध्या")):
        assert checkin.opening({"name": "Amma"}, hour=hour, tablet="बीपी की गोली").startswith(word)


@pytest.mark.asyncio
async def test_yes_and_no_are_acknowledged_differently(watch):
    assert checkin.after_tablet("हाँ, ले ली") == "अच्छा है। कुछ खाया आपने?"
    assert checkin.after_tablet("नहीं, भूल गई") == "कोई बात नहीं, अभी ले लीजिए। कुछ खाया आपने?"
    assert checkin.after_tablet("...") == "ठीक है। कुछ खाया आपने?"


@pytest.mark.asyncio
async def test_the_second_beat_asks_whether_she_has_eaten(watch):
    second = await beat("हाँ, ले ली", 1)
    assert "कुछ खाया आपने?" in second["say"]
    assert second["listen"] is True  # her answer to this is the last thing it waits for


@pytest.mark.asyncio
async def test_the_third_beat_closes_and_stops(watch):
    third = await beat("हाँ, खा लिया", 2)
    assert "सुनकर अच्छा लगा" in third["say"] and "मैं यहीं हूँ" in third["say"]
    assert third["listen"] is False


@pytest.mark.asyncio
async def test_not_eating_is_answered_gently(watch):
    third = await beat("नहीं, अभी नहीं खाया", 2)
    assert "थोड़ा कुछ खा लीजिएगा" in third["say"]
    assert third["listen"] is False


@pytest.mark.asyncio
async def test_feeling_unwell_ends_it_gently(watch):
    third = await beat("तबीयत ठीक नहीं लग रही", 2)
    assert "आराम कीजिए" in third["say"]
    assert third["listen"] is False


@pytest.mark.asyncio
async def test_she_is_let_go_if_she_keeps_talking(watch):
    """The watch stops at three beats, but a late turn must never be answered with silence."""
    assert (await beat("और एक बात", 3))["listen"] is False


@pytest.mark.asyncio
async def test_the_whole_check_in_is_written_to_her_conversation_once(watch):
    await beat("", 0)
    await beat("हाँ, ले ली", 1)
    await beat("हाँ, खा लिया", 2)
    speakers = [t["speaker"] for t in watch.recent_turns("amma")]
    assert speakers == ["suraksha", "parent", "suraksha", "parent", "suraksha"]


@pytest.mark.asyncio
async def test_a_clear_yes_about_her_medicine_is_still_recorded(watch):
    result = await beat("हाँ, ले ली", 1)
    assert result["medicines_taken"] == ["r1"] and result["messages_sent"] == []
    from core import clock

    assert watch.get_adherence("amma", clock.local_date(), "r1")["status"] == "taken"


@pytest.mark.asyncio
async def test_a_no_records_nothing(watch):
    result = await beat("नहीं, भूल गई", 1)
    assert result["medicines_taken"] == []

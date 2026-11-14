"""Proactive only with a reason (the evening check-in), and continuity beyond the last few turns
(the nightly summary)."""

import pytest

from agents.schemas import DaySummary, EveningCheckin, MemoryCandidate
from core import clock
from core.errors import LLMError
from memory import store as memory
from memory import summary
from proactive import channel, evening, reminders


def evening_time():
    return clock.at_local(clock.local_date(), "20:35")


@pytest.mark.asyncio
async def test_a_pending_medicine_is_a_reason_to_ask(seeded, repo, pushes, monkeypatch):
    reminders.create(
        "amma",
        reminders.ReminderSpec(
            text="शुगर की गोली लेना",
            kind="time",
            time_hhmm="20:00",
            recurrence="daily",
            category="medicine",
            medicine_name="शुगर की गोली",
        ),
        created_by="test",
    )
    repo.set_day_if_absent("amma", clock.local_date(), "checkin_at", clock.iso(clock.now()))
    seen = {}

    async def fake_structured(task, system, prompt, output, **kwargs):
        seen["facts"] = prompt
        return EveningCheckin(text="शुभ संध्या अम्मा। शुगर की गोली ले ली?", language="hi-IN")

    monkeypatch.setattr(evening, "structured", fake_structured)
    assert await evening.maybe_run("amma", evening_time()) is True
    assert "शुगर की गोली" in seen["facts"]
    assert await evening.maybe_run("amma", evening_time()) is False  # once a day
    assert [m["kind"] for m in channel.claim("amma", "parent")] == ["evening"]


@pytest.mark.asyncio
async def test_a_quiet_day_with_nothing_pending_stays_quiet(seeded, repo, pushes):
    repo.set_day_if_absent("amma", clock.local_date(), "checkin_at", clock.iso(clock.now()))
    assert await evening.maybe_run("amma", evening_time()) is False


@pytest.mark.asyncio
async def test_without_a_model_the_evening_line_is_still_kind(seeded, repo, pushes, monkeypatch):
    async def down(*args, **kwargs):
        raise LLMError("down", detail="test")

    monkeypatch.setattr(evening, "structured", down)
    assert await evening.maybe_run("amma", evening_time()) is True
    assert "आज का दिन कैसा रहा?" in channel.claim("amma", "parent")[0]["body"]


@pytest.mark.asyncio
async def test_the_night_summary_keeps_her_day_and_what_lasts(seeded, repo, monkeypatch):
    for text in ("आरव का पेपर सोमवार को है", "घुटने में थोड़ा दर्द है"):
        repo.add_turn("amma", "parent", text)
        repo.add_turn("amma", "suraksha", "अच्छा।")

    async def fake_structured(task, system, prompt, output, **kwargs):
        assert "आरव" in prompt
        return DaySummary(
            summary="She talked about Aarav's exam and a sore knee.",
            memories=[MemoryCandidate(text="Grandson Aarav has an exam on Monday", category="event", until="2026-09-21")],
        )

    monkeypatch.setattr(summary, "structured", fake_structured)
    night = clock.at_local(clock.local_date(), "22:45")
    assert await summary.maybe_run("amma", night) is True
    assert repo.get_day("amma", clock.local_date())["summary"].startswith("She talked")
    assert memory.coming_up("amma", {"2026-09-21"}) == ["Grandson Aarav has an exam on Monday"]
    assert await summary.maybe_run("amma", night) is False  # once a night


@pytest.mark.asyncio
async def test_no_conversation_no_summary(seeded, repo):
    assert await summary.maybe_run("amma", clock.at_local(clock.local_date(), "22:45")) is False

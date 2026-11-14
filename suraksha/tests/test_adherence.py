"""Medicines: reminded, asked about again, recorded as taken or missed — and a child told only if she allows."""

from datetime import timedelta

import pytest

from agents import companion
from config import MED_FOLLOWUP_MIN, MED_MISSED_MIN
from core import clock
from policy import consent
from proactive import channel, reminders


def bp(**overrides):
    spec = {
        "text": "बीपी की गोली लेना",
        "kind": "time",
        "time_hhmm": "09:30",
        "recurrence": "daily",
        "category": "medicine",
        "medicine_name": "बीपी की गोली",
    }
    return reminders.ReminderSpec(**{**spec, **overrides})


def at(hhmm: str, day: str = "2026-09-18"):
    return clock.at_local(day, hhmm)


def test_weekly_reminders_land_on_her_days():
    spec = reminders.ReminderSpec(
        text="dialysis", kind="time", time_hhmm="08:00", recurrence="weekly", days_of_week=["thu", "mon"]
    )
    assert spec.days_of_week == ["mon", "thu"]
    due = reminders.first_due(spec, clock.now())  # Friday 18 Sep 2026, 09:00
    assert clock.local_date(due) == "2026-09-21" and clock.hhmm(due) == "08:00"  # the next Monday
    with pytest.raises(ValueError):
        reminders.ReminderSpec(text="dialysis", kind="time", time_hhmm="08:00", recurrence="weekly")


def test_weekly_confirmation_names_the_days():
    spec = reminders.ReminderSpec(
        text="go for dialysis", kind="time", time_hhmm="08:00", recurrence="weekly", days_of_week=["mon", "thu"]
    )
    assert reminders.confirmation(spec, "en-IN").endswith("every Monday, Thursday.")
    assert "सोमवार" in reminders.confirmation(spec, "hi-IN")


@pytest.mark.asyncio
async def test_an_unconfirmed_dose_is_asked_about_then_recorded_missed(seeded, repo, pushes):
    saved = reminders.create("amma", bp(), created_by="test")
    assert await reminders.fire_due(at("09:31")) == 1

    assert await reminders.fire_followups(at("09:31") + timedelta(minutes=MED_FOLLOWUP_MIN)) == 1
    asked = channel.claim("amma", "parent")
    assert [m["kind"] for m in asked] == ["reminder", "medicine_check"]
    assert "बीपी की गोली ले ली?" in asked[1]["body"]

    assert await reminders.fire_followups(at("09:31") + timedelta(minutes=MED_MISSED_MIN)) == 1
    assert repo.get_adherence("amma", "2026-09-18", saved["id"])["status"] == "missed"
    told = [p for p in pushes if p["type"] == "medicine_missed"]
    assert [p["audience"] for p in told] == ["rahul"]  # one child, gently — not everyone


@pytest.mark.asyncio
async def test_a_child_she_keeps_her_health_from_is_not_told(seeded, repo, pushes):
    for child in ("rahul", "priya"):
        rule = consent.propose_rule(
            "amma", audience=child, topic="health", except_emergency=True, language="en-IN", source="voice"
        )
        consent.confirm_rule("amma", rule["id"], True)
    reminders.create("amma", bp(), created_by="test")
    await reminders.fire_due(at("09:31"))
    await reminders.fire_followups(at("09:31") + timedelta(minutes=MED_FOLLOWUP_MIN))
    await reminders.fire_followups(at("09:31") + timedelta(minutes=MED_MISSED_MIN))
    assert not [p for p in pushes if p["type"] == "medicine_missed"]


@pytest.mark.asyncio
async def test_taking_it_stops_the_follow_up_and_counts_once(seeded, repo, pushes):
    saved = reminders.create("amma", bp(), created_by="test")
    await reminders.fire_due(at("09:31"))
    assert reminders.mark_taken("amma", "बीपी की गोली", source="tablet")["id"] == saved["id"]
    assert reminders.mark_taken("amma", saved["id"], source="watch") is not None
    assert repo.get_day("amma", "2026-09-18")["reminders_done"] == 1  # two confirmations, one dose
    assert await reminders.fire_followups(at("09:31") + timedelta(minutes=MED_MISSED_MIN)) == 0
    assert channel.claim("amma", "parent") == []  # the waiting reminder was retired on both devices
    assert channel.claim("amma", "parent_watch") == []


@pytest.mark.asyncio
async def test_snoozing_reminds_again_and_still_counts_the_same_dose(seeded, repo, pushes):
    saved = reminders.create("amma", bp(), created_by="test")
    await reminders.fire_due(at("09:31"))
    copy = reminders.snooze("amma", saved["id"], 10)
    assert copy["parent_reminder_id"] == saved["id"]
    assert await reminders.fire_due(clock.now() + timedelta(minutes=11)) == 1
    reminders.mark_taken("amma", copy["id"], source="watch")
    assert repo.get_adherence("amma", "2026-09-18", saved["id"])["status"] == "taken"


def test_cancelled_reminders_stop(seeded, repo):
    saved = reminders.create("amma", bp(), created_by="test")
    assert reminders.cancel("amma", "BP tablet बीपी")["id"] == saved["id"]
    assert reminders.active("amma") == []


def test_due_medicines_are_today_and_unconfirmed(seeded, repo):
    reminders.create("amma", bp(), created_by="test")
    reminders.create("amma", bp(text="शुगर की गोली लेना", medicine_name="शुगर की गोली", time_hhmm="20:00"), created_by="test")
    reminders.create("amma", reminders.ReminderSpec(text="call the plumber", kind="time", time_hhmm="18:00"), created_by="test")
    assert [reminders.spoken_name(r) for r in reminders.due_medicines_today("amma")] == ["बीपी की गोली", "शुगर की गोली"]


def test_the_tools_she_uses_by_voice(seeded, tool_ctx):
    ctx = tool_ctx()
    assert (
        companion.create_reminder(
            "take Metformin", "time", ctx, time_hhmm="21:00", recurrence="daily", category="medicine", medicine_name="Metformin"
        )
        == "Reminder saved."
    )
    assert "Metformin" in companion.list_reminders(ctx)
    assert companion.mark_medicine_taken("Metformin", ctx) == "Recorded as taken."
    assert companion.snooze_reminder("Metformin", 15, ctx) == "Snoozed."
    assert companion.cancel_reminder("Metformin", ctx) == "Reminder cancelled."
    effects = ctx.invocation_state["effects"]
    assert len(effects.reminders) == 1 and effects.medicines_taken and effects.reminders_snoozed and effects.reminders_cancelled
    assert companion.cancel_reminder("nothing like this", ctx).startswith("Could not")

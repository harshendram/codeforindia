"""Impact numbers come from real records only: simulated history and dry-run sends are not counted as real."""

import importlib

import pytest
from fastapi.testclient import TestClient

import impact
from core import clock
from notify import outreach
from proactive import reminders


@pytest.mark.asyncio
async def test_counts_come_from_records(seeded, repo, pushes):
    repo.update_day("amma", clock.days_ago(1), wake_at="2026-09-17T01:30:00Z", checkin_at="2026-09-17T02:30:00Z")
    repo.update_day("amma", clock.days_ago(2), checkin_at="2026-09-16T02:30:00Z", simulated=True)
    saved = reminders.create(
        "amma",
        reminders.ReminderSpec(text="बीपी की गोली लेना", kind="time", time_hhmm="09:30", recurrence="daily", category="medicine"),
        created_by="test",
    )
    reminders.mark_taken("amma", saved["id"], source="test")
    repo.put_alert(
        "amma",
        {
            "id": "f1",
            "created_at": clock.iso(clock.now()),
            "kind": "fall",
            "status": "resolved",
            "resolution": "parent_okay:watch",
        },
    )
    await outreach.send_message("amma", to="+919845012345", body="hi", member_id="rahul", purpose="t", related_id="r")

    numbers = impact.compute("amma")
    # Yesterday and today (a dose was taken) are live; the simulated day's check-in is not counted.
    assert numbers["live_days_recorded"] == 2 and numbers["check_ins"] == 1
    assert numbers["medicine_doses_taken"] == 1 and numbers["medicine_adherence_pct"] == 100.0
    assert numbers["falls_detected"] == 1 and numbers["falls_resolved_by_her"] == 1
    assert numbers["messages_sent"] == {} and numbers["messages_simulated"] == {"whatsapp": 1}


def test_nothing_recorded_means_nothing_claimed(seeded):
    numbers = impact.compute("amma")
    assert numbers["check_ins"] == 0 and numbers["median_minutes_to_family_answer"] is None
    assert numbers["medicine_adherence_pct"] is None


@pytest.fixture
def client(monkeypatch, seeded):
    monkeypatch.setenv("SURAKSHA_DEV_TOOLS", "1")
    import config

    importlib.reload(config)
    import auth

    importlib.reload(auth)
    import app as app_module

    importlib.reload(app_module)
    return TestClient(app_module.app)


def test_a_child_she_keeps_her_health_from_sees_no_health_numbers(client):
    from policy import consent

    rule = consent.propose_rule("amma", audience="priya", topic="health", except_emergency=True, language="en-IN", source="voice")
    consent.confirm_rule("amma", rule["id"], True)
    priya = client.get("/suraksha/impact", headers={"x-dev-member": "priya"}).json()
    rahul = client.get("/suraksha/impact", headers={"x-dev-member": "rahul"}).json()
    assert "medicine_adherence_pct" not in priya and "medicine_adherence_pct" in rahul

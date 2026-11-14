"""Programme-wide impact: one de-identified row per family per night, upserted into Aurora."""

import json
from datetime import timedelta

import pytest

from analytics import warehouse
from core import clock
from proactive import reminders


class FakeDataApi:
    def __init__(self) -> None:
        self.statements: list[dict] = []

    def execute_statement(self, **kwargs):
        self.statements.append(kwargs)
        if "percentile_cont" in kwargs["sql"]:
            return {"formattedRecords": json.dumps([{"families": 3, "doses_taken": 120, "doses_missed": 9}])}
        return {"numberOfRecordsUpdated": 1}


@pytest.fixture
def aurora(monkeypatch):
    fake = FakeDataApi()
    monkeypatch.setattr(warehouse, "_rds_data", lambda: fake)
    monkeypatch.setattr(warehouse, "ANALYTICS_CLUSTER_ARN", "arn:aws:rds:us-east-1:123456789012:cluster:impact")
    monkeypatch.setattr(warehouse, "ANALYTICS_SECRET_ARN", "arn:aws:secretsmanager:us-east-1:123456789012:secret:impact")
    monkeypatch.setattr(warehouse, "_schema_ready", False)
    return fake


def test_the_family_reference_is_stable_and_reveals_nothing():
    ref = warehouse.family_ref("amma")
    assert ref == warehouse.family_ref("amma") and "amma" not in ref and len(ref) == 24
    assert ref != warehouse.family_ref("someone-else")


def test_a_day_row_carries_numbers_only(seeded, repo):
    saved = reminders.create(
        "amma",
        reminders.ReminderSpec(text="BP tablet", kind="time", time_hhmm="09:30", recurrence="daily", category="medicine"),
        created_by="test",
    )
    reminders.mark_taken("amma", saved["id"], source="test")
    row = warehouse.day_row("amma", clock.local_date())
    assert row["doses_taken"] == 1 and row["doses_missed"] == 0
    assert set(row) == {
        "family_ref", "day", "region", "checked_in", "reminders", "doses_taken", "doses_missed",
        "falls", "falls_resolved", "escalations", "answer_minutes", "messages_sent", "messages_failed",
    }  # fmt: skip
    assert "BP" not in json.dumps(row)  # no medicine names, no words of hers


@pytest.mark.asyncio
async def test_yesterday_is_exported_once_after_midnight(seeded, repo, aurora):
    after_midnight = clock.at_local(clock.local_date(), "00:45") + timedelta(days=1)
    assert await warehouse.maybe_export("amma", after_midnight) is True
    sqls = [s["sql"] for s in aurora.statements]
    assert any("CREATE TABLE IF NOT EXISTS daily_impact" in s for s in sqls)
    upsert = next(s for s in aurora.statements if "ON CONFLICT (family_ref, day)" in s["sql"])
    day = next(p for p in upsert["parameters"] if p["name"] == "day")
    assert day["typeHint"] == "DATE" and day["value"]["stringValue"] == clock.local_date()
    assert await warehouse.maybe_export("amma", after_midnight + timedelta(minutes=5)) is False  # once a night


@pytest.mark.asyncio
async def test_nothing_is_exported_before_the_day_is_over_or_when_disabled(seeded, repo, aurora, monkeypatch):
    assert await warehouse.maybe_export("amma", clock.at_local(clock.local_date(), "00:10")) is False
    monkeypatch.setattr(warehouse, "ANALYTICS_CLUSTER_ARN", "")
    assert await warehouse.maybe_export("amma", clock.at_local(clock.local_date(), "02:00")) is False


@pytest.mark.asyncio
async def test_the_programme_report_aggregates_every_family(aurora):
    report = await warehouse.program_report(30)
    assert report["families"] == 3 and report["doses_taken"] == 120
    sent = aurora.statements[-1]
    assert sent["parameters"] == [{"name": "days", "value": {"longValue": 30}}]

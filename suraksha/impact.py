"""Impact numbers from real records — the evidence a deployment produces, not a projection.

Everything here is counted from DynamoDB items Suraksha wrote while it was running: check-ins,
medicine adherence, falls and how they ended, how fast family answered, what was sent where.
Simulated history (the labelled baseline days) is excluded, and simulated outreach (dry run) is
reported separately from messages that really left the system. Empty means empty: nothing is ever
filled in.
"""

from __future__ import annotations

from collections import Counter
from datetime import timedelta
from statistics import median
from typing import Any

from core import clock
from store.repo import get_repo

WINDOW_DAYS = 30


def compute(parent_id: str, *, include_health: bool = True, days: int = WINDOW_DAYS) -> dict[str, Any]:
    """The last `days` days, today included."""
    result = compute_range(parent_id, clock.days_ago(days - 1), clock.local_date(), include_health=include_health)
    return {"window_days": days, **result}


def compute_range(parent_id: str, first: str, last: str, *, include_health: bool = True) -> dict[str, Any]:
    """Counts for the local days `first`..`last` inclusive (YYYY-MM-DD)."""
    repo = get_repo()
    since = clock.iso(clock.at_local(first, "00:00"))
    until = clock.iso(clock.at_local(last, "00:00") + timedelta(days=1))

    def within(iso: str) -> bool:
        return since <= iso < until

    live_days = [d for d in repo.list_days(parent_id, first, last) if not d.get("simulated")]
    checkins = sum(1 for d in live_days if d.get("checkin_at"))

    alerts = [a for a in repo.list_alerts(parent_id, limit=500) if within(a.get("created_at", ""))]
    falls = [a for a in alerts if a.get("kind") == "fall"]
    falls_resolved_by_her = sum(1 for a in falls if str(a.get("resolution", "")).startswith("parent"))
    falls_escalated = sum(1 for a in falls if a.get("escalation_id"))

    escalations = [e for e in repo.list_escalations(parent_id, limit=500) if within(e.get("created_at", ""))]
    answer_minutes = [m for m in (_minutes_to_accept(e) for e in escalations) if m is not None]

    by_channel: Counter[str] = Counter()
    simulated: Counter[str] = Counter()
    failed = 0
    for row in repo.list_outreach(parent_id, since):
        if not within(row.get("at", "")):
            continue
        if row.get("status") in ("sent", "queued"):
            by_channel[row.get("channel", "unknown")] += 1
        elif row.get("status") == "simulated":
            simulated[row.get("channel", "unknown")] += 1
        elif row.get("status") == "failed":
            failed += 1

    reminder_messages = [
        m for m in repo.messages_since(parent_id, since, kind="reminder", limit=None) if within(m.get("created_at", ""))
    ]
    result: dict[str, Any] = {
        "from": first,
        "to": last,
        "live_days_recorded": len(live_days),
        "check_ins": checkins,
        "reminders_delivered": sum(1 for m in reminder_messages if m.get("audience") == "parent"),
        "falls_detected": len(falls),
        "falls_resolved_by_her": falls_resolved_by_her,
        "falls_escalated_to_family": falls_escalated,
        "escalations": len(escalations),
        "escalations_accepted": len(answer_minutes),
        "median_minutes_to_family_answer": round(median(answer_minutes), 1) if answer_minutes else None,
        "messages_sent": dict(by_channel),
        "messages_simulated": dict(simulated),
        "messages_failed": failed,
        "privacy_rules_active": len(repo.list_consents(parent_id)),
        "memories_kept": len(repo.list_memories(parent_id)),
    }
    if include_health:
        adherence = repo.list_adherence(parent_id, first, last)
        medicine = [a for a in adherence if a.get("category") == "medicine"]
        taken = sum(1 for a in medicine if a.get("status") == "taken")
        missed = sum(1 for a in medicine if a.get("status") == "missed")
        result["medicine_doses_taken"] = taken
        result["medicine_doses_missed"] = missed
        result["medicine_adherence_pct"] = round(100 * taken / (taken + missed), 1) if taken + missed else None
    return result


def _minutes_to_accept(esc: dict[str, Any]) -> float | None:
    for event in esc.get("timeline") or []:
        if event.get("event") == "accepted":
            try:
                delta = clock.parse_iso(event["at"]) - clock.parse_iso(esc["created_at"])
            except (KeyError, ValueError):
                return None
            return delta.total_seconds() / 60
    return None

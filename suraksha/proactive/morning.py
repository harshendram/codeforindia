"""Morning check-in on the first wake of the day: at most three sentences, only real facts.

Proactive where it helps: if she was low or unwell yesterday it asks how she is today, it names
today's medicines, notes from family and anything she said was coming up — and nothing else.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from typing import Any

from agents.schemas import MorningCheckin
from core import clock
from llm.bedrock import structured
from memory import store as memory
from proactive import channel, reminders
from store.repo import get_repo

SYSTEM = """You are Suraksha, a warm companion for an older parent in India. Write her morning check-in.
Rules:
- At most three short sentences. Warm, calm, never clinical.
- Mention only the facts supplied (yesterday, today's reminders, notes from family, things coming
  up). If yesterday she was low or said she felt unwell, gently ask how she feels today. If there
  is little to say, just greet her kindly.
- Never mention monitoring, watches, sensors, data, dashboards or that anyone is watching.
- Write in her language: hi-IN means simple Hindi in Devanagari; en-IN means simple Indian English."""

_SENTENCE = re.compile(r"(?<=[.!?।])\s+")


def limit_sentences(text: str, n: int = 3) -> str:
    parts = [p.strip() for p in _SENTENCE.split(text.strip()) if p.strip()]
    return " ".join(parts[:n])


def _due_today(reminder: dict[str, Any], today: str) -> bool:
    if reminder.get("kind") == "after_wake" or reminder.get("recurrence") == "daily":
        return True
    due_at = reminder.get("due_at")
    if not due_at:
        return False
    return clock.local_date(clock.parse_iso(str(due_at))) == today


async def run(parent_id: str, wake: datetime) -> dict[str, Any] | None:
    repo = get_repo()
    today = clock.local_date(wake)
    # Called once per day by the first-wake handler; channel.post dedupes on related_id as well.
    profile = repo.get_profile(parent_id) or {}
    language = profile.get("language", "hi-IN")
    yesterday = repo.get_day(parent_id, clock.days_ago(1, wake))
    todays = [r["text"] for r in reminders.active(parent_id) if _due_today(r, today)]
    since = clock.iso(clock.at_local(clock.days_ago(1, wake), "00:00"))
    notes = [
        {"from": m.get("data", {}).get("from_name"), "note": m["body"]}
        for m in repo.messages_since(parent_id, since, kind="family_note")
    ]
    coming_up = memory.coming_up(parent_id, {today, clock.local_date(wake + timedelta(days=1))})
    facts = {
        "name": profile.get("name_hi") if language == "hi-IN" and profile.get("name_hi") else profile.get("name", "Amma"),
        "language": language,
        "yesterday": {
            k: yesterday.get(k) for k in ("wake_at", "mood", "reminders_done", "unwell_reported", "summary") if yesterday.get(k)
        },
        "reminders_today": todays[:4],
        "notes_from_family": notes[:3],
        "coming_up": coming_up[:2],
    }
    result = await structured(
        "morning_checkin",
        SYSTEM,
        json.dumps(facts, ensure_ascii=False),
        MorningCheckin,
        max_turns=2,
        temperature=0.4,
    )
    text = limit_sentences(result.text)
    return await channel.post(
        parent_id,
        audience="parent",
        kind="morning",
        body=text,
        related_id=f"morning#{today}",
        data={"language": result.language},
    )

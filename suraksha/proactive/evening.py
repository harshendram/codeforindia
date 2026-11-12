"""The evening check-in: proactive, but only when there is a reason.

Suraksha is quiet by design, so the evening line goes out only if she has not talked to it today,
or a medicine from today is still unconfirmed. It names real things — the tablet still due, a note
from her son, tomorrow's appointment she mentioned — and nothing it was not given.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any

from agents.schemas import EveningCheckin
from config import EVENING_CHECKIN_AT
from core import clock
from core.errors import LLMError
from core.log import log
from core.names import display
from llm.bedrock import structured
from memory import store as memory
from proactive import channel, reminders
from store.repo import get_repo

WINDOW = timedelta(hours=2)

SYSTEM = """You are Suraksha, a warm companion for an older parent in India. Write her evening check-in.
Rules:
- At most two short sentences, ending with one gentle question.
- Mention only the facts supplied. If a medicine is still pending, ask about it by name.
- Never mention monitoring, watches, sensors, data, dashboards or that anyone is watching.
- Write in her language: hi-IN means simple Hindi in Devanagari; en-IN means simple Indian English."""


def _start(profile: dict[str, Any], day: str) -> datetime:
    hhmm = str((profile.get("baseline") or {}).get("evening_checkin") or EVENING_CHECKIN_AT)
    return clock.at_local(day, hhmm)


def _fallback(profile: dict[str, Any], pending: list[str]) -> str:
    if profile.get("language", "hi-IN") == "hi-IN":
        name = display(profile, "hi-IN")
        if pending:
            return f"शुभ संध्या {name}। आपने {pending[0]} ले ली?"
        return f"शुभ संध्या {name}। आज का दिन कैसा रहा?"
    name = profile.get("name", "Amma")
    if pending:
        return f"Good evening {name}. Have you taken your {pending[0]}?"
    return f"Good evening {name}. How was your day?"


async def maybe_run(parent_id: str, now: datetime) -> bool:
    repo = get_repo()
    profile = repo.get_profile(parent_id) or {}
    today = clock.local_date(now)
    start = _start(profile, today)
    if not (start <= now < start + WINDOW):
        return False
    day = repo.get_day(parent_id, today)
    pending = [reminders.spoken_name(r) for r in reminders.due_medicines_today(parent_id)]
    if day.get("checkin_at") and not pending:
        return False  # she has talked today and nothing is outstanding: say nothing
    if not repo.claim_dedupe(parent_id, f"evening#{today}"):
        return False

    language = profile.get("language", "hi-IN")
    since = clock.iso(clock.at_local(today, "00:00"))
    tomorrow = clock.local_date(now + timedelta(days=1))
    facts = {
        "name": profile.get("name_hi") if language == "hi-IN" and profile.get("name_hi") else profile.get("name", "Amma"),
        "language": language,
        "medicines_still_pending": pending[:3],
        "notes_from_family_today": [m["body"] for m in repo.messages_since(parent_id, since, kind="family_note")][:2],
        "coming_up_tomorrow": memory.coming_up(parent_id, {today, tomorrow})[:2],
    }
    try:
        result = await structured(
            "evening_checkin", SYSTEM, json.dumps(facts, ensure_ascii=False), EveningCheckin, max_turns=2, temperature=0.4
        )
        text = result.text
    except LLMError as exc:
        log("evening_checkin_offline", parent_id=parent_id, detail=exc.detail)
        text = _fallback(profile, pending)
    await channel.post(parent_id, audience="parent", kind="evening", body=text, related_id=f"evening#{today}")
    return True

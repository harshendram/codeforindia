"""The nightly summary: continuity beyond the last few turns.

Conversation turns live for 30 days and the companion only reads the last eight, so once a night
the day's conversation is written down in a sentence or two (`DAY.summary`) and any lasting facts
the companion did not already `remember` are saved. The summary is hers: it is Cedar topic
`conversation`, which no family member may read, and it never leaves DynamoDB.
"""

from __future__ import annotations

from datetime import datetime

from agents.schemas import DaySummary
from config import DAY_SUMMARY_AT
from core import clock
from core.errors import LLMError
from core.log import log
from llm.bedrock import structured
from memory import store as memory
from store.repo import get_repo

MIN_TURNS = 2

SYSTEM = """You keep a private diary of an older parent's conversations with Suraksha, her companion.
Given today's conversation, write:
- summary: one or two plain sentences about what she talked about and how she seemed. Only what
  is in the conversation; never invent, never diagnose.
- memories: up to five lasting facts SHE stated that will matter on another day (people, dates,
  preferences, where things are, health facts she mentioned). Not reminders already set, not small
  talk, not anything Suraksha said. Use YYYY-MM-DD for `until` when a fact is a dated event.
Today is {today}."""


async def maybe_run(parent_id: str, now: datetime) -> bool:
    repo = get_repo()
    today = clock.local_date(now)
    if now < clock.at_local(today, DAY_SUMMARY_AT) or repo.get_day(parent_id, today).get("summary"):
        return False
    turns = [t for t in repo.turns_between(parent_id, clock.at_local(today, "00:00"), now) if t.get("speaker") and t.get("text")]
    if sum(1 for t in turns if t["speaker"] == "parent") < MIN_TURNS:
        return False
    # One attempt per night: a failure is logged, not retried every minute until midnight.
    if not repo.claim_dedupe(parent_id, f"summary#{today}"):
        return False
    conversation = "\n".join(f"{'Her' if t['speaker'] == 'parent' else 'Suraksha'}: {t['text']}" for t in turns[-80:])
    try:
        result = await structured(
            "day_summary", SYSTEM.format(today=today), conversation, DaySummary, max_turns=2, temperature=0.0
        )
    except LLMError as exc:
        log("day_summary_failed", parent_id=parent_id, detail=exc.detail)
        return False
    repo.update_day(parent_id, today, summary=result.summary[:400])
    saved = 0
    for candidate in result.memories:
        try:
            _, created = memory.remember(
                parent_id,
                candidate.text,
                category=candidate.category,
                importance=candidate.importance,
                until=candidate.until,
                source="daily_summary",
            )
            saved += int(created)
        except ValueError as exc:
            log("summary_memory_skipped", parent_id=parent_id, error=str(exc))
    log("day_summary", parent_id=parent_id, turns=len(turns), memories=saved)
    return True

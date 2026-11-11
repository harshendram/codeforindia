"""Long-term memory: the things she has told Suraksha that should still be true next week.

"Aarav's exam is on Monday", "my spare key is with Sunita aunty", "I don't like the hospital on
MG Road". One DynamoDB item per fact (`MEMORY#…`). The companion agent writes them with its
`remember` tool when she says something worth keeping, the nightly summary catches what a turn
missed, and she can read and delete every one of them on her privacy page.

Memories are hers. They are Cedar topic `conversation`, which no family member may read.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Literal

from config import MEMORY_CONTEXT_LIMIT
from core import clock
from core.ids import new_id
from memory import rank
from store.repo import get_repo

Category = Literal["person", "preference", "health", "routine", "place", "event", "other"]
CATEGORIES: tuple[str, ...] = ("person", "preference", "health", "routine", "place", "event", "other")
#: Two memories this similar are the same memory said twice.
DUPLICATE_OVERLAP = 0.75
MAX_TEXT = 240


def _active(parent_id: str) -> list[dict[str, Any]]:
    now_iso = clock.iso(clock.now())
    return [m for m in get_repo().list_memories(parent_id) if not m.get("expires_at") or m["expires_at"] >= now_iso]


def remember(
    parent_id: str,
    text: str,
    *,
    category: str = "other",
    importance: int = 2,
    until: str | None = None,
    source: str = "parent_voice",
) -> tuple[dict[str, Any], bool]:
    """Save a fact, or refresh the one it repeats. Returns (memory, created)."""
    text = " ".join((text or "").split())[:MAX_TEXT]
    if len(text) < 3:
        raise ValueError("that is too short to remember")
    if category not in CATEGORIES:
        category = "other"
    importance = max(1, min(3, int(importance)))
    expires_at = _expiry(until)
    event_date = until[:10] if until else None
    repo = get_repo()
    now_iso = clock.iso(clock.now())
    for existing in _active(parent_id):
        if rank.overlap(existing["text"], text) >= DUPLICATE_OVERLAP:
            updated = repo.update_memory(
                parent_id,
                existing["id"],
                text=text,
                importance=max(importance, int(existing.get("importance") or 1)),
                last_used_at=now_iso,
                **({"expires_at": expires_at, "event_date": event_date} if expires_at else {}),
            )
            return updated, False
    memory = {
        "id": new_id(),
        "text": text,
        "category": category,
        "importance": importance,
        "source": source,
        "status": "active",
        "created_at": now_iso,
        "last_used_at": now_iso,
        "expires_at": expires_at,
        "event_date": event_date,
    }
    repo.put_memory(parent_id, memory)
    return memory, True


def recall(parent_id: str, query: str, *, limit: int = 5) -> list[dict[str, Any]]:
    """The memories most relevant to `query`, best first. Marks them as used."""
    found = rank.rank(_active(parent_id), query, limit=limit)
    repo = get_repo()
    now_iso = clock.iso(clock.now())
    for memory in found:
        repo.update_memory(parent_id, memory["id"], last_used_at=now_iso)
    return found


def forget(parent_id: str, ref: str) -> dict[str, Any] | None:
    """Forget by id, or by the memory that best matches her words. Returns what was forgotten."""
    repo = get_repo()
    target = repo.get_memory(parent_id, ref) if ref else None
    if not target or target.get("status") != "active":
        candidates = rank.rank(_active(parent_id), ref, limit=1)
        target = candidates[0] if candidates and rank.overlap(candidates[0]["text"], ref) > 0 else None
    if not target:
        return None
    return repo.update_memory(parent_id, target["id"], status="forgotten", forgotten_at=clock.iso(clock.now()))


def listing(parent_id: str) -> list[dict[str, Any]]:
    """Everything she can see on her privacy page, newest first."""
    rows = _active(parent_id)
    return sorted(rows, key=lambda m: m.get("created_at", ""), reverse=True)


def context_block(parent_id: str, utterance: str, *, limit: int = MEMORY_CONTEXT_LIMIT) -> str:
    """What the companion is told it knows about her, for this turn."""
    found = rank.rank(_active(parent_id), utterance, limit=limit)
    if not found:
        return "(nothing yet)"
    lines = []
    for memory in found:
        when = f", on {memory['event_date']}" if memory.get("event_date") else ""
        lines.append(f"- [{memory.get('category', 'other')}{when}] {memory['text']} (id {memory['id']})")
    return "\n".join(lines)


def coming_up(parent_id: str, days: set[str]) -> list[str]:
    """Dated things she mentioned that fall on any of `days` (local YYYY-MM-DD)."""
    return [m["text"] for m in listing(parent_id) if m.get("event_date") in days]


def _expiry(until: str | None) -> str | None:
    """An event is kept until the end of its day (her time), then quietly drops out of context."""
    if not until:
        return None
    try:
        day = date.fromisoformat(until[:10])
    except ValueError as exc:
        raise ValueError("dates must look like 2026-11-20") from exc
    end = clock.at_local(day + timedelta(days=1), "00:00")
    return clock.iso(end)

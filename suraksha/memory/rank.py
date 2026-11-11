"""Which of her memories matter right now. Deterministic, so it can be tested and explained.

A parent's memory is small — tens or hundreds of facts, not millions — so there is no vector
database here. A memory scores for being important, for being recent, for sharing words with what
she just said, and for being an event that is about to happen.

Tokenising splits on whitespace and punctuation only. Splitting on "non-word characters" would cut
Hindi words apart at their vowel signs (मात्रा), which `\\w` does not treat as letters.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import datetime
from typing import Any

from core import clock

_SPLIT = re.compile(r"[\s.,!?।॥;:\"'()\[\]{}\-–—/\\|]+")

#: Words too common to tell one memory from another, in English, Hindi and romanised Hindi.
# fmt: off
STOPWORDS = frozenset({
    "a", "an", "and", "the", "is", "are", "was", "to", "of", "in", "on", "for", "my", "me", "i", "it", "at",
    "be", "with", "that", "this", "you", "your", "she", "her", "he", "his", "do", "है", "हैं", "था", "थी",
    "को", "का", "की", "के", "में", "से", "पर", "और", "मैं", "मेरा", "मेरी", "मेरे", "मुझे", "आप", "यह", "वो",
    "वह", "तो", "भी", "ने", "हूँ", "हो", "ka", "ki", "ke", "ko", "hai", "main", "mera", "meri", "mujhe",
    "aur", "se", "mein",
})
# fmt: on


def tokens(text: str) -> set[str]:
    normal = unicodedata.normalize("NFC", (text or "").casefold())
    return {t for t in _SPLIT.split(normal) if len(t) > 1 and t not in STOPWORDS}


def overlap(a: str, b: str) -> float:
    """Jaccard similarity of the two texts' content words, 0..1."""
    ta, tb = tokens(a), tokens(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def score(memory: dict[str, Any], query: str, now: datetime | None = None) -> float:
    now = now or clock.now()
    importance = int(memory.get("importance") or 1)
    shared = len(tokens(memory.get("text", "")) & tokens(query)) if query else 0
    try:
        age_days = (now - clock.parse_iso(memory.get("last_used_at") or memory["created_at"])).days
    except (KeyError, ValueError):
        age_days = 365
    recency = max(0.0, 1.0 - age_days / 30.0)
    upcoming = 0.0
    if memory.get("expires_at"):
        try:
            days_left = (clock.parse_iso(memory["expires_at"]) - now).days
            upcoming = 1.5 if 0 <= days_left <= 3 else 0.0
        except ValueError:
            upcoming = 0.0
    return importance + 2.0 * shared + recency + upcoming


def rank(memories: list[dict[str, Any]], query: str, *, limit: int, now: datetime | None = None) -> list[dict[str, Any]]:
    now = now or clock.now()
    ordered = sorted(memories, key=lambda m: (score(m, query, now), m.get("created_at", "")), reverse=True)
    return ordered[:limit]

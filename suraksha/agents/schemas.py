"""Typed model outputs. Each class name is also the Strands structured-output tool name."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

# Every language Sarvam Bulbul can speak: she is answered in the one she used, not in ours.
Language = Literal["hi-IN", "en-IN", "bn-IN", "gu-IN", "kn-IN", "ml-IN", "mr-IN", "od-IN", "pa-IN", "ta-IN", "te-IN"]
Severity = Literal["none", "low", "medium", "high", "critical"]
Topic = Literal["routine", "mood", "health", "location"]


class CompanionReply(BaseModel):
    """What Suraksha says back to the parent, plus what it understood."""

    say: str = Field(description="What Suraksha says aloud. Warm, at most two short sentences.")
    language: Language = Field(description="Language of `say`; match the parent's language.")
    mood: Literal["calm", "low", "distressed", "unknown"] = "unknown"
    parent_reports_unwell: bool = Field(
        default=False, description="True only if the parent says they feel unwell, hurt, dizzy, fell, or similar."
    )
    parent_says_okay: bool = Field(default=False, description="True if the parent clearly says they are fine / okay right now.")
    confirms_pending_rule: Literal["yes", "no", "none"] = Field(
        default="none",
        description="If a privacy rule is waiting for confirmation: yes/no from the parent's words, else none.",
    )


class DeviationJudgment(BaseModel):
    """Conservative judgement of whether today's signals mean the family should be involved."""

    concerning: bool
    severity: Severity
    confidence: float = Field(ge=0, le=1)
    reasons: list[str] = Field(default_factory=list, max_length=3, description="Short factual reasons.")
    suggested_next: Literal["ask_parent", "notify_child", "escalate"]


class MorningCheckin(BaseModel):
    """A gentle morning greeting grounded only in supplied facts."""

    text: str = Field(description="At most three short sentences.")
    language: Language


class EveningCheckin(BaseModel):
    """A short evening check-in grounded only in supplied facts."""

    text: str = Field(description="At most two short sentences, ending with one gentle question.")
    language: Language


MemoryCategory = Literal["person", "preference", "health", "routine", "place", "event", "other"]


class MemoryCandidate(BaseModel):
    """A fact she stated that should still be useful next week."""

    text: str = Field(description="The fact in one short sentence, in her words where possible.")
    category: MemoryCategory = "other"
    importance: int = Field(default=2, ge=1, le=3, description="3 = health or safety, 2 = useful, 1 = small talk.")
    until: str | None = Field(default=None, description="For a dated event, its date as YYYY-MM-DD.")


class DaySummary(BaseModel):
    """Her day, for continuity tomorrow. Private to her."""

    summary: str = Field(description="One or two plain sentences about what she talked about today.")
    memories: list[MemoryCandidate] = Field(default_factory=list, max_length=5)


class EvidenceAnswer(BaseModel):
    """Answer to a family member, grounded only in records returned by tools this turn."""

    status: Literal["answered", "not_sure", "not_permitted"]
    answer: str
    evidence_ids: list[str] = Field(default_factory=list, description="Ids of the records that support the answer.")


class HandoffNote(BaseModel):
    """What the person on their way to her needs, written from supplied facts only."""

    headline: str = Field(description="One line: what happened and when. No speculation.")
    what_happened: str = Field(description="At most two short sentences, only from the supplied facts.")
    checks: list[str] = Field(
        default_factory=list,
        max_length=3,
        description="What to check on arrival, most important first. Each a short imperative phrase.",
    )


class HealthProbe(BaseModel):
    ok: bool
    word: str


SCHEMA_NAMES = frozenset(
    cls.__name__
    for cls in (
        CompanionReply,
        DeviationJudgment,
        MorningCheckin,
        EveningCheckin,
        DaySummary,
        EvidenceAnswer,
        HandoffNote,
        HealthProbe,
    )
)

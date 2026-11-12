"""The one screen the person on their way to her actually needs.

Accepting an escalation used to tell a child "please check on Amma" and nothing more. This assembles
what happened, in the order someone walking through the door needs it — and asks Cedar about every
line of it, so a neighbour sees the emergency and not her medicines, and a child Amma has kept her
health from sees the fall without the health line.

Facts come from records; the model only writes the sentences that join them.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from agents.schemas import HandoffNote
from core import clock
from core.errors import LLMError, NotFound
from core.log import log
from llm.bedrock import structured
from policy import consent
from store.repo import get_repo

SYSTEM = """You write the note a family member or neighbour reads on their way to check on {name}.

They are walking into her home, possibly alone, possibly worried. Write the way a calm nurse hands
over: what happened, what it means, what to look at first.

Rules:
- Use ONLY the facts given below. Never invent a symptom, a cause, a time or a reassurance.
- Never diagnose and never advise treatment.
- If a fact is absent, leave it out rather than guessing at it.
- `checks` are things a person can do in the first minute of being there.
- Plain {language_name}, short sentences, no jargon, no pleasantries.

Finish by calling HandoffNote."""

EMERGENCY_NUMBER = "112"


async def note(parent_id: str, esc_id: str, *, viewer_id: str) -> dict[str, Any]:
    """Build the handoff for one viewer. Every section they are not allowed is simply absent."""
    repo = get_repo()
    esc = repo.get_escalation(parent_id, esc_id, consistent=False)
    if not esc:
        raise NotFound("That request no longer exists.")
    profile = repo.get_profile(parent_id) or {}
    member = repo.get_member(parent_id, viewer_id) or {}
    alert = repo.get_alert(parent_id, esc["alert_id"]) if esc.get("alert_id") else None

    principal = ("Neighbour" if member.get("role") == "neighbour" else "Family", viewer_id)
    context = _cedar_context(esc)
    permitted = {
        topic: consent.authorize(
            parent_id,
            principal=principal,
            action="read_alerts",
            topic=topic,
            requested_by="Suraksha::coordinator",
            context=context,
        ).allowed
        for topic in ("safety", "health", "routine")
    }

    facts = _facts(parent_id, profile, esc, alert, permitted)
    written = await _write(profile, facts)
    return {
        "escalation_id": esc_id,
        "severity": esc.get("severity"),
        "status": esc.get("status"),
        "at": esc.get("alert_created_at") or esc.get("created_at"),
        "parent_name": profile.get("name"),
        **written,
        "facts": facts["lines"],
        "withheld": facts["withheld"],
        "emergency_number": EMERGENCY_NUMBER,
    }


def _cedar_context(esc: dict[str, Any]) -> dict[str, Any]:
    """A neighbour may read this only in the situation that let Suraksha call them in the first place."""
    events = esc.get("timeline") or []
    asked_neighbour = any(e.get("event") in ("neighbour_asked", "neighbour_contacted") for e in events)
    return {
        "severity": esc.get("severity", "medium"),
        "tier": 2,
        "parent_confirmed": bool(esc.get("neighbour_confirmed")) or asked_neighbour,
        "escalation_timed_out": any(e.get("event") in ("timeout", "no_answer") for e in events) or asked_neighbour,
    }


def _facts(
    parent_id: str,
    profile: dict[str, Any],
    esc: dict[str, Any],
    alert: dict[str, Any] | None,
    permitted: dict[str, bool],
) -> dict[str, Any]:
    """Records first, permission second: a line the viewer may not see is never assembled."""
    repo = get_repo()
    lines: list[str] = []
    withheld: list[str] = []
    name = profile.get("name", "she")

    if permitted["safety"] and alert:
        when = _clock_time(alert.get("created_at"))
        kind = {"fall": "Her watch detected a possible fall", "no_wake": f"{name} was not up by her usual time"}.get(
            alert.get("kind", ""), "Suraksha noticed something unusual"
        )
        lines.append(f"{kind} at {when}.")
        answer = alert.get("fall_answer")
        if answer == "could_not_get_up":
            lines.append(f"Suraksha asked whether she could get up. {name} said she could not.")
        elif answer == "no_answer":
            lines.append(f"Suraksha asked whether she could get up. {name} did not answer.")
        elif answer == "unclear":
            lines.append(f"Suraksha asked whether she could get up. {name}'s answer was not clear.")
        for reason in (alert.get("judgment") or {}).get("reasons", [])[:2]:
            lines.append(str(reason))
    elif alert:
        withheld.append("What happened is private to her family.")

    if permitted["health"]:
        vitals = _vitals_at(parent_id, alert)
        if vitals:
            lines.append(vitals)
        due = _medicines_due(parent_id)
        if due:
            lines.append(f"Due around now: {due}.")
    else:
        withheld.append(f"{name} keeps her health details from this reader.")

    if permitted["routine"]:
        day = repo.get_day(parent_id, clock.local_date()) or {}
        if day.get("wake_at"):
            lines.append(f"She was up at {_clock_time(day['wake_at'])} today.")
    return {"lines": lines, "withheld": withheld}


def _vitals_at(parent_id: str, alert: dict[str, Any] | None) -> str | None:
    """The last real reading before it happened — never a fabricated one."""
    if not alert or not alert.get("created_at"):
        return None
    at = clock.parse_iso(alert["created_at"])
    signals = get_repo().signals_between(parent_id, at - timedelta(minutes=30), at + timedelta(minutes=2))
    hr = next((s["heart_rate"] for s in reversed(signals) if s.get("heart_rate")), None)
    steps = next((s["steps"] for s in reversed(signals) if s.get("steps")), None)
    parts = []
    if hr:
        parts.append(f"heart rate {int(hr)}")
    if steps:
        parts.append(f"{int(steps)} steps today")
    return f"Watch at the time: {', '.join(parts)}." if parts else None


def _medicines_due(parent_id: str) -> str:
    today = clock.local_date()
    due = [
        reminder.get("text", "a reminder")
        for reminder in get_repo().list_reminders(parent_id)
        if reminder.get("due_at") and clock.local_date(clock.parse_iso(reminder["due_at"])) == today
    ]
    return "; ".join(due[:2])


async def _write(profile: dict[str, Any], facts: dict[str, Any]) -> dict[str, Any]:
    """The model joins the facts into sentences. If it cannot, the facts still get through."""
    if not facts["lines"]:
        return {
            "headline": "Suraksha cannot share the details",
            "what_happened": " ".join(facts["withheld"]) or "Please check on her.",
            "checks": [],
            "written_by": "policy",
        }
    language = profile.get("language", "hi-IN")
    system = SYSTEM.format(
        name=profile.get("name", "Amma"),
        language_name="Hindi" if language == "hi-IN" else "Indian English",
    )
    prompt = "Facts:\n" + "\n".join(f"- {line}" for line in facts["lines"])
    try:
        written = await structured("handoff", system, prompt, HandoffNote)
        return {
            "headline": written.headline,
            "what_happened": written.what_happened,
            "checks": list(written.checks),
            "written_by": "suraksha",
        }
    except LLMError as exc:
        # Somebody is on their way to her. They get the records, plainly, rather than an error.
        log("handoff_written_from_records", error=repr(exc))
        return {
            "headline": facts["lines"][0],
            "what_happened": " ".join(facts["lines"][1:]) or facts["lines"][0],
            "checks": [],
            "written_by": "records",
        }


def _clock_time(iso: str | None) -> str:
    if not iso:
        return "an unknown time"
    return clock.hhmm(clock.parse_iso(iso))

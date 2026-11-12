"""The call Suraksha places when someone has to go to her.

A notification is a thing you find later; a ringing phone is a thing you answer now. Whoever
Suraksha has decided should go — her son two kilometres away, or the guard downstairs who has no
app and no login — gets a call: the handset rings, they pick up, and a voice tells them where to go
and what they are walking into.

What they may be told is Cedar's decision, not this file's. The guard learns that she may be hurt
and where she is, and never what is wrong with her; her son is her son.
"""

from __future__ import annotations

from typing import Any

from core import clock
from core.log import log
from escalation import tokens
from policy import consent
from store.repo import get_repo
from voice import tts as speech

#: Cedar principal per roster role — who is asking decides what they may be told.
PRINCIPAL = {"guard": "Guard", "neighbour": "Neighbour"}


def waiting_for(parent_id: str) -> dict[str, Any] | None:
    """The escalation currently asking someone, if any. This is what makes a handset ring."""
    repo = get_repo()
    esc_id = repo.active_escalation_id(parent_id)
    if not esc_id:
        return None
    esc = repo.get_escalation(parent_id, esc_id) or {}
    if esc.get("status") != "asking":
        return None
    contact = esc.get("current_contact")
    member = repo.get_member(parent_id, contact) if contact else None
    if not member:
        return None
    return esc


async def ringing(parent_id: str, *, speak: bool = False) -> dict[str, Any]:
    """What the guard handset should show, and — only once he picks up — what it should say.

    The handset polls this every couple of seconds. Synthesising the clip on every poll cost ten
    seconds and a Sarvam call each time, which left the phone permanently behind the escalation;
    the audio is built when `speak` is asked for, and that is exactly once per call.
    """
    esc = waiting_for(parent_id)
    if not esc:
        return {"ringing": False}

    repo = get_repo()
    profile = repo.get_profile(parent_id) or {}
    guard_id = esc["current_contact"]
    member = repo.get_member(parent_id, guard_id) or {}
    principal = PRINCIPAL.get(member.get("role", ""), "Family")
    alert = repo.get_alert(parent_id, esc.get("alert_id", "")) or {}
    context = {
        "severity": esc.get("severity", "critical"),
        "tier": 2,
        "escalation_timed_out": True,
    }
    may_know = {
        topic: consent.authorize(
            parent_id,
            principal=(principal, guard_id),
            action="read_alerts",
            topic=topic,
            requested_by="Suraksha::coordinator",
            context=context,
            summary=f"Ring {guard_id} about {profile.get('name', 'Amma')}",
            audit_dedupe_key=f"guardcall#{esc['id']}#{topic}",
        ).allowed
        for topic in ("safety", "location", "health")
    }

    name = profile.get("name", "Amma")
    where = profile.get("address", "") if may_know["location"] else ""
    said = {
        "could_not_get_up": f"{name} ने कहा कि वे उठ नहीं पा रही हैं।",
        "no_answer": f"{name} ने कोई जवाब नहीं दिया।",
        "unclear": f"{name} का जवाब साफ़ नहीं था।",
    }.get(alert.get("fall_answer", ""), "")

    greeting = (
        f"नमस्ते {member.get('name_hi') or member.get('name', '')}, मैं Suraksha हूँ।"
        if principal == "Family"
        else "नमस्ते, मैं Suraksha हूँ।"
    )
    spoken = " ".join(
        part
        for part in [
            greeting,
            f"{name} शायद गिर गई हैं।" if may_know["safety"] else f"{name} को मदद चाहिए।",
            said,
            f"वे {where} में हैं।" if where else "",
            "क्या आप अभी जाकर देख सकते हैं?",
        ]
        if part
    )

    lines = []
    if may_know["safety"]:
        lines.append(f"{name} may have fallen at {clock.hhmm(clock.parse_iso(alert.get('created_at') or esc['created_at']))}.")
        if said:
            lines.append(
                {
                    "could_not_get_up": f"{name} said she cannot get up.",
                    "no_answer": f"{name} did not answer.",
                    "unclear": f"{name}'s answer was not clear.",
                }[alert["fall_answer"]]
            )
    if where:
        lines.append(where)

    payload: dict[str, Any] = {
        "ringing": True,
        "escalation_id": esc["id"],
        "reply_token": tokens.sign(parent_id, esc["id"], guard_id, int(esc.get("token_version", 0))),
        "caller": "Suraksha",
        "subject": name,
        # `guard_name` is the older name for this field; the handset may belong to her son now.
        "recipient_name": member.get("name", guard_id),
        "recipient_role": member.get("role", ""),
        "guard_name": member.get("name", guard_id),
        "address": where,
        "facts": lines,
        "say": spoken,
        "language": profile.get("language", "hi-IN"),
        "emergency_number": "112",
        # He is coming to help, not to nurse her: her health stays hers.
        "withheld": [] if may_know["health"] else [f"{name}'s health details are not shared."],
    }
    if speak:
        try:
            # `spoken` is composed in Hindi above, so it is synthesised as Hindi regardless of the
            # profile label — an Indian-English voice reads Devanagari badly.
            payload["tts"] = await speech.synthesize(spoken, "hi-IN")
        except Exception as exc:  # he still gets the words on screen
            log("guard_call_tts_failed", error=repr(exc))
    return payload

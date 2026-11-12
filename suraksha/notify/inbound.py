"""Replies that come back by WhatsApp or SMS.

A family member answers "YES" to "Can you check on Amma?" from wherever they are — usually a
WhatsApp thread, not the app. That YES resolves the same Step Functions task token as the button in
the app or a press of 1 on the call. Anything else they write is passed to her as a note, under the
same consent rule as a note typed in the app.

Messages from numbers that are not on her roster get no reply at all.
"""

from __future__ import annotations

import re
from typing import Any

from core import clock
from core.errors import Conflict, NotFound
from core.log import log
from core.names import display
from escalation import service as escalation
from notify.outreach import normalize_e164
from policy import consent
from proactive import channel
from store.repo import get_repo

YES = re.compile(
    r"^\s*(yes|y|yeah|yep|ok|okay|sure|coming|on my way|going|1|haan|haa|ha|ji|"
    r"हाँ|हां|जी|आ रहा|आ रही|जा रहा|जा रही|निकल)",
    re.IGNORECASE,
)


def member_by_phone(parent_id: str, raw: str) -> dict[str, Any] | None:
    phone = normalize_e164(raw)
    if not phone:
        return None
    return next((m for m in get_repo().list_members(parent_id) if normalize_e164(m.get("phone")) == phone), None)


async def handle(parent_id: str, from_raw: str, body: str) -> str:
    """Act on one inbound message. Returns the reply text ("" means send no reply)."""
    member = member_by_phone(parent_id, from_raw)
    if not member:
        log("inbound_unknown_sender", parent_id=parent_id)
        return ""
    repo = get_repo()
    profile = repo.get_profile(parent_id) or {}
    name = profile.get("name", "Amma")
    text = " ".join((body or "").split())[:280]
    esc_id = repo.active_escalation_id(parent_id)
    esc = repo.get_escalation(parent_id, esc_id) if esc_id else None

    if esc and YES.match(text):
        return await _yes(parent_id, esc, member, name)

    principal = "Neighbour" if member.get("role") == "neighbour" else "Family"
    decision = consent.authorize(
        parent_id,
        principal=(principal, member["id"]),
        action="send_note",
        topic="self",
        requested_by=f"{principal}::{member['id']}",
        summary=f"Note to parent by message: {text[:80]}",
    )
    if not decision.allowed or not text:
        return "Suraksha couldn't pass that on."
    await channel.post(
        parent_id,
        audience="parent",
        kind="family_note",
        title=f"A note from {member['name']}",
        body=text,
        related_id=f"inbound#{member['id']}#{clock.iso(clock.now())}",
        data={"from": member["id"], "from_name": member["name"], "via": "message"},
    )
    return f"Passed on to {name}."


async def _yes(parent_id: str, esc: dict[str, Any], member: dict[str, Any], name: str) -> str:
    repo = get_repo()
    if esc.get("current_contact") == member["id"] and esc.get("status") == "asking":
        try:
            await escalation.reply(parent_id, esc["id"], responder=member["id"], decision="accept")
        except (Conflict, NotFound) as exc:
            log("inbound_yes_too_late", parent_id=parent_id, detail=str(exc))
            return "Thank you. Someone else is already going; Suraksha will keep you posted."
        return f"Thank you, {member['name']}. {name} will be told you're on your way."
    if member.get("role") == "neighbour" and esc.get("neighbour_id") == member["id"]:
        repo.append_escalation_event(parent_id, esc["id"], {"event": "neighbour_on_way", "member": member["id"]})
        hi = (repo.get_profile(parent_id) or {}).get("language") == "hi-IN"
        await channel.post(
            parent_id,
            audience="parent",
            kind="escalation_update",
            body=f"{display(member, 'hi-IN')} आपके पास आ रही हैं।" if hi else f"{member['name']} is coming to see you.",
            related_id=f"esc#{esc['id']}#neighbour_on_way",
        )
        return f"Thank you, {member['name']}. {name} has been told you're coming."
    if esc.get("responder") == member["id"]:
        return "Thank you — Suraksha already knows you're going."
    return "Thank you. Someone else is already going; Suraksha will keep you posted."

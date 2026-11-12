"""Proactive message channel: Suraksha speaks first (check-ins, reminders, questions, updates).

Each message is created at most once per `related_id` and claimed by at most one device.
Push is a best-effort wake-up; the message itself lives in DynamoDB until claimed or expired.

Messages to the parent are delivered twice — once for her tablet (`parent`) and once for her watch
(`parent_watch`) — because she may be wearing one and nowhere near the other. Whichever device
picks a message up first writes it into her conversation; acknowledging it on one device retires
the copy on the other.

A message to a family member can also *reach* their phone (WhatsApp, SMS or a call) through
`notify.outreach`. That happens only when the in-app message is newly created, so a retried
workflow step never texts anyone twice.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from core.log import log
from notify import outreach, push
from notify.outreach import Channel
from store.repo import get_repo

PARENT = "parent"
PARENT_WATCH = "parent_watch"
WATCH_SUFFIX = "#watch"

PUSH_TITLES = {
    "morning": "Good morning",
    "evening": "Good evening",
    "reminder": "A gentle reminder",
    "medicine_check": "Did you take it?",
    "medicine_missed": "A medicine was missed",
    "prescription": "Your prescription",
    "investigation": "Suraksha is checking in",
    "neighbour_question": "Suraksha has a question",
    "family_note": "A note from family",
    "family_update": "A message from Amma",
    "escalation_ask": "Can you check on Amma?",
    "escalation_informed": "Suraksha is getting help",
    "escalation_update": "Update about Amma",
    "all_clear": "Amma is okay",
}

#: Parent messages that are also spoken on her watch.
WATCH_KINDS = frozenset(
    {
        "morning",
        "evening",
        "reminder",
        "medicine_check",
        "prescription",
        "investigation",
        "neighbour_question",
        "family_note",
        "escalation_update",
    }
)


@dataclass(frozen=True)
class Reach:
    """Deliver a family message beyond the app.

    `text` is the WhatsApp/SMS body (defaults to the in-app title and body). `call` is a spoken
    script: when set, the member's phone is rung as well. `ack_token` is a signed reply token that
    lets "press 1" on that call accept the escalation, whichever voice provider placed it. Consent
    for the content is the caller's job, before this is built.
    """

    text: str | None = None
    call: str | None = None
    call_language: str = "en-IN"
    ack_token: str | None = None
    prefer: Channel = "whatsapp"


async def post(
    parent_id: str,
    *,
    audience: str,
    kind: str,
    body: str,
    related_id: str,
    title: str | None = None,
    data: dict[str, Any] | None = None,
    push_extra: dict[str, Any] | None = None,
    reach: Reach | None = None,
    watch: bool | None = None,
) -> dict[str, Any]:
    """Create a message for one audience. Returns it with `created`, `delivery` and `outreach`.

    `watch` overrides whether a parent message is also queued for her watch.
    """
    repo = get_repo()
    msg, created = repo.create_message(
        parent_id,
        audience=audience,
        kind=kind,
        title=title or PUSH_TITLES.get(kind, "Suraksha"),
        body=body,
        related_id=related_id,
        data=data,
    )
    delivery: dict[str, Any] = {"skipped": "duplicate"}
    reached: list[dict[str, Any]] = []
    if created:
        delivery = await push.send(
            parent_id,
            audience,
            {"type": kind, "msg_id": msg["id"], "title": msg["title"], "body": body[:240], **(push_extra or {})},
        )
        if audience == PARENT and (watch if watch is not None else kind in WATCH_KINDS):
            repo.create_message(
                parent_id,
                audience=PARENT_WATCH,
                kind=kind,
                title=msg["title"],
                body=body,
                related_id=f"{related_id}{WATCH_SUFFIX}",
                data=data,
            )
        if reach is not None and audience not in (PARENT, PARENT_WATCH):
            reached = await _reach_member(parent_id, audience, msg, reach, related_id)
    return {**msg, "created": created, "delivery": delivery, "outreach": reached}


async def _reach_member(
    parent_id: str, member_id: str, msg: dict[str, Any], reach: Reach, related_id: str
) -> list[dict[str, Any]]:
    member = get_repo().get_member(parent_id, member_id) or {}
    phone = member.get("phone") or ""
    channels = member.get("channels") or ["whatsapp", "sms", "voice"]
    results: list[outreach.OutreachResult] = []
    if reach.call and "voice" in channels:
        results.append(
            await outreach.place_call(
                parent_id,
                to=phone,
                say=reach.call,
                language=reach.call_language,
                member_id=member_id,
                purpose=msg["kind"],
                related_id=related_id,
                ack_token=reach.ack_token,
            )
        )
    if any(c in channels for c in ("whatsapp", "sms")):
        prefer: Channel = reach.prefer if reach.prefer in channels else "sms"
        results.extend(
            await outreach.send_message(
                parent_id,
                to=phone,
                body=reach.text or f"{msg['title']}\n{msg['body']}",
                member_id=member_id,
                purpose=msg["kind"],
                related_id=related_id,
                prefer=prefer,
            )
        )
    log("outreach", parent_id=parent_id, member=member_id, kind=msg["kind"], results=[r.status for r in results])
    return [r.as_dict() for r in results]


def base_related_id(related_id: str) -> str:
    return related_id.removesuffix(WATCH_SUFFIX)


def claim(parent_id: str, audience: str) -> list[dict[str, Any]]:
    repo = get_repo()
    messages = repo.claim_pending_messages(parent_id, audience)
    if audience in (PARENT, PARENT_WATCH):
        for msg in messages:
            # One turn per message, written by whichever device reached her first. Why it was sent
            # travels with the turn: a fall was spoken on her wrist before this ever reached her
            # tablet, and the tablet says so.
            if not repo.claim_dedupe(parent_id, f"msgturn#{base_related_id(msg['related_id'])}"):
                continue
            repo.add_turn(
                parent_id,
                "suraksha",
                msg["body"],
                agent=f"proactive:{msg['kind']}",
                msg_id=msg["id"],
                reason=(msg.get("data") or {}).get("reason"),
                device="watch" if audience == PARENT_WATCH else "tablet",
            )
    return messages


def acknowledge(parent_id: str, msg_id: str) -> None:
    repo = get_repo()
    msg = repo.get_message(parent_id, msg_id)
    repo.ack_message(parent_id, msg_id)
    if msg and msg.get("audience") in (PARENT, PARENT_WATCH):
        retire(parent_id, base_related_id(str(msg.get("related_id", ""))))


def retire(parent_id: str, related_prefix: str) -> int:
    """She has dealt with this on one device: nothing still waiting on the other should ask again."""
    if not related_prefix:
        return 0
    return get_repo().expire_pending_messages(parent_id, related_prefix)

"""Step Functions task handlers for the FamilyEscalation workflow.

Every contact goes through Cedar first. Callback steps store the task token and return immediately;
the reply endpoint resumes the workflow with SendTaskSuccess.

Each ask reaches the person where they will notice it: the app (push), WhatsApp with a "Reply YES"
and a link, and — for the guard, the nearest child after a fall, or any high-severity ask — a phone
call whose "press 1" answers Suraksha. A YES on WhatsApp, a press of 1 and a tap in the app all
resolve the same task token.
"""

from __future__ import annotations

import json
from typing import Any

from agents import guard_call
from config import PUBLIC_WEB_URL
from core import clock
from core.log import log
from core.names import display
from escalation import tokens
from notify import aws_channels
from policy.consent import authorize
from proactive import channel
from store.repo import get_repo

#: An ask at this severity is worth ringing someone's phone for, not only messaging them.
CALL_SEVERITIES = ("high", "critical")


def _ctx(esc: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {"severity": esc.get("severity", "high"), "tier": 2, **extra}


async def init(event: dict[str, Any]) -> dict[str, Any]:
    """Who gets asked, in what order.

    Whoever can be at her door soonest. When Suraksha has checked where her children are and told
    her on her wrist that it is ringing one of them, that promise is kept first. Otherwise, when she
    may be hurt and cannot answer, it asks the people who are already in the building — the guard
    downstairs, then the neighbour.

    Either way her children are told what happened and who is going, so they learn it from Suraksha
    rather than from silence.
    """
    repo = get_repo()
    parent_id, esc_id = event["parent_id"], event["esc_id"]
    esc = repo.get_escalation(parent_id, esc_id) or {}
    members = sorted(repo.list_members(parent_id), key=lambda m: m.get("order", 99))
    children = [m["id"] for m in members if m.get("role") == "child"]
    on_site = [m["id"] for m in members if m.get("role") in ("guard", "neighbour")]

    call_first = esc.get("call_first")
    if call_first and call_first in {m["id"] for m in members}:
        contacts = [call_first] + [c for c in children + on_site if c != call_first]
        await _tell_the_family(
            parent_id,
            esc_id,
            [c for c in children if c != call_first],
            first=repo.get_member(parent_id, call_first) or {},
        )
        plan = {"event": "plan", "call_first": call_first, "contacts": contacts, "order": "nearest_first"}
    elif esc.get("severity") == "critical" and on_site:
        contacts = on_site + children
        await _tell_the_family(parent_id, esc_id, children, first=repo.get_member(parent_id, on_site[0]) or {})
        plan = {"event": "plan", "on_site": on_site, "children": children, "order": "on_site_first"}
    else:
        contacts = children
        plan = {"event": "plan", "children": children, "order": "children_first"}

    repo.append_escalation_event(parent_id, esc_id, plan)
    return {"parent_id": parent_id, "esc_id": esc_id, "contacts": contacts, "index": 0, "count": len(contacts)}


async def _tell_the_family(parent_id: str, esc_id: str, children: list[str], *, first: dict[str, Any]) -> None:
    """Not a request to go — they are hours away. What happened, and who is already going."""
    repo = get_repo()
    profile = repo.get_profile(parent_id) or {}
    name = profile.get("name", "Amma")
    helper = first.get("name", "someone nearby")
    for child in children:
        allowed = authorize(
            parent_id,
            principal=("Family", child),
            action="notify_member",
            topic="safety",
            requested_by="Suraksha::coordinator",
            context={"severity": "critical", "tier": 2},
            summary=f"Tell {child} that {helper} is going to {name}",
        )
        if not allowed.allowed:
            continue
        body = f"Suraksha has asked {helper}, who is closest to her, to go now. You'll see here when someone arrives."
        await channel.post(
            parent_id,
            audience=child,
            kind="escalation_informed",
            title=f"{name} may have fallen",
            body=body,
            related_id=f"esc#{esc_id}#informed#{child}",
            data={"esc_id": esc_id},
            push_extra={"esc_id": esc_id},
            reach=channel.Reach(text=f"Suraksha: {name} may have fallen. {body} {_respond_link(esc_id)}"),
        )


def _respond_link(esc_id: str) -> str:
    return f"{PUBLIC_WEB_URL}/family/respond/{esc_id}"


async def _reach_for_ask(
    parent_id: str, esc_id: str, esc: dict[str, Any], member: dict[str, Any], body: str, reply_token: str
) -> channel.Reach:
    """How an ask reaches someone's phone: always a message, and a call when it is worth one."""
    link = "" if member.get("role") == "guard" else f" {_respond_link(esc_id)}"
    text = f"Suraksha: {body} Reply YES if you can go now.{link}"
    wants_call = member.get("role") == "guard" or esc.get("severity") in CALL_SEVERITIES or esc.get("call_first") == member["id"]
    if not wants_call:
        return channel.Reach(text=text)
    allowed = authorize(
        parent_id,
        principal=(_principal_type(member), member["id"]),
        action="place_call",
        topic="safety",
        requested_by="Suraksha::coordinator",
        context=_ctx(esc),
        summary=f"Ring {member.get('name', member['id'])}'s phone",
    ).allowed
    if not allowed:
        return channel.Reach(text=text)
    # The call says exactly what the handset would: Cedar decides each line they may hear.
    script = await guard_call.ringing(parent_id)
    if not script.get("ringing"):
        return channel.Reach(text=text)
    return channel.Reach(text=text, call=script["say"], call_language="hi-IN", ack_token=reply_token)


def _principal_type(member: dict[str, Any]) -> str:
    return {"guard": "Guard", "neighbour": "Neighbour"}.get(member.get("role", ""), "Family")


async def ask_contact(event: dict[str, Any]) -> dict[str, Any]:
    repo = get_repo()
    parent_id, esc_id, index = event["parent_id"], event["esc_id"], int(event["index"])
    member_id = event["contacts"][index]
    esc = repo.get_escalation(parent_id, esc_id) or {}
    member = repo.get_member(parent_id, member_id) or {"id": member_id, "name": member_id}
    profile = repo.get_profile(parent_id) or {}
    name = profile.get("name", "Amma")

    decision = authorize(
        parent_id,
        principal=(_principal_type(member), member_id),
        action={"guard": "contact_guard", "neighbour": "contact_neighbour"}.get(member.get("role", ""), "notify_member"),
        topic="safety",
        requested_by="Suraksha::coordinator",
        context=_ctx(esc),
        summary=f"Ask {member['name']} to check on {name}",
    )
    version = int(esc.get("token_version", 0)) + 1
    repo.update_escalation(
        parent_id,
        esc_id,
        status="asking",
        current_contact=member_id,
        task_token=event["token"],
        token_version=version,
        contacted=sorted({*esc.get("contacted", []), member_id}),
    )
    if not decision.allowed:
        # Resume straight away as a decline so the workflow moves on.
        from escalation.service import _sfn

        repo.update_escalation(parent_id, esc_id, task_token=None, token_version=version + 1)
        _sfn().send_task_success(taskToken=event["token"], output=json.dumps({"decision": "not_permitted"}))
        return {"asked": False}

    reply_token = tokens.sign(parent_id, esc_id, member_id, version)
    alert = repo.get_alert(parent_id, esc.get("alert_id", "")) or {}
    reasons = (alert.get("judgment") or {}).get("reasons") or []
    # The one fact that changes what they do: whether she said she could get up.
    answered = {
        "could_not_get_up": f"{name} said she cannot get up.",
        "no_answer": f"{name} did not answer when Suraksha asked if she could get up.",
        "unclear": f"{name}'s answer was not clear when Suraksha asked if she could get up.",
    }.get(alert.get("fall_answer", ""))
    lead = answered or (reasons[0] if reasons else "Suraksha couldn't confirm she's okay.")
    body = f"{name} may need you. {lead} Can you check on her?"
    current = repo.get_escalation(parent_id, esc_id) or esc
    await channel.post(
        parent_id,
        audience=member_id,
        kind="escalation_ask",
        title=f"Can you check on {name}?",
        body=body,
        related_id=f"esc#{esc_id}#ask#{member_id}#{version}",
        data={"esc_id": esc_id},
        push_extra={"esc_id": esc_id, "reply_token": reply_token, "actions": ["accept", "decline"]},
        reach=await _reach_for_ask(parent_id, esc_id, current, member, body, reply_token),
    )
    repo.append_escalation_event(parent_id, esc_id, {"event": "asked", "member": member_id})
    return {"asked": True}


async def reach_directly(parent_id: str, esc_id: str, member_id: str) -> dict[str, Any]:
    """Without the workflow there is no task token to answer, but the person she was told is
    coming is still messaged and rung — with no "press 1", since nothing could receive it."""
    repo = get_repo()
    esc = repo.get_escalation(parent_id, esc_id) or {}
    member = repo.get_member(parent_id, member_id)
    if not member:
        return {"reached": False}
    profile = repo.get_profile(parent_id) or {}
    name = profile.get("name", "Amma")
    body = f"{name} may need you. Suraksha could not confirm she is okay. Please check on her now, or call 112."
    call = None
    if authorize(
        parent_id,
        principal=(_principal_type(member), member_id),
        action="place_call",
        topic="safety",
        requested_by="Suraksha::coordinator",
        context=_ctx(esc),
        summary=f"Ring {member.get('name', member_id)}'s phone",
    ).allowed:
        call = f"{display(member, 'hi-IN')}, मैं Suraksha हूँ। {name} को अभी मदद चाहिए। कृपया तुरंत उनके पास जाइए।"
    sent = await channel.post(
        parent_id,
        audience=member_id,
        kind="escalation_ask",
        title=f"Can you check on {name}?",
        body=body,
        related_id=f"esc#{esc_id}#direct#{member_id}",
        data={"esc_id": esc_id},
        reach=channel.Reach(text=f"Suraksha: {body} {_respond_link(esc_id)}", call=call, call_language="hi-IN"),
    )
    repo.update_escalation(parent_id, esc_id, contacted=sorted({*esc.get("contacted", []), member_id}))
    repo.append_escalation_event(parent_id, esc_id, {"event": "reached_directly", "member": member_id})
    return {"reached": True, "outreach": sent.get("outreach", [])}


async def next_contact(event: dict[str, Any]) -> dict[str, Any]:
    repo = get_repo()
    parent_id, esc_id, index = event["parent_id"], event["esc_id"], int(event["index"])
    member_id = event["contacts"][index]
    outcome = (event.get("reply") or {}).get("decision", "timeout")
    repo.append_escalation_event(parent_id, esc_id, {"event": outcome, "member": member_id})
    esc = repo.get_escalation(parent_id, esc_id) or {}
    repo.update_escalation(
        parent_id, esc_id, task_token=None, current_contact=None, token_version=int(esc.get("token_version", 0)) + 1
    )
    return {"index": index + 1}


async def accepted(event: dict[str, Any]) -> dict[str, Any]:
    repo = get_repo()
    parent_id, esc_id, index = event["parent_id"], event["esc_id"], int(event["index"])
    member_id = event["contacts"][index]
    esc = repo.get_escalation(parent_id, esc_id) or {}
    member = repo.get_member(parent_id, member_id) or {"name": member_id}
    profile = repo.get_profile(parent_id) or {}
    hi = profile.get("language") == "hi-IN"
    repo.update_escalation(parent_id, esc_id, status="accepted", responder=member_id, current_contact=None)
    repo.append_escalation_event(parent_id, esc_id, {"event": "accepted", "member": member_id})
    await channel.post(
        parent_id,
        audience="parent",
        kind="escalation_update",
        body=(f"{display(member, 'hi-IN')} आपसे मिलने आ रहे हैं।" if hi else f"{member['name']} is on the way to see you."),
        related_id=f"esc#{esc_id}#accepted",
    )
    repo.expire_pending_messages(parent_id, f"esc#{esc_id}#ask#")
    for other in esc.get("contacted", []):
        if other != member_id:
            covered = f"{member['name']} is going to check on {profile.get('name', 'Amma')}."
            await channel.post(
                parent_id,
                audience=other,
                kind="escalation_update",
                body=covered,
                related_id=f"esc#{esc_id}#covered#{other}",
                reach=channel.Reach(text=f"Suraksha: {covered} No need to go."),
            )
    return {"accepted": True}


async def ask_parent_neighbour(event: dict[str, Any]) -> dict[str, Any]:
    repo = get_repo()
    parent_id, esc_id = event["parent_id"], event["esc_id"]
    neighbours = [m for m in repo.list_members(parent_id) if m.get("role") == "neighbour"]
    esc = repo.get_escalation(parent_id, esc_id) or {}
    version = int(esc.get("token_version", 0)) + 1
    if not neighbours:
        from escalation.service import _sfn

        repo.update_escalation(parent_id, esc_id, token_version=version)
        _sfn().send_task_success(taskToken=event["token"], output=json.dumps({"decision": "no_neighbour"}))
        return {"asked": False}
    neighbour = neighbours[0]
    profile = repo.get_profile(parent_id) or {}
    hi = profile.get("language") == "hi-IN"
    repo.update_escalation(
        parent_id,
        esc_id,
        status="asking_parent",
        current_contact="parent",
        neighbour_id=neighbour["id"],
        task_token=event["token"],
        token_version=version,
    )
    body = (
        f"आपके बच्चों से संपर्क नहीं हो पाया। क्या मैं {display(neighbour, 'hi-IN')} को आपके पास आने के लिए कहूँ?"
        if hi
        else f"I couldn't reach your children. Shall I ask {neighbour['name']} to come and see you?"
    )
    await channel.post(
        parent_id,
        audience="parent",
        kind="neighbour_question",
        body=body,
        related_id=f"esc#{esc_id}#neighbour_q",
        data={"esc_id": esc_id, "neighbour_id": neighbour["id"], "neighbour_name": neighbour["name"]},
    )
    repo.append_escalation_event(parent_id, esc_id, {"event": "asked_parent_about_neighbour"})
    return {"asked": True}


async def contact_neighbour(event: dict[str, Any]) -> dict[str, Any]:
    repo = get_repo()
    parent_id, esc_id = event["parent_id"], event["esc_id"]
    reply = (event.get("reply") or {}).get("decision", "timeout")
    esc = repo.get_escalation(parent_id, esc_id) or {}
    repo.update_escalation(parent_id, esc_id, task_token=None, current_contact=None)
    repo.append_escalation_event(parent_id, esc_id, {"event": f"parent_{reply}"})
    neighbour_id = esc.get("neighbour_id")
    if not neighbour_id or reply in ("deny", "no_neighbour"):
        return {"contacted": False}
    neighbour = repo.get_member(parent_id, neighbour_id) or {"name": neighbour_id}
    profile = repo.get_profile(parent_id) or {}
    decision = authorize(
        parent_id,
        principal=("Neighbour", neighbour_id),
        action="contact_neighbour",
        topic="safety",
        requested_by="Suraksha::coordinator",
        context=_ctx(esc, parent_confirmed=reply == "confirm", escalation_timed_out=reply == "timeout"),
        summary=f"Ask {neighbour['name']} to check on {profile.get('name', 'Amma')}",
    )
    if not decision.allowed:
        return {"contacted": False}
    ask = f"Her family couldn't be reached. Could you look in on {profile.get('name', 'Amma')}?"
    await channel.post(
        parent_id,
        audience=neighbour_id,
        kind="escalation_ask",
        title=f"Could you check on {profile.get('name', 'Amma')}?",
        body=ask,
        related_id=f"esc#{esc_id}#neighbour",
        data={"esc_id": esc_id},
        reach=channel.Reach(text=f"Suraksha: {ask} Reply YES if you are going. {_respond_link(esc_id)}"),
    )
    repo.update_escalation(parent_id, esc_id, contacted=sorted({*esc.get("contacted", []), neighbour_id}))
    repo.append_escalation_event(parent_id, esc_id, {"event": "neighbour_contacted", "member": neighbour_id})
    return {"contacted": True}


async def notify_all(event: dict[str, Any]) -> dict[str, Any]:
    """Nobody confirmed (or something failed): every child gets a clear, calm message."""
    repo = get_repo()
    parent_id, esc_id = event["parent_id"], event["esc_id"]
    profile = repo.get_profile(parent_id) or {}
    name = profile.get("name", "Amma")
    esc = repo.get_escalation(parent_id, esc_id) or {}
    children = [m for m in repo.list_members(parent_id) if m.get("role") == "child"]
    for child in children:
        authorize(
            parent_id,
            principal=("Family", child["id"]),
            action="notify_member",
            topic="safety",
            requested_by="Suraksha::coordinator",
            context=_ctx(esc),
            summary=f"Tell {child['name']} no one has confirmed",
        )
        urgent = f"No one has confirmed they can check on {name}. Please call her or someone nearby. If it's urgent, call 112."
        await channel.post(
            parent_id,
            audience=child["id"],
            kind="escalation_update",
            title=f"Please check on {name}",
            body=urgent,
            related_id=f"esc#{esc_id}#all#{child['id']}",
            data={"esc_id": esc_id},
            reach=channel.Reach(text=f"Suraksha: {urgent}"),
        )
    repo.update_escalation(parent_id, esc_id, contacted=sorted({*esc.get("contacted", []), *(c["id"] for c in children)}))
    repo.append_escalation_event(parent_id, esc_id, {"event": "notified_all", "reason": event.get("reason", "no_response")})
    return {"notified": len(children)}


async def finish(event: dict[str, Any]) -> dict[str, Any]:
    repo = get_repo()
    parent_id, esc_id = event["parent_id"], event["esc_id"]
    esc = repo.get_escalation(parent_id, esc_id) or {}
    if esc.get("status") not in ("accepted", "resolved", "stopped"):
        repo.update_escalation(parent_id, esc_id, status="closed", closed_at=clock.iso(clock.now()), task_token=None)
        repo.release_escalation_lock(parent_id, esc_id)
    return {"done": True}


async def failsafe(event: dict[str, Any]) -> dict[str, Any]:
    log("escalation_failsafe", payload=event)
    await aws_channels.publish_ops(
        "Suraksha: an escalation failed",
        f"Escalation {event.get('esc_id')} for {event.get('parent_id')} hit the failsafe: {event.get('error')}. "
        "Every child is being messaged; check the EscalationLogs log group.",
    )
    await notify_all({**event, "reason": "workflow_error"})
    get_repo().update_escalation(event["parent_id"], event["esc_id"], status="failed")
    get_repo().release_escalation_lock(event["parent_id"], event["esc_id"])
    return {"failsafe": True}


STEPS = {
    "init": init,
    "ask_contact": ask_contact,
    "next_contact": next_contact,
    "accepted": accepted,
    "ask_parent_neighbour": ask_parent_neighbour,
    "contact_neighbour": contact_neighbour,
    "notify_all": notify_all,
    "finish": finish,
    "failsafe": failsafe,
}

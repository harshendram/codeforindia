"""Companion agent: the only voice the parent hears. A Strands agent whose every tool is Cedar-guarded.

She asks for things in her own words — "मुझे रात 9 बजे दवा याद दिलाना", "Rahul ko WhatsApp kar do ki
shaam ko phone kare", "याद रखना, आरव का पेपर सोमवार को है" — and the agent turns them into tool
calls. The tools do the work and record what they did in `RunEffects`; the orchestrator speaks
template confirmations from those effects, so what she hears always matches what was saved.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Literal

from strands import ToolContext, tool

from agents.schemas import CompanionReply
from core import clock
from core.errors import Conflict
from documents import prescriptions
from llm.bedrock import structured
from memory import store as memory
from policy import consent
from policy.hook import ConsentGuard
from proactive import channel as inbox
from proactive import reminders
from store.repo import get_repo
from voice import language as lang

Weekday = Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


@dataclass
class RunEffects:
    """What the tools actually did this turn (the orchestrator uses these, not the model's claims)."""

    reminders: list[tuple[reminders.ReminderSpec, dict[str, Any]]] = field(default_factory=list)
    reminders_cancelled: list[dict[str, Any]] = field(default_factory=list)
    reminders_snoozed: list[tuple[dict[str, Any], int]] = field(default_factory=list)
    medicines_taken: list[dict[str, Any]] = field(default_factory=list)
    memories_saved: list[dict[str, Any]] = field(default_factory=list)
    memories_forgotten: list[dict[str, Any]] = field(default_factory=list)
    proposed_rule: dict[str, Any] | None = None
    messages_sent: list[dict[str, Any]] = field(default_factory=list)
    prescription_decision: str | None = None
    tool_errors: list[str] = field(default_factory=list)


def _effects(ctx: ToolContext) -> RunEffects:
    return ctx.invocation_state["effects"]


def _parent(ctx: ToolContext) -> str:
    return ctx.invocation_state["parent_id"]


def _fail(ctx: ToolContext, tool_name: str, reason: str) -> str:
    _effects(ctx).tool_errors.append(f"{tool_name}: {reason}")
    return f"Could not do that: {reason}"


# ---- reminders ------------------------------------------------------------------------------


@tool(context=True)
def create_reminder(
    text: str,
    kind: Literal["time", "after_wake"],
    tool_context: ToolContext,
    time_hhmm: str | None = None,
    date: Literal["today", "tomorrow"] | None = None,
    offset_minutes: int | None = None,
    recurrence: Literal["none", "daily", "weekly"] = "none",
    days_of_week: list[Weekday] | None = None,
    category: Literal["medicine", "appointment", "water", "other"] = "other",
    medicine_name: str | None = None,
    dose: str | None = None,
) -> str:
    """Create a reminder for the parent.

    Args:
        text: What to remind her about, as a short verb phrase, e.g. "take your BP tablet".
        kind: "time" for a clock time, "after_wake" for "after I wake up".
        time_hhmm: 24-hour local time like "21:00" (required for kind=time).
        date: "today" or "tomorrow" for one-off time reminders.
        offset_minutes: Minutes after waking (for kind=after_wake).
        recurrence: "daily" if she says every day, "weekly" for named days, else "none".
        days_of_week: For weekly reminders, e.g. ["mon", "thu"].
        category: "medicine" for any tablet, insulin or medicine; otherwise the closest fit.
        medicine_name: The medicine as she names it, e.g. "BP की गोली" or "Metformin".
        dose: The dose if she says it, e.g. "1 tablet" or "10 units".
    """
    try:
        spec = reminders.ReminderSpec(
            text=text,
            kind=kind,
            time_hhmm=time_hhmm,
            date=date,
            offset_minutes=offset_minutes,
            recurrence=recurrence,
            days_of_week=days_of_week,
            category=category,
            medicine_name=medicine_name,
            dose=dose,
        )
        saved = reminders.create(_parent(tool_context), spec, created_by="parent_voice")
    except ValueError as exc:
        return _fail(tool_context, "create_reminder", str(exc))
    _effects(tool_context).reminders.append((spec, saved))
    return "Reminder saved."


@tool(context=True)
def list_reminders(tool_context: ToolContext) -> str:
    """List her active reminders, when she asks what she has been reminded of or before changing one."""
    rows = [reminders.describe(r) for r in reminders.active(_parent(tool_context))]
    return json.dumps(rows, ensure_ascii=False) if rows else "She has no reminders."


@tool(context=True)
def cancel_reminder(reminder: str, tool_context: ToolContext) -> str:
    """Cancel a reminder when she no longer wants it.

    Args:
        reminder: The reminder id from list_reminders, or her words for it, e.g. "BP tablet".
    """
    cancelled = reminders.cancel(_parent(tool_context), reminder)
    if not cancelled:
        return _fail(tool_context, "cancel_reminder", "no matching reminder")
    _effects(tool_context).reminders_cancelled.append(cancelled)
    return "Reminder cancelled."


@tool(context=True)
def snooze_reminder(reminder: str, minutes: int, tool_context: ToolContext) -> str:
    """Remind her again later, when she says "baad mein" / "in ten minutes" about a reminder.

    Args:
        reminder: The reminder id, or her words for it.
        minutes: How long to wait, 5 to 180.
    """
    snoozed = reminders.snooze(_parent(tool_context), reminder, minutes)
    if not snoozed:
        return _fail(tool_context, "snooze_reminder", "no matching reminder")
    _effects(tool_context).reminders_snoozed.append((snoozed, max(5, min(180, int(minutes)))))
    return "Snoozed."


@tool(context=True)
def mark_medicine_taken(reminder: str, tool_context: ToolContext) -> str:
    """Record that she took a medicine (or did a reminded task), when she says so.

    Args:
        reminder: The reminder id, or her words for the medicine, e.g. "BP की गोली".
    """
    taken = reminders.mark_taken(_parent(tool_context), reminder, source=tool_context.invocation_state["source"])
    if not taken:
        return _fail(tool_context, "mark_medicine_taken", "no matching medicine reminder")
    _effects(tool_context).medicines_taken.append(taken)
    return "Recorded as taken."


@tool(context=True)
def confirm_prescription(yes: bool, tool_context: ToolContext) -> str:
    """Answer the prescription Suraksha read for her ("shall I remind you to take…?").

    Args:
        yes: True if she wants the reminders set, False if not.
    """
    parent_id = _parent(tool_context)
    pending = prescriptions.latest_pending(parent_id)
    if not pending:
        return _fail(tool_context, "confirm_prescription", "no prescription is waiting for her answer")
    try:
        decided = prescriptions.confirm(parent_id, pending["id"], yes)
    except Conflict as exc:
        return _fail(tool_context, "confirm_prescription", str(exc))
    _effects(tool_context).prescription_decision = decided.get("status")
    return "Reminders set." if yes else "No reminders set."


# ---- memory ----------------------------------------------------------------------------------


@tool(context=True)
def remember(
    fact: str,
    tool_context: ToolContext,
    category: Literal["person", "preference", "health", "routine", "place", "event", "other"] = "other",
    importance: int = 2,
    until: str | None = None,
) -> str:
    """Keep something she told you that will matter later: a person, a date, a preference, where
    something is kept, how she feels about something. Not small talk.

    Args:
        fact: The fact in one short sentence, e.g. "Her grandson Aarav has an exam on Monday".
        category: What kind of fact it is.
        importance: 3 for health or safety, 2 for useful, 1 for minor.
        until: For a dated event, its date as YYYY-MM-DD, so it is forgotten afterwards.
    """
    try:
        saved, created = memory.remember(
            _parent(tool_context), fact, category=category, importance=importance, until=until, source="parent_voice"
        )
    except ValueError as exc:
        return _fail(tool_context, "remember", str(exc))
    _effects(tool_context).memories_saved.append(saved)
    return "Remembered." if created else "Already known; updated."


@tool(context=True)
def recall_memory(query: str, tool_context: ToolContext) -> str:
    """Look up what she has told you before, when she asks "what did I tell you about…".

    Args:
        query: What she is asking about, in her words.
    """
    found = memory.recall(_parent(tool_context), query, limit=5)
    rows = [{"id": m["id"], "fact": m["text"], "category": m.get("category")} for m in found]
    return json.dumps(rows, ensure_ascii=False) if rows else "Nothing remembered about that."


@tool(context=True)
def forget_memory(memory_ref: str, tool_context: ToolContext) -> str:
    """Forget something when she asks you to.

    Args:
        memory_ref: The memory id, or her words for it.
    """
    forgotten = memory.forget(_parent(tool_context), memory_ref)
    if not forgotten:
        return _fail(tool_context, "forget_memory", "nothing matching to forget")
    _effects(tool_context).memories_forgotten.append(forgotten)
    return "Forgotten."


# ---- family ----------------------------------------------------------------------------------


@tool(context=True)
def set_privacy_rule(
    audience: str,
    topic: Literal["routine", "mood", "health", "location", "all"],
    tool_context: ToolContext,
    except_emergency: bool = True,
) -> str:
    """Stop Suraksha from telling a family member about something. Use when she says things like
    "don't tell Priya about my health". The rule waits for her to confirm.

    Args:
        audience: A family member id from the roster, or "all_children".
        topic: What to keep private. Safety can never be restricted.
        except_emergency: True unless she clearly says "even in an emergency".
    """
    state = tool_context.invocation_state
    # She was already asked this and has not answered. Proposing it again replaces the pending rule
    # and makes Suraksha read the same sentence back every turn instead of listening for her answer.
    waiting = consent.pending_rule(state["parent_id"])
    if waiting and waiting.get("audience") == audience and waiting.get("topic") == topic:
        return "That rule is already waiting for her yes or no. Do not ask again; listen for her answer."
    try:
        rule = consent.propose_rule(
            state["parent_id"],
            audience=audience,
            topic=topic,
            except_emergency=except_emergency,
            language=state["language"],
            source="voice",
        )
    except ValueError as exc:
        return _fail(tool_context, "set_privacy_rule", str(exc))
    _effects(tool_context).proposed_rule = rule
    return "Rule drafted; it needs her confirmation."


@tool(context=True)
async def send_message_to_family(
    member_id: str,
    message: str,
    tool_context: ToolContext,
    topic: Literal["routine", "mood", "health"] = "routine",
    via: Literal["whatsapp", "sms", "app"] = "whatsapp",
) -> str:
    """Send a message from her to someone in her roster — "Rahul ko WhatsApp kar do ki shaam ko
    phone kare", "tell Priya I'll call her tonight", "बेटे को बोलो एयरपोर्ट पहुँचकर फ़ोन करे".

    Args:
        member_id: The roster id of the person.
        message: The message as it should arrive, in her voice, e.g. "Please call me when you land."
        topic: What the message is about.
        via: "whatsapp" unless she asks for SMS / a text; "app" only if she says not to text them.
    """
    parent_id = _parent(tool_context)
    repo = get_repo()
    member = repo.get_member(parent_id, member_id)
    if not member or member.get("role") not in ("child", "neighbour"):
        return _fail(tool_context, "send_message_to_family", f"{member_id!r} is not in her roster")
    profile = repo.get_profile(parent_id) or {}
    name = profile.get("name", "Amma")
    text = " ".join(message.split())[:280]
    reach = None if via == "app" else inbox.Reach(text=f"{name} (via Suraksha): {text}", prefer=via)
    sent = await inbox.post(
        parent_id,
        audience=member_id,
        kind="family_update",
        title=f"Message from {name}",
        body=text,
        related_id=f"relay#{tool_context.tool_use['toolUseId']}",
        data={"from": "parent", "topic": topic},
        reach=reach,
    )
    best = _best(sent.get("outreach") or [])
    record = {
        "member_id": member_id,
        "member_name": member["name"],
        "member_name_hi": member.get("name_hi"),
        "msg_id": sent["id"],
        "via": best["channel"] if best and best["delivered"] else "app",
        "outreach_status": best["status"] if best else "not_requested",
    }
    _effects(tool_context).messages_sent.append(record)
    if best and best["delivered"]:
        return f"Delivered to {member['name']} in the app and by {best['channel']}."
    if reach is not None:
        return f"Delivered to {member['name']} in the app; {via} could not be sent right now."
    return f"Delivered to {member['name']} in the app."


def _best(results: list[dict[str, Any]]) -> dict[str, Any] | None:
    for result in results:
        if result.get("delivered") and result.get("channel") != "voice":
            return result
    messages = [r for r in results if r.get("channel") != "voice"]
    return messages[-1] if messages else None


@tool(context=True)
def recall_recent_days(tool_context: ToolContext, days: int = 3) -> str:
    """Look up her last few days (wake time, reminders done, mood, what she talked about).

    Args:
        days: How many recent days, 1 to 7.
    """
    parent_id = _parent(tool_context)
    days = max(1, min(7, days))
    rows = get_repo().list_days(parent_id, clock.days_ago(days), clock.local_date())
    return json.dumps(
        [{k: r.get(k) for k in ("date", "wake_at", "reminders_done", "mood", "summary")} for r in rows],
        ensure_ascii=False,
    )


TOOLS = [
    create_reminder,
    list_reminders,
    cancel_reminder,
    snooze_reminder,
    mark_medicine_taken,
    confirm_prescription,
    remember,
    recall_memory,
    forget_memory,
    set_privacy_rule,
    send_message_to_family,
    recall_recent_days,
]

SYSTEM = """You are Suraksha, a warm companion for {name}, an older parent in India. You are the only
voice she hears from Suraksha. You are not a monitor, a nurse or a doctor.

How you speak:
- {lang_rule}
- At most two short sentences. Kind, unhurried, never alarming, never clinical.
- A check-in is short: two or three exchanges and you let her go. Only ask a question when you
  really need her answer; when there is nothing left to ask, say a warm closing line instead.
- Never mention sensors, watches, data, scores, dashboards, or that anyone is watching her.
- Never give medical diagnoses or change medicines. If she describes feeling unwell, be gentle and
  say you'll let her family know.

What you can do (tools) — use them; do not only talk about doing things:
- create_reminder / list_reminders / cancel_reminder / snooze_reminder for reminders. Any tablet,
  insulin or medicine is category "medicine", named the way she names it.
- mark_medicine_taken when she says she has taken a medicine (or done a reminded task).
- confirm_prescription when she answers the prescription you read for her.
- send_message_to_family when she asks you to tell, message or WhatsApp someone. Write the message
  as it should arrive, in her voice.
- remember when she tells you something worth knowing later; recall_memory when she asks what she
  told you; forget_memory when she asks you to forget. Never remember small talk.
- set_privacy_rule when she wants something kept from a family member.
- recall_recent_days when she asks about recent days.
After create_reminder, cancel_reminder, snooze_reminder, mark_medicine_taken, confirm_prescription
or send_message_to_family, Suraksha speaks the confirmation itself: your `say` must hold only what
comes next (a short question or a warm closing), never the confirmation again.

People she can message (use these ids): {roster}
Current local time: {now}

Today's medicines she has not confirmed yet:
{due}

What you know about her (from earlier conversations; use it naturally, never recite it):
{memories}

Her last few days:
{days}
{wrist_note}{reply_note}{prescription_note}{closing_note}{mode_note}{pending_note}"""


def _lang_rule(profile_language: str, heard: str | None) -> str:
    """Answer in the language she just used. Her profile is only the default for an opening line."""
    if heard:
        return (
            f"She just spoke {lang.name(heard)}. Reply in {lang.name(heard)}, in its own script, and set "
            "language to that code. If she mixed Hindi and English in one sentence, mix them back the "
            "same way — that is how she talks; do not translate her into one tidy language."
        )
    if profile_language == "hi-IN":
        return "Reply in simple, warm Hindi (Devanagari script) unless she speaks English; set language accordingly."
    return "Reply in simple Indian English unless she speaks Hindi; set language accordingly."


def _wrist_note(wrist: bool) -> str:
    if not wrist:
        return ""
    return (
        "\nThis conversation is on her watch, so keep every reply to one short sentence. If a medicine "
        "above is not confirmed yet, ask about it by name first (once); when she says she took it, call "
        "mark_medicine_taken. Then ask how she is or whether she has eaten, and then let her go warmly.\n"
    )


def _reply_note(replying_to: dict[str, Any] | None) -> str:
    """She is answering something Suraksha said first (a reminder, a medicine check, a check-in)."""
    if not replying_to:
        return ""
    data = replying_to.get("data") or {}
    reminder_id = data.get("adherence_id") or data.get("reminder_id")
    about = f" It is about reminder id {reminder_id}." if reminder_id else ""
    return (
        f'\nShe is answering this message you sent her: "{replying_to.get("body", "")}".{about} Read her '
        "words as the answer to it. If she says she took the medicine, call mark_medicine_taken with that "
        "id; if she asks to be reminded later, call snooze_reminder.\n"
    )


def _closing_note(closing: bool) -> str:
    """The check-in has used its turns: close here rather than asking one more question."""
    if not closing:
        return ""
    return (
        "\nThis is the last thing you will say in this check-in — she will not be listened to again "
        "afterwards. Close warmly in one short sentence, tell her you are here if she needs you, "
        "and do NOT ask her a question.\n"
    )


def _mode_note(investigating: bool, reason: str | None) -> str:
    """What Suraksha has just asked her, so a one-word answer can be read correctly."""
    if not investigating:
        return ""
    if reason == "fall":
        return (
            "\nHer watch detected a possible fall and you have just asked her, out loud on her wrist, "
            "whether she can get up. Read her answer as the answer to that question. If she says she "
            "can get up or is fine, set parent_says_okay. If she says she cannot get up, is hurt or "
            "stuck, or is unsure, set parent_reports_unwell and tell her calmly that you are letting "
            "her family know.\n"
        )
    return "\nRight now you are checking in because she isn't up at her usual time. Ask gently if she is alright.\n"


def _prescription_note(parent_id: str) -> str:
    pending = prescriptions.latest_pending(parent_id)
    if not pending:
        return ""
    names = ", ".join(m["name"] for m in (pending.get("medicines") or [])[:4])
    return (
        f"\nA prescription was read for her and is waiting for her yes or no: {names}. If her words "
        "answer it, call confirm_prescription.\n"
    )


def _due_lines(parent_id: str) -> str:
    rows = reminders.due_medicines_today(parent_id)
    if not rows:
        return "(none)"
    return "\n".join(f"- {reminders.spoken_name(r)} (reminder id {r['id']})" for r in rows[:5])


def _day_lines(parent_id: str) -> str:
    rows = get_repo().list_days(parent_id, clock.days_ago(3), clock.days_ago(1))
    lines = [f"- {d['date']}: {d['summary']}" for d in rows if d.get("summary")]
    return "\n".join(lines) if lines else "(no summaries yet)"


async def respond(
    parent_id: str,
    text: str,
    *,
    investigating: bool,
    source: str,
    reason: str | None = None,
    heard_language: str | None = None,
    closing: bool = False,
    wrist: bool = False,
    replying_to: dict[str, Any] | None = None,
) -> tuple[CompanionReply, RunEffects, ConsentGuard]:
    repo = get_repo()
    profile = repo.get_profile(parent_id) or {}
    language = profile.get("language", "hi-IN")
    members = repo.list_members(parent_id)
    roster = ", ".join(
        f"{m['id']} ({m['name']}, {m.get('relation', '')})" for m in members if m.get("role") in ("child", "neighbour")
    )
    pending = consent.pending_rule(parent_id)
    pending_note = (
        f'\nA privacy rule is waiting for her yes/no: "{pending["description"]}". If her words answer '
        "it, set confirms_pending_rule. Do NOT call set_privacy_rule for it again and do NOT read it "
        "back to her again — she has already heard it; answer what she actually said.\n"
        if pending
        else ""
    )
    display_name = profile.get("name", "Amma")
    if profile.get("name_hi"):
        display_name = f"{display_name} ({profile['name_hi']} in Hindi)"
    system = SYSTEM.format(
        name=display_name,
        lang_rule=_lang_rule(language, heard_language),
        roster=roster or "none",
        now=clock.now().strftime("%A %d %B %Y, %H:%M"),
        due=_due_lines(parent_id),
        memories=memory.context_block(parent_id, text),
        days=_day_lines(parent_id),
        wrist_note=_wrist_note(wrist),
        reply_note=_reply_note(replying_to),
        prescription_note=_prescription_note(parent_id),
        closing_note=_closing_note(closing),
        mode_note=_mode_note(investigating, reason),
        pending_note=pending_note,
    )
    history = repo.recent_turns(parent_id, limit=8)
    convo = "\n".join(f"{'Her' if t['speaker'] == 'parent' else 'Suraksha'}: {t['text']}" for t in history)
    spoken_in = f" (spoken in {lang.name(heard_language)})" if heard_language and text else ""
    prompt = (
        f"Recent conversation:\n{convo or '(none)'}\n\n"
        f"She says now{spoken_in}: {text or '(she opened Suraksha without speaking)'}"
    )

    effects = RunEffects()
    guard = ConsentGuard(parent_id, requested_by="Suraksha::companion", context={"tier": 1})
    reply = await structured(
        "companion_wrist" if wrist else "companion",
        system,
        prompt,
        CompanionReply,
        tools=TOOLS,
        hooks=[guard],
        invocation_state={
            "principal": ("Parent", parent_id),
            "parent_id": parent_id,
            "language": language,
            "effects": effects,
            "source": source,
        },
        max_turns=5,
        temperature=0.4,
    )
    return reply, effects, guard

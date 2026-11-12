"""Deterministic event engine. The model handles language and judgement; code decides what happens.

Events: a parent turn (tablet or watch), a watch signal, "I'm okay", and the one-minute sweep
(reminders, medicine follow-ups, the wake window, investigation timeouts, the evening check-in and
the nightly summary).
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any, Literal

from agents import checkin, companion, fall
from agents.schemas import CompanionReply, DeviationJudgment
from analytics import warehouse
from config import FALL_WINDOW_MIN, INVESTIGATION_WINDOW_MIN, WAKE_GRACE_MIN
from core import clock, nearby
from core.errors import Conflict, LLMError, NotConfigured, NotFound
from core.ids import new_id
from core.log import log
from core.names import display
from documents import prescriptions
from escalation import service as escalation
from memory import summary
from notify import outreach
from policy import consent
from policy.tiers import TIER_LABEL, decide
from proactive import channel, evening, morning, reminders
from scoring import deviation, judge
from store.repo import get_repo

SPEAKER = "suraksha"

# ---- parent turns ---------------------------------------------------------------------------

# A wrist check-in is a short exchange, not a conversation: a greeting, one follow-up and a close.
# The server holds the ceiling, so the watch can never be left listening for an answer nobody wanted.
MAX_WRIST_TURNS = 3
# Before this she always gets another turn, even if Suraksha's line happened not to end in a
# question; after it, a line with nothing to answer closes the check-in.
MIN_WRIST_TURNS = 2


async def on_parent_turn(
    parent_id: str,
    text: str,
    *,
    source: str,
    language: str | None = None,
    duration_sec: float | None = None,
    turn: int | None = None,
    reply_to: str | None = None,
) -> dict[str, Any]:
    """Anything she says, from either device. `reply_to` is the message she is answering, if any."""
    repo = get_repo()
    profile = _profile(parent_id)
    today = clock.local_date()
    investigation = repo.open_investigation(parent_id)

    if text and investigation and investigation.get("reason") == "fall":
        # She is answering the fall question. From here to the ringing phone nothing is generated:
        # see agents/fall.py.
        return await _on_fall_answer(parent_id, profile, text, investigation, language=language)

    replying = _message_she_is_answering(parent_id, reply_to)
    if text and replying and replying.get("kind") == "neighbour_question":
        return await _on_neighbour_answer(parent_id, profile, text, replying, language=language)

    wrist = source == "watch_voice"
    if text:
        repo.add_turn(parent_id, "parent", text, source=source, language=language)
        repo.set_day_if_absent(parent_id, today, "checkin_at", clock.iso(clock.now()))

    closing = turn is not None and turn >= MAX_WRIST_TURNS
    try:
        reply, effects, guard = await companion.respond(
            parent_id,
            text,
            investigating=bool(investigation),
            source=source,
            reason=(investigation or {}).get("reason"),
            heard_language=language,  # what she just spoke, not what her profile says
            closing=closing,
            wrist=wrist,
            replying_to=replying,
        )
    except LLMError as exc:
        if wrist:
            # No model, but she still gets her check-in: the fixed script in agents/checkin.py.
            log("wrist_checkin_offline", parent_id=parent_id, detail=exc.detail)
            return _watch_checkin(parent_id, profile, text, turn=turn or 0)
        if text and replying and (replying.get("data") or {}).get("reminder_id"):
            return _answer_reminder_offline(parent_id, profile, text, replying)
        raise

    say = _compose_say(reply, effects, profile)
    rule = _resolve_pending_rule(parent_id, reply, effects)
    if replying and text:
        channel.retire(parent_id, channel.base_related_id(str(replying.get("related_id", ""))))

    day_fields: dict[str, Any] = {}
    if reply.mood != "unknown":
        day_fields["mood"] = reply.mood
    if reply.parent_reports_unwell:
        day_fields["unwell_reported"] = True
    if day_fields:
        repo.update_day(parent_id, today, **day_fields)

    outcome: dict[str, Any] = {"escalated": False}
    if text:
        outcome = await _assess_parent_words(
            parent_id, profile, text, reply, investigation=investigation, duration_sec=duration_sec
        )
    repo.add_turn(
        parent_id, SPEAKER, say, agent="companion_wrist" if wrist else "companion", language=reply.language, source=source
    )
    return {
        "say": say,
        "listen": _still_listening(say, turn=turn, closing=closing, rule=rule, investigation=investigation),
        "language": reply.language,
        "mood": reply.mood,
        "pending_rule": rule,
        "reminders_created": [saved["id"] for _, saved in effects.reminders],
        "medicines_taken": [r["id"] for r in effects.medicines_taken],
        "memories_saved": [m["id"] for m in effects.memories_saved],
        "messages_sent": effects.messages_sent,
        "denied_tools": guard.denied_tools,
        **outcome,
    }


def _message_she_is_answering(parent_id: str, reply_to: str | None) -> dict[str, Any] | None:
    if not reply_to:
        return None
    msg = get_repo().get_message(parent_id, reply_to)
    if not msg or msg.get("audience") not in (channel.PARENT, channel.PARENT_WATCH):
        return None
    return msg


def _result(say: str, language: str, *, listen: bool, **extra: Any) -> dict[str, Any]:
    """The reply shape for turns answered by fixed words rather than the companion."""
    return {
        "say": say,
        "listen": listen,
        "language": language,
        "mood": "unknown",
        "pending_rule": None,
        "reminders_created": [],
        "medicines_taken": [],
        "memories_saved": [],
        "messages_sent": [],
        "denied_tools": [],
        "escalated": False,
        **extra,
    }


def _watch_checkin(parent_id: str, profile: dict[str, Any], text: str, *, turn: int) -> dict[str, Any]:
    """The wrist check-in when no model can answer: the fixed beats in agents/checkin.py.

    Her words were already written to the conversation by the caller. A clear "yes" about her
    medicine on the first beat is still recorded, because that is the one fact that matters.
    """
    repo = get_repo()
    due = reminders.due_medicines_today(parent_id)
    medicine = reminders.spoken_name(due[0]) if due else "दवा"
    taken: list[str] = []
    if turn <= 0:
        say, listen = checkin.opening(profile, hour=clock.now().hour, tablet=medicine), True
    elif turn == 1:
        say, listen = checkin.after_tablet(text), True
        if due and checkin.said_yes(text) and reminders.mark_taken(parent_id, due[0]["id"], source="watch_offline"):
            taken.append(due[0]["id"])
    elif turn == 2:
        say, listen = checkin.close(profile, text), False
    else:
        say, listen = checkin.parting(profile), False
    repo.add_turn(parent_id, SPEAKER, say, agent="checkin_script", language="hi-IN", source="watch_voice")
    return _result(say, "hi-IN", listen=listen, medicines_taken=taken, offline=True)


def _answer_reminder_offline(parent_id: str, profile: dict[str, Any], text: str, msg: dict[str, Any]) -> dict[str, Any]:
    """She answered a medicine question while the model was down: a plain yes is still recorded."""
    hi = profile.get("language", "hi-IN") == "hi-IN"
    data = msg.get("data") or {}
    taken: list[str] = []
    if checkin.said_yes(text) and reminders.mark_taken(
        parent_id, data.get("adherence_id") or data["reminder_id"], source="offline_answer"
    ):
        taken.append(str(data["reminder_id"]))
        say = "बहुत अच्छा, मैंने लिख लिया।" if hi else "Good, I've noted it."
    else:
        say = "ठीक है, मैं थोड़ी देर में फिर पूछूँगी।" if hi else "Alright, I'll check with you again in a little while."
    get_repo().add_turn(parent_id, SPEAKER, say, agent="reminder_offline", language="hi-IN" if hi else "en-IN")
    return _result(say, "hi-IN" if hi else "en-IN", listen=False, medicines_taken=taken, offline=True)


async def _on_neighbour_answer(
    parent_id: str, profile: dict[str, Any], text: str, msg: dict[str, Any], *, language: str | None
) -> dict[str, Any]:
    """ "Shall I ask Sunita aunty to come?" answered by voice. Her yes or no, read without a model."""
    repo = get_repo()
    hi = profile.get("language", "hi-IN") == "hi-IN"
    repo.add_turn(parent_id, "parent", text, source="neighbour_answer", language=language)
    data = msg.get("data") or {}
    decision: Literal["confirm", "deny"] | None = None
    if checkin.said_no(text):
        decision = "deny"
    elif checkin.said_yes(text):
        decision = "confirm"
    neighbour = data.get("neighbour_name", "")
    if decision is None:
        say = "माफ़ कीजिए, हाँ या ना में बताइए।" if hi else "Sorry — is that a yes or a no?"
        repo.add_turn(parent_id, SPEAKER, say, agent="neighbour_script", language="hi-IN" if hi else "en-IN")
        return _result(say, "hi-IN" if hi else "en-IN", listen=True)
    try:
        await escalation.reply(parent_id, data["esc_id"], responder="parent", decision=decision)
    except (Conflict, NotFound) as exc:
        log("neighbour_answer_late", parent_id=parent_id, detail=str(exc))
    channel.retire(parent_id, channel.base_related_id(str(msg.get("related_id", ""))))
    if decision == "confirm":
        say = f"ठीक है, मैं {neighbour} को बुला रही हूँ।" if hi else f"Okay, I'm asking {neighbour} to come."
    else:
        say = "ठीक है, मैं उन्हें नहीं बुलाऊँगी।" if hi else "Okay, I won't ask them."
    repo.add_turn(parent_id, SPEAKER, say, agent="neighbour_script", language="hi-IN" if hi else "en-IN")
    return _result(say, "hi-IN" if hi else "en-IN", listen=False, neighbour_decision=decision)


async def _on_fall_answer(
    parent_id: str,
    profile: dict[str, Any],
    text: str,
    investigation: dict[str, Any],
    *,
    language: str | None,
) -> dict[str, Any]:
    """Her answer to "can you get up?", read and answered without a model.

    No companion agent, no deviation judge: a keyword check, one of two fixed sentences, and — if
    she cannot get up — the escalation that rings whoever is nearest. Nothing is asked afterwards.
    """
    repo = get_repo()
    repo.add_turn(parent_id, "parent", text, source="fall_answer", language=language)
    okay = fall.reads_as_okay(text)

    if okay:
        repo.close_investigation(parent_id, investigation["id"], "answered")
        _resolve_alert(parent_id, investigation.get("alert_id"), "parent_answered")
        await on_im_okay(parent_id, source="fall_answer")
        say, say_language = fall.reassure(profile)
        outcome: dict[str, Any] = {"escalated": False, "resolved": True}
    else:
        repo.close_investigation(parent_id, investigation["id"], "concern_confirmed")
        alert = repo.get_alert(parent_id, investigation.get("alert_id", "")) or _new_alert(
            parent_id, kind="fall", gate=None, judgment=None, tier=2, status="escalating"
        )
        alert = repo.update_alert(parent_id, alert, fall_answer="could_not_get_up")
        calling = nearby.nearest_family(parent_id)
        if calling:
            say, say_language = fall.calling(profile, calling, by_phone=_can_ring(calling))
        else:
            say, say_language = fall.calling_nobody(profile)
        outcome = await _escalate(parent_id, alert, "critical", call_first=calling["id"] if calling else None)
        if calling:
            outcome["calling"] = {k: calling.get(k) for k in ("id", "name", "relation", "distance_km")}

    repo.add_turn(parent_id, SPEAKER, say, agent="fall_script", language=say_language, source="fall_answer")
    log("fall_answer", parent_id=parent_id, okay=okay, calling=(outcome.get("calling") or {}).get("id"))
    return {
        **_result(say, say_language, listen=False),  # whatever she said, the asking is over
        "fall_answer": "can_get_up" if okay else "could_not_get_up",
        **outcome,
    }


def _can_ring(member: dict[str, Any]) -> bool:
    """Whether the escalation will actually ring this person's phone, so she is told the truth."""
    return bool(
        outreach.normalize_e164(member.get("phone"))
        and "voice" in (member.get("channels") or ["whatsapp", "sms", "voice"])
        and outreach.available("voice")
    )


def _still_listening(
    say: str,
    *,
    turn: int | None,
    closing: bool,
    rule: dict[str, Any] | None,
    investigation: dict[str, Any] | None,
) -> bool:
    """Whether the watch should record another answer: stop at the cap, and never ask a question
    and close in the same breath."""
    if closing:
        return False
    if rule and rule.get("status") == "pending_confirm":
        return True  # she has been read a rule back and has not said yes or no yet
    if investigation:
        return True  # Suraksha asked her something that matters; wait for the answer
    if turn is None or turn < MIN_WRIST_TURNS:
        return True
    return say.rstrip().endswith("?")  # nothing was asked, so there is nothing to wait for


def _compose_say(reply: CompanionReply, effects: companion.RunEffects, profile: dict[str, Any]) -> str:
    """Tool effects are confirmed in fixed words, so what she hears always matches what was saved.

    The model's own line follows only as what comes next (a question or a closing).
    """
    language = reply.language
    hi = language == "hi-IN"
    if effects.proposed_rule:
        desc = effects.proposed_rule["description_hi" if hi else "description"]
        return f"{desc} ठीक है?" if hi else f"{desc} Is that right?"
    confirmed: list[str] = []
    confirmed += [reminders.confirmation(spec, language) for spec, _ in effects.reminders]
    for taken in effects.medicines_taken:
        name = reminders.spoken_name(taken)
        confirmed.append(f"बहुत अच्छा, मैंने लिख लिया कि आपने {name} ले ली।" if hi else f"Good — I've noted that you took your {name}.")
    for _snoozed, minutes in effects.reminders_snoozed:
        confirmed.append(
            f"ठीक है, मैं {minutes} मिनट बाद फिर याद दिलाऊँगी।" if hi else f"Okay, I'll remind you again in {minutes} minutes."
        )
    for cancelled in effects.reminders_cancelled:
        text = cancelled.get("text", "")
        confirmed.append(f"ठीक है, '{text}' वाला रिमाइंडर हटा दिया।" if hi else f"Okay, I've cancelled the reminder to {text}.")
    confirmed += [_relay_confirmation(sent, hi) for sent in effects.messages_sent]
    if effects.prescription_decision == "confirmed":
        confirmed.append(
            "ठीक है, मैंने पर्चे की दवाओं के रिमाइंडर लगा दिए हैं।"
            if hi
            else "Done — I've set reminders for the medicines on your prescription."
        )
    elif effects.prescription_decision == "declined":
        confirmed.append("ठीक है, मैंने कोई रिमाइंडर नहीं लगाया।" if hi else "Alright, I haven't set any reminders from it.")
    if not confirmed:
        return reply.say
    follow_on = reply.say.strip()
    return " ".join([*confirmed, follow_on] if follow_on else confirmed)


def _relay_confirmation(sent: dict[str, Any], hi: bool) -> str:
    """Noted, and sent — and by which route, because that is what she asked for."""
    name = (sent.get("member_name_hi") if hi else None) or sent.get("member_name", "")
    via = sent.get("via")
    if hi:
        if via == "whatsapp":
            return f"ठीक है, मैंने {name} को WhatsApp पर संदेश भेज दिया है।"
        if via == "sms":
            return f"ठीक है, मैंने {name} को SMS भेज दिया है।"
        return f"ठीक है, मैंने {name} को Suraksha पर संदेश भेज दिया है।"
    if via in ("whatsapp", "sms"):
        return f"Done — I've sent {name} your message on {'WhatsApp' if via == 'whatsapp' else 'SMS'}."
    return f"Done — I've sent {name} your message in the Suraksha app."


def _resolve_pending_rule(parent_id: str, reply: CompanionReply, effects: companion.RunEffects) -> dict[str, Any] | None:
    if effects.proposed_rule:
        return effects.proposed_rule
    pending = consent.pending_rule(parent_id)
    if pending and reply.confirms_pending_rule in ("yes", "no"):
        return consent.confirm_rule(parent_id, pending["id"], reply.confirms_pending_rule == "yes")
    return pending


async def _assess_parent_words(
    parent_id: str,
    profile: dict[str, Any],
    text: str,
    reply: CompanionReply,
    *,
    investigation: dict[str, Any] | None,
    duration_sec: float | None,
) -> dict[str, Any]:
    repo = get_repo()
    after_fall = bool(investigation and investigation.get("reason") == "fall")
    if reply.parent_says_okay and not reply.parent_reports_unwell:
        if investigation or repo.active_escalation_id(parent_id):
            await on_im_okay(parent_id, source="parent_words")
            return {"escalated": False, "resolved": True}
        return {"escalated": False}

    gate = deviation.combine(
        deviation.utterance_gate(text),
        deviation.vocal_gate(text, duration_sec, profile["baseline"]),
    )
    if not gate.tripped and not reply.parent_reports_unwell and not after_fall:
        if investigation:
            # She answered and nothing is wrong in her words: that's a real response.
            repo.close_investigation(parent_id, investigation["id"], "answered")
            _resolve_alert(parent_id, investigation.get("alert_id"), "parent_answered")
        return {"escalated": False}

    judgment = await _judge_or_none(
        parent_name=profile["name"],
        baseline=profile["baseline"],
        gate=gate,
        utterance=text,
        recent_days=_recent_days(parent_id),
    )
    tier = decide(
        judgment,
        parent_name=profile["name"],
        parent_reports_unwell=reply.parent_reports_unwell,
        after_fall=after_fall,
        # She was asked whether she can get up and did not say she can: that is a no.
        fall_not_okay=after_fall,
    )
    alert = _alert_for(parent_id, investigation, kind="parent_words", gate=gate, judgment=judgment, tier=tier.tier)
    if after_fall:
        # Whoever goes to her needs to know this before anything else.
        answer = "could_not_get_up" if reply.parent_reports_unwell else "unclear"
        alert = repo.update_alert(parent_id, alert, fall_answer=answer)
    if investigation:
        repo.close_investigation(parent_id, investigation["id"], "concern_confirmed")
    if not tier.escalate:
        return {"escalated": False, "alert_id": alert["id"], "tier": tier.tier}
    # A fall answered out loud never reaches here — it is handled by the fixed script in
    # agents/fall.py — but a fall she never answered still escalates to whoever is nearest.
    calling = nearby.nearest_family(parent_id) if after_fall else None
    return await _escalate(parent_id, alert, tier.severity, call_first=calling["id"] if calling else None)


# ---- watch & I'm okay ---------------------------------------------------------------------


async def on_watch(parent_id: str, kind: str, *, steps: int | None = None, heart_rate: int | None = None) -> dict[str, Any]:
    repo = get_repo()
    now = clock.now()
    signal = repo.add_signal(parent_id, kind, steps=steps, heart_rate=heart_rate)
    if kind == "im_okay":
        return {"signal": signal, **(await on_im_okay(parent_id, source="watch"))}
    if kind == "fall":
        return {"signal": signal, **(await on_possible_fall(parent_id, now))}
    if kind not in ("wake", "first_movement"):
        return {"signal": signal}

    today = clock.local_date(now)
    if not repo.set_day_if_absent(parent_id, today, "wake_at", clock.iso(now)):
        return {"signal": signal, "first_wake": False}

    scheduled = reminders.schedule_after_wake(parent_id, now)
    resolved = False
    if repo.open_investigation(parent_id) or repo.active_escalation_id(parent_id):
        await on_im_okay(parent_id, source="watch_wake")
        resolved = True
    result: dict[str, Any] = {"signal": signal, "first_wake": True, "after_wake_reminders": scheduled, "resolved": resolved}
    try:
        msg = await morning.run(parent_id, now)
        result["morning_message_id"] = msg["id"] if msg else None
    except Exception as exc:  # the wake is recorded either way; the failure is logged and returned
        log("morning_checkin_failed", parent_id=parent_id, error=repr(exc))
        result["morning_error"] = str(exc)
    return result


async def on_possible_fall(parent_id: str, now: Any) -> dict[str, Any]:
    """The watch thinks she fell. Ask her first — one short question — then escalate fast if she can't answer.

    A fall is never a silent alert and never an immediate blast to the family: she gets a moment to
    say she is fine, and the window is minutes rather than the quarter hour a late wake-up gets.
    """
    repo = get_repo()
    profile = _profile(parent_id)
    body, body_language = fall.ask(profile)
    # The watch can fire twice on one tumble; still speak the question so a retry is not silent.
    if not repo.claim_dedupe(parent_id, f"alert#fall#{clock.iso(now)[:15]}"):
        return {"fall": True, "skipped": "duplicate", "say": body, "language": body_language, "listen": True}
    if repo.active_escalation_id(parent_id):
        return {"fall": True, "skipped": "already_escalating", "say": body, "language": body_language, "listen": True}

    gate = deviation.GateResult(True, 0.8, [{"code": "watch_detected_possible_fall", "level": "strong"}])
    alert = _new_alert(parent_id, kind="fall", gate=gate, judgment=None, tier=1, status="investigating")
    inv = _open_investigation(parent_id, alert, now, minutes=FALL_WINDOW_MIN, reason="fall")
    # Her wrist already speaks the question; the tablet copy is for anyone looking at the tablet.
    await channel.post(
        parent_id,
        audience="parent",
        kind="investigation",
        body=body,
        related_id=f"investigation#{inv['id']}",
        data={"reason": "fall"},
        watch=False,
    )
    log("possible_fall", parent_id=parent_id, alert_id=alert["id"], window_min=FALL_WINDOW_MIN)
    return {
        "fall": True,
        "alert_id": alert["id"],
        "asked_parent": True,
        "say": body,
        "language": body_language,
        "listen": True,  # the watch should record her answer straight after speaking this
    }


def _open_investigation(parent_id: str, alert: dict[str, Any], now: Any, *, minutes: int, reason: str) -> dict[str, Any]:
    inv = {
        "id": new_id(),
        "alert_id": alert["id"],
        "asked_at": clock.iso(now),
        "due_at": clock.iso(now + timedelta(minutes=minutes)),
        "status": "open",
        "reason": reason,
    }
    get_repo().put_investigation(parent_id, inv)
    return inv


async def on_im_okay(parent_id: str, *, source: str) -> dict[str, Any]:
    repo = get_repo()
    now = clock.now()
    repo.update_day(parent_id, clock.local_date(now), im_okay_at=clock.iso(now))
    investigation = repo.open_investigation(parent_id)
    resolved_alert = False
    if investigation:
        repo.close_investigation(parent_id, investigation["id"], "parent_okay")
        resolved_alert = _resolve_alert(parent_id, investigation.get("alert_id"), f"parent_okay:{source}")
    stopped = await escalation.stop(parent_id, reason=f"parent_okay:{source}")
    if stopped:
        alert = repo.get_alert(parent_id, stopped.get("alert_id", ""))
        if alert:
            repo.update_alert(parent_id, alert, status="resolved", resolution=f"parent_okay:{source}")
            resolved_alert = True
    # She is fine, so nothing should still read as open — including an alert whose workflow already
    # ran to the end without anyone confirming.
    still_open = repo.open_alert(parent_id)
    if still_open:
        repo.update_alert(parent_id, still_open, status="resolved", resolution=f"parent_okay:{source}")
        resolved_alert = True
    return {
        "okay": True,
        "investigation_closed": bool(investigation),
        "escalation_stopped": bool(stopped),
        "alert_resolved": resolved_alert,
    }


# ---- sweep (EventBridge Scheduler, every minute) ---------------------------------------------


async def sweep() -> dict[str, Any]:
    now = clock.now()
    out: dict[str, Any] = {
        "reminders": await reminders.fire_due(now),
        "medicine_followups": await reminders.fire_followups(now),
        "wake_checks": 0,
        "investigations": 0,
        "evening_checkins": 0,
        "summaries": 0,
        "prescriptions_read": 0,
        "analytics_exports": 0,
    }
    repo = get_repo()
    for parent_id in _parent_ids():
        for key, step in (
            ("wake_checks", check_wake_window),
            ("evening_checkins", evening.maybe_run),
            ("summaries", summary.maybe_run),
            ("analytics_exports", warehouse.maybe_export),
        ):
            try:
                if await step(parent_id, now):
                    out[key] += 1
            except Exception as exc:  # one failing step must not stop the others
                log("sweep_step_failed", parent_id=parent_id, step=key, error=repr(exc))
        try:
            out["prescriptions_read"] += await prescriptions.advance(parent_id)
        except Exception as exc:
            log("sweep_step_failed", parent_id=parent_id, step="prescriptions", error=repr(exc))
    for inv in repo.due_investigations(now):
        try:
            await investigation_timeout(inv["parent_id"], inv)
            out["investigations"] += 1
        except Exception as exc:
            log("investigation_timeout_failed", parent_id=inv["parent_id"], error=repr(exc))
    return out


async def check_wake_window(parent_id: str, now: Any) -> bool:
    repo = get_repo()
    profile = _profile(parent_id)
    today = clock.local_date(now)
    day = repo.get_day(parent_id, today)
    gate = deviation.no_wake_gate(
        profile["baseline"], today, now, WAKE_GRACE_MIN, woke=bool(day.get("wake_at") or day.get("im_okay_at"))
    )
    if not gate.tripped or not repo.claim_dedupe(parent_id, f"alert#no_wake#{today}"):
        return False
    alert = _new_alert(parent_id, kind="no_wake", gate=gate, judgment=None, tier=1, status="investigating")
    inv = _open_investigation(parent_id, alert, now, minutes=INVESTIGATION_WINDOW_MIN, reason="no_wake")
    hi = profile.get("language") == "hi-IN"
    body = (
        f"सुप्रभात {display(profile, 'hi-IN')}। आप आमतौर पर इस समय तक उठ जाती हैं — सब ठीक है?"
        if hi
        else f"Good morning {profile['name']}. You're usually up by now — is everything alright?"
    )
    await channel.post(parent_id, audience="parent", kind="investigation", body=body, related_id=f"investigation#{inv['id']}")
    log("investigation_opened", parent_id=parent_id, alert_id=alert["id"])
    return True


async def investigation_timeout(parent_id: str, inv: dict[str, Any]) -> dict[str, Any]:
    repo = get_repo()
    if not repo.close_investigation(parent_id, inv["id"], "no_response"):
        return {"skipped": "already_closed"}
    profile = _profile(parent_id)
    alert = repo.get_alert(parent_id, inv.get("alert_id", "")) or _new_alert(
        parent_id, kind="no_response", gate=None, judgment=None, tier=1, status="investigating"
    )
    after_fall = inv.get("reason") == "fall" or alert.get("kind") == "fall"
    gate = deviation.GateResult(
        True, 0.6, [*(alert.get("gate") or []), {"code": "no_response_after_check_in", "level": "strong"}]
    )
    judgment = await _judge_or_none(
        parent_name=profile["name"],
        baseline=profile["baseline"],
        gate=gate,
        no_response=True,
        after_fall=after_fall,
        recent_days=_recent_days(parent_id),
    )
    tier = decide(judgment, parent_name=profile["name"], no_response=True, after_fall=after_fall)
    fields: dict[str, Any] = {
        "judgment": judgment.model_dump() if judgment else None,
        "gate": gate.reasons,
        "tier": tier.tier,
    }
    if after_fall:
        fields["fall_answer"] = "no_answer"  # silence, which is what whoever goes to her must know
    alert = repo.update_alert(parent_id, alert, **fields)
    # She never answered, so she was never told who is coming; the nearest is still the right call.
    calling = nearby.nearest_family(parent_id) if after_fall else None
    return await _escalate(parent_id, alert, tier.severity, call_first=calling["id"] if calling else None)


# ---- helpers --------------------------------------------------------------------------------


async def _judge_or_none(**kwargs: Any) -> DeviationJudgment | None:
    """A model outage must never silence the family: policy then decides without a judgement."""
    try:
        return await judge.judge(**kwargs)
    except LLMError as exc:
        log("judge_unavailable", detail=exc.detail)
        return None


async def _escalate(parent_id: str, alert: dict[str, Any], severity: str, *, call_first: str | None = None) -> dict[str, Any]:
    try:
        esc = await escalation.start(parent_id, alert, severity, call_first=call_first)
    except NotConfigured as exc:
        log("escalation_not_configured", parent_id=parent_id, detail=exc.detail)
        return {"escalated": False, "alert_id": alert["id"], "tier": 2, "escalation_error": str(exc)}
    return {"escalated": True, "alert_id": alert["id"], "escalation_id": esc.get("id"), "tier": 2}


def _new_alert(
    parent_id: str,
    *,
    kind: str,
    gate: deviation.GateResult | None,
    judgment: DeviationJudgment | None,
    tier: int,
    status: str,
) -> dict[str, Any]:
    alert = {
        "id": new_id(),
        "created_at": clock.iso(clock.now()),
        "kind": kind,
        "status": status,
        "tier": tier,
        "gate": gate.reasons if gate else [],
        "gate_score": gate.score if gate else None,
        "judgment": judgment.model_dump() if judgment else None,
    }
    get_repo().put_alert(parent_id, alert)
    return alert


def _alert_for(
    parent_id: str,
    investigation: dict[str, Any] | None,
    *,
    kind: str,
    gate: deviation.GateResult,
    judgment: DeviationJudgment | None,
    tier: int,
) -> dict[str, Any]:
    repo = get_repo()
    if investigation and investigation.get("alert_id"):
        existing = repo.get_alert(parent_id, investigation["alert_id"])
        if existing:
            return repo.update_alert(
                parent_id,
                existing,
                gate=[*(existing.get("gate") or []), *gate.reasons],
                judgment=judgment.model_dump() if judgment else None,
                tier=tier,
                status="escalating" if tier >= 2 else "monitoring",
            )
    return _new_alert(
        parent_id, kind=kind, gate=gate, judgment=judgment, tier=tier, status="escalating" if tier >= 2 else "monitoring"
    )


def _resolve_alert(parent_id: str, alert_id: str | None, resolution: str) -> bool:
    if not alert_id:
        return False
    repo = get_repo()
    alert = repo.get_alert(parent_id, alert_id)
    if alert and alert.get("status") != "resolved":
        repo.update_alert(parent_id, alert, status="resolved", resolution=resolution)
        return True
    return False


def _recent_days(parent_id: str) -> list[dict[str, Any]]:
    return get_repo().list_days(parent_id, clock.days_ago(6), clock.days_ago(1))


def _profile(parent_id: str) -> dict[str, Any]:
    profile = get_repo().get_profile(parent_id)
    if not profile:
        raise NotConfigured("This parent has not been set up yet.", detail=f"no PROFILE for {parent_id}")
    return profile


def _parent_ids() -> list[str]:
    from config import PARENT_ID

    return [PARENT_ID]


# ---- read model -----------------------------------------------------------------------------


def snapshot(parent_id: str, *, viewer: str) -> dict[str, Any]:
    """The shared state the web app renders. Family viewers never get the transcript."""
    repo = get_repo()
    profile = _profile(parent_id)
    now = clock.now()
    today = clock.local_date(now)
    day = repo.get_day(parent_id, today)
    history = repo.list_days(parent_id, clock.days_ago(13), clock.days_ago(1))
    members = repo.list_members(parent_id)
    alert = repo.open_alert(parent_id) or next(iter(repo.list_alerts(parent_id, limit=1)), None)
    esc_id = repo.active_escalation_id(parent_id)
    esc = repo.get_escalation(parent_id, esc_id, consistent=False) if esc_id else None
    investigation = repo.open_investigation(parent_id)
    tier = 1
    narration = "Most days, Suraksha says nothing at all."
    escalation_state = "none"
    if investigation:
        escalation_state = "investigating"
        narration = f"I'm checking in with {profile['name']} myself first."
    if esc:
        tier = 2
        escalation_state = {
            "accepted": "en_route",
            "resolved": "resolved",
            "asking": "coordinating",
            "asking_parent": "awaiting_confirmation",
        }.get(esc.get("status", ""), "coordinating")
        narration = f"I'm asking {profile['name']}'s family to check in."
    gate_reasons = (alert or {}).get("gate") if alert and alert.get("status") != "resolved" else []
    responder = (esc or {}).get("responder")
    responder_name = next((m["name"] for m in members if m["id"] == responder), None)
    state: dict[str, Any] = {
        "parent_id": parent_id,
        "parent_name": profile["name"],
        "language": profile.get("language", "hi-IN"),
        "honesty": "Days before today are simulated history used to establish a baseline. Today is live.",
        "honesty_label": "simulated history",
        "history_simulated": True,
        "today_live": True,
        "baseline": profile["baseline"],
        "history": [
            {
                "day": i + 1,
                "date": d["date"],
                "wake_detected_at": clock.hhmm(clock.parse_iso(d["wake_at"])) if d.get("wake_at") else None,
                "checkin_at": clock.hhmm(clock.parse_iso(d["checkin_at"])) if d.get("checkin_at") else None,
                "deviation_score": d.get("score", 0),
                "notes": d.get("notes"),
                "simulated": bool(d.get("simulated")),
            }
            for i, d in enumerate(history)
        ],
        "family_roster": [
            {
                "id": m["id"],
                "name": m["name"],
                "relation": m.get("relation", ""),
                "role": m.get("role"),
                "availability": _availability(m["id"], esc),
            }
            for m in members
        ],
        "today": {
            "date": today,
            "wake_detected_at": clock.hhmm(clock.parse_iso(day["wake_at"])) if day.get("wake_at") else None,
            "im_okay_at": clock.hhmm(clock.parse_iso(day["im_okay_at"])) if day.get("im_okay_at") else None,
            "checkin_completed": bool(day.get("checkin_at")),
            "reminders_done": day.get("reminders_done", 0),
            "activity_log": [],
            "call_log": [],
            "deviation_score": (alert or {}).get("gate_score") or 0 if gate_reasons else 0,
            "deviation_reasons": [{"code": r["code"], "weight": 0, "level": r.get("level", "")} for r in gate_reasons or []],
            "simulated": False,
        },
        "escalation_state": escalation_state,
        "escalation_id": esc_id,
        "tier": tier,
        "tier_label": TIER_LABEL[tier],
        "tier_narration": narration,
        "mode": "coordination" if esc else ("investigation" if investigation else "companion"),
        "last_decision": {
            "responder": responder_name,
            "summary": _summary(esc, members, profile),
            "ack": (esc or {}).get("status"),
        }
        if esc
        else None,
        "open_alert": _alert_view(alert) if alert else None,
        "pending_rule": consent.pending_rule(parent_id) if viewer == "parent" else None,
        "transcript": [],
        "updated_at": clock.iso(now),
    }
    if viewer == "parent":
        state["transcript"] = [
            {
                # Turns written before the rename carry the old speaker name; she sees one voice.
                "speaker": "parent" if t["speaker"] == "parent" else SPEAKER,
                "text": t["text"],
                "agent": t.get("agent"),
                "at": t["at"],
                # Her tablet shows the conversation happening on her wrist as it happens, so the
                # two screens are one conversation rather than two.
                "on_watch": _on_watch(t),
            }
            for t in repo.recent_turns(parent_id, limit=20)
        ]
        state["watch_live"] = _watch_live(state["transcript"], now)
        state["medicines_due"] = [
            {"id": r["id"], "name": reminders.spoken_name(r), "time": r.get("time_hhmm")}
            for r in reminders.due_medicines_today(parent_id)
        ]
        pending_rx = prescriptions.latest_pending(parent_id)
        state["pending_prescription"] = prescriptions.view(pending_rx) if pending_rx else None
    return state


#: Turns that came from the wrist — by where they were recorded, or by which device claimed them.
WATCH_SOURCES = ("watch_voice", "fall_answer")
WATCH_AGENTS = ("checkin_script", "fall_script", "companion_wrist")

#: How long after the last wrist turn the tablet still says a conversation is happening there.
WATCH_LIVE_SEC = 90


def _on_watch(turn: dict[str, Any]) -> bool:
    if turn.get("source") in WATCH_SOURCES or turn.get("agent") in WATCH_AGENTS or turn.get("device") == "watch":
        return True
    # The fall question goes out as a message to her tablet too, but her wrist is where she heard it.
    return turn.get("agent") == "proactive:investigation" and turn.get("reason") == "fall"


def _watch_live(transcript: list[dict[str, Any]], now: Any) -> bool:
    last = transcript[-1] if transcript else None
    if not last or not last.get("on_watch"):
        return False
    try:
        return (now - clock.parse_iso(last["at"])).total_seconds() <= WATCH_LIVE_SEC
    except Exception:  # a turn with no readable timestamp is not a reason to claim she is talking
        return False


def _availability(member_id: str, esc: dict[str, Any] | None) -> str:
    if not esc:
        return "unknown"
    if esc.get("responder") == member_id:
        return "arrived" if esc.get("status") == "resolved" else "en_route"
    if esc.get("current_contact") == member_id:
        return "asked"
    for event in reversed(esc.get("timeline", [])):
        if event.get("member") == member_id and event.get("event") in ("decline", "timeout", "not_permitted"):
            return "unavailable" if event["event"] == "decline" else "no_answer"
    return "unknown"


def _summary(esc: dict[str, Any] | None, members: list[dict[str, Any]], profile: dict[str, Any]) -> str:
    if not esc:
        return ""
    names = {m["id"]: m["name"] for m in members}
    status = esc.get("status")
    if status == "accepted":
        return f"{names.get(esc.get('responder'), 'Family')} is on the way to {profile['name']}."
    if status == "resolved":
        return f"{names.get(esc.get('responder'), 'Family')} is with {profile['name']} now."
    if status == "asking":
        return f"Suraksha is asking {names.get(esc.get('current_contact'), 'family')} to check on {profile['name']}."
    if status == "asking_parent":
        return f"No child could go; Suraksha is asking {profile['name']} about a neighbour."
    return f"Suraksha is coordinating family for {profile['name']}."


def _alert_view(alert: dict[str, Any]) -> dict[str, Any]:
    return {k: alert.get(k) for k in ("id", "created_at", "kind", "status", "tier", "judgment", "escalation_id")}

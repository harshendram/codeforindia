"""Suraksha HTTP API (FastAPI). Runs under uvicorn locally and on Lambda via the Lambda Web Adapter."""

from __future__ import annotations

import base64
import sys
from pathlib import Path
from typing import Any, Literal
from urllib.parse import parse_qsl
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi import Depends, FastAPI, Header, Request  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from fastapi.responses import JSONResponse, Response  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

import impact  # noqa: E402
from agents import family_qa, guard_call, handoff, orchestrator  # noqa: E402
from agents.schemas import HealthProbe  # noqa: E402
from auth import Identity, current_identity, require_family, require_parent, verify_device_key  # noqa: E402
from config import (  # noqa: E402
    CORS_ORIGINS,
    DEV_TOOLS,
    FAMILY_ASK_DAILY_LIMIT,
    HOST,
    PARENT_ID,
    PORT,
    PUBLIC_API_URL,
    STT_PROVIDER,
)
from core import clock, nearby  # noqa: E402
from core.errors import Conflict, Forbidden, LLMError, NotFound, SurakshaError  # noqa: E402
from core.ids import safe_entity_id  # noqa: E402
from core.log import log  # noqa: E402
from documents import prescriptions  # noqa: E402
from escalation import service as escalation  # noqa: E402
from escalation import tokens  # noqa: E402
from llm.bedrock import providers, structured  # noqa: E402
from memory import store as memory  # noqa: E402
from notify import inbound, outreach, push  # noqa: E402
from policy import consent  # noqa: E402
from proactive import channel, reminders  # noqa: E402
from store.repo import get_repo  # noqa: E402
from voice import language as lang  # noqa: E402
from voice import stt  # noqa: E402
from voice import tts as speech  # noqa: E402

app = FastAPI(title="Suraksha", version="3.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["authorization", "content-type", "x-dev-member", "x-suraksha-device-key"],
)

GENTLE_NOT_HEARD = {
    "hi-IN": "माफ़ कीजिए, सुनाई नहीं दिया। फिर से बोलिए।",
    "en-IN": "Sorry, I didn't catch that. Please say it again.",
}

GENTLE_ERROR = {
    "hi-IN": "माफ़ कीजिए, मुझे अभी थोड़ी दिक्कत हो रही है। कृपया थोड़ी देर में फिर कोशिश करें।",
    "en-IN": "Sorry, I'm having a little trouble right now. Please try again in a moment.",
}

#: Watch messages that expect her to answer out loud.
WATCH_LISTEN_KINDS = frozenset({"medicine_check", "prescription", "investigation", "neighbour_question", "evening", "morning"})


@app.exception_handler(SurakshaError)
async def suraksha_error_handler(request: Request, exc: SurakshaError) -> JSONResponse:
    log("request_error", path=request.url.path, code=exc.code, detail=exc.detail)
    body: dict[str, Any] = {"error": exc.code, "message": str(exc)}
    if isinstance(exc, LLMError):
        body["say"] = GENTLE_ERROR["hi-IN"]
        body["say_en"] = GENTLE_ERROR["en-IN"]
    return JSONResponse(status_code=exc.status, content=body)


# ---- models -----------------------------------------------------------------------------------


class WatchVoiceIn(BaseModel):
    """A spoken turn from the watch. Empty audio opens the check-in (Suraksha speaks first)."""

    audio_base64: str = Field(default="", max_length=800_000)
    mime_type: str = "audio/wav"
    #: Which of her answers this is (1 = her first). 0 opens the check-in, before she has spoken.
    turn: int = Field(default=0, ge=0, le=20)
    #: The proactive message she is answering (a reminder, a medicine check), if any.
    reply_to: str | None = Field(default=None, max_length=40)


class WatchIn(BaseModel):
    kind: Literal["wake", "first_movement", "activity", "im_okay", "fall"] = "activity"
    steps: int | None = Field(default=None, ge=0)
    heart_rate: int | None = Field(default=None, ge=20, le=250)


class ParentTextIn(BaseModel):
    text: str = Field(default="", max_length=600)
    reply_to: str | None = Field(default=None, max_length=40)


class AudioIn(BaseModel):
    audio_base64: str = Field(max_length=800_000)
    mime_type: str = "audio/wav"
    reply_to: str | None = Field(default=None, max_length=40)


class TtsIn(BaseModel):
    text: str = Field(min_length=1, max_length=600)
    language: Literal["hi-IN", "en-IN"] = "hi-IN"


class EscalationReplyIn(BaseModel):
    decision: Literal["accept", "decline", "arrived"]


class TokenReplyIn(BaseModel):
    reply_token: str
    decision: Literal["accept", "decline"]


class NeighbourReplyIn(BaseModel):
    decision: Literal["confirm", "deny"]


class AskIn(BaseModel):
    question: str = Field(min_length=2, max_length=500)


class NoteIn(BaseModel):
    text: str = Field(min_length=1, max_length=280)


class PushSubIn(BaseModel):
    subscription: dict[str, Any]


class ConfirmIn(BaseModel):
    yes: bool


class PrescriptionIn(BaseModel):
    """A photo or PDF of a prescription. API Gateway caps a request at 10 MB, about 7 MB of file."""

    file_base64: str = Field(min_length=16, max_length=10_000_000)
    mime_type: Literal["image/jpeg", "image/png", "image/tiff", "application/pdf"]


class PrescriptionDecisionIn(BaseModel):
    yes: bool
    #: Indexes of the medicines to keep; omitted keeps them all.
    keep: list[int] | None = Field(default=None, max_length=20)


class LocationIn(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    accuracy_m: float | None = Field(default=None, ge=0, le=100_000)


# ---- health -----------------------------------------------------------------------------------


@app.get("/health")
def health() -> dict[str, Any]:
    return {"ok": True, "service": "suraksha"}


@app.get("/health/deep")
async def health_deep() -> dict[str, Any]:
    probe = await structured(
        "health_probe", "You are a health check.", "Return ok=true and word='ready'.", HealthProbe, max_turns=2
    )
    return {
        "ok": probe.ok,
        "llm_chain": [provider.name for provider in providers()],
        "stt": STT_PROVIDER,
        "outreach": {"mode": outreach.mode(), **{channel: outreach.provider_for(channel) for channel in outreach.CHANNELS}},
        "time": clock.iso(clock.now()),
    }


# ---- shared state -----------------------------------------------------------------------------


@app.get("/suraksha/state")
def get_state(identity: Identity = Depends(current_identity)) -> dict[str, Any]:
    return orchestrator.snapshot(identity.parent_id, viewer="parent" if identity.is_parent else identity.member_id)


@app.get("/suraksha/proactive/pending")
def pending_messages(identity: Identity = Depends(current_identity)) -> dict[str, Any]:
    return {"messages": channel.claim(identity.parent_id, identity.audience)}


@app.post("/suraksha/proactive/{msg_id}/ack")
def ack_message(msg_id: str, identity: Identity = Depends(current_identity)) -> dict[str, Any]:
    msg = get_repo().get_message(identity.parent_id, msg_id)
    if not msg or msg.get("audience") != identity.audience:
        raise Forbidden("Not your message.")
    channel.acknowledge(identity.parent_id, msg_id)
    data = msg.get("data") or {}
    if msg.get("kind") in ("reminder", "medicine_check") and data.get("reminder_id"):
        reminders.mark_done(identity.parent_id, str(data.get("adherence_id") or data["reminder_id"]))
    return {"ok": True}


@app.get("/suraksha/impact")
def impact_view(identity: Identity = Depends(current_identity)) -> dict[str, Any]:
    """Counts from real records over the last 30 days. Family see health numbers only if she allows."""
    if identity.is_parent:
        return impact.compute(identity.parent_id)
    require_family(identity)
    if not _allowed_silently(identity.parent_id, identity, "view_dashboard", "routine"):
        raise Forbidden("Amma hasn't shared her dashboard with you.")
    health_ok = _allowed_silently(identity.parent_id, identity, "read_day_log", "health")
    return impact.compute(identity.parent_id, include_health=health_ok)


# ---- push -------------------------------------------------------------------------------------


@app.get("/suraksha/push/vapid-public-key")
def vapid_key() -> dict[str, Any]:
    return {"key": push.vapid_public_key()}


@app.post("/suraksha/push/subscribe")
def push_subscribe(body: PushSubIn, identity: Identity = Depends(current_identity)) -> dict[str, Any]:
    return {"ok": True, "id": push.subscribe(identity.parent_id, identity.audience, body.subscription)}


@app.delete("/suraksha/push/subscribe")
def push_unsubscribe(body: PushSubIn, identity: Identity = Depends(current_identity)) -> dict[str, Any]:
    push.unsubscribe(identity.parent_id, identity.audience, str(body.subscription.get("endpoint") or ""))
    return {"ok": True}


# ---- parent -----------------------------------------------------------------------------------


@app.post("/suraksha/parent/text")
async def parent_text(body: ParentTextIn, identity: Identity = Depends(current_identity)) -> dict[str, Any]:
    require_parent(identity)
    result = await orchestrator.on_parent_turn(identity.parent_id, body.text.strip(), source="text", reply_to=body.reply_to)
    return {**result, "state": orchestrator.snapshot(identity.parent_id, viewer="parent")}


@app.post("/suraksha/parent/audio")
async def parent_audio(body: AudioIn, identity: Identity = Depends(current_identity)) -> dict[str, Any]:
    require_parent(identity)
    profile = get_repo().get_profile(identity.parent_id) or {}
    transcript = await stt.transcribe(_decode(body.audio_base64), profile.get("language", "hi-IN"))
    if not transcript.text:
        return {
            "stt_empty": True,
            "transcript_in": "",
            "say": None,
            "state": orchestrator.snapshot(identity.parent_id, viewer="parent"),
        }
    result = await orchestrator.on_parent_turn(
        identity.parent_id,
        transcript.text,
        source="voice",
        language=transcript.language,
        duration_sec=transcript.duration_sec,
        reply_to=body.reply_to,
    )
    return {
        **result,
        "stt_empty": False,
        "transcript_in": transcript.text,
        "state": orchestrator.snapshot(identity.parent_id, viewer="parent"),
    }


@app.post("/suraksha/companion/start")
async def companion_start(identity: Identity = Depends(current_identity)) -> dict[str, Any]:
    require_parent(identity)
    result = await orchestrator.on_parent_turn(identity.parent_id, "", source="open")
    return {**result, "state": orchestrator.snapshot(identity.parent_id, viewer="parent")}


@app.post("/suraksha/tts")
async def tts(body: TtsIn, identity: Identity = Depends(current_identity)) -> dict[str, Any]:
    require_parent(identity)
    return await speech.synthesize(body.text, body.language)


@app.post("/suraksha/im-okay")
async def im_okay(identity: Identity = Depends(current_identity)) -> dict[str, Any]:
    require_parent(identity)
    result = await orchestrator.on_im_okay(identity.parent_id, source="tablet")
    return {**result, "state": orchestrator.snapshot(identity.parent_id, viewer="parent")}


@app.get("/suraksha/parent/reminders")
def parent_reminders(identity: Identity = Depends(current_identity)) -> dict[str, Any]:
    require_parent(identity)
    pid = identity.parent_id
    return {
        "reminders": [reminders.describe(r) for r in reminders.active(pid)],
        "medicines_due": [reminders.describe(r) for r in reminders.due_medicines_today(pid)],
    }


@app.post("/suraksha/parent/reminders/{reminder_id}/taken")
def reminder_taken(reminder_id: str, identity: Identity = Depends(current_identity)) -> dict[str, Any]:
    require_parent(identity)
    if not get_repo().get_reminder(identity.parent_id, reminder_id):
        raise NotFound("That reminder no longer exists.")
    reminders.mark_taken(identity.parent_id, reminder_id, source="tablet_button")
    return {"ok": True}


@app.delete("/suraksha/parent/reminders/{reminder_id}")
def reminder_cancel(reminder_id: str, identity: Identity = Depends(current_identity)) -> dict[str, Any]:
    require_parent(identity)
    reminder = get_repo().get_reminder(identity.parent_id, reminder_id)
    if not reminder or reminder.get("status") != "active":
        raise NotFound("That reminder is not active.")
    reminders.cancel(identity.parent_id, reminder_id)
    return {"ok": True}


@app.post("/suraksha/parent/prescriptions/{prescription_id}/confirm")
def prescription_confirm(
    prescription_id: str, body: PrescriptionDecisionIn, identity: Identity = Depends(current_identity)
) -> dict[str, Any]:
    """Her answer to the medicines Suraksha read: yes creates the reminders, no creates nothing."""
    require_parent(identity)
    return prescriptions.view(prescriptions.confirm(identity.parent_id, prescription_id, body.yes, body.keep))


@app.get("/suraksha/parent/memories")
def parent_memories(identity: Identity = Depends(current_identity)) -> dict[str, Any]:
    """Everything Suraksha remembers about her, so she can see it and delete any of it."""
    require_parent(identity)
    keys = ("id", "text", "category", "importance", "event_date", "created_at", "source")
    return {"memories": [{k: m.get(k) for k in keys} for m in memory.listing(identity.parent_id)]}


@app.delete("/suraksha/parent/memories/{memory_id}")
def parent_forget(memory_id: str, identity: Identity = Depends(current_identity)) -> dict[str, Any]:
    require_parent(identity)
    existing = get_repo().get_memory(identity.parent_id, memory_id)
    if not existing or existing.get("status") != "active":
        raise NotFound("Suraksha doesn't remember that.")
    memory.forget(identity.parent_id, memory_id)
    return {"ok": True}


@app.get("/suraksha/parent/audit")
def parent_audit(identity: Identity = Depends(current_identity)) -> dict[str, Any]:
    require_parent(identity)
    repo = get_repo()
    names = {m["id"]: m["name"] for m in repo.list_members(identity.parent_id)}
    rows = repo.list_audit(identity.parent_id, limit=100)
    keys = ("id", "at", "decision", "action", "topic", "reason", "policy_ids", "requested_by", "summary", "outcome")
    return {
        "entries": [
            {
                **{k: r.get(k) for k in keys},
                "who": names.get(r.get("principal_id"), r.get("principal_id")),
                "who_type": r.get("principal_type"),
            }
            for r in rows
            if r.get("principal_type") != "Parent"
        ]
    }


@app.get("/suraksha/parent/consent")
def parent_consent(identity: Identity = Depends(current_identity)) -> dict[str, Any]:
    require_parent(identity)
    repo = get_repo()
    return {
        "base": consent.base_rules(),
        "rules": repo.list_consents(identity.parent_id, statuses=("active", "pending_confirm")),
    }


@app.post("/suraksha/parent/consent/{rule_id}/confirm")
def confirm_consent(rule_id: str, body: ConfirmIn, identity: Identity = Depends(current_identity)) -> dict[str, Any]:
    require_parent(identity)
    rule = consent.confirm_rule(identity.parent_id, rule_id, body.yes)
    if not rule:
        raise Conflict("That rule is no longer waiting for confirmation.")
    return {"rule": {k: v for k, v in rule.items() if k != "cedar"}}


@app.delete("/suraksha/parent/consent/{rule_id}")
def revoke_consent(rule_id: str, identity: Identity = Depends(current_identity)) -> dict[str, Any]:
    require_parent(identity)
    if not consent.revoke_rule(identity.parent_id, rule_id):
        raise Conflict("That rule is not active.")
    return {"ok": True}


@app.post("/suraksha/escalations/{esc_id}/neighbour")
async def neighbour_reply(esc_id: str, body: NeighbourReplyIn, identity: Identity = Depends(current_identity)) -> dict[str, Any]:
    require_parent(identity)
    await escalation.reply(identity.parent_id, esc_id, responder="parent", decision=body.decision)
    return escalation.view(identity.parent_id, esc_id)


# ---- family -----------------------------------------------------------------------------------


@app.get("/suraksha/dashboard")
def dashboard(identity: Identity = Depends(current_identity)) -> dict[str, Any]:
    require_family(identity)
    repo = get_repo()
    pid = identity.parent_id
    decision = consent.authorize(
        pid,
        principal=(_principal_kind(identity), identity.member_id),
        action="view_dashboard",
        topic="routine",
        requested_by=f"Family::{identity.member_id}",
        summary="Opened the family dashboard",
        audit_dedupe_key=f"dashboard#{identity.member_id}#{clock.now().strftime('%Y-%m-%dT%H')}",
    )
    if not decision.allowed:
        raise Forbidden("Amma hasn't shared her dashboard with you.")
    health_ok = _allowed_silently(pid, identity, "read_day_log", "health")
    mood_ok = _allowed_silently(pid, identity, "read_day_log", "mood")
    days = repo.list_days(pid, clock.days_ago(13), clock.local_date())
    return {
        "days": [
            {
                "date": d["date"],
                "wake_at": d.get("wake_at"),
                "checkin_at": d.get("checkin_at"),
                "reminders_done": d.get("reminders_done", 0),
                "simulated": bool(d.get("simulated")),
                "mood": d.get("mood") if mood_ok else None,
                "unwell_reported": d.get("unwell_reported") if health_ok else None,
            }
            for d in days
        ],
        "alerts": [orchestrator._alert_view(a) for a in repo.list_alerts(pid, limit=10)],
        "escalations": [escalation.view(pid, e["id"]) for e in repo.list_escalations(pid, limit=3)],
        "shared": {"health": health_ok, "mood": mood_ok},
    }


@app.get("/suraksha/alerts/{alert_id}")
def alert_detail(alert_id: str, identity: Identity = Depends(current_identity)) -> dict[str, Any]:
    require_family(identity)
    repo = get_repo()
    pid = identity.parent_id
    alert = repo.get_alert(pid, alert_id)
    if not alert:
        raise Forbidden("Alert not found.")
    profile = repo.get_profile(pid) or {}
    esc = repo.get_escalation(pid, alert["escalation_id"], consistent=False) if alert.get("escalation_id") else None
    audit = [
        {k: r.get(k) for k in ("at", "principal_id", "action", "topic", "decision", "reason")}
        for r in repo.list_audit(pid, limit=100)
        if r["at"] >= alert["created_at"] and r.get("requested_by") in ("Suraksha::coordinator",)
    ]
    words_ok = _allowed_silently(pid, identity, "read_conversation", "conversation")
    return {
        "alert": alert,
        "baseline": profile.get("baseline"),
        "escalation": {k: v for k, v in (esc or {}).items() if k != "task_token"} or None,
        "consent_decisions": list(reversed(audit)),
        "parent_words": None if not words_ok else [],
        "parent_words_note": None if words_ok else f"{profile.get('name', 'Amma')} keeps her conversations private.",
    }


@app.post("/suraksha/family/ask")
async def family_ask(body: AskIn, identity: Identity = Depends(current_identity)) -> dict[str, Any]:
    require_family(identity)
    repo = get_repo()
    count = repo.increment_day(identity.parent_id, clock.local_date(), f"asks_{identity.member_id}", limit=FAMILY_ASK_DAILY_LIMIT)
    if count < 0:
        raise Conflict("You've reached today's question limit.")
    member = repo.get_member(identity.parent_id, identity.member_id)
    if not member:
        raise Forbidden("Unknown family member.")
    result, guard = await family_qa.answer(identity.parent_id, member, body.question)
    return {**result.model_dump(), "denied_tools": guard.denied_tools}


@app.post("/suraksha/family/note")
async def family_note(body: NoteIn, identity: Identity = Depends(current_identity)) -> dict[str, Any]:
    require_family(identity)
    repo = get_repo()
    member = repo.get_member(identity.parent_id, identity.member_id) or {"name": identity.member_id}
    decision = consent.authorize(
        identity.parent_id,
        principal=("Family", identity.member_id),
        action="send_note",
        topic="self",
        requested_by=f"Family::{identity.member_id}",
        summary=f"Note to parent: {body.text[:80]}",
    )
    if not decision.allowed:
        raise Forbidden("Notes aren't enabled for you.")
    msg = await channel.post(
        identity.parent_id,
        audience="parent",
        kind="family_note",
        title=f"A note from {member['name']}",
        body=body.text,
        related_id=f"note#{identity.member_id}#{clock.iso(clock.now())}",
        data={"from": identity.member_id, "from_name": member["name"]},
    )
    return {"ok": True, "id": msg["id"]}


@app.post("/suraksha/prescriptions")
async def prescription_submit(body: PrescriptionIn, identity: Identity = Depends(current_identity)) -> dict[str, Any]:
    """Read a prescription (Textract + Comprehend Medical) and propose medicine reminders.

    She can send it herself, or a child can send it for her; either way nothing is scheduled until
    she says yes.
    """
    repo = get_repo()
    pid = identity.parent_id
    if identity.is_parent:
        submitted_by, name = "parent", (repo.get_profile(pid) or {}).get("name", "Amma")
    else:
        require_family(identity)
        member = repo.get_member(pid, identity.member_id) or {"name": identity.member_id}
        decision = consent.authorize(
            pid,
            principal=(_principal_kind(identity), identity.member_id),
            action="send_note",
            topic="self",
            requested_by=f"Family::{identity.member_id}",
            summary="Sent a prescription for her to confirm",
        )
        if not decision.allowed:
            raise Forbidden("Only her children can send her a prescription.")
        submitted_by, name = identity.member_id, member["name"]
    data = _decode(body.file_base64, "That file could not be read.")
    rx = await prescriptions.submit(pid, data, body.mime_type, submitted_by=submitted_by, submitted_by_name=name)
    return prescriptions.view(rx)


@app.get("/suraksha/prescriptions/{prescription_id}")
async def prescription_status(prescription_id: str, identity: Identity = Depends(current_identity)) -> dict[str, Any]:
    """Poll a prescription that is still being read; finishes the read if Textract is done."""
    repo = get_repo()
    rx = repo.get_prescription(identity.parent_id, prescription_id)
    if not rx:
        raise NotFound("That prescription no longer exists.")
    if not identity.is_parent and rx.get("submitted_by") != identity.member_id:
        raise Forbidden("Not your upload.")
    if rx.get("status") == "processing" and await prescriptions.refresh(identity.parent_id, rx):
        rx = repo.get_prescription(identity.parent_id, prescription_id) or rx
    return prescriptions.view(rx)


@app.post("/suraksha/family/location")
def family_location(body: LocationIn, identity: Identity = Depends(current_identity)) -> dict[str, Any]:
    """A child opts in to sharing where they are, so a fall rings whoever is actually nearest.
    Only their distance from her home is stored."""
    require_family(identity)
    member = get_repo().get_member(identity.parent_id, identity.member_id) or {}
    if member.get("role") != "child":
        raise Forbidden("Only her children share their location with Suraksha.")
    try:
        location = nearby.report_location(identity.parent_id, identity.member_id, body.lat, body.lng, body.accuracy_m)
    except ValueError as exc:
        raise Conflict(str(exc)) from exc
    return {"ok": True, "distance_km": location["distance_km"], "updated_at": location["updated_at"]}


@app.get("/suraksha/escalations/{esc_id}")
def get_escalation(esc_id: str, identity: Identity = Depends(current_identity)) -> dict[str, Any]:
    return escalation.view(identity.parent_id, esc_id)


@app.get("/suraksha/guard/call")
async def guard_call_state(speak: bool = False, x_suraksha_device_key: str | None = Header(default=None)) -> dict[str, Any]:
    """The guard handset polls this. It rings only while Suraksha is actually asking a guard.

    `speak=true` is the pick-up: it costs a speech synthesis, so the poll never asks for it.
    """
    verify_device_key(x_suraksha_device_key)
    return await guard_call.ringing(PARENT_ID, speak=speak)


@app.get("/suraksha/escalations/{esc_id}/handoff")
async def escalation_handoff(esc_id: str, identity: Identity = Depends(current_identity)) -> dict[str, Any]:
    """What the person on their way to her needs, filtered by what Amma allows them to know."""
    require_family(identity)
    return await handoff.note(identity.parent_id, esc_id, viewer_id=identity.member_id)


@app.post("/suraksha/escalations/{esc_id}/reply")
async def escalation_reply(
    esc_id: str, body: EscalationReplyIn, identity: Identity = Depends(current_identity)
) -> dict[str, Any]:
    require_family(identity)
    esc = await escalation.reply(identity.parent_id, esc_id, responder=identity.member_id, decision=body.decision)
    return {k: v for k, v in esc.items() if k != "task_token"}


@app.post("/suraksha/escalations/reply")
async def escalation_token_reply(body: TokenReplyIn) -> dict[str, Any]:
    """Called from the service worker's notification action (no JWT available there)."""
    claims = tokens.verify(body.reply_token)
    esc = await escalation.reply(
        claims["parent_id"],
        claims["esc_id"],
        responder=claims["contact"],
        decision=body.decision,
        token_version=claims["token_version"],
    )
    return {"ok": True, "status": esc.get("status")}


# ---- watch ------------------------------------------------------------------------------------


@app.post("/suraksha/watch")
async def watch(body: WatchIn, x_suraksha_device_key: str | None = Header(default=None)) -> dict[str, Any]:
    verify_device_key(x_suraksha_device_key)
    result = await orchestrator.on_watch(PARENT_ID, body.kind, steps=body.steps, heart_rate=body.heart_rate)
    # When Suraksha has something to say (a possible fall), the watch speaks it on her wrist.
    return await _with_speech(result)


@app.get("/suraksha/watch/pending")
async def watch_pending(x_suraksha_device_key: str | None = Header(default=None)) -> dict[str, Any]:
    """What Suraksha wants to say on her wrist: reminders, medicine checks, check-ins, notes.

    Each comes with its audio and whether to listen for her answer, which the watch then sends
    back to /suraksha/watch/voice with `reply_to`.
    """
    verify_device_key(x_suraksha_device_key)
    profile = get_repo().get_profile(PARENT_ID) or {}
    out = []
    for msg in channel.claim(PARENT_ID, channel.PARENT_WATCH):
        data = msg.get("data") or {}
        listens = msg["kind"] in WATCH_LISTEN_KINDS or (msg["kind"] == "reminder" and data.get("category") == "medicine")
        item = {
            "msg_id": msg["id"],
            "kind": msg["kind"],
            "say": msg["body"],
            "language": lang.for_tts(profile.get("language", "hi-IN"), msg["body"]),
            "listen": listens,
        }
        out.append(await _with_speech(item))
    return {"messages": out}


@app.post("/suraksha/watch/voice")
async def watch_voice(body: WatchVoiceIn, x_suraksha_device_key: str | None = Header(default=None)) -> dict[str, Any]:
    """A turn held on the watch: she speaks, Suraksha answers aloud, through the same agent as the tablet."""
    verify_device_key(x_suraksha_device_key)
    profile = get_repo().get_profile(PARENT_ID) or {}
    language = profile.get("language", "hi-IN")
    text, duration = "", None
    if body.audio_base64:
        transcript = await stt.transcribe(_decode(body.audio_base64), language)
        text, duration, language = transcript.text, transcript.duration_sec, transcript.language
        if not text:
            return await _with_speech(
                {
                    "stt_empty": True,
                    "say": GENTLE_NOT_HEARD.get(language, GENTLE_NOT_HEARD["hi-IN"]),
                    "language": language,
                    # A silent clip still used a turn; a quiet room must not keep the mic reopening.
                    "listen": body.turn < orchestrator.MAX_WRIST_TURNS,
                }
            )
    result = await orchestrator.on_parent_turn(
        PARENT_ID,
        text,
        source="watch_voice",
        language=language if text else None,
        duration_sec=duration,
        turn=body.turn,
        reply_to=body.reply_to,
    )
    # `listen` comes from the orchestrator: it holds the turn ceiling, so the watch stops when
    # Suraksha has finished rather than whenever its own counter happens to run out.
    return await _with_speech({**result, "transcript_in": text})


async def _with_speech(result: dict[str, Any]) -> dict[str, Any]:
    """Attach the voice clip so the watch can play Suraksha's words without a second round trip."""
    say = result.get("say")
    if not say:
        return result
    try:
        result["tts"] = await speech.synthesize(say, result.get("language") or "hi-IN")
    except Exception as exc:  # the words are still returned; the watch shows them silently
        log("watch_tts_failed", error=repr(exc))
    return result


# ---- Twilio webhooks (public; every request is signature-checked) -----------------------------


@app.post("/suraksha/twilio/voice/ack")
async def twilio_voice_ack(request: Request, t: str = "") -> Response:
    """ "Press 1 if you can go now" on an escalation call. Resolves the same token as the app."""
    params = await _twilio_form(request)
    if params.get("Digits") != "1":
        return _twiml_say("ठीक है। Suraksha किसी और से पूछेगी।")
    claims = tokens.verify(t)
    try:
        await escalation.reply(
            claims["parent_id"],
            claims["esc_id"],
            responder=claims["contact"],
            decision="accept",
            token_version=claims["token_version"],
        )
    except (Conflict, NotFound):
        return _twiml_say("धन्यवाद। कोई और पहले से जा रहा है।")
    return _twiml_say("धन्यवाद। उन्हें बता दिया जाएगा कि आप आ रहे हैं।")


@app.post("/suraksha/twilio/inbound")
async def twilio_inbound(request: Request) -> Response:
    """A WhatsApp or SMS reply from a family member: YES answers an ask, anything else is a note."""
    params = await _twilio_form(request)
    reply = await inbound.handle(PARENT_ID, params.get("From", ""), params.get("Body", ""))
    if not reply:
        return Response("<Response/>", media_type="application/xml")
    return Response(f"<Response><Message>{escape(reply)}</Message></Response>", media_type="application/xml")


@app.post("/suraksha/twilio/status")
async def twilio_status(request: Request, p: str = "") -> Response:
    """Delivery receipts, so the audit shows whether a message actually arrived."""
    params = await _twilio_form(request)
    sid = params.get("MessageSid") or params.get("CallSid") or ""
    status = params.get("MessageStatus") or params.get("CallStatus") or ""
    try:
        parent_id = safe_entity_id(p)
    except ValueError:
        return Response(status_code=204)
    if sid and status:
        get_repo().update_outreach_by_provider_id(
            parent_id, sid, delivery_status=status, delivery_at=clock.iso(clock.now()), error_code=params.get("ErrorCode")
        )
    return Response(status_code=204)


async def _twilio_form(request: Request) -> dict[str, str]:
    """The POSTed form, after checking Twilio signed it for exactly this public URL."""
    params = dict(parse_qsl((await request.body()).decode("utf-8"), keep_blank_values=True))
    base = PUBLIC_API_URL or str(request.base_url).rstrip("/")
    query = f"?{request.url.query}" if request.url.query else ""
    if not outreach.verify_signature(f"{base}{request.url.path}{query}", params, request.headers.get("x-twilio-signature")):
        raise Forbidden("This request was not signed by Twilio.")
    return params


def _twiml_say(text: str) -> Response:
    voice = escape(outreach.TWILIO_VOICE)
    return Response(
        f'<Response><Say voice="{voice}" language="hi-IN">{escape(text)}</Say></Response>', media_type="application/xml"
    )


# ---- dev only ---------------------------------------------------------------------------------

if DEV_TOOLS:

    @app.post("/suraksha/dev/sweep")
    async def dev_sweep() -> dict[str, Any]:
        return await orchestrator.sweep()


# ---- helpers ----------------------------------------------------------------------------------


def _decode(data_base64: str, message: str = "That recording could not be read.") -> bytes:
    try:
        return base64.b64decode(data_base64, validate=True)
    except ValueError as exc:
        raise Forbidden(message, detail=repr(exc)) from exc


def _principal_kind(identity: Identity) -> str:
    member = get_repo().get_member(identity.parent_id, identity.member_id) or {}
    return "Neighbour" if member.get("role") == "neighbour" else "Family"


def _allowed_silently(parent_id: str, identity: Identity, action: str, topic: str) -> bool:
    return consent.authorize(
        parent_id,
        principal=(_principal_kind(identity), identity.member_id),
        action=action,
        topic=topic,
        requested_by=f"Family::{identity.member_id}",
        audit=False,
    ).allowed


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app:app", host=HOST, port=PORT, reload=True)

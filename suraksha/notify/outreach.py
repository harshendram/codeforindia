"""Reaching family outside the app: WhatsApp, SMS and phone calls.

Most Indian families live on WhatsApp, and a ringing phone is answered in a way a notification is
not. This module is the only place Suraksha talks to a phone network. Each channel has a provider:

    WhatsApp  Twilio
    SMS       Twilio, or Amazon SNS            (SURAKSHA_SMS_PROVIDER=sns)
    Voice     Twilio, or Amazon Connect        (SURAKSHA_VOICE_PROVIDER=connect)

Modes (`SURAKSHA_OUTREACH_MODE`):

    auto     live when at least one channel's provider is configured, dry run otherwise (default)
    live     always send through configured channels; unconfigured ones are recorded as skipped
    dry_run  build every request exactly as it would be sent and record it, but do not send it

A dry run is not a mock: the same code builds the same Twilio form, TwiML, SNS publish or Connect
contact request, and only the network call is skipped. Every attempt, real or simulated, is written
to DynamoDB (`OUTREACH#…`) so the audit trail and the impact numbers can tell them apart, and every
failure is mirrored to the SNS operations topic.

Who may be contacted, and about what, is decided by the caller through Cedar before it gets here.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import hmac
import re
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass
from typing import Any, Literal
from urllib.parse import quote
from xml.sax.saxutils import escape

import httpx

from config import OUTREACH_MODE, PUBLIC_API_URL, SMS_PROVIDER, TWILIO_VOICE, VOICE_PROVIDER
from core import clock
from core.ids import new_id
from core.log import log, metric
from core.secrets import secret
from notify import aws_channels
from store.repo import get_repo

Channel = Literal["whatsapp", "sms", "voice"]
Status = Literal["sent", "queued", "simulated", "failed", "skipped"]
CHANNELS: tuple[Channel, ...] = ("whatsapp", "sms", "voice")

API_BASE = "https://api.twilio.com/2010-04-01"
TIMEOUT_S = 10.0
#: Statuses that mean the message is on its way (or would be, in a dry run).
DELIVERED: frozenset[str] = frozenset({"sent", "queued", "simulated"})
#: Twilio voices are Amazon Polly voices; Kajal reads both Hindi and Indian English.
CALL_LANGUAGES = {"hi-IN": "hi-IN", "en-IN": "en-IN"}

_E164 = re.compile(r"^\+[1-9]\d{7,14}$")


@dataclass(frozen=True)
class OutreachResult:
    channel: Channel
    status: Status
    to: str = ""
    provider_id: str | None = None
    error: str | None = None
    provider: str = ""

    @property
    def delivered(self) -> bool:
        return self.status in DELIVERED

    def as_dict(self) -> dict[str, Any]:
        return {**asdict(self), "delivered": self.delivered}


class TwilioError(Exception):
    """Twilio refused or could not be reached. The message is safe to log (no credentials)."""


# ---- configuration --------------------------------------------------------------------------


def _credentials() -> tuple[str, str]:
    return secret("TWILIO_ACCOUNT_SID"), secret("TWILIO_AUTH_TOKEN")


def configured() -> bool:
    """Twilio credentials are present."""
    sid, token = _credentials()
    return bool(sid and token)


def provider_for(channel: Channel) -> str:
    if channel == "sms" and SMS_PROVIDER == "sns":
        return "sns"
    if channel == "voice" and VOICE_PROVIDER == "connect":
        return "connect"
    return "twilio"


def ready(channel: Channel) -> bool:
    """Whether this channel can really send right now."""
    provider = provider_for(channel)
    if provider == "sns":
        return aws_channels.sns_ready()
    if provider == "connect":
        return aws_channels.connect_ready()
    return configured() and bool(sender(channel))


def mode() -> Literal["live", "dry_run"]:
    if OUTREACH_MODE == "dry_run":
        return "dry_run"
    if OUTREACH_MODE == "live":
        return "live"
    return "live" if any(ready(channel) for channel in CHANNELS) else "dry_run"


def sender(channel: Channel) -> str:
    """The Twilio From number for a channel. SMS and voice share a number unless SMS has its own."""
    if channel == "whatsapp":
        return secret("TWILIO_WHATSAPP_FROM")
    if channel == "sms":
        return secret("TWILIO_SMS_FROM") or secret("TWILIO_VOICE_FROM")
    return secret("TWILIO_VOICE_FROM")


def available(channel: Channel) -> bool:
    """Whether this channel can be attempted at all (a dry run can always attempt it)."""
    return mode() == "dry_run" or ready(channel)


def normalize_e164(raw: str | None) -> str:
    """'+91 98450 12345' becomes '+919845012345'. Returns '' when it cannot be a phone number."""
    cleaned = re.sub(r"[^\d+]", "", (raw or "").strip().removeprefix("whatsapp:"))
    if not cleaned:
        return ""
    if not cleaned.startswith("+"):
        cleaned = f"+{cleaned}"
    return cleaned if _E164.match(cleaned) else ""


# ---- Twilio request building (identical in live and dry-run mode) ---------------------------


def message_form(channel: Channel, to: str, body: str, status_callback: str | None) -> dict[str, str]:
    prefix = "whatsapp:" if channel == "whatsapp" else ""
    form = {"To": f"{prefix}{to}", "From": f"{prefix}{normalize_e164(sender(channel))}", "Body": body[:1500]}
    if status_callback:
        form["StatusCallback"] = status_callback
    return form


def call_twiml(say: str, language: str, gather_action: str | None) -> str:
    """What the person hears when they pick up, and the "press 1" that answers Suraksha."""
    lang = CALL_LANGUAGES.get(language, "en-IN")
    spoken = f'<Say voice="{escape(TWILIO_VOICE)}" language="{lang}">{escape(say)}</Say>'
    if not gather_action:
        return f'<Response>{spoken}<Pause length="1"/>{spoken}</Response>'
    prompt = "जा सकते हैं तो 1 दबाइए।" if lang == "hi-IN" else "If you can go now, press 1."
    action = escape(gather_action, {'"': "&quot;"})
    gather = (
        f'<Gather numDigits="1" timeout="10" action="{action}" method="POST">'
        f"{spoken}"
        f'<Say voice="{escape(TWILIO_VOICE)}" language="{lang}">{escape(prompt)}</Say>'
        "</Gather>"
    )
    return f"<Response>{gather}{spoken}</Response>"


def call_form(to: str, twiml: str, status_callback: str | None) -> dict[str, str]:
    form = {"To": to, "From": normalize_e164(sender("voice")), "Twiml": twiml}
    if status_callback:
        form["StatusCallback"] = status_callback
        form["StatusCallbackEvent"] = "completed"
    return form


def status_callback_url(parent_id: str) -> str | None:
    return f"{PUBLIC_API_URL}/suraksha/twilio/status?p={parent_id}" if PUBLIC_API_URL else None


def ack_url(ack_token: str | None) -> str | None:
    """Where Twilio posts the digit pressed on an escalation call."""
    if not (ack_token and PUBLIC_API_URL):
        return None
    return f"{PUBLIC_API_URL}/suraksha/twilio/voice/ack?t={quote(ack_token, safe='')}"


# ---- transport --------------------------------------------------------------------------------


async def _twilio_post(resource: str, form: dict[str, str]) -> dict[str, Any]:
    """POST one form to Twilio. Raises TwilioError with Twilio's own message on any failure."""
    sid, token = _credentials()
    if not (sid and token):
        raise TwilioError("Twilio credentials are not configured")
    url = f"{API_BASE}/Accounts/{sid}/{resource}.json"
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_S, auth=(sid, token)) as client:
            resp = await client.post(url, data=form)
    except httpx.HTTPError as exc:
        raise TwilioError(f"could not reach Twilio: {exc!r}") from exc
    body: dict[str, Any] = {}
    with contextlib.suppress(ValueError):
        body = resp.json()
    if resp.status_code >= 400:
        raise TwilioError(f"Twilio {resp.status_code} {body.get('code', '')}: {body.get('message', resp.text[:200])}")
    return body


async def _attempt(
    channel: Channel,
    provider: str,
    to: str,
    fields: list[str],
    send: Callable[[], Awaitable[str]],
    id_prefix: str,
) -> OutreachResult:
    """One send through one provider: simulated in a dry run, otherwise real and never hidden."""
    if mode() == "dry_run":
        log("outreach_dry_run", channel=channel, provider=provider, to=_mask(to), fields=fields)
        return OutreachResult(channel, "simulated", to, f"SIM-{id_prefix}{uuid.uuid4().hex}", provider=provider)
    try:
        provider_id = await send()
    except (TwilioError, aws_channels.AwsChannelError) as exc:
        log("outreach_failed", channel=channel, provider=provider, to=_mask(to), error=str(exc))
        await aws_channels.publish_ops(
            f"Suraksha: a {channel} could not be sent",
            f"Provider {provider} refused a {channel} to {_mask(to)}: {exc}",
        )
        return OutreachResult(channel, "failed", to, error=str(exc), provider=provider)
    return OutreachResult(channel, "queued", to, provider_id, provider=provider)


async def _twilio_send(resource: str, form: dict[str, str]) -> str:
    return str((await _twilio_post(resource, form)).get("sid") or "")


async def _deliver_message(parent_id: str, channel: Channel, phone: str, body: str) -> OutreachResult:
    provider = provider_for(channel)
    if provider == "sns":
        request = aws_channels.sms_request(phone, body)
        return await _attempt(channel, provider, phone, sorted(request), lambda: aws_channels.send_sms(request), "SNS")
    form = message_form(channel, phone, body, status_callback_url(parent_id))
    return await _attempt(channel, provider, phone, sorted(form), lambda: _twilio_send("Messages", form), "SM")


# ---- public API --------------------------------------------------------------------------------


async def send_message(
    parent_id: str,
    *,
    to: str,
    body: str,
    member_id: str,
    purpose: str,
    related_id: str,
    prefer: Channel = "whatsapp",
) -> list[OutreachResult]:
    """WhatsApp first (where families actually read), SMS if WhatsApp cannot take it."""
    phone = normalize_e164(to)
    if not phone:
        result = OutreachResult(prefer, "skipped", to, error="no valid phone number")
        _record(parent_id, result, member_id=member_id, purpose=purpose, related_id=related_id)
        return [result]
    order: list[Channel] = ["whatsapp", "sms"] if prefer == "whatsapp" else ["sms"]
    results: list[OutreachResult] = []
    for channel in order:
        if not available(channel):
            continue
        result = await _deliver_message(parent_id, channel, phone, body)
        _record(parent_id, result, member_id=member_id, purpose=purpose, related_id=related_id)
        results.append(result)
        if result.delivered:
            break
    if not results:
        result = OutreachResult(prefer, "skipped", phone, error="no messaging channel configured")
        _record(parent_id, result, member_id=member_id, purpose=purpose, related_id=related_id)
        results.append(result)
    return results


async def place_call(
    parent_id: str,
    *,
    to: str,
    say: str,
    language: str,
    member_id: str,
    purpose: str,
    related_id: str,
    ack_token: str | None = None,
) -> OutreachResult:
    """Ring a phone and speak `say`. With `ack_token`, pressing 1 accepts the escalation it signs."""
    phone = normalize_e164(to)
    provider = provider_for("voice")
    if not phone:
        result = OutreachResult("voice", "skipped", to, error="no valid phone number", provider=provider)
    elif not available("voice"):
        result = OutreachResult("voice", "skipped", phone, error="no voice line configured", provider=provider)
    elif provider == "connect":
        request = aws_channels.call_request(phone, say, language, ack_token)
        result = await _attempt("voice", provider, phone, sorted(request), lambda: aws_channels.start_call(request), "CONNECT-")
    else:
        form = call_form(phone, call_twiml(say, language, ack_url(ack_token)), status_callback_url(parent_id))
        result = await _attempt("voice", provider, phone, sorted(form), lambda: _twilio_send("Calls", form), "CA")
    _record(parent_id, result, member_id=member_id, purpose=purpose, related_id=related_id)
    return result


def summarize(results: list[OutreachResult]) -> OutreachResult | None:
    """The attempt that matters: the first delivered one, else the last one tried."""
    for result in results:
        if result.delivered:
            return result
    return results[-1] if results else None


# ---- webhooks ---------------------------------------------------------------------------------


def expected_signature(url: str, params: dict[str, str], auth_token: str) -> str:
    """Twilio's algorithm: HMAC-SHA1 over the full URL followed by every POST field, sorted by name."""
    payload = url + "".join(f"{key}{params[key]}" for key in sorted(params))
    digest = hmac.new(auth_token.encode(), payload.encode(), hashlib.sha1).digest()
    return base64.b64encode(digest).decode()


def verify_signature(url: str, params: dict[str, str], signature: str | None) -> bool:
    _, token = _credentials()
    if not token or not signature:
        return False
    return hmac.compare_digest(expected_signature(url, params, token), signature)


# ---- helpers ----------------------------------------------------------------------------------


def _mask(phone: str) -> str:
    """Logs carry enough of a number to debug with, never the whole number."""
    return f"{phone[:3]}…{phone[-2:]}" if len(phone) > 6 else "…"


def _record(parent_id: str, result: OutreachResult, *, member_id: str, purpose: str, related_id: str) -> None:
    at = clock.iso(clock.now())
    get_repo().put_outreach(
        parent_id,
        {
            "id": new_id(),
            "at": at,
            "member_id": member_id,
            "purpose": purpose,
            "related_id": related_id,
            "channel": result.channel,
            "provider": result.provider or provider_for(result.channel),
            "status": result.status,
            "provider_id": result.provider_id,
            "error": result.error,
            "mode": mode(),
            "to_masked": _mask(result.to),
        },
    )
    metric("Outreach", 1, "Count", Channel=result.channel, Status=result.status)
    if result.status == "failed":
        metric("OutreachFailed", 1, "Count", Channel=result.channel)

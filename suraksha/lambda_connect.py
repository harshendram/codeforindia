"""Amazon Connect contact-flow target: the person on an escalation call pressed a key.

The contact flow (infra/connect_flow.py) speaks the script Suraksha attached to the call, collects one
digit and invokes this function with it. The call carries a signed, single-use reply token as a
contact attribute; "1" accepts the escalation with it — the same token a WhatsApp YES, a press of 1
on a Twilio call or a tap in the app would use.

Connect expects a flat map of strings back; the flow branches on `result`.
"""

from __future__ import annotations

import asyncio
from typing import Any

from core.errors import Conflict, Forbidden, NotFound
from core.log import log
from escalation import service as escalation
from escalation import tokens


def handler(event: dict[str, Any], context: Any) -> dict[str, str]:
    details = event.get("Details") or {}
    attributes = (details.get("ContactData") or {}).get("Attributes") or {}
    digits = str((details.get("Parameters") or {}).get("digits") or "").strip()
    token = attributes.get("suraksha_ack_token") or ""
    if digits != "1" or not token:
        return {"result": "not_accepted"}
    try:
        claims = tokens.verify(token)
    except Forbidden as exc:
        log("connect_ack_rejected", detail=exc.detail or str(exc))
        return {"result": "invalid"}
    try:
        asyncio.run(
            escalation.reply(
                claims["parent_id"],
                claims["esc_id"],
                responder=claims["contact"],
                decision="accept",
                token_version=claims["token_version"],
            )
        )
    except (Conflict, NotFound) as exc:
        log("connect_ack_too_late", esc_id=claims["esc_id"], detail=str(exc))
        return {"result": "already_covered"}
    log("connect_ack_accepted", esc_id=claims["esc_id"], contact=claims["contact"])
    return {"result": "accepted"}

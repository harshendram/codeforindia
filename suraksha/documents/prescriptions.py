"""From a photo of a prescription to medicine reminders she has agreed to.

    photo / scan ──► Textract (sync, or S3 + async for PDFs and large files)
                 ──► Comprehend Medical: medicines, dose, frequency
                 ──► timings read from "1-0-1", BD, "after dinner"…   (documents/medicines.py)
                 ──► a proposal she hears and sees: "Shall I remind you to take…?"
                 ──► her yes ──► daily (or weekly) medicine reminders + a health memory

Her child can send the prescription on her behalf; the reminders still exist only once she says yes.
Only the proposal is kept — never the page text or the image, which is deleted from S3 by the
bucket's lifecycle rule within days.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from config import DOCUMENTS_BUCKET
from core import clock
from core.errors import Conflict, Forbidden, NotConfigured, NotFound
from core.ids import new_id
from core.log import log
from core.names import display
from documents import medicines, textract
from memory import store as memory
from proactive import channel, reminders
from store.repo import get_repo

ACCEPTED_TYPES = {"image/jpeg": ".jpg", "image/png": ".png", "image/tiff": ".tiff", "application/pdf": ".pdf"}
MAX_BYTES = 10 * 1024 * 1024
WEEKDAY_KEYS: tuple[reminders.Weekday, ...] = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def view(rx: dict[str, Any]) -> dict[str, Any]:
    keys = ("id", "status", "created_at", "submitted_by", "submitted_by_name", "medicines", "error", "decided_at")
    return {k: rx.get(k) for k in keys if rx.get(k) is not None}


async def submit(parent_id: str, data: bytes, mime_type: str, *, submitted_by: str, submitted_by_name: str) -> dict[str, Any]:
    """Read a prescription. Returns it as `pending_confirm`, `empty`, or — for a PDF — `processing`."""
    if mime_type not in ACCEPTED_TYPES:
        raise Forbidden("Please send a photo (JPEG/PNG) or a PDF of the prescription.")
    if not data or len(data) > MAX_BYTES:
        raise Forbidden("That file is empty or larger than 10 MB.")
    rx: dict[str, Any] = {
        "id": new_id(),
        "status": "processing",
        "submitted_by": submitted_by,
        "submitted_by_name": submitted_by_name,
        "mime_type": mime_type,
        "size_bytes": len(data),
        "created_at": clock.iso(clock.now()),
    }
    repo = get_repo()
    if textract.needs_async(data, mime_type):
        if not DOCUMENTS_BUCKET:
            raise NotConfigured("PDFs and large photos need the documents bucket.", detail="DOCUMENTS_BUCKET missing")
        key = f"prescriptions/{parent_id}/{rx['id']}{ACCEPTED_TYPES[mime_type]}"
        await textract.stage(DOCUMENTS_BUCKET, key, data, mime_type)
        rx["job_id"] = await textract.start_async(DOCUMENTS_BUCKET, key)
        rx["s3_key"] = key
        repo.put_prescription(parent_id, rx)
        log("prescription_processing", parent_id=parent_id, prescription_id=rx["id"])
        return rx
    repo.put_prescription(parent_id, rx)
    try:
        document = await textract.analyze_bytes(data)
    except textract.TextractError as exc:
        return _failed(parent_id, rx, str(exc))
    return await _propose(parent_id, rx, document)


async def advance(parent_id: str) -> int:
    """Collect finished asynchronous reads (the one-minute sweep calls this)."""
    finished = 0
    for rx in get_repo().list_prescriptions(parent_id, status="processing"):
        if await refresh(parent_id, rx):
            finished += 1
    return finished


async def refresh(parent_id: str, rx: dict[str, Any]) -> bool:
    """Move one processing prescription forward if Textract has finished. True when it did."""
    if rx.get("status") != "processing" or not rx.get("job_id"):
        return False
    try:
        document = await textract.fetch_async(rx["job_id"])
    except textract.TextractError as exc:
        _failed(parent_id, rx, str(exc))
        return True
    if document is None:
        return False
    await _propose(parent_id, rx, document)
    return True


async def _propose(parent_id: str, rx: dict[str, Any], document: textract.DocumentText) -> dict[str, Any]:
    repo = get_repo()
    try:
        found = await medicines.detect(document.as_text())
    except medicines.MedicalNlpError as exc:
        return _failed(parent_id, rx, str(exc))
    usable = [m for m in found if not m.as_needed]
    status = "pending_confirm" if usable else "empty"
    updated = repo.update_prescription(
        parent_id,
        rx["id"],
        status=status,
        medicines=[m.as_dict() for m in found],
        pages=document.pages or 1,
        read_at=clock.iso(clock.now()),
    )
    if usable:
        profile = repo.get_profile(parent_id) or {}
        await channel.post(
            parent_id,
            audience="parent",
            kind="prescription",
            body=proposal_text(profile, usable, rx.get("submitted_by_name") if rx.get("submitted_by") != "parent" else None),
            related_id=f"rx#{rx['id']}",
            data={"prescription_id": rx["id"]},
        )
    log("prescription_read", parent_id=parent_id, prescription_id=rx["id"], medicines=len(found), status=status)
    return updated


def _failed(parent_id: str, rx: dict[str, Any], error: str) -> dict[str, Any]:
    log("prescription_failed", parent_id=parent_id, prescription_id=rx["id"], error=error)
    return get_repo().update_prescription(parent_id, rx["id"], status="failed", error=error[:300])


def proposal_text(profile: dict[str, Any], found: list[medicines.Medicine], sent_by: str | None) -> str:
    hi = profile.get("language", "hi-IN") == "hi-IN"
    items = ", ".join(_describe(m, hi) for m in found[:4])
    if hi:
        lead = f"{sent_by} ने आपका पर्चा भेजा है। " if sent_by else ""
        return f"{lead}{display(profile, 'hi-IN')}, क्या मैं आपको याद दिलाऊँ: {items}?"
    lead = f"{sent_by} sent your prescription. " if sent_by else ""
    return f"{lead}{profile.get('name', 'Amma')}, shall I remind you to take {items}?"


def _describe(medicine: medicines.Medicine, hi: bool) -> str:
    when = ", ".join(medicine.times) if medicine.times else ("समय बताइए" if hi else "time to be set")
    return f"{medicine.name} ({when})"


def latest_pending(parent_id: str) -> dict[str, Any] | None:
    rows = get_repo().list_prescriptions(parent_id, status="pending_confirm")
    return rows[0] if rows else None


def confirm(parent_id: str, prescription_id: str, yes: bool, keep: list[int] | None = None) -> dict[str, Any]:
    """Her answer. Yes creates a medicine reminder for every timed dose she kept."""
    repo = get_repo()
    rx = repo.get_prescription(parent_id, prescription_id)
    if not rx:
        raise NotFound("That prescription no longer exists.")
    if rx.get("status") != "pending_confirm":
        raise Conflict("That prescription has already been answered.")
    channel.retire(parent_id, f"rx#{prescription_id}")
    if not yes:
        return repo.update_prescription(parent_id, prescription_id, status="declined", decided_at=clock.iso(clock.now()))
    language = (repo.get_profile(parent_id) or {}).get("language", "hi-IN")
    chosen = [m for i, m in enumerate(rx.get("medicines") or []) if keep is None or i in keep]
    created: list[str] = []
    for item in chosen:
        if item.get("as_needed") or not item.get("times"):
            continue
        for hhmm in item["times"]:
            spec = reminders.ReminderSpec(
                text=_reminder_text(item, language),
                kind="time",
                time_hhmm=hhmm,
                recurrence="weekly" if item.get("weekly") else "daily",
                days_of_week=[_today_key(clock.now())] if item.get("weekly") else None,
                category="medicine",
                medicine_name=item["name"][:80],
                dose=(item.get("dose") or item.get("strength") or "")[:40] or None,
            )
            created.append(reminders.create(parent_id, spec, created_by=f"prescription:{prescription_id}")["id"])
        memory.remember(
            parent_id,
            _memory_text(item),
            category="health",
            importance=3,
            source=f"prescription:{prescription_id}",
        )
    log("prescription_confirmed", parent_id=parent_id, prescription_id=prescription_id, reminders=len(created))
    return repo.update_prescription(
        parent_id, prescription_id, status="confirmed", reminder_ids=created, decided_at=clock.iso(clock.now())
    )


def _reminder_text(item: dict[str, Any], language: str) -> str:
    name = item["name"]
    return f"{name} लेना"[:160] if language == "hi-IN" else f"take {name}"[:160]


def _memory_text(item: dict[str, Any]) -> str:
    parts = [f"Takes {item['name']}"]
    if item.get("strength"):
        parts.append(item["strength"])
    if item.get("frequency"):
        parts.append(item["frequency"])
    return " ".join(parts)


def _today_key(now: datetime) -> reminders.Weekday:
    return WEEKDAY_KEYS[now.weekday()]

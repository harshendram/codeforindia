"""Reminders and medicines.

A reminder is fixed-time ("at 9 pm"), weekly ("Mondays and Thursdays at 8"), or relative to waking
("30 minutes after I wake up"). Medicines get more care than other reminders, because a missed BP
tablet matters in a way a missed phone call does not:

  1. the reminder fires on her tablet and her watch;
  2. if she has not said she took it after MED_FOLLOWUP_MIN, Suraksha asks once more;
  3. if there is still no answer after MED_MISSED_MIN, the dose is recorded as missed and — only if
     her consent rules allow her health to be shared with that child — one child is told gently.

Every dose has one adherence item per day (`ADHERENCE#{date}#{reminder}`), so "taken" is counted
exactly once however many devices or words confirm it.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from config import MED_FOLLOWUP_MIN, MED_MISSED_MIN
from core import clock
from core.ids import new_id
from core.log import log
from core.names import display
from memory import rank
from proactive import channel
from store.repo import get_repo

Weekday = Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
WEEKDAYS: tuple[str, ...] = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
WEEKDAY_WORDS = {
    "en-IN": {
        "mon": "Monday",
        "tue": "Tuesday",
        "wed": "Wednesday",
        "thu": "Thursday",
        "fri": "Friday",
        "sat": "Saturday",
        "sun": "Sunday",
    },
    "hi-IN": {
        "mon": "सोमवार",
        "tue": "मंगलवार",
        "wed": "बुधवार",
        "thu": "गुरुवार",
        "fri": "शुक्रवार",
        "sat": "शनिवार",
        "sun": "रविवार",
    },
}
#: Words that make an uncategorised (older) reminder a medicine.
_MEDICINE_WORDS = ("गोली", "दवा", "दवाई", "tablet", "medicine", "pill", "dawai", "goli", "insulin", "इंसुलिन")


class ReminderSpec(BaseModel):
    text: str = Field(min_length=2, max_length=160, description="What to remind her about, e.g. 'take your BP tablet'.")
    kind: Literal["time", "after_wake"]
    time_hhmm: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    date: Literal["today", "tomorrow"] | None = None
    offset_minutes: int | None = Field(default=None, ge=0, le=720)
    recurrence: Literal["none", "daily", "weekly"] = "none"
    days_of_week: list[Weekday] | None = None
    category: Literal["medicine", "appointment", "water", "other"] = "other"
    medicine_name: str | None = Field(default=None, max_length=80)
    dose: str | None = Field(default=None, max_length=40)

    @model_validator(mode="after")
    def _shape(self) -> ReminderSpec:
        if self.kind == "time" and not self.time_hhmm:
            raise ValueError("time reminders need time_hhmm")
        if self.kind == "after_wake" and self.offset_minutes is None:
            self.offset_minutes = 0
        if self.recurrence == "weekly":
            if self.kind != "time":
                raise ValueError("weekly reminders need a clock time")
            if not self.days_of_week:
                raise ValueError("weekly reminders need days_of_week")
            self.days_of_week = sorted(set(self.days_of_week), key=WEEKDAYS.index)
        return self


# ---- scheduling ----------------------------------------------------------------------------


def _weekday(dt: datetime) -> str:
    return WEEKDAYS[dt.astimezone(clock.ZONE).weekday()]


def _next_weekly(days: list[str], hhmm: str, after: datetime) -> datetime:
    """The first matching weekday at `hhmm` strictly after `after`."""
    for offset in range(8):
        day = clock.local_date(after + timedelta(days=offset))
        candidate = clock.at_local(day, hhmm)
        if candidate > after and _weekday(candidate) in days:
            return candidate
    raise ValueError("no matching weekday")  # unreachable with at least one day


def first_due(spec: ReminderSpec, now: datetime) -> datetime | None:
    if spec.kind == "after_wake":
        return None
    if spec.recurrence == "weekly":
        return _next_weekly(list(spec.days_of_week or []), spec.time_hhmm or "09:00", now)
    day = clock.local_date(now + timedelta(days=1 if spec.date == "tomorrow" else 0))
    due = clock.at_local(day, spec.time_hhmm or "09:00")
    if due <= now:
        if spec.date == "today" and spec.recurrence == "none":
            raise ValueError("that time has already passed today")
        due += timedelta(days=1)
    return due


def create(parent_id: str, spec: ReminderSpec, *, created_by: str) -> dict[str, Any]:
    now = clock.now()
    due = first_due(spec, now)
    reminder = {
        "id": new_id(),
        **spec.model_dump(),
        "status": "active",
        "due_at": clock.iso(due) if due else None,
        "created_by": created_by,
        "created_at": clock.iso(now),
    }
    repo = get_repo()
    if spec.kind == "after_wake":
        day = repo.get_day(parent_id, clock.local_date(now))
        if day.get("wake_at"):  # she's already up today: schedule from today's wake
            wake = clock.parse_iso(day["wake_at"])
            candidate = wake + timedelta(minutes=spec.offset_minutes or 0)
            if candidate > now:
                reminder["due_at"] = clock.iso(candidate)
    repo.put_reminder(parent_id, reminder)
    return reminder


def schedule_after_wake(parent_id: str, wake: datetime) -> int:
    repo = get_repo()
    count = 0
    for reminder in repo.list_reminders(parent_id):
        if reminder.get("kind") != "after_wake":
            continue
        due = wake + timedelta(minutes=int(reminder.get("offset_minutes") or 0))
        repo.put_reminder(parent_id, {**reminder, "due_at": clock.iso(due), "wake_day": clock.local_date(wake)})
        count += 1
    return count


# ---- what she hears --------------------------------------------------------------------------


def confirmation(spec: ReminderSpec, language: str) -> str:
    """Template confirmation, so what Suraksha says always matches what was saved."""
    hi = language == "hi-IN"
    if spec.kind == "after_wake":
        mins = spec.offset_minutes or 0
        when_en = "when you wake up" if mins == 0 else f"{mins} minutes after you wake up"
        when_hi = "आपके उठते ही" if mins == 0 else f"आपके उठने के {mins} मिनट बाद"
    else:
        t = datetime.strptime(spec.time_hhmm or "09:00", "%H:%M")
        when_en = t.strftime("%I:%M %p").lstrip("0")
        when_hi = f"{spec.time_hhmm} बजे"
        if spec.date == "tomorrow":
            when_en, when_hi = f"tomorrow at {when_en}", f"कल {when_hi}"
        else:
            when_en = f"at {when_en}"
    repeat_en = repeat_hi = ""
    if spec.recurrence == "daily":
        repeat_en, repeat_hi = " every day", " रोज़"
    elif spec.recurrence == "weekly":
        days = spec.days_of_week or []
        repeat_en = " every " + ", ".join(WEEKDAY_WORDS["en-IN"][d] for d in days)
        repeat_hi = " हर " + ", ".join(WEEKDAY_WORDS["hi-IN"][d] for d in days)
    if hi:
        return f"ठीक है — मैं{repeat_hi} {when_hi} आपको याद दिलाऊँगी: {spec.text}।"
    return f"Okay — I'll remind you to {spec.text} {when_en}{repeat_en}."


def is_medicine(reminder: dict[str, Any]) -> bool:
    if reminder.get("category") == "medicine":
        return True
    if reminder.get("category") not in (None, "", "other"):
        return False
    text = str(reminder.get("text", "")).casefold()
    return any(word in text for word in _MEDICINE_WORDS)


def spoken_name(reminder: dict[str, Any]) -> str:
    """ "बीपी की गोली" rather than "दवा": named the way her own reminder names it."""
    name = (reminder.get("medicine_name") or reminder.get("text") or "").strip()
    for verb in ("लेना", "लेनी", "ले लेना", "take ", "Take "):
        name = name.replace(verb, "")
    return name.strip() or "दवा"


def _reminder_text(reminder: dict[str, Any], language: str) -> str:
    text = reminder["text"]
    if reminder.get("dose"):
        text = f"{text} ({reminder['dose']})"
    return f"याद दिलाना: {text}" if language == "hi-IN" else f"Reminder: {text}"


def _check_text(reminder: dict[str, Any], profile: dict[str, Any]) -> str:
    name = spoken_name(reminder)
    if profile.get("language", "hi-IN") == "hi-IN":
        return f"{display(profile, 'hi-IN')}, आपने {name} ले ली?"
    return f"{profile.get('name', 'Amma')}, have you taken your {name}?"


# ---- firing --------------------------------------------------------------------------------


def _next_due_after_firing(reminder: dict[str, Any], now: datetime) -> str | None:
    if reminder.get("recurrence") == "weekly":
        return clock.iso(
            _next_weekly(
                list(reminder.get("days_of_week") or []), reminder["time_hhmm"], max(now, clock.parse_iso(reminder["due_at"]))
            )
        )
    if reminder.get("recurrence") == "daily" and reminder.get("kind") == "time":
        next_due = clock.parse_iso(reminder["due_at"]) + timedelta(days=1)
        while next_due <= now:
            next_due += timedelta(days=1)
        return clock.iso(next_due)
    return None


async def fire_due(now: datetime) -> int:
    repo = get_repo()
    fired = 0
    for reminder in repo.due_reminders(now):
        parent_id = reminder["parent_id"]
        profile = repo.get_profile(parent_id) or {}
        due_at = reminder["due_at"]
        await channel.post(
            parent_id,
            audience="parent",
            kind="reminder",
            body=_reminder_text(reminder, profile.get("language", "en-IN")),
            related_id=f"reminder#{reminder['id']}#{due_at}",
            data={
                "reminder_id": reminder["id"],
                "adherence_id": adherence_id(reminder),
                "category": reminder.get("category") or ("medicine" if is_medicine(reminder) else "other"),
            },
        )
        fired += 1
        if is_medicine(reminder):
            _open_followup(parent_id, reminder, fired_at=now, stage="ask", minutes=MED_FOLLOWUP_MIN)
        next_due = _next_due_after_firing(reminder, now)
        if next_due:
            repo.put_reminder(parent_id, {**reminder, "due_at": next_due})
        elif reminder.get("recurrence") == "daily":  # after_wake: waits for tomorrow's wake
            repo.put_reminder(parent_id, {**reminder, "due_at": None})
        else:
            repo.put_reminder(parent_id, {**reminder, "status": "done", "due_at": None})
    return fired


def adherence_id(reminder: dict[str, Any]) -> str:
    """A snoozed dose is still the original reminder's dose."""
    return str(reminder.get("parent_reminder_id") or reminder["id"])


def _open_followup(parent_id: str, reminder: dict[str, Any], *, fired_at: datetime, stage: str, minutes: int) -> dict[str, Any]:
    followup = {
        "id": new_id(),
        "reminder_id": adherence_id(reminder),
        "reminder_text": reminder.get("text", ""),
        "medicine_name": spoken_name(reminder),
        "day": clock.local_date(fired_at),
        "fired_at": clock.iso(fired_at),
        "stage": stage,
        "status": "open",
        "due_at": clock.iso(fired_at + timedelta(minutes=minutes)),
    }
    get_repo().put_followup(parent_id, followup)
    return followup


async def fire_followups(now: datetime) -> int:
    """Ask again about a dose she hasn't confirmed; then record it as missed."""
    repo = get_repo()
    handled = 0
    for followup in repo.due_followups(now):
        parent_id = followup["parent_id"]
        reminder_id = followup["reminder_id"]
        if (repo.get_adherence(parent_id, followup["day"], reminder_id) or {}).get("status") == "taken":
            repo.close_followup(parent_id, followup["id"], "taken")
            continue
        profile = repo.get_profile(parent_id) or {}
        if followup["stage"] == "ask":
            if not repo.close_followup(parent_id, followup["id"], "asked"):
                continue
            await channel.post(
                parent_id,
                audience="parent",
                kind="medicine_check",
                body=_check_text(followup, profile),
                related_id=f"medcheck#{reminder_id}#{followup['day']}",
                data={"reminder_id": reminder_id, "followup_id": followup["id"]},
            )
            _open_followup(
                parent_id,
                {"id": reminder_id, "text": followup["reminder_text"], "medicine_name": followup.get("medicine_name")},
                fired_at=clock.parse_iso(followup["fired_at"]),
                stage="missed",
                minutes=max(MED_MISSED_MIN, MED_FOLLOWUP_MIN + 1),
            )
        else:
            if not repo.close_followup(parent_id, followup["id"], "missed"):
                continue
            repo.put_adherence(
                parent_id,
                followup["day"],
                reminder_id,
                {"status": "missed", "at": clock.iso(now), "text": followup["reminder_text"], "category": "medicine"},
                if_absent=True,
            )
            channel.retire(parent_id, f"medcheck#{reminder_id}#{followup['day']}")
            await _tell_family_missed(parent_id, profile, followup)
            log("medicine_missed", parent_id=parent_id, reminder_id=reminder_id)
        handled += 1
    return handled


async def _tell_family_missed(parent_id: str, profile: dict[str, Any], followup: dict[str, Any]) -> None:
    """One child, gently, and only if she lets them know about her health."""
    from policy.consent import authorize

    repo = get_repo()
    name = profile.get("name", "Amma")
    when = clock.hhmm(clock.parse_iso(followup["fired_at"]))
    for child in (m for m in repo.list_members(parent_id) if m.get("role") == "child"):
        decision = authorize(
            parent_id,
            principal=("Family", child["id"]),
            action="share_update",
            topic="health",
            requested_by="Suraksha::reminders",
            summary=f"Tell {child['name']} that {name} has not confirmed a medicine",
        )
        if not decision.allowed:
            continue
        body = (
            f"{name} hasn't confirmed her {followup['medicine_name']} from {when}. "
            "She may just have forgotten to say so — a gentle call might help."
        )
        await channel.post(
            parent_id,
            audience=child["id"],
            kind="medicine_missed",
            title=f"{name} hasn't confirmed a medicine",
            body=body,
            related_id=f"medmissed#{followup['reminder_id']}#{followup['day']}",
            data={"reminder_id": followup["reminder_id"]},
            reach=channel.Reach(text=f"Suraksha: {body}"),
        )
        return


# ---- what she can ask for by voice ------------------------------------------------------------


def active(parent_id: str) -> list[dict[str, Any]]:
    return [r for r in get_repo().list_reminders(parent_id) if r.get("created_by") != "snooze"]


def find(parent_id: str, ref: str) -> dict[str, Any] | None:
    """By exact id (whatever its status — a snoozed copy that already fired still names its dose),
    or else the active reminder whose words best match hers ("my BP tablet")."""
    repo = get_repo()
    exact = repo.get_reminder(parent_id, ref) if ref else None
    if exact and exact.get("status") != "cancelled":
        return exact
    best, best_score = None, 0.0
    for reminder in repo.list_reminders(parent_id):
        words = f"{reminder.get('text', '')} {reminder.get('medicine_name') or ''}"
        score = rank.overlap(words, ref)
        if score > best_score:
            best, best_score = reminder, score
    return best


def describe(reminder: dict[str, Any]) -> dict[str, Any]:
    keys = (
        "id",
        "text",
        "kind",
        "time_hhmm",
        "offset_minutes",
        "recurrence",
        "days_of_week",
        "category",
        "medicine_name",
        "dose",
        "due_at",
    )
    return {k: reminder.get(k) for k in keys if reminder.get(k) is not None}


def cancel(parent_id: str, ref: str) -> dict[str, Any] | None:
    reminder = find(parent_id, ref)
    if not reminder:
        return None
    repo = get_repo()
    repo.put_reminder(parent_id, {**reminder, "status": "cancelled", "due_at": None, "cancelled_at": clock.iso(clock.now())})
    for followup in repo.open_followups(parent_id, adherence_id(reminder)):
        repo.close_followup(parent_id, followup["id"], "cancelled")
    return reminder


def snooze(parent_id: str, ref: str, minutes: int) -> dict[str, Any] | None:
    """ "Remind me again in ten minutes": a one-off copy, counted against the original dose."""
    reminder = find(parent_id, ref)
    if not reminder:
        return None
    minutes = max(5, min(180, int(minutes)))
    repo = get_repo()
    now = clock.now()
    original = adherence_id(reminder)
    child = {
        **{k: v for k, v in reminder.items() if k not in ("parent_id", "wake_day")},
        "id": new_id(),
        "kind": "time",
        "recurrence": "none",
        "days_of_week": None,
        "time_hhmm": clock.hhmm(now + timedelta(minutes=minutes)),
        "parent_reminder_id": original,
        "status": "active",
        "due_at": clock.iso(now + timedelta(minutes=minutes)),
        "created_by": "snooze",
        "created_at": clock.iso(now),
    }
    repo.put_reminder(parent_id, child)
    for followup in repo.open_followups(parent_id, original):
        repo.close_followup(parent_id, followup["id"], "snoozed")
    repo.put_adherence(
        parent_id,
        clock.local_date(now),
        original,
        {
            "status": "snoozed",
            "at": clock.iso(now),
            "text": reminder.get("text", ""),
            "category": reminder.get("category") or "other",
        },
        if_absent=True,
    )
    channel.retire(parent_id, f"reminder#{reminder['id']}")
    return child


def mark_taken(parent_id: str, ref: str, *, source: str) -> dict[str, Any] | None:
    """She took it (or did it). Counted once a day per dose, from whichever device heard it."""
    reminder = find(parent_id, ref)
    if not reminder:
        return None
    repo = get_repo()
    now = clock.now()
    day = clock.local_date(now)
    original = adherence_id(reminder)
    row = {
        "status": "taken",
        "at": clock.iso(now),
        "source": source,
        "text": reminder.get("text", ""),
        "category": reminder.get("category") or ("medicine" if is_medicine(reminder) else "other"),
    }
    counted = repo.put_adherence(parent_id, day, original, row, if_absent=True)
    if not counted and (repo.get_adherence(parent_id, day, original) or {}).get("status") != "taken":
        repo.put_adherence(parent_id, day, original, row)  # a snoozed or missed dose, taken after all
        counted = True
    if counted:
        repo.increment_day(parent_id, day, "reminders_done")
    for followup in repo.open_followups(parent_id, original):
        repo.close_followup(parent_id, followup["id"], "taken")
    channel.retire(parent_id, f"reminder#{original}")
    channel.retire(parent_id, f"reminder#{reminder['id']}")
    channel.retire(parent_id, f"medcheck#{original}#{day}")
    return reminder


def mark_done(parent_id: str, reminder_id: str, *, source: str = "tablet_ack") -> None:
    """A reminder acknowledged from a notification or the tablet's Done button."""
    if not mark_taken(parent_id, reminder_id, source=source):
        get_repo().increment_day(parent_id, clock.local_date(), "reminders_done")


def due_medicines_today(parent_id: str) -> list[dict[str, Any]]:
    """Today's medicines she has not confirmed, for the wrist check-in and the evening check-in."""
    repo = get_repo()
    today = clock.local_date()
    taken = {row["reminder_id"] for row in repo.list_adherence(parent_id, today, today) if row.get("status") == "taken"}
    weekday = _weekday(clock.now())
    out = []
    for reminder in active(parent_id):
        if not is_medicine(reminder) or reminder["id"] in taken:
            continue
        recurrence = reminder.get("recurrence")
        if recurrence == "weekly" and weekday not in (reminder.get("days_of_week") or []):
            continue
        if recurrence == "none" and not (
            reminder.get("due_at") and clock.local_date(clock.parse_iso(reminder["due_at"])) == today
        ):
            continue
        out.append(reminder)
    return out

"""Finding the medicines in a prescription with Amazon Comprehend Medical, and when to take them.

Comprehend Medical (`DetectEntitiesV2`) names each MEDICATION with its attributes — dosage,
strength, frequency, route, form, duration. Entities below MEDICINE_MIN_CONFIDENCE are dropped: a
wrong medicine name on her reminder is worse than a missing one, and she confirms every proposal.

Indian prescriptions write timing in ways a general model does not always tag, so `schedule()` reads
the frequency and the medicine's own line for:

    1-0-1 / 1-1-1 / 0-0-1   morning – afternoon – night
    OD, BD/BID, TDS/TID, QID, HS (bedtime), SOS/PRN (as needed: no reminder)
    "after breakfast", "before dinner", "सुबह", "रात", "once a week", …

Nothing is guessed: a medicine whose timing cannot be read is proposed without times, for her (or
her child) to set.
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from typing import Any

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from config import AWS_REGION, MEDICINE_MIN_CONFIDENCE

#: DetectEntitiesV2 accepts up to 20,000 characters per call.
CHUNK = 20_000
_BOTO = Config(retries={"mode": "adaptive", "max_attempts": 3}, connect_timeout=5, read_timeout=20)

MORNING, AFTERNOON, EVENING, BEDTIME = "09:00", "14:00", "21:00", "22:00"

_AS_NEEDED = re.compile(r"\b(sos|prn|as needed|when required|if needed|if required)\b|ज़रूरत|जरूरत", re.I)
_PATTERN = re.compile(r"(?<![\d.])([0-2](?:\.5)?|½)\s*[-–—]\s*([0-2](?:\.5)?|½)\s*[-–—]\s*([0-2](?:\.5)?|½)(?![\d.])")
_QID = re.compile(r"\b(qid|q\.i\.d|four times|4 times)\b", re.I)
_TDS = re.compile(r"\b(tds|tid|t\.d\.s|t\.i\.d|thrice|three times|3 times|every 8 hours|8 hourly)\b", re.I)
_BD = re.compile(r"\b(bd|bid|b\.d|b\.i\.d|twice|two times|2 times|every 12 hours|12 hourly)\b", re.I)
_WEEKLY = re.compile(r"\b(once a week|weekly|every week)\b", re.I)
_OD = re.compile(r"\b(od|o\.d|qd|once|daily|once a day|every day|1 time)\b|रोज़|रोज", re.I)
_HS = re.compile(r"\b(hs|h\.s|bedtime|at bed time|before sleep)\b|सोते", re.I)
_MORNING = re.compile(r"\b(morning|breakfast|am)\b|सुबह|नाश्ते", re.I)
_AFTERNOON = re.compile(r"\b(afternoon|lunch|noon)\b|दोपहर", re.I)
_EVENING = re.compile(r"\b(evening|dinner|night|pm)\b|शाम|रात", re.I)


@dataclass
class Medicine:
    name: str
    dose: str = ""
    strength: str = ""
    frequency: str = ""
    route: str = ""
    form: str = ""
    duration: str = ""
    times: list[str] = field(default_factory=list)
    weekly: bool = False
    as_needed: bool = False
    score: float = 0.0

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@lru_cache(maxsize=1)
def _comprehend() -> Any:
    return boto3.client("comprehendmedical", region_name=AWS_REGION, config=_BOTO)


class MedicalNlpError(Exception):
    """Comprehend Medical could not be reached or refused the text."""


def _dose_count(token: str) -> float:
    return 0.5 if token == "½" else float(token)


def schedule(frequency: str, context: str = "") -> tuple[list[str], bool, bool]:
    """(times, weekly, as_needed) from a frequency and the medicine's own line of the prescription."""
    text = f"{frequency} {context}".strip()
    if _AS_NEEDED.search(text):
        return [], False, True
    match = _PATTERN.search(frequency) or _PATTERN.search(context)
    if match:
        slots = [MORNING, AFTERNOON, EVENING]
        return [slot for slot, count in zip(slots, match.groups(), strict=True) if _dose_count(count) > 0], False, False
    if _QID.search(text):
        return ["08:00", "12:00", "16:00", "20:00"], False, False
    if _TDS.search(text):
        return ["08:00", "14:00", "20:00"], False, False
    if _BD.search(text):
        return [MORNING, EVENING], False, False
    if _WEEKLY.search(text):
        return [MORNING], True, False
    named = [
        slot
        for slot, pattern in ((MORNING, _MORNING), (AFTERNOON, _AFTERNOON), (EVENING, _EVENING), (BEDTIME, _HS))
        if pattern.search(text)
    ]
    if named:
        if BEDTIME in named and EVENING in named:
            named.remove(EVENING)  # "at night, before sleep" is one dose, not two
        return named, False, False
    if _OD.search(text):
        return [MORNING], False, False
    return [], False, False


def _line_with(name: str, text: str) -> str:
    """The line of the prescription the medicine sits on, which often carries "1-0-1"."""
    lowered = name.casefold()
    return next((line for line in text.splitlines() if lowered in line.casefold()), "")


def from_entities(entities: list[dict[str, Any]], text: str) -> list[Medicine]:
    """Comprehend Medical entities → one Medicine per distinct name, with a reading of its timing."""
    found: dict[str, Medicine] = {}
    for entity in entities:
        if entity.get("Category") != "MEDICATION" or float(entity.get("Score", 0)) < MEDICINE_MIN_CONFIDENCE:
            continue
        name = " ".join(str(entity.get("Text", "")).split())
        if not name:
            continue
        attrs: dict[str, str] = {}
        for attribute in entity.get("Attributes", []):
            if float(attribute.get("Score", 0)) >= MEDICINE_MIN_CONFIDENCE:
                attrs.setdefault(str(attribute.get("Type")), str(attribute.get("Text", "")).strip())
        key = name.casefold()
        if key in found:
            continue
        times, weekly, as_needed = schedule(attrs.get("FREQUENCY", ""), _line_with(name, text))
        found[key] = Medicine(
            name=name,
            dose=attrs.get("DOSAGE", ""),
            strength=attrs.get("STRENGTH", ""),
            frequency=attrs.get("FREQUENCY", ""),
            route=attrs.get("ROUTE_OR_MODE", ""),
            form=attrs.get("FORM", ""),
            duration=attrs.get("DURATION", ""),
            times=times,
            weekly=weekly,
            as_needed=as_needed,
            score=round(float(entity.get("Score", 0)), 3),
        )
    return list(found.values())


async def detect(text: str) -> list[Medicine]:
    """All medicines in a prescription's text."""
    entities: list[dict[str, Any]] = []
    for start in range(0, len(text), CHUNK):
        chunk = text[start : start + CHUNK]
        if not chunk.strip():
            continue
        try:
            response = await asyncio.to_thread(_comprehend().detect_entities_v2, Text=chunk)
        except (ClientError, BotoCoreError) as exc:
            raise MedicalNlpError(f"Comprehend Medical: {exc}") from exc
        entities.extend(response.get("Entities", []))
    return from_entities(entities, text)

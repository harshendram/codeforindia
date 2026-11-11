"""Which language Suraksha heard, and which one she should speak back in.

Two different questions, and conflating them is what made her answer a Kannada sentence in English:
what she *heard* comes from Sarvam's detection, and what she *speaks* has to be a language the voice
can actually pronounce. A sentence that mixes Hindi and English is spoken as Hindi, because the
English words survive an Indian voice far better than Hindi words survive an English one.
"""

from __future__ import annotations

import re

# What Sarvam's bulbul voices can speak. Anything outside this cannot be spoken, only understood.
SPOKEN = (
    "hi-IN",
    "en-IN",
    "bn-IN",
    "gu-IN",
    "kn-IN",
    "ml-IN",
    "mr-IN",
    "od-IN",
    "pa-IN",
    "ta-IN",
    "te-IN",
)

NAMES = {
    "hi-IN": "Hindi",
    "en-IN": "Indian English",
    "bn-IN": "Bengali",
    "gu-IN": "Gujarati",
    "kn-IN": "Kannada",
    "ml-IN": "Malayalam",
    "mr-IN": "Marathi",
    "od-IN": "Odia",
    "pa-IN": "Punjabi",
    "ta-IN": "Tamil",
    "te-IN": "Telugu",
}

DEVANAGARI = re.compile(r"[ऀ-ॿ]")
INDIC = re.compile(r"[ऀ-ॿঀ-৿਀-੿઀-૿଀-୿஀-௿ఀ-౿ಀ-೿ഀ-ൿ]")
LATIN = re.compile(r"[A-Za-z]")
# Romanised Hindi she actually uses. Sarvam returns these as Latin text, so script alone misses them.
HINGLISH = re.compile(
    r"\b(main|mein|mujhe|meri|mera|nahi|nahin|haan|thik|theek|accha|achha|kya|aap|bahut|dard|"
    r"tabiyat|dawai|khana|beti|beta|gir|uth|madad|paani|subah|raat)\b",
    re.IGNORECASE,
)


def normalize(code: str | None, fallback: str = "hi-IN") -> str:
    """Sarvam may answer `hi`, `hi_IN` or `HI-in`. Unknown or unspeakable codes fall back."""
    if not code:
        return fallback
    cleaned = str(code).strip().replace("_", "-")
    if not cleaned or cleaned.lower() == "unknown":
        return fallback
    parts = cleaned.split("-")
    tag = f"{parts[0].lower()}-{parts[1].upper()}" if len(parts) > 1 else f"{parts[0].lower()}-IN"
    if tag in SPOKEN:
        return tag
    base = tag.split("-")[0]
    for known in SPOKEN:
        if known.startswith(f"{base}-"):
            return known
    return fallback


def is_code_mixed(text: str) -> bool:
    """Hindi and English in one breath — either two scripts, or romanised Hindi words."""
    if not text:
        return False
    if INDIC.search(text) and LATIN.search(text):
        return True
    return bool(HINGLISH.search(text) and LATIN.search(text))


def for_tts(language: str, text: str = "") -> str:
    """The language to synthesise in, decided by the words themselves rather than by a label."""
    spoken = normalize(language)
    if text and (is_code_mixed(text) or DEVANAGARI.search(text)):
        return "hi-IN"
    return spoken


def name(language: str) -> str:
    return NAMES.get(normalize(language), "Indian English")

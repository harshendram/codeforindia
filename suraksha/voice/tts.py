"""Suraksha's voice: Sarvam Bulbul first, Amazon Polly behind it.

Bulbul is what she sounds like — it speaks Indian languages the way the family does, including the
Hindi-English sentences nobody actually separates. Polly stays wired in and takes over the moment
Sarvam errors or is unconfigured, so a bad key or an outage costs latency, never her voice. Whoever
spoke is recorded in `provider` and logged.
"""

from __future__ import annotations

import asyncio
from typing import Any

import httpx

from config import (
    SARVAM_TTS_CODEC,
    SARVAM_TTS_MODEL,
    SARVAM_TTS_SAMPLE_RATE,
    SARVAM_TTS_SPEAKER,
    TTS_PROVIDER,
)
from core.log import log
from core.secrets import secret
from voice import language as lang
from voice import speech

SARVAM_URL = "https://api.sarvam.ai/text-to-speech"
RETRY_STATUS = (502, 503, 504)
MIME = {"mp3": "audio/mpeg", "wav": "audio/wav"}


async def synthesize(text: str, language: str) -> dict[str, Any]:
    """Speak `text`. The language is decided from the words, not only from the label."""
    spoken = lang.for_tts(language, text)
    if TTS_PROVIDER == "sarvam":
        try:
            return await _sarvam(text, spoken)
        except Exception as exc:  # any failure at all: she still gets a voice
            log("tts_provider_fallback", wanted="sarvam", used="polly", error=repr(exc))
    return await speech.synthesize(text, spoken)


async def _sarvam(text: str, spoken: str) -> dict[str, Any]:
    key = secret("SARVAM_API_KEY")
    if not key:
        raise RuntimeError("SARVAM_API_KEY missing")
    payload = {
        "text": text[:1500],
        "target_language_code": spoken,
        "speaker": SARVAM_TTS_SPEAKER,
        "model": SARVAM_TTS_MODEL,
        "pace": 1.0,
        "speech_sample_rate": SARVAM_TTS_SAMPLE_RATE,
        "output_audio_codec": SARVAM_TTS_CODEC,
    }
    async with httpx.AsyncClient(timeout=25.0) as client:
        resp = await client.post(SARVAM_URL, headers={"api-subscription-key": key}, json=payload)
        if resp.status_code in RETRY_STATUS:
            await asyncio.sleep(0.3)
            resp = await client.post(SARVAM_URL, headers={"api-subscription-key": key}, json=payload)
    if resp.status_code != 200:
        raise RuntimeError(f"sarvam tts {resp.status_code}: {resp.text[:200]}")
    audios = (resp.json() or {}).get("audios") or []
    if not audios or not audios[0]:
        raise RuntimeError("sarvam tts returned no audio")
    return {
        "audio_base64": audios[0],
        "mime_type": MIME.get(SARVAM_TTS_CODEC, "audio/mpeg"),
        "text": text,
        "language": spoken,
        "provider": f"sarvam:{SARVAM_TTS_MODEL}:{SARVAM_TTS_SPEAKER}",
    }

"""A wrist check-in is a short exchange, and the server — not the watch — decides when it ends.

With the companion agent: she always gets her first answers; after MIN_WRIST_TURNS a line with
nothing to answer ends it; at MAX_WRIST_TURNS the agent is told to close and the mic stays off.
Without a model, the fixed script has the same shape: two questions and a close.
"""

import base64
import importlib
import io
import wave

import pytest
from fastapi.testclient import TestClient

from agents import companion, orchestrator
from agents.schemas import CompanionReply
from core.errors import LLMError
from voice.transcribe import Transcript

DEVICE = {"x-suraksha-device-key": "device-key"}


def wav_clip(seconds: float = 1.5) -> str:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x00\x00" * int(16000 * seconds))
    return base64.b64encode(buf.getvalue()).decode()


@pytest.fixture
def client(monkeypatch, seeded, pushes):
    monkeypatch.setenv("SURAKSHA_DEV_TOOLS", "1")
    import config

    importlib.reload(config)
    import auth

    importlib.reload(auth)
    import app as app_module

    importlib.reload(app_module)

    async def fake_stt(raw, language):
        return Transcript("हाँ, ले ली", "hi-IN", 1.5)

    async def fake_tts(text, language):
        return {"audio_base64": "QUJD", "mime_type": "audio/mpeg", "text": text, "language": language}

    async def no_judge(*args, **kwargs):
        return None

    monkeypatch.setattr(app_module.stt, "transcribe", fake_stt)
    monkeypatch.setattr(app_module.speech, "synthesize", fake_tts)
    monkeypatch.setattr(orchestrator, "_judge_or_none", no_judge)
    return TestClient(app_module.app)


@pytest.fixture
def chatty(monkeypatch):
    """A companion that would keep asking forever, to prove the server stops it."""
    seen: list[bool] = []

    async def fake_respond(parent_id, text, *, closing=False, **_kw):
        seen.append(closing)
        say = "ठीक है अम्मा।" if closing else "और कुछ?"
        return CompanionReply(say=say, language="hi-IN"), companion.RunEffects(), type("G", (), {"denied_tools": []})()

    monkeypatch.setattr(companion, "respond", fake_respond)
    return seen


@pytest.fixture
def offline(monkeypatch):
    async def model_down(*args, **kwargs):
        raise LLMError("down", detail="test")

    monkeypatch.setattr(companion, "respond", model_down)


def answer(client, turn: int):
    return client.post("/suraksha/watch/voice", json={"audio_base64": wav_clip(), "turn": turn}, headers=DEVICE).json()


def test_the_companion_is_stopped_at_the_ceiling(client, chatty):
    opening = client.post("/suraksha/watch/voice", json={"audio_base64": "", "turn": 0}, headers=DEVICE).json()
    assert opening["listen"] is True
    assert answer(client, 1)["listen"] is True
    assert answer(client, 2)["listen"] is True  # it asked something, so her answer is waited for
    last = answer(client, orchestrator.MAX_WRIST_TURNS)
    assert last["listen"] is False and chatty[-1] is True  # told to close, and the mic stays off


def test_she_is_never_cut_off_before_her_first_answers(client, chatty):
    assert answer(client, 1)["listen"] is True


def test_offline_the_check_in_is_two_of_her_answers(client, offline):
    opening = client.post("/suraksha/watch/voice", json={"audio_base64": "", "turn": 0}, headers=DEVICE).json()
    assert opening["listen"] is True  # her first answer
    assert answer(client, 1)["listen"] is True  # her second
    assert answer(client, 2)["listen"] is False  # and then it lets her go


def test_offline_a_late_turn_is_answered_warmly_and_ends(client, offline):
    """If a turn arrives after the close, she gets a parting line rather than silence."""
    late = answer(client, 3)
    assert late["listen"] is False and late["say"]


def test_a_silent_room_does_not_reopen_the_mic_forever(client, chatty, monkeypatch):
    import app as app_module

    async def silent(raw, language):
        return Transcript("", "hi-IN", 1.5)

    monkeypatch.setattr(app_module.stt, "transcribe", silent)
    assert answer(client, 1)["listen"] is True  # one "I didn't catch that" is fair
    assert answer(client, orchestrator.MAX_WRIST_TURNS)["listen"] is False

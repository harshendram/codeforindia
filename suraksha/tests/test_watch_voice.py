"""A conversation held on the watch runs through the same companion agent as the tablet."""

import base64
import importlib
import io
import wave

import pytest
from fastapi.testclient import TestClient

from agents import companion
from agents.schemas import CompanionReply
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
def calls() -> list[dict]:
    return []


@pytest.fixture
def client(monkeypatch, seeded, pushes, calls):
    monkeypatch.setenv("SURAKSHA_DEV_TOOLS", "1")
    import config

    importlib.reload(config)
    import auth

    importlib.reload(auth)
    import app as app_module

    importlib.reload(app_module)

    async def fake_respond(parent_id, text, **kwargs):
        calls.append({"text": text, **kwargs})
        said = "आप कैसी हैं?" if not text else "ठीक है अम्मा।"
        return CompanionReply(say=said, language="hi-IN"), companion.RunEffects(), type("G", (), {"denied_tools": []})()

    async def fake_stt(raw, language):
        return Transcript("मैंने चाय पी ली", "hi-IN", 1.5)

    async def fake_tts(text, language):
        return {"audio_base64": "QUJD", "mime_type": "audio/mpeg", "text": text, "language": language}

    monkeypatch.setattr(companion, "respond", fake_respond)
    monkeypatch.setattr(app_module.stt, "transcribe", fake_stt)
    monkeypatch.setattr(app_module.speech, "synthesize", fake_tts)
    return TestClient(app_module.app)


def test_check_in_opens_with_suraksha_speaking_first(client, calls):
    res = client.post("/suraksha/watch/voice", json={"audio_base64": ""}, headers=DEVICE)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["say"] == "आप कैसी हैं?"
    assert body["tts"]["mime_type"] == "audio/mpeg" and body["tts"]["audio_base64"]
    assert body["listen"] is True  # the watch records her answer next
    assert calls[0]["wrist"] is True  # the companion is told it is speaking on her wrist


def test_her_answer_is_transcribed_and_answered_aloud(client, repo):
    res = client.post("/suraksha/watch/voice", json={"audio_base64": wav_clip(), "turn": 1}, headers=DEVICE)
    body = res.json()
    assert body["transcript_in"] == "मैंने चाय पी ली"
    assert body["say"] == "ठीक है अम्मा।" and body["tts"]["audio_base64"]
    speakers = [t["speaker"] for t in repo.recent_turns("amma")]
    assert speakers == ["parent", "suraksha"]  # the same conversation the tablet writes to


def test_a_fall_is_spoken_on_the_wrist(client):
    body = client.post("/suraksha/watch", json={"kind": "fall"}, headers=DEVICE).json()
    assert body["fall"] and "गिर" in body["say"]
    assert body["tts"]["audio_base64"] and body["listen"] is True


def test_voice_needs_the_device_key(client):
    assert client.post("/suraksha/watch/voice", json={"audio_base64": ""}).status_code == 401
    assert (
        client.post("/suraksha/watch/voice", json={"audio_base64": ""}, headers={"x-suraksha-device-key": "no"}).status_code
        == 401
    )


def test_unheard_audio_asks_her_to_repeat(client, monkeypatch):
    import app as app_module

    async def silent(raw, language):
        return Transcript("", "hi-IN", 1.5)

    monkeypatch.setattr(app_module.stt, "transcribe", silent)
    body = client.post("/suraksha/watch/voice", json={"audio_base64": wav_clip()}, headers=DEVICE).json()
    assert body["stt_empty"] is True and body["listen"] is True and body["tts"]["audio_base64"]


@pytest.mark.asyncio
async def test_a_medicine_reminder_is_spoken_on_her_wrist(client, repo):
    from core import clock
    from proactive import reminders

    spec = reminders.ReminderSpec(
        text="बीपी की गोली लेना", kind="time", time_hhmm="09:30", recurrence="daily", category="medicine"
    )
    reminders.create("amma", spec, created_by="test")
    assert await reminders.fire_due(clock.at_local(clock.local_date(), "09:31")) == 1

    pending = client.get("/suraksha/watch/pending", headers=DEVICE).json()["messages"]
    assert [m["kind"] for m in pending] == ["reminder"]
    assert pending[0]["listen"] is True and pending[0]["tts"]["audio_base64"]
    assert client.get("/suraksha/watch/pending", headers=DEVICE).json()["messages"] == []  # claimed once


def test_her_answer_to_a_reminder_reaches_the_companion_with_it(client, repo, calls):
    msg, _ = repo.create_message(
        "amma",
        audience="parent_watch",
        kind="medicine_check",
        title="Did you take it?",
        body="अम्मा, आपने बीपी की गोली ले ली?",
        related_id="medcheck#r1#2026-09-18#watch",
        data={"reminder_id": "r1"},
    )
    client.post("/suraksha/watch/voice", json={"audio_base64": wav_clip(), "turn": 1, "reply_to": msg["id"]}, headers=DEVICE)
    assert calls[-1]["replying_to"]["id"] == msg["id"]

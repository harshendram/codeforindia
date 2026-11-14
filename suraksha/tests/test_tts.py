"""Suraksha's voice: Sarvam speaks, and Polly catches her if it cannot."""

from voice import speech, tts


class FakeResponse:
    def __init__(self, status: int = 200, payload: dict | None = None):
        self.status_code = status
        self._payload = payload if payload is not None else {"audios": ["QUJD"]}
        self.text = "error body"

    def json(self):
        return self._payload


def fake_client(monkeypatch, response, seen: dict | None = None):
    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return False

        async def post(self, url, headers=None, json=None):
            if seen is not None:
                seen.update({"url": url, "headers": headers, "body": json})
            return response

    monkeypatch.setattr(tts.httpx, "AsyncClient", lambda **_kw: FakeClient())


async def test_sarvam_speaks_with_the_bulbul_voice(monkeypatch):
    seen: dict = {}
    monkeypatch.setattr(tts, "TTS_PROVIDER", "sarvam")
    monkeypatch.setattr(tts, "secret", lambda _name: "key")
    fake_client(monkeypatch, FakeResponse(), seen)

    out = await tts.synthesize("नमस्ते अम्मा", "hi-IN")

    assert seen["url"].endswith("/text-to-speech")
    assert seen["body"]["model"] == "bulbul:v3" and seen["body"]["speaker"] == "priya"
    assert seen["body"]["speech_sample_rate"] == 24000 and seen["body"]["pace"] == 1.0
    assert seen["body"]["target_language_code"] == "hi-IN"
    assert seen["body"]["output_audio_codec"] == "mp3"  # wav cost 10s and 186KB per line
    assert out["mime_type"] == "audio/mpeg" and out["audio_base64"] == "QUJD"
    assert out["provider"].startswith("sarvam:")


async def test_a_mixed_sentence_is_sent_as_hindi(monkeypatch):
    seen: dict = {}
    monkeypatch.setattr(tts, "TTS_PROVIDER", "sarvam")
    monkeypatch.setattr(tts, "secret", lambda _name: "key")
    fake_client(monkeypatch, FakeResponse(), seen)

    await tts.synthesize("मैंने medicine ले ली", "en-IN")

    assert seen["body"]["target_language_code"] == "hi-IN"


async def test_polly_catches_a_sarvam_failure(monkeypatch):
    monkeypatch.setattr(tts, "TTS_PROVIDER", "sarvam")
    monkeypatch.setattr(tts, "secret", lambda _name: "key")
    fake_client(monkeypatch, FakeResponse(status=500))

    async def fake_polly(text, language):
        return {
            "audio_base64": "UE9M",
            "mime_type": "audio/mpeg",
            "text": text,
            "language": language,
            "provider": "polly:Kajal:neural",
        }

    monkeypatch.setattr(speech, "synthesize", fake_polly)

    out = await tts.synthesize("नमस्ते", "hi-IN")

    assert out["provider"].startswith("polly:")  # she still has a voice
    assert out["audio_base64"] == "UE9M"


async def test_no_sarvam_key_falls_back_rather_than_going_silent(monkeypatch):
    monkeypatch.setattr(tts, "TTS_PROVIDER", "sarvam")
    monkeypatch.setattr(tts, "secret", lambda _name: "")

    async def fake_polly(text, language):
        return {
            "audio_base64": "UE9M",
            "mime_type": "audio/mpeg",
            "text": text,
            "language": language,
            "provider": "polly:Kajal:generative",
        }

    monkeypatch.setattr(speech, "synthesize", fake_polly)

    out = await tts.synthesize("नमस्ते", "hi-IN")
    assert out["provider"].startswith("polly:")


async def test_polly_can_be_pinned(monkeypatch):
    monkeypatch.setattr(tts, "TTS_PROVIDER", "polly")
    called: list[str] = []

    async def fake_polly(text, language):
        called.append(language)
        return {
            "audio_base64": "UE9M",
            "mime_type": "audio/mpeg",
            "text": text,
            "language": language,
            "provider": "polly:Kajal:generative",
        }

    monkeypatch.setattr(speech, "synthesize", fake_polly)

    await tts.synthesize("hello", "en-IN")
    assert called == ["en-IN"]

"""She is answered in the language she just spoke, and Hinglish stays Hinglish."""

from agents import companion, orchestrator
from agents.schemas import CompanionReply
from voice import language as lang
from voice import stt


def test_sarvam_language_codes_are_normalised():
    assert lang.normalize("hi") == "hi-IN"
    assert lang.normalize("hi_IN") == "hi-IN"
    assert lang.normalize("KN-in") == "kn-IN"
    assert lang.normalize("unknown", "en-IN") == "en-IN"
    assert lang.normalize(None, "hi-IN") == "hi-IN"
    assert lang.normalize("fr-FR", "hi-IN") == "hi-IN"  # nothing Suraksha can speak


def test_kannada_survives_instead_of_becoming_hindi():
    """The old code rewrote every non-hi/en answer to the profile language."""
    assert lang.normalize("kn-IN", "hi-IN") == "kn-IN"


def test_a_mixed_sentence_is_spoken_as_hindi():
    """English inside an Indian voice survives; Hindi inside an English voice does not."""
    assert lang.is_code_mixed("मैंने medicine ले ली")
    assert lang.is_code_mixed("main theek hoon, don't worry")
    assert not lang.is_code_mixed("I am perfectly fine today")
    assert lang.for_tts("en-IN", "मैंने medicine ले ली") == "hi-IN"
    assert lang.for_tts("en-IN", "I am fine") == "en-IN"
    assert lang.for_tts("kn-IN", "ನಾನು ಚೆನ್ನಾಗಿದ್ದೇನೆ") == "kn-IN"


async def test_sarvam_is_asked_for_code_mixed_speech(seeded, monkeypatch):
    """Sarvam's own code-mix mode, which Suraksha was not switching on."""
    sent: dict = {}

    class FakeResponse:
        status_code = 200

        @staticmethod
        def json():
            return {"transcript": "main theek hoon", "language_code": "hi"}

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return False

        async def post(self, url, headers=None, files=None, data=None):
            sent.update(data or {})
            return FakeResponse()

    monkeypatch.setattr(stt, "secret", lambda _name: "key")
    monkeypatch.setattr(stt.httpx, "AsyncClient", lambda **_kw: FakeClient())
    monkeypatch.setattr(stt, "pcm_from_wav", lambda wav: (b"", 16000, 1.2))
    monkeypatch.setattr(stt, "SARVAM_STT_MODE", "codemix")

    out = await stt._sarvam(b"fake", "hi-IN")

    assert sent["language_code"] == "unknown"  # let Sarvam decide
    assert sent["mode"] == "codemix"
    assert out.language == "hi-IN"  # "hi" normalised, not discarded


async def test_the_companion_is_told_which_language_she_used(seeded, repo, monkeypatch):
    heard: list[str | None] = []

    async def fake_respond(parent_id, text, *, investigating, source, reason=None, heard_language=None, closing=False, **_kw):
        heard.append(heard_language)
        return CompanionReply(say="Okay.", language="en-IN"), companion.RunEffects(), type("G", (), {"denied_tools": []})()

    monkeypatch.setattr(companion, "respond", fake_respond)
    await orchestrator.on_parent_turn("amma", "I am fine", source="voice", language="en-IN")

    assert heard == ["en-IN"]


def test_the_prompt_names_the_language_she_spoke():
    rule = companion._lang_rule("hi-IN", "kn-IN")
    assert "Kannada" in rule
    mixed = companion._lang_rule("hi-IN", "hi-IN")
    assert "mix" in mixed.lower()  # Hinglish is not flattened
    assert "Hindi" in companion._lang_rule("hi-IN", None)  # falls back to her profile

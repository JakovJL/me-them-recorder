import numpy as np

from transcribe.params import TranscribeParams


def _params(prompt: str) -> TranscribeParams:
    return TranscribeParams(language=None, initial_prompt=prompt)


class _FakeWhisperModel:
    def __init__(self) -> None:
        self.kwargs = None

    def transcribe(self, audio, **kwargs):
        self.kwargs = kwargs
        return {"segments": []}


def test_whisperx_passes_initial_prompt_when_present():
    from transcribe.whisperx_engine import WhisperXEngine

    engine = WhisperXEngine()
    fake = _FakeWhisperModel()
    engine._model = fake
    engine._ensure_model = lambda params: None

    engine._transcribe_audio(
        np.zeros(16, dtype=np.float32), _params("Familiar terms: Naliahach, Groq.")
    )

    assert fake.kwargs["initial_prompt"] == "Familiar terms: Naliahach, Groq."


def test_whisperx_omits_initial_prompt_when_empty():
    from transcribe.whisperx_engine import WhisperXEngine

    engine = WhisperXEngine()
    fake = _FakeWhisperModel()
    engine._model = fake
    engine._ensure_model = lambda params: None

    engine._transcribe_audio(np.zeros(16, dtype=np.float32), _params(""))

    assert "initial_prompt" not in fake.kwargs


class _FakeTranscriptions:
    def __init__(self) -> None:
        self.kwargs = None

    def create(self, **kwargs):
        self.kwargs = kwargs
        return {"segments": []}


class _FakeAudio:
    def __init__(self) -> None:
        self.transcriptions = _FakeTranscriptions()


class _FakeGroqClient:
    def __init__(self) -> None:
        self.audio = _FakeAudio()


def test_groq_passes_prompt_when_present():
    from transcribe.groq_engine import GroqEngine

    client = _FakeGroqClient()
    GroqEngine()._transcribe_one(
        client, b"payload", _params("Familiar terms: Naliahach."), "chunk.opus", "audio/ogg",
    )

    assert client.audio.transcriptions.kwargs["prompt"] == "Familiar terms: Naliahach."


def test_groq_prompt_is_none_when_empty():
    from transcribe.groq_engine import GroqEngine

    client = _FakeGroqClient()
    GroqEngine()._transcribe_one(
        client, b"payload", _params(""), "chunk.opus", "audio/ogg",
    )

    assert client.audio.transcriptions.kwargs.get("prompt") is None

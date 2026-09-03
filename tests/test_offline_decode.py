from __future__ import annotations

import threading
from pathlib import Path

import numpy as np
import pytest

import transcribe.offline as offline
from live_model_manager import LiveModelError


class ReplayFakeClient:
    """Streams a scripted committed transcript for any feed."""

    def __init__(self, text="привет мир. "):
        self.text = text
        self.fed_ms = 0
        self.loaded = None
        self.begins = []

    def hello(self): ...
    def load_model(self, path, backend):
        self.loaded = path

    def begin(self, stream, language, context_right=None):
        self.begins.append((stream, language, context_right))

    def feed(self, stream, samples):
        self.fed_ms += int(samples.size / 16)  # 16 samples per ms
        chunk = self.text * max(1, samples.size // 16000)
        return {
            "committed": chunk,
            "unstable": "",
            "input_ms": self.fed_ms,
        }

    def finalize(self, stream):
        return {"committed": self.text, "unstable": "", "input_ms": self.fed_ms}

    def unload_model(self): ...


@pytest.fixture
def wired(monkeypatch, tmp_path):
    fake = ReplayFakeClient()
    monkeypatch.setattr(offline, "get_live_runtime_client", lambda: fake)
    monkeypatch.setattr(
        offline, "validate_model", lambda model_id: tmp_path / "model.gguf"
    )
    monkeypatch.setattr(offline, "supports_offline_context", lambda: True)
    return fake


def _audio(seconds=1.0):
    return (np.sin(np.linspace(0.0, 440 * 2 * np.pi, int(16000 * seconds))) * 9000)


def test_decode_replays_both_channels_with_context(monkeypatch, wired, tmp_path):
    monkeypatch.setattr(
        offline, "load_audio_mono", lambda path: _audio(1.0)
    )
    segments = offline.decode_recording(
        {"me": Path("a.opus"), "them": Path("b.opus")},
        "nemotron-3.5-asr-streaming-0.6b-Q8_0",
        "ru",
    )
    assert wired.loaded == tmp_path / "model.gguf"
    assert ("me", "ru-RU", 13) in wired.begins
    assert ("them", "ru-RU", 13) in wired.begins
    assert segments and all(s.speaker in ("me", "them") for s in segments)


def test_decode_drops_context_without_capability(monkeypatch, wired, tmp_path):
    monkeypatch.setattr(offline, "supports_offline_context", lambda: False)
    monkeypatch.setattr(offline, "load_audio_mono", lambda path: _audio(1.0))
    offline.decode_recording(
        {"me": Path("a.opus")}, "nemotron-3.5-asr-streaming-0.6b-Q8_0", "ru"
    )
    assert all(call[2] is None for call in wired.begins)


def test_decode_cancel_raises_between_chunks(monkeypatch, wired, tmp_path):
    monkeypatch.setattr(offline, "load_audio_mono", lambda path: _audio(4.0))
    cancel = threading.Event()
    seen = []

    def progress(fraction):
        seen.append(fraction)
        if len(seen) == 2:
            cancel.set()

    with pytest.raises(offline.OfflineDecodeCancelled):
        offline.decode_recording(
            {"me": Path("a.opus")},
            "nemotron-3.5-asr-streaming-0.6b-Q8_0",
            "ru",
            progress=progress,
            cancel=cancel,
        )


def test_decode_rejects_unknown_model(monkeypatch, wired):
    def reject(model_id):
        raise LiveModelError("not_found", "unknown streaming model")

    monkeypatch.setattr(offline, "validate_model", reject)
    with pytest.raises(offline.OfflineDecodeError, match="not_found"):
        offline.decode_recording(
            {"me": Path("a.opus")}, "not-a-model", "ru"
        )


def test_decode_wraps_runtime_feed_failure(monkeypatch, wired):
    monkeypatch.setattr(offline, "load_audio_mono", lambda path: _audio(1.0))

    class ExplodingClient(ReplayFakeClient):
        def feed(self, stream, samples):
            raise RuntimeError("boom")

    monkeypatch.setattr(
        offline, "get_live_runtime_client", lambda: ExplodingClient()
    )
    with pytest.raises(offline.OfflineDecodeError, match="boom"):
        offline.decode_recording(
            {"me": Path("a.opus")}, "nemotron-3.5-asr-streaming-0.6b-Q8_0", "ru"
        )


def test_decode_wraps_audio_decode_failure(monkeypatch, wired):
    def broken(path):
        raise OSError("cannot decode opus")

    monkeypatch.setattr(offline, "load_audio_mono", broken)
    with pytest.raises(offline.OfflineDecodeError, match="cannot decode opus"):
        offline.decode_recording(
            {"me": Path("a.opus")}, "nemotron-3.5-asr-streaming-0.6b-Q8_0", "ru"
        )

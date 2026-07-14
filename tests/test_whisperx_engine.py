from __future__ import annotations

import os
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from transcribe.params import default_params
from transcribe.whisperx_engine import DeviceChoice, WhisperXEngine


class _FakeModel:
    def __init__(self) -> None:
        self.transcribe_kwargs = None
        self.audio = None

    def transcribe(self, audio, **kwargs):
        self.audio = audio
        self.transcribe_kwargs = kwargs
        return {
            "segments": [
                {"start": 0.25, "end": 1.5, "text": " hello ", "avg_logprob": -0.2}
            ]
        }


def test_whisperx_options_are_passed_at_model_load(monkeypatch, tmp_path):
    captured = {}
    model = _FakeModel()

    def load_model(*args, **kwargs):
        captured.update(kwargs)
        return model

    fake_whisperx = SimpleNamespace(
        load_model=load_model,
        load_audio=lambda _path: np.array([0.01, -0.02], dtype=np.float32),
    )
    monkeypatch.setitem(sys.modules, "whisperx", fake_whisperx)
    monkeypatch.delenv("HF_HOME", raising=False)
    monkeypatch.delenv("TORCH_HOME", raising=False)

    engine = WhisperXEngine(model_size="medium", models_cache=tmp_path)
    engine._device_choice = DeviceChoice("cpu", "int8", "test")
    params = default_params("en")
    segments = engine.transcribe(Path("sample.wav"), params)

    assert captured["language"] == "en"
    assert captured["asr_options"]["beam_size"] == params.beam_size
    assert captured["asr_options"]["no_speech_threshold"] == params.no_speech_threshold
    # WhisperX 3.3.1 transcribe accepts language but not faster-whisper options.
    assert model.transcribe_kwargs == {"language": "en"}
    assert np.max(np.abs(model.audio)) > 0.7
    assert segments[0].text == "hello"
    assert Path(os.environ["HF_HOME"]) == tmp_path

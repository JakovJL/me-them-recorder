from __future__ import annotations

import os
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import soundfile as sf

from transcribe.params import default_params
from audio.io import load_audio_mono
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

    fake_whisperx = SimpleNamespace(load_model=load_model)
    monkeypatch.setitem(sys.modules, "whisperx", fake_whisperx)
    monkeypatch.delenv("HF_HOME", raising=False)
    monkeypatch.delenv("TORCH_HOME", raising=False)
    monkeypatch.delenv("PYANNOTE_CACHE", raising=False)

    audio_path = tmp_path / "sample.wav"
    sf.write(audio_path, np.array([0.01, -0.02] * 800, dtype=np.float32), 16_000)

    engine = WhisperXEngine(model_size="medium", models_cache=tmp_path)
    engine._device_choice = DeviceChoice("cpu", "int8", "test")
    params = default_params("en")
    segments = engine.transcribe(audio_path, params)

    assert captured["language"] == "en"
    assert captured["asr_options"]["beam_size"] == params.beam_size
    assert captured["asr_options"]["no_speech_threshold"] == params.no_speech_threshold
    # WhisperX 3.3.1 transcribe accepts language but not faster-whisper options.
    assert model.transcribe_kwargs == {"language": "en"}
    assert np.max(np.abs(model.audio)) > 0.7
    assert segments[0].text == "hello"
    assert Path(os.environ["HF_HOME"]) == tmp_path
    assert Path(os.environ["TORCH_HOME"]) == tmp_path / "torch"
    assert Path(os.environ["PYANNOTE_CACHE"]) == tmp_path / "hub"


def test_load_audio_mono_decodes_and_resamples_without_external_ffmpeg(
    monkeypatch, tmp_path,
):
    import subprocess

    frames = 4_800
    channel = np.linspace(-0.5, 0.5, frames, dtype=np.float32)
    stereo = np.column_stack((channel, channel * 0.5))
    path = tmp_path / "capture.wav"
    sf.write(path, stereo, 48_000)

    def external_process_forbidden(*args, **kwargs):
        raise AssertionError("WAV decode attempted to launch an external process")

    monkeypatch.setattr(subprocess, "run", external_process_forbidden)

    audio = load_audio_mono(path)

    assert audio.dtype == np.float32
    assert audio.ndim == 1
    assert len(audio) == 1_600
    assert 0.70 < float(np.max(np.abs(audio))) < 0.72


def test_ensure_model_concurrent_loads_exactly_once(monkeypatch, tmp_path):
    import threading
    import time

    load_calls = []
    inside = threading.Event()
    release = threading.Event()

    def slow_load_model(*args, **kwargs):
        load_calls.append(kwargs)
        # Tell the test we're holding _model_lock inside load_model.
        inside.set()
        # Block until the test confirms t2 is queued on the lock.
        release.wait(timeout=2.0)
        return _FakeModel()

    fake_whisperx = SimpleNamespace(load_model=slow_load_model)
    monkeypatch.setitem(sys.modules, "whisperx", fake_whisperx)
    monkeypatch.delenv("HF_HOME", raising=False)
    monkeypatch.delenv("TORCH_HOME", raising=False)

    engine = WhisperXEngine(model_size="small", models_cache=tmp_path)
    engine._device_choice = DeviceChoice("cpu", "int8", "test")

    results = []

    def caller():
        try:
            engine._ensure_model(default_params("en"))
            results.append("ok")
        except Exception as exc:  # noqa: BLE001
            results.append(("err", type(exc).__name__))

    t1 = threading.Thread(target=caller)
    t2 = threading.Thread(target=caller)
    t1.start()
    # Wait until t1 is inside load_model (holding _model_lock).
    assert inside.wait(timeout=2.0)
    t2.start()
    # Give t2 a beat to settle on the lock queue.
    time.sleep(0.1)
    release.set()

    t1.join(timeout=5)
    t2.join(timeout=5)

    assert results == ["ok", "ok"], f"results={results}"
    assert len(load_calls) == 1, (
        f"expected exactly one load_model call, got {len(load_calls)}"
    )


def test_diarizer_load_uses_managed_cache_explicitly(monkeypatch, tmp_path):
    import model_manager

    captured = {}

    class FakePipelineModel:
        def to(self, device):
            captured["device"] = device
            return self

    class FakePipeline:
        @classmethod
        def from_pretrained(cls, repo, **kwargs):
            captured["repo"] = repo
            captured.update(kwargs)
            return FakePipelineModel()

    class FakeDiarizationPipeline:
        pass

    fake_pyannote_audio = SimpleNamespace(Pipeline=FakePipeline)
    fake_torch = SimpleNamespace(device=lambda value: f"device:{value}")
    fake_whisperx = SimpleNamespace(DiarizationPipeline=FakeDiarizationPipeline)
    monkeypatch.setitem(sys.modules, "pyannote.audio", fake_pyannote_audio)
    monkeypatch.setitem(sys.modules, "torch", fake_torch)
    monkeypatch.setitem(sys.modules, "whisperx", fake_whisperx)
    monkeypatch.setattr(model_manager, "is_pyannote_downloaded", lambda cache: True)
    monkeypatch.setattr(model_manager, "offline_hf", lambda *args: _NullContext())
    monkeypatch.setenv("HF_TOKEN", "hf_test")

    engine = WhisperXEngine(models_cache=tmp_path)
    engine._device_choice = DeviceChoice("cpu", "int8", "test")
    diarizer = engine._get_diarizer()

    assert isinstance(diarizer, FakeDiarizationPipeline)
    assert isinstance(diarizer.model, FakePipelineModel)
    assert captured["repo"] == "pyannote/speaker-diarization-3.1"
    assert captured["cache_dir"] == tmp_path / "hub"
    assert captured["use_auth_token"] == "hf_test"
    assert captured["device"] == "device:cpu"


class _NullContext:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

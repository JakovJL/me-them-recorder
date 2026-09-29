from __future__ import annotations

import gc
import os
import sys
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import soundfile as sf

from transcribe.params import default_params
from audio.io import load_audio_mono
from transcribe.types import DiarizationFailure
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


class _TokenizerAwareModel:
    def __init__(self, language: str) -> None:
        # faster-whisper stores the numeric token ID here after construction.
        self.tokenizer = SimpleNamespace(language_code=language, task=50360)
        self.tokenizer_at_call = None

    def transcribe(self, _audio, **kwargs):
        self.tokenizer_at_call = self.tokenizer
        if (
            self.tokenizer is not None
            and kwargs["language"] != self.tokenizer.language_code
        ):
            raise ValueError(f"'{self.tokenizer.task}' is not a valid task")
        return {"segments": []}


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
    # Robust normalization with a 30 dB gain cap produces a peak around 0.633
    # for this input; a range stays stable across libsndfile/soxr minor changes.
    assert 0.62 < float(np.max(np.abs(model.audio))) < 0.65
    assert segments[0].text == "hello"
    assert Path(os.environ["HF_HOME"]) == tmp_path
    assert Path(os.environ["TORCH_HOME"]) == tmp_path / "torch"
    assert Path(os.environ["PYANNOTE_CACHE"]) == tmp_path / "hub"


def test_cached_tokenizer_is_discarded_when_forced_language_changes():
    model = _TokenizerAwareModel("ru")
    engine = WhisperXEngine()
    engine._model = model

    engine._transcribe_audio(np.zeros(160, dtype=np.float32), default_params("en"))

    assert model.tokenizer_at_call is None


def test_cached_tokenizer_is_discarded_for_each_auto_detect_input():
    model = _TokenizerAwareModel("en")
    engine = WhisperXEngine()
    engine._model = model

    engine._transcribe_audio(
        np.zeros(160, dtype=np.float32), default_params("auto")
    )

    assert model.tokenizer_at_call is None


def test_cached_tokenizer_is_reused_for_same_forced_language():
    model = _TokenizerAwareModel("en")
    original_tokenizer = model.tokenizer
    engine = WhisperXEngine()
    engine._model = model

    engine._transcribe_audio(np.zeros(160, dtype=np.float32), default_params("en"))

    assert model.tokenizer_at_call is original_tokenizer


def test_release_auxiliary_models_clears_cuda_alignment_cache(monkeypatch):
    empty_cache_calls = []
    collect_calls = []
    fake_torch = SimpleNamespace(
        cuda=SimpleNamespace(empty_cache=lambda: empty_cache_calls.append(True))
    )
    monkeypatch.setitem(sys.modules, "torch", fake_torch)
    monkeypatch.setattr(gc, "collect", lambda: collect_calls.append(True) or 0)

    engine = WhisperXEngine()
    engine._device_choice = DeviceChoice("cuda", "int8_float16", "test")
    engine._align_model_cache = {
        "en": (object(), {}),
        "ru": (object(), {}),
    }

    engine.release_auxiliary_models()

    assert engine._align_model_cache == {}
    assert collect_calls == [True]
    assert empty_cache_calls == [True]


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
    assert 0.72 < float(np.max(np.abs(audio))) < 0.75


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


def test_ensure_model_emits_loading_stage_only_when_cold(monkeypatch, tmp_path):
    """The stage callback reports loading_model → phase exactly once.

    Loading medium on CPU takes tens of seconds, so the UI must be told the
    model is loading rather than sitting on a motionless "Transcribing…".
    A cached model must stay silent so subsequent live chunks do not flicker
    the phase back and forth.
    """
    fake_whisperx = SimpleNamespace(load_model=lambda *args, **kwargs: _FakeModel())
    monkeypatch.setitem(sys.modules, "whisperx", fake_whisperx)
    monkeypatch.delenv("HF_HOME", raising=False)
    monkeypatch.delenv("TORCH_HOME", raising=False)

    engine = WhisperXEngine(model_size="small", models_cache=tmp_path)
    engine._device_choice = DeviceChoice("cpu", "int8", "test")

    stages: list[str] = []
    engine._ensure_model(default_params("en"), stage=stages.append)
    assert stages == ["loading_model", "transcribing"], stages

    # Warm engine: no re-emission (no phase flicker on later chunks).
    stages.clear()
    engine._ensure_model(default_params("en"), stage=stages.append)
    assert stages == []

    # A non-default phase is passed through after the load; the fused
    # align+diarize entry uses "transcribing" and emits "diarizing" itself
    # later, right before pyannote starts.
    engine._model = None
    stages.clear()
    engine._ensure_model(default_params("en"), stage=stages.append, phase="diarizing")
    assert stages == ["loading_model", "diarizing"], stages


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

    fake_pyannote_audio = SimpleNamespace(Pipeline=FakePipeline)
    fake_torch = SimpleNamespace(device=lambda value: f"device:{value}")
    monkeypatch.setitem(sys.modules, "pyannote.audio", fake_pyannote_audio)
    monkeypatch.setitem(sys.modules, "torch", fake_torch)
    monkeypatch.setattr(model_manager, "is_pyannote_downloaded", lambda cache: True)
    monkeypatch.setattr(model_manager, "offline_hf", lambda *args: nullcontext())
    monkeypatch.setenv("HF_TOKEN", "hf_test")

    engine = WhisperXEngine(models_cache=tmp_path)
    engine._device_choice = DeviceChoice("cpu", "int8", "test")
    diarizer = engine._get_diarizer()

    # The engine owns the wrapper (whisperx 3.8.6 dropped the top-level
    # DiarizationPipeline); the adapted pipeline unwraps the pyannote result.
    assert type(diarizer).__name__ == "_ManagedDiarizer"
    assert isinstance(diarizer._pipeline._pipeline, FakePipelineModel)
    assert captured["repo"] == "pyannote/speaker-diarization-3.1"
    assert captured["cache_dir"] == tmp_path / "hub"
    assert captured["use_auth_token"] == "hf_test"
    assert captured["device"] == "device:cpu"


def test_align_and_diarize_passes_full_result_to_whisperx(monkeypatch, tmp_path):
    """WhisperX expects a result dict, not the nested segment list."""
    import audio.io

    aligned = {
        "segments": [
            {"start": 0.0, "end": 1.0, "text": " hello ", "avg_logprob": -0.2}
        ]
    }
    seen = {}

    def assign_word_speakers(diarized, transcript_result):
        seen["diarized"] = diarized
        seen["result"] = transcript_result
        transcript_result["segments"][0]["speaker"] = "SPEAKER_01"
        return transcript_result

    fake_whisperx = SimpleNamespace(
        align=lambda *args, **kwargs: aligned,
        assign_word_speakers=assign_word_speakers,
    )
    monkeypatch.setitem(sys.modules, "whisperx", fake_whisperx)
    monkeypatch.setattr(
        audio.io,
        "load_audio_mono",
        lambda path: np.zeros(160, dtype=np.float32),
    )

    class FakeDiarizer:
        def __call__(self, audio, **kwargs):
            seen["max_speakers"] = kwargs.get("max_speakers")
            return "diarized-frame"

    engine = WhisperXEngine(models_cache=tmp_path)
    engine._device_choice = DeviceChoice("cpu", "int8", "test")
    engine._ensure_model = lambda params, stage=None, phase="transcribing": None
    engine._transcribe_model = lambda audio, params: {
        "language": "en",
        "segments": [{"start": 0.0, "end": 1.0, "text": "hello"}],
    }
    engine._get_align_model = lambda language: (object(), {})
    engine._get_diarizer = lambda: FakeDiarizer()

    segments = engine.align_and_diarize(
        tmp_path / "call.wav",
        default_params("en"),
        max_speakers=2,
    )

    assert seen["result"] is aligned
    assert seen["diarized"] == "diarized-frame"
    assert seen["max_speakers"] == 2
    assert segments[0].speaker == "SPEAKER_01"


def _fused_pass_harness(monkeypatch, tmp_path, *, free_vram_bytes, diarizer):
    """Wire an engine for align_and_diarize with fake ASR/align steps.

    ``_free_vram_bytes`` is the seam under test: the fused pass must hand the
    device to pyannote when the hot ASR + alignment residency would make the
    diarizer spill into shared memory.
    """
    import audio.io

    aligned = {
        "segments": [
            {"start": 0.0, "end": 1.0, "text": "hello", "avg_logprob": -0.2}
        ]
    }
    fake_whisperx = SimpleNamespace(
        align=lambda *args, **kwargs: aligned,
        assign_word_speakers=lambda diarized, result: result,
    )
    monkeypatch.setitem(sys.modules, "whisperx", fake_whisperx)
    monkeypatch.setattr(
        audio.io,
        "load_audio_mono",
        lambda path: np.zeros(160, dtype=np.float32),
    )

    engine = WhisperXEngine(models_cache=tmp_path)
    engine._device_choice = DeviceChoice("cuda", "int8_float16", "test")
    engine._model = object()
    engine._align_model_cache = {"en": (object(), {})}
    engine._free_vram_bytes = lambda: free_vram_bytes
    ensure_calls = []

    def fake_ensure(params, stage=None, phase="transcribing"):
        ensure_calls.append((stage, phase))
        engine._model = object()

    engine._ensure_model = fake_ensure
    engine._transcribe_model = lambda audio, params: {
        "language": "en",
        "segments": [{"start": 0.0, "end": 1.0, "text": "hello"}],
    }
    engine._get_align_model = lambda language: (object(), {})
    engine._get_diarizer = lambda: diarizer
    return engine, ensure_calls


def test_fused_pass_releases_vram_to_pyannote_when_tight(monkeypatch, tmp_path):
    observed = {}

    class RecordingDiarizer:
        def __call__(self, audio, **kwargs):
            observed["model"] = engine._model
            observed["align_cache"] = dict(engine._align_model_cache)
            return "diarized-frame"

    engine, ensure_calls = _fused_pass_harness(
        monkeypatch, tmp_path,
        free_vram_bytes=512 * 1024 ** 2,
        diarizer=RecordingDiarizer(),
    )
    stages = []
    engine.align_and_diarize(
        tmp_path / "room.wav", default_params("en"), stage=stages.append,
    )

    assert observed["model"] is None, "ASR residency must not survive into pyannote"
    assert observed["align_cache"] == {}, "alignment must be released before pyannote"
    assert stages == ["diarizing"]
    assert ensure_calls[0][1] == "transcribing", ensure_calls
    assert ensure_calls[1] == (None, "transcribing"), ensure_calls
    assert engine._model is not None, "ASR must be re-warmed after diarization"
    assert engine._align_model_cache == {}


def test_fused_pass_keeps_asr_hot_when_vram_is_ample(monkeypatch, tmp_path):
    observed = {}

    class RecordingDiarizer:
        def __call__(self, audio, **kwargs):
            observed["model"] = engine._model
            observed["align_cache"] = dict(engine._align_model_cache)
            return "diarized-frame"

    engine, ensure_calls = _fused_pass_harness(
        monkeypatch, tmp_path,
        free_vram_bytes=8 * 1024 ** 3,
        diarizer=RecordingDiarizer(),
    )
    engine.align_and_diarize(tmp_path / "room.wav", default_params("en"))

    assert observed["model"] is not None
    assert set(observed["align_cache"]) == {"en"}
    assert len(ensure_calls) == 1, ensure_calls
    assert set(engine._align_model_cache) == {"en"}


def test_fused_pass_rewarms_asr_even_when_diarization_fails(monkeypatch, tmp_path):
    class BoomDiarizer:
        def __call__(self, audio, **kwargs):
            raise RuntimeError("CUDA error: out of memory")

    engine, ensure_calls = _fused_pass_harness(
        monkeypatch, tmp_path,
        free_vram_bytes=512 * 1024 ** 2,
        diarizer=BoomDiarizer(),
    )
    with pytest.raises(DiarizationFailure):
        engine.align_and_diarize(tmp_path / "room.wav", default_params("en"))

    assert len(ensure_calls) == 2, ensure_calls
    assert engine._model is not None
    assert engine._align_model_cache == {}

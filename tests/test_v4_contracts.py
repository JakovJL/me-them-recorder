"""Compatibility-contract tests for the Local Runtime v4 stack migration.

These pin the four adaptation points the v4 spike identified:

1. The diarization model line is pyannote community-1 (pyannote 4.0.7 aliases
   speaker-diarization-3.1 to it; the classic 3.1 pipeline is EOL there).
2. pyannote 4's Pipeline.from_pretrained takes ``token=``, not the removed
   ``use_auth_token=``.
3. pyannote 4 returns a DiarizeOutput whose turn source is
   ``exclusive_speaker_diarization``; the classic bare-Annotation shape must
   keep working (runtime and worker load in lockstep, and tests fake both).
4. The runtime smoke imports what the v4 stack actually ships: pyannoteai-sdk
   replaces the dropped speechbrain transitive dependency.
"""
from __future__ import annotations

import sys
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

import diarize.pyannote_diar as pyannote_diar
import model_manager
from transcribe.whisperx_engine import DeviceChoice, WhisperXEngine
from diarize.merge import SpeakerTurn


# --- 1. catalog: community-1 is the diarization model line -----------------


def test_pyannote_repos_include_community1(monkeypatch):
    """On the installed v4 stack community-1 is a hard requirement."""
    monkeypatch.setattr(model_manager, "pyannote_stack_major", lambda: 4)
    assert "pyannote/speaker-diarization-community-1" in model_manager.required_pyannote_repos()


def test_pyannote_repos_v3_install_excludes_community1(monkeypatch):
    """A v3 install never loads community-1 (no alias) — it must not be gated."""
    monkeypatch.setattr(model_manager, "pyannote_stack_major", lambda: 3)
    repos = model_manager.required_pyannote_repos()
    assert "pyannote/speaker-diarization-community-1" not in repos


def test_pyannote_stack_major_parses_installed_version(monkeypatch):
    monkeypatch.setattr(model_manager, "_STACK_MAJOR_CACHE", None)
    monkeypatch.setattr(
        "importlib.metadata.version", lambda _name: "4.0.7"
    )
    assert model_manager.pyannote_stack_major() == 4

    def boom(_name):
        raise RuntimeError("no metadata")

    monkeypatch.setattr("importlib.metadata.version", boom)
    monkeypatch.setattr(model_manager, "_STACK_MAJOR_CACHE", None)
    assert model_manager.pyannote_stack_major() == 3


def test_pyannote_catalog_entry_points_at_community1():
    info = model_manager.find_model("pyannote-3.1")
    assert info is not None
    assert info.repo == "pyannote/speaker-diarization-community-1"


# --- 2. pyannote 4 token= contract ------------------------------------------


def test_pyannote_download_fetches_community1_repo(monkeypatch, tmp_path):
    """The managed download on a v4 stack fetches community-1 as well."""
    monkeypatch.setattr(model_manager, "pyannote_stack_major", lambda: 4)
    from test_model_manager import _patch_requests, _tree

    state = _patch_requests(
        monkeypatch,
        _Resp(payload={"sha": "rev1"}),
        _tree([("config.yaml", 2)]),
        [b"py"],
    )

    model_manager.download_model("pyannote-3.1", token="hf_x", cache=tmp_path)

    urls = [u for u, _ in state["get"]]
    assert any("speaker-diarization-community-1" in u for u in urls), urls


class _Resp:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


# --- 3. DiarizeOutput unwrap (dual shape) ------------------------------------


def test_pyannote_diarize_unwraps_diarize_output(monkeypatch, tmp_path):
    """pyannote 4 wraps turns in DiarizeOutput.exclusive_speaker_diarization."""
    captured = {}

    class FakeTensor:
        def __init__(self, samples):
            self.samples = samples

        def unsqueeze(self, axis):
            assert axis == 0
            return self

    class FakeAnnotation:
        def itertracks(self, yield_label=False):
            assert yield_label is True
            yield SimpleNamespace(start=0.0, end=1.0), None, "SPEAKER_00"

    class FakeDiarizeOutput:
        exclusive_speaker_diarization = FakeAnnotation()

    def pipeline(audio, **kwargs):
        captured.update(audio=audio, kwargs=kwargs)
        return FakeDiarizeOutput()

    monkeypatch.setattr(
        pyannote_diar,
        "load_pipeline",
        lambda: SimpleNamespace(pipeline=pipeline),
    )
    monkeypatch.setattr(
        "audio.io.load_audio_mono",
        lambda path, normalize: np.zeros(16000, dtype=np.float32),
    )
    monkeypatch.setitem(
        sys.modules,
        "torch",
        SimpleNamespace(from_numpy=lambda samples: FakeTensor(samples)),
    )

    turns = pyannote_diar.diarize(
        tmp_path / "meeting.opus", min_speakers=1, max_speakers=2,
    )

    assert captured["kwargs"] == {"min_speakers": 1, "max_speakers": 2}
    assert turns == [SpeakerTurn(0.0, 1.0, "SPEAKER_00")]


def test_pyannote_load_pipeline_uses_token_kwarg(monkeypatch, tmp_path):
    """pyannote 4 removed use_auth_token; the load must pass token=."""
    captured = {}

    class FakePipeline:
        # Signature mirrors pyannote 4.0.7 (token=, no use_auth_token=).
        @classmethod
        def from_pretrained(cls, repo, token=None, cache_dir=None):
            captured["repo"] = repo
            captured["token"] = token
            captured["cache_dir"] = cache_dir
            return SimpleNamespace(to=lambda device: None)

    fake_pyannote_audio = SimpleNamespace(Pipeline=FakePipeline)
    fake_torch = SimpleNamespace(
        device=lambda value: f"device:{value}",
        cuda=SimpleNamespace(is_available=lambda: False),
    )
    monkeypatch.setitem(sys.modules, "pyannote.audio", fake_pyannote_audio)
    monkeypatch.setitem(sys.modules, "torch", fake_torch)
    monkeypatch.setattr(model_manager, "is_pyannote_downloaded", lambda cache: True)
    monkeypatch.setattr(model_manager, "offline_hf", lambda *args: nullcontext())
    monkeypatch.setattr(pyannote_diar, "_CACHE", None)

    pyannote_diar.load_pipeline(use_token="hf_test")

    # The load goes through the stable 3.1 name; pyannote 4.0.7 resolves the
    # alias to community-1 internally (verified in the v4 spike).
    assert captured["repo"] == "pyannote/speaker-diarization-3.1"
    assert captured["token"] == "hf_test"
    assert "use_auth_token" not in captured


def test_pyannote_diarize_accepts_bare_annotation(monkeypatch, tmp_path):
    """Backward shape: a bare Annotation (3.x-style fake) still works."""
    class FakeTensor:
        def __init__(self, samples):
            self.samples = samples

        def unsqueeze(self, axis):
            return self

    class FakeAnnotation:
        def itertracks(self, yield_label=False):
            yield SimpleNamespace(start=2.0, end=3.5), None, "SPEAKER_01"

    def pipeline(audio, **kwargs):
        return FakeAnnotation()

    monkeypatch.setattr(
        pyannote_diar,
        "load_pipeline",
        lambda: SimpleNamespace(pipeline=pipeline),
    )
    monkeypatch.setattr(
        "audio.io.load_audio_mono",
        lambda path, normalize: np.zeros(16000, dtype=np.float32),
    )
    monkeypatch.setitem(
        sys.modules,
        "torch",
        SimpleNamespace(from_numpy=lambda samples: FakeTensor(samples)),
    )

    turns = pyannote_diar.diarize(tmp_path / "meeting.opus")
    assert turns == [SpeakerTurn(2.0, 3.5, "SPEAKER_01")]


# --- engine._get_diarizer: token= + community-1 ------------------------------


def test_engine_diarizer_loads_community1_with_token_kwarg(monkeypatch, tmp_path):
    captured = {}

    class FakePipelineModel:
        def to(self, device):
            return self

    class FakePipeline:
        # Signature mirrors pyannote 4.0.7 (token=, no use_auth_token=).
        @classmethod
        def from_pretrained(cls, repo, token=None, cache_dir=None):
            captured["repo"] = repo
            captured["token"] = token
            captured["cache_dir"] = cache_dir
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
    monkeypatch.setattr(model_manager, "offline_hf", lambda *args: nullcontext())
    monkeypatch.setenv("HF_TOKEN", "hf_test")

    engine = WhisperXEngine(models_cache=tmp_path)
    engine._device_choice = DeviceChoice("cpu", "int8", "test")
    diarizer = engine._get_diarizer()

    assert isinstance(diarizer, FakeDiarizationPipeline)
    # The whisperx wrapper holds the adapter; the adapted pipeline unwraps
    # DiarizeOutput (pyannote 4) before whisperx iterates it.
    adapter = diarizer.model
    assert type(adapter).__name__ == "_DiarizeOutputAdapter"
    assert isinstance(adapter._pipeline, FakePipelineModel)
    # Stable 3.1 name at the load site; pyannote 4.0.7 aliases it to
    # community-1 internally (verified in the v4 spike).
    assert captured["repo"] == "pyannote/speaker-diarization-3.1"
    assert captured["cache_dir"] == tmp_path / "hub"
    assert captured["token"] == "hf_test"


# --- 4. runtime smoke + spec track the real v4 dependency set ----------------


def test_runtime_worker_smoke_imports_pyannoteai_not_speechbrain():
    root = Path(__file__).resolve().parent.parent
    text = (root / "local_runtime_worker.py").read_text(encoding="utf-8")
    assert "import pyannoteai" in text
    assert "import speechbrain" not in text


def test_local_runtime_spec_collects_pyannoteai_not_speechbrain():
    root = Path(__file__).resolve().parent.parent
    text = (root / "packaging" / "LocalRuntime.spec").read_text(encoding="utf-8")
    assert '"pyannoteai"' in text
    assert '"speechbrain"' not in text

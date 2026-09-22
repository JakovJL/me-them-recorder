from __future__ import annotations

import json
import threading
from pathlib import Path

import pytest

import config as config_module
from audio import devices
from audio.capture import CapturedStream, Chunk


def captured_stream(label: str = "me", chunks: list[Chunk] | None = None) -> CapturedStream:
    device = devices.DeviceInfo(
        index=0, name="mock", hostapi="MME",
        max_input_channels=1, max_output_channels=0,
        default_sample_rate=config_module.CAPTURE_SAMPLE_RATE, is_loopback=False,
    )
    stream = CapturedStream(
        label=label, device=device,
        sample_rate=config_module.CAPTURE_SAMPLE_RATE,
        channels=config_module.CAPTURE_CHANNELS,
    )
    stream.chunks = list(chunks or [])
    return stream


class ImmediateThread:
    def __init__(self, target, **kwargs):
        self.target = target

    def start(self):
        self.target()


class DeferredThread:
    def __init__(self, target, **kwargs):
        self.target = target

    def start(self):
        pass


@pytest.fixture()
def immediate_threads(monkeypatch):
    import gui.web_api as web_api
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)


@pytest.fixture()
def deferred_threads(monkeypatch):
    import gui.web_api as web_api
    monkeypatch.setattr(web_api.threading, "Thread", DeferredThread)


def make_whisper_cache(cache, size: str, payload: bytes = b"x" * 10, *, marker: bool = True):
    import model_manager

    cache = Path(cache)
    repo = model_manager.whisper_cache_dir(cache, size)
    snap = repo / "snapshots" / "rev1"
    snap.mkdir(parents=True, exist_ok=True)
    (snap / "model.bin").write_bytes(payload)
    (snap / "config.json").write_bytes(b"{}")
    (snap / "tokenizer.json").write_bytes(b"{}")
    (snap / "vocabulary.json").write_bytes(b"{}")
    refs = repo / "refs"
    refs.mkdir(exist_ok=True)
    (refs / "main").write_text("rev1", encoding="utf-8")
    if marker:
        files = [
            {"path": p.relative_to(snap).as_posix(), "size": p.stat().st_size}
            for p in snap.rglob("*") if p.is_file()
        ]
        (repo / model_manager.COMPLETE_MARKER).write_text(
            json.dumps({"version": 1, "commit": "rev1", "files": files}),
            encoding="utf-8",
        )
    return repo


@pytest.fixture(autouse=True)
def _no_real_settings_saves(monkeypatch):
    """No test persists through the real ``gui.web_api.save``.

    One unpatched bridge test is enough to write its in-memory snapshot —
    usually a fresh ``Settings()`` from a ``__new__``-built helper — over
    the developer's live settings.json. That is exactly how Custom API
    profiles, ``me_name``, and the global glossary were silently deleted
    twice (2026-09-21 and 2026-09-22) while the app was running. The stub
    is now the suite-wide default; a test that needs the real ``save``
    re-patches it explicitly (a test-level monkeypatch applies after this
    fixture and wins).
    """
    import gui.web_api as web_api

    monkeypatch.setattr(web_api, "save", lambda settings: None)

from __future__ import annotations

import functools
import inspect
import json
import threading
import urllib.request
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


class FakeStreamResponse:
    """A urlopen response that yields byte lines and supports ``read()``."""

    def __init__(self, lines: list[bytes], headers: dict | None = None):
        self._lines = list(lines)
        self._index = 0
        self.headers = headers or {}

    def __iter__(self):
        return self

    def __next__(self):
        if self._index >= len(self._lines):
            raise StopIteration
        line = self._lines[self._index]
        self._index += 1
        return line

    def read(self):
        data = b"".join(self._lines[self._index:])
        self._index = len(self._lines)
        return data

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class ReadOnlyResponse:
    """A blocking-path response: only ``read()`` exists."""

    def __init__(self, body: bytes, headers: dict | None = None):
        self._body = body
        self.headers = headers or {}

    def read(self):
        return self._body

    def __iter__(self):
        raise AssertionError("legacy blocking path must not iterate lines")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def install_urlopen(monkeypatch, responses, *, module=None):
    """Queue urlopen outcomes; each call captures payload, timeout, headers.

    Patches ``urllib.request.urlopen``; pass ``module`` to patch its
    ``_urlopen`` instead (the Custom API transport's indirection).
    """
    calls: list[dict] = []
    pending = list(responses)

    def fake_urlopen(request, timeout=None):
        body = json.loads(request.data.decode("utf-8"))
        calls.append({
            "payload": body,
            "timeout": timeout,
            "headers": dict(request.headers),
        })
        outcome = pending.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    def fake_cancellable_open(request, timeout, scope, direct=False):
        # Cancel-aware transports open through core's socket-scoped seam.
        return fake_urlopen(request, timeout)

    from analysis import core as analysis_core

    monkeypatch.setattr(analysis_core, "_cancellable_open", fake_cancellable_open)
    if module is not None:
        monkeypatch.setattr(module, "_urlopen", fake_urlopen)
    else:
        monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    return calls


@pytest.fixture()
def isolated_output_dir(tmp_path):
    """Per-test stand-in for the real ``output/`` history directory.

    Both the suite-wide redirect below and the isolation regression tests in
    ``tests/test_output_isolation.py`` use this directory, so a test can prove
    a write landed in the sandbox instead of the developer's profile.
    """
    path = tmp_path / "output"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _redirect_default_out_dir(func, out_dir):
    """Force ``out_dir`` to ``out_dir`` when the caller does not pass one."""
    signature = inspect.signature(func)

    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        bound = signature.bind_partial(*args, **kwargs)
        if bound.arguments.get("out_dir") is None:
            bound.arguments["out_dir"] = out_dir
        return func(*bound.args, **bound.kwargs)

    return wrapper


@pytest.fixture(autouse=True)
def _no_real_output_writes(monkeypatch, isolated_output_dir):
    """No test writes transcripts/analysis into the developer's real output/.

    ``output.py`` writers default ``out_dir`` to ``OUTPUT_DIR`` bound at import
    time, and the bridge auto-save paths (``_auto_save_draft``,
    ``_auto_save_transcript``, ``save_outputs``, analysis autosave) call them
    without an explicit directory. Unprotected tests therefore dropped
    pseudo-meetings (``meeting``, ``meeting_x``, ``rec_2``, ``meeting_left``)
    with their sidecars into the developer's real history — the same class of
    incident as the settings-save leak ``_no_real_settings_saves`` guards.
    Every writer is wrapped to substitute the sandbox directory when the
    caller passes no ``out_dir``; a test-level monkeypatch applies after this
    fixture and still wins. The ``list_saved_meetings`` reader is wrapped the
    same way: its default ``out_dir`` is also bound at import time, so without
    the redirect any test calling it bare read the developer's real history —
    the hidden real-disk dependency that kept a stale setup-plan assertion
    green on lived-in machines and red on clean checkouts (BUG-005).
    ``gui.web_api`` binds its own ``OUTPUT_DIR`` at import and the mixins read
    it as ``_root.OUTPUT_DIR`` (``clear_recordings`` protects real draft stems
    from it), so it is redirected too: a draft in the developer's history sent
    the recordings-cleanup test down a branch its stub never supported
    (BUG-048).
    """
    import gui.web_api as web_api
    import output as output_module

    monkeypatch.setattr(config_module, "OUTPUT_DIR", isolated_output_dir)
    monkeypatch.setattr(web_api, "OUTPUT_DIR", isolated_output_dir)
    for name in (
        "write_both",
        "write_analysis",
        "write_qa_history",
        "write_interview_session",
        "append_interview_trace",
        "export_markdown",
        "delete_saved_meeting",
        "delete_saved_analysis",
        "delete_saved_questions",
        "save_meeting_title",
        "save_transcription_metadata",
        "stamp_recording_metadata",
        "list_saved_meetings",
        "search_saved_meetings",
        "load_meeting_title",
        "load_meeting_link",
        "save_meeting_link",
        "load_folder_record",
        "save_folder_record",
    ):
        monkeypatch.setattr(
            output_module,
            name,
            _redirect_default_out_dir(
                getattr(output_module, name), isolated_output_dir
            ),
        )


@pytest.fixture(autouse=True)
def _no_real_sharing(monkeypatch, tmp_path):
    """No test makes meeting folders for real or touches the desktop.

    The folder worker would outlive its test, the clipboard and Explorer
    belong to the developer. A test of the worker calls its steps itself, and
    the thread through ``_share_start.__wrapped__``.
    """
    from gui.webapi import share

    def refuse(*args):
        raise AssertionError("a test reached the developer's desktop")

    monkeypatch.setattr(share, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(share.ShareMixin, "_share_start",
                        functools.wraps(share.ShareMixin._share_start)(lambda self: None))
    for name in ("set_clipboard_files", "reveal_in_explorer", "open_in_explorer", "ask_for_folder"):
        monkeypatch.setattr(share, name, refuse)


@pytest.fixture(autouse=True)
def _no_real_device_watcher(monkeypatch):
    """No test looks at the developer's real sound devices from a thread.

    Opening the level meter or starting a recording starts the watcher
    (``gui.webapi.audio_devices``), which would outlive the test. A test of
    the thread itself calls ``_audio_devices_watch.__wrapped__``.
    """
    from gui.webapi.audio_devices import AudioDevicesMixin

    real = AudioDevicesMixin._audio_devices_watch
    monkeypatch.setattr(AudioDevicesMixin, "_audio_devices_watch",
                        functools.wraps(real)(lambda self: None))


@pytest.fixture(autouse=True)
def _no_real_microphone_follower(monkeypatch):
    """No test asks the developer's Windows which microphone is used.

    Every opened microphone stream starts a thread that does
    (``audio.mic_follow``); a test of it supplies its own ``windows``.
    """
    from audio import mic_follow

    def refuse():
        raise OSError("not in tests")

    monkeypatch.setattr(mic_follow, "windows", refuse)
    monkeypatch.setattr(mic_follow, "_windows_failed", False)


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

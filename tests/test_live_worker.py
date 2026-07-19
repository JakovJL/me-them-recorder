"""Tests for the live-transcription worker wired into ``gui.web_api``.

Engines, ``collect_chunk_samples``, and ``transcribe_live_chunk`` are mocked
so the suite stays network/model-free. The focus is the bridge contract the
Stage 2 worker relies on: draining cadence, segment accumulation, partial
events, and harvest-on-stop semantics.
"""
from __future__ import annotations

import queue
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest

import gui.web_api as web_api
from audio.capture import CapturedStream, Chunk, SessionState
from audio import devices
import config as config_module
from settings import Settings
from transcribe.types import Segment


# -- helpers ---------------------------------------------------------------


def _captured_stream(label: str = "me", chunks: list[Chunk] | None = None) -> CapturedStream:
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


def _make_api(monkeypatch) -> "web_api.WebApi":
    api = web_api.WebApi.__new__(web_api.WebApi)
    api.settings = Settings()
    api.session = None
    api._events = queue.Queue()
    api._transcribe_state_lock = threading.Lock()
    api._transcribing = False
    api._analyzing = False
    api._asking_question = False
    api._saving_recording = False
    api._closing = False
    api._last_segments = []
    api._last_segments_raw = []
    api._last_stem = ""
    api._last_mode = "call"
    api._last_wavs = {}
    api._openrouter_key = ""
    api._hf_key = ""
    api._groq_key = ""
    api._capture_warning = ""
    api._recording_stem = ""
    api._recording_stop_lock = threading.Lock()
    api._settings_save_lock = threading.Lock()
    api._live_running = False
    api._live_attempted = False
    api._live_thread = None
    api._live_stop_event = None
    api._live_segments = []
    api._live_segments_lock = threading.Lock()
    return api


class _FakeEngine:
    def __init__(self) -> None:
        self.calls = 0

    def transcribe_array(self, samples, *args, **kwargs):
        self.calls += 1
        return [Segment(0.0, 1.0, "zhivoy tekst", speaker=None, confidence=0.9)]


class _RecordingSession:
    """Minimal RecordingSession stand-in for the live worker."""

    def __init__(self, chunks_per_channel: int = 2) -> None:
        buzz = np.zeros(480, dtype=np.int16) + 1000
        chunks = [
            Chunk(t_start=i * 0.01, t_end=(i + 1) * 0.01, samples=buzz)
            for i in range(chunks_per_channel)
        ]
        self.mic = SimpleNamespace(stream=_captured_stream("me", chunks=list(chunks)))
        self.loopback = SimpleNamespace(stream=_captured_stream("them", chunks=list(chunks)))
        self.state = SessionState.RECORDING

    def stop(self) -> None:
        self.state = SessionState.STOPPED

    def elapsed(self) -> float:
        return 5.0

    def streams(self):
        return [self.mic.stream, self.loopback.stream]


# -- setters ---------------------------------------------------------------


def test_set_live_transcription_persists_and_emits(monkeypatch):
    api = _make_api(monkeypatch)
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)

    api.set_live_transcription(True)
    assert api.settings.live_transcription is True
    events = api.poll()
    assert any(
        e["kind"] == "settings" and e["payload"].get("live_transcription") is True
        for e in events
    )


def test_set_live_chunk_seconds_clamps_and_persists(monkeypatch):
    api = _make_api(monkeypatch)
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)

    api.set_live_chunk_seconds(15)
    assert api.settings.live_chunk_seconds == 15
    api.set_live_chunk_seconds(0.1)  # below floor
    assert api.settings.live_chunk_seconds == 1.0
    api.set_live_chunk_seconds("bad")  # non-numeric -> warning, no change
    assert api.settings.live_chunk_seconds == 1.0
    assert any(e["kind"] == "warn" for e in api.poll())


def test_live_settings_rejected_while_recording(monkeypatch):
    api = _make_api(monkeypatch)
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api.set_live_transcription(True)
    assert api.settings.live_transcription is True

    api.session = object()  # non-None => configuration locked
    api.set_live_transcription(False)
    assert api.settings.live_transcription is True  # unchanged


# -- worker pieces ---------------------------------------------------------


def test_live_drain_once_accumulates_and_emits_partial(monkeypatch):
    api = _make_api(monkeypatch)
    session = _RecordingSession()
    fake_engine = _FakeEngine()
    monkeypatch.setattr(
        "transcribe.engine_pool.get_engine", lambda key, model=None: fake_engine
    )

    api.session = session
    me_next, them_next = api._live_drain_once(
        session, fake_engine, "local", None, "stem", 0, 0
    )

    # Both channels drained once; windows concatenated, indices advanced.
    assert me_next == 2 and them_next == 2
    assert len(api._live_segments) == 2  # one segment per channel
    events = api.poll()
    partial = [e for e in events if e["kind"] == "partial"]
    assert partial
    assert partial[-1]["payload"][2] == "call"
    assert len(partial[-1]["payload"][1]) == 2


def test_live_drain_once_skips_when_no_new_audio(monkeypatch):
    api = _make_api(monkeypatch)
    session = _RecordingSession(chunks_per_channel=0)
    fake_engine = _FakeEngine()
    monkeypatch.setattr(
        "transcribe.engine_pool.get_engine", lambda key, model=None: fake_engine
    )

    api.session = session
    me_next, them_next = api._live_drain_once(
        session, fake_engine, "local", None, "stem", 0, 0
    )

    assert me_next == 0 and them_next == 0
    assert api._live_segments == []
    assert api.poll() == []


def test_harvest_live_transcript_joins_and_emits_done(monkeypatch):
    api = _make_api(monkeypatch)
    session = _RecordingSession()
    api._live_attempted = True
    api._live_segments = [
        Segment(1.0, 2.0, "b", speaker="them"),
        Segment(0.0, 1.0, "a", speaker="me"),
    ]

    api._harvest_live_transcript(session, "meeting_x", "call")
    events = api.poll()

    # Segments sorted by start; published as the transcript.
    assert [s.start for s in api._last_segments] == [0.0, 1.0]
    assert api._has_transcript is True
    assert api._transcription_state == "ready"
    done = [e for e in events if e["kind"] == "done"]
    assert done and done[0]["payload"][0] == "meeting_x"
    assert any(e["kind"] == "transcription_state" for e in events)


def test_run_live_loops_and_stops_on_request(monkeypatch):
    api = _make_api(monkeypatch)
    session = _RecordingSession()
    fake_engine = _FakeEngine()
    monkeypatch.setattr(
        "transcribe.engine_pool.get_engine", lambda key, model=None: fake_engine
    )
    api.settings.live_transcription = True
    api.settings.live_chunk_seconds = 0.1
    api.session = session

    api._start_live_worker("meeting_live")
    assert api._live_running is True

    # Let a couple of cadence ticks run, then request stop.
    time.sleep(0.35)
    api._live_running = False
    api._live_stop_event.set()
    api._live_thread.join(timeout=5)

    assert api._live_running is False
    assert len(api._live_segments) > 0
    assert any(e["kind"] == "partial" for e in api.poll())


def test_run_live_exits_when_session_gone(monkeypatch):
    api = _make_api(monkeypatch)
    fake_engine = _FakeEngine()
    monkeypatch.setattr(
        "transcribe.engine_pool.get_engine", lambda key, model=None: fake_engine
    )
    # No session -> worker warms engine then returns immediately.
    api.session = None

    api._start_live_worker("stem")
    api._live_thread.join(timeout=5)

    assert api._live_running is False


# -- stop_recording integration -------------------------------------------


def test_stop_recording_harvests_live_and_skips_full_pipeline(monkeypatch):
    api = _make_api(monkeypatch)
    session = _RecordingSession()
    monkeypatch.setattr(
        "audio.io.save_session",
        lambda streams, stem, out_dir=None: {
            "me": "me.wav", "them": "them.wav",
        },
    )
    started = []
    monkeypatch.setattr(
        api, "_start_transcription",
        lambda *a, **k: started.append(a) or True,
    )

    api.session = session
    api._recording_stem = "meeting_live"
    api._live_attempted = True
    api._live_segments = [Segment(0.0, 1.0, "zhivoy", speaker="me")]

    result = api.stop_recording()

    assert result["ok"] is True
    # Full post-stop pipeline must NOT run when live was attempted.
    assert started == []
    events = api.poll()
    assert any(e["kind"] == "done" for e in events)
    assert api._last_segments == [Segment(0.0, 1.0, "zhivoy", speaker="me")]


def test_stop_recording_runs_full_pipeline_without_live(monkeypatch):
    api = _make_api(monkeypatch)
    session = _RecordingSession()
    monkeypatch.setattr(
        "audio.io.save_session",
        lambda streams, stem, out_dir=None: {
            "me": "me.wav", "them": "them.wav",
        },
    )
    started = []
    monkeypatch.setattr(
        api, "_start_transcription",
        lambda *a, **k: started.append(a) or True,
    )

    api.session = session
    api._recording_stem = "meeting_plain"
    api._live_attempted = False

    result = api.stop_recording()

    assert result["ok"] is True
    assert len(started) == 1  # full pipeline ran

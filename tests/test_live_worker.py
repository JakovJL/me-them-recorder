"""Tests for the live-transcription worker wired into ``gui.web_api``.

Engines, ``collect_chunk_samples``, and ``transcribe_live_chunk`` are mocked
so the suite stays network/model-free. The focus is the bridge contract the
Stage 2 worker relies on: draining cadence, segment accumulation, partial
events, and draft-to-final post-stop semantics.
"""
from __future__ import annotations

import queue
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest

import gui.web_api as web_api
from audio.capture import Chunk, SessionState
from conftest import DeferredThread, ImmediateThread, captured_stream
from settings import Settings
from transcribe.params import default_params
from transcribe.types import DiarizationFailure, Segment


# -- helpers ---------------------------------------------------------------


def _make_api(monkeypatch) -> "web_api.WebApi":
    api = web_api.WebApi.__new__(web_api.WebApi)
    api.settings = Settings()
    api.session = None
    api._events = queue.Queue()
    api._transcribe_state_lock = threading.Lock()
    api._content_gen = 0
    api._transcribing = False
    api._transcription_state = "idle"
    api._analyzing = False
    api._analysis_state = "idle"
    api._analysis_error = ""
    api._last_analysis = None
    api._asking_question = False
    api._question_state = "idle"
    api._question_error = ""
    api._question_history = []
    api._saving_recording = False
    api._closing = False
    api._last_segments = []
    api._last_segments_raw = []
    api._last_transcript_is_draft = False
    api._has_transcript = False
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
    api._gen = 0
    api._gen_lock = threading.Lock()
    api._live_running = False
    api._live_attempted = False
    api._live_thread = None
    api._live_stop_event = None
    api._live_segments = []
    api._live_segments_lock = threading.Lock()
    api._check_required_models_ready = lambda *args, **kwargs: None
    return api


class _FakeEngine:
    def __init__(self) -> None:
        self.calls = 0

    def transcribe_array(self, samples, *args, **kwargs):
        self.calls += 1
        stage = kwargs.get("stage")
        if self.calls == 1 and stage is not None:
            # A cold local engine reports the loading phase on the first chunk.
            stage("loading_model")
            stage("transcribing")
        return [Segment(0.0, 1.0, "zhivoy tekst", speaker=None, confidence=0.9)]


class _RecordingSession:
    """Minimal RecordingSession stand-in for the live worker."""

    def __init__(self, chunks_per_channel: int = 2) -> None:
        buzz = np.zeros(480, dtype=np.int16) + 1000
        chunks = [
            Chunk(t_start=i * 0.01, t_end=(i + 1) * 0.01, samples=buzz)
            for i in range(chunks_per_channel)
        ]
        self.mic = SimpleNamespace(stream=captured_stream("me", chunks=list(chunks)))
        self.loopback = SimpleNamespace(stream=captured_stream("them", chunks=list(chunks)))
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
    api._live_running = True
    me_next, them_next = api._live_drain_once(
        session, fake_engine, "local", default_params(), "stem", 0, 0
    )

    # Both channels drained once; windows concatenated, indices advanced.
    assert me_next == 2 and them_next == 2
    assert len(api._live_segments) == 2  # one segment per channel
    events = api.poll()
    partial = [e for e in events if e["kind"] == "partial"]
    assert partial
    assert partial[-1]["payload"][2] == "call"
    assert len(partial[-1]["payload"][1]) == 2


def test_late_live_drain_keeps_draft_without_emitting_partial(monkeypatch):
    api = _make_api(monkeypatch)
    session = _RecordingSession()
    fake_engine = _FakeEngine()
    api.session = session
    api._live_running = False

    api._live_drain_once(session, fake_engine, "local", default_params(), "stem", 0, 0)

    assert len(api._live_segments) == 2
    assert all(event["kind"] != "partial" for event in api.poll())


def test_live_and_final_calls_are_serialized_on_shared_engine(tmp_path):
    from transcribe.engine_pool import clear_engine_cache
    from transcribe.live import transcribe_live_chunk
    from transcribe.params import default_params
    from transcribe.pipeline import transcribe_call

    clear_engine_cache()
    live_entered = threading.Event()
    release_live = threading.Event()
    final_entered = threading.Event()

    class ProbeEngine:
        def __init__(self):
            self.active = 0
            self.max_active = 0
            self.array_calls = 0
            self.lock = threading.Lock()

        def _enter(self):
            with self.lock:
                self.active += 1
                self.max_active = max(self.max_active, self.active)

        def _leave(self):
            with self.lock:
                self.active -= 1

        def transcribe_array(self, samples, params, progress=None, stage=None):
            self._enter()
            try:
                self.array_calls += 1
                if self.array_calls == 1:
                    live_entered.set()
                    release_live.wait(timeout=5)
                return []
            finally:
                self._leave()

        def transcribe(self, path, params, progress=None, stage=None):
            self._enter()
            try:
                final_entered.set()
                return []
            finally:
                self._leave()

    engine = ProbeEngine()
    params = default_params("en")
    samples = np.full(4_800, 1_000, dtype=np.int16)
    live_thread = threading.Thread(
        target=transcribe_live_chunk,
        kwargs={
            "me_samples": samples,
            "them_samples": samples,
            "me_offset": 0.0,
            "them_offset": 0.0,
            "engine_key": "local",
            "params": params,
            "engine": engine,
        },
    )
    final_thread = threading.Thread(
        target=transcribe_call,
        kwargs={
            "me_wav": tmp_path / "me.wav",
            "them_wav": tmp_path / "them.wav",
            "engine_key": "local",
            "params": params,
            "engine": engine,
        },
    )

    live_thread.start()
    assert live_entered.wait(timeout=2)
    final_thread.start()
    assert not final_entered.wait(timeout=0.2)
    release_live.set()
    live_thread.join(timeout=5)
    final_thread.join(timeout=5)

    assert not live_thread.is_alive()
    assert not final_thread.is_alive()
    assert final_entered.is_set()
    assert engine.max_active == 1
    clear_engine_cache()


def test_live_drain_once_skips_when_no_new_audio(monkeypatch):
    api = _make_api(monkeypatch)
    session = _RecordingSession(chunks_per_channel=0)
    fake_engine = _FakeEngine()
    monkeypatch.setattr(
        "transcribe.engine_pool.get_engine", lambda key, model=None: fake_engine
    )

    api.session = session
    me_next, them_next = api._live_drain_once(
        session, fake_engine, "local", default_params(), "stem", 0, 0
    )

    assert me_next == 0 and them_next == 0
    assert api._live_segments == []
    assert [e for e in api.poll() if e["kind"] != "admission"] == []


def test_start_transcription_publishes_live_draft_before_final_worker(monkeypatch):
    api = _make_api(monkeypatch)
    draft = [
        Segment(1.0, 2.0, "b", speaker="them"),
        Segment(0.0, 1.0, "a", speaker="me"),
    ]
    draft.sort(key=lambda segment: segment.start)

    monkeypatch.setattr(web_api.threading, "Thread", DeferredThread)
    monkeypatch.setattr("credentials.activate_tokens", lambda *args: None)

    started = api._start_transcription(
        {"me": "me.wav", "them": "them.wav"},
        "meeting_x",
        mode_key="call",
        draft_segments=draft,
        reuse_cached_engine=True,
    )
    events = api.poll()

    assert started is True
    assert [s.start for s in api._last_segments] == [0.0, 1.0]
    assert api._last_transcript_is_draft is True
    assert api._has_transcript is True
    assert api._transcription_state == "running"
    done = [e for e in events if e["kind"] == "done"]
    assert done and done[0]["payload"][0] == "meeting_x"
    assert done[0]["payload"][3] == {"draft": True, "finalizing": True}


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

    # Wait past the one-second minimum cadence so at least one partial is
    # emitted while recording is still active, then request stop.
    time.sleep(1.2)
    api._live_running = False
    api._live_stop_event.set()
    api._live_thread.join(timeout=5)

    assert api._live_running is False
    assert len(api._live_segments) > 0
    assert any(e["kind"] == "partial" for e in api.poll())


def test_run_live_publishes_loading_stage_for_cold_engine(monkeypatch):
    """A cold engine's warmup must reach the UI as transcription_stage events.

    Without this the LIVE drawer would sit on "Waiting for the first speech
    fragments…" for the whole model load on a slow CPU.
    """
    api = _make_api(monkeypatch)
    session = _RecordingSession()
    monkeypatch.setattr(
        "transcribe.engine_pool.get_engine", lambda key, model=None: _FakeEngine()
    )
    api.settings.live_transcription = True
    api.settings.live_chunk_seconds = 0.1
    api.session = session

    api._start_live_worker("meeting_live")
    time.sleep(1.2)
    api._live_running = False
    api._live_stop_event.set()
    api._live_thread.join(timeout=5)

    stages = [
        e["payload"] for e in api.poll() if e["kind"] == "transcription_stage"
    ]
    assert "loading_model" in stages, stages
    assert "transcribing" in stages, stages


def test_run_live_publishes_processing_and_streaming_phases(monkeypatch):
    """The worker must tell the drawer when a chunk's inference is in flight.

    The processing → streaming transition is the drawer's heartbeat: on a
    slow CPU the elapsed counter counts up while a chunk transcribes, so a
    pause between partials does not look like the app hung.
    """
    api = _make_api(monkeypatch)
    session = _RecordingSession()
    monkeypatch.setattr(
        "transcribe.engine_pool.get_engine", lambda key, model=None: _FakeEngine()
    )
    api.settings.live_transcription = True
    api.settings.live_chunk_seconds = 0.1
    api.session = session

    api._start_live_worker("meeting_live")
    time.sleep(1.2)
    api._live_running = False
    api._live_stop_event.set()
    api._live_thread.join(timeout=5)

    phases = [
        e["payload"] for e in api.poll() if e["kind"] == "live_state"
    ]
    assert "processing" in phases, phases
    assert "streaming" in phases, phases
    # Phases alternate strictly: processing before streaming, never twice in
    # a row without the other in between.
    for before, after in zip(phases, phases[1:]):
        assert before != after, f"consecutive duplicate phase: {phases}"


def test_live_start_does_not_impersonate_the_final_transcription(monkeypatch):
    """Live has its own state (`live_state` / `live_delta`).

    Emitting `transcription_state=running` at live start hid the meeting-meta
    fields in the right sidebar and locked view navigation for the whole live
    recording (the final pass emits its own running state after Stop).
    """
    api = _make_api(monkeypatch)
    api.settings.live_transcription = True
    api.session = _RecordingSession()
    monkeypatch.setattr(web_api.threading, "Thread", DeferredThread)

    api._start_live_worker("meeting_live")
    events = api.poll()

    assert not any(e["kind"] == "transcription_state" for e in events), events
    assert any(
        e["kind"] == "has_transcript" and e["payload"] is False for e in events
    ), "the stale transcript state is still cleared at live start"


def test_streaming_worker_uses_short_yield_after_audio_drain(monkeypatch, tmp_path):
    """A drained streaming batch must not pay the old 100-ms polling tax."""
    api = _make_api(monkeypatch)
    api.settings.live_transcription_method = "streaming"
    api._live_gen = 1
    api.session = SimpleNamespace(
        state=SessionState.RECORDING,
        mic=SimpleNamespace(stream=captured_stream("me", chunks=[])),
        loopback=SimpleNamespace(stream=captured_stream("them", chunks=[])),
        elapsed=lambda: 0.0,
    )
    model_path = tmp_path / "model.gguf"
    model_path.write_bytes(b"model")
    api._live_validated_model = (api.settings.live_streaming_model, model_path)

    class StopSignal:
        def __init__(self):
            self.waits = []

        def wait(self, timeout):
            self.waits.append(timeout)
            return False

    signal = StopSignal()
    api._live_stop_event = signal
    drains = []

    def drain(_session, _coordinator, me_start, them_start):
        drains.append((me_start, them_start))
        if len(drains) == 1:
            # Simulate one available audio snapshot, then let the worker
            # leave the loop and perform its final drain.
            api._live_running = False
            return me_start + 1, them_start + 1
        return me_start, them_start

    api._streaming_drain_once = drain

    class FakeCoordinator:
        def __init__(self, _client, _emit, *, generation, enable_live_gate=False):
            self.generation = generation
            self._segments = []
            self.backend_info = {}

        @property
        def segments(self):
            return list(self._segments)

        @property
        def model_backend(self):
            return ""

        def lag_seconds(self, **_kwargs):
            return 0.0

        def start(self, _path, *, backend, language, context_right=0):
            pass

        def finalize(self):
            return []

        def abort(self):
            pass

    monkeypatch.setattr("transcribe.streaming.StreamingCoordinator", FakeCoordinator)
    monkeypatch.setattr(
        "live_runtime_client.get_live_runtime_client",
        lambda: object(),
    )

    api._live_running = True
    api._run_streaming_live("meeting_live")

    assert drains == [(0, 0), (1, 1)]
    assert signal.waits == [0.01]


@pytest.mark.parametrize("supported,expected", [(True, 13), (False, 0)])
def test_streaming_live_selects_context_right_from_manifest(
    monkeypatch, tmp_path, supported, expected
):
    """The live worker gates R=13 on the installed manifest, not native hello.

    ``_run_streaming_live`` must pass ``context_right=13`` when
    ``live_runtime_manager.supports_offline_context()`` is true and ``0``
    for a legacy runtime. The fake native's hello advertises no
    capabilities (livefix3), so a 13 here proves the manifest mock decided —
    not hello. The worker must still reach its normal exit in both cases.
    """
    from transcribe.streaming import BATCH_MS, LIVE_CONTEXT_RIGHT

    assert LIVE_CONTEXT_RIGHT == 13
    assert BATCH_MS == 320  # the feed cadence this path keeps

    api = _make_api(monkeypatch)
    api.settings.live_transcription_method = "streaming"
    api._live_gen = 1
    api.session = SimpleNamespace(
        state=SessionState.RECORDING,
        mic=SimpleNamespace(stream=captured_stream("me", chunks=[])),
        loopback=SimpleNamespace(stream=captured_stream("them", chunks=[])),
        elapsed=lambda: 0.0,
    )
    model_path = tmp_path / "model.gguf"
    model_path.write_bytes(b"model")
    api._live_validated_model = (api.settings.live_streaming_model, model_path)

    class FakeNative:
        def __init__(self):
            self.hello_calls = 0

        def hello(self):
            self.hello_calls += 1
            return {}  # livefix3: no offline-context advertisement

    class StopSignal:
        def wait(self, _timeout):
            api._live_running = False
            return False

    api._live_stop_event = StopSignal()
    api._streaming_drain_once = lambda _session, _coordinator, me, them: (me, them)

    seen: dict = {}
    finalized: list[bool] = []

    class FakeCoordinator:
        def __init__(self, client, _emit, *, generation, enable_live_gate=False):
            self._client = client
            self.generation = generation
            self._segments = []
            self.backend_info = {}
            client.hello()

        @property
        def segments(self):
            return list(self._segments)

        @property
        def model_backend(self):
            return ""

        def lag_seconds(self, **_kwargs):
            return 0.0

        def start(self, _path, *, backend, language, context_right=0):
            seen["backend"] = backend
            seen["language"] = language
            seen["context_right"] = context_right

        def finalize(self):
            finalized.append(True)
            return []

        def abort(self):
            pass

    monkeypatch.setattr("transcribe.streaming.StreamingCoordinator", FakeCoordinator)
    native = FakeNative()
    monkeypatch.setattr(
        "live_runtime_client.get_live_runtime_client", lambda: native,
    )
    monkeypatch.setattr(
        "live_runtime_manager.supports_offline_context",
        lambda *args, **kwargs: supported,
    )

    api._live_running = True
    api._run_streaming_live("meeting_live")

    assert seen["context_right"] == expected
    assert seen["context_right"] == (LIVE_CONTEXT_RIGHT if supported else 0)
    assert seen["backend"] == "auto"
    assert seen["language"] == api.settings.language
    assert native.hello_calls >= 1
    assert finalized == [True], "the worker must reach its final drain"
    assert api._live_running is False
    assert api._live_stop_event is None
    assert getattr(api, "_live_failed", False) is False
    assert not any(e["kind"] == "warn" for e in api.poll())


def test_streaming_drain_bounded_interleaves_both_channels_without_loss(monkeypatch):
    """Bounded slices alternate ME/THEM with no missing or duplicated audio."""
    from audio.capture import Chunk

    api = _make_api(monkeypatch)
    frames, count = 480, 40
    me_chunks = [
        Chunk(
            t_start=i * frames / 48_000, t_end=(i + 1) * frames / 48_000,
            samples=np.full((frames, 1), 1000 + i, dtype=np.int16),
        )
        for i in range(count)
    ]
    them_chunks = [
        Chunk(
            t_start=i * frames / 48_000, t_end=(i + 1) * frames / 48_000,
            samples=np.full((frames, 1), 2000 + i, dtype=np.int16),
        )
        for i in range(count)
    ]
    session = SimpleNamespace(
        mic=SimpleNamespace(stream=captured_stream("me", chunks=list(me_chunks))),
        loopback=SimpleNamespace(stream=captured_stream("them", chunks=list(them_chunks))),
    )
    session.mic.stream.sample_rate = 48_000
    session.loopback.stream.sample_rate = 48_000

    fed: dict[str, list[np.ndarray]] = {"me": [], "them": []}

    class RecordingCoordinator:
        def feed(self, stream_id, samples, _rate, *, timeline_start):
            fed[stream_id].append(np.asarray(samples, dtype=np.int16).reshape(-1).copy())

    coordinator = RecordingCoordinator()
    me_start = them_start = 0
    seen: list[tuple[int, int]] = []
    for _ in range(10):
        seen.append((me_start, them_start))
        me_start, them_start = api._streaming_drain_once(
            session, coordinator, me_start, them_start,
        )
        # Both channels advance together: neither backlog monopolizes the loop.
        if (me_start, them_start) == seen[-1]:
            break
    assert (me_start, them_start) == (count, count)
    # Indices never go backwards or skip: every chunk consumed exactly once
    # (the trailing no-progress poll that ends the loop is not a step).
    steps = list(zip(seen, seen[1:])) + [(seen[-1], (me_start, them_start))]
    progressing = [
        (before, after) for before, after in steps if after != before
    ]
    assert progressing, "bounded drains must make progress"
    for (before_me, before_them), (after_me, after_them) in progressing:
        assert after_me >= before_me and after_them >= before_them
        assert after_me > before_me and after_them > before_them
    for stream_id, chunks in (("me", me_chunks), ("them", them_chunks)):
        joined = np.concatenate(fed[stream_id]) if fed[stream_id] else np.zeros(0, dtype=np.int16)
        assert joined.shape == (count * frames,)
        for index in range(count):
            window = joined[index * frames:(index + 1) * frames]
            base = 1000 if stream_id == "me" else 2000
            assert np.all(window == base + index)


def test_streaming_drain_steps_over_capture_gap_before_feeding(monkeypatch):
    """A bounded slice stops at a capture gap and the coordinator advances over
    the gap before the next samples, so later ME speech keeps its real time
    (BUG-098). Contiguous THEM audio is unaffected."""
    from audio.capture import Chunk

    api = _make_api(monkeypatch)
    frames, count, gap_at, gap_s = 480, 40, 10, 2.5
    block = frames / 48_000
    me_chunks = []
    for i in range(count):
        start = i * block + (gap_s if i >= gap_at else 0.0)
        me_chunks.append(Chunk(
            t_start=start, t_end=start + block,
            samples=np.full((frames, 1), 1000 + i, dtype=np.int16),
        ))
    them_chunks = [
        Chunk(
            t_start=i * block, t_end=(i + 1) * block,
            samples=np.full((frames, 1), 2000 + i, dtype=np.int16),
        )
        for i in range(count)
    ]
    session = SimpleNamespace(
        mic=SimpleNamespace(stream=captured_stream("me", chunks=list(me_chunks))),
        loopback=SimpleNamespace(stream=captured_stream("them", chunks=list(them_chunks))),
    )
    session.mic.stream.sample_rate = 48_000
    session.loopback.stream.sample_rate = 48_000
    calls: list[tuple] = []

    class RecordingCoordinator:
        def feed(self, stream_id, samples, _rate, *, timeline_start):
            values = np.asarray(samples, dtype=np.int16).reshape(-1)
            calls.append(("feed", stream_id, timeline_start, values.copy()))

        def feed_gap(self, stream_id, seconds):
            calls.append(("gap", stream_id, seconds))

    coordinator = RecordingCoordinator()
    me_start = them_start = 0
    while True:
        new = api._streaming_drain_once(session, coordinator, me_start, them_start)
        if new == (me_start, them_start):
            break
        me_start, them_start = new
    assert (me_start, them_start) == (count, count)

    me_calls = [call for call in calls if call[1] == "me"]
    gaps = [call for call in me_calls if call[0] == "gap"]
    assert gaps == [("gap", "me", pytest.approx(gap_s))]
    gap_index = me_calls.index(gaps[0])
    after = me_calls[gap_index + 1]
    assert after[0] == "feed"
    assert after[2] == pytest.approx(me_chunks[gap_at].t_start)
    assert after[3][0] == 1000 + gap_at
    # No ME slice before the gap reaches past it.
    for call in me_calls[:gap_index]:
        assert int(call[3][-1]) < 1000 + gap_at
    assert not any(call[0] == "gap" for call in calls if call[1] == "them")
    joined = np.concatenate([call[3] for call in me_calls if call[0] == "feed"])
    assert joined.shape == (count * frames,)


def test_mic_drops_keep_live_speech_on_real_time(monkeypatch, tmp_path):
    """End to end over the BUG-098 path: a mic that loses one buffer in ten
    for a minute still gets its speech placed at the real moment by capture
    resync → bounded drain → gated coordinator. Before the fix the line
    landed ~5 s early (10 % of 50 s)."""
    from audio import devices
    from audio.capture import RecordingSession
    from test_live_streaming import _GateScriptClient, _gated

    api = _make_api(monkeypatch)
    mic = devices.DeviceInfo(
        index=1, name="mic", hostapi="MME", max_input_channels=1,
        max_output_channels=0, default_sample_rate=48000.0,
    )
    stereo_mix = devices.DeviceInfo(
        index=2, name="Stereo Mix", hostapi="WASAPI", max_input_channels=2,
        max_output_channels=0, default_sample_rate=48000.0, is_loopback=True,
    )
    session = RecordingSession(mic, stereo_mix)
    session.state = SessionState.RECORDING
    session.t0 = 100.0
    session.mic._active = True
    session.loopback._active = True
    clock = {"now": 100.0}
    monkeypatch.setattr("audio.capture.time.monotonic", lambda: clock["now"])

    frames, rate = 1024, 48_000
    block = frames / rate
    speech_at, speech_len = 50.0, 0.4
    silence = np.zeros((frames, 1), dtype=np.int16)
    tone = (np.sin(np.arange(frames) * 0.1) * 2000).astype(np.int16).reshape(-1, 1)
    for index in range(1, int(60.0 / block) + 1):
        clock["now"] = 100.0 + index * block
        block_start = (index - 1) * block
        voiced = speech_at <= block_start < speech_at + speech_len
        if index % 10:
            session.mic._record_samples(tone if voiced else silence, frames)
        session.loopback._record_samples(np.zeros((frames, 2), dtype=np.int16), frames)
    assert session.mic.stream.gap_seconds > 5.0

    client = _GateScriptClient({"me": ["", "", "hi"] + ["hi"] * 10, "them": []})
    coordinator = _gated(tmp_path, client)
    me_start = them_start = 0
    while True:
        new = api._streaming_drain_once(session, coordinator, me_start, them_start)
        if new == (me_start, them_start):
            break
        me_start, them_start = new
    segments = coordinator.finalize()

    (line,) = [item for item in segments if item.speaker == "me"]
    assert line.text == "hi"
    # Resync threshold (0.5 s) plus one recognizer batch of onset granularity.
    assert abs(line.start - speech_at) < 1.0


@pytest.mark.parametrize("total", [3, 10001])
def test_streaming_stop_drains_to_exhaustion(monkeypatch, tmp_path, total):
    """After Stop the worker repeats bounded drains until nothing remains.

    The final drain has no pass cap: a finite frozen backlog of any length
    must be exhausted (a 10000-pass cap stranded long meetings). The mock
    backlog is index-only (no audio arrays) so the 10001-slice case stays
    cheap. Generation/session guards are re-checked every pass.
    """
    api = _make_api(monkeypatch)
    api.settings.live_transcription_method = "streaming"
    api._live_gen = 1
    api.session = SimpleNamespace(
        state=SessionState.RECORDING,
        mic=SimpleNamespace(stream=captured_stream("me", chunks=[])),
        loopback=SimpleNamespace(stream=captured_stream("them", chunks=[])),
        elapsed=lambda: 0.0,
    )
    session = api.session
    model_path = tmp_path / "model.gguf"
    model_path.write_bytes(b"model")
    api._live_validated_model = (api.settings.live_streaming_model, model_path)

    class StopSignal:
        def wait(self, _timeout):
            return False

    api._live_stop_event = StopSignal()
    drains: list[tuple[int, int]] = []

    def drain(_session, _coordinator, me_start, them_start):
        drains.append((me_start, them_start))
        assert _session is session
        if len(drains) == 1:
            # Leave the live loop with most of the backlog still undrained.
            api._live_running = False
            return me_start + 1, them_start + 1
        if me_start < total:
            return me_start + 1, them_start + 1
        return me_start, them_start

    api._streaming_drain_once = drain

    class FakeCoordinator:
        def __init__(self, _client, _emit, *, generation, enable_live_gate=False):
            self.generation = generation
            self._segments = []
            self.backend_info = {}

        @property
        def segments(self):
            return list(self._segments)

        @property
        def model_backend(self):
            return ""

        def lag_seconds(self, **_kwargs):
            return 0.0

        def start(self, _path, *, backend, language, context_right=0):
            pass

        def finalize(self):
            return []

        def abort(self):
            pass

    monkeypatch.setattr("transcribe.streaming.StreamingCoordinator", FakeCoordinator)
    monkeypatch.setattr(
        "live_runtime_client.get_live_runtime_client", lambda: object(),
    )

    api._live_running = True
    api._run_streaming_live("meeting_live")

    # One live-loop pass plus exhaustion to (total, total): progressing
    # final passes and one confirming no-progress pass. A single final drain
    # would have stranded most of the backlog; a pass cap would strand the
    # 10001-slice backlog.
    assert drains[0] == (0, 0)
    assert drains[-1] == (total, total)
    assert len(drains) == total + 1
    assert api._live_gen == 1
    assert api.session is session


def test_streaming_worker_publishes_lag_and_start_conditions(monkeypatch, tmp_path, caplog):
    """A Nemotron session must report how far behind it is and what it ran on."""
    api = _make_api(monkeypatch)
    api.settings.live_transcription_method = "streaming"
    api.settings.live_streaming_model = "nemotron-3.5-asr-streaming-0.6b-Q4_K_M"
    api._live_gen = 1
    api.session = SimpleNamespace(
        state=SessionState.RECORDING,
        mic=SimpleNamespace(stream=captured_stream("me", chunks=[SimpleNamespace(t_end=0.1)])),
        loopback=SimpleNamespace(stream=captured_stream("them", chunks=[])),
        elapsed=lambda: 0.0,
    )
    model_path = tmp_path / "model.gguf"
    model_path.write_bytes(b"model")
    api._live_validated_model = (api.settings.live_streaming_model, model_path)

    class StopSignal:
        def wait(self, _timeout):
            api._live_running = False
            return False

    api._live_stop_event = StopSignal()
    api._streaming_drain_once = lambda session, coordinator, me, them: (me, them)
    monkeypatch.setattr(api, "_power_plugged", staticmethod(lambda: True))

    class FakeCoordinator:
        def __init__(self, client, _emit, *, generation, enable_live_gate=False):
            self.client = client
            self.generation = generation
            self._segments = []
            self.backend_info = {"backend": "cpu", "architecture": "parakeet"}

        @property
        def segments(self):
            return list(self._segments)

        @property
        def model_backend(self):
            return "cpu"

        def lag_seconds(self, **_kwargs):
            return 12.5

        def start(self, _path, *, backend, language, context_right=0):
            pass

        def finalize(self):
            return []

        def abort(self):
            pass

    monkeypatch.setattr("transcribe.streaming.StreamingCoordinator", FakeCoordinator)
    monkeypatch.setattr(
        "live_runtime_client.get_live_runtime_client",
        lambda: SimpleNamespace(applied_cpu_affinity=0x55),
    )

    api._live_running = True
    with caplog.at_level("INFO", logger="gui.web_api"):
        api._run_streaming_live("meeting_live")

    events = api.poll()
    lag = [ev["payload"] for ev in events if ev["kind"] == "live_lag"]
    # The worker reports the lag while running and clears it on the way out, so
    # a stale value cannot greet the next recording.
    assert 12.5 in lag
    assert lag[-1] == 0.0
    # The backend facts are a log line, not a bridge event: no frontend
    # consumer exists, so the JSON queue must not carry a dead payload.
    assert not any(ev["kind"] == "live_backend" for ev in events)
    loaded = [
        record.message
        for record in caplog.records
        if "streaming model loaded" in record.message
    ]
    assert loaded and "backend=cpu" in loaded[0]
    assert "local_engine_resident=False" in loaded[0]
    # The mask the sidecar actually runs on (BUG-047), not the requested one.
    assert "cpu_affinity=0x55" in loaded[0]
    # One number per recording, so a session's lag can be checked against what
    # the user actually saw in the drawer.
    assert any(
        "streaming lag peak=12.5s final=12.5s" in record.message
        for record in caplog.records
    ), "the session must log its measured lag"


def test_streaming_failure_before_first_sample_publishes_no_lag(
    monkeypatch, tmp_path
):
    """A worker that never measured lag must not publish 0.0 as a reading.

    ``live_lag`` drives an always-visible drawer strip; a failed start used to
    emit 0.0 from the finally block, claiming "caught up" behind the error.
    """
    api = _make_api(monkeypatch)
    api.settings.live_transcription_method = "streaming"
    api._live_gen = 1
    api.session = SimpleNamespace(
        state=SessionState.RECORDING,
        mic=SimpleNamespace(stream=captured_stream("me", chunks=[])),
        loopback=SimpleNamespace(stream=captured_stream("them", chunks=[])),
        elapsed=lambda: 0.0,
    )
    model_path = tmp_path / "model.gguf"
    model_path.write_bytes(b"model")
    api._live_validated_model = (api.settings.live_streaming_model, model_path)

    class FailingCoordinator:
        def __init__(self, _client, _emit, *, generation, enable_live_gate=False):
            self.generation = generation
            self.backend_info = {}

        @property
        def segments(self):
            return []

        def start(self, *_args, **_kwargs):
            raise RuntimeError("runtime missing")

        def finalize(self):
            return []

        def abort(self):
            pass

    monkeypatch.setattr(
        "transcribe.streaming.StreamingCoordinator", FailingCoordinator
    )
    monkeypatch.setattr(
        "live_runtime_client.get_live_runtime_client", lambda: object()
    )

    api._live_running = True
    api._run_streaming_live("meeting_live")

    events = api.poll()
    assert any(ev["kind"] == "warn" for ev in events), "the failure is reported"
    assert not any(ev["kind"] == "live_lag" for ev in events), (
        "no reading may be published before the first sample"
    )


def test_power_plugged_maps_the_os_status(monkeypatch):
    """The frozen app ships no psutil; the OS API is the only source left.

    A silently missing dependency made this diagnostic report ``None`` on
    every recording. Patch the OS call itself so the mapping (AC / battery /
    unknown) is pinned without depending on the host's actual power state.
    """
    import ctypes

    class FakeKernel32:
        def __init__(self, ac_line_status):
            self.ac_line_status = ac_line_status

        def GetSystemPowerStatus(self, status_ref):
            status_ref._obj.ACLineStatus = self.ac_line_status
            return 1

    for raw, expected in ((1, True), (0, False), (255, None)):
        monkeypatch.setattr(
            ctypes,
            "windll",
            SimpleNamespace(kernel32=FakeKernel32(raw)),
            raising=False,
        )
        assert web_api.WebApi._power_plugged() is expected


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


def test_stop_recording_publishes_live_draft_and_runs_full_pipeline(monkeypatch):
    api = _make_api(monkeypatch)
    api.settings.post_stop_transcription = "auto_improve"
    session = _RecordingSession()
    monkeypatch.setattr(
        "audio.io.save_session",
        lambda streams, stem, out_dir=None, audio_format=None: {
            "me": "me.wav", "them": "them.wav",
        },
    )
    started = []
    monkeypatch.setattr(
        api, "_start_transcription",
        lambda *a, **k: started.append((a, k)) or True,
    )
    committed = []
    monkeypatch.setattr(
        api, "_commit_quick_transcript",
        lambda *a, **k: committed.append((a, k)) or True,
    )

    api.session = session
    api._recording_stem = "meeting_live"
    api._live_attempted = True
    api._live_segments = [Segment(0.0, 1.0, "zhivoy", speaker="me")]

    result = api.stop_recording()

    assert result["ok"] is True
    assert len(committed) == 1
    assert len(started) == 1
    args, kwargs = started[0]
    assert args[:2] == (
        {"me": "me.wav", "them": "them.wav"},
        "meeting_live",
    )
    assert kwargs["draft_segments"] == [
        Segment(0.0, 1.0, "zhivoy", speaker="me")
    ]
    assert kwargs["reuse_cached_engine"] is True
    assert kwargs["preserved_quality"] == "quick"


def test_stop_recording_runs_full_pipeline_without_live(monkeypatch):
    api = _make_api(monkeypatch)
    session = _RecordingSession()
    monkeypatch.setattr(
        "audio.io.save_session",
        lambda streams, stem, out_dir=None, audio_format=None: {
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


def test_final_success_replaces_draft_and_reuses_warmed_engine(monkeypatch):
    api = _make_api(monkeypatch)
    draft = [Segment(0.0, 1.0, "draft", speaker="me")]
    final = [Segment(0.0, 2.0, "final", speaker="me")]
    warmed_engine = object()
    seen = {}

    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)
    monkeypatch.setattr("credentials.activate_tokens", lambda *args: None)
    monkeypatch.setattr(
        "transcribe.fallback.probe_cloud",
        lambda engine: SimpleNamespace(ok=True, reason=""),
    )
    monkeypatch.setattr(
        "transcribe.engine_pool.get_engine",
        lambda engine, model=None: warmed_engine,
    )

    def transcribe_call(*args, **kwargs):
        seen["engine"] = kwargs["engine"]
        return final

    monkeypatch.setattr("transcribe.pipeline.transcribe_call", transcribe_call)

    assert api._start_transcription(
        {"me": "me.wav", "them": "them.wav"},
        "meeting",
        mode_key="call",
        draft_segments=draft,
        reuse_cached_engine=True,
    ) is True

    events = api.poll()
    done = [event for event in events if event["kind"] == "done"]
    assert [event["payload"][3]["draft"] for event in done] == [True, False]
    assert done[-1]["payload"][3]["duration"] == 2.0
    assert seen["engine"] is warmed_engine
    assert api._last_segments == final
    assert api._last_transcript_is_draft is False
    assert api._transcription_state == "ready"


def test_improvement_preserves_frozen_call_speaker_name(monkeypatch):
    api = _make_api(monkeypatch)
    api._them_name = ""
    draft = [
        Segment(0.0, 1.0, "quick", speaker="them", speaker_name="Alice")
    ]
    final = [Segment(0.0, 2.0, "final", speaker="them")]
    api._auto_save_transcript = lambda *args, **kwargs: True

    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)
    monkeypatch.setattr("credentials.activate_tokens", lambda *args: None)
    monkeypatch.setattr(
        "transcribe.fallback.probe_cloud",
        lambda engine: SimpleNamespace(ok=True, reason=""),
    )
    monkeypatch.setattr(
        "transcribe.engine_pool.get_engine",
        lambda engine, model=None: object(),
    )
    monkeypatch.setattr(
        "transcribe.pipeline.transcribe_call", lambda *args, **kwargs: final
    )

    assert api._start_transcription(
        {"me": "me.wav", "them": "them.wav"},
        "meeting",
        mode_key="call",
        draft_segments=draft,
        preserved_quality="quick",
    ) is True

    assert final[0].speaker_name == "Alice"


def test_retry_replaces_persisted_draft_when_auto_save_is_disabled(monkeypatch):
    api = _make_api(monkeypatch)
    api.settings.auto_save_transcript = False
    draft = [Segment(0.0, 1.0, "draft", speaker="me")]
    final = [Segment(0.0, 2.0, "final", speaker="me")]
    saved = []

    api._auto_save_transcript = lambda put, **_kwargs: saved.append(api._last_segments)
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)
    monkeypatch.setattr("credentials.activate_tokens", lambda *args: None)
    monkeypatch.setattr(
        "transcribe.fallback.probe_cloud",
        lambda engine: SimpleNamespace(ok=True, reason=""),
    )
    monkeypatch.setattr(
        "transcribe.engine_pool.get_engine",
        lambda engine, model=None: object(),
    )
    monkeypatch.setattr("transcribe.pipeline.transcribe_call", lambda *args, **kwargs: final)

    assert api._start_transcription(
        {"me": "me.wav", "them": "them.wav"},
        "meeting",
        mode_key="call",
        draft_segments=draft,
        reuse_cached_engine=True,
    ) is True

    assert saved == [final]


@pytest.mark.parametrize("mode", ["call", "room"])
def test_plain_local_final_uses_prewarmed_engine(monkeypatch, mode):
    api = _make_api(monkeypatch)
    api.settings.engine = "local"
    api.settings.mode = mode
    warmed_engine = object()
    seen = {}

    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)
    monkeypatch.setattr("credentials.activate_tokens", lambda *args: None)
    monkeypatch.setattr(
        "transcribe.fallback.probe_cloud",
        lambda engine: SimpleNamespace(ok=True, reason=""),
    )
    monkeypatch.setattr(
        "transcribe.engine_pool.get_engine",
        lambda engine, model=None: warmed_engine,
    )

    def transcribe(*args, **kwargs):
        seen["engine"] = kwargs["engine"]
        if mode == "room":
            return [
                Segment(0.0, 1.0, "first", speaker="SPEAKER_00"),
                Segment(1.0, 2.0, "second", speaker="SPEAKER_01"),
                Segment(2.0, 3.0, "third", speaker="SPEAKER_02"),
            ]
        return [Segment(0.0, 1.0, "final", speaker="me")]

    monkeypatch.setattr(f"transcribe.pipeline.transcribe_{mode}", transcribe)

    assert api._start_transcription(
        {"me": "me.wav", "them": "them.wav"},
        "meeting",
        mode_key=mode,
        reuse_cached_engine=False,
    ) is True

    assert seen["engine"] is warmed_engine
    assert api._transcription_state == "ready"
    if mode == "room":
        assert [segment.speaker_id for segment in api._last_segments] == [
            "speaker_1", "speaker_2", "speaker_3",
        ]
        assert [segment.speaker for segment in api._last_segments] == [
            "me", "them", "them",
        ]
        done = next(event for event in api.poll() if event["kind"] == "done")
        assert [item["speaker_id"] for item in done["payload"][1]] == [
            "speaker_1", "speaker_2", "speaker_3",
        ]


def test_final_failure_keeps_live_draft(monkeypatch):
    api = _make_api(monkeypatch)
    draft = [Segment(0.0, 1.0, "draft", speaker="me")]

    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)
    monkeypatch.setattr("credentials.activate_tokens", lambda *args: None)
    monkeypatch.setattr(
        "transcribe.fallback.probe_cloud",
        lambda engine: SimpleNamespace(ok=True, reason=""),
    )
    monkeypatch.setattr(
        "transcribe.engine_pool.get_engine",
        lambda engine, model=None: object(),
    )

    def fail(*args, **kwargs):
        raise RuntimeError("provider failed")

    monkeypatch.setattr("transcribe.pipeline.transcribe_call", fail)

    api._start_transcription(
        {"me": "me.wav", "them": "them.wav"},
        "meeting",
        mode_key="call",
        draft_segments=draft,
        reuse_cached_engine=True,
    )

    assert api._last_segments == draft
    assert api._last_transcript_is_draft is True
    assert api._has_transcript is True
    assert api._transcription_state == "error"


def test_diarization_failure_keeps_plain_transcript_and_warns(monkeypatch):
    api = _make_api(monkeypatch)
    api.settings.engine = "groq"
    api.settings.mode = "room"
    api.settings.auto_save_transcript = False
    plain = [Segment(0.0, 1.0, "plain", speaker=None)]

    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)
    monkeypatch.setattr("credentials.activate_tokens", lambda *args: None)
    monkeypatch.setattr(
        "transcribe.fallback.probe_cloud",
        lambda engine: SimpleNamespace(ok=True, reason=""),
    )

    def fail_diarization(*args, **kwargs):
        raise DiarizationFailure("pyannote failed", plain)

    monkeypatch.setattr("transcribe.pipeline.transcribe_room", fail_diarization)

    assert api._start_transcription(
        {"me": "room.wav"},
        "meeting",
        mode_key="room",
        with_diarization=True,
        max_speakers=2,
    ) is True

    assert api._transcription_state == "ready"
    assert api._last_segments[0].text == "plain"
    assert api._last_segments[0].speaker_id == "speaker_1"
    assert api._transcription_warning["key"] == "warn.diarizationFailed"
    events = api.poll()
    assert any(event["kind"] == "transcription_warning" for event in events)
    assert any(event["kind"] == "warn" for event in events)


def test_retry_keeps_draft_visible_until_new_result(monkeypatch, tmp_path):
    api = _make_api(monkeypatch)
    me = tmp_path / "meeting_me.wav"
    them = tmp_path / "meeting_them.wav"
    me.write_bytes(b"wav")
    them.write_bytes(b"wav")
    draft = [Segment(0.0, 1.0, "draft", speaker="me")]
    api._last_wavs = {"me": str(me), "them": str(them)}
    api._last_stem = "meeting"
    api._last_segments = draft
    api._last_transcript_is_draft = True

    monkeypatch.setattr(web_api.threading, "Thread", DeferredThread)
    monkeypatch.setattr("credentials.activate_tokens", lambda *args: None)

    assert api.transcribe_last() == {"ok": True}
    assert api._last_segments == draft
    assert api._last_transcript_is_draft is True
    assert api._transcription_state == "running"
    assert any(
        event["kind"] == "done" and event["payload"][3]["finalizing"] is True
        for event in api.poll()
    )


def test_draft_blocks_save_analysis_questions_and_wav_deletion(monkeypatch):
    api = _make_api(monkeypatch)
    api._last_segments = [Segment(0.0, 1.0, "draft", speaker="me")]
    api._last_transcript_is_draft = True

    results = [
        api.save_outputs(False),
        api.analyze_transcript(),
        api.ask_transcript("question"),
        api.clear_recordings(),
    ]

    assert all(result["ok"] is False for result in results)
    assert all(result["error"]["key"] == "error.draftNotFinal" for result in results)


def test_close_during_stop_saves_wav_without_final_worker(monkeypatch):
    api = _make_api(monkeypatch)
    session = _RecordingSession()
    monkeypatch.setattr(
        "audio.io.save_session",
        lambda streams, stem, out_dir=None, audio_format=None: {
            "me": "me.wav", "them": "them.wav",
        },
    )
    started = []
    monkeypatch.setattr(
        api, "_start_transcription", lambda *args, **kwargs: started.append(args),
    )
    api.session = session
    api._closing = True
    api._recording_stem = "meeting_close"

    result = api.stop_recording()

    assert result["ok"] is True
    assert started == []
    assert api._last_wavs == {"me": "me.wav", "them": "them.wav"}


def test_stale_streaming_worker_cannot_touch_new_recording(monkeypatch, tmp_path):
    """A timed-out streaming worker unwinding after a new Start is fenced off.

    Its late finalize/emit must not overwrite the new recording's draft, and
    its finally must not clear the new worker's flag/handles.
    """
    api = _make_api(monkeypatch)
    api._live_failed = False
    api.settings.live_transcription_method = "streaming"
    api._live_gen = 1
    api.session = SimpleNamespace(
        state=SessionState.RECORDING,
        mic=SimpleNamespace(stream=captured_stream("me", chunks=[])),
        loopback=SimpleNamespace(stream=captured_stream("them", chunks=[])),
        elapsed=lambda: 0.0,
    )
    model_path = tmp_path / "model.gguf"
    model_path.write_bytes(b"m")
    api._live_validated_model = (api.settings.live_streaming_model, model_path)
    new_event = threading.Event()
    finalize_calls: list[bool] = []

    class ZombieCoordinator:
        def __init__(self, _client, emit, *, generation, enable_live_gate=False):
            self.emit = emit
            self.generation = generation
            self._segments = [Segment(9.0, 10.0, "старая запись", speaker="me")]
            self.backend_info = {}

        @property
        def segments(self):
            return list(self._segments)

        @property
        def model_backend(self):
            return ""

        def lag_seconds(self, **_kwargs):
            return 0.0

        def start(self, *_args, **_kwargs):
            pass

        def finalize(self):
            finalize_calls.append(True)
            # A late native event lands after the new recording started.
            self.emit({
                "generation": self.generation,
                "stream": "me",
                "committed": [],
                "unstable": None,
            })
            return self._segments

        def abort(self):
            pass

    monkeypatch.setattr("transcribe.streaming.StreamingCoordinator", ZombieCoordinator)
    monkeypatch.setattr(
        "live_runtime_client.get_live_runtime_client", lambda: object()
    )

    drain_calls = []

    def drain(_session, _coordinator, me_start, them_start):
        drain_calls.append(1)
        if len(drain_calls) > 1:
            # Escape hatch for the unguarded (red) loop: detach the session
            # so it exits instead of spinning on "nothing drained".
            api.session = None
            return me_start, them_start
        # A new recording starts while this worker is mid-flight.
        api._live_gen = 2
        api._live_running = True
        api._live_stop_event = new_event
        api._live_thread = SimpleNamespace(is_alive=lambda: True)
        api._live_segments = []
        return me_start, them_start

    api._streaming_drain_once = drain
    api._live_running = True
    api._run_streaming_live("old_stem")

    assert finalize_calls == [True], "the zombie must reach its late finalize"
    assert api._live_segments == []
    assert api._live_failed is False
    assert api._live_running is True
    assert api._live_stop_event is new_event
    assert not any(e["kind"] == "warn" for e in api.poll())


def test_stale_streaming_worker_failure_does_not_flag_new_recording(
    monkeypatch, tmp_path
):
    """A zombie's unwind exception must not warn or fail the new recording."""
    api = _make_api(monkeypatch)
    api._live_failed = False
    api.settings.live_transcription_method = "streaming"
    api._live_gen = 1
    api.session = SimpleNamespace(
        state=SessionState.RECORDING,
        mic=SimpleNamespace(stream=captured_stream("me", chunks=[])),
        loopback=SimpleNamespace(stream=captured_stream("them", chunks=[])),
        elapsed=lambda: 0.0,
    )
    model_path = tmp_path / "model.gguf"
    model_path.write_bytes(b"m")
    api._live_validated_model = (api.settings.live_streaming_model, model_path)
    new_event = threading.Event()

    exploded: list[bool] = []

    class ExplodingCoordinator:
        def __init__(self, _client, _emit, *, generation, enable_live_gate=False):
            self.generation = generation
            self.backend_info = {}

        @property
        def segments(self):
            return []

        @property
        def model_backend(self):
            return ""

        def lag_seconds(self, **_kwargs):
            return 0.0

        def start(self, *_args, **_kwargs):
            pass

        def finalize(self):
            exploded.append(True)
            raise RuntimeError("worker was force-closed")

        def abort(self):
            pass

    monkeypatch.setattr(
        "transcribe.streaming.StreamingCoordinator", ExplodingCoordinator
    )
    monkeypatch.setattr(
        "live_runtime_client.get_live_runtime_client", lambda: object()
    )

    drain_calls = []

    def drain(_session, _coordinator, me_start, them_start):
        drain_calls.append(1)
        if len(drain_calls) > 1:
            api.session = None
            return me_start, them_start
        api._live_gen = 2
        api._live_running = True
        api._live_stop_event = new_event
        api._live_thread = SimpleNamespace(is_alive=lambda: True)
        api._live_segments = []
        return me_start, them_start

    api._streaming_drain_once = drain
    api._live_running = True
    api._run_streaming_live("old_stem")

    assert exploded == [True], "the exploded finalize must actually run"
    assert api._live_failed is False
    assert api._live_running is True
    assert api._live_stop_event is new_event
    assert not any(e["kind"] == "warn" for e in api.poll())


def test_stale_chunked_worker_cannot_touch_new_recording(monkeypatch):
    """A chunked zombie stuck in an engine call must not come back.

    After a new Start it may finish its in-flight window; that window must
    not leak into the new draft, and its exit must not clear the new
    worker's flag or stop event.
    """
    api = _make_api(monkeypatch)
    api.settings.live_transcription = True
    api.settings.live_chunk_seconds = 0.1  # clamped to the 1 s minimum
    session = _RecordingSession(chunks_per_channel=4)
    api.session = session
    api._live_failed = False

    entered = threading.Event()
    release = threading.Event()
    zombie_segments = [Segment(0.0, 1.0, "окно зомби", speaker=None)]

    def blocking_chunk(**_kwargs):
        entered.set()
        release.wait(timeout=10)
        return zombie_segments

    monkeypatch.setattr("transcribe.live.transcribe_live_chunk", blocking_chunk)
    monkeypatch.setattr(
        "transcribe.engine_pool.get_engine", lambda key, model=None: object()
    )

    api._live_gen = 5
    api._live_running = True
    api._live_stop_event = threading.Event()
    zombie = threading.Thread(target=api._run_live, args=("old_stem",), daemon=True)
    zombie.start()
    assert entered.wait(timeout=5), "zombie never reached its window"

    # A new recording starts while the zombie's engine call is still blocked.
    new_event = threading.Event()
    api._live_gen = 6
    api._live_segments = []
    api._live_stop_event = new_event
    api._live_thread = SimpleNamespace(is_alive=lambda: True)
    api.session = None  # the new recording owns a new session object
    release.set()
    zombie.join(timeout=5)
    assert not zombie.is_alive()

    assert api._live_segments == []
    assert not any(e["kind"] == "partial" for e in api.poll())
    assert api._live_running is True
    assert api._live_stop_event is new_event
    assert api._live_failed is False


def test_live_drain_once_stale_generation_skips_state(monkeypatch):
    """A drain finishing under a superseded generation writes nothing."""
    api = _make_api(monkeypatch)
    session = _RecordingSession()
    api._live_gen = 7
    api._live_running = True
    window = [Segment(0.0, 1.0, "позднее окно", speaker=None)]
    monkeypatch.setattr(
        "transcribe.live.transcribe_live_chunk", lambda **_kwargs: window
    )

    me_next, them_next = api._live_drain_once(
        session, object(), "local", default_params(), "stem", 0, 0,
        generation=5,
    )

    assert me_next > 0 and them_next > 0
    assert api._live_segments == []
    assert not any(e["kind"] == "partial" for e in api.poll())


def test_live_drain_once_uses_per_channel_offsets_and_rates(monkeypatch):
    """The drain wires each channel's own clock and sample rate through."""
    from audio import devices as audio_devices
    from audio.capture import CapturedStream, Chunk

    api = _make_api(monkeypatch)
    buzz = np.zeros(480, dtype=np.int16) + 1000
    mic_chunks = [Chunk(t_start=0.0, t_end=0.01, samples=buzz)]
    lb_chunks = [Chunk(t_start=0.05, t_end=0.06, samples=buzz)]
    lb_device = audio_devices.DeviceInfo(
        index=1, name=" Speakers (loopback)", hostapi="PyAudioWPatch",
        max_input_channels=0, max_output_channels=2,
        default_sample_rate=44_100.0, is_loopback=True,
    )
    lb_stream = CapturedStream(
        label="them", device=lb_device, sample_rate=44_100, channels=1
    )
    lb_stream.chunks = lb_chunks
    session = SimpleNamespace(
        mic=SimpleNamespace(stream=captured_stream("me", chunks=mic_chunks)),
        loopback=SimpleNamespace(stream=lb_stream),
    )

    captured = {}

    def fake_chunk(**kwargs):
        captured.update(kwargs)
        return [Segment(0.0, 1.0, "окно", speaker=None)]

    monkeypatch.setattr("transcribe.live.transcribe_live_chunk", fake_chunk)

    api._live_drain_once(
        session, object(), "local", default_params(), "stem", 0, 0
    )

    assert captured["me_offset"] == pytest.approx(0.0)
    assert captured["them_offset"] == pytest.approx(0.05)
    assert captured["me_sample_rate"] == 48_000
    assert captured["them_sample_rate"] == 44_100


def test_partial_events_carry_only_new_window_segments(monkeypatch):
    """The bridge must not re-send the whole draft on every window.

    Full-list partial events made long chunked calls O(n^2) over the
    bridge (hundreds of KB per window by the end of a meeting).
    """
    api = _make_api(monkeypatch)
    session = _RecordingSession(chunks_per_channel=4)
    fake_engine = _FakeEngine()
    monkeypatch.setattr(
        "transcribe.engine_pool.get_engine", lambda key, model=None: fake_engine
    )
    api.session = session
    api._live_running = True

    api._live_drain_once(session, fake_engine, "local", default_params(), "stem", 0, 0)
    api._live_drain_once(session, fake_engine, "local", default_params(), "stem", 2, 2)

    partials = [e for e in api.poll() if e["kind"] == "partial"]
    assert len(partials) == 2
    assert len(partials[0]["payload"][1]) == 2
    assert len(partials[1]["payload"][1]) == 2


def test_stream_capture_end_returns_last_edge_or_zero():
    """The worker's capture cursor is the newest chunk end, or 0 when empty.

    WASAPI delivers no chunks while output is idle, so an empty stream must
    read 0 (and lag caps it at elapsed) instead of raising or reusing a stale
    edge. A stream with chunks reads its newest ``t_end`` under the lock.
    """
    from audio.capture import Chunk

    empty = captured_stream("me", chunks=[])
    assert web_api.WebApi._stream_capture_end(empty) == 0.0

    buzz = np.zeros(480, dtype=np.int16) + 1000
    chunks = [
        Chunk(t_start=i * 0.1, t_end=(i + 1) * 0.1, samples=buzz)
        for i in range(3)
    ]
    stream = captured_stream("them", chunks=list(chunks))
    assert web_api.WebApi._stream_capture_end(stream) == pytest.approx(0.3)
    with stream.lock:
        stream.chunks.append(Chunk(t_start=0.3, t_end=0.45, samples=buzz))
    assert web_api.WebApi._stream_capture_end(stream) == pytest.approx(0.45)


def test_streaming_worker_passes_fresh_capture_ends_to_lag(
    monkeypatch, tmp_path, caplog
):
    """The worker hands lag_seconds the newest capture edge per channel.

    The me stream keeps capturing (its newest edge grows between lag
    samples) while the them stream stays capture-idle (frozen edge) and the
    session clock runs far ahead (65 s). The drain mock never advances, so
    every captured chunk is still undrained — the edges must still reach
    lag_seconds. Log/reset behavior stays intact: the drawer sees the sampled
    values while running and 0.0 on exit, plus one peak/final log line.
    """
    from audio.capture import Chunk

    api = _make_api(monkeypatch)
    api.settings.live_transcription_method = "streaming"
    api._live_gen = 1
    buzz = np.zeros(480, dtype=np.int16) + 1000
    me_stream = captured_stream(
        "me",
        chunks=[
            Chunk(t_start=i * 0.1, t_end=(i + 1) * 0.1, samples=buzz)
            for i in range(5)
        ],
    )
    them_stream = captured_stream(
        "them",
        chunks=[
            Chunk(t_start=i * 0.1, t_end=(i + 1) * 0.1, samples=buzz)
            for i in range(2)
        ],
    )
    session = SimpleNamespace(
        state=SessionState.RECORDING,
        mic=SimpleNamespace(stream=me_stream),
        loopback=SimpleNamespace(stream=them_stream),
        elapsed=lambda: 65.0,
    )
    api.session = session
    model_path = tmp_path / "model.gguf"
    model_path.write_bytes(b"model")
    api._live_validated_model = (api.settings.live_streaming_model, model_path)

    class StopSignal:
        def __init__(self):
            self.waits: list[float] = []

        def wait(self, timeout):
            self.waits.append(timeout)
            if len(self.waits) == 1:
                # More mic audio arrives before the second lag sample; them
                # stays idle with its frozen 0.2 s edge.
                with me_stream.lock:
                    base = me_stream.chunks[-1].t_end if me_stream.chunks else 0.0
                    for i in range(5):
                        me_stream.chunks.append(
                            Chunk(
                                t_start=base + i * 0.1,
                                t_end=base + (i + 1) * 0.1,
                                samples=buzz,
                            )
                        )
                return False
            api._live_running = False
            return False

    signal = StopSignal()
    api._live_stop_event = signal
    drains: list[tuple[int, int]] = []
    api._streaming_drain_once = lambda _s, _c, me, them: (
        drains.append((me, them)) or (me, them)
    )
    monkeypatch.setattr(api, "_power_plugged", staticmethod(lambda: True))

    lag_calls: list[dict] = []
    lag_values = [0.8, 1.5]
    finalized: list[bool] = []

    class FakeCoordinator:
        def __init__(self, _client, _emit, *, generation, enable_live_gate=False):
            self.generation = generation
            self._segments = []
            self.backend_info = {}

        @property
        def segments(self):
            return list(self._segments)

        @property
        def model_backend(self):
            return ""

        def lag_seconds(self, *, elapsed=None, capture_ends=None):
            lag_calls.append(
                {
                    "elapsed": elapsed,
                    "capture_ends": dict(capture_ends) if capture_ends else None,
                }
            )
            index = len(lag_calls) - 1
            return lag_values[index] if index < len(lag_values) else 0.0

        def start(self, _path, *, backend, language, context_right=0):
            pass

        def finalize(self):
            finalized.append(True)
            return []

        def abort(self):
            pass

    monkeypatch.setattr("transcribe.streaming.StreamingCoordinator", FakeCoordinator)
    monkeypatch.setattr(
        "live_runtime_client.get_live_runtime_client", lambda: object()
    )
    times = iter([100.0, 101.5, 103.0, 104.5])
    monkeypatch.setattr(time, "monotonic", lambda: next(times, 105.0))

    api._live_running = True
    with caplog.at_level("INFO", logger="gui.web_api"):
        api._run_streaming_live("meeting_live")

    assert len(lag_calls) >= 2, "the worker must sample lag more than once"
    first, second = lag_calls[0], lag_calls[1]
    assert first["elapsed"] == pytest.approx(65.0)
    assert first["capture_ends"] == pytest.approx({"me": 0.5, "them": 0.2})
    # The second sample sees the newest me edge (1.0) while them stays frozen.
    assert second["capture_ends"]["me"] == pytest.approx(1.0)
    assert second["capture_ends"]["them"] == pytest.approx(0.2)
    assert second["elapsed"] == pytest.approx(65.0)
    # Nothing was drained, so every captured chunk was still undrained when
    # its edge was reported.
    assert drains and all(pair == (0, 0) for pair in drains)

    events = api.poll()
    lag = [ev["payload"] for ev in events if ev["kind"] == "live_lag"]
    assert 0.8 in lag
    assert 1.5 in lag
    assert lag[-1] == 0.0
    assert finalized == [True]
    assert api._live_running is False
    assert api._live_stop_event is None
    assert getattr(api, "_live_failed", False) is False
    assert not any(ev["kind"] == "warn" for ev in events)
    assert any(
        "streaming lag peak=1.5s final=1.5s" in record.message
        for record in caplog.records
    )


@pytest.mark.parametrize("captured_audio", [True, False])
def test_retired_streaming_worker_logs_its_measured_final_lag(
    monkeypatch, tmp_path, caplog, captured_audio
):
    """BUG-055: a measured Interview worker logs its lag after retirement.

    ``_stop_interview_recording`` advances ``_live_gen``, retires the client
    and lets a new recording take ownership while the worker sits between
    samples. The worker's finally used to write the peak/final metric only
    for the owning generation, so Interview Stop could lose its lag line.
    The metric must survive retirement, while the stale
    worker must not publish a lag reset into the new recording or touch its
    handles.
    """
    api = _make_api(monkeypatch)
    api._live_failed = False
    api.settings.live_transcription_method = "streaming"
    api._live_gen = 1
    session = SimpleNamespace(
        state=SessionState.RECORDING,
        mic=SimpleNamespace(stream=captured_stream("me", chunks=[SimpleNamespace(t_end=0.1)] if captured_audio else [])),
        loopback=SimpleNamespace(stream=captured_stream("them", chunks=[])),
        elapsed=lambda: 0.0,
        stop=lambda: None,
    )
    api.session = session
    api._live_running = True
    model_path = tmp_path / "model.gguf"
    model_path.write_bytes(b"model")
    api._live_validated_model = (api.settings.live_streaming_model, model_path)

    new_session = SimpleNamespace(
        state=SessionState.RECORDING,
        mic=SimpleNamespace(stream=captured_stream("me", chunks=[])),
        loopback=SimpleNamespace(stream=captured_stream("them", chunks=[])),
        elapsed=lambda: 0.0,
        stop=lambda: None,
    )
    new_event = threading.Event()
    new_thread = SimpleNamespace(is_alive=lambda: True)
    new_coordinator = object()
    retired_events: list[dict] = []
    lag_values = [7.0, 3.0]

    class RetiringStopSignal:
        def __init__(self):
            self.waits = 0

        def wait(self, _timeout):
            self.waits += 1
            if self.waits == 1:
                return False
            # Mirror _stop_interview_recording's retirement, then an
            # immediate new Start that owns its own generation and handles.
            api._live_running = False
            api._live_gen = 2
            api._live_discard_before = 2
            api._live_thread = None
            api._live_stop_event = None
            api._streaming_coordinator = None
            api.session = None
            session.stop()
            api.session = new_session
            api._live_running = True
            api._live_stop_event = new_event
            api._live_thread = new_thread
            api._live_segments = []
            api._streaming_coordinator = new_coordinator
            retired_events.extend(api.poll())
            return False

    signal = RetiringStopSignal()
    api._live_stop_event = signal
    api._streaming_drain_once = lambda _session, _coordinator, me, them: (me, them)
    monkeypatch.setattr(api, "_power_plugged", staticmethod(lambda: True))

    lag_calls: list[dict] = []

    class FakeCoordinator:
        def __init__(self, _client, _emit, *, generation, enable_live_gate=False):
            self.generation = generation
            self._segments = []
            self.backend_info = {}

        @property
        def segments(self):
            return list(self._segments)

        @property
        def model_backend(self):
            return ""

        def lag_seconds(self, *, elapsed=None, capture_ends=None):
            lag_calls.append({"elapsed": elapsed, "capture_ends": capture_ends})
            return lag_values[len(lag_calls) - 1]

        def start(self, _path, *, backend, language, context_right=0):
            pass

        def finalize(self):
            return []

        def abort(self):
            pass

    monkeypatch.setattr("transcribe.streaming.StreamingCoordinator", FakeCoordinator)
    monkeypatch.setattr(
        "live_runtime_client.get_live_runtime_client", lambda: object()
    )
    # Advance only with controlled loop turns; unrelated timer reads must
    # not consume the timestamps needed for the two lag samples.
    monkeypatch.setattr(time, "monotonic", lambda: 100.0 + signal.waits * 1.5)

    with caplog.at_level("INFO", logger="gui.web_api"):
        api._run_streaming_live(
            "meeting_live",
            session=session,
            generation=1,
            stop_event=signal,
            client=object(),
        )

    assert len(lag_calls) == 2, "the worker sampled lag twice before retirement"
    lag_logs = [
        record.message
        for record in caplog.records
        if "streaming lag peak=" in record.message
    ]
    if captured_audio:
        assert len(lag_logs) == 1, "the retired worker must still log its lag once"
        assert "streaming lag peak=7.0s final=3.0s" in lag_logs[0]
    else:
        assert lag_logs == [], "no captured audio must not be reported as a lag measurement"
    # The sampled values reached the old recording's drawer before retirement;
    # nothing lands after it, so the new recording sees no stale reset.
    assert any(
        event["kind"] == "live_lag" and event["payload"] == 3.0
        for event in retired_events
    )
    assert api.poll() == [], "a retired worker must not publish into the new recording"
    assert api._live_gen == 2
    assert api._live_discard_before == 2
    assert api._live_running is True
    assert api._live_stop_event is new_event
    assert api._live_thread is new_thread
    assert api._live_segments == []
    assert api._live_failed is False
    assert api.session is new_session
    assert api._streaming_coordinator is new_coordinator


def test_retired_streaming_worker_failure_before_measurement_logs_no_zero_lag(
    monkeypatch, tmp_path, caplog
):
    """A worker retired before its first lag sample must not log 0.0.

    The BUG-055 log survives retirement in the finally block, so it must be
    gated on an actual measurement. Here ``_stop_interview_recording``
    retires the generation while the model is still starting, and the start
    then fails: nothing was measured, and a ``peak=0.0s final=0.0s`` line
    would falsely report a caught-up session.
    """
    api = _make_api(monkeypatch)
    api._live_failed = False
    api.settings.live_transcription_method = "streaming"
    api._live_gen = 1
    session = SimpleNamespace(
        state=SessionState.RECORDING,
        mic=SimpleNamespace(stream=captured_stream("me", chunks=[])),
        loopback=SimpleNamespace(stream=captured_stream("them", chunks=[])),
        elapsed=lambda: 0.0,
        stop=lambda: None,
    )
    api.session = session
    api._live_running = True
    model_path = tmp_path / "model.gguf"
    model_path.write_bytes(b"model")
    api._live_validated_model = (api.settings.live_streaming_model, model_path)

    new_session = SimpleNamespace(
        state=SessionState.RECORDING,
        mic=SimpleNamespace(stream=captured_stream("me", chunks=[])),
        loopback=SimpleNamespace(stream=captured_stream("them", chunks=[])),
        elapsed=lambda: 0.0,
        stop=lambda: None,
    )
    new_event = threading.Event()
    new_thread = SimpleNamespace(is_alive=lambda: True)
    new_coordinator = object()
    retired_events: list[dict] = []

    class RetiringFailingCoordinator:
        def __init__(self, _client, _emit, *, generation, enable_live_gate=False):
            self.generation = generation
            self._segments = []
            self.backend_info = {}

        @property
        def segments(self):
            return list(self._segments)

        @property
        def model_backend(self):
            return ""

        def lag_seconds(self, **_kwargs):
            raise AssertionError("a failed start must not measure lag")

        def start(self, *_args, **_kwargs):
            # Interview Stop retires the worker while the model loads.
            api._live_running = False
            api._live_gen = 2
            api._live_discard_before = 2
            api._live_thread = None
            api._live_stop_event = None
            api._streaming_coordinator = None
            api.session = None
            session.stop()
            api.session = new_session
            api._live_running = True
            api._live_stop_event = new_event
            api._live_thread = new_thread
            api._live_segments = []
            api._streaming_coordinator = new_coordinator
            retired_events.extend(api.poll())
            raise RuntimeError("runtime missing")

        def finalize(self):
            return []

        def abort(self):
            pass

    monkeypatch.setattr(
        "transcribe.streaming.StreamingCoordinator", RetiringFailingCoordinator
    )
    monkeypatch.setattr(
        "live_runtime_client.get_live_runtime_client", lambda: object()
    )

    with caplog.at_level("INFO", logger="gui.web_api"):
        api._run_streaming_live(
            "meeting_live",
            session=session,
            generation=1,
            stop_event=threading.Event(),
            client=object(),
        )

    lag_logs = [
        record.message
        for record in caplog.records
        if "streaming lag peak=" in record.message
    ]
    assert lag_logs == [], "an unmeasured retired worker must not log 0.0"
    assert not any(event["kind"] == "live_lag" for event in retired_events)
    assert api.poll() == [], "a retired worker must not publish into the new recording"
    assert api._live_gen == 2
    assert api._live_discard_before == 2
    assert api._live_running is True
    assert api._live_stop_event is new_event
    assert api._live_thread is new_thread
    assert api._live_segments == []
    assert api._live_failed is False
    assert api.session is new_session
    assert api._streaming_coordinator is new_coordinator

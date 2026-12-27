"""Unit tests for the live-transcription foundation (engine pool, array
entry points on engines, chunk collector, transcribe_live_chunk).

Engines are mocked throughout — no torch / no network. The goal is to lock
in the contract that the live worker in ``gui.web_api`` will rely on.
"""
from __future__ import annotations

import threading

import numpy as np
import pytest

from audio.capture import Chunk
from audio.io import collect_chunk_samples
from transcribe.engine_pool import clear_engine_cache, get_engine
from transcribe.live import transcribe_live_chunk
from transcribe.params import default_params
from transcribe.types import Segment

from conftest import captured_stream


# -- helpers ---------------------------------------------------------------


def _silent_int16(n: int) -> np.ndarray:
    return np.zeros(n, dtype=np.int16)


def _buzz_int16(n: int, amp: int = 5000) -> np.ndarray:
    """A non-silent int16 buffer (deterministic wave)."""
    t = np.linspace(0, 1.0, n, endpoint=False)
    wave = (amp * np.sin(2 * np.pi * 220 * t)).astype(np.int16)
    return wave


# -- engine_pool -----------------------------------------------------------


def test_engine_pool_returns_same_instance_for_same_key(monkeypatch):
    clear_engine_cache()
    created: list[object] = []

    class _Dummy:
        pass

    def fake_create(engine_key, model):
        instance = _Dummy()
        created.append(instance)
        return instance

    monkeypatch.setattr("transcribe.pipeline._create_engine", fake_create)

    first = get_engine("local", "medium")
    second = get_engine("local", "medium")

    assert first is second
    assert len(created) == 1


def test_engine_pool_caches_per_model(monkeypatch):
    clear_engine_cache()
    created: list[str] = []

    def fake_create(engine_key, model):
        created.append(f"{engine_key}:{model or ''}")
        return object()

    monkeypatch.setattr("transcribe.pipeline._create_engine", fake_create)

    get_engine("local", "small")
    get_engine("local", "medium")
    get_engine("local", "small")  # cached

    assert created == ["local:small", "local:medium"]


def test_engine_pool_construction_is_serialized(monkeypatch):
    """Two threads racing on the same cold key must not build two engines."""
    clear_engine_cache()
    builds = 0
    build_lock = threading.Lock()

    def slow_create(engine_key, model):
        nonlocal builds
        with build_lock:
            builds += 1
        # Hold the lock long enough that a racing thread is guaranteed to
        # hit the construction path before we finish.
        import time as _t
        _t.sleep(0.05)
        return object()

    monkeypatch.setattr("transcribe.pipeline._create_engine", slow_create)

    results: list[object] = []
    threads = [
        threading.Thread(target=lambda: results.append(get_engine("groq", None)))
        for _ in range(4)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert builds == 1
    assert all(r is results[0] for r in results)


# -- collect_chunk_samples -------------------------------------------------


def test_collect_chunk_samples_returns_only_new_chunks():
    chunks = [
        Chunk(t_start=0.0, t_end=0.01, samples=_buzz_int16(480)),
        Chunk(t_start=0.01, t_end=0.02, samples=_buzz_int16(480)),
    ]
    stream = captured_stream(chunks=chunks)

    samples, next_index = collect_chunk_samples(stream, start_index=0)

    assert next_index == 2
    assert samples.dtype == np.int16
    assert samples.shape == (960,)


def test_collect_chunk_samples_respects_start_index():
    chunks = [
        Chunk(t_start=0.0, t_end=0.01, samples=_buzz_int16(480)),
        Chunk(t_start=0.01, t_end=0.02, samples=_buzz_int16(480)),
        Chunk(t_start=0.02, t_end=0.03, samples=_buzz_int16(480)),
    ]
    stream = captured_stream(chunks=chunks)

    samples, next_index = collect_chunk_samples(stream, start_index=1)

    # Only chunks[1:] should be returned.
    assert next_index == 3
    assert samples.shape == (960,)


def test_collect_chunk_samples_empty_returns_empty():
    stream = captured_stream(chunks=[])
    samples, next_index = collect_chunk_samples(stream, start_index=0)

    assert samples.shape == (0,)
    assert next_index == 0


class _SpoolLikeChunks:
    """Chunks that another process appends right after a slice was taken."""

    def __init__(self, existing, late):
        self.items = list(existing)
        self.late = list(late)

    def __len__(self):
        return len(self.items)

    def __getitem__(self, key):
        snapshot = self.items[key]
        if self.late:
            self.items.append(self.late.pop(0))
        return snapshot


def test_collect_chunk_samples_never_skips_a_chunk_that_lands_mid_read():
    """BUG-104: the end index came from a later len(), skipping the new chunk."""
    first = Chunk(t_start=0.0, t_end=0.01, samples=_buzz_int16(480))
    late = Chunk(t_start=0.01, t_end=0.02, samples=_buzz_int16(480))
    stream = captured_stream(chunks=[])
    stream.chunks = _SpoolLikeChunks([], [first])

    # Caught up with the writer: the empty read must leave the new chunk unread.
    samples, next_index = collect_chunk_samples(stream, 0, max_duration_s=0.32)
    assert samples.shape == (0,) and next_index == 0
    samples, next_index = collect_chunk_samples(stream, next_index, max_duration_s=0.32)
    assert samples.shape == (480,) and next_index == 1

    # A non-empty unbounded drain ends at what it consumed, not at the new length.
    stream.chunks = _SpoolLikeChunks([first], [late])
    samples, next_index = collect_chunk_samples(stream, 0)
    assert samples.shape == (480,) and next_index == 1
    samples, next_index = collect_chunk_samples(stream, next_index)
    assert samples.shape == (480,) and next_index == 2


def test_collect_chunk_samples_downmixes_stereo():
    stereo = np.zeros((480, 2), dtype=np.int16)
    stereo[:, 0] = _buzz_int16(480)
    stereo[:, 1] = _buzz_int16(480)
    stream = captured_stream(chunks=[Chunk(0.0, 0.01, samples=stereo)])

    samples, _ = collect_chunk_samples(stream)

    assert samples.ndim == 1
    assert samples.shape == (480,)


# -- transcribe_live_chunk -------------------------------------------------


class _FakeWhisperXEngine:
    """Mock engine: returns one Segment per call, records call args.

    Each call returns a fresh copy of the configured segment list so the
    caller can mutate speaker/timestamps without bleeding across channels.
    """

    def __init__(self, segments_per_call: list[Segment] | None = None) -> None:
        self.calls: list[np.ndarray] = []
        self.prompts: list[str] = []
        self._segments_per_call = segments_per_call or [
            Segment(0.0, 1.0, "привет"),
        ]

    def transcribe_array(self, samples, params, progress=None, stage=None):
        self.calls.append(np.asarray(samples))
        self.prompts.append(params.initial_prompt)
        if stage is not None:
            # A cold local engine reports the loading phase on the first chunk.
            stage("loading_model")
            stage("transcribing")
        return [Segment(s.start, s.end, s.text, speaker=s.speaker, confidence=s.confidence)
                for s in self._segments_per_call]


def test_transcribe_live_chunk_assigns_speakers_and_offset():
    engine = _FakeWhisperXEngine(
        segments_per_call=[Segment(0.5, 1.5, "текст")],
    )
    params = default_params()

    segments = transcribe_live_chunk(
        me_samples=_buzz_int16(48000),
        them_samples=_buzz_int16(48000),
        me_offset=60.0,
        them_offset=60.0,
        engine_key="local",
        params=params,
        engine=engine,
    )

    # Two channels transcribed → two calls.
    assert len(engine.calls) == 2
    # Speakers tagged by channel.
    speakers = {s.speaker for s in segments}
    assert speakers == {"me", "them"}
    # Timestamps shifted onto the global timeline.
    for seg in segments:
        assert seg.start >= 60.0
        assert seg.end >= 60.5


def test_transcribe_live_chunk_skips_silent_channel():
    engine = _FakeWhisperXEngine()
    params = default_params()

    segments = transcribe_live_chunk(
        me_samples=_silent_int16(48000),       # silent → no call
        them_samples=_buzz_int16(48000),       # active → one call
        me_offset=0.0,
        them_offset=0.0,
        engine_key="local",
        params=params,
        engine=engine,
    )

    assert len(engine.calls) == 1
    assert all(seg.speaker == "them" for seg in segments)


def test_transcribe_live_chunk_combines_rolling_context_without_mutating_params():
    engine = _FakeWhisperXEngine()
    params = default_params(initial_prompt="Familiar terms: Alpha.")

    transcribe_live_chunk(
        me_samples=_buzz_int16(48_000),
        them_samples=_silent_int16(48_000),
        me_offset=0.0,
        them_offset=0.0,
        engine_key="local",
        params=params,
        engine=engine,
        context_prompt="previous words",
    )

    assert engine.prompts == ["Familiar terms: Alpha. previous words"]
    assert params.initial_prompt == "Familiar terms: Alpha."


def test_transcribe_live_chunk_returns_empty_on_dual_silence():
    engine = _FakeWhisperXEngine()
    params = default_params()

    segments = transcribe_live_chunk(
        me_samples=_silent_int16(48000),
        them_samples=_silent_int16(48000),
        me_offset=0.0,
        them_offset=0.0,
        engine_key="local",
        params=params,
        engine=engine,
    )

    assert segments == []
    assert engine.calls == []


def test_transcribe_live_chunk_rejects_unknown_engine():
    params = default_params()
    engine = _FakeWhisperXEngine()

    with pytest.raises(ValueError, match="Неизвестный движок"):
        transcribe_live_chunk(
            me_samples=_buzz_int16(100),
            them_samples=_silent_int16(100),
            me_offset=0.0,
            them_offset=0.0,
            engine_key="wat",
            params=params,
            engine=engine,
        )


def test_transcribe_live_chunk_uses_pool_when_engine_none(monkeypatch):
    """When no engine is passed, transcribe_live_chunk should ask engine_pool."""
    engine = _FakeWhisperXEngine()
    monkeypatch.setattr(
        "transcribe.live.get_engine",
        lambda key, model: engine,
    )
    params = default_params()

    transcribe_live_chunk(
        me_samples=_buzz_int16(100),
        them_samples=_silent_int16(100),
        me_offset=0.0,
        them_offset=0.0,
        engine_key="local",
        params=params,
        engine=None,
    )

    assert len(engine.calls) == 1


def test_transcribe_live_chunk_forwards_stage_to_engine():
    """The warmup phase must reach the engine so a cold model load is visible."""
    engine = _FakeWhisperXEngine()
    params = default_params()
    stages: list[str] = []

    transcribe_live_chunk(
        me_samples=_buzz_int16(48000),
        them_samples=_buzz_int16(48000),
        me_offset=0.0,
        them_offset=0.0,
        engine_key="local",
        params=params,
        engine=engine,
        stage=stages.append,
    )

    # Both channels report the loading phase on this first (cold) chunk.
    assert stages == [
        "loading_model", "transcribing",
        "loading_model", "transcribing",
    ], stages


def test_transcribe_live_chunk_uses_per_channel_offsets():
    """them segments carry the loopback clock's offset, not the mic's.

    The two device clocks start with different latencies; applying the mic
    offset to both channels shifted every them line by the inter-device
    delta and could invert close me/them turns.
    """
    engine = _FakeWhisperXEngine(segments_per_call=[Segment(0.0, 1.0, "текст")])

    segments = transcribe_live_chunk(
        me_samples=_buzz_int16(48_000),
        them_samples=_buzz_int16(48_000),
        me_offset=10.0,
        them_offset=12.5,
        engine_key="local",
        params=default_params(),
        engine=engine,
    )

    by_speaker = {s.speaker: s for s in segments}
    assert by_speaker["me"].start == pytest.approx(10.0)
    assert by_speaker["them"].start == pytest.approx(12.5)


def test_transcribe_live_chunk_resamples_each_channel_from_its_rate():
    """A 44.1 kHz loopback window must be resampled from 44.1 kHz.

    WASAPI loopback runs at the system mix format (often 44.1 kHz); treating
    that buffer as 48 kHz compressed the track to 44100/48000 = 91.875% of
    its real duration, shifting pitch and every live timestamp.
    """
    engine = _FakeWhisperXEngine(segments_per_call=[Segment(0.0, 1.0, "текст")])

    transcribe_live_chunk(
        me_samples=_buzz_int16(48_000),        # exactly 1 s of mic at 48 kHz
        them_samples=_buzz_int16(44_100),      # exactly 1 s of loopback at 44.1 kHz
        me_offset=0.0,
        them_offset=0.0,
        engine_key="local",
        params=default_params(),
        engine=engine,
        me_sample_rate=48_000,
        them_sample_rate=44_100,
    )

    # Both channels must arrive at the engine as ~1 s of 16 kHz audio.
    assert engine.calls[0].size == pytest.approx(16_000, abs=4)
    assert engine.calls[1].size == pytest.approx(16_000, abs=4)

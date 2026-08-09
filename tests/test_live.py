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
        t_offset=60.0,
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
        t_offset=0.0,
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
        t_offset=0.0,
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
        t_offset=0.0,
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
            t_offset=0.0,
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
        t_offset=0.0,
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
        t_offset=0.0,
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

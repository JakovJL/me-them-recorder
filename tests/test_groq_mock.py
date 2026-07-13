"""Mocked Groq engine tests (plan item 21).

We stub the SDK client so no network is needed. The tests verify:
- chunk planning respects duration + overlap
- segment timestamps are offset onto the global timeline
- 429 triggers retry then success
- missing API key raises GroqError
"""
from __future__ import annotations

import numpy as np
import pytest

import transcribe.groq_engine as gm
from transcribe.groq_engine import GroqEngine, GroqError
from transcribe.params import default_params


class _FakeSegment:
    def __init__(self, start, end, text):
        self.start = start
        self.end = end
        self.text = text


class _FakeResponse:
    def __init__(self, segments):
        self.segments = segments


class _FakeTranscriptions:
    def __init__(self, behavior):
        self.behavior = behavior
        self.calls = 0

    def create(self, **kwargs):
        self.calls += 1
        b = self.behavior
        if isinstance(b, Exception):
            raise b
        if callable(b):
            return b(self.calls)
        return b


class _FakeAudio:
    def __init__(self, behavior):
        self.transcriptions = _FakeTranscriptions(behavior)


class _FakeClient:
    def __init__(self, behavior):
        self.audio = _FakeAudio(behavior)


def _resp_with(segs):
    return _FakeResponse([_FakeSegment(*s) for s in segs])


def test_missing_api_key_raises(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    eng = GroqEngine()
    with pytest.raises(GroqError):
        eng.transcribe(__file__, default_params("ru"))


def test_chunk_planning_respects_overlap():
    eng = GroqEngine()
    sr = 16000
    samples = np.zeros(sr * 1300, dtype=np.float32)  # ~21.7 min
    chunks = eng._plan_chunks(samples, sr)
    assert len(chunks) >= 2
    # First chunk starts at 0; second starts one step later, not at chunk end.
    assert chunks[0].start == 0.0
    step_seconds = 600 - 2  # CHUNK - OVERLAP
    assert abs(chunks[1].start - step_seconds) < 1e-6
    # Last chunk must not exceed source length.
    assert chunks[-1].start + chunks[-1].duration <= 1300 + 1e-6


def test_segment_timestamps_offset_onto_timeline(monkeypatch, tmp_path):
    monkeypatch.setenv("GROQ_API_KEY", "test")

    # Build a tiny WAV so _load_mono works without a real file format dependency.
    import soundfile as sf
    wav = tmp_path / "a.wav"
    sf.write(str(wav), np.zeros(16000, dtype=np.float32), 16000)

    eng = GroqEngine()

    # Each call returns one segment at local 1.0s; chunk starts at 100s globally.
    def behavior(_calls):
        return _resp_with([(1.0, 2.0, "привет")])

    eng._make_client = lambda key: _FakeClient(behavior)  # type: ignore
    # Pre-inject a chunk at offset 100s so the global shift is visible.
    eng._plan_chunks = lambda samples, sr: [gm._ChunkPlan(  # type: ignore
        start=100.0, duration=1.0, samples=samples
    )]
    segs = eng.transcribe(wav, default_params("ru"))
    assert len(segs) == 1
    assert abs(segs[0].start - 101.0) < 1e-6
    assert abs(segs[0].end - 102.0) < 1e-6


class _StatusExc(Exception):
    status_code = 429


def test_retry_on_429_then_success(monkeypatch, tmp_path):
    monkeypatch.setenv("GROQ_API_KEY", "test")
    import soundfile as sf
    wav = tmp_path / "a.wav"
    sf.write(str(wav), np.zeros(16000, dtype=np.float32), 16000)

    eng = GroqEngine()
    eng._plan_chunks = lambda samples, sr: [gm._ChunkPlan(  # type: ignore
        start=0.0, duration=1.0, samples=samples
    )]

    # Two 429s then success. Patch sleep to keep the test instant.
    monkeypatch.setattr("time.sleep", lambda _s: None)
    state = {"calls": 0}

    def behavior(_calls):
        state["calls"] += 1
        if state["calls"] < 3:
            raise _StatusExc()
        return _resp_with([(0.0, 1.0, "ок")])

    eng._make_client = lambda key: _FakeClient(behavior)  # type: ignore
    segs = eng.transcribe(wav, default_params("ru"))
    assert state["calls"] == 3
    assert segs[0].text == "ок"


def test_non_retryable_4xx_raises(monkeypatch, tmp_path):
    monkeypatch.setenv("GROQ_API_KEY", "test")
    import soundfile as sf
    wav = tmp_path / "a.wav"
    sf.write(str(wav), np.zeros(16000, dtype=np.float32), 16000)

    eng = GroqEngine()
    eng._plan_chunks = lambda samples, sr: [gm._ChunkPlan(  # type: ignore
        start=0.0, duration=1.0, samples=samples
    )]
    monkeypatch.setattr("time.sleep", lambda _s: None)

    class _BadRequest(Exception):
        status_code = 400

    eng._make_client = lambda key: _FakeClient(_BadRequest())  # type: ignore
    with pytest.raises(_BadRequest):
        eng.transcribe(wav, default_params("ru"))


def test_dedupe_overlap_collapses_seam_duplicates():
    from transcribe.groq_engine import _dedupe_overlap
    from transcribe.types import Segment
    segs = [
        Segment(598.0, 599.0, "Спасибо за внимание"),
        Segment(598.4, 599.4, "спасибо за внимание"),  # seam duplicate
        Segment(612.0, 613.0, "Следующий вопрос"),
    ]
    out = _dedupe_overlap(segs, overlap=2.0)
    assert len(out) == 2
    assert out[0].text == "Спасибо за внимание"
    assert out[1].text == "Следующий вопрос"


def test_dedupe_keeps_distinct_nearby_segments():
    from transcribe.groq_engine import _dedupe_overlap
    from transcribe.types import Segment
    segs = [
        Segment(598.0, 599.0, "Один"),
        Segment(598.5, 599.5, "Два"),  # same time, different text -> keep
    ]
    out = _dedupe_overlap(segs, overlap=2.0)
    assert len(out) == 2

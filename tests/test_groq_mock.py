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
        self.last_kwargs = None

    def create(self, **kwargs):
        self.calls += 1
        self.last_kwargs = kwargs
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


def test_sdk_base_url_has_no_duplicate_openai_prefix():
    client = GroqEngine()._make_client("test-key")
    assert str(client.base_url).rstrip("/") == "https://api.groq.com"


def test_vad_chunking_finds_speech_span_not_anchored_at_zero():
    eng = GroqEngine()
    sr = 16000
    # 40s of near-silence with a 3s speech burst at 27-30s. This mirrors a
    # quiet mic channel: Groq used to anchor the first utterance at 0 even
    # though the real speech starts at ~27s. VAD chunking must place the
    # chunk at the speech, not at 0.
    samples = np.zeros(sr * 40, dtype=np.float32)
    samples[27 * sr:30 * sr] = 1.0
    chunks = eng._plan_chunks(samples, sr)
    assert chunks, "expected at least one speech chunk"
    assert chunks[0].start > 20.0
    assert abs(chunks[0].start - 27.0) < 1.0


def test_vad_spans_detects_silence_as_empty():
    eng = GroqEngine()
    assert eng._vad_spans(np.zeros(16000, dtype=np.float32), 16000) == []


def test_chunk_planning_skips_full_length_silence():
    eng = GroqEngine()
    samples = np.zeros(20 * 16000, dtype=np.float32)
    assert eng._plan_chunks(samples, 16000) == []


def test_vad_ignores_loud_click_and_keeps_quiet_speech():
    eng = GroqEngine()
    sr = 1000
    samples = np.zeros(sr * 60, dtype=np.float32)
    samples[10 * sr] = 1.0
    samples[20 * sr:23 * sr] = 0.002

    spans = eng._vad_spans(samples, sr)

    assert any(start <= 20.1 and end >= 22.9 for start, end in spans)
    assert all(not (start <= 10.0 <= end) for start, end in spans)


def test_vad_drops_isolated_transient():
    eng = GroqEngine()
    sr = 1000
    samples = np.zeros(sr * 10, dtype=np.float32)
    samples[5 * sr:5 * sr + 20] = 1.0

    assert eng._vad_spans(samples, sr) == []


def test_sparse_long_recording_is_grouped_into_bounded_windows():
    eng = GroqEngine()
    sr = 100
    samples = np.ones(sr * 1400, dtype=np.float32) * 0.001
    eng._vad_spans = lambda data, rate: [  # type: ignore
        (10.0, 12.0), (500.0, 502.0), (605.0, 607.0), (1200.0, 1202.0),
    ]

    chunks = eng._plan_chunks(samples, sr)

    assert len(chunks) == 2
    assert all(chunk.duration <= 600.0 for chunk in chunks)
    assert chunks[0].start == pytest.approx(9.7)
    assert chunks[0].duration == pytest.approx(597.6)
    assert chunks[1].start == pytest.approx(1199.7)


def test_parse_verbose_json_dictionary_segments():
    response = _FakeResponse([
        {"start": 0.25, "end": 1.5, "text": " recognized text "},
    ])

    segments = GroqEngine()._parse(response)

    assert len(segments) == 1
    assert segments[0].start == 0.25
    assert segments[0].end == 1.5
    assert segments[0].text == "recognized text"


def test_parse_falls_back_to_aggregate_text():
    class TextOnlyResponse:
        text = " full transcription "

    segments = GroqEngine()._parse(TextOnlyResponse(), fallback_duration=12.0)

    assert len(segments) == 1
    assert segments[0].start == 0.0
    assert segments[0].end == 12.0
    assert segments[0].text == "full transcription"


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

    client = _FakeClient(behavior)
    eng._make_client = lambda key: client  # type: ignore
    # Pre-inject a chunk at offset 100s so the global shift is visible.
    eng._plan_chunks = lambda samples, sr: [gm._ChunkPlan(  # type: ignore
        start=100.0, duration=1.0, samples=samples
    )]
    segs = eng.transcribe(wav, default_params("ru"))
    assert len(segs) == 1
    assert abs(segs[0].start - 101.0) < 1e-6
    assert abs(segs[0].end - 102.0) < 1e-6
    assert client.audio.transcriptions.last_kwargs["response_format"] == "verbose_json"
    assert client.audio.transcriptions.last_kwargs["timestamp_granularities"] == ["segment"]
    assert "timestamps" not in client.audio.transcriptions.last_kwargs


def test_each_cloud_chunk_marks_processing_before_upload(monkeypatch, tmp_path):
    monkeypatch.setenv("GROQ_API_KEY", "test")
    import soundfile as sf
    wav = tmp_path / "a.wav"
    sf.write(str(wav), np.zeros(16000, dtype=np.float32), 16000)

    eng = GroqEngine()
    eng._plan_chunks = lambda samples, sr: [  # type: ignore
        gm._ChunkPlan(start=0.0, duration=1.0, samples=samples),
        gm._ChunkPlan(start=1.0, duration=1.0, samples=samples),
    ]
    eng._make_client = lambda key: _FakeClient(  # type: ignore
        lambda _calls: _resp_with([(0.0, 1.0, "ok")]),
    )

    stages = []
    progress = []
    eng.transcribe(
        wav,
        default_params("en"),
        progress=lambda done, total: progress.append((done, total)),
        stage=stages.append,
    )

    assert stages == ["transcribing", "transcribing"]
    assert progress == [(1, 2), (2, 2)]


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


def test_non_retryable_4xx_raises_groq_error(monkeypatch, tmp_path):
    monkeypatch.setenv("GROQ_API_KEY", "test")
    import soundfile as sf
    wav = tmp_path / "a.wav"
    sf.write(str(wav), np.zeros(16000, dtype=np.float32), 16000)

    eng = GroqEngine()
    eng._plan_chunks = lambda samples, sr: [gm._ChunkPlan(  # type: ignore
        start=0.0, duration=1.0, samples=samples
    )]
    monkeypatch.setattr("time.sleep", lambda _s: None)

    class _Forbidden(Exception):
        status_code = 403

    eng._make_client = lambda key: _FakeClient(_Forbidden())  # type: ignore
    from transcribe.groq_engine import GroqError
    with pytest.raises(GroqError, match="403"):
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

from __future__ import annotations

import numpy as np
import pytest

from transcribe.native_engine import (
    NativeOfflineEngine,
    NativeOfflineError,
    language_hint_for,
    split_silence_spans,
)
from transcribe.params import TranscribeParams


class _FakeClient:
    def __init__(self, segments):
        self.segments = segments
        self.loaded = None
        self.language = None
        self.fed = []
        self.durations = []
        self.result_language = ""

    def load_model(self, path, backend="auto"):
        self.loaded = (path, backend)
        return {}

    def offline_begin(self, language=""):
        self.language = language
        return {}

    def offline_feed(self, pcm16):
        self.fed.append(np.asarray(pcm16))
        return {"buffered_ms": 0}

    def offline_run(self, *, duration_seconds):
        self.durations.append(duration_seconds)
        return {
            "text": "",
            "language": self.result_language,
            "segments": self.segments,
        }


def test_language_hint_single_language_model_always_uses_its_language():
    hint, fell_back = language_hint_for("parakeet-tdt-0.6b-v2-Q8_0", "ru")
    assert hint == "en"
    assert fell_back is False


def test_language_hint_multilingual_uses_supported_request_and_reports_fallback():
    assert language_hint_for("parakeet-tdt-0.6b-v3-Q5_K_M", "ru") == ("ru", False)
    assert language_hint_for("parakeet-tdt-0.6b-v3-Q5_K_M", "ja") == ("", True)
    assert language_hint_for("parakeet-tdt-0.6b-v3-Q5_K_M", "") == ("", False)


def test_split_silence_spans_splits_long_speech():
    samples = np.ones(16000 * 50, dtype=np.float32) * 0.2
    spans = split_silence_spans(samples, max_seconds=20.0)
    assert len(spans) == 3
    assert spans[0][0] == 0
    assert spans[-1][1] == samples.size


def test_split_silence_spans_returns_tiny_input_as_one_span():
    samples = np.ones(int(16000 * 0.4), dtype=np.float32) * 0.2
    assert split_silence_spans(samples, max_seconds=20.0) == [(0, samples.size)]


def test_split_silence_spans_includes_trailing_partial_window():
    samples = np.ones(int(16000 * 1.5), dtype=np.float32) * 0.2
    assert split_silence_spans(samples, max_seconds=20.0) == [(0, samples.size)]


def test_engine_converts_segments_and_uses_hint(tmp_path, monkeypatch):
    from live_model_manager import find_live_model

    info = find_live_model("parakeet-tdt-0.6b-v3-Q5_K_M")
    model_path = tmp_path / info.filename
    model_path.write_bytes(b"gguf")
    monkeypatch.setattr(
        "transcribe.native_engine.validate_model", lambda model_id: model_path
    )
    monkeypatch.setattr("transcribe.native_engine.load_audio_mono", lambda path, **kwargs: np.ones(16000, dtype=np.float32) * 0.1)
    client = _FakeClient([
        {"t0_ms": 100, "t1_ms": 900, "text": " привет "},
        {"t0_ms": 900, "t1_ms": 1200, "text": "  "},
        {"t0_ms": 1200, "t1_ms": 2000, "text": "мир"},
    ])
    engine = NativeOfflineEngine(info.id, client=client)
    segments = engine.transcribe("x.wav", TranscribeParams(language="ru"))
    assert client.language == "ru"
    assert [(s.start, s.end, s.text) for s in segments] == [
        (0.1, 0.9, "привет"),
        (1.2, 2.0, "мир"),
    ]


def test_engine_uses_hint_for_segment_language_when_runtime_reports_none(
    tmp_path, monkeypatch
):
    from live_model_manager import find_live_model

    info = find_live_model("parakeet-tdt-0.6b-v3-Q5_K_M")
    monkeypatch.setattr(
        "transcribe.native_engine.validate_model",
        lambda model_id: tmp_path / info.filename,
    )
    monkeypatch.setattr(
        "transcribe.native_engine.load_audio_mono",
        lambda path, **kwargs: np.ones(16000, dtype=np.float32) * 0.1,
    )
    client = _FakeClient([
        {"t0_ms": 0, "t1_ms": 500, "text": "привет"},
        {"t0_ms": 500, "t1_ms": 900, "text": "мир"},
    ])
    engine = NativeOfflineEngine(info.id, client=client)
    segments = engine.transcribe("x.wav", TranscribeParams(language="ru"))
    assert client.language == "ru"
    assert [s.language for s in segments] == ["ru", "ru"]


def test_engine_prefers_runtime_language_for_segments_on_auto(tmp_path, monkeypatch):
    from live_model_manager import find_live_model

    info = find_live_model("parakeet-tdt-0.6b-v3-Q5_K_M")
    monkeypatch.setattr(
        "transcribe.native_engine.validate_model",
        lambda model_id: tmp_path / info.filename,
    )
    monkeypatch.setattr(
        "transcribe.native_engine.load_audio_mono",
        lambda path, **kwargs: np.ones(16000, dtype=np.float32) * 0.1,
    )
    client = _FakeClient([
        {"t0_ms": 0, "t1_ms": 500, "text": "hello"},
    ])
    client.result_language = "en"
    engine = NativeOfflineEngine(info.id, client=client)
    segments = engine.transcribe("x.wav", TranscribeParams(language="auto"))
    assert client.language == ""
    assert [s.language for s in segments] == ["en"]


def test_engine_flat_quiet_track_saves_empty_transcript(tmp_path, monkeypatch):
    """A flat near-silent track (constant noise / silence, no dynamics) must
    not reach the decoder: normalized +30 dB it would only hallucinate fluent
    speech across a channel where nobody spoke."""
    from live_model_manager import find_live_model

    info = find_live_model("parakeet-tdt-0.6b-v3-Q5_K_M")
    monkeypatch.setattr(
        "transcribe.native_engine.validate_model",
        lambda model_id: tmp_path / info.filename,
    )
    samples = np.ones(16000 * 200, dtype=np.float32) * 0.0001
    monkeypatch.setattr(
        "transcribe.native_engine.load_audio_mono",
        lambda path, **kwargs: samples,
    )

    class _SpanClient(_FakeClient):
        def __init__(self):
            super().__init__([])
            self.begins = 0

        def offline_begin(self, language=""):
            self.begins += 1
            return {}

    client = _SpanClient()
    engine = NativeOfflineEngine(info.id, client=client)
    segments = engine.transcribe("x.wav", TranscribeParams(language="en"))

    assert client.begins == 0
    assert segments == []


def test_engine_quiet_dynamic_track_still_decodes_when_scoped(tmp_path, monkeypatch):
    """A very quiet recording whose speech still peaks far over its noise
    floor must still reach the model (hard-split at the cap), not silently
    save an empty transcript."""
    from live_model_manager import find_live_model

    info = find_live_model("parakeet-tdt-0.6b-v3-Q5_K_M")
    monkeypatch.setattr(
        "transcribe.native_engine.validate_model",
        lambda model_id: tmp_path / info.filename,
    )
    # Speech bursts at -66 dBFS clear neither the absolute -50 dBFS floor
    # nor the adaptive one (it never drops below -60 dBFS), but the 25+ dB
    # gap over the -90 dBFS floor marks the track as real speech.
    samples = np.full(16000 * 200, 3e-5, dtype=np.float32)
    samples[16000 * 10 : 16000 * 12] = 5e-4
    samples[16000 * 100 : 16000 * 102] = 5e-4
    monkeypatch.setattr(
        "transcribe.native_engine.load_audio_mono",
        lambda path, **kwargs: samples,
    )

    class _SpanClient(_FakeClient):
        def __init__(self):
            super().__init__([])
            self.begins = 0

        def offline_begin(self, language=""):
            self.begins += 1
            return {}

        def offline_run(self, *, duration_seconds):
            self.durations.append(duration_seconds)
            return {
                "language": "en",
                "segments": [{"t0_ms": 0, "t1_ms": 500, "text": "hush"}],
            }

    client = _SpanClient()
    engine = NativeOfflineEngine(info.id, client=client)
    segments = engine.transcribe("x.wav", TranscribeParams(language="en"))

    assert client.begins == 2
    assert client.durations == [120.0, 80.0]
    assert [s.text for s in segments] == ["hush", "hush"]
    assert segments[1].start == 120.0


def test_engine_gates_silence_on_raw_levels_not_normalized(
    tmp_path, monkeypatch,
):
    """Regression: a near-silent mic track (silent observer) with one loud
    blip must decode ONLY the blip's span. The old whole-track normalize
    (+30 dB) lifted the noise floor above the silence floor and the decoder
    hallucinated speech across the entire meeting."""
    from live_model_manager import find_live_model

    info = find_live_model("parakeet-tdt-0.6b-v3-Q5_K_M")
    monkeypatch.setattr(
        "transcribe.native_engine.validate_model",
        lambda model_id: tmp_path / info.filename,
    )
    # -74 dBFS noise floor: raw it stays below the -50 dBFS floor; after the
    # old +30 dB normalize it would clear the floor and decode as "speech".
    samples = np.full(16000 * 60, 2e-4, dtype=np.float32)
    samples[16000 * 10 : 16000 * 12] = 0.05  # the only real acoustic event
    monkeypatch.setattr(
        "transcribe.native_engine.load_audio_mono",
        lambda path, **kwargs: samples,
    )

    client = _FakeClient([
        {"t0_ms": 0, "t1_ms": 1500, "text": "okay"},
    ])
    engine = NativeOfflineEngine(info.id, client=client)
    segments = engine.transcribe("x.wav", TranscribeParams(language="en"))

    assert client.durations == [2.0]
    assert [(s.start, s.end, s.text) for s in segments] == [(10.0, 11.5, "okay")]
    # The selected span is normalized on its own before the decode: the raw
    # 0.05 amplitude must arrive amplified to a healthy decoding level.
    assert max(int(abs(client.fed[0]).max()), 1) > 20000


def test_engine_caps_unchunked_model_spans(tmp_path, monkeypatch):
    """A final-only Parakeet (chunk_seconds=0) must not decode a whole
    meeting in one offline span: the runtime's Vulkan buffers scale with the
    span length and a multi-minute span exhausts 4 GiB GPUs (worker exit)."""
    from live_model_manager import find_live_model

    info = find_live_model("parakeet-tdt-0.6b-v3-Q5_K_M")
    assert info.chunk_seconds == 0
    monkeypatch.setattr(
        "transcribe.native_engine.validate_model",
        lambda model_id: tmp_path / info.filename,
    )
    minutes = 10
    samples = np.ones(16000 * 60 * minutes, dtype=np.float32) * 0.2
    monkeypatch.setattr(
        "transcribe.native_engine.load_audio_mono", lambda path, **kwargs:samples
    )

    class _SpanClient(_FakeClient):
        def __init__(self):
            super().__init__([])
            self.begins = 0

        def offline_begin(self, language=""):
            self.begins += 1
            self.language = language
            return {}

        def offline_run(self, *, duration_seconds):
            self.durations.append(duration_seconds)
            return {
                "language": "en",
                "segments": [
                    {"t0_ms": 0, "t1_ms": 1000, "text": "chunk"}
                ],
            }

    client = _SpanClient()
    engine = NativeOfflineEngine(info.id, client=client)
    seen = []
    segments = engine.transcribe(
        "x.wav", TranscribeParams(language="en"),
        progress=lambda done, total: seen.append((done, total)),
    )

    assert client.begins > 1
    assert max(client.durations) <= 120.0
    assert len(segments) == client.begins
    assert segments[0].start == 0.0
    assert segments[-1].start >= minutes * 60 - 120
    # Progress units are spans, not samples: small counts that survive the
    # frontend's phase encoding, ending at (spans, spans).
    assert seen[0] == (1, client.begins)
    assert seen[-1] == (client.begins, client.begins)
    assert max(done for done, _ in seen) <= client.begins


def test_engine_unknown_model_raises():
    with pytest.raises(NativeOfflineError):
        NativeOfflineEngine("nope").transcribe("x.wav", TranscribeParams(language="ru"))


def test_engine_collapses_client_failures_to_native_offline_error(
    tmp_path, monkeypatch
):
    from live_model_manager import find_live_model

    info = find_live_model("parakeet-tdt-0.6b-v2-Q8_0")
    monkeypatch.setattr(
        "transcribe.native_engine.validate_model",
        lambda model_id: tmp_path / info.filename,
    )
    monkeypatch.setattr(
        "transcribe.native_engine.load_audio_mono",
        lambda path, **kwargs: np.ones(16000, dtype=np.float32) * 0.1,
    )

    class _BrokenClient(_FakeClient):
        def offline_run(self, *, duration_seconds):
            raise RuntimeError("worker crashed")

    engine = NativeOfflineEngine(info.id, client=_BrokenClient([]))
    with pytest.raises(NativeOfflineError, match="offline decode failed"):
        engine.transcribe("x.wav", TranscribeParams(language="en"))


@pytest.mark.parametrize(
    "worker_error",
    ["offline buffer limit exceeded", "invalid pcm16 payload"],
)
def test_engine_surfaces_offline_feed_worker_errors(
    tmp_path, monkeypatch, worker_error
):
    """The sidecar's offline_feed rejections must reach callers as
    NativeOfflineError, not leak the raw LiveRuntimeWorkerError."""
    from live_model_manager import find_live_model
    from live_runtime_client import LiveRuntimeClient, LiveRuntimeWorkerError

    info = find_live_model("parakeet-tdt-0.6b-v3-Q5_K_M")
    monkeypatch.setattr(
        "transcribe.native_engine.validate_model",
        lambda model_id: tmp_path / info.filename,
    )
    monkeypatch.setattr(
        "transcribe.native_engine.load_audio_mono",
        lambda path, **kwargs: np.ones(16000, dtype=np.float32) * 0.1,
    )
    client = LiveRuntimeClient(model_root=tmp_path)

    def fake_request(method, params, timeout=30.0):
        if method == "offline_feed":
            raise LiveRuntimeWorkerError(worker_error)
        return {}

    monkeypatch.setattr(client, "_request", fake_request)
    engine = NativeOfflineEngine(info.id, client=client)
    with pytest.raises(NativeOfflineError, match=worker_error):
        engine.transcribe("x.wav", TranscribeParams(language="en"))


def test_engine_lets_progress_callback_errors_escape(tmp_path, monkeypatch):
    from live_model_manager import find_live_model

    info = find_live_model("parakeet-tdt-0.6b-v2-Q8_0")
    monkeypatch.setattr(
        "transcribe.native_engine.validate_model",
        lambda model_id: tmp_path / info.filename,
    )
    monkeypatch.setattr(
        "transcribe.native_engine.load_audio_mono",
        lambda path, **kwargs: np.ones(16000, dtype=np.float32) * 0.1,
    )

    class _Cancelled(Exception):
        pass

    def progress(done, total):
        raise _Cancelled()

    client = _FakeClient(
        [{"t0_ms": 0, "t1_ms": 500, "text": "hello"}]
    )
    engine = NativeOfflineEngine(info.id, client=client)
    with pytest.raises(_Cancelled):
        engine.transcribe(
            "x.wav", TranscribeParams(language="en"), progress=progress
        )


def test_engine_offsets_each_span_for_a_chunked_model(tmp_path, monkeypatch):
    from live_model_manager import find_live_model

    info = find_live_model("gigaam-v3-e2e-rnnt-Q8_0")
    assert info.chunk_seconds > 0, "the multi-span path needs a chunked model"
    monkeypatch.setattr(
        "transcribe.native_engine.validate_model",
        lambda model_id: tmp_path / info.filename,
    )
    loud = np.ones(16000 * 2, dtype=np.float32) * 0.2
    silence = np.zeros(16000 * 2, dtype=np.float32)
    samples = np.concatenate([loud, silence, loud])
    monkeypatch.setattr(
        "transcribe.native_engine.load_audio_mono", lambda path, **kwargs:samples
    )

    class _SpanClient(_FakeClient):
        def __init__(self):
            super().__init__([])
            self.queued = [
                {
                    "language": "ru",
                    "segments": [{"t0_ms": 100, "t1_ms": 900, "text": "раз"}],
                },
                {
                    "language": "ru",
                    "segments": [{"t0_ms": 200, "t1_ms": 1000, "text": "два"}],
                },
            ]

        def offline_run(self, *, duration_seconds):
            self.durations.append(duration_seconds)
            return self.queued.pop(0)

    client = _SpanClient()
    engine = NativeOfflineEngine(info.id, client=client)
    segments = engine.transcribe("x.wav", TranscribeParams(language="ru"))

    assert client.durations == [2.0, 2.0]
    assert [(s.start, s.end, s.text) for s in segments] == [
        (0.1, 0.9, "раз"),
        (4.2, 5.0, "два"),
    ]

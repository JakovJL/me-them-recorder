from __future__ import annotations

import threading
import weakref
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import soundfile as sf

import transcribe.offline as offline
from live_model_manager import LiveModelError


class ReplayFakeClient:
    """Streams a scripted committed transcript for any feed."""

    def __init__(self, text="привет мир. "):
        self.text = text
        self.fed_ms = 0
        self.loaded = None
        self.begins = []
        self.peaks = []

    def hello(self): ...
    def load_model(self, path, backend):
        self.loaded = path

    def begin(self, stream, language, context_right=None):
        self.begins.append((stream, language, context_right))

    def feed(self, stream, samples):
        self.fed_ms += int(samples.size / 16)  # 16 samples per ms
        self.peaks.append(int(np.abs(samples).max()) if samples.size else 0)
        chunk = self.text * max(1, samples.size // 16000)
        return {
            "committed": chunk,
            "unstable": "",
            "input_ms": self.fed_ms,
        }

    def finalize(self, stream):
        return {"committed": self.text, "unstable": "", "input_ms": self.fed_ms}

    def unload_model(self): ...


@pytest.fixture
def wired(monkeypatch, tmp_path):
    fake = ReplayFakeClient()
    monkeypatch.setattr(offline, "get_live_runtime_client", lambda: fake)
    monkeypatch.setattr(
        offline, "validate_model", lambda model_id: tmp_path / "model.gguf"
    )
    monkeypatch.setattr(offline, "supports_offline_context", lambda: True)
    return fake


def _audio(seconds=1.0):
    return (np.sin(np.linspace(0.0, 440 * 2 * np.pi, int(16000 * seconds))) * 9000)


def _spanned_track(loud_seconds=2.0, gap_seconds=8.0):
    """Loud — silence — loud at raw speech level (0.25 ≈ −12 dBFS)."""
    loud = np.full(int(16000 * loud_seconds), 0.25, dtype=np.float32)
    quiet = np.zeros(int(16000 * gap_seconds), dtype=np.float32)
    return np.concatenate([loud, quiet, loud])


def test_decode_feeds_only_speech_spans(monkeypatch, wired):
    """Silence between speech runs never reaches the runtime: the streaming
    decoder fed 34 minutes of amplified room noise hallucinates a speaking
    "me" (α.281). 12 s of audio with an 8 s gap must feed just 4 s."""
    monkeypatch.setattr(
        offline, "load_audio_mono",
        lambda path, normalize=True: _spanned_track(),
    )
    offline.decode_recording({"me": Path("a.opus")}, "model", "ru")
    assert wired.fed_ms == 4000  # 2 s + 2 s, the 8 s gap is gone


def test_decode_flat_silent_track_saves_empty_transcript(monkeypatch, wired):
    """A flat below-floor track (silence / constant noise) decodes nothing:
    an honest empty final instead of hallucinated lines, and the model is
    never even loaded."""
    monkeypatch.setattr(
        offline, "load_audio_mono",
        lambda path, normalize=True: np.full(16000 * 30, 1e-4, dtype=np.float32),
    )
    segments = offline.decode_recording({"me": Path("a.opus")}, "model", "ru")
    assert segments == []
    assert wired.loaded is None
    assert wired.fed_ms == 0


def test_decode_quiet_dynamic_track_falls_back_to_whole_track(monkeypatch, wired):
    """Speech below the floor that still peaks far over its noise floor is
    real (if quiet) audio: the whole track decodes, normalized."""
    samples = np.full(16000 * 4, 3e-5, dtype=np.float32)
    samples[16000:32000] = 5e-4  # -66 dBFS: below even the adaptive floor
    monkeypatch.setattr(
        offline, "load_audio_mono", lambda path, normalize=True: samples
    )
    offline.decode_recording({"me": Path("a.opus")}, "model", "ru")
    assert wired.fed_ms == 4000
    # The whole-track fallback normalizes: the quiet speech is amplified by
    # the full +30 dB gain cap (raw int16 peak ~18 -> ~580), not fed at its
    # inaudible raw level.
    assert max(wired.peaks) > 400


def test_decode_maps_segments_back_over_removed_silence(monkeypatch, wired):
    """Timestamps survive span concatenation: a line decoded from the second
    span lands at its true position, and no segment body sits inside the
    removed gap."""
    monkeypatch.setattr(
        offline, "load_audio_mono",
        lambda path, normalize=True: _spanned_track(),
    )
    segments = offline.decode_recording({"me": Path("a.opus")}, "model", "ru")
    assert segments, "the scripted fake must produce at least one line"
    for segment in segments:
        in_first = segment.start < 3.6 and segment.end < 3.6
        in_second = segment.start >= 9.4
        assert in_first or in_second, (
            f"segment {segment.start:.1f}-{segment.end:.1f} "
            "leaks into the removed silence gap"
        )


def test_start_at_decodes_only_the_rest_and_keeps_the_true_times(monkeypatch, wired):
    # Words at 0-2 s and at 10-12 s; the first ones are already known.
    monkeypatch.setattr(
        offline, "load_audio_mono", lambda path, normalize=True: _spanned_track(),
    )
    seen = []
    segments = offline.decode_recording(
        {"me": Path("a.opus")}, "model", "ru", start_at={"me": 9.0}, progress=seen.append,
    )

    assert wired.fed_ms < 3_500, "the first words are not recognized again"
    assert segments and all(9.0 <= s.start <= s.end <= 12.1 for s in segments)
    assert segments[0].start >= 9.4, "on the timeline of the whole recording"
    assert seen == sorted(seen) and seen[-1] == 1.0


def test_start_at_moves_only_its_own_channel(monkeypatch, wired):
    monkeypatch.setattr(
        offline, "load_audio_mono", lambda path, normalize=True: _spanned_track(),
    )
    monkeypatch.setattr(offline.sf, "info", lambda _path: SimpleNamespace(duration=12.0))
    seen = []
    segments = offline.decode_recording(
        {"me": Path("a.opus"), "them": Path("b.opus")}, "model", "ru",
        start_at={"me": 9.0, "them": 0.0}, progress=seen.append,
    )
    # 3 s of one track and 12 s of the other are left to do.
    assert 0.2 in [round(value, 3) for value in seen] and seen == sorted(seen)
    first = {who: min(s.start for s in segments if s.speaker == who) for who in ("me", "them")}
    assert first["me"] >= 9.4 and first["them"] < 1.0


def test_start_at_past_the_end_of_one_track_leaves_the_other(monkeypatch, wired):
    monkeypatch.setattr(
        offline, "load_audio_mono", lambda path, normalize=True: _spanned_track(),
    )
    segments = offline.decode_recording(
        {"me": Path("a.opus"), "them": Path("b.opus")}, "model", "ru",
        start_at={"me": 500.0, "them": 9.0},
    )
    assert {s.speaker for s in segments} == {"them"}


def test_decode_replays_both_channels_with_context(monkeypatch, wired, tmp_path):
    monkeypatch.setattr(
        offline, "load_audio_mono", lambda path, normalize=True: _audio(1.0)
    )
    segments = offline.decode_recording(
        {"me": Path("a.opus"), "them": Path("b.opus")},
        "nemotron-3.5-asr-streaming-0.6b-Q8_0",
        "ru",
    )
    assert wired.loaded == tmp_path / "model.gguf"
    assert ("me", "ru-RU", 13) in wired.begins
    assert ("them", "ru-RU", 13) in wired.begins
    assert segments and all(s.speaker in ("me", "them") for s in segments)


def test_decode_drops_context_without_capability(monkeypatch, wired, tmp_path):
    monkeypatch.setattr(offline, "supports_offline_context", lambda: False)
    monkeypatch.setattr(offline, "load_audio_mono", lambda path, normalize=True: _audio(1.0))
    offline.decode_recording(
        {"me": Path("a.opus")}, "nemotron-3.5-asr-streaming-0.6b-Q8_0", "ru"
    )
    assert all(call[2] is None for call in wired.begins)


def test_decode_cancel_raises_between_chunks(monkeypatch, wired, tmp_path):
    monkeypatch.setattr(offline, "load_audio_mono", lambda path, normalize=True: _audio(4.0))
    cancel = threading.Event()
    seen = []

    def progress(fraction):
        seen.append(fraction)
        if len(seen) == 2:
            cancel.set()

    with pytest.raises(offline.OfflineDecodeCancelled):
        offline.decode_recording(
            {"me": Path("a.opus")},
            "nemotron-3.5-asr-streaming-0.6b-Q8_0",
            "ru",
            progress=progress,
            cancel=cancel,
        )


def test_decode_rejects_unknown_model(monkeypatch, wired):
    def reject(model_id):
        raise LiveModelError("not_found", "unknown streaming model")

    monkeypatch.setattr(offline, "validate_model", reject)
    with pytest.raises(offline.OfflineDecodeError, match="not_found"):
        offline.decode_recording(
            {"me": Path("a.opus")}, "not-a-model", "ru"
        )


def test_decode_wraps_runtime_feed_failure(monkeypatch, wired):
    monkeypatch.setattr(offline, "load_audio_mono", lambda path, normalize=True: _audio(1.0))

    class ExplodingClient(ReplayFakeClient):
        def feed(self, stream, samples):
            raise RuntimeError("boom")

    monkeypatch.setattr(
        offline, "get_live_runtime_client", lambda: ExplodingClient()
    )
    with pytest.raises(offline.OfflineDecodeError, match="boom"):
        offline.decode_recording(
            {"me": Path("a.opus")}, "nemotron-3.5-asr-streaming-0.6b-Q8_0", "ru"
        )


@pytest.fixture
def replay_events(monkeypatch, wired):
    events = []
    for method in ("start", "feed", "finalize", "abort"):
        original = getattr(offline.StreamingCoordinator, method)

        def observe(self, *args, _method=method, _original=original, **kwargs):
            if _method == "feed":
                events.append(("feed", args[0], args[1].size, args[2], kwargs["timeline_start"]))
            else:
                events.append((_method,))
            return _original(self, *args, **kwargs)

        monkeypatch.setattr(offline.StreamingCoordinator, method, observe)
    return events


def test_decode_feeds_and_releases_each_track_before_loading_next(monkeypatch, replay_events):
    refs = []
    released_before_load = []

    def load(path, normalize=True):
        released_before_load.append(all(ref() is None for ref in refs))
        replay_events.append(("load", path.name))
        pcm = np.full(20000, 0.25, dtype=np.float32)
        refs.append(weakref.ref(pcm))
        return pcm

    monkeypatch.setattr(offline, "load_audio_mono", load)
    offline.decode_recording({"them": Path("b.opus"), "me": Path("a.opus")}, "model", "ru")
    assert released_before_load == [True, True]
    assert all(ref() is None for ref in refs)
    assert replay_events == [
        ("load", "b.opus"), ("start",),
        ("feed", "them", 16000, 16000, 0.0),
        ("feed", "them", 4000, 16000, 0.0),
        ("load", "a.opus"),
        ("feed", "me", 16000, 16000, 0.0),
        ("feed", "me", 4000, 16000, 0.0),
        ("finalize",),
    ]


def test_decode_converts_only_bounded_chunks_with_identical_pcm(monkeypatch, wired):
    pcm = np.resize(np.array([-2, -1, -0.5, 0, 0.5, 1, 2], dtype=np.float64), 32007)
    monkeypatch.setattr(offline, "load_audio_mono", lambda path, normalize=True: pcm)
    conversion_sizes = []
    fed = []
    original_rint = np.rint
    original_feed = offline.StreamingCoordinator.feed

    def rint(value, *args, **kwargs):
        conversion_sizes.append(value.size)
        return original_rint(value, *args, **kwargs)

    def feed(self, stream, samples, rate, *, timeline_start):
        fed.append(samples.copy())
        return original_feed(self, stream, samples, rate, timeline_start=timeline_start)

    monkeypatch.setattr(np, "rint", rint)
    monkeypatch.setattr(offline.StreamingCoordinator, "feed", feed)
    offline.decode_recording({"me": Path("a.opus")}, "model", "ru")
    assert conversion_sizes == [16000, 16000, 7]
    assert all(samples.dtype == np.int16 for samples in fed)
    # The prepared feed is span-normalized before the bounded chunk
    # conversion: the expectation applies the same normalization, then the
    # identical int16 round-trip must hold for every chunk.
    from audio.preprocess import robust_normalize

    expected = np.clip(
        np.rint(robust_normalize(pcm.astype(np.float32)) * 32767.0),
        -32768, 32767,
    ).astype(np.int16)
    np.testing.assert_array_equal(np.concatenate(fed), expected)


def test_decode_progress_weights_durations_and_counts_partial_chunks(monkeypatch, wired):
    probes = []
    loads = []
    seen = []

    def info(path):
        probes.append(Path(path).name)
        return SimpleNamespace(duration=1.25 if Path(path).name == "a.opus" else 2.75)

    def load(path, normalize=True):
        loads.append(path.name)
        return np.full(20000 if path.name == "a.opus" else 44000, 0.25, dtype=np.float32)

    monkeypatch.setattr(sf, "info", info)
    monkeypatch.setattr(offline, "load_audio_mono", load)
    offline.decode_recording(
        {"me": Path("a.opus"), "them": Path("b.opus")}, "model", "ru", progress=seen.append,
    )
    assert probes == ["a.opus", "b.opus"]
    assert loads == ["a.opus", "b.opus"]
    assert seen == pytest.approx([0.25, 0.3125, 0.5625, 0.8125, 1.0])


@pytest.mark.parametrize("duration", [None, 0.0, -1.0, float("nan"), float("inf")])
def test_decode_unknown_metadata_uses_fixed_track_progress(monkeypatch, wired, duration):
    loads = []
    seen = []

    def info(path):
        if Path(path).name == "a.opus":
            return SimpleNamespace(duration=1.25)
        if duration is None:
            raise RuntimeError("metadata unavailable")
        return SimpleNamespace(duration=duration)

    def load(path, normalize=True):
        loads.append(path.name)
        return np.full(20000 if path.name == "a.opus" else 44000, 0.25, dtype=np.float32)

    monkeypatch.setattr(sf, "info", info)
    monkeypatch.setattr(offline, "load_audio_mono", load)
    offline.decode_recording(
        {"me": Path("a.opus"), "them": Path("b.opus")}, "model", "ru", progress=seen.append,
    )
    assert loads == ["a.opus", "b.opus"]
    assert seen == pytest.approx([0.4, 0.5, 0.5 + 2 / 11, 0.5 + 4 / 11, 1.0])


def test_decode_metadata_mismatch_cannot_finish_before_last_track(monkeypatch, wired):
    monkeypatch.setattr(sf, "info", lambda path, normalize=True: SimpleNamespace(duration=0.1))
    monkeypatch.setattr(offline, "load_audio_mono", lambda path, normalize=True: np.full(32000, 0.25, dtype=np.float32))
    seen = []
    offline.decode_recording(
        {"me": Path("a.opus"), "them": Path("b.opus")}, "model", "ru", progress=seen.append,
    )
    assert seen == pytest.approx([0.25, 0.5, 0.75, 1.0])


@pytest.mark.parametrize("when", ["before", "metadata", "load", "track_end", "last_chunk"])
def test_decode_cancel_stops_before_more_work(monkeypatch, replay_events, when):
    cancel = threading.Event()
    loads = []
    probes = []
    seen = []

    def info(path):
        probes.append(Path(path).name)
        if when == "metadata":
            cancel.set()
        return SimpleNamespace(duration=1.0)

    def load(path, normalize=True):
        loads.append(path.name)
        if when == "load":
            cancel.set()
        return np.full(16000, 0.25, dtype=np.float32)

    def progress(fraction):
        seen.append(fraction)
        if when == "track_end" or (when == "last_chunk" and fraction == 1.0):
            cancel.set()

    monkeypatch.setattr(sf, "info", info)
    monkeypatch.setattr(offline, "load_audio_mono", load)
    if when == "before":
        cancel.set()
    with pytest.raises(offline.OfflineDecodeCancelled):
        offline.decode_recording(
            {"me": Path("a.opus"), "them": Path("b.opus")}, "model", "ru",
            progress=progress, cancel=cancel,
        )
    assert ("finalize",) not in replay_events
    if when in ("before", "metadata", "load"):
        assert replay_events == []
        assert loads == (["a.opus"] if when == "load" else [])
        if when == "before":
            assert probes == []
        if when == "metadata":
            assert probes == ["a.opus"]
    else:
        assert loads == (["a.opus"] if when == "track_end" else ["a.opus", "b.opus"])
        assert replay_events[-1] == ("abort",)
        assert len(seen) == (1 if when == "track_end" else 2)


def test_decode_later_audio_failure_aborts_without_finalizing(monkeypatch, replay_events):
    def load(path, normalize=True):
        if path.name == "b.opus":
            raise OSError("later track failed")
        return np.full(16000, 0.25, dtype=np.float32)

    monkeypatch.setattr(offline, "load_audio_mono", load)
    with pytest.raises(offline.OfflineDecodeError, match="later track failed") as caught:
        offline.decode_recording({"me": Path("a.opus"), "them": Path("b.opus")}, "model", "ru")
    assert isinstance(caught.value.__cause__, OSError)
    assert replay_events == [("start",), ("feed", "me", 16000, 16000, 0.0), ("abort",)]


@pytest.mark.parametrize("paths", [{}, {"me": Path("a.opus"), "them": Path("b.opus")}])
def test_decode_empty_audio_does_not_start_runtime(monkeypatch, replay_events, paths):
    monkeypatch.setattr(offline, "load_audio_mono", lambda path, normalize=True: np.zeros(0, dtype=np.float32))
    seen = []
    with pytest.raises(offline.OfflineDecodeError, match="no decodable audio"):
        offline.decode_recording(paths, "model", "ru", progress=seen.append)
    assert replay_events == []
    assert seen == []


@pytest.mark.parametrize("empty", ["a.opus", "b.opus"])
def test_decode_empty_track_keeps_other_track_and_completes_progress(monkeypatch, replay_events, empty):
    monkeypatch.setattr(
        offline, "load_audio_mono",
        lambda path, normalize=True: np.zeros(0, dtype=np.float32) if path.name == empty else np.full(16000, 0.25, dtype=np.float32),
    )
    seen = []
    offline.decode_recording(
        {"me": Path("a.opus"), "them": Path("b.opus")}, "model", "ru", progress=seen.append,
    )
    feeds = [event for event in replay_events if event[0] == "feed"]
    assert feeds == [("feed", "them" if empty == "a.opus" else "me", 16000, 16000, 0.0)]
    assert seen[-1] == 1.0
    assert seen == sorted(seen)
    assert replay_events[-1] == ("finalize",)


def test_decode_wraps_audio_decode_failure(monkeypatch, wired):
    def broken(path, normalize=True):
        raise OSError("cannot decode opus")

    monkeypatch.setattr(offline, "load_audio_mono", broken)
    with pytest.raises(offline.OfflineDecodeError, match="cannot decode opus"):
        offline.decode_recording(
            {"me": Path("a.opus")}, "nemotron-3.5-asr-streaming-0.6b-Q8_0", "ru"
        )

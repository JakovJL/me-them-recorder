from __future__ import annotations

import numpy as np
import pytest

from live_runtime_client import LiveRuntimeWorkerError
from transcribe.streaming import (
    BATCH_MS,
    BATCH_SAMPLES,
    _COMMIT_TAIL_PAD_S,
    _LIVE_GATE_FLOOR_RMS,
    _LIVE_GATE_TRAILING_BATCHES,
    StreamingCoordinator,
)


class FakeClient:
    def __init__(self):
        self.calls = []
        self.responses = {
            "me": [
                {"committed": "hello ", "unstable": "world", "input_ms": 320},
                {"committed": "hello world", "unstable": "", "input_ms": 640},
            ],
            "them": [
                {"committed": "bonjour", "unstable": "", "input_ms": 320},
            ],
        }

    def hello(self):
        self.calls.append(("hello",))

    def load_model(self, path, backend):
        self.calls.append(("load", path, backend))

    def begin(self, stream, language, context_right=None):
        self.calls.append(("begin", stream, language, context_right))

    def feed(self, stream, samples):
        self.calls.append(("feed", stream, len(samples)))
        return self.responses[stream].pop(0)

    def finalize(self, stream):
        self.calls.append(("finalize", stream))
        return {"committed": "hello world" if stream == "me" else "bonjour", "unstable": "", "input_ms": 640}

    def unload_model(self):
        self.calls.append(("unload",))


def test_streaming_uses_one_model_two_sessions_and_emits_deltas(tmp_path):
    client = FakeClient()
    events = []
    now = [0.0]
    coordinator = StreamingCoordinator(
        client, events.append, generation=7, clock=lambda: now[0]
    )
    coordinator.start(tmp_path / "model.gguf", backend="cpu", language="en")

    coordinator.feed("me", np.zeros(BATCH_SAMPLES, dtype=np.int16), 16_000, timeline_start=1.0)
    now[0] = 0.3
    coordinator.feed("them", np.zeros(BATCH_SAMPLES, dtype=np.int16), 16_000, timeline_start=1.1)
    now[0] = 0.6
    coordinator.feed("me", np.zeros(BATCH_SAMPLES, dtype=np.int16), 16_000, timeline_start=1.0)
    segments = coordinator.finalize()

    assert [call[:2] for call in client.calls[:4]] == [
        ("hello",), ("load", tmp_path / "model.gguf"), ("begin", "me"), ("begin", "them")
    ]
    assert client.calls[2:4] == [
        ("begin", "me", "en-US", None),
        ("begin", "them", "en-US", None),
    ]
    # Committed deltas are buffered and flushed as complete lines, not one
    # segment per recognizer commit.
    assert [(item.speaker, item.text) for item in segments] == [
        ("me", "hello world"), ("them", "bonjour")
    ]
    # A committed prefix that is still waiting for a sentence boundary must
    # stay visible next to the replaceable suffix instead of disappearing.
    assert any(
        event["unstable"]["text"] == "hello world"
        for event in events
        if event["unstable"]
    )
    assert all(event["generation"] == 7 for event in events)
    assert client.calls[-1] == ("unload",)


def test_start_passes_offline_context_right(tmp_path):
    client = FakeClient()
    coordinator = StreamingCoordinator(client, lambda event: None, generation=1)
    coordinator.start(
        tmp_path / "m.gguf", backend="cpu", language="ru", context_right=13
    )
    assert client.calls[2] == ("begin", "me", "ru-RU", 13)
    assert client.calls[3] == ("begin", "them", "ru-RU", 13)
    coordinator.abort()


def test_live_runtime_manager_offline_context_capability(monkeypatch):
    import live_runtime_manager

    monkeypatch.setattr(
        live_runtime_manager,
        "snapshot",
        lambda *a, **k: {"capabilities": ["streaming", "offline-context"]},
    )
    assert live_runtime_manager.supports_offline_context() is True

    monkeypatch.setattr(
        live_runtime_manager,
        "snapshot",
        lambda *a, **k: {"capabilities": ["streaming"]},
    )
    assert live_runtime_manager.supports_offline_context() is False

    monkeypatch.setattr(live_runtime_manager, "snapshot", lambda *a, **k: {})
    assert live_runtime_manager.supports_offline_context() is False


def test_streaming_resamples_and_flushes_short_tail(tmp_path):
    client = FakeClient()
    coordinator = StreamingCoordinator(client, lambda _event: None, generation=1)
    coordinator.start(tmp_path / "model.gguf", backend="auto", language="auto")

    coordinator.feed(
        "them",
        np.zeros(BATCH_SAMPLES, dtype=np.int16),
        48_000,
        timeline_start=0.0,
    )
    coordinator.finalize()

    feed = next(call for call in client.calls if call[0] == "feed")
    assert feed[:2] == ("feed", "them")
    assert abs(feed[2] - BATCH_SAMPLES // 3) <= 1


def test_streaming_rejects_rewritten_committed_prefix(tmp_path):
    client = FakeClient()
    coordinator = StreamingCoordinator(client, lambda _event: None, generation=1)
    coordinator.start(tmp_path / "model.gguf", backend="auto", language="en")
    coordinator.feed(
        "me",
        np.zeros(BATCH_SAMPLES, dtype=np.int16),
        16_000,
        timeline_start=0.0,
    )
    client.responses["me"][0] = {
        "committed": "rewritten",
        "unstable": "",
        "input_ms": 640,
    }

    with pytest.raises(LiveRuntimeWorkerError, match="rewrote committed"):
        coordinator.feed(
            "me",
            np.zeros(BATCH_SAMPLES, dtype=np.int16),
            16_000,
            timeline_start=0.0,
        )

    coordinator.abort()


def test_streaming_flushes_sentences_not_fragments(tmp_path):
    class SentenceClient:
        def __init__(self):
            self.responses = {
                "me": [
                    {"committed": "Hel", "unstable": "", "input_ms": 320},
                    {"committed": "Hello", "unstable": "", "input_ms": 640},
                    {"committed": "Hello hello", "unstable": "Oh", "input_ms": 960},
                    {"committed": "Hello hello! ", "unstable": "Oh h", "input_ms": 1280},
                    {"committed": "Hello hello! Oh hello!", "unstable": "", "input_ms": 1600},
                    {"committed": "Hello hello! Oh hello!", "unstable": "", "input_ms": 1600},
                ]
            }

        def hello(self):
            pass

        def load_model(self, _path, _backend):
            pass

        def begin(self, _stream, _language, context_right=None):
            pass

        def _next(self, stream):
            script = self.responses.get(stream)
            return script.pop(0) if script else {
                "committed": "", "unstable": "", "input_ms": 0
            }

        def feed(self, _stream, _samples):
            return self._next(_stream)

        def finalize(self, _stream):
            return self._next(_stream)

        def unload_model(self):
            pass

    client = SentenceClient()
    events = []
    coordinator = StreamingCoordinator(client, events.append, generation=1)
    coordinator.start(tmp_path / "model.gguf", backend="auto", language="en")

    voiced = (np.sin(np.arange(BATCH_SAMPLES) * 0.1) * 2000).astype(np.int16)
    for _ in range(5):
        coordinator.feed(
            "me",
            voiced,
            16_000,
            timeline_start=1.0,
        )
    segments = coordinator.finalize()

    # Word fragments rejoin into "Hello hello!" (flushed at the "!"), and the
    # second sentence is flushed by the finalize.
    assert [item.text for item in segments] == ["Hello hello!", "Oh hello!"]
    assert [item.speaker for item in segments] == ["me", "me"]
    # The first sentence is committed with its end time, not its start.
    assert segments[0].end == pytest.approx(1.0 + 1280 / 1000.0)
    assert segments[0].start == pytest.approx(1.0)


def test_streaming_splits_multiple_sentences_in_one_commit(tmp_path):
    class MultiSentenceClient:
        def __init__(self):
            self.responses = {
                "me": [
                    {"committed": "One. Two? Three!", "unstable": "", "input_ms": 960},
                    {"committed": "One. Two? Three!", "unstable": "", "input_ms": 960},
                ]
            }

        def hello(self):
            pass

        def load_model(self, _path, _backend):
            pass

        def begin(self, _stream, _language, context_right=None):
            pass

        def _next(self, stream):
            script = self.responses.get(stream)
            return script.pop(0) if script else {
                "committed": "", "unstable": "", "input_ms": 0
            }

        def feed(self, _stream, _samples):
            return self._next(_stream)

        def finalize(self, _stream):
            return self._next(_stream)

        def unload_model(self):
            pass

    client = MultiSentenceClient()
    events = []
    coordinator = StreamingCoordinator(client, events.append, generation=1)
    coordinator.start(tmp_path / "model.gguf", backend="auto", language="en")

    coordinator.feed(
        "me",
        np.zeros(BATCH_SAMPLES, dtype=np.int16),
        16_000,
        timeline_start=0.0,
    )
    segments = coordinator.finalize()

    assert [item.text for item in segments] == ["One.", "Two?", "Three!"]
    # Monotonic non-overlapping timeline across the split.
    assert segments[0].end <= segments[1].start
    assert segments[1].end <= segments[2].start


def test_streaming_shows_unpunctuated_tail_before_finalize(tmp_path):
    class NoPunctuationClient:
        def __init__(self):
            self.responses = {
                "me": [
                    {"committed": "no ", "unstable": "", "input_ms": 320},
                    {"committed": "no punctuation here", "unstable": "", "input_ms": 640},
                    {"committed": "no punctuation here", "unstable": "", "input_ms": 640},
                ]
            }

        def hello(self):
            pass

        def load_model(self, _path, _backend):
            pass

        def begin(self, _stream, _language, context_right=None):
            pass

        def _next(self, stream):
            script = self.responses.get(stream)
            return script.pop(0) if script else {
                "committed": "", "unstable": "", "input_ms": 0
            }

        def feed(self, _stream, _samples):
            return self._next(_stream)

        def finalize(self, _stream):
            return self._next(_stream)

        def unload_model(self):
            pass

    client = NoPunctuationClient()
    events = []
    now = [0.0]
    coordinator = StreamingCoordinator(
        client, events.append, generation=1, clock=lambda: now[0]
    )
    coordinator.start(tmp_path / "model.gguf", backend="auto", language="en")

    coordinator.feed(
        "me",
        np.zeros(BATCH_SAMPLES, dtype=np.int16),
        16_000,
        timeline_start=0.0,
    )
    now[0] = 0.3
    coordinator.feed(
        "me",
        np.zeros(BATCH_SAMPLES, dtype=np.int16),
        16_000,
        timeline_start=0.0,
    )
    # The durable segment is still held until a sentence boundary/finalize,
    # but the live drawer must show the replaceable tail while recording.
    assert events[-1]["unstable"]["text"] == "no punctuation here"
    assert coordinator.segments == []

    segments = coordinator.finalize()

    # No sentence punctuation: the text stays buffered for the final segment.
    assert [item.text for item in segments] == ["no punctuation here"]


def test_streaming_breaks_lines_at_pauses(tmp_path):
    class PauseClient:
        def __init__(self):
            self.responses = {
                "me": [
                    {"committed": "first utterance", "unstable": "", "input_ms": 320},
                    {"committed": "first utterance", "unstable": "", "input_ms": 640},
                    {"committed": "first utterance", "unstable": "", "input_ms": 960},
                    {"committed": "first utterance", "unstable": "", "input_ms": 1280},
                    {"committed": "first utterance second one", "unstable": "", "input_ms": 1600},
                    {"committed": "first utterance second one", "unstable": "", "input_ms": 1600},
                ]
            }

        def _next(self, stream):
            script = self.responses.get(stream)
            return script.pop(0) if script else {
                "committed": "", "unstable": "", "input_ms": 0
            }

        def hello(self):
            pass

        def load_model(self, _path, _backend):
            pass

        def begin(self, _stream, _language, context_right=None):
            pass

        def feed(self, _stream, _samples):
            return self._next(_stream)

        def finalize(self, _stream):
            return self._next(_stream)

        def unload_model(self):
            pass

    client = PauseClient()
    coordinator = StreamingCoordinator(client, lambda _event: None, generation=1)
    coordinator.start(tmp_path / "model.gguf", backend="auto", language="en")

    voiced = (np.sin(np.arange(BATCH_SAMPLES) * 0.1) * 2000).astype(np.int16)
    quiet = np.zeros(BATCH_SAMPLES, dtype=np.int16)
    # One voiced utterance, then 3 silent batches (960 ms > 700 ms pause
    # threshold), then a second utterance.
    coordinator.feed("me", voiced, 16_000, timeline_start=0.0)
    for _ in range(3):
        coordinator.feed("me", quiet, 16_000, timeline_start=0.0)
    coordinator.feed("me", voiced, 16_000, timeline_start=0.0)
    segments = coordinator.finalize()

    # The real pause breaks the line even though the recognizer never commits
    # sentence punctuation.
    assert [item.text for item in segments] == ["first utterance", "second one"]
    assert segments[0].end == pytest.approx(1280 / 1000.0)


def test_streaming_finalize_commit_does_not_stretch_to_recording_end(tmp_path):
    """A mid-recording utterance committed only at finalize keeps its place.

    On a slow CPU the recognizer holds text in tentative and reports it at
    ``finalize`` with ``input_ms`` = the whole stream. The segment end must be
    capped at the last voiced audio, not stretched to the recording end, or
    the user's mid-recording speech sorts as if it happened after stop.
    """
    class HeldUntilFinalizeClient:
        def __init__(self):
            # 3 silent feeds, 1 voiced feed, then 20 silent feeds; the
            # recognizer commits nothing until finalize and then reports the
            # full stream (7680 ms) as input_ms.
            self.responses = {
                "me": [
                    {"committed": "", "unstable": "", "input_ms": 320 * (i + 1)}
                    for i in range(24)
                ]
                + [{"committed": "hello there", "unstable": "", "input_ms": 7680}]
            }

        def _next(self, stream):
            script = self.responses.get(stream)
            return script.pop(0) if script else {
                "committed": "", "unstable": "", "input_ms": 0
            }

        def hello(self):
            pass

        def load_model(self, _path, _backend):
            pass

        def begin(self, _stream, _language, context_right=None):
            pass

        def feed(self, _stream, _samples):
            return self._next(_stream)

        def finalize(self, _stream):
            return self._next(_stream)

        def unload_model(self):
            pass

    client = HeldUntilFinalizeClient()
    coordinator = StreamingCoordinator(client, lambda _event: None, generation=1)
    coordinator.start(tmp_path / "model.gguf", backend="auto", language="en")

    voiced = (np.sin(np.arange(BATCH_SAMPLES) * 0.1) * 2000).astype(np.int16)
    quiet = np.zeros(BATCH_SAMPLES, dtype=np.int16)
    # Speech at 960-1280 ms, then 6.4 s of trailing silence (the recording
    # continued with other channels' audio after the user stopped talking).
    for _ in range(3):
        coordinator.feed("me", quiet, 16_000, timeline_start=0.0)
    coordinator.feed("me", voiced, 16_000, timeline_start=0.0)
    for _ in range(20):
        coordinator.feed("me", quiet, 16_000, timeline_start=0.0)
    segments = coordinator.finalize()

    assert [item.text for item in segments] == ["hello there"]
    # Starts at the speech onset (0.96), ends just after the last speech
    # (1.28 + tail pad) — NOT at the recording end (7.68).
    assert segments[0].start == pytest.approx(960 / 1000.0)
    assert segments[0].end == pytest.approx(
        1280 / 1000.0 + _COMMIT_TAIL_PAD_S
    )
    assert segments[0].end < 7680 / 1000.0


def test_streaming_late_tail_fragment_capped_at_last_speech(tmp_path):
    """A fragment committed long after its speech stays near that speech.

    The recognizer commits a stable prefix with a growing delay: the closing
    word of an utterance can be reported at ``input_ms`` far past where it was
    spoken, once the stream has already gone silent. Without the cap the
    fragment stretches to the end of the recording.
    """
    class LateFragmentClient:
        def __init__(self):
            # 3 voiced feeds (960 ms of speech), then 21 silent feeds. The
            # recognizer commits "hello there" one feed late (input_ms 1280)
            # and reports the closing "." at input_ms 7680 — ~6.4 s after the
            # speech it belongs to.
            self.responses = {
                "me": [
                    {"committed": "", "unstable": "", "input_ms": 320},
                    {"committed": "", "unstable": "", "input_ms": 640},
                    {"committed": "", "unstable": "", "input_ms": 960},
                    {"committed": "hello there", "unstable": "", "input_ms": 1280},
                ]
                + [
                    {"committed": "hello there", "unstable": "", "input_ms": 320 * (i + 5)}
                    for i in range(19)
                ]
                + [
                    {"committed": "hello there.", "unstable": "", "input_ms": 7680},
                    {"committed": "hello there.", "unstable": "", "input_ms": 7680},
                ]
            }

        def _next(self, stream):
            script = self.responses.get(stream)
            return script.pop(0) if script else {
                "committed": "", "unstable": "", "input_ms": 0
            }

        def hello(self):
            pass

        def load_model(self, _path, _backend):
            pass

        def begin(self, _stream, _language, context_right=None):
            pass

        def feed(self, _stream, _samples):
            return self._next(_stream)

        def finalize(self, _stream):
            return self._next(_stream)

        def unload_model(self):
            pass

    client = LateFragmentClient()
    coordinator = StreamingCoordinator(client, lambda _event: None, generation=1)
    coordinator.start(tmp_path / "model.gguf", backend="auto", language="en")

    voiced = (np.sin(np.arange(BATCH_SAMPLES) * 0.1) * 2000).astype(np.int16)
    quiet = np.zeros(BATCH_SAMPLES, dtype=np.int16)
    for _ in range(3):
        coordinator.feed("me", voiced, 16_000, timeline_start=0.0)
    for _ in range(21):
        coordinator.feed("me", quiet, 16_000, timeline_start=0.0)
    segments = coordinator.finalize()

    assert [item.text for item in segments] == ["hello there", "."]
    # The delayed "." must not stretch to 7.68; its end is capped at the
    # last voiced audio (0.96 + tail pad).
    assert segments[1].end == pytest.approx(
        960 / 1000.0 + _COMMIT_TAIL_PAD_S
    )
    assert segments[1].end < 7680 / 1000.0


def test_streaming_deep_pause_flushes_short_reply(tmp_path):
    """A one-word reply must become durable during a deep pause.

    Call-mode local turns are routinely single words ("yes", "ok"). The
    recognizer commits them ~1 s after speech (native 3-hypothesis policy);
    the coordinator must not then strand them in the gray tail until the
    next utterance or Stop just because they are below _MIN_PAUSE_WORDS.
    """
    class ShortReplyClient:
        def __init__(self):
            self.responses = {
                "me": [
                    {"committed": "", "unstable": "", "input_ms": 320},
                    {"committed": "", "unstable": "", "input_ms": 640},
                    {"committed": "yes", "unstable": "", "input_ms": 960},
                ]
            }
            self.filler = {"me": {"committed": "", "unstable": "", "input_ms": 0}}

        def hello(self):
            pass

        def load_model(self, _path, _backend):
            pass

        def begin(self, _stream, _language, context_right=None):
            pass

        def _next(self, stream):
            script = self.responses.get(stream)
            if script:
                result = script.pop(0)
                self.filler[stream] = result
                return result
            return dict(self.filler.get(stream) or {
                "committed": "", "unstable": "", "input_ms": 0
            })

        def feed(self, _stream, _samples):
            return self._next(_stream)

        def finalize(self, _stream):
            return self._next(_stream)

        def unload_model(self):
            pass

    client = ShortReplyClient()
    coordinator = StreamingCoordinator(client, lambda _event: None, generation=1)
    coordinator.start(tmp_path / "model.gguf", backend="auto", language="en")

    voiced = (np.sin(np.arange(BATCH_SAMPLES) * 0.1) * 2000).astype(np.int16)
    quiet = np.zeros(BATCH_SAMPLES, dtype=np.int16)
    # "yes" occupies batch 0 and commits three feeds later (native stable
    # prefix); batches 1..5 are silence (1600 ms >= deep pause threshold).
    coordinator.feed("me", voiced, 16_000, timeline_start=0.0)
    for _ in range(5):
        coordinator.feed("me", quiet, 16_000, timeline_start=0.0)

    # Durable before finalize: the short reply flushed on its own deep pause.
    assert [item.text for item in coordinator.segments] == ["yes"]
    assert [item.speaker for item in coordinator.segments] == ["me"]

    coordinator.finalize()


def test_streaming_sparse_line_starts_at_new_speech_onset(tmp_path):
    """After a long silence, the next line starts at its own speech onset.

    ``start`` used to inherit ``last_segment_end`` for every flush after the
    first, so a line spoken minutes after the channel's previous segment got a
    stale start and sorted far above the drawer's live bottom.
    """
    class SparseClient:
        def __init__(self):
            responses = [
                # Utterance A (batches 0-1): commits at batch 1, flushed at
                # the 700 ms pause (batch 4) with >= 2 words.
                {"committed": "", "unstable": "", "input_ms": 320},
                {"committed": "first line please", "unstable": "", "input_ms": 640},
            ]
            # Silence batches 2..24: committed text never regresses.
            responses += [
                {"committed": "first line please", "unstable": "", "input_ms": 320 * i}
                for i in range(2, 25)
            ]
            # Utterance B (batch 25, 8000 ms): "yes" commits at batch 27.
            responses += [
                {"committed": "first line please", "unstable": "", "input_ms": 8320},
                {"committed": "first line please", "unstable": "", "input_ms": 8640},
                {"committed": "first line please yes", "unstable": "", "input_ms": 8960},
            ]
            self.responses = {"me": responses}
            self.filler = {"me": {"committed": "", "unstable": "", "input_ms": 0}}

        def hello(self):
            pass

        def load_model(self, _path, _backend):
            pass

        def begin(self, _stream, _language, context_right=None):
            pass

        def _next(self, stream):
            script = self.responses.get(stream)
            if script:
                result = script.pop(0)
                self.filler[stream] = result
                return result
            return dict(self.filler.get(stream) or {
                "committed": "", "unstable": "", "input_ms": 0
            })

        def feed(self, _stream, _samples):
            return self._next(_stream)

        def finalize(self, _stream):
            return self._next(_stream)

        def unload_model(self):
            pass

    client = SparseClient()
    coordinator = StreamingCoordinator(client, lambda _event: None, generation=1)
    coordinator.start(tmp_path / "model.gguf", backend="auto", language="en")

    voiced = (np.sin(np.arange(BATCH_SAMPLES) * 0.1) * 2000).astype(np.int16)
    quiet = np.zeros(BATCH_SAMPLES, dtype=np.int16)
    coordinator.feed("me", voiced, 16_000, timeline_start=0.0)
    coordinator.feed("me", voiced, 16_000, timeline_start=0.0)
    for _ in range(23):
        coordinator.feed("me", quiet, 16_000, timeline_start=0.0)
    coordinator.feed("me", voiced, 16_000, timeline_start=0.0)
    for _ in range(5):
        coordinator.feed("me", quiet, 16_000, timeline_start=0.0)

    segments = coordinator.segments
    assert [item.text for item in segments] == ["first line please", "yes"]
    # The second line starts at its own onset (8.0 s), not at the previous
    # segment's stale end (1.6 s).
    assert segments[1].start == pytest.approx(8.0)
    assert segments[1].start > segments[0].end

    coordinator.finalize()


def test_streaming_emit_rate_limit_is_per_stream(tmp_path):
    """A me update must not consume them's emit window.

    The drain loop always feeds me first; a coordinator-wide limiter lets me's
    constant refreshes starve them's non-forced live_delta updates whenever
    both channels land in the same drain.
    """
    client = FakeClient()
    events = []
    now = [0.0]
    coordinator = StreamingCoordinator(
        client, events.append, generation=1, clock=lambda: now[0]
    )
    coordinator.start(tmp_path / "model.gguf", backend="auto", language="en")

    coordinator.feed("me", np.zeros(BATCH_SAMPLES, dtype=np.int16), 16_000, timeline_start=0.0)
    now[0] = 0.05
    coordinator.feed("them", np.zeros(BATCH_SAMPLES, dtype=np.int16), 16_000, timeline_start=0.1)

    streams = [event["stream"] for event in events]
    assert "me" in streams
    assert "them" in streams

    coordinator.finalize()


def test_streaming_skips_noop_delta_emissions(tmp_path):
    """Feeds that change nothing must not cross the bridge.

    Both channels are fed continuously (silence included), so emitting on
    every rate-limit window sends ~6-8 no-op live_delta events per second
    during quiet stretches and re-renders the drawer for nothing.
    """
    client = FakeClient()
    events = []
    now = [0.0]
    coordinator = StreamingCoordinator(
        client, events.append, generation=1, clock=lambda: now[0]
    )
    coordinator.start(tmp_path / "model.gguf", backend="auto", language="en")

    # Feed 1: first result emits the tail ("hello " + "world").
    coordinator.feed("me", np.zeros(BATCH_SAMPLES, dtype=np.int16), 16_000, timeline_start=0.0)
    # Feed 2: the commit moved "world" from unstable into the buffer, so the
    # tail text is identical and nothing new is pending — a no-op update.
    now[0] = 1.0
    coordinator.feed("me", np.zeros(BATCH_SAMPLES, dtype=np.int16), 16_000, timeline_start=0.0)

    me_events = [event for event in events if event["stream"] == "me"]
    assert len(me_events) == 1

    coordinator.finalize()


def test_streaming_first_line_starts_at_speech_onset(tmp_path):
    class OnsetClient:
        def __init__(self):
            self.responses = {
                "me": [
                    {"committed": "", "unstable": "", "input_ms": 320},
                    {"committed": "", "unstable": "", "input_ms": 640},
                    {"committed": "", "unstable": "", "input_ms": 960},
                    {"committed": "hello there", "unstable": "", "input_ms": 1280},
                    {"committed": "hello there", "unstable": "", "input_ms": 1280},
                ]
            }

        def _next(self, stream):
            script = self.responses.get(stream)
            return script.pop(0) if script else {
                "committed": "", "unstable": "", "input_ms": 0
            }

        def hello(self):
            pass

        def load_model(self, _path, _backend):
            pass

        def begin(self, _stream, _language, context_right=None):
            pass

        def feed(self, _stream, _samples):
            return self._next(_stream)

        def finalize(self, _stream):
            return self._next(_stream)

        def unload_model(self):
            pass

    client = OnsetClient()
    coordinator = StreamingCoordinator(client, lambda _event: None, generation=1)
    coordinator.start(tmp_path / "model.gguf", backend="auto", language="en")

    voiced = (np.sin(np.arange(BATCH_SAMPLES) * 0.1) * 2000).astype(np.int16)
    quiet = np.zeros(BATCH_SAMPLES, dtype=np.int16)
    # 3 silent batches (960 ms) before speech begins at input_ms=960.
    for _ in range(3):
        coordinator.feed("me", quiet, 16_000, timeline_start=5.0)
    coordinator.feed("me", voiced, 16_000, timeline_start=5.0)
    segments = coordinator.finalize()

    # The first line starts at the speech onset (5.0 + 0.96), not at the
    # stream start (5.0), so it cannot sort before an earlier them line.
    assert [item.text for item in segments] == ["hello there"]
    assert segments[0].start == pytest.approx(5.0 + 960 / 1000.0)
    assert segments[0].end == pytest.approx(5.0 + 1280 / 1000.0)


def test_streaming_finalize_rejoins_word_split_across_pending_feed(tmp_path):
    """A word split between the residual feed and finalize stays one line.

    The residual (<320 ms) batch used to be force-flushed separately from the
    finalize result, splitting a closing word ("hello wor" + "ld.") into two
    segments — the second zero-duration, since both flushes clamp to the same
    last-voiced cap.
    """
    class SplitWordClient:
        def __init__(self):
            # Batch 0 voiced ("hello"), batches 1-3 silent (960 ms < deep
            # pause), then a residual partial batch and finalize complete the
            # word across the two calls.
            self.responses = {
                "me": [
                    {"committed": "", "unstable": "", "input_ms": 320},
                    {"committed": "", "unstable": "", "input_ms": 640},
                    {"committed": "hello", "unstable": "", "input_ms": 960},
                    {"committed": "hello", "unstable": "", "input_ms": 1280},
                ]
            }
            self.filler = {"me": {"committed": "", "unstable": "", "input_ms": 0}}

        def hello(self):
            pass

        def load_model(self, _path, _backend):
            pass

        def begin(self, _stream, _language, context_right=None):
            pass

        def _next(self, stream):
            script = self.responses.get(stream)
            if script:
                result = script.pop(0)
                self.filler[stream] = result
                return result
            return dict(self.filler.get(stream) or {
                "committed": "", "unstable": "", "input_ms": 0
            })

        def feed(self, _stream, _samples):
            return self._next(_stream)

        def finalize(self, stream):
            # The recognizer completes the word only at finalize.
            if stream == "me":
                return {"committed": "hello world.", "unstable": "", "input_ms": 1380}
            return dict(self.filler.get(stream) or {
                "committed": "", "unstable": "", "input_ms": 0
            })

        def unload_model(self):
            pass

    client = SplitWordClient()
    coordinator = StreamingCoordinator(client, lambda _event: None, generation=1)
    coordinator.start(tmp_path / "model.gguf", backend="auto", language="en")

    voiced = (np.sin(np.arange(BATCH_SAMPLES) * 0.1) * 2000).astype(np.int16)
    quiet = np.zeros(BATCH_SAMPLES, dtype=np.int16)
    coordinator.feed("me", voiced, 16_000, timeline_start=0.0)
    for _ in range(3):
        coordinator.feed("me", quiet, 16_000, timeline_start=0.0)
    # A residual partial batch is still pending when Stop finalizes; it
    # commits the unfinished word, finalize completes it.
    client.responses["me"] = [
        {"committed": "hello wor", "unstable": "", "input_ms": 1380}
    ]
    coordinator.feed("me", quiet[:200], 16_000, timeline_start=0.0)
    segments = coordinator.finalize()

    assert [item.text for item in segments] == ["hello world."]
    assert len(segments) == 1
    assert segments[0].end > segments[0].start


def _native_word_boundary(text: str, size: int) -> int:
    """Faithful copy of ``complete_word_boundary`` (live-runtime/src/main.cpp:278).

    The commit position always backs to whitespace: with agreeing full
    hypotheses but no whitespace inside the agreed prefix, the result is 0,
    so the last word stays tentative until ``finalize``. (The legacy sim in
    test_live_streaming_latency.py returns ``len(text)`` at end-of-text and
    is labeled as such there; it does not model this.)
    """
    size = min(size, len(text))
    while size > 0 and not text[size - 1].isspace():
        size -= 1
    return size


def _native_common_prefix(texts: list[str]) -> int:
    limit = min((len(text) for text in texts), default=0)
    for index in range(limit):
        if len({text[index] for text in texts}) > 1:
            return index
    return limit


class _GateScriptClient:
    """Faithful stand-in for the installed native decoder turn lifecycle.

    Per stream it plays a script of full-hypothesis texts (one consumed per
    ``feed`` call, the last repeating once exhausted) and commits exactly
    like ``snapshot`` in live-runtime/src/main.cpp: only the stable prefix
    over the last three hypotheses, backed to whitespace — so a terminal
    word (especially a one-word reply) stays ``unstable`` across silent
    feeds until another word arrives or ``finalize`` runs.

    ``finalize`` commits the full current hypothesis (committed+unstable
    joined) and clears unstable; an optional per-stream ``finals`` script
    models the tail decode completing the closing word. ``begin`` resets
    the per-decoder hypothesis and ``input_ms`` counter, like the runtime
    replacing the session and its view. Every call is recorded so tests
    assert the mid-recording finalize/begin turn lifecycle, not just text.
    """

    def __init__(
        self,
        fulls: dict[str, list[str]],
        finals: dict[str, list[str]] | None = None,
    ) -> None:
        self._fulls = {key: list(value) for key, value in fulls.items()}
        self._finals = {
            key: list(value) for key, value in (finals or {}).items()
        }
        self._full: dict[str, str] = {}
        self._committed: dict[str, str] = {}
        self._history: dict[str, list[str]] = {}
        self._input_ms: dict[str, int] = {}
        self.feeds: list[tuple[str, int, float, float]] = []
        self.feed_results: list[tuple[str, str, str]] = []
        self.finalize_calls: list[str] = []
        self.finalize_results: list[tuple[str, str, int]] = []
        self.begin_calls: list[tuple[str, str, object]] = []

    def hello(self):
        pass

    def load_model(self, _path, _backend):
        pass

    def begin(self, stream, language, context_right=None):
        self.begin_calls.append((stream, language, context_right))
        self._full[stream] = ""
        self._committed[stream] = ""
        self._history[stream] = []
        self._input_ms[stream] = 0

    def _script_next(self, stream) -> str:
        queue = self._fulls.get(stream, [])
        if queue:
            self._full[stream] = queue.pop(0)
        return self._full.get(stream, "")

    def feed(self, stream, samples):
        flat = np.asarray(samples, dtype=np.float32).reshape(-1)
        rms = float(np.sqrt(np.mean(flat ** 2))) if flat.size else 0.0
        peak = float(np.max(np.abs(flat))) if flat.size else 0.0
        self.feeds.append((stream, int(len(samples)), rms, peak))
        full = self._script_next(stream)
        history = self._history.setdefault(stream, [])
        history.append(full)
        if len(history) > 3:
            del history[0]
        committed = self._committed.get(stream, "")
        if len(history) == 3:
            candidate = _native_word_boundary(
                full, _native_common_prefix(history)
            )
            if candidate > len(committed) and full.startswith(committed):
                committed = full[:candidate]
                self._committed[stream] = committed
        unstable = (
            full[len(committed):] if full.startswith(committed) else full
        )
        duration_ms = int(round(len(samples) * 1000.0 / 16_000))
        self._input_ms[stream] = self._input_ms.get(stream, 0) + duration_ms
        self.feed_results.append((stream, committed, unstable))
        return {
            "committed": committed,
            "unstable": unstable,
            "input_ms": self._input_ms[stream],
        }

    def queue_final(self, stream, full: str) -> None:
        """Stage the full hypothesis a later ``finalize`` decodes to.

        Models the tail decode completing the closing word (the runtime's
        ``transcribe_stream_finalize`` runs inference past the last feed's
        hypothesis). Staged per call because every finalize — a
        mid-recording turn close or Stop — consumes one entry.
        """
        self._finals.setdefault(stream, []).append(full)

    def finalize(self, stream):
        self.finalize_calls.append(stream)
        queue = self._finals.get(stream, [])
        if queue:
            full = queue.pop(0)
            self._full[stream] = full
        else:
            full = self._full.get(stream, "")
        # Like snapshot(finalized=true): the tail decode lands in the
        # history and the whole hypothesis becomes committed at once.
        history = self._history.setdefault(stream, [])
        history.append(full)
        if len(history) > 3:
            del history[0]
        self._committed[stream] = full
        self.finalize_results.append(
            (stream, full, self._input_ms.get(stream, 0))
        )
        return {
            "committed": full,
            "unstable": "",
            "input_ms": self._input_ms.get(stream, 0),
        }

    def unload_model(self):
        pass


def _gated(
    tmp_path, client, *, language: str = "en", context_right: int = 0
) -> StreamingCoordinator:
    coordinator = StreamingCoordinator(
        client, lambda _event: None, generation=1, enable_live_gate=True,
    )
    coordinator.start(
        tmp_path / "model.gguf", backend="auto", language=language,
        context_right=context_right,
    )
    return coordinator


def test_live_gate_skips_leading_silence_without_native_inference(tmp_path):
    """Continuous quiet ME pays no native inference throughout leading silence."""
    client = _GateScriptClient({"me": []})
    coordinator = _gated(tmp_path, client)
    quiet = np.zeros(BATCH_SAMPLES, dtype=np.int16)

    for _ in range(20):
        coordinator.feed("me", quiet, 16_000, timeline_start=0.0)

    assert client.feeds == []
    assert coordinator.segments == []
    segments = coordinator.finalize()
    assert segments == []
    # A completely quiet gated stream finalizes empty without decoding its
    # retained noise: still no native feeds at all.
    assert client.feeds == []


def test_live_gate_replays_preroll_before_speech_in_order(tmp_path):
    client = _GateScriptClient({"me": ["", "", ""]})
    coordinator = _gated(tmp_path, client)
    quiet = np.zeros(BATCH_SAMPLES, dtype=np.int16)
    voiced = (np.sin(np.arange(BATCH_SAMPLES) * 0.1) * 2000).astype(np.int16)

    for _ in range(5):
        coordinator.feed("me", quiet, 16_000, timeline_start=0.0)
    assert client.feeds == []
    coordinator.feed("me", voiced, 16_000, timeline_start=0.0)

    # Two retained quiet batches replay first, then the speech itself.
    assert len(client.feeds) == 3
    assert client.feeds[0][2] <= _LIVE_GATE_FLOOR_RMS + 1e-6
    assert client.feeds[1][2] <= _LIVE_GATE_FLOOR_RMS + 1e-6
    assert client.feeds[2][2] > _LIVE_GATE_FLOOR_RMS
    coordinator.finalize()


def test_live_gate_finalizes_terminal_word_before_stop(tmp_path):
    """A one-word reply becomes durable at a real pause, not at Stop.

    Regression for the Q4/Vulkan finding: ``complete_word_boundary``
    (live-runtime/src/main.cpp:278) always backs to whitespace, so three
    agreeing ``yes`` hypotheses still commit nothing — the terminal word
    stays ``unstable`` across silent feeds. The earlier pause-flush-only
    gate never closed such a turn (its committed buffer stayed empty), so
    quiet kept paying inference and ``yes`` became durable only at Stop.
    The settled lifecycle finalizes the actual decoder after >= 6 trailing
    quiet batches (1920 ms) with >= 3 unchanged native responses, so the
    reply is durable before Stop and further quiet pays no feeds. Every
    feed response here commits nothing pre-finalize; against the pre-fix
    implementation this test fails (no mid-recording finalize call, feeds
    keep growing, nothing durable before Stop).
    """
    client = _GateScriptClient({"me": ["", "", "yes"] + ["yes"] * 6})
    coordinator = _gated(tmp_path, client)
    quiet = np.zeros(BATCH_SAMPLES, dtype=np.int16)
    voiced = (np.sin(np.arange(BATCH_SAMPLES) * 0.1) * 2000).astype(np.int16)

    for _ in range(10):
        coordinator.feed("me", quiet, 16_000, timeline_start=0.0)
    assert client.feeds == []
    coordinator.feed("me", voiced, 16_000, timeline_start=0.0)
    for _ in range(6):
        coordinator.feed("me", quiet, 16_000, timeline_start=0.0)

    # The native side never committed the terminal word pre-finalize…
    assert client.feed_results, "the word must reach native at least once"
    assert all(committed == "" for _, committed, _ in client.feed_results)
    assert any(unstable == "yes" for _, _, unstable in client.feed_results)
    # …but the pause closed the turn through a real mid-recording finalize.
    assert client.finalize_calls == ["me"]
    # The one-word reply is durable with its true onset (10 x 320 ms of
    # skipped leading silence), not at the stream start.
    assert [item.text for item in coordinator.segments] == ["yes"]
    assert coordinator.segments[0].start == pytest.approx(10 * BATCH_MS / 1000.0)
    # After the close, further long quiet pays no native inference.
    feeds_before = len(client.feeds)
    for _ in range(10):
        coordinator.feed("me", quiet, 16_000, timeline_start=0.0)
    assert len(client.feeds) == feeds_before
    segments = coordinator.finalize()
    assert [item.text for item in segments] == ["yes"]
    # Stop does not re-finalize the already finalized turn (only the quiet,
    # never-fed them decoder still finalizes empty).
    assert client.finalize_calls == ["me", "them"]


def test_live_gate_late_suffix_settles_before_gate_closes(tmp_path):
    """An evolving hypothesis defers the turn close until it settles.

    The recognizer keeps revising the tail (``yes`` -> ``yes indeed`` ->
    ``yes indeed.``) across the long pause: every change resets the
    >= 3-unchanged rule, so the gate keeps feeding quiet past the 1920 ms
    minimum instead of stranding the suffix. Once the hypothesis genuinely
    settles, one real finalize closes the turn and further quiet pays no
    feeds. Asserts relative feed counts only — no absolute totals carried
    over from older closure semantics.
    """
    fulls = (
        ["yes", "yes", "yes"]
        + ["yes indeed"] * 3
        + ["yes indeed."] * 4
    )
    client = _GateScriptClient({"me": fulls})
    coordinator = _gated(tmp_path, client)
    quiet = np.zeros(BATCH_SAMPLES, dtype=np.int16)
    voiced = (np.sin(np.arange(BATCH_SAMPLES) * 0.1) * 2000).astype(np.int16)

    coordinator.feed("me", voiced, 16_000, timeline_start=0.0)
    for _ in range(9):
        coordinator.feed("me", quiet, 16_000, timeline_start=0.0)

    # Durable before Stop despite the mid-pause revisions: exactly one
    # mid-recording finalize closed the turn once the tail settled.
    before = " ".join(item.text for item in coordinator.segments)
    assert before == "yes indeed.", f"late suffix must be durable, got {before!r}"
    assert client.finalize_calls == ["me"]
    feeds_before = len(client.feeds)
    # After settling, further long quiet is skipped again.
    for _ in range(10):
        coordinator.feed("me", quiet, 16_000, timeline_start=0.0)
    assert len(client.feeds) == feeds_before
    segments = coordinator.finalize()
    after = " ".join(item.text for item in segments if item.speaker == "me")
    assert after == "yes indeed."


def test_live_gate_feeds_quiet_speech_below_old_voice_threshold(tmp_path):
    """Speech at RMS 100 (below _VOICE_RMS=300) still reopens the gate."""
    client = _GateScriptClient({"me": ["quiet hello"]})
    coordinator = _gated(tmp_path, client)
    soft = np.full(BATCH_SAMPLES, 100, dtype=np.int16)
    assert float(np.sqrt(np.mean(soft.astype(np.float32) ** 2))) < 300.0
    assert float(np.sqrt(np.mean(soft.astype(np.float32) ** 2))) > _LIVE_GATE_FLOOR_RMS

    coordinator.feed("me", soft, 16_000, timeline_start=0.0)
    assert len(client.feeds) == 1
    segments = coordinator.finalize()
    assert [item.text for item in segments] == ["quiet hello"]
    assert segments[0].start == pytest.approx(0.0)


def test_live_gate_second_reply_reopens_only_its_stream(tmp_path):
    """After a long skipped gap a later reply reopens only its own stream.

    Turn 1 closed mid-recording through a real finalize; the gap pays no
    inference on either channel; new speech reopens ONLY me through a fresh
    ``begin`` with the original locale/context. Both words stay durable
    with true original timestamps — no duplicates, no missing words — even
    though the native ``input_ms`` counter restarted at the reopen.
    """
    fulls = (
        ["", "", "yes"] + ["yes"] * 6
        + ["", "", "ok"] + ["ok"] * 6
    )
    client = _GateScriptClient({"me": fulls})
    coordinator = _gated(tmp_path, client)
    quiet = np.zeros(BATCH_SAMPLES, dtype=np.int16)
    voiced = (np.sin(np.arange(BATCH_SAMPLES) * 0.1) * 2000).astype(np.int16)

    for _ in range(10):
        coordinator.feed("me", quiet, 16_000, timeline_start=0.0)
    coordinator.feed("me", voiced, 16_000, timeline_start=0.0)
    for _ in range(6):
        coordinator.feed("me", quiet, 16_000, timeline_start=0.0)
    assert [item.text for item in coordinator.segments] == ["yes"]
    assert client.finalize_calls == ["me"]

    # Long skipped gap on both channels: no inference anywhere.
    feeds_before = len(client.feeds)
    for _ in range(20):
        coordinator.feed("me", quiet, 16_000, timeline_start=0.0)
        coordinator.feed("them", quiet, 16_000, timeline_start=0.0)
    assert len(client.feeds) == feeds_before
    assert client.finalize_calls == ["me"]

    # A later reply on me only, then its own settling pause.
    coordinator.feed("me", voiced, 16_000, timeline_start=0.0)
    for _ in range(6):
        coordinator.feed("me", quiet, 16_000, timeline_start=0.0)
    assert client.finalize_calls == ["me", "me"]
    # Initial begins plus exactly one reopen, me only, original locale.
    assert client.begin_calls == [
        ("me", "en-US", None),
        ("them", "en-US", None),
        ("me", "en-US", None),
    ]
    assert client.feeds, "the second reply must reach native"
    assert all(stream == "me" for stream, *_ in client.feeds)

    first, second = coordinator.segments
    assert [item.text for item in coordinator.segments] == ["yes", "ok"]
    assert first.start == pytest.approx(10 * BATCH_MS / 1000.0)
    # Onset stays on the true session timeline after the skipped gap…
    expected_onset = (10 + 1 + 6 + 20) * BATCH_MS / 1000.0
    assert second.start == pytest.approx(expected_onset)
    assert second.start > first.end
    # …and the end is capped at the last voiced audio, never stretched to
    # the compressed native counter or the recording end.
    assert second.end > second.start
    cap = expected_onset + BATCH_MS / 1000.0 + _COMMIT_TAIL_PAD_S
    assert second.end <= cap + 0.05
    segments = coordinator.finalize()
    assert [item.text for item in segments] == ["yes", "ok"]


def test_capture_gap_lands_later_speech_like_fed_silence(tmp_path):
    """A capture gap moves the cursor exactly as the same span of quiet would
    (BUG-098): the next reply keeps its true onset and the gap itself costs
    no native inference."""
    fulls = (
        ["", "", "yes"] + ["yes"] * 6
        + ["", "", "ok"] + ["ok"] * 6
    )
    client = _GateScriptClient({"me": fulls})
    coordinator = _gated(tmp_path, client)
    quiet = np.zeros(BATCH_SAMPLES, dtype=np.int16)
    voiced = (np.sin(np.arange(BATCH_SAMPLES) * 0.1) * 2000).astype(np.int16)

    for _ in range(10):
        coordinator.feed("me", quiet, 16_000, timeline_start=0.0)
    coordinator.feed("me", voiced, 16_000, timeline_start=0.0)
    for _ in range(6):
        coordinator.feed("me", quiet, 16_000, timeline_start=0.0)
    feeds_before = len(client.feeds)

    coordinator.feed_gap("me", 20 * BATCH_MS / 1000.0)
    assert len(client.feeds) == feeds_before

    coordinator.feed("me", voiced, 16_000, timeline_start=0.0)
    for _ in range(6):
        coordinator.feed("me", quiet, 16_000, timeline_start=0.0)
    first, second = coordinator.segments
    assert [item.text for item in coordinator.segments] == ["yes", "ok"]
    assert first.start == pytest.approx(10 * BATCH_MS / 1000.0)
    assert second.start == pytest.approx((10 + 1 + 6 + 20) * BATCH_MS / 1000.0)
    coordinator.finalize()


def test_capture_gap_closes_an_open_turn_with_bounded_inference(tmp_path):
    """A gap that starts mid-utterance ends the turn after a bounded amount of
    fed silence even when the decoder keeps changing its hypothesis, then
    skips the rest; the processed cursor covers the whole gap."""
    changing = [f"yes {letter}" for letter in "abcdefghijklmnopqrstuvwxyz"]
    client = _GateScriptClient({"me": ["", "", "yes"] + changing})
    coordinator = _gated(tmp_path, client)
    voiced = (np.sin(np.arange(BATCH_SAMPLES) * 0.1) * 2000).astype(np.int16)

    coordinator.feed("me", voiced, 16_000, timeline_start=0.0)
    feeds_before = len(client.feeds)
    gap_batches = 60
    coordinator.feed_gap("me", gap_batches * BATCH_MS / 1000.0)

    assert len(client.feeds) - feeds_before == 2 * _LIVE_GATE_TRAILING_BATCHES
    assert client.finalize_calls == ["me"]
    assert coordinator.segments
    # The closed turn stays where the speech was, capped at the last voiced
    # audio — not stretched across the gap.
    speech_cap = BATCH_MS / 1000.0 + _COMMIT_TAIL_PAD_S + 1e-6
    assert all(item.end <= speech_cap for item in coordinator.segments)
    end_s = (1 + gap_batches) * BATCH_MS / 1000.0
    assert coordinator.lag_seconds(
        elapsed=end_s, capture_ends={"me": end_s},
    ) == pytest.approx(0.0, abs=1e-6)


def test_capture_gap_before_the_first_feed_is_ignored(tmp_path):
    """An unfed stream has no cursor yet; its first feed anchors it."""
    client = _GateScriptClient({"me": ["", "", "yes"] + ["yes"] * 6})
    coordinator = _gated(tmp_path, client)
    quiet = np.zeros(BATCH_SAMPLES, dtype=np.int16)
    voiced = (np.sin(np.arange(BATCH_SAMPLES) * 0.1) * 2000).astype(np.int16)

    coordinator.feed_gap("me", 5.0)
    coordinator.feed("me", voiced, 16_000, timeline_start=5.0)
    for _ in range(6):
        coordinator.feed("me", quiet, 16_000, timeline_start=5.0)

    (segment,) = coordinator.segments
    assert segment.text == "yes"
    assert segment.start == pytest.approx(5.0)
    coordinator.finalize()


def test_live_gate_stop_completes_voiced_residual_after_finalized_turn(tmp_path):
    """Voiced audio pending at Stop after an already-finalized turn survives.

    Turn 1 (``yes``) closed mid-recording through a real finalize; a later
    voiced partial (< 1 batch) is still pending when Stop arrives. Stop
    must reopen ONLY that stream through a fresh ``begin`` (native counters
    reset), decode the residual with its retained pre-roll, and let the
    closing word join intact — never a duplicate, never dropped.
    """
    client = _GateScriptClient(
        {"me": ["", "", "yes"] + ["yes"] * 6 + ["", "", "good"]},
    )
    coordinator = _gated(tmp_path, client)
    voiced = (np.sin(np.arange(BATCH_SAMPLES) * 0.1) * 2000).astype(np.int16)
    quiet = np.zeros(BATCH_SAMPLES, dtype=np.int16)

    for _ in range(10):
        coordinator.feed("me", quiet, 16_000, timeline_start=0.0)
    coordinator.feed("me", voiced, 16_000, timeline_start=0.0)
    for _ in range(6):
        coordinator.feed("me", quiet, 16_000, timeline_start=0.0)
    assert [item.text for item in coordinator.segments] == ["yes"]
    assert client.finalize_calls == ["me"]
    for _ in range(10):
        coordinator.feed("me", quiet, 16_000, timeline_start=0.0)

    # The Stop tail decode completes the closing word past the last feed's
    # hypothesis ("good" -> "goodbye"), staged only now so the already
    # finalized turn 1 kept its own text.
    client.queue_final("me", "goodbye")

    # A short voiced fragment that never fills a batch: no native call yet.
    coordinator.feed("me", voiced[:200], 16_000, timeline_start=0.0)
    assert client.finalize_calls == ["me"]

    segments = coordinator.finalize()
    me_texts = [item.text for item in segments if item.speaker == "me"]
    assert me_texts == ["yes", "goodbye"]
    closing = [item for item in segments if item.speaker == "me"][-1]
    assert closing.end > closing.start
    # Exactly one reopen (initial begins + the Stop residual), then the
    # Stop finalize for the reopened turn plus the quiet them stream.
    assert client.begin_calls == [
        ("me", "en-US", None),
        ("them", "en-US", None),
        ("me", "en-US", None),
    ]
    assert client.finalize_calls == ["me", "me", "them"]


@pytest.mark.parametrize("gated", [False, True])
def test_streaming_reentrant_lag_includes_inflight_quiet(tmp_path, gated):
    """In-flight quiet audio is still backlog while the native call runs.

    Counters advance only after ``client.feed`` returns (``_feed_native_batch``):
    during the trailing quiet feed the processed edge is still 0.32 s, so lag
    at elapsed 0.64 must read 0.32 s. Advancing before the call falsely read
    zero. The coordinator lock is reentrant, so the injected callback can call
    back into ``lag_seconds`` with no sleeps; the assertion is on the
    observable lag, not on private counters.
    """
    holder: dict = {}

    class ReentrantLagClient:
        """Per-stream cumulative recognizer that measures lag mid-feed."""

        def __init__(self) -> None:
            self.fed: dict[str, int] = {"me": 0, "them": 0}
            self.text: dict[str, str] = {"me": "", "them": ""}
            self.me_feeds = 0

        def hello(self):
            pass

        def load_model(self, _path, _backend):
            return {}

        def begin(self, _stream, _language, context_right=None):
            pass

        def feed(self, stream, samples):
            duration_ms = int(np.asanyarray(samples).size * 1000 // 16_000)
            if stream == "me":
                self.me_feeds += 1
                if self.me_feeds == 1:
                    # First voiced batch commits text (per-stream cumulative).
                    self.fed[stream] += duration_ms
                    self.text[stream] = "hello "
                    return {
                        "committed": self.text[stream],
                        "unstable": "",
                        "input_ms": self.fed[stream],
                    }
                if self.me_feeds == 2:
                    # Trailing quiet still in flight: the previous processed
                    # edge is only 0.32 s, so elapsed 0.64 must report 0.32.
                    coordinator = holder.get("coord")
                    assert coordinator is not None
                    holder["lag"] = coordinator.lag_seconds(elapsed=0.64)
                    # The capture-cursor path must agree: the second batch is
                    # captured (0.64) but not yet processed (0.32).
                    holder["lag_capture"] = coordinator.lag_seconds(
                        elapsed=0.64,
                        capture_ends={"me": 0.64, "them": 0.0},
                    )
                    self.fed[stream] += duration_ms
                    return {
                        "committed": self.text[stream],
                        "unstable": "",
                        "input_ms": self.fed[stream],
                    }
            self.fed[stream] = self.fed.get(stream, 0) + duration_ms
            return {
                "committed": self.text.get(stream, ""),
                "unstable": "",
                "input_ms": self.fed.get(stream, 0),
            }

        def finalize(self, stream):
            return {
                "committed": self.text.get(stream, ""),
                "unstable": "",
                "input_ms": self.fed.get(stream, 0),
            }

        def unload_model(self):
            pass

    client = ReentrantLagClient()
    coordinator = StreamingCoordinator(
        client, lambda _event: None, generation=1, enable_live_gate=gated,
    )
    holder["coord"] = coordinator
    coordinator.start(tmp_path / "model.gguf", backend="auto", language="en")

    voiced = (np.sin(np.arange(BATCH_SAMPLES) * 0.1) * 2000).astype(np.int16)
    quiet = np.zeros(BATCH_SAMPLES, dtype=np.int16)
    coordinator.feed("me", voiced, 16_000, timeline_start=0.0)
    coordinator.feed("me", quiet, 16_000, timeline_start=0.0)

    assert client.me_feeds == 2
    assert "lag" in holder
    assert holder["lag"] == pytest.approx(0.32, abs=0.05)
    assert holder["lag_capture"] == pytest.approx(0.32, abs=0.05)
    coordinator.finalize()


@pytest.mark.parametrize("context_right", [6, 13])
def test_live_gate_reopen_uses_original_locale_and_context(tmp_path, context_right):
    """A reopened turn re-begins with the original locale/context only.

    ``begin`` must carry the session's original language locale and offline
    context on every per-utterance reopen (never a default), and the carried
    transcript prefix must neither duplicate nor drop words across turns.
    """
    fulls = (
        ["", "", "da"] + ["da"] * 4
        + ["", "", "net"] + ["net"] * 6
    )
    client = _GateScriptClient({"me": fulls})
    coordinator = _gated(tmp_path, client, language="ru", context_right=context_right)
    voiced = (np.sin(np.arange(BATCH_SAMPLES) * 0.1) * 2000).astype(np.int16)
    quiet = np.zeros(BATCH_SAMPLES, dtype=np.int16)

    coordinator.feed("me", voiced, 16_000, timeline_start=0.0)
    for _ in range(6):
        coordinator.feed("me", quiet, 16_000, timeline_start=0.0)
    assert [item.text for item in coordinator.segments] == ["da"]
    for _ in range(10):
        coordinator.feed("me", quiet, 16_000, timeline_start=0.0)
    coordinator.feed("me", voiced, 16_000, timeline_start=0.0)
    for _ in range(6):
        coordinator.feed("me", quiet, 16_000, timeline_start=0.0)

    assert client.begin_calls == [
        ("me", "ru-RU", context_right),
        ("them", "ru-RU", context_right),
        ("me", "ru-RU", context_right),
    ]
    assert client.finalize_calls == ["me", "me"]
    combined = " ".join(item.text for item in coordinator.segments)
    assert combined == "da net", f"no duplicated or missing words, got {combined!r}"

    segments = coordinator.finalize()
    assert [item.text for item in segments] == ["da", "net"]


class _IdleCaptureClient:
    """Deterministic recognizer that commits a sentence per voiced batch.

    Per-stream cumulative ``input_ms`` plus a ``hello``/``begin``/``finalize``
    surface that matches the production native contract. Voiced is
    ``max(abs) >= 300`` (the same threshold the lag metric uses for speech),
    so silent batches advance the processed cursor without producing text or
    stall — exactly what the idle-loopback regression needs.
    """

    def __init__(self, *, commit: bool = True) -> None:
        self.commit = commit
        self.fed: dict[str, int] = {"me": 0, "them": 0}
        self.text: dict[str, str] = {"me": "", "them": ""}

    def hello(self):
        pass

    def load_model(self, _path, _backend):
        return {}

    def begin(self, _stream, _language, context_right=None):
        pass

    def feed(self, stream, samples):
        arr = np.asanyarray(samples)
        duration_ms = int(arr.size * 1000 // 16_000)
        voiced = bool(arr.size and np.max(np.abs(arr)) >= 300)
        if self.commit and voiced:
            self.text[stream] += "ok. "
        self.fed[stream] += duration_ms
        return {
            "committed": self.text[stream],
            "unstable": "",
            "input_ms": self.fed[stream],
        }

    def finalize(self, stream):
        return {
            "committed": self.text.get(stream, ""),
            "unstable": "",
            "input_ms": self.fed.get(stream, 0),
        }

    def unload_model(self):
        pass


def _idle_coordinator(tmp_path, *, commit: bool = True) -> StreamingCoordinator:
    coordinator = StreamingCoordinator(
        _IdleCaptureClient(commit=commit),
        lambda _event: None,
        generation=1,
    )
    coordinator.start(tmp_path / "model.gguf", backend="auto", language="en")
    return coordinator


def test_lag_capture_idle_them_stays_zero_while_elapsed_advances(tmp_path):
    """An idle loopback cursor must not fabricate lag as the clock advances.

    Regression for the WASAPI idle fix: while the system outputs silence the
    loopback delivers no chunks, so its compact capture cursor freezes at the
    last speech (3.2 s) while the pause-excluded session clock keeps running.
    The mic keeps capturing and the worker keeps draining it, so both
    channels' capture cursors stay at their processed edges and the public
    lag stays ~0 even 60 s later. The legacy clock-only fallback still reads
    the frozen gap as ~60 s of backlog — the lie the fix removes.
    """
    coordinator = _idle_coordinator(tmp_path, commit=True)
    voiced = (np.sin(np.arange(BATCH_SAMPLES) * 0.1) * 2000).astype(np.int16)
    quiet = np.zeros(BATCH_SAMPLES, dtype=np.int16)

    for _ in range(10):
        coordinator.feed("me", voiced, 16_000, timeline_start=0.0)
        coordinator.feed("them", voiced, 16_000, timeline_start=0.0)
    assert coordinator.lag_seconds(
        elapsed=3.2, capture_ends={"me": 3.2, "them": 3.2}
    ) == pytest.approx(0.0, abs=0.1)

    # 60.8 s of mic audio while them stays capture-idle (no new chunks).
    for _ in range(190):
        coordinator.feed("me", quiet, 16_000, timeline_start=0.0)

    assert coordinator.lag_seconds(
        elapsed=64.0, capture_ends={"me": 64.0, "them": 3.2}
    ) == pytest.approx(0.0, abs=0.2)
    assert coordinator.lag_seconds(elapsed=64.0) > 50.0
    coordinator.finalize()


def test_lag_them_resumes_after_idle_gap_without_permanent_offset(tmp_path):
    """Speech after an idle gap lands on compact time with no stuck offset.

    Capture chunks after the gap keep compact timestamps (3.2 -> 3.84 s, not
    64 s), and the recognizer answers with fresh text. The capture-cursor lag
    stays ~0; only the legacy fallback keeps the ~60 s gap forever.
    """
    coordinator = _idle_coordinator(tmp_path, commit=True)
    voiced = (np.sin(np.arange(BATCH_SAMPLES) * 0.1) * 2000).astype(np.int16)
    quiet = np.zeros(BATCH_SAMPLES, dtype=np.int16)

    for _ in range(10):
        coordinator.feed("me", voiced, 16_000, timeline_start=0.0)
        coordinator.feed("them", voiced, 16_000, timeline_start=0.0)
    for _ in range(190):
        coordinator.feed("me", quiet, 16_000, timeline_start=0.0)
    them_before = [item for item in coordinator.segments if item.speaker == "them"]
    assert them_before, "the idle channel must have caught-up text first"

    # Two compact batches after the gap (3.2 -> 3.84 s) with fresh speech.
    for _ in range(2):
        coordinator.feed("them", voiced, 16_000, timeline_start=0.0)

    assert coordinator.lag_seconds(
        elapsed=64.64, capture_ends={"me": 64.0, "them": 3.84}
    ) == pytest.approx(0.0, abs=0.2)
    assert coordinator.lag_seconds(elapsed=64.64) > 50.0
    them_after = [item for item in coordinator.segments if item.speaker == "them"]
    assert len(them_after) > len(them_before), "resume must produce fresh text"
    coordinator.finalize()


def test_lag_capture_cursor_reports_genuine_backlog(tmp_path):
    """A capture edge ahead of processing is real backlog, even much later.

    Undrained audio (captured but not yet fed) keeps its compact edge. The
    metric reports ``capture - processed`` per channel and caps the reference
    at the capture edge, so a 2.56 s backlog reads 2.56 s at elapsed 100 s —
    on either channel — instead of the ~99 s the wall clock would claim.
    """
    coordinator = _idle_coordinator(tmp_path, commit=True)
    voiced = (np.sin(np.arange(BATCH_SAMPLES) * 0.1) * 2000).astype(np.int16)

    for _ in range(2):
        coordinator.feed("me", voiced, 16_000, timeline_start=0.0)
        coordinator.feed("them", voiced, 16_000, timeline_start=0.0)

    # Me captured to 3.2 s but only processed 0.64 s; them is caught up.
    assert coordinator.lag_seconds(
        elapsed=100.0, capture_ends={"me": 3.2, "them": 0.64}
    ) == pytest.approx(2.56, abs=0.1)
    # The mirror case: a lagging them surfaces even when me caught up.
    assert coordinator.lag_seconds(
        elapsed=100.0, capture_ends={"me": 0.64, "them": 3.2}
    ) == pytest.approx(2.56, abs=0.1)
    coordinator.finalize()


def test_lag_pending_and_voiced_stall_remain_visible_with_capture_ends(tmp_path):
    """The capture cursor never hides unfed audio or unanswered speech.

    ``pending`` (a partial batch not yet fed) and ``stalled`` (voiced audio
    the recognizer answered nothing for) ride on top of the capture backlog:
    with the capture edge equal to the processed edge the lag still reads the
    partial and the missing text, even when the session clock is far ahead.
    """
    voiced = (np.sin(np.arange(BATCH_SAMPLES) * 0.1) * 2000).astype(np.int16)

    pending_coord = _idle_coordinator(tmp_path, commit=True)
    pending_coord.feed("me", voiced, 16_000, timeline_start=0.0)
    pending_coord.feed(
        "me", np.zeros(1000, dtype=np.int16), 16_000, timeline_start=0.0
    )
    assert pending_coord.lag_seconds(
        elapsed=0.32, capture_ends={"me": 0.32}
    ) == pytest.approx(1000 / 16_000, abs=0.02)
    pending_coord.finalize()

    stalled_coord = _idle_coordinator(tmp_path, commit=False)
    for _ in range(4):
        stalled_coord.feed("me", voiced, 16_000, timeline_start=0.0)
    assert stalled_coord.lag_seconds(
        elapsed=1.28, capture_ends={"me": 1.28}
    ) == pytest.approx(1.28, abs=0.1)
    assert stalled_coord.lag_seconds(
        elapsed=100.0, capture_ends={"me": 1.28}
    ) == pytest.approx(1.28, abs=0.1)
    stalled_coord.finalize()


def test_lag_mic_only_advancing_capture_keeps_backlog_and_caps_reference(tmp_path):
    """A mic-only session keeps genuine backlog; elapsed caps the reference.

    Them never started, so it contributes nothing even with a far capture
    edge. Me reports ``capture - processed`` when capture runs ahead, and an
    explicit pause-excluded elapsed smaller than a skewed capture edge wins
    (``min(elapsed, capture)``), preserving pause semantics. Without
    capture edges the legacy fallback is unchanged.
    """
    coordinator = _idle_coordinator(tmp_path, commit=True)
    voiced = (np.sin(np.arange(BATCH_SAMPLES) * 0.1) * 2000).astype(np.int16)

    for _ in range(10):
        coordinator.feed("me", voiced, 16_000, timeline_start=0.0)

    assert coordinator.lag_seconds(
        elapsed=3.2, capture_ends={"me": 3.2}
    ) == pytest.approx(0.0, abs=0.1)
    # 1.8 s of genuine undrained mic audio, even though elapsed is far later.
    assert coordinator.lag_seconds(
        elapsed=100.0, capture_ends={"me": 5.0}
    ) == pytest.approx(1.8, abs=0.1)
    # A skewed capture edge cannot outrun an explicit pause-excluded clock.
    assert coordinator.lag_seconds(
        elapsed=5.0, capture_ends={"me": 10.0}
    ) == pytest.approx(1.8, abs=0.1)
    assert coordinator.lag_seconds(elapsed=5.0) == pytest.approx(1.8, abs=0.1)
    # A never-started them contributes nothing, however far its edge claims.
    assert coordinator.lag_seconds(
        elapsed=100.0, capture_ends={"me": 3.2, "them": 100.0}
    ) == pytest.approx(0.0, abs=0.1)
    coordinator.finalize()

from __future__ import annotations

import numpy as np
import pytest

from live_runtime_client import LiveRuntimeWorkerError
from transcribe.streaming import (
    BATCH_SAMPLES,
    _COMMIT_TAIL_PAD_S,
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


def test_live_runtime_manager_offline_context_capability():
    import live_runtime_manager

    assert live_runtime_manager.supports_offline_context() in (True, False)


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

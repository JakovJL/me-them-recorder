from __future__ import annotations

import numpy as np
import pytest

from live_runtime_client import LiveRuntimeWorkerError
from transcribe.streaming import BATCH_SAMPLES, StreamingCoordinator


class FakeClient:
    def __init__(self):
        self.calls = []
        self.responses = {
            "me": [
                {"committed": "hello", "unstable": "world", "input_ms": 320},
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

    def begin(self, stream, language):
        self.calls.append(("begin", stream, language))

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
        ("begin", "me", "en-US"),
        ("begin", "them", "en-US"),
    ]
    assert [(item.speaker, item.text) for item in segments] == [
        ("me", "hello"), ("them", "bonjour"), ("me", "world")
    ]
    assert any(event["unstable"]["text"] == "world" for event in events if event["unstable"])
    assert all(event["generation"] == 7 for event in events)
    assert client.calls[-1] == ("unload",)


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

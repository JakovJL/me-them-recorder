"""The streaming coordinator's lag metric and backend reporting.

``lag_seconds`` answers "how much speech has been fed that the drawer has no
text for yet", and ``model_backend`` records whether the runtime actually put
the model on the GPU. Both exist so a Nemotron session that falls behind can be
diagnosed instead of guessed at, so the tests pin the cases that matter: a
recognizer that keeps up reads ~0, one that stops answering grows, and — the
regression this metric was rewritten for — a channel that is simply *silent*
never accumulates a fake backlog.
"""
from __future__ import annotations

import numpy as np
import pytest

from transcribe.streaming import BATCH_SAMPLES, StreamingCoordinator

VOICED = np.full(BATCH_SAMPLES, 3000, dtype=np.int16)
SILENT = np.zeros(BATCH_SAMPLES, dtype=np.int16)


class _LagClient:
    """Recognizer stand-in that commits a sentence per voiced batch."""

    def __init__(self, *, commit: bool = True, backend: str = "cpu") -> None:
        self.commit = commit
        self.backend = backend
        self.fed_ms = 0
        self.text = ""

    def hello(self) -> None:
        pass

    def load_model(self, _path, _backend) -> dict:
        return {"backend": self.backend, "architecture": "parakeet"}

    def begin(self, _stream, _language, context_right=None) -> None:
        pass

    def feed(self, _stream, samples) -> dict:
        self.fed_ms += samples.size * 1000 // 16000
        # A real recognizer only advances its hypothesis on speech; silence
        # returns the same text.
        voiced = bool(np.max(np.abs(samples)) >= 300)
        if self.commit and voiced:
            self.text += "ok. "
        return {
            "committed": self.text,
            "unstable": "",
            "input_ms": self.fed_ms,
        }

    def finalize(self, _stream) -> dict:
        return {"committed": self.text, "unstable": "", "input_ms": self.fed_ms}

    def unload_model(self) -> None:
        pass


def _coordinator(client: _LagClient) -> StreamingCoordinator:
    coordinator = StreamingCoordinator(client, lambda event: None, generation=0)
    coordinator.start("model", backend="auto", language="en")
    return coordinator


def _feed(coordinator: StreamingCoordinator, samples, batches: int) -> None:
    for _ in range(batches):
        coordinator.feed("me", samples, 16000, timeline_start=0.0)


def test_lag_is_zero_while_the_text_keeps_up():
    coordinator = _coordinator(_LagClient(commit=True))

    _feed(coordinator, VOICED, 10)

    assert coordinator.lag_seconds() == pytest.approx(0.0, abs=0.05)


def test_lag_reports_speech_that_produced_no_text():
    coordinator = _coordinator(_LagClient(commit=False))

    _feed(coordinator, VOICED, 10)  # 10 * 320 ms of speech fed, nothing committed

    assert coordinator.lag_seconds() == pytest.approx(3.2, abs=0.05)


def test_silence_never_accumulates_lag():
    """The regression this metric exists for: a quiet channel is not behind.

    Measuring from the raw fed position counted every silent second of a call
    as backlog, so a five-minute conversation reported tens of seconds of
    "lag" while its text was half a second behind.
    """
    coordinator = _coordinator(_LagClient(commit=True))
    _feed(coordinator, VOICED, 5)

    _feed(coordinator, SILENT, 300)  # ~96 s of nobody speaking on this channel

    assert coordinator.lag_seconds() == pytest.approx(0.0, abs=0.05)


def test_lag_grows_only_for_speech_after_silence():
    client = _LagClient(commit=False)
    coordinator = _coordinator(client)
    _feed(coordinator, SILENT, 100)  # a long stretch of quiet

    assert coordinator.lag_seconds() == pytest.approx(0.0, abs=0.05)

    _feed(coordinator, VOICED, 4)  # speech the recognizer has not answered yet

    assert coordinator.lag_seconds() == pytest.approx(1.28, abs=0.1)


def test_lag_recovers_when_commits_catch_up():
    client = _LagClient(commit=False)
    coordinator = _coordinator(client)

    _feed(coordinator, VOICED, 10)
    behind = coordinator.lag_seconds()
    assert behind > 3.0

    client.commit = True
    _feed(coordinator, VOICED, 6)

    assert coordinator.lag_seconds() < behind


def test_lag_starts_at_zero_before_any_audio():
    coordinator = _coordinator(_LagClient(commit=False))

    assert coordinator.lag_seconds() == 0.0


def test_model_backend_reports_what_the_runtime_selected():
    coordinator = _coordinator(_LagClient(backend="vulkan"))

    assert coordinator.model_backend == "vulkan"
    assert coordinator.backend_info["architecture"] == "parakeet"


def test_model_backend_is_empty_before_a_load():
    coordinator = StreamingCoordinator(
        _LagClient(), lambda event: None, generation=0
    )

    assert coordinator.model_backend == ""
    assert coordinator.backend_info == {}

"""The streaming coordinator's lag metric and backend reporting.

``lag_seconds`` answers "how much captured audio has the recognizer not reached
yet", and ``model_backend`` records whether the runtime actually put the model
on the GPU. Both exist so a Nemotron session that falls behind can be diagnosed
instead of guessed at, so the tests pin the cases that matter: a recognizer that
keeps up reads ~0, one slower than the capture grows, and neither a *silent*
channel nor a loud one without words (music, ringing) fakes a backlog.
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


def _coordinator(client: _LagClient, *, gated: bool = False) -> StreamingCoordinator:
    coordinator = StreamingCoordinator(
        client, lambda event: None, generation=0, enable_live_gate=gated,
    )
    coordinator.start("model", backend="auto", language="en")
    return coordinator


def _feed(coordinator: StreamingCoordinator, samples, batches: int) -> None:
    for _ in range(batches):
        coordinator.feed("me", samples, 16000, timeline_start=0.0)


def test_lag_is_zero_while_the_text_keeps_up():
    coordinator = _coordinator(_LagClient(commit=True))

    _feed(coordinator, VOICED, 10)

    assert coordinator.lag_seconds() == pytest.approx(0.0, abs=0.05)


@pytest.mark.parametrize("gated", [False, True])
def test_loud_sound_without_words_is_not_lag(gated):
    """Music, ringing or noise before a call: every batch was processed, and
    there are no words to wait for. It used to read as half a minute of delay
    on a recognizer that kept up (BUG-123)."""
    coordinator = _coordinator(_LagClient(commit=False), gated=gated)

    _feed(coordinator, VOICED, 100)  # 32 s of loud sound, not a single word

    assert coordinator.lag_seconds(elapsed=32.0) == pytest.approx(0.0, abs=0.05)
    assert coordinator.lag_seconds(
        elapsed=40.0, capture_ends={"me": 32.0},
    ) == pytest.approx(0.0, abs=0.05)
    # The log still tells such a recording from a quiet one.
    assert coordinator.wordless_peak_seconds == pytest.approx(32.0, abs=0.05)


def test_audio_waiting_behind_loud_sound_is_still_lag():
    coordinator = _coordinator(_LagClient(commit=False), gated=True)

    _feed(coordinator, VOICED, 100)

    assert coordinator.lag_seconds(
        elapsed=60.0, capture_ends={"me": 39.0},
    ) == pytest.approx(7.0, abs=0.05)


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


def test_wordless_sound_is_counted_from_the_last_words():
    client = _LagClient(commit=True)
    coordinator = _coordinator(client)
    _feed(coordinator, VOICED, 20)  # speech with text all along
    _feed(coordinator, SILENT, 100)  # quiet adds nothing

    assert coordinator.wordless_peak_seconds == pytest.approx(0.0, abs=0.05)

    client.commit = False
    _feed(coordinator, VOICED, 4)  # loud, no words
    client.commit = True
    _feed(coordinator, VOICED, 6)  # words again: the count starts over

    assert coordinator.wordless_peak_seconds == pytest.approx(1.28, abs=0.1)


def test_lag_shrinks_as_the_queue_is_processed():
    coordinator = _coordinator(_LagClient(commit=True))

    _feed(coordinator, VOICED, 10)
    assert coordinator.lag_seconds(elapsed=6.4) == pytest.approx(3.2, abs=0.05)

    _feed(coordinator, VOICED, 6)
    assert coordinator.lag_seconds(elapsed=6.4) == pytest.approx(1.28, abs=0.05)


def test_slow_feeding_grows_lag_even_while_partial_text_keeps_arriving():
    """The reported lie: every batch produced *some* text (a partial update),
    so the old voiced-only metric reset to ~0 while the drawer was tens of
    seconds behind the speech. The capture-clock gap must keep growing."""
    now = [0.0]
    coordinator = StreamingCoordinator(
        _LagClient(commit=True),
        lambda event: None,
        generation=0,
        clock=lambda: now[0],
    )
    coordinator.start("model", backend="auto", language="en")

    for _ in range(10):
        now[0] += 1.0  # a 320 ms batch takes a full second: slower than real time
        coordinator.feed("me", VOICED, 16000, timeline_start=0.0)

    # 10 s of capture clock against 3.2 s fed: the text is 6.8 s behind.
    assert coordinator.lag_seconds() == pytest.approx(6.8, abs=0.1)
    # The explicit recording clock (pause-excluded session time) is the
    # production path and must give the same answer.
    assert coordinator.lag_seconds(elapsed=10.0) == pytest.approx(6.8, abs=0.1)


def test_lag_stays_zero_when_feeding_keeps_real_time():
    """The counterpart guard: a recognizer that consumes each batch in less
    than the audio's own duration must not accumulate a fake backlog."""
    now = [0.0]
    coordinator = StreamingCoordinator(
        _LagClient(commit=True),
        lambda event: None,
        generation=0,
        clock=lambda: now[0],
    )
    coordinator.start("model", backend="auto", language="en")

    for _ in range(10):
        now[0] += 0.32
        coordinator.feed("me", VOICED, 16000, timeline_start=0.0)

    assert coordinator.lag_seconds() == pytest.approx(0.0, abs=0.05)


def test_lag_is_measured_against_the_session_clock_not_the_wall_clock():
    """While paused the capture clock freezes; a wall-clock reading would
    count the pause as backlog forever after. The caller passes the
    pause-excluded session elapsed, and the metric follows it."""
    coordinator = _coordinator(_LagClient(commit=True))

    _feed(coordinator, VOICED, 10)

    assert coordinator.lag_seconds(elapsed=3.2) == pytest.approx(0.0, abs=0.05)
    assert coordinator.lag_seconds(elapsed=40.0) == pytest.approx(36.8, abs=0.1)


def test_lag_starts_at_zero_before_any_audio():
    coordinator = _coordinator(_LagClient(commit=False))

    assert coordinator.lag_seconds() == 0.0


def test_lag_uses_worst_started_channel_not_max_fed_edge():
    """A lagging THEM must surface even when ME already caught up.

    The old ``max(fed edges)`` hid the slower channel behind the faster one:
    ME fed to the current clock gave a zero shared backlog while THEM was
    still seconds behind. Each started stream is now measured on its own
    capture-clock backlog.
    """
    client = _LagClient(commit=True)
    coordinator = _coordinator(client)
    for _ in range(10):
        coordinator.feed("me", VOICED, 16000, timeline_start=0.0)
    for _ in range(2):
        coordinator.feed("them", VOICED, 16000, timeline_start=0.0)

    # ME is caught up (3.2 s fed against a 3.2 s clock); THEM only fed 0.64 s.
    assert coordinator.lag_seconds(elapsed=3.2) == pytest.approx(2.56, abs=0.1)


def test_lag_ignores_never_started_channel():
    coordinator = _coordinator(_LagClient(commit=True))

    # No audio consumed on either channel: an explicit recording clock far
    # ahead must not fabricate lag from streams that never started.
    assert coordinator.lag_seconds(elapsed=10.0) == 0.0


def test_quiet_gate_advances_honest_cursor_without_fabricating_lag():
    """Skipped silence counts as processed; it never becomes backlog."""
    client = _LagClient(commit=True)
    coordinator = StreamingCoordinator(
        client, lambda event: None, generation=0, enable_live_gate=True,
    )
    coordinator.start("model", backend="auto", language="en")

    for _ in range(100):
        coordinator.feed("me", SILENT, 16000, timeline_start=0.0)

    # 32 s of gated quiet consumed: the original cursor advanced honestly,
    # no native inference ran, and no lag is reported.
    assert client.fed_ms == 0
    assert coordinator.lag_seconds(elapsed=32.0) == pytest.approx(0.0, abs=0.1)
    segments = coordinator.finalize()
    assert segments == []


def test_low_level_mic_noise_is_processed_without_fabricated_missing_speech():
    """Room tone must not turn into minutes of missing-text lag.

    Weak audio above the conservative gate floor is still sent to native
    so a quiet reply is not discarded. Without recognized text it is not
    definite speech, though: the log must not count every low-level window
    as sound that lost its words.
    """
    client = _LagClient(commit=False)
    coordinator = _coordinator(client, gated=True)
    room_tone = np.full(BATCH_SAMPLES, 100, dtype=np.int16)
    _feed(coordinator, room_tone, 1000)

    assert client.fed_ms == 320_000, "weak audio must still reach native"
    assert coordinator.segments == []
    assert coordinator.lag_seconds(elapsed=320.0) == pytest.approx(0.0)
    assert coordinator.wordless_peak_seconds == pytest.approx(0.0)
    # A real capture-clock gap remains visible for the same weak input.
    assert coordinator.lag_seconds(elapsed=326.5) == pytest.approx(6.5)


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

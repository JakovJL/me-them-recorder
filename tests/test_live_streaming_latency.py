"""Deterministic speech→durable-line latency simulation for streaming live.

The ``_NativeStreamSim`` below is a LEGACY approximation, not the installed
runtime: a word becomes visible in the recognizer hypothesis on the feed
that contains its last audio, and text commits when the complete-word
boundary of the common prefix of the last three hypotheses grows
(``kStableHypothesisCount = 3``) — but its boundary helper returns the
full length at end-of-text, so a terminal word commits on agreement
alone. The installed runtime (``live-runtime/src/main.cpp:278``) instead
always backs to whitespace, so a terminal word (especially a one-word
reply) stays tentative across silent feeds until another word arrives or
``finalize`` runs. The legacy sim therefore models the pre-fix
understanding and stays only as the labeled before/after segmentation
comparison; the real per-utterance finalize/begin turn lifecycle is
covered by the faithful gated test at the bottom of this file (and by
tests/test_live_streaming.py). Feeding runs at real time (one 320 ms batch
per 320 ms of wall clock), so the measured latency isolates the native
commit delay plus the coordinator flush policy — not device throughput.
The frontend adds at most ~0.37 s on top (0.25 s emit limit + 0.12 s poll).
"""
from __future__ import annotations

import math

import numpy as np
import pytest

from transcribe import streaming as streaming_module
from transcribe.streaming import BATCH_MS, BATCH_SAMPLES, StreamingCoordinator

STABLE_HYPOTHESES = 3


def _common_prefix_len(texts: list[str]) -> int:
    limit = min(len(text) for text in texts)
    for index in range(limit):
        if len({text[index] for text in texts}) > 1:
            return index
    return limit


def _complete_word_boundary(text: str, size: int) -> int:
    """Legacy boundary approximation — DIFFERS from the installed runtime.

    Returns the full length at end-of-text (``size == len(text)``), so an
    agreed terminal word commits without a following word. The installed
    runtime's ``complete_word_boundary`` (live-runtime/src/main.cpp:278)
    always backs to whitespace and never does this. Kept so the legacy
    before/after latency comparison below still measures what it always
    measured; the faithful boundary lives in ``_faithful_word_boundary``
    and in tests/test_live_streaming.py.
    """
    size = min(size, len(text))
    if size == len(text) or text[size] == " ":
        return size
    cut = text.rfind(" ", 0, size)
    return cut + 1


class _NativeStreamSim:
    """One stream of the sidecar's stable-prefix commit policy."""

    def __init__(self, voiced: set[int], completions: dict[int, list[str]]) -> None:
        self.voiced = voiced
        self.completions = completions
        self.full = ""
        self.history: list[str] = []
        self.committed = ""
        self.batch = 0

    def feed(self) -> dict:
        words = self.completions.get(self.batch)
        if words:
            for word in words:
                self.full = f"{self.full} {word}" if self.full else word
        self.history.append(self.full)
        if len(self.history) > STABLE_HYPOTHESES:
            self.history.pop(0)
        if len(self.history) == STABLE_HYPOTHESES:
            candidate = _complete_word_boundary(
                self.full, _common_prefix_len(self.history)
            )
            if candidate > len(self.committed) and self.full.startswith(self.committed):
                self.committed = self.full[:candidate]
        tentative = (
            self.full[len(self.committed):]
            if self.full.startswith(self.committed)
            else self.full
        )
        result = {
            "committed": self.committed,
            "unstable": tentative,
            "input_ms": (self.batch + 1) * BATCH_MS,
        }
        self.batch += 1
        return result

    def finalize(self) -> dict:
        return {
            "committed": self.full,
            "unstable": "",
            "input_ms": self.batch * BATCH_MS,
        }


class SimClient:
    def __init__(self, plans: dict[str, tuple[set[int], dict[int, list[str]]]]) -> None:
        self.sims = {
            stream: _NativeStreamSim(voiced, completions)
            for stream, (voiced, completions) in plans.items()
        }

    def hello(self):
        pass

    def load_model(self, _path, _backend):
        pass

    def begin(self, _stream, _language, context_right=None):
        pass

    def feed(self, stream, _samples):
        return self.sims[stream].feed()

    def finalize(self, stream):
        return self.sims[stream].finalize()

    def unload_model(self):
        pass


def _build_plan(utterances: list[tuple[str, int, int]]):
    """Turn (text, speech_batches, gap_batches) into a batch plan.

    Returns the voiced batch set, per-batch word completions (all words of an
    utterance become visible on its last voiced batch — a conservative model:
    real recognizers start emitting earlier), the speech end of each utterance
    in batch units, and the total batch count.
    """
    voiced: set[int] = set()
    completions: dict[int, list[str]] = {}
    ends: list[int] = []
    batch = 0
    for text, speech, gap in utterances:
        for _ in range(speech):
            voiced.add(batch)
            batch += 1
        completions.setdefault(batch - 1, []).extend(text.split())
        ends.append(batch)
        batch += gap
    return voiced, completions, ends, batch


_ME_REPLIES = [
    "yes", "okay", "right", "sure", "no", "agreed",
    "correct", "exactly", "fine", "true", "clear", "done",
]
_THEM_SENTENCES = [
    "so we should review the rollout plan today",
    "let me check the calendar for next week",
    "the deadline is tight but achievable i think",
    "we can ship the fix once tests pass",
    "please send the notes after the call",
    "our team finished the migration yesterday",
    "the customer asked for a small delay",
    "i will forward the document tonight",
    "that number looks wrong to me now",
    "let us decide on the venue quickly",
    "the audit is scheduled for friday morning",
    "call me back when you are free",
]
_ROUNDS = 12
_STRIDE = 16  # batches per round: 1 me batch + 15 batch gap (~4.8 s)


def _run_scenario(monkeypatch, *, deep_ms: float) -> dict[str, list[float]]:
    monkeypatch.setattr(
        streaming_module, "_PAUSE_DEEP_MS", deep_ms, raising=False
    )
    me_utts = [
        (_ME_REPLIES[index], 1, _STRIDE - 1) for index in range(_ROUNDS)
    ]
    them_utts = [
        (_THEM_SENTENCES[index], 6, _STRIDE - 6) for index in range(_ROUNDS)
    ]
    plans: dict[str, tuple[set[int], dict[int, list[str]]]] = {}
    pending: dict[str, list[dict]] = {}
    totals: dict[str, int] = {}
    for stream, utts in (("me", me_utts), ("them", them_utts)):
        voiced, completions, ends, total = _build_plan(utts)
        plans[stream] = (voiced, completions)
        totals[stream] = total
        pending[stream] = [
            {"end_batch": end, "words": set(text.split()), "latency": None}
            for (text, _speech, _gap), end in zip(utts, ends)
        ]
    total_batches = max(totals.values()) + 8  # trailing silence for flushes
    clock = [0.0]
    coordinator = StreamingCoordinator(
        SimClient(plans), lambda _event: None, generation=1,
        clock=lambda: clock[0],
    )
    coordinator.start(None, backend="auto", language="en")

    voiced_wave = (np.sin(np.arange(BATCH_SAMPLES) * 0.1) * 2000).astype(np.int16)
    quiet = np.zeros(BATCH_SAMPLES, dtype=np.int16)
    seen = 0

    def attribute() -> None:
        nonlocal seen
        segments = coordinator.segments
        for segment in segments[seen:]:
            queue = pending[segment.speaker]
            words = set(segment.text.split())
            for entry in queue:
                if entry["latency"] is None and entry["words"] <= words:
                    entry["latency"] = clock[0] - entry["end_batch"] * BATCH_MS / 1000.0
        seen = len(segments)

    for batch in range(total_batches):
        clock[0] = (batch + 1) * BATCH_MS / 1000.0
        for stream in ("me", "them"):
            voiced, _completions = plans[stream]
            samples = voiced_wave if batch in voiced else quiet
            coordinator.feed(stream, samples, 16_000, timeline_start=0.0)
            attribute()
    coordinator.finalize()
    attribute()
    return {
        stream: [entry["latency"] for entry in queue if entry["latency"] is not None]
        for stream, queue in pending.items()
    }


def _p95(samples: list[float]) -> float:
    ordered = sorted(samples)
    index = max(0, math.ceil(0.95 * len(ordered)) - 1)
    return ordered[index]


def test_short_me_reply_latency_bounded_after_fix(monkeypatch):
    # Legacy-sim comparison (see module docstring): the sim commits the
    # terminal word itself, so this measures the coordinator pause-flush
    # policy, not the native turn lifecycle.
    latencies = _run_scenario(monkeypatch, deep_ms=streaming_module._PAUSE_DEEP_MS)
    me_p95 = _p95(latencies["me"])
    them_p95 = _p95(latencies["them"])
    print(f"AFTER  me p95={me_p95:.2f}s them p95={them_p95:.2f}s "
          f"(samples me={len(latencies['me'])} them={len(latencies['them'])})")
    # Speech end -> durable segment: native commit (~1 s) + deep pause (1.6 s
    # of silence before the flush check fires). Every reply must flush.
    assert len(latencies["me"]) == _ROUNDS
    assert me_p95 <= 2.6
    assert len(latencies["them"]) == _ROUNDS
    assert them_p95 <= 2.2


def test_gated_quiet_me_avoids_inference_and_backlog_with_reply_intact(tmp_path):
    """Slow-native regression: quiet ME costs no inference and no 2x backlog.

    Continuous THEM speech plus quiet ME against a slow native client whose
    clock advances on every inference (no sleeps): the gated ME pays (almost)
    no native feeds throughout leading silence and develops no shared backlog,
    while a voiced ME reply still makes it through fully before Stop. The
    ungated replay of the same audio pays the old 2x cost (ME + THEM feeds
    per window) and falls behind.
    """
    import numpy as np

    voiced = (np.sin(np.arange(BATCH_SAMPLES) * 0.1) * 2000).astype(np.int16)
    quiet = np.zeros(BATCH_SAMPLES, dtype=np.int16)

    class SlowClient:
        def __init__(self, clock, cost=0.2):
            self.clock = clock
            self.cost = cost
            self.feeds: dict[str, int] = {"me": 0, "them": 0}
            self.text: dict[str, str] = {"me": "", "them": ""}

        def hello(self):
            pass

        def load_model(self, _path, _backend):
            pass

        def begin(self, _stream, _language, context_right=None):
            pass

        def feed(self, stream, samples):
            self.clock[0] += self.cost
            self.feeds[stream] += 1
            flat = np.asarray(samples, dtype=np.float32).reshape(-1)
            rms = float(np.sqrt(np.mean(flat ** 2))) if flat.size else 0.0
            if rms > 100.0:
                if stream == "me":
                    self.text[stream] += "yes. "
                else:
                    self.text[stream] += "ok. "
            return {
                "committed": self.text[stream],
                "unstable": "",
                "input_ms": self.feeds[stream] * BATCH_MS,
            }

        def finalize(self, stream):
            return {
                "committed": self.text[stream],
                "unstable": "",
                "input_ms": self.feeds[stream] * BATCH_MS,
            }

        def unload_model(self):
            pass

    def _run(*, gated: bool):
        clock = [0.0]
        client = SlowClient(clock)
        coordinator = StreamingCoordinator(
            client, lambda _event: None, generation=1,
            clock=lambda: clock[0], enable_live_gate=gated,
        )
        coordinator.start(tmp_path / "model.gguf", backend="auto", language="en")
        for _ in range(20):
            coordinator.feed("them", voiced, 16_000, timeline_start=0.0)
            coordinator.feed("me", quiet, 16_000, timeline_start=0.0)
        lag = coordinator.lag_seconds()
        me_feeds = client.feeds["me"]
        # A short voiced ME reply plus enough trailing quiet to flush it.
        coordinator.feed("me", voiced, 16_000, timeline_start=0.0)
        for _ in range(6):
            coordinator.feed("me", quiet, 16_000, timeline_start=0.0)
        segments = coordinator.finalize()
        me_text = " ".join(
            item.text for item in segments if item.speaker == "me"
        )
        return lag, me_feeds, me_text, client.feeds["them"]

    gated_lag, gated_me, gated_text, gated_them = _run(gated=True)
    old_lag, old_me, _old_text, _old_them = _run(gated=False)

    assert gated_me == 0, "leading ME silence must pay no native inference"
    assert gated_them == 20
    assert gated_lag == pytest.approx(0.0, abs=0.3)
    assert old_me == 20, "ungated ME pays inference for every quiet window"
    assert old_lag > 1.0, "ungated ME+THEM feeds per window build backlog"
    assert "yes." in gated_text, "the voiced ME reply survives gating to Stop"


def test_short_me_reply_stranded_under_old_policy(monkeypatch):
    # Legacy-sim comparison (see module docstring): the pre-deep-flush
    # coordinator policy measured through the same approximate sim.
    # The previous policy: no deep-pause flush, pause flush needs >= 2 words.
    latencies = _run_scenario(monkeypatch, deep_ms=float("inf"))
    me_p95 = _p95(latencies["me"])
    them_p95 = _p95(latencies["them"])
    print(f"BEFORE me p95={me_p95:.2f}s them p95={them_p95:.2f}s "
          f"(samples me={len(latencies['me'])} them={len(latencies['them'])})")
    # One-word replies waited for the NEXT me utterance (~4.8 s round gap).
    assert me_p95 >= 3.0
    # them multi-word sentences never depended on the deep flush.
    assert them_p95 <= 2.2


def _faithful_word_boundary(text: str, size: int) -> int:
    """The installed runtime's boundary (live-runtime/src/main.cpp:278).

    Always backs to whitespace: an agreed terminal word never commits
    pre-finalize. Unlike ``_complete_word_boundary`` above, which is the
    legacy approximation.
    """
    size = min(size, len(text))
    while size > 0 and not text[size - 1].isspace():
        size -= 1
    return size


class _FaithfulGateSim:
    """Faithful per-utterance decoder for the gated coordinator.

    Words complete into the full hypothesis on fixed native-call ordinals;
    commits use the real whitespace-backing boundary over the last three
    hypotheses; ``finalize`` commits the whole hypothesis and clears
    unstable; ``begin`` resets the per-decoder hypothesis and ``input_ms``
    counter, like the runtime replacing the session and its view. State is
    per stream: a quiet channel finalizes empty and never inherits the
    other channel's words.
    """

    def __init__(self, plans: dict[str, dict[int, list[str]]]) -> None:
        self.completions = plans
        self.full: dict[str, str] = {}
        self.history: dict[str, list[str]] = {}
        self.committed: dict[str, str] = {}
        self.input_ms: dict[str, int] = {}
        self.calls: dict[str, int] = {}
        self.finalize_calls = 0
        self.begin_calls: list[tuple[str, str, object]] = []

    def hello(self):
        pass

    def load_model(self, _path, _backend):
        return {}

    def begin(self, stream, language, context_right=None):
        self.begin_calls.append((stream, language, context_right))
        self.full[stream] = ""
        self.history[stream] = []
        self.committed[stream] = ""
        self.input_ms[stream] = 0

    def feed(self, stream, _samples):
        plan = self.completions.get(stream, {})
        ordinal = self.calls.get(stream, 0)
        for word in plan.get(ordinal, []):
            current = self.full.get(stream, "")
            self.full[stream] = f"{current} {word}" if current else word
        full = self.full.get(stream, "")
        history = self.history.setdefault(stream, [])
        history.append(full)
        if len(history) > STABLE_HYPOTHESES:
            history.pop(0)
        committed = self.committed.get(stream, "")
        if len(history) == STABLE_HYPOTHESES:
            candidate = _faithful_word_boundary(
                full, _common_prefix_len(history)
            )
            if candidate > len(committed) and full.startswith(committed):
                committed = full[:candidate]
                self.committed[stream] = committed
        unstable = (
            full[len(committed):] if full.startswith(committed) else full
        )
        self.calls[stream] = self.calls.get(stream, 0) + 1
        self.input_ms[stream] = self.input_ms.get(stream, 0) + BATCH_MS
        return {
            "committed": committed,
            "unstable": unstable,
            "input_ms": self.input_ms[stream],
        }

    def finalize(self, stream):
        self.finalize_calls += 1
        full = self.full.get(stream, "")
        self.committed[stream] = full
        return {"committed": full, "unstable": "", "input_ms": self.input_ms.get(stream, 0)}

    def unload_model(self):
        pass


def test_gated_terminal_word_turns_close_via_finalize_with_bounded_latency(tmp_path):
    """Faithful gated lifecycle: one-word replies close via finalize, fast.

    Runs the gated coordinator against the installed runtime's real
    boundary (a terminal word never commits pre-finalize — the legacy
    ``_NativeStreamSim`` above cannot show this because it commits the
    terminal word itself). Each reply must become durable ~1.9 s after
    speech end (6 trailing quiet batches + the unchanged-hypothesis rule
    closing the turn through a real finalize), the skipped gap must pay no
    inference, and a later reply must reopen only its stream with true
    timestamps — no duplicates, no missing words.
    """
    rounds = ["yes", "ok", "sure"]
    # Native-call ordinals of each round's voiced batch under the test's own
    # schedule (round 1: no pre-roll retained, so 1 + 6 calls; later rounds
    # replay 2 pre-roll batches first, so 2 + 1 + 6 calls each).
    completions = {"me": {0: ["yes"], 9: ["ok"], 18: ["sure"]}}
    sim = _FaithfulGateSim(completions)
    clock = [0.0]
    coordinator = StreamingCoordinator(
        sim, lambda _event: None, generation=1,
        clock=lambda: clock[0], enable_live_gate=True,
    )
    coordinator.start(tmp_path / "model.gguf", backend="auto", language="en")

    voiced = (np.sin(np.arange(BATCH_SAMPLES) * 0.1) * 2000).astype(np.int16)
    quiet = np.zeros(BATCH_SAMPLES, dtype=np.int16)
    speech_ends: list[float] = []
    latencies: list[float] = []
    seen = 0

    def attribute() -> None:
        nonlocal seen
        segments = coordinator.segments
        for segment in segments[seen:]:
            index = rounds.index(segment.text)
            latencies.append(clock[0] - speech_ends[index])
        seen = len(segments)

    for round_index in range(3):
        coordinator.feed("me", voiced, 16_000, timeline_start=0.0)
        clock[0] += BATCH_MS / 1000.0
        speech_ends.append(clock[0])
        attribute()
        for _ in range(10):
            coordinator.feed("me", quiet, 16_000, timeline_start=0.0)
            clock[0] += BATCH_MS / 1000.0
            attribute()

    # Every reply durable before Stop (each before its round's quiet ran
    # out), with bounded speech-end→durable latency: ~1.92 s of trailing
    # quiet plus the finalize, comfortably inside the legacy 2.6 s bound.
    assert [item.text for item in coordinator.segments] == rounds
    assert len(latencies) == 3
    assert max(latencies) <= 2.6
    print(f"GATED-FAITHFUL latencies={[f'{lat:.2f}s' for lat in latencies]} "
          f"(samples={len(latencies)})")
    # True onsets on the session timeline (11 batches per round).
    starts = [item.start for item in coordinator.segments]
    assert starts == pytest.approx([0.0, 3.52, 7.04])
    # Three per-utterance turn closes plus no other finalize traffic, and
    # exactly two me-only reopens after the initial begins.
    assert sim.finalize_calls == 3
    assert sim.begin_calls == [
        ("me", "en-US", None),
        ("them", "en-US", None),
        ("me", "en-US", None),
        ("me", "en-US", None),
    ]
    # After the last close, further long quiet pays no native inference.
    calls_before = dict(sim.calls)
    for _ in range(10):
        coordinator.feed("me", quiet, 16_000, timeline_start=0.0)
        clock[0] += BATCH_MS / 1000.0
    assert sim.calls == calls_before
    segments = coordinator.finalize()
    assert [item.text for item in segments] == rounds

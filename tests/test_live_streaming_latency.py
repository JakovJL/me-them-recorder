"""Deterministic speech→durable-line latency simulation for streaming live.

Mirrors the native sidecar commit policy (``live-runtime/src/main.cpp``): a
word becomes visible in the recognizer hypothesis on the feed that contains
its last audio, and text commits only when the complete-word-boundary common
prefix of the last three hypotheses grows (``kStableHypothesisCount = 3``).
Feeding runs at real time (one 320 ms batch per 320 ms of wall clock), so the
measured latency isolates the native commit delay plus the coordinator flush
policy — not device throughput. The frontend adds at most ~0.37 s on top
(0.25 s emit limit + 0.12 s poll).
"""
from __future__ import annotations

import math

import numpy as np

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


def test_short_me_reply_stranded_under_old_policy(monkeypatch):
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

"""Merge Whisper segments with pyannote speaker turns (plan item 9, var. B).

Used only for the Groq + Room path: Groq gives us transcript segments (with
timestamps) but no speaker labels; pyannote gives us speaker turns (with
timestamps) but no text. We fuse them on the shared timeline.

Algorithm (interval-intersection by dominant speaker):
  For each transcript segment S, find the pyannote turn(s) that overlap S in
  time. Sum the overlap duration per speaker; the speaker with the largest
  total overlap is assigned to S. Segments with no overlap are marked
  "unknown".

Fast speaker changes (rapid turn-taking) are handled by the same rule: even
  if a segment overlaps several turns, the dominant one wins. We don't try
  to split a single segment across speakers — that would require word-level
  alignment, which is exactly what WhisperX gives us in the local path. For
  the Groq path we accept segment-level granularity as a documented limit.

Inputs are plain dataclasses so this module is testable without pyannote.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from transcribe.types import Segment


@dataclass(frozen=True)
class SpeakerTurn:
    """One contiguous span attributed to a single speaker by pyannote."""

    start: float
    end: float
    speaker: str  # pyannote label, e.g. "SPEAKER_00"


def _overlap(a_start: float, a_end: float, b_start: float, b_end: float) -> float:
    """Intersection length of [a_start,a_end] and [b_start,b_end]; >= 0."""
    return max(0.0, min(a_end, b_end) - max(a_start, b_start))


def assign_dominant_speaker(
    segment: Segment,
    turns: list[SpeakerTurn],
    min_overlap: float = 0.05,
) -> str:
    """Return the speaker with the most overlap with this segment.

    Returns "unknown" if no turn overlaps by at least `min_overlap` seconds.
    Ties are broken by the speaker's EARLIEST contributing turn start, then by
    label — so for interleaved turns (A,B,A,B...) the speaker who first talked
    wins, not whoever happened to contribute the last sub-turn.
    """
    if not turns:
        return "unknown"

    # Aggregate per speaker: total overlap + earliest turn start. Per-turn
    # accumulation (the previous approach) mis-ranked interleaved speakers.
    totals: dict[str, float] = {}
    earliest: dict[str, float] = {}
    for turn in turns:
        ov = _overlap(segment.start, segment.end, turn.start, turn.end)
        if ov <= 0:
            continue
        totals[turn.speaker] = totals.get(turn.speaker, 0.0) + ov
        prev_start = earliest.get(turn.speaker, float("inf"))
        if turn.start < prev_start:
            earliest[turn.speaker] = turn.start

    if not totals or max(totals.values()) < min_overlap:
        return "unknown"

    # Dominant = largest total overlap; tie-break: earliest start, then label.
    return min(
        totals.items(),
        key=lambda kv: (-kv[1], earliest[kv[0]], kv[0]),
    )[0]


def merge(
    segments: list[Segment],
    turns: list[SpeakerTurn],
    min_overlap: float = 0.05,
) -> list[Segment]:
    """Attach a speaker label to each segment in-place and return them.

    Segments keep their original text/timestamps; only `.speaker` is set.
    """
    for seg in segments:
        seg.speaker = assign_dominant_speaker(seg, turns, min_overlap=min_overlap)
    return segments

"""Common transcript segment model.

A Segment is the smallest unit a transcription engine emits and the merge /
output stages consume. Engines translate their native shapes into this so
downstream code is engine-agnostic.

`speaker` is set later by the diarization stage; engines leave it as None.
`confidence` is optional because some backends (Groq) don't return it.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass
class Segment:
    """One transcript segment on the shared timeline.

    start/end: seconds relative to the session t0.
    text: cleaned, stripped transcript.
    speaker: None until transcription/diarization assigns it; a compatible
        role ("me", "them", "unknown") or a raw diarization label in the
        intermediate pipeline.
    confidence: average log-prob or model confidence in [0,1], if available.
    speaker_name: optional custom display name frozen at save time.
    speaker_id: stable per-voice identity (``speaker_1``, ``speaker_2``, ...)
        assigned after Room/import diarization; None for Call channels.
    language: ISO 639-1 code the engine detected or was told to use for this
        transcript ("en", "ru", ...). Set from the recognizer result so
        downstream consumers (analysis) can pin the output language without
        trusting a model's guess.
    """

    start: float
    end: float
    text: str
    speaker: Optional[str] = None
    confidence: Optional[float] = None
    speaker_name: Optional[str] = None
    speaker_id: Optional[str] = None
    language: Optional[str] = None

    def __post_init__(self) -> None:
        # Producer invariant: the shared timeline expects end >= start. A
        # transposed pair (observed in saved output: single-word lines with
        # end ~4.6 s before start) must not poison a whole meeting, so the
        # single construction point every engine and loader goes through
        # swaps it instead of letting one bad segment kill the file.
        if self.end < self.start:
            self.start, self.end = self.end, self.start


class DiarizationFailure(RuntimeError):
    """Speaker separation failed after a usable transcript was produced."""

    def __init__(self, message: str, segments: list[Segment]) -> None:
        super().__init__(message)
        self.segments = segments


def default_speaker_label(speaker_id: Optional[str]) -> Optional[str]:
    """Return the language-neutral saved-output label for a speaker id."""
    value = str(speaker_id or "")
    prefix = "speaker_"
    if not value.startswith(prefix):
        return None
    number = value[len(prefix):]
    if not number.isdigit() or int(number) < 1:
        return None
    return f"Speaker {int(number)}"


def segment_speaker_label(segment: Segment) -> str:
    """Resolve a stable label for analysis and saved human-readable output."""
    return (
        segment.speaker_name
        or default_speaker_label(segment.speaker_id)
        or segment.speaker
        or "unknown"
    )

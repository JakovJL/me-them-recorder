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
    speaker: None until diarization assigns it; one of {"me","them","unknown"}.
    confidence: average log-prob or model confidence in [0,1], if available.
    speaker_name: optional display name frozen at save time; None until then.
    """

    start: float
    end: float
    text: str
    speaker: Optional[str] = None
    confidence: Optional[float] = None
    speaker_name: Optional[str] = None


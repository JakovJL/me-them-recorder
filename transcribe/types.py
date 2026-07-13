"""Common transcript segment model.

A Segment is the smallest unit a transcription engine emits and the merge /
output stages consume. Engines translate their native shapes into this so
downstream code is engine-agnostic.

`speaker` is set later by the diarization stage; engines leave it as None.
`confidence` is optional because some backends (Groq) don't return it.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Optional


@dataclass
class Segment:
    """One transcript segment on the shared timeline.

    start/end: seconds relative to the session t0.
    text: cleaned, stripped transcript.
    speaker: None until diarization assigns it; one of {"me","them","unknown"}.
    confidence: average log-prob or model confidence in [0,1], if available.
    """

    start: float
    end: float
    text: str
    speaker: Optional[str] = None
    confidence: Optional[float] = None

    def to_dict(self) -> dict:
        return asdict(self)


def merge_segments_by_speaker(segments: list[Segment]) -> list[Segment]:
    """Coalesce consecutive segments that share the same speaker label.

    Used after diarization assignment to avoid runs like [me, me, me] being
    printed on three lines. Consecutive segments with different speakers are
    kept separate. Segments with speaker=None keep their boundaries.
    """
    if not segments:
        return []
    out: list[Segment] = []
    cur = Segment(
        start=segments[0].start,
        end=segments[0].end,
        text=segments[0].text,
        speaker=segments[0].speaker,
        confidence=segments[0].confidence,
    )
    for seg in segments[1:]:
        same = seg.speaker == cur.speaker
        if same:
            cur.end = seg.end
            sep = " " if cur.text and not cur.text.endswith(" ") else ""
            cur.text = f"{cur.text}{sep}{seg.text}"
            if seg.confidence is not None:
                cur.confidence = seg.confidence
        else:
            out.append(cur)
            cur = Segment(
                start=seg.start, end=seg.end, text=seg.text,
                speaker=seg.speaker, confidence=seg.confidence,
            )
    out.append(cur)
    return out

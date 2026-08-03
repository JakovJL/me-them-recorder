"""Assign me/them labels after diarization (plan item 10).

Heuristic: the user is typically the one who starts the conversation, so the
FIRST speaker on the timeline is "me" and every other speaker is "them".
This is a reasonable default but can be wrong (e.g. the other person greets
first); that's why the GUI offers manual reassignment, which re-runs
`apply_mapping` on the same segments.

Segments labeled "unknown" (no diarization overlap) are kept as "unknown"
in the output so the user can see there was speech we couldn't attribute.
"""
from __future__ import annotations

from typing import Optional

from transcribe.types import Segment


def first_speaker(segments: list[Segment]) -> Optional[str]:
    """Return the pyannote label of the earliest-speaking labeled segment.

    Looks at the segment with the smallest .start that has a speaker label
    other than None/"unknown". Returns None if there is no labeled speech.
    """
    labeled = [s for s in segments if s.speaker and s.speaker != "unknown"]
    if not labeled:
        return None
    return min(labeled, key=lambda s: s.start).speaker


def assign_me_them(segments: list[Segment]) -> list[Segment]:
    """Label segments me/them in-place: first speaker -> me, rest -> them."""
    me_label = first_speaker(segments)
    if me_label is None:
        # No diarization info at all: leave speakers as-is (likely None).
        return segments
    for seg in segments:
        if seg.speaker is None or seg.speaker == "unknown":
            continue
        seg.speaker = "me" if seg.speaker == me_label else "them"
    return segments


def apply_mapping(
    segments: list[Segment],
    mapping: dict[str, str],
) -> list[Segment]:
    """Re-label segments from a user-edited speaker mapping.

    `mapping` maps pyannote labels (e.g. "SPEAKER_00") to "me"/"them".
    Segments whose speaker isn't in the mapping (including "unknown") are
    left untouched. Used by the GUI's manual reassignment dialog.
    """
    for seg in segments:
        if seg.speaker in mapping:
            seg.speaker = mapping[seg.speaker]
    return segments


def apply_display_names(segments, me_name, them_name, *, preserve_existing=False):
    """Freeze display names onto segments from their me/them role.

    The role key in ``speaker`` is left untouched (it drives CSS, remap and
    capture); only the optional ``speaker_name`` display field is populated.
    Empty names fall back to the role string. ``unknown``/unlabeled segments
    keep ``speaker_name`` = None. When ``preserve_existing`` is true, a name
    already loaded from a saved meeting remains authoritative.
    """
    me_label = (me_name or "").strip() or "me"
    them_label = (them_name or "").strip() or "them"
    for seg in segments:
        if preserve_existing and getattr(seg, "speaker_name", None):
            continue
        if seg.speaker == "me":
            seg.speaker_name = me_label
        elif seg.speaker == "them":
            seg.speaker_name = them_label
    return segments

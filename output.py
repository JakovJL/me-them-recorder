"""Write finalized transcripts to disk (plan items 17, 18).

Two files per recording, named by the same stem as the WAVs:
  - meeting_<timestamp>.txt  : human-readable, me/them lines with offsets
  - meeting_<timestamp>.json : fixed schema, machine-readable

WAV cleanup (item 18, Granola-style): optionally delete the intermediate WAV
files after a successful write. Default off; configurable in settings.
"""
from __future__ import annotations

import json
import logging
from dataclasses import asdict
from pathlib import Path
from typing import Iterable

from config import OUTPUT_DIR
from transcribe.types import Segment

log = logging.getLogger(__name__)


def _hhmmss(seconds: float) -> str:
    """Format an offset as [HH:MM:SS]. Negative/NaN/inf -> [00:00:00]."""
    try:
        s = max(0, int(round(seconds)))
    except (ValueError, TypeError, OverflowError):
        s = 0
    return f"[{s // 3600:02d}:{(s % 3600) // 60:02d}:{s % 60:02d}]"


def write_text(segments: Iterable[Segment], path: Path) -> Path:
    """Write the human-readable me/them transcript.

    Format:
      [00:00:03] me:    Привет, как дела?
      [00:00:07] them:  Хорошо, спасибо.
    Speaker labels are padded to a fixed width for readability. Segments with
    speaker None / "unknown" are labeled "unknown".
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []
    for seg in segments:
        sp = seg.speaker or "unknown"
        lines.append(f"{_hhmmss(seg.start)} {sp:<5}: {seg.text}")
    path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    log.info("output: wrote %s (%d lines)", path, len(lines))
    return path


def write_json(segments: Iterable[Segment], path: Path) -> Path:
    """Write the machine-readable transcript with the fixed schema.

    Schema (plan item 17):
      [{ "start": float, "end": float, "speaker": str,
          "text": str, "confidence": float|null }, ...]
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = [
        {
            "start": float(seg.start),
            "end": float(seg.end),
            "speaker": seg.speaker or "unknown",
            "text": seg.text,
            "confidence": (None if seg.confidence is None else float(seg.confidence)),
        }
        for seg in segments
    ]
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    log.info("output: wrote %s (%d segments)", path, len(payload))
    return path


def write_both(
    segments: list[Segment],
    stem: str,
    out_dir: Path = OUTPUT_DIR,
    wav_paths: dict[str, Path] | None = None,
    delete_wav: bool = False,
) -> dict[str, Path]:
    """Write .txt + .json for a recording and optionally delete source WAVs.

    Returns a dict {"txt": ..., "json": ...} (and the WAVs are removed only
    AFTER both writes succeed, so a write failure never loses the audio).
    """
    txt_path = out_dir / f"{stem}.txt"
    json_path = out_dir / f"{stem}.json"
    write_text(segments, txt_path)
    write_json(segments, json_path)

    if delete_wav and wav_paths:
        for label, wav in wav_paths.items():
            try:
                wav.unlink()
                log.info("output: deleted wav %s (%s)", wav, label)
            except OSError as exc:
                log.warning("output: couldn't delete %s: %s", wav, exc)
    return {"txt": txt_path, "json": json_path}

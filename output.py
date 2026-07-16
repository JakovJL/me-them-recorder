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


def _analysis_item(item: dict, text_key: str = "text") -> str:
    timestamp = item.get("timestamp") or item.get("start")
    prefix = f"[{timestamp}] " if timestamp else ""
    return f"{prefix}{str(item.get(text_key) or '').strip()}".strip()


def write_analysis(
    analysis: dict, stem: str, out_dir: Path = OUTPUT_DIR
) -> dict[str, Path]:
    """Save optional meeting analysis without changing transcript schemas."""
    out_dir.mkdir(parents=True, exist_ok=True)
    markdown_path = out_dir / f"{stem}.summary.md"
    json_path = out_dir / f"{stem}.analysis.json"

    lines = ["# Резюме встречи", "", str(analysis.get("summary") or "—").strip()]
    sections = (
        ("Решения", "decisions"),
        ("Задачи", "tasks"),
        ("Ключевые вопросы", "questions"),
    )
    for title, key in sections:
        lines.extend(["", f"## {title}", ""])
        items = analysis.get(key) or []
        if not items:
            lines.append("—")
            continue
        for item in items:
            text = _analysis_item(item)
            if key == "tasks":
                details = []
                if item.get("assignee"):
                    details.append(f"ответственный: {item['assignee']}")
                if item.get("deadline"):
                    details.append(f"срок: {item['deadline']}")
                if details:
                    text += f" ({'; '.join(details)})"
            lines.append(f"- {text}")

    lines.extend(["", "## Главы", ""])
    chapters = analysis.get("chapters") or []
    if chapters:
        for chapter in chapters:
            title = _analysis_item(chapter, "title")
            summary = str(chapter.get("summary") or "").strip()
            lines.append(f"- **{title}** — {summary}" if summary else f"- **{title}**")
    else:
        lines.append("—")
    if analysis.get("model"):
        lines.extend(["", f"_Модель: {analysis['model']}_"])

    markdown_path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    json_path.write_text(
        json.dumps(analysis, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    log.info("output: wrote meeting analysis %s and %s", markdown_path, json_path)
    return {"summary": markdown_path, "analysis": json_path}

"""Read-only query layer over the saved-meeting files in ``output/``.

Shared by the MCP server (``mcp/server.py``) and usable by future surfaces
(webhooks, cross-meeting search). Nothing here ever writes: ``output.py``
owns the artifacts and this module only reads them. ``out_dir`` is injectable
so tests can point the layer at ``tmp_path``.
"""
from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path

from config import OUTPUT_DIR
from output import (
    TRANSCRIPT_SIDECAR_SUFFIXES, list_saved_meetings, load_interview_session,
    load_meeting_title, load_saved_meeting,
)
from transcribe.types import Segment, segment_speaker_label

log = logging.getLogger(__name__)


def _segments(items: object) -> list[Segment]:
    return items if isinstance(items, list) else []


def _speakers_in_order(segments: list[Segment]) -> list[str]:
    """Speaker labels in order of first appearance (stable for the UI/tests)."""
    seen: list[str] = []
    for segment in segments:
        label = segment_speaker_label(segment)
        if label not in seen:
            seen.append(label)
    return seen


def _analysis_items(value: object, text_key: str = "text", *extra: str) -> list[dict]:
    """Normalize analysis lists into ``{text, timestamp?, ...extra}`` dicts."""
    out: list[dict] = []
    for item in value if isinstance(value, list) else []:
        if not isinstance(item, dict):
            continue
        entry: dict = {"text": str(item.get(text_key) or "").strip()}
        if text_key != "text":
            entry[text_key] = entry["text"]
        timestamp = (
            item.get("timestamp") if item.get("timestamp") is not None else item.get("start")
        )
        if timestamp is not None:
            entry["timestamp"] = timestamp
        for key in extra:
            if item.get(key):
                entry[key] = item[key]
        if entry["text"]:
            out.append(entry)
    return out


def _analysis_texts(analysis: object) -> list[tuple[str, float | str | None]]:
    """Flatten analysis prose into ``(text, timestamp)`` pairs for search."""
    if not isinstance(analysis, dict):
        return []
    texts: list[tuple[str, float | str | None]] = []
    summary = str(analysis.get("summary") or "").strip()
    if summary:
        texts.append((summary, None))
    for key in ("decisions", "tasks", "questions", "chapters"):
        items = analysis.get(key)
        for item in items if isinstance(items, list) else []:
            if not isinstance(item, dict):
                continue
            timestamp = item.get("timestamp")
            if timestamp is None:
                timestamp = item.get("start")
            for field in (("title", "summary") if key == "chapters" else ("text",)):
                text = str(item.get(field) or "").strip()
                if text:
                    texts.append((text, timestamp))
    return texts


def _qa_texts(history: object) -> list[tuple[str, float | str | None]]:
    texts: list[tuple[str, float | str | None]] = []
    for entry in history if isinstance(history, list) else []:
        if not isinstance(entry, dict):
            continue
        question = str(entry.get("question") or "").strip()
        if question:
            texts.append((question, None))
        answer = entry.get("answer")
        text = str(answer.get("answer") or "") if isinstance(answer, dict) else str(answer or "")
        if text.strip():
            texts.append((text.strip(), None))
        sources = answer.get("evidence") if isinstance(answer, dict) else None
        for source in sources if isinstance(sources, list) else []:
            if not isinstance(source, dict):
                continue
            excerpt = str(source.get("excerpt") or "").strip()
            timestamp = source.get("timestamp")
            if timestamp is None:
                timestamp = source.get("start")
            if excerpt:
                texts.append((excerpt, timestamp))
    return texts


def _analysis_payload(analysis: object) -> dict | None:
    if not isinstance(analysis, dict):
        return None
    return {
        "summary": str(analysis.get("summary") or "").strip(),
        "decisions": _analysis_items(analysis.get("decisions")),
        "tasks": _analysis_items(analysis.get("tasks"), "text", "assignee", "deadline"),
        "questions": _analysis_items(analysis.get("questions")),
        "chapters": _analysis_items(analysis.get("chapters"), "title", "summary"),
    }


class McpQueries:
    """Read-only access to saved meetings; ``out_dir`` defaults to OUTPUT_DIR."""

    def __init__(self, out_dir: Path | None = None) -> None:
        self.out_dir = out_dir or OUTPUT_DIR

    def list_meetings(self) -> list[dict]:
        """Saved meetings, newest first, in the shape MCP clients consume."""
        return [
            {
                "stem": meeting["stem"],
                "title": meeting["title"],
                "saved_at": meeting["saved_at"],
                "day": meeting["day"],
                "duration_seconds": meeting["duration"],
                "segment_count": meeting["segment_count"],
                "speakers": meeting["speakers"],
                "draft": bool(meeting.get("draft", False)),
                "has_analysis": meeting["has_analysis"],
                # Provenance so an agent can tell a quick draft-quality
                # capture from a final pass (and which engine made it).
                "transcription": meeting["transcription"],
                "excerpt": meeting["excerpt"],
            }
            for meeting in list_saved_meetings(out_dir=self.out_dir)
        ]

    def get_meeting(self, stem: str) -> dict:
        """One meeting in full. Raises ValueError for missing/invalid stems."""
        loaded = load_saved_meeting(stem, out_dir=self.out_dir)
        segments = _segments(loaded.get("segments"))
        try:
            interview = load_interview_session(str(loaded["stem"]), out_dir=self.out_dir)
        except (OSError, ValueError, UnicodeError) as exc:
            log.warning("MCP interview read skipped for %s: %s", stem, exc)
            interview = None
        # Only saved suggestions and their result metadata are public here;
        # the preparation profile (CV/instructions) and the Interview trace
        # (``.interview.trace.jsonl``: provider messages) remain outside MCP.
        interview_fields = {
            "id", "question", "answer", "details", "model", "model_name",
            "provider", "usage", "created_at", "segments_count", "snapshot_end",
            "tier", "request_id", "attempt_id", "resolved_question",
            "resolved_question_source", "full_basis", "revises_quick",
            "continuation", "fallback_used",
        }
        return {
            "stem": loaded["stem"],
            "title": load_meeting_title(str(loaded["stem"]), out_dir=self.out_dir),
            "saved_at": loaded["saved_at"],
            "day": loaded["day"],
            "draft": loaded["draft"],
            "mode": str(loaded.get("mode") or ""),
            "duration_seconds": round(max((s.end for s in segments), default=0.0), 3),
            "speakers": _speakers_in_order(segments),
            "transcript": [
                {
                    "start": segment.start,
                    "end": segment.end,
                    "speaker": segment_speaker_label(segment),
                    # The display label loses the me/them role and the stable
                    # identity once a name is set; agents need both.
                    "role": segment.speaker or "unknown",
                    "speaker_id": segment.speaker_id,
                    "text": segment.text,
                }
                for segment in segments
            ],
            "transcription": loaded.get("transcription"),
            "analysis": _analysis_payload(loaded.get("analysis")),
            "qa_history": loaded.get("qa_history") or [],
            "interview_history": [
                {key: value for key, value in entry.items() if key in interview_fields}
                for entry in (interview.get("history") or [])
            ] if interview else [],
        }

    def search_meetings(self, query: str, limit: int = 20) -> list[dict]:
        """Case-insensitive substring search over titles, transcript text,
        analysis (including chapters), and saved Q&A. Each transcript is
        loaded once; malformed/disappearing files are skipped independently.
        """
        needle = str(query or "").strip().casefold()
        if not needle:
            return []
        try:
            limit = max(1, min(int(limit), 50))
        except (TypeError, ValueError, OverflowError):
            limit = 20
        results: list[dict] = []
        for path in self.out_dir.glob("*.json"):
            if path.name.endswith(TRANSCRIPT_SIDECAR_SUFFIXES):
                continue
            stem = path.stem
            try:
                loaded = load_saved_meeting(stem, out_dir=self.out_dir)
                title = load_meeting_title(stem, out_dir=self.out_dir)
            except (OSError, ValueError, UnicodeError) as exc:
                log.warning("MCP search skipped %s: %s", stem, exc)
                continue
            segments = _segments(loaded.get("segments"))
            match: tuple[str, int, float | str | None] | None = None
            for segment in segments:
                position = segment.text.casefold().find(needle)
                if position >= 0:
                    match = (segment.text, position, segment.start)
                    break
            if match is None:
                for text, timestamp in (
                    _analysis_texts(loaded.get("analysis"))
                    + _qa_texts(loaded.get("qa_history"))
                ):
                    position = text.casefold().find(needle)
                    if position >= 0:
                        match = (text, position, timestamp)
                        break
            title_hit = needle in (title or stem).casefold()
            if match is None and not title_hit:
                continue
            if match is not None:
                text, position, timestamp = match
                start = max(0, position - 40)
                snippet = (
                    ("…" if start else "")
                    + text[start : position + 80].strip()
                    + ("…" if position + 80 < len(text) else "")
                )
            else:
                snippet = " ".join(segment.text for segment in segments)[:120]
                timestamp = None
            results.append(
                {
                    "stem": stem,
                    "title": title,
                    "saved_at": loaded["saved_at"],
                    "snippet": snippet,
                    "timestamp": timestamp,
                }
            )
        results.sort(
            key=lambda item: (datetime.fromisoformat(item["saved_at"]).timestamp(), item["stem"]),
            reverse=True,
        )
        return results[:limit]

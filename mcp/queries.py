"""Read-only query layer over the saved-meeting files in ``output/``.

Shared by the MCP server (``mcp/server.py``) and usable by future surfaces
(webhooks, cross-meeting search). Nothing here ever writes: ``output.py``
owns the artifacts and this module only reads them. ``out_dir`` is injectable
so tests can point the layer at ``tmp_path``.
"""
from __future__ import annotations

from pathlib import Path

from config import OUTPUT_DIR
from output import list_saved_meetings, load_meeting_title, load_saved_meeting
from transcribe.types import Segment, segment_speaker_label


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
    for key in ("decisions", "tasks", "questions"):
        for item in analysis.get(key) or []:
            if isinstance(item, dict) and str(item.get("text") or "").strip():
                timestamp = (
                    item.get("timestamp")
                    if item.get("timestamp") is not None
                    else item.get("start")
                )
                texts.append((str(item["text"]).strip(), timestamp))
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
                "has_analysis": meeting["has_analysis"],
                "excerpt": meeting["excerpt"],
            }
            for meeting in list_saved_meetings(out_dir=self.out_dir)
        ]

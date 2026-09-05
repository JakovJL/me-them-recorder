"""Tests for the MCP read-only query layer over output/."""
from __future__ import annotations

import pytest

from mcp.queries import McpQueries
from output import save_meeting_title, write_analysis, write_both
from transcribe.types import Segment


def _meeting(tmp_path, stem="meeting_2026-09-01_10-30-00", title="Kickoff"):
    segments = [
        Segment(0.0, 2.0, "Привет", speaker="me"),
        Segment(2.0, 4.5, "Здорово, начинаем", speaker="them", speaker_name="Аня"),
    ]
    write_both(segments, stem, out_dir=tmp_path)
    save_meeting_title(stem, title, out_dir=tmp_path)
    write_analysis(
        {
            "summary": "Краткое резюме",
            "decisions": [{"text": "Запускаем в пятницу", "timestamp": "00:01:00"}],
            "tasks": [{"text": "Отправить договор", "assignee": "Аня", "deadline": "пт"}],
            "questions": [{"text": "Кто ведёт бюджет?"}],
            "chapters": [{"title": "Вступление", "timestamp": "00:00:00", "summary": "Приветствие"}],
        },
        stem,
        out_dir=tmp_path,
    )
    return segments


def test_list_meetings_maps_saved_fields(tmp_path):
    _meeting(tmp_path)

    meetings = McpQueries(tmp_path).list_meetings()

    assert len(meetings) == 1
    meeting = meetings[0]
    assert meeting["stem"] == "meeting_2026-09-01_10-30-00"
    assert meeting["title"] == "Kickoff"
    assert meeting["speakers"] == ["me", "Аня"]
    assert meeting["duration_seconds"] == 4.5
    assert meeting["has_analysis"] is True
    assert meeting["excerpt"].startswith("Привет")

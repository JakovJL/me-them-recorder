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


def test_get_meeting_returns_transcript_and_analysis(tmp_path):
    _meeting(tmp_path)

    meeting = McpQueries(tmp_path).get_meeting("meeting_2026-09-01_10-30-00")

    assert meeting["title"] == "Kickoff"
    assert meeting["speakers"] == ["me", "Аня"]
    assert meeting["transcript"][1] == {
        "start": 2.0,
        "end": 4.5,
        "speaker": "Аня",
        "role": "them",
        "speaker_id": None,
        "text": "Здорово, начинаем",
    }
    assert meeting["analysis"]["summary"] == "Краткое резюме"
    assert meeting["analysis"]["tasks"][0]["assignee"] == "Аня"
    assert meeting["analysis"]["chapters"][0]["title"] == "Вступление"


def test_get_meeting_without_analysis_has_none(tmp_path):
    write_both(
        [Segment(0.0, 1.0, "привет", speaker="me")],
        "meeting_2026-09-02_09-00-00",
        out_dir=tmp_path,
    )

    meeting = McpQueries(tmp_path).get_meeting("meeting_2026-09-02_09-00-00")

    assert meeting["analysis"] is None
    assert meeting["speakers"] == ["me"]


def test_get_meeting_propagates_invalid_stem(tmp_path):
    with pytest.raises(ValueError):
        McpQueries(tmp_path).get_meeting("../escape")


def test_search_matches_transcript_text(tmp_path):
    _meeting(tmp_path)

    hits = McpQueries(tmp_path).search_meetings("начинаем")

    assert len(hits) == 1
    assert hits[0]["stem"] == "meeting_2026-09-01_10-30-00"
    assert "начинаем" in hits[0]["snippet"].casefold()
    assert hits[0]["timestamp"] == 2.0


def test_search_matches_analysis_task_text(tmp_path):
    _meeting(tmp_path)

    hits = McpQueries(tmp_path).search_meetings("договор")

    assert len(hits) == 1
    assert "договор" in hits[0]["snippet"].casefold()


def test_search_matches_title_case_insensitively(tmp_path):
    _meeting(tmp_path)

    hits = McpQueries(tmp_path).search_meetings("kickoff")

    assert len(hits) == 1
    assert hits[0]["title"] == "Kickoff"


def test_search_respects_limit(tmp_path):
    for index in range(3):
        write_both(
            [Segment(0.0, 1.0, f"текст про запуск {index}", speaker="me")],
            f"meeting_2026-09-0{index + 1}_09-00-00",
            out_dir=tmp_path,
        )

    hits = McpQueries(tmp_path).search_meetings("запуск", limit=2)

    assert len(hits) == 2


def test_search_empty_query_returns_empty(tmp_path):
    _meeting(tmp_path)

    assert McpQueries(tmp_path).search_meetings("   ") == []


def test_list_meetings_reports_draft_flag(tmp_path):
    from output import write_both
    from transcribe.types import Segment

    write_both(
        [Segment(0, 1, "draft", speaker="me")], "meeting_dr", out_dir=tmp_path,
        draft=True,
    )
    write_both(
        [Segment(0, 1, "done", speaker="me")], "meeting_fn", out_dir=tmp_path
    )

    rows = {row["stem"]: row for row in McpQueries(out_dir=tmp_path).list_meetings()}

    assert rows["meeting_dr"]["draft"] is True
    assert rows["meeting_fn"]["draft"] is False


def test_get_meeting_exposes_role_identity_and_provenance(tmp_path):
    from output import save_transcription_metadata

    stem = "meeting_2026-09-01_11-00-00"
    segments = [
        Segment(0.0, 2.0, "Вопрос", speaker="them", speaker_name="Аня"),
        Segment(2.0, 4.0, "Ответ", speaker="me", speaker_id="speaker_1"),
    ]
    write_both(segments, stem, out_dir=tmp_path)
    save_transcription_metadata(
        stem, "quick", "chunked", "large-v3-turbo", "ru",
        out_dir=tmp_path, engine="local", mode="call",
    )

    meeting = McpQueries(tmp_path).get_meeting(stem)

    first, second = meeting["transcript"]
    # The display label stays, but the role and stable identity survive it.
    assert first["speaker"] == "Аня"
    assert first["role"] == "them"
    assert first["speaker_id"] is None
    assert second["role"] == "me"
    assert second["speaker_id"] == "speaker_1"
    assert meeting["transcription"]["quality"] == "quick"
    assert meeting["transcription"]["engine"] == "local"
    assert meeting["mode"] == "call"


def test_list_meetings_carries_provenance(tmp_path):
    from output import save_transcription_metadata

    stem = "meeting_2026-09-01_12-00-00"
    write_both([Segment(0.0, 1.0, "ok", speaker="me")], stem, out_dir=tmp_path)
    save_transcription_metadata(
        stem, "final", "streaming", "qwen3-nemotron-q8", "auto",
        out_dir=tmp_path, engine="nemotron",
    )

    row = McpQueries(tmp_path).list_meetings()[0]

    assert row["transcription"]["quality"] == "final"
    assert row["transcription"]["engine"] == "nemotron"

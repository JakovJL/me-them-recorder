"""Tests for the MCP read-only query layer over output/."""
from __future__ import annotations

import json

import pytest

import mcp.queries as mcp_queries
from mcp.queries import McpQueries
from output import (
    save_meeting_title, write_analysis, write_both, write_interview_session,
    write_qa_history,
)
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


def _qa_history():
    return [
        {
            "question": "Где отчёт за квартал?",
            "answer": {
                "answer": "Отчёт лежит в общей папке.",
                "not_found": False,
                "evidence": [
                    {"timestamp": 0.0, "speaker": "Аня",
                     "excerpt": "Мы закончили отчёт вчера"},
                    {"timestamp": "00:02:00", "speaker": "me",
                     "excerpt": "Смета приложена к письму"},
                ],
            },
        },
        {"question": "Когда релиз?", "answer": "В пятницу."},
    ]


def _interview_session(history=None):
    return {
        "profile": {
            "cv_text": "СЕКРЕТНОЕ_РЕЗЮМЕ_CV",
            "position": "Backend developer",
            "instructions": "СЕКРЕТНАЯ_ИНСТРУКЦИЯ",
            "language": "ru",
        },
        "segments": [],
        "history": history or [],
    }


def test_get_meeting_returns_saved_qa_history(tmp_path):
    _meeting(tmp_path)
    stem = "meeting_2026-09-01_10-30-00"
    write_qa_history(_qa_history(), stem, out_dir=tmp_path)

    meeting = McpQueries(tmp_path).get_meeting(stem)

    assert [entry["question"] for entry in meeting["qa_history"]] == [
        "Где отчёт за квартал?", "Когда релиз?",
    ]
    structured = meeting["qa_history"][0]["answer"]
    assert structured["answer"] == "Отчёт лежит в общей папке."
    assert structured["evidence"][0]["excerpt"] == "Мы закончили отчёт вчера"
    # A legacy plain-string answer still comes through unchanged.
    assert meeting["qa_history"][1]["answer"] == "В пятницу."


def test_get_meeting_without_optional_histories_keeps_old_fields(tmp_path):
    _meeting(tmp_path)

    meeting = McpQueries(tmp_path).get_meeting("meeting_2026-09-01_10-30-00")

    assert meeting["qa_history"] == []
    assert meeting["interview_history"] == []
    assert meeting["analysis"]["summary"] == "Краткое резюме"
    assert meeting["transcript"][0]["text"] == "Привет"


def test_get_meeting_returns_interview_suggestions_without_profile(tmp_path):
    _meeting(tmp_path)
    stem = "meeting_2026-09-01_10-30-00"
    write_interview_session(
        stem,
        _interview_session(history=[
            {
                "id": "session#1",
                "question": "Расскажите о себе",
                "answer": "Я разработчик.",
                "details": "Детали ответа.",
                "model": "qwen/qwen3",
                "model_name": "Qwen3",
                "provider": "openrouter",
                "usage": {"prompt_tokens": 10, "completion_tokens": 5},
                "created_at": 111.5,
                "segments_count": 3,
                "snapshot_end": 42.0,
                # Hostile extras must not survive the allowlist.
                "cv_text": "СЕКРЕТНОЕ_РЕЗЮМЕ_CV",
                "profile": {"cv_text": "СЕКРЕТНОЕ_РЕЗЮМЕ_CV"},
            }
        ]),
        out_dir=tmp_path,
    )

    meeting = McpQueries(tmp_path).get_meeting(stem)

    assert len(meeting["interview_history"]) == 1
    entry = meeting["interview_history"][0]
    assert set(entry) == {
        "id", "question", "answer", "details", "model", "model_name",
        "provider", "usage", "created_at", "segments_count", "snapshot_end",
    }
    assert entry["question"] == "Расскажите о себе"
    assert entry["answer"] == "Я разработчик."
    assert entry["usage"] == {"prompt_tokens": 10, "completion_tokens": 5}
    blob = json.dumps(meeting, ensure_ascii=False)
    assert "СЕКРЕТНОЕ_РЕЗЮМЕ_CV" not in blob
    assert "СЕКРЕТНАЯ_ИНСТРУКЦИЯ" not in blob


def test_get_meeting_corrupt_interview_sidecar_degrades_to_empty(tmp_path):
    _meeting(tmp_path)
    stem = "meeting_2026-09-01_10-30-00"
    write_qa_history(_qa_history(), stem, out_dir=tmp_path)
    (tmp_path / f"{stem}.interview.json").write_text("{not json", encoding="utf-8")

    meeting = McpQueries(tmp_path).get_meeting(stem)

    assert meeting["interview_history"] == []
    assert meeting["transcript"][0]["text"] == "Привет"
    assert meeting["qa_history"][0]["question"] == "Где отчёт за квартал?"

    # Wrong version / shape is isolated the same way.
    (tmp_path / f"{stem}.interview.json").write_text(
        json.dumps({"version": 99, "profile": {}, "segments": [], "history": []}),
        encoding="utf-8",
    )
    again = McpQueries(tmp_path).get_meeting(stem)
    assert again["interview_history"] == []
    assert again["qa_history"][0]["question"] == "Где отчёт за квартал?"


def test_search_matches_chapter_title_and_summary(tmp_path):
    _meeting(tmp_path)
    stem = "meeting_2026-09-01_10-30-00"
    write_analysis(
        {
            "summary": "Краткое резюме",
            "chapters": [
                {"title": "Бюджет проекта", "summary": "Обсудили смету",
                 "timestamp": "00:10:00"},
            ],
        },
        stem,
        out_dir=tmp_path,
    )

    by_title = McpQueries(tmp_path).search_meetings("бюджет проекта")
    by_summary = McpQueries(tmp_path).search_meetings("смету")

    assert [hit["stem"] for hit in by_title] == [stem]
    assert "Бюджет проекта" in by_title[0]["snippet"]
    assert by_title[0]["timestamp"] == "00:10:00"
    assert [hit["stem"] for hit in by_summary] == [stem]
    assert "смету" in by_summary[0]["snippet"].casefold()


def test_search_matches_qa_question_answer_and_evidence(tmp_path):
    _meeting(tmp_path)
    stem = "meeting_2026-09-01_10-30-00"
    write_qa_history(_qa_history(), stem, out_dir=tmp_path)
    queries = McpQueries(tmp_path)

    by_question = queries.search_meetings("отчёт за квартал")
    by_answer = queries.search_meetings("общей папке")
    by_evidence = queries.search_meetings("закончили отчёт")

    assert [hit["stem"] for hit in by_question] == [stem]
    assert [hit["stem"] for hit in by_answer] == [stem]
    assert [hit["stem"] for hit in by_evidence] == [stem]
    # Evidence keeps a real zero timestamp instead of collapsing it to None.
    assert by_evidence[0]["timestamp"] == 0.0
    assert "закончили отчёт" in by_evidence[0]["snippet"].casefold()


def test_search_orders_newest_first_and_applies_limit(tmp_path):
    for day in ("01", "02", "03"):
        write_both(
            [Segment(0.0, 1.0, "планёрка по запуску", speaker="me")],
            f"meeting_2026-09-{day}_09-00-00",
            out_dir=tmp_path,
        )

    newest_two = McpQueries(tmp_path).search_meetings("планёрка", limit=2)

    assert [hit["stem"] for hit in newest_two] == [
        "meeting_2026-09-03_09-00-00",
        "meeting_2026-09-02_09-00-00",
    ]

    all_hits = McpQueries(tmp_path).search_meetings("планёрка")
    assert [hit["stem"] for hit in all_hits] == [
        "meeting_2026-09-03_09-00-00",
        "meeting_2026-09-02_09-00-00",
        "meeting_2026-09-01_09-00-00",
    ]


def test_search_parses_each_transcript_once_and_ignores_sidecar_candidates(
    tmp_path, monkeypatch
):
    stems = []
    for day in ("01", "02"):
        stem = f"meeting_2026-09-{day}_09-00-00"
        stems.append(stem)
        write_both(
            [Segment(0.0, 1.0, "повторный поиск", speaker="me")],
            stem, out_dir=tmp_path,
        )
        write_analysis({"summary": "разбор"}, stem, out_dir=tmp_path)
        write_qa_history(_qa_history(), stem, out_dir=tmp_path)
        write_interview_session(stem, _interview_session(), out_dir=tmp_path)

    # Lone sidecars (no transcript behind them) must never be enumerated as
    # meeting candidates, even when their payload matches the query.
    (tmp_path / "ghost.qa.json").write_text(
        json.dumps({"version": 1, "entries": [{"question": "повторный поиск"}]}),
        encoding="utf-8",
    )
    (tmp_path / "ghost.analysis.json").write_text(
        json.dumps({"summary": "повторный поиск"}), encoding="utf-8"
    )
    (tmp_path / "ghost.meta.json").write_text(
        json.dumps({"title": "повторный поиск"}), encoding="utf-8"
    )
    (tmp_path / "ghost.interview.json").write_text(
        json.dumps({"version": 1, "profile": {}, "segments": [], "history": []}),
        encoding="utf-8",
    )

    real_load = mcp_queries.load_saved_meeting
    seen: list[str] = []

    def counting_load(stem, out_dir=None):
        seen.append(stem)
        return real_load(stem, out_dir=out_dir)

    def forbidden_list(*args, **kwargs):  # pragma: no cover - must not run
        raise AssertionError("search_meetings must not pre-scan the history")

    monkeypatch.setattr(mcp_queries, "load_saved_meeting", counting_load)
    monkeypatch.setattr(mcp_queries, "list_saved_meetings", forbidden_list)

    hits = McpQueries(tmp_path).search_meetings("повторный поиск")

    assert [hit["stem"] for hit in hits] == [stems[1], stems[0]]
    # Each real transcript was parsed exactly once; no sidecar-derived stem
    # was ever passed to the loader.
    assert sorted(seen) == sorted(stems)


def test_search_skips_corrupt_and_disappearing_candidates(tmp_path, monkeypatch):
    write_both(
        [Segment(0.0, 1.0, "живой запуск один", speaker="me")],
        "meeting_2026-09-01_09-00-00", out_dir=tmp_path,
    )
    write_both(
        [Segment(0.0, 1.0, "живой запуск два", speaker="me")],
        "meeting_2026-09-02_09-00-00", out_dir=tmp_path,
    )
    write_both(
        [Segment(0.0, 1.0, "исчезающий запуск", speaker="me")],
        "meeting_2026-09-03_09-00-00", out_dir=tmp_path,
    )
    (tmp_path / "meeting_corrupt.json").write_text("{not json", encoding="utf-8")
    (tmp_path / "meeting_bytes.json").write_bytes(b"\xff\xfe\x00{")

    real_load = mcp_queries.load_saved_meeting

    def vanishing_load(stem, out_dir=None):
        if stem == "meeting_2026-09-03_09-00-00":
            (tmp_path / f"{stem}.json").unlink()
        return real_load(stem, out_dir=out_dir)

    monkeypatch.setattr(mcp_queries, "load_saved_meeting", vanishing_load)

    hits = McpQueries(tmp_path).search_meetings("запуск")

    assert [hit["stem"] for hit in hits] == [
        "meeting_2026-09-02_09-00-00",
        "meeting_2026-09-01_09-00-00",
    ]


def test_queries_leave_output_files_byte_identical(tmp_path):
    stem = "meeting_2026-09-01_10-30-00"
    _meeting(tmp_path)
    write_qa_history(_qa_history(), stem, out_dir=tmp_path)
    write_interview_session(
        stem,
        _interview_session(history=[{"question": "Q", "answer": "A"}]),
        out_dir=tmp_path,
    )
    before = {
        path.name: path.read_bytes()
        for path in tmp_path.iterdir() if path.is_file()
    }

    queries = McpQueries(tmp_path)
    queries.list_meetings()
    queries.get_meeting(stem)
    queries.search_meetings("запуск")

    after = {
        path.name: path.read_bytes()
        for path in tmp_path.iterdir() if path.is_file()
    }
    assert after == before

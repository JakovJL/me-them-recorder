"""Tests for output.py (plan item 21).

Covers the fixed JSON schema (item 17), the text formatting, and the WAV
cleanup behavior (item 18) — including that WAVs survive a failed write.
"""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import pytest

import output
from output import (
    _hhmmss,
    delete_saved_meeting,
    export_markdown,
    list_draft_stems,
    list_saved_meetings,
    load_saved_meeting,
    write_analysis,
    write_both,
    write_json,
    write_text,
)
from output import write_qa_history  # noqa: E402  (sidecar regression test below)
from transcribe.types import Segment


def test_hhmmss_formats_offsets():
    assert _hhmmss(0) == "[00:00:00]"
    assert _hhmmss(3) == "[00:00:03]"
    assert _hhmmss(75) == "[00:01:15]"
    assert _hhmmss(3661) == "[01:01:01]"


def test_hhmmss_clamps_negative_and_nan():
    assert _hhmmss(-5) == "[00:00:00]"
    assert _hhmmss(float("nan")) == "[00:00:00]"


def test_hhmmss_clamps_inf():
    # int(round(inf)) raises OverflowError, not ValueError — must be caught.
    assert _hhmmss(float("inf")) == "[00:00:00]"
    assert _hhmmss(float("-inf")) == "[00:00:00]"


def test_write_text_format(tmp_path):
    segs = [
        Segment(3.0, 5.4, "Привет", speaker="me"),
        Segment(7.0, 9.0, "Ответ", speaker="them"),
        Segment(10.0, 11.0, "тишина", speaker=None),
    ]
    path = tmp_path / "t.txt"
    write_text(segs, path)
    text = path.read_text(encoding="utf-8")
    assert "[00:00:03] me: Привет" in text
    assert "[00:00:07] them: Ответ" in text
    assert "[00:00:10] unknown: тишина" in text


def test_write_text_draft_marks_only_first_line(tmp_path):
    segs = [
        Segment(0.0, 1.0, "one", speaker="me"),
        Segment(1.0, 2.0, "two", speaker="them"),
    ]
    path = tmp_path / "draft.txt"
    write_text(segs, path, draft=True)
    lines = path.read_text(encoding="utf-8").splitlines()
    assert lines[0].startswith("[DRAFT] [00:00:00]")
    assert not lines[1].startswith("[DRAFT]")


def test_write_json_schema(tmp_path):
    """Item 17: fixed schema includes optional speaker display metadata."""
    segs = [
        Segment(3.0, 5.4, "x", speaker="me", confidence=0.9, language="en"),
        Segment(7.0, 9.0, "y", speaker="them", confidence=None, language=None),
    ]
    path = tmp_path / "t.json"
    write_json(segs, path)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(data, list)
    assert len(data) == 2
    # Verify keys and types of the schema.
    keys = set(data[0].keys())
    assert keys == {
        "start", "end", "speaker", "speaker_name", "speaker_id", "text",
        "confidence", "language",
    }
    assert data[0]["speaker_name"] is None
    assert data[0]["speaker_id"] is None
    assert data[0]["confidence"] == 0.9
    assert data[0]["language"] == "en"
    assert data[1]["confidence"] is None
    assert data[1]["language"] is None
    assert data[1]["speaker"] == "them"


def test_language_survives_save_and_load_round_trip(tmp_path):
    """The recognized language is persisted so re-opened meetings keep it."""
    write_both(
        [Segment(0.0, 1.0, "hello", speaker="me", language="en")],
        "lang_meeting",
        out_dir=tmp_path,
    )
    loaded = load_saved_meeting("lang_meeting", out_dir=tmp_path)
    assert loaded["segments"][0].language == "en"


def test_load_saved_meeting_tolerates_legacy_files_without_language(tmp_path):
    path = tmp_path / "legacy.json"
    path.write_text(json.dumps([{
        "start": 0.0, "end": 1.0, "speaker": "me", "text": "old",
    }]), encoding="utf-8")
    loaded = load_saved_meeting("legacy", out_dir=tmp_path)
    assert loaded["segments"][0].language is None


def test_write_json_speaker_unknown_when_none(tmp_path):
    segs = [Segment(0.0, 1.0, "x", speaker=None)]
    path = tmp_path / "t.json"
    write_json(segs, path)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data[0]["speaker"] == "unknown"


def test_write_json_draft_uses_compatible_wrapper(tmp_path):
    path = tmp_path / "draft.json"
    write_json([Segment(0.0, 1.0, "draft", speaker="me")], path, draft=True)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["draft"] is True
    assert data["segments"][0]["text"] == "draft"


def test_load_saved_meeting_accepts_draft_wrapper(tmp_path):
    write_both(
        [Segment(0.0, 1.0, "draft", speaker="me")],
        "draft_meeting",
        out_dir=tmp_path,
        draft=True,
    )
    loaded = load_saved_meeting("draft_meeting", out_dir=tmp_path)
    assert loaded["draft"] is True
    assert loaded["segments"][0].text == "draft"


def test_load_saved_meeting_marks_legacy_array_as_not_draft(tmp_path):
    write_both(
        [Segment(0.0, 1.0, "final", speaker="me")],
        "final_meeting",
        out_dir=tmp_path,
    )
    loaded = load_saved_meeting("final_meeting", out_dir=tmp_path)
    assert loaded["draft"] is False


def test_export_markdown_includes_transcript_and_speakers(tmp_path):
    write_both(
        [
            Segment(0, 5, "Hello world", speaker="me", speaker_name="Alice"),
            Segment(5, 10, "Hi there", speaker="them", speaker_name="Bob"),
        ],
        "export_meeting",
        out_dir=tmp_path,
    )
    path = export_markdown("export_meeting", out_dir=tmp_path)
    content = path.read_text(encoding="utf-8")
    assert path.name == "export_meeting.export.md"
    assert "## Transcript" in content
    assert "[00:00:00] **Alice:** Hello world" in content
    assert "[00:00:05] **Bob:** Hi there" in content


def test_export_markdown_includes_non_empty_analysis_sections(tmp_path):
    write_both([Segment(0, 5, "Hello", speaker="me")], "export_analysis", out_dir=tmp_path)
    write_analysis(
        {
            "summary": "A short summary",
            "decisions": [{"text": "Decide X"}],
            "tasks": [{"text": "Do Y", "assignee": "Alice", "deadline": "Friday"}],
            "questions": [{"text": "Why?"}],
            "chapters": [{"title": "Intro", "timestamp": 0, "summary": "Start"}],
        },
        "export_analysis",
        out_dir=tmp_path,
    )
    content = export_markdown("export_analysis", out_dir=tmp_path).read_text(encoding="utf-8")
    assert "## Summary" in content
    assert "## Decisions" in content
    assert "## Tasks" in content
    assert "assignee: Alice; due: Friday" in content
    assert "## Key Questions" in content
    assert "## Chapters" in content


def test_export_markdown_prefers_current_analysis_override(tmp_path):
    write_both([Segment(0, 5, "Hello", speaker="me")], "export_live", out_dir=tmp_path)
    write_analysis(
        {"summary": "Saved summary"},
        "export_live",
        out_dir=tmp_path,
    )

    content = export_markdown(
        "export_live",
        out_dir=tmp_path,
        analysis_override={"summary": "Fresh summary"},
    ).read_text(encoding="utf-8")

    assert "Fresh summary" in content
    assert "Saved summary" not in content


def test_export_markdown_omits_empty_analysis_sections(tmp_path):
    write_both([Segment(0, 5, "Hello", speaker="me")], "export_empty", out_dir=tmp_path)
    content = export_markdown("export_empty", out_dir=tmp_path).read_text(encoding="utf-8")
    assert "## Summary" not in content
    assert "## Tasks" not in content


# --- BUG-013: workspace snapshot export, chapter clocks, Q&A, interview ----


def test_export_markdown_current_workspace_needs_no_saved_files(tmp_path):
    """BUG-013(a): the current RAM workspace exports as shown even before
    anything was saved — no transcript/analysis/QA source files are created."""
    path = export_markdown(
        "ram_only_meeting",
        out_dir=tmp_path,
        meeting_override={
            "segments": [
                Segment(0, 5, "Live hello", speaker="me", speaker_name="Alice"),
                Segment(5, 10, "Live answer", speaker="them", speaker_name="Bob"),
            ],
            "analysis": {"summary": "Fresh RAM summary"},
            "qa_history": [
                {
                    "question": "When do we ship?",
                    "answer": {"answer": "Friday", "evidence": []},
                },
            ],
            "title": "Planning call",
        },
    )

    content = path.read_text(encoding="utf-8")
    assert content.startswith("# Planning call")
    assert "[00:00:00] **Alice:** Live hello" in content
    assert "[00:00:05] **Bob:** Live answer" in content
    assert "## Summary" in content and "Fresh RAM summary" in content
    assert "## Q&A" in content
    assert "### When do we ship?" in content and "Friday" in content
    # Only the atomic export was written: exporting is not a save.
    assert [item.name for item in tmp_path.iterdir() if item.is_file()] == [
        "ram_only_meeting.export.md"
    ]


def test_export_markdown_workspace_snapshot_suppresses_stale_disk(tmp_path):
    """BUG-013(a): a complete RAM snapshot (explicit None analysis, empty Q&A)
    never falls back to the stale saved transcript/analysis/QA on disk."""
    write_both(
        [Segment(0, 5, "Stale transcript", speaker="me")],
        "current_meeting",
        out_dir=tmp_path,
    )
    write_analysis({"summary": "Stale saved summary"}, "current_meeting", out_dir=tmp_path)
    write_qa_history(
        [{"question": "Stale question?", "answer": {"answer": "Stale answer"}}],
        "current_meeting",
        out_dir=tmp_path,
    )

    content = export_markdown(
        "current_meeting",
        out_dir=tmp_path,
        meeting_override={
            "segments": [Segment(0, 5, "Fresh transcript", speaker="me")],
            "analysis": None,
            "qa_history": [],
            "title": "Fresh title",
        },
    ).read_text(encoding="utf-8")

    assert content.startswith("# Fresh title")
    assert "Fresh transcript" in content
    assert "Stale transcript" not in content
    assert "Stale saved summary" not in content
    assert "## Summary" not in content
    assert "Stale question?" not in content
    assert "## Q&A" not in content


def test_export_markdown_chapters_render_one_timestamp_prefix(tmp_path):
    """BUG-013(b): one numeric or clock prefix per chapter line (never a
    doubled one), the ``start`` fallback works, and time zero is retained."""
    write_both([Segment(0, 90, "x", speaker="me")], "export_chapters", out_dir=tmp_path)
    write_analysis(
        {
            "summary": "Chapters",
            "chapters": [
                {"title": "Kickoff", "timestamp": 0},
                {"title": "Plan", "timestamp": "00:01:10", "summary": "The plan"},
                {"title": "Growth", "start": 75},
                {"title": "Bracketed", "timestamp": "[00:02:00]"},
            ],
        },
        "export_chapters",
        out_dir=tmp_path,
    )

    content = export_markdown("export_chapters", out_dir=tmp_path).read_text(encoding="utf-8")

    chapter_lines = [line for line in content.splitlines() if line.startswith("- [")]
    assert chapter_lines == [
        "- [00:00:00] **Kickoff**",
        "- [00:01:10] **Plan** — The plan",
        "- [00:01:15] **Growth**",
        "- [00:02:00] **Bracketed**",
    ]


def test_export_markdown_includes_full_qa_history_with_evidence(tmp_path):
    """BUG-013(c): the saved .qa.json exports in full — every entry and its
    cited evidence, with no truncation or paging in a static file."""
    stem = "export_qa"
    write_both([Segment(0, 5, "Hello", speaker="me")], stem, out_dir=tmp_path)
    history = [
        {
            "question": f"Question {index}?",
            "answer": {
                "answer": f"Answer {index}",
                "evidence": [
                    {
                        "speaker": "them",
                        "timestamp": f"00:00:{index:02d}",
                        "excerpt": f"Proof {index}",
                    },
                ],
            },
        }
        for index in range(60)
    ]
    history.append(
        {"question": "No speaker?", "answer": {"answer": "Bare", "evidence": [
            {"timestamp": "00:01:00", "excerpt": "Unattributed proof"},
            {"timestamp": 0, "excerpt": "Numeric zero proof"},
        ]}},
    )
    write_qa_history(history, stem, out_dir=tmp_path)

    content = export_markdown(stem, out_dir=tmp_path).read_text(encoding="utf-8")

    assert "## Q&A" in content
    assert content.count("### Question ") == 60
    assert "### Question 0?" in content and "Answer 0" in content
    assert "- them: [00:00:00] Proof 0" in content
    assert "### Question 59?" in content and "Answer 59" in content
    assert "- them: [00:00:59] Proof 59" in content
    assert "### No speaker?" in content
    assert "- [00:01:00] Unattributed proof" in content
    assert "- [00:00:00] Numeric zero proof" in content


def test_export_markdown_workspace_interview_history_replaces_stale_disk(tmp_path):
    """The RAM interview snapshot carries its history and never the CV/profile;
    a complete workspace snapshot exports that history, not the stale sidecar."""
    from output import write_interview_session

    stem = "export_interview"
    write_both([Segment(0, 5, "Hello", speaker="me")], stem, out_dir=tmp_path)
    write_interview_session(
        stem,
        {
            "profile": {
                "cv_text": "SECRET-CV-CONTENT",
                "position": "Engineer",
                "instructions": "be concise",
                "language": "auto",
            },
            "segments": [],
            "history": [
                {
                    "question": "Stale disk question",
                    "answer": {"answer": "Stale suggestion"},
                    "details": "",
                    "model": "m",
                    "usage": None,
                    "created_at": "t",
                    "segments_count": 0,
                    "snapshot_end": 0.0,
                },
            ],
        },
        out_dir=tmp_path,
    )

    content = export_markdown(
        stem,
        out_dir=tmp_path,
        meeting_override={
            "segments": [Segment(0, 5, "Hello", speaker="me")],
            "analysis": None,
            "qa_history": [],
            "title": "",
            "interview": {
                "history": [
                    {
                        "question": "Fresh RAM question",
                        "answer": {"answer": "Fresh suggestion"},
                        "details": "Example detail",
                    },
                ],
            },
        },
    ).read_text(encoding="utf-8")

    assert "## Interview questions and suggestions" in content
    assert "- Q: Fresh RAM question" in content
    assert "Suggestion: Fresh suggestion" in content
    assert "Details: Example detail" in content
    assert "Stale disk question" not in content
    assert "Stale suggestion" not in content
    assert "SECRET-CV-CONTENT" not in content
    assert "be concise" not in content


def test_delete_saved_meeting_removes_markdown_export(tmp_path):
    write_both([Segment(0, 1, "Hello", speaker="me")], "export_delete", out_dir=tmp_path)
    export_markdown("export_delete", out_dir=tmp_path)
    assert (tmp_path / "export_delete.export.md").exists()
    delete_saved_meeting("export_delete", out_dir=tmp_path)
    assert not (tmp_path / "export_delete.export.md").exists()


def test_write_both_returns_paths(tmp_path):
    segs = [Segment(0.0, 1.0, "x", speaker="me")]
    out = write_both(segs, "mtg", out_dir=tmp_path)
    assert out["txt"].exists()
    assert out["json"].exists()
    assert out["txt"].name == "mtg.txt"
    assert out["json"].name == "mtg.json"


def test_delete_wav_after_success(tmp_path):
    wav = tmp_path / "mtg_me.wav"
    wav.write_bytes(b"RIFF...")
    segs = [Segment(0.0, 1.0, "x", speaker="me")]
    write_both(segs, "mtg", out_dir=tmp_path,
               wav_paths={"me": wav}, delete_wav=True)
    assert not wav.exists(), "WAV should be deleted after successful write"


def test_wav_survives_if_out_dir_missing(tmp_path):
    """WAVs aren't deleted if writes fail — they're removed only after both
    write_text and write_json succeed."""
    wav = tmp_path / "mtg_me.wav"
    wav.write_bytes(b"RIFF...")
    # Point output at a path whose parent component is a file -> write fails.
    blocker = tmp_path / "outblock"
    blocker.write_text("x")
    bad_out = blocker / "subdir"  # parent is a file, mkdir fails
    segs = [Segment(0.0, 1.0, "x", speaker="me")]
    with pytest.raises(Exception):
        write_both(segs, "mtg", out_dir=bad_out,
                   wav_paths={"me": wav}, delete_wav=True)
    assert wav.exists(), "WAV must survive a failed write"


def test_write_analysis_creates_markdown_and_json(tmp_path):
    analysis = {
        "summary": "Обсудили релиз.",
        "decisions": [{"text": "Выпустить в пятницу", "timestamp": "00:01:10"}],
        "tasks": [{
            "text": "Подготовить сборку",
            "assignee": "Иван",
            "deadline": "пятница",
            "timestamp": "00:02:00",
        }],
        "questions": [],
        "chapters": [{"title": "Релиз", "start": "00:00:30", "summary": "План"}],
        "model": "example/model:free",
    }

    paths = write_analysis(analysis, "meeting", out_dir=tmp_path)

    assert paths["summary"].name == "meeting.summary.md"
    assert paths["analysis"].name == "meeting.analysis.json"
    markdown = paths["summary"].read_text(encoding="utf-8")
    assert "Обсудили релиз" in markdown
    assert "ответственный: Иван" in markdown
    assert json.loads(paths["analysis"].read_text(encoding="utf-8")) == analysis


def test_write_text_is_atomic_via_tmp_replace(tmp_path, monkeypatch):
    """write_text writes a sibling .tmp then os.replace-s it onto the target.

    The temp file must live in the SAME directory as the target (same-volume
    rename, Windows-safe). Pins the atomic contract for backlog items 1.6/1.7.
    """
    seen_tmp_parents: list[Path] = []
    real_replace = Path.replace

    def spy_replace(self: Path, other: Path) -> Path:
        # Capture the temp file's parent at the moment of the rename.
        seen_tmp_parents.append(self.parent)
        return real_replace(self, other)

    monkeypatch.setattr(Path, "replace", spy_replace)
    path = tmp_path / "deep" / "t.txt"
    write_text([Segment(0.0, 1.0, "привет", speaker="me")], path)

    assert path.read_text(encoding="utf-8").strip().endswith("привет")
    # Temp was a sibling of the final file (same dir → same volume).
    assert seen_tmp_parents == [path.parent]
    # No leftover .tmp after success.
    assert not path.with_name(path.name + ".tmp").exists()


def test_atomic_write_cleans_up_tmp_on_failure(tmp_path, monkeypatch):
    """If the tmp write fails, no .tmp lingers and the original file is intact."""
    path = tmp_path / "t.txt"
    path.write_text("ORIGINAL", encoding="utf-8")

    def boom(self: Path, data: str, **kwargs):  # noqa: ANN001
        raise OSError("disk full")

    monkeypatch.setattr(Path, "write_text", boom)
    with pytest.raises(OSError, match="disk full"):
        write_text([Segment(0.0, 1.0, "x", speaker="me")], path)
    assert path.read_text(encoding="utf-8") == "ORIGINAL"
    assert not path.with_name(path.name + ".tmp").exists()


def test_write_analysis_leaves_no_tmp_on_success(tmp_path):
    write_analysis({"summary": "s"}, "meeting", out_dir=tmp_path)
    assert not (tmp_path / "meeting.summary.md.tmp").exists()
    assert not (tmp_path / "meeting.analysis.json.tmp").exists()


def test_export_markdown_is_atomic_and_matches(tmp_path):
    write_both([Segment(0, 1, "встреча", speaker="me")], "m", out_dir=tmp_path)
    export_path = export_markdown("m", out_dir=tmp_path)
    assert export_path.exists()
    assert (tmp_path / "m.txt").read_text(encoding="utf-8").strip().endswith("встреча")
    assert not (tmp_path / "m.export.md.tmp").exists()


def test_saved_meeting_history_loads_transcript_and_optional_analysis(tmp_path):
    segments = [
        Segment(0, 3, "Обсудили релиз", speaker="me", confidence=0.9),
        Segment(4, 8, "Выпускаем завтра", speaker="them"),
    ]
    analysis = {"summary": "Релиз завтра", "decisions": []}
    write_both(segments, "meeting_2026-07-17_10-00-00", out_dir=tmp_path)
    write_analysis(analysis, "meeting_2026-07-17_10-00-00", out_dir=tmp_path)

    loaded = load_saved_meeting("meeting_2026-07-17_10-00-00", out_dir=tmp_path)
    history = list_saved_meetings(out_dir=tmp_path)

    assert [segment.text for segment in loaded["segments"]] == [
        "Обсудили релиз",
        "Выпускаем завтра",
    ]
    assert loaded["analysis"] == analysis
    assert str(loaded["saved_at"]).startswith("2026-07-17T10:00:00")
    assert loaded["day"] == "2026-07-17"
    assert history == [{
        "stem": "meeting_2026-07-17_10-00-00",
        "saved_at": loaded["saved_at"],
        "day": "2026-07-17",
        "draft": False,
        "segment_count": 2,
        "duration": 8.0,
        "excerpt": "Обсудили релиз",
        "summary_excerpt": "Релиз завтра",
        "has_analysis": True,
        "has_qa": False,
        "has_interview": False,
        "title": "",
        "mode": "",
        "link": "",
        "speakers": ["me", "them"],
        "participants": [],
        # 8 s in 48 buckets: "me" spoke over the first 3 s, "them" from 4 s.
        "print": {"outer": "9" * 18 + "0" * 30, "inner": "0" * 24 + "9" * 24},
        "transcription": loaded["transcription"],
        "analysis_icon": None,
    }]


def test_meeting_print_marks_who_spoke_when():
    from output import MEETING_PRINT_BUCKETS, meeting_print

    segments = [
        Segment(0, 12, "вступление", speaker="me"),
        Segment(12, 12.2, "да", speaker="them"),
        Segment(24, 48, "без роли"),
    ]
    rings = meeting_print(segments, 48.0)
    assert len(rings["outer"]) == len(rings["inner"]) == MEETING_PRINT_BUCKETS
    # One bucket per second: full buckets read 9, untouched ones 0.
    assert rings["outer"] == "9" * 12 + "0" * 12 + "9" * 24
    # A 0.2 s reply still leaves a visible mark in its bucket.
    assert rings["inner"] == "0" * 12 + "2" + "0" * 35


def test_meeting_print_is_empty_without_speech_or_duration():
    from output import meeting_print

    assert meeting_print([], 10.0) == {"outer": "", "inner": ""}
    assert meeting_print([Segment(0, 5, "x", speaker="me")], 0.0) == {"outer": "", "inner": ""}
    # A ring nobody spoke on stays empty; broken timestamps are skipped.
    rings = meeting_print(
        [Segment(0, 5, "x", speaker="me"), Segment(float("nan"), 4, "y", speaker="them")],
        10.0,
    )
    assert rings["inner"] == ""
    assert rings["outer"].startswith("9") and rings["outer"].endswith("0")


def test_history_reads_metadata_once_without_reading_qa(tmp_path, monkeypatch):
    from pathlib import Path

    stem = "meeting_2026-07-17_10-00-00"
    write_both([Segment(0, 3, "Release", speaker="me")], stem, out_dir=tmp_path)
    (tmp_path / f"{stem}.meta.json").write_text(json.dumps({
        "title": " Release plan ",
        "transcription": {"quality": "quick", "model_id": "test-model"},
    }), encoding="utf-8")
    (tmp_path / f"{stem}.qa.json").write_text("not-json", encoding="utf-8")
    reads = []
    original = Path.read_text

    def tracked_read(path, *args, **kwargs):
        reads.append(path.name)
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", tracked_read)
    history = list_saved_meetings(out_dir=tmp_path)

    assert len(history) == 1
    assert history[0]["title"] == "Release plan"
    assert history[0]["has_qa"] is True
    assert history[0]["transcription"]["quality"] == "quick"
    assert history[0]["transcription"]["model_id"] == "test-model"
    assert reads.count(f"{stem}.meta.json") == 1
    assert f"{stem}.qa.json" not in reads


def test_saved_meeting_history_exposes_validated_analysis_icon(tmp_path):
    segments = [Segment(0, 3, "Кофе и разговоры", speaker="me")]
    write_both(segments, "meeting_2026-07-18_09-00-00", out_dir=tmp_path)
    write_analysis(
        {"summary": "Кофе", "decisions": [], "icon": "coffee"},
        "meeting_2026-07-18_09-00-00", out_dir=tmp_path,
    )
    write_analysis(
        {"summary": "Плохой id", "decisions": [], "icon": "rocket"},
        "meeting_2026-07-18_10-00-00", out_dir=tmp_path,
    )
    (tmp_path / "meeting_2026-07-18_10-00-00.json").write_text(
        json.dumps({
            "saved_at": "2026-07-18 10:00:00",
            "segments": [{"start": 0.0, "end": 2.0, "text": "Текст"}],
        }),
        encoding="utf-8",
    )

    icons = {
        item["stem"]: item["analysis_icon"]
        for item in list_saved_meetings(out_dir=tmp_path)
    }

    assert icons["meeting_2026-07-18_09-00-00"] == "coffee"
    assert icons["meeting_2026-07-18_10-00-00"] is None


def test_saved_meeting_history_skips_invalid_transcript(tmp_path):
    (tmp_path / "broken.json").write_text("not-json", encoding="utf-8")
    (tmp_path / "bad_numbers.json").write_text(
        json.dumps([{
            "start": float("nan"), "end": 1, "text": "bad",
            "speaker": "me", "confidence": None,
        }]),
        encoding="utf-8",
    )
    write_json([Segment(0, 1, "Рабочий", speaker="me")], tmp_path / "ok.json")

    history = list_saved_meetings(out_dir=tmp_path)

    assert [item["stem"] for item in history] == ["ok"]


def test_saved_meeting_history_skips_meta_and_qa_sidecars(tmp_path):
    # .meta.json / .qa.json share the transcript stem and must never be
    # mistaken for transcripts (they only produced warnings and slow scans).
    write_json([Segment(0, 1, "Рабочий", speaker="me")], tmp_path / "ok.json")
    (tmp_path / "ok.meta.json").write_text(
        json.dumps({"title": "Заголовок"}), encoding="utf-8"
    )
    write_qa_history(
        [{"question": "q", "answer": {"answer": "a"}}], "ok", out_dir=tmp_path
    )
    (tmp_path / "lonely.meta.json").write_text("{}", encoding="utf-8")
    (tmp_path / "lonely.qa.json").write_text("{}", encoding="utf-8")

    history = list_saved_meetings(out_dir=tmp_path)

    assert [item["stem"] for item in history] == ["ok"]
    assert history[0]["has_qa"] is True


def test_saved_meeting_history_includes_unique_speaker_names(tmp_path):
    segments = [
        Segment(0, 1, "hello", speaker="me", speaker_name="Alice"),
        Segment(1, 2, "hi", speaker="them", speaker_name="Bob"),
        Segment(2, 3, "bye", speaker="me", speaker_name="Alice"),
    ]
    write_both(segments, "named", out_dir=tmp_path)
    history = list_saved_meetings(out_dir=tmp_path)
    assert history[0]["speakers"] == ["Alice", "Bob"]


def test_load_saved_meeting_rejects_path_traversal(tmp_path):
    with pytest.raises(ValueError, match="идентификатор"):
        load_saved_meeting("../outside", out_dir=tmp_path)


# -- Q&A chat sidecar persistence (live-Q&A feature) -------------------------


def test_write_qa_history_roundtrip(tmp_path):
    from output import load_qa_history, write_qa_history

    history = [{
        "question": "Когда релиз?",
        "answer": {
            "answer": "В пятницу", "evidence": [], "not_found": False,
            "provider": "openrouter", "model_name": "model:free", "parts": 1,
        },
        "draft": False,
    }]
    path = write_qa_history(history, "meeting_x", out_dir=tmp_path)
    assert path is not None and path.name == "meeting_x.qa.json"
    assert path.is_file()
    assert load_qa_history("meeting_x", out_dir=tmp_path) == history


def test_write_qa_history_empty_writes_nothing(tmp_path):
    from output import write_qa_history

    assert write_qa_history([], "meeting_x", out_dir=tmp_path) is None
    assert not (tmp_path / "meeting_x.qa.json").exists()


def test_load_qa_history_missing_returns_empty(tmp_path):
    from output import load_qa_history

    assert load_qa_history("meeting_x", out_dir=tmp_path) == []


def test_load_qa_history_corrupt_returns_empty(tmp_path):
    from output import load_qa_history

    (tmp_path / "meeting_x.qa.json").write_text("{not json", encoding="utf-8")
    assert load_qa_history("meeting_x", out_dir=tmp_path) == []


def test_delete_saved_meeting_removes_qa_sidecar(tmp_path):
    from output import delete_saved_meeting, write_qa_history

    (tmp_path / "meeting_x.txt").write_text("t", encoding="utf-8")
    (tmp_path / "meeting_x.json").write_text("[]", encoding="utf-8")
    write_qa_history([{"question": "q", "answer": {"answer": "a"}}],
                     "meeting_x", out_dir=tmp_path)
    deleted = delete_saved_meeting("meeting_x", out_dir=tmp_path)
    assert any(str(p).endswith(".qa.json") for p in deleted)
    assert not (tmp_path / "meeting_x.qa.json").exists()


def test_list_saved_meetings_reports_has_qa(tmp_path):
    from output import list_saved_meetings, write_qa_history

    (tmp_path / "meeting_x.json").write_text("[]", encoding="utf-8")
    (tmp_path / "meeting_y.json").write_text("[]", encoding="utf-8")
    write_qa_history([{"question": "q", "answer": {"answer": "a"}}],
                     "meeting_x", out_dir=tmp_path)
    by_stem = {m["stem"]: m for m in list_saved_meetings(out_dir=tmp_path)}
    assert by_stem["meeting_x"]["has_qa"] is True
    assert by_stem["meeting_y"]["has_qa"] is False


def test_load_saved_meeting_returns_qa_history(tmp_path):
    from output import load_saved_meeting, write_qa_history

    (tmp_path / "meeting_x.json").write_text(
        '[{"start": 0, "end": 1, "speaker": "me", "text": "hi"}]',
        encoding="utf-8",
    )
    write_qa_history([{"question": "q", "answer": {"answer": "a"}}],
                     "meeting_x", out_dir=tmp_path)
    loaded = load_saved_meeting("meeting_x", out_dir=tmp_path)
    assert loaded["qa_history"] == [{"question": "q", "answer": {"answer": "a"}}]


# -- Quick/improved transcript provenance -----------------------------------


def test_transcription_metadata_shares_meta_sidecar_with_title(tmp_path):
    from output import (
        load_transcription_metadata,
        save_meeting_title,
        save_transcription_metadata,
    )

    save_meeting_title("meeting_x", "Weekly", out_dir=tmp_path)
    save_transcription_metadata(
        "meeting_x",
        "quick",
        "chunked",
        "whisper-medium",
        "en",
        out_dir=tmp_path,
        engine="local",
        meeting_glossary=[{"term": "Nemotron", "variants": ["Nemo"]}],
    )

    payload = json.loads(
        (tmp_path / "meeting_x.meta.json").read_text(encoding="utf-8")
    )
    assert payload["title"] == "Weekly"
    assert payload["transcription"] == {
        "engine": "local",
        "quality": "quick",
        "method": "chunked",
        "model_id": "whisper-medium",
        "language": "en",
        "remote_speakers_combined": False,
        "meeting_glossary": [{"term": "Nemotron", "variants": ["Nemo"]}],
    }
    assert load_transcription_metadata("meeting_x", out_dir=tmp_path) == payload[
        "transcription"
    ]


def test_title_update_preserves_transcription_metadata(tmp_path):
    from output import (
        load_transcription_metadata,
        save_meeting_title,
        save_transcription_metadata,
    )

    save_transcription_metadata(
        "meeting_x", "quick", "streaming", "nemotron-q4", "auto",
        remote_speakers_combined=True,
        out_dir=tmp_path,
    )
    save_meeting_title("meeting_x", "Renamed", out_dir=tmp_path)

    assert load_transcription_metadata("meeting_x", out_dir=tmp_path) == {
        "engine": "",
        "quality": "quick",
        "method": "streaming",
        "model_id": "nemotron-q4",
        "language": "auto",
        "remote_speakers_combined": True,
        "meeting_glossary": [],
    }


def test_missing_or_corrupt_transcription_metadata_defaults_to_unknown(tmp_path):
    from output import load_transcription_metadata

    expected = {
        "engine": "",
        "quality": "unknown",
        "method": "",
        "model_id": "",
        "language": "",
        "remote_speakers_combined": False,
        "meeting_glossary": [],
    }
    assert load_transcription_metadata("missing", out_dir=tmp_path) == expected
    (tmp_path / "broken.meta.json").write_text(
        json.dumps({"transcription": {"quality": "mystery"}}),
        encoding="utf-8",
    )
    assert load_transcription_metadata("broken", out_dir=tmp_path) == expected


def test_load_saved_meeting_returns_transcription_metadata(tmp_path):
    from output import save_transcription_metadata

    write_both([Segment(0, 1, "hello", speaker="me")], "meeting_x", out_dir=tmp_path)
    save_transcription_metadata(
        "meeting_x", "quick", "chunked", "whisper-medium", "en",
        out_dir=tmp_path,
    )

    loaded = load_saved_meeting("meeting_x", out_dir=tmp_path)

    assert loaded["transcription"]["quality"] == "quick"


def test_transcription_metadata_rejects_unknown_quality(tmp_path):
    from output import save_transcription_metadata

    with pytest.raises(ValueError, match="quality"):
        save_transcription_metadata(
            "meeting_x", "mystery", "chunked", "model", "en",
            out_dir=tmp_path,
        )


def test_transcription_metadata_accepts_final_quality(tmp_path):
    from output import load_transcription_metadata, save_transcription_metadata

    save_transcription_metadata(
        "meeting_x", "final", "offline",
        "nemotron-3.5-asr-streaming-0.6b-Q8_0", "ru",
        out_dir=tmp_path,
    )
    meta = load_transcription_metadata("meeting_x", out_dir=tmp_path)
    assert meta["quality"] == "final"
    assert meta["method"] == "offline"


def test_legacy_metadata_without_engine_reads_as_empty(tmp_path):
    # A meeting saved before the ``engine`` field existed must still load: the
    # frontend derives the engine from method/model_id instead.
    from output import load_transcription_metadata

    (tmp_path / "legacy.meta.json").write_text(
        json.dumps({
            "transcription": {
                "quality": "improved",
                "method": "final",
                "model_id": "large-v3-turbo",
                "language": "en",
            }
        }),
        encoding="utf-8",
    )

    meta = load_transcription_metadata("legacy", out_dir=tmp_path)
    assert meta["engine"] == ""
    assert meta["method"] == "final"
    assert meta["model_id"] == "large-v3-turbo"


def test_list_saved_meetings_exposes_transcription_provenance(tmp_path):
    from output import list_saved_meetings, save_transcription_metadata

    write_both([Segment(0, 1, "hello", speaker="me")], "meeting_x", out_dir=tmp_path)
    save_transcription_metadata(
        "meeting_x", "final", "offline",
        "nemotron-3.5-asr-streaming-0.6b-Q4_K_M", "auto",
        out_dir=tmp_path,
        engine="nemotron",
    )

    entry = next(
        m for m in list_saved_meetings(out_dir=tmp_path) if m["stem"] == "meeting_x"
    )

    assert entry["transcription"]["engine"] == "nemotron"
    assert entry["transcription"]["model_id"] == (
        "nemotron-3.5-asr-streaming-0.6b-Q4_K_M"
    )
    assert entry["transcription"]["quality"] == "final"


def test_list_saved_meetings_provenance_defaults_for_legacy_meeting(tmp_path):
    # No sidecar at all: the entry still carries a transcription object so the
    # history card can decide "no chip" without a missing-key check.
    from output import list_saved_meetings

    write_both([Segment(0, 1, "hello", speaker="me")], "meeting_x", out_dir=tmp_path)

    entry = next(
        m for m in list_saved_meetings(out_dir=tmp_path) if m["stem"] == "meeting_x"
    )

    assert entry["transcription"]["engine"] == ""
    assert entry["transcription"]["model_id"] == ""


# --- mistimed-segment healing (bug-hunt 2026-09-21, P0) --------------------

# The four real transposed pairs found in meeting_2026-08-05_13-42-19.json.
REAL_MISTIMED_SEGMENTS = [
    (150.7, 146.15, "Obrigado"),
    (1358.18, 1353.44, "Gracias"),
    (2710.35, 2709.36, "Obrigado Obrigado"),
    (3165.7, 3160.85, "Grazie Obrigado"),
]


def test_segment_constructor_swaps_transposed_times():
    # Producer invariant: one construction point, so no engine can emit a
    # segment that would poison a saved meeting.
    for start, end, text in REAL_MISTIMED_SEGMENTS:
        seg = Segment(start=start, end=end, text=text)
        assert seg.start == end
        assert seg.end == start
        assert seg.start <= seg.end


def test_mistimed_meeting_stays_visible_and_heals(tmp_path, monkeypatch, caplog):
    # Consumer fix: the loader heals transposed pairs instead of raising, so
    # the meeting appears in history and opens — with one warning per process
    # (not per scan, which previously produced 1271 log lines for one file).
    import logging

    import output as output_module

    monkeypatch.setattr(output_module, "_MISTIMED_WARNED_STEMS", set())
    stem = "meeting_2026-08-05_13-42-19"
    payload = [{"start": 0.0, "end": 2.0, "speaker": "me", "text": "ok"}]
    payload += [
        {"start": start, "end": end, "speaker": "them", "text": text}
        for start, end, text in REAL_MISTIMED_SEGMENTS
    ]
    (tmp_path / f"{stem}.json").write_text(
        json.dumps(payload), encoding="utf-8"
    )

    with caplog.at_level(logging.WARNING):
        meetings = list_saved_meetings(out_dir=tmp_path)
    assert stem in [m["stem"] for m in meetings]

    loaded = load_saved_meeting(stem, out_dir=tmp_path)
    assert len(loaded["segments"]) == 5
    assert all(seg.end >= seg.start for seg in loaded["segments"])

    mistimed_warnings = [
        r for r in caplog.records if "mistimed" in r.getMessage()
    ]
    assert len(mistimed_warnings) == 1
    assert "4" in mistimed_warnings[0].getMessage()

    # The next scan heals silently — no repeat spam.
    caplog.clear()
    with caplog.at_level(logging.WARNING):
        list_saved_meetings(out_dir=tmp_path)
    assert not [r for r in caplog.records if "mistimed" in r.getMessage()]


def test_actually_malformed_meetings_are_still_skipped(tmp_path, monkeypatch, caplog):
    import logging

    import output as output_module

    monkeypatch.setattr(output_module, "_MISTIMED_WARNED_STEMS", set())
    # Non-numeric timestamps are genuinely corrupt, not healable.
    (tmp_path / "meeting_bad.json").write_text(
        json.dumps([{"start": "x", "end": 2.0, "speaker": "me", "text": "hi"}]),
        encoding="utf-8",
    )

    with caplog.at_level(logging.WARNING):
        meetings = list_saved_meetings(out_dir=tmp_path)

    assert "meeting_bad" not in [m["stem"] for m in meetings]
    assert any(
        "skipping invalid saved meeting" in r.getMessage() for r in caplog.records
    )


def test_mtime_fallback_dates_use_local_time(tmp_path):
    # Regression (bug-hunt 2026-09-21 batch): stems without the date pattern
    # derive saved_at/day from the file mtime. The old code read it in UTC,
    # shifting the history day by the local offset near midnight.
    import os
    from datetime import datetime

    stem = "import_1756012345_me"
    path = tmp_path / f"{stem}.json"
    path.write_text(
        json.dumps([{"start": 0.0, "end": 1.0, "speaker": "me", "text": "hi"}]),
        encoding="utf-8",
    )
    ts = 1760000000
    os.utime(path, (ts, ts))

    loaded = load_saved_meeting(stem, out_dir=tmp_path)

    expected = datetime.fromtimestamp(ts).astimezone()
    assert loaded["saved_at"] == expected.isoformat()
    assert loaded["day"] == expected.strftime("%Y-%m-%d")


def test_list_draft_stems_flags_only_draft_wrappers(tmp_path):
    (tmp_path / "meeting_a.json").write_text(
        json.dumps({"draft": True, "segments": []}), encoding="utf-8"
    )
    (tmp_path / "meeting_b.json").write_text(
        json.dumps([{"start": 0.0, "end": 1.0, "speaker": "me", "text": "hi"}]),
        encoding="utf-8",
    )
    # Corrupt transcript and sidecars must never crash or protect the sweep.
    (tmp_path / "meeting_c.json").write_text("{not json", encoding="utf-8")
    (tmp_path / "meeting_d.meta.json").write_text(
        json.dumps({"transcription": {"draft": True}}), encoding="utf-8"
    )
    (tmp_path / "meeting_e.analysis.json").write_text("{}", encoding="utf-8")

    assert list_draft_stems(out_dir=tmp_path) == {"meeting_a"}


def test_save_transcription_metadata_stamps_schema_mode_and_saved_at(tmp_path):
    import config
    from output import (
        load_recording_mode,
        load_saved_meeting,
        save_transcription_metadata,
    )

    write_both([Segment(0, 1, "hi", speaker="me")], "import_123", out_dir=tmp_path)
    save_transcription_metadata(
        "import_123", "final", "offline", "m", "ru",
        out_dir=tmp_path, engine="nemotron", mode="online", stamp_saved_at=True,
    )

    payload = json.loads(
        (tmp_path / "import_123.meta.json").read_text(encoding="utf-8")
    )
    assert payload["schema_version"] == 2
    assert payload["app_version"] == config.APP_VERSION
    assert payload["mode"] == "online"
    assert payload["saved_at"]
    assert load_recording_mode("import_123", out_dir=tmp_path) == "online"
    loaded = load_saved_meeting("import_123", out_dir=tmp_path)
    assert loaded["mode"] == "online"
    # The persisted instant wins over the mtime fallback for import stems.
    assert loaded["saved_at"] == payload["saved_at"]


def test_saved_at_is_stable_across_resaves_for_import_stems(tmp_path):
    import os

    from output import save_transcription_metadata

    write_both([Segment(0, 1, "hi", speaker="me")], "import_9", out_dir=tmp_path)
    save_transcription_metadata(
        "import_9", "improved", "", "", "", out_dir=tmp_path, stamp_saved_at=True
    )
    first = load_saved_meeting("import_9", out_dir=tmp_path)["saved_at"]

    # A later rewrite moves the mtime far into the future; the persisted
    # date (and the history day) must not follow it.
    write_both([Segment(0, 1, "changed", speaker="me")], "import_9", out_dir=tmp_path)
    os.utime(tmp_path / "import_9.json", (2000000000, 2000000000))
    save_transcription_metadata("import_9", "improved", "", "", "", out_dir=tmp_path)

    assert load_saved_meeting("import_9", out_dir=tmp_path)["saved_at"] == first


def test_unknown_quality_round_trips(tmp_path):
    from output import load_transcription_metadata, save_transcription_metadata

    save_transcription_metadata("m_u", "unknown", "", "", "", out_dir=tmp_path)
    assert (
        load_transcription_metadata("m_u", out_dir=tmp_path)["quality"] == "unknown"
    )


def test_draft_flag_reaches_history_rows(tmp_path):
    write_both(
        [Segment(0, 1, "draft text", speaker="me")],
        "meeting_d",
        out_dir=tmp_path,
        draft=True,
    )

    rows = {row["stem"]: row for row in list_saved_meetings(out_dir=tmp_path)}

    assert rows["meeting_d"]["draft"] is True


def test_stamp_recording_metadata_writes_mode_without_provenance(tmp_path):
    from output import (
        load_recording_mode,
        load_transcription_metadata,
        stamp_recording_metadata,
    )

    write_both(
        [Segment(0, 1, "x", speaker="me")], "meeting_s", out_dir=tmp_path, draft=True
    )
    stamp_recording_metadata("meeting_s", out_dir=tmp_path, mode="call")

    assert load_recording_mode("meeting_s", out_dir=tmp_path) == "call"
    # A draft stamp never invents provenance.
    assert (
        load_transcription_metadata("meeting_s", out_dir=tmp_path)["quality"]
        == "unknown"
    )
    payload = json.loads(
        (tmp_path / "meeting_s.meta.json").read_text(encoding="utf-8")
    )
    assert payload["schema_version"] == 2
    assert payload["saved_at"]


def test_history_row_carries_summary_sentence_and_participants(tmp_path):
    stem = "meeting_2026-07-18_09-00-00"
    write_both([
        Segment(0, 2, "Привет", speaker="me"),
        Segment(2, 5, "Начнём", speaker="them", speaker_name="Анна"),
        Segment(5, 7, "Да", speaker="them", speaker_name="Анна"),
        Segment(7, 9, "Добавлю", speaker="SPEAKER_01", speaker_name="Сергей"),
    ], stem, out_dir=tmp_path)
    write_analysis({
        "summary": "Релиз в четверг.  Фикс авторизации в ревью. Поддержка предупреждена.",
        "decisions": [],
    }, stem, out_dir=tmp_path)
    (tmp_path / f"{stem}.interview.json").write_text("{}", encoding="utf-8")

    [row] = list_saved_meetings(out_dir=tmp_path)

    assert row["summary_excerpt"] == "Релиз в четверг."
    assert row["participants"] == ["Анна", "Сергей"]
    assert row["has_interview"] is True


def test_history_summary_excerpt_is_empty_without_a_summary(tmp_path):
    write_both([Segment(0, 1, "Тест", speaker="me")], "m", out_dir=tmp_path)

    [row] = list_saved_meetings(out_dir=tmp_path)

    assert row["summary_excerpt"] == ""
    assert row["has_interview"] is False


def test_search_saved_meetings_finds_text_inside_transcripts(tmp_path):
    from output import search_saved_meetings

    write_both([
        Segment(0, 2, "Обсудили релиз", speaker="me"),
        Segment(724, 730, "Там же была проблема с Авторизацией в мобильном клиенте", speaker="them"),
        Segment(731, 735, "авторизация починена", speaker="me"),
    ], "meeting_a", out_dir=tmp_path)
    write_both([Segment(0, 2, "Ничего общего", speaker="me")], "meeting_b", out_dir=tmp_path)

    results = search_saved_meetings("авторизац", out_dir=tmp_path)

    assert [result["stem"] for result in results] == ["meeting_a"]
    hit = results[0]
    assert hit["count"] == 2
    assert hit["start"] == 724
    snippet = hit["snippet"]
    match = snippet[hit["match_start"]: hit["match_start"] + hit["match_length"]]
    assert match.casefold() == "авторизац"


def test_search_saved_meetings_ignores_short_queries_and_sidecars(tmp_path):
    from output import search_saved_meetings

    write_both([Segment(0, 2, "a b c", speaker="me")], "m", out_dir=tmp_path)
    write_analysis({"summary": "a b c", "decisions": []}, "m", out_dir=tmp_path)

    assert search_saved_meetings("a", out_dir=tmp_path) == []
    assert search_saved_meetings("  ", out_dir=tmp_path) == []
    assert [r["stem"] for r in search_saved_meetings("b c", out_dir=tmp_path)] == ["m"]


def test_search_meetings_bridge_reads_only_the_isolated_history(isolated_output_dir):
    from gui.web_api import WebApi

    write_both([Segment(0, 2, "Обсудили дашборд", speaker="me")], "meeting_x", out_dir=isolated_output_dir)
    api = WebApi.__new__(WebApi)

    reply = api.search_meetings("дашборд")

    assert reply["ok"] is True
    assert [hit["stem"] for hit in reply["results"]] == ["meeting_x"]


def test_history_participants_skip_unnamed_diarization_voices(tmp_path):
    write_both([
        Segment(0, 2, "Привет", speaker="SPEAKER_00", speaker_id="speaker_1"),
        Segment(2, 4, "Здравствуйте", speaker="SPEAKER_01", speaker_id="speaker_2", speaker_name="Полина"),
        Segment(4, 6, "Добрый день", speaker="SPEAKER_02", speaker_id="speaker_3"),
    ], "room_meeting", out_dir=tmp_path)

    [row] = list_saved_meetings(out_dir=tmp_path)

    assert row["participants"] == ["Полина"]
    assert "Speaker 1" in row["speakers"], "the full speaker list still keeps every voice"


# ------------------------------------------------ files somebody else has open
def test_a_save_outwaits_a_short_look_into_the_file(tmp_path):
    """Windows refuses to replace a file while anything reads it."""
    stem = "meeting_2026-12-23_10-30-00"
    output.save_meeting_title(stem, "Старое", out_dir=tmp_path)
    looking, looked = threading.Event(), threading.Event()

    def reader():
        with open(tmp_path / f"{stem}.meta.json", encoding="utf-8"):
            looking.set()
            looked.wait(0.08)

    thread = threading.Thread(target=reader)
    thread.start()
    assert looking.wait(5)
    output.save_meeting_title(stem, "Новое", out_dir=tmp_path)
    thread.join(5)

    assert output.load_meeting_title(stem, out_dir=tmp_path) == "Новое"
    assert not list(tmp_path.glob("*.tmp"))


def test_a_file_that_stays_open_keeps_its_content(tmp_path, monkeypatch):
    import storage

    monkeypatch.setattr(storage, "_PATIENCE", (0.001, 0.001))
    asked = []

    def refused(self, target):
        asked.append(target)
        raise PermissionError(13, "in use")

    path = tmp_path / "a.json"
    path.write_text("old", encoding="utf-8")
    monkeypatch.setattr(type(path), "replace", refused)
    with pytest.raises(PermissionError):
        output._atomic_write_text(path, "new")

    assert len(asked) == 3
    assert path.read_text(encoding="utf-8") == "old" and not list(tmp_path.glob("*.tmp"))


def test_reading_the_sidecar_waits_for_a_writer(tmp_path):
    """Caught in the middle of a replacement, a meeting looked like a new one."""
    stem = "meeting_2026-12-23_10-30-00"
    path = output.save_meeting_title(stem, "Название", out_dir=tmp_path)
    content, gone, seen = path.read_bytes(), threading.Event(), []

    def writer():
        with output._METADATA_LOCK:
            path.unlink()
            gone.set()
            time.sleep(0.05)
            path.write_bytes(content)

    thread = threading.Thread(target=writer)
    thread.start()
    assert gone.wait(5)
    seen.append(output.load_meeting_title(stem, out_dir=tmp_path))
    thread.join(5)

    assert seen == ["Название"]

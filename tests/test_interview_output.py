"""Tests for the interview sidecar in output.py (INT-006)."""
from __future__ import annotations

import json

import pytest

from output import (
    delete_saved_meeting,
    export_markdown,
    list_saved_meetings,
    load_interview_session,
    write_both,
    write_interview_session,
)
from transcribe.types import Segment


def _session(n=1):
    return {
        "profile": {"cv_text": "", "position": "Dev", "instructions": "", "language": "auto"},
        "segments": [
            {"start": 0.0, "end": 1.0, "speaker": "them", "speaker_name": None,
             "speaker_id": None, "text": "How?", "confidence": None, "language": None}
        ],
        "history": [
            {"question": f"Q{i}", "answer": f"A{i}", "details": f"D{i}",
             "model": "m", "usage": None, "created_at": "t",
             "segments_count": 1, "snapshot_end": 1.0}
            for i in range(n)
        ],
    }


def test_roundtrip_atomic_no_tmp_left(tmp_path):
    path = write_interview_session("meeting_x", _session(2), out_dir=tmp_path)
    assert path.name == "meeting_x.interview.json"
    assert not path.with_name(path.name + ".tmp").exists()
    loaded = load_interview_session("meeting_x", out_dir=tmp_path)
    assert loaded is not None
    assert loaded["version"] == 1
    assert loaded["profile"]["position"] == "Dev"
    assert len(loaded["history"]) == 2
    assert loaded["history"][0]["segments_count"] == 1


def test_missing_returns_none(tmp_path):
    assert load_interview_session("absent", out_dir=tmp_path) is None


def test_malformed_raises_and_never_a_transcript(tmp_path):
    (tmp_path / "bad.interview.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(ValueError, match="интервью"):
        load_interview_session("bad", out_dir=tmp_path)
    # A lone malformed sidecar never appears as a meeting.
    history = list_saved_meetings(out_dir=tmp_path)
    assert [m["stem"] for m in history] == []
    # Wrong version / shape also raise clearly.
    (tmp_path / "v2.interview.json").write_text(
        json.dumps({"version": 2, "profile": {}, "segments": [], "history": []}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="верси"):
        load_interview_session("v2", out_dir=tmp_path)


def test_scan_excludes_sidecar(tmp_path):
    write_both([Segment(0, 1, "hi", speaker="me")], "meeting_x", out_dir=tmp_path)
    write_interview_session("meeting_x", _session(), out_dir=tmp_path)
    stems = [m["stem"] for m in list_saved_meetings(out_dir=tmp_path)]
    assert stems == ["meeting_x"]


def test_delete_removes_sidecar(tmp_path):
    (tmp_path / "meeting_x.txt").write_text("t", encoding="utf-8")
    (tmp_path / "meeting_x.json").write_text("[]", encoding="utf-8")
    write_interview_session("meeting_x", _session(), out_dir=tmp_path)
    deleted = delete_saved_meeting("meeting_x", out_dir=tmp_path)
    assert any(str(p).endswith(".interview.json") for p in deleted)
    assert not (tmp_path / "meeting_x.interview.json").exists()


def test_export_includes_suggestions_without_cv(tmp_path):
    write_both(
        [Segment(0, 1, "hello", speaker="me"), Segment(1, 2, "How?", speaker="them")],
        "meeting_x",
        out_dir=tmp_path,
    )
    session = _session()
    session["profile"] = {"cv_text": "SECRET-CV", "position": "Dev",
                          "instructions": "do X", "language": "auto"}
    write_interview_session("meeting_x", session, out_dir=tmp_path)
    path = export_markdown("meeting_x", out_dir=tmp_path)
    text = path.read_text(encoding="utf-8")
    assert "Q0" in text and "A0" in text
    assert "SECRET-CV" not in text
    assert "do X" not in text


def test_export_tolerates_malformed_nested_answers(tmp_path):
    write_both(
        [Segment(0, 1, "hello", speaker="me"), Segment(1, 2, "How?", speaker="them")],
        "meeting_x",
        out_dir=tmp_path,
    )
    session = _session()
    session["history"] = [
        {"question": "Q-valid", "answer": "A-valid", "details": "D0",
         "model": "m", "usage": None, "created_at": "t",
         "segments_count": 1, "snapshot_end": 1.0},
        {"question": "Q-null", "answer": {"answer": None, "details": "d"},
         "details": "", "model": "m", "usage": None, "created_at": "t",
         "segments_count": 1, "snapshot_end": 1.0},
        {"question": "Q-missing", "answer": {"details": "only"},
         "details": "", "model": "m", "usage": None, "created_at": "t",
         "segments_count": 1, "snapshot_end": 1.0},
        {"question": "Q-none", "answer": None,
         "details": "extra", "model": "m", "usage": None, "created_at": "t",
         "segments_count": 1, "snapshot_end": 1.0},
    ]
    write_interview_session("meeting_x", session, out_dir=tmp_path)
    path = export_markdown("meeting_x", out_dir=tmp_path)
    text = path.read_text(encoding="utf-8")
    assert "Q-valid" in text and "A-valid" in text
    assert "Q-null" in text and "Q-missing" in text and "Q-none" in text
    assert "Suggestion: None" not in text
    assert "\nNone" not in text
    assert "extra" in text


def test_rejects_bad_shape(tmp_path):
    with pytest.raises(ValueError):
        write_interview_session("m", {"profile": {}}, out_dir=tmp_path)
    with pytest.raises(ValueError, match="идентификатор"):
        write_interview_session("../outside", _session(), out_dir=tmp_path)


def test_accepts_segment_objects(tmp_path):
    session = _session()
    session["segments"] = [Segment(0, 1, "How?", speaker="them")]
    path = write_interview_session("meeting_s", session, out_dir=tmp_path)
    assert path.is_file()
    assert load_interview_session("meeting_s", out_dir=tmp_path) is not None


def test_kb_files_roundtrip_preserves_relative_paths(tmp_path):
    session = _session()
    relative = ["cv.md", "project\\notes.md", "Знания\\вопросы.md"]
    session["history"][0]["kb_files"] = relative
    write_interview_session("meeting_kb", session, out_dir=tmp_path)
    loaded = load_interview_session("meeting_kb", out_dir=tmp_path)
    assert loaded is not None
    assert loaded["version"] == 1
    assert loaded["history"][0]["kb_files"] == relative
    raw = json.loads(
        (tmp_path / "meeting_kb.interview.json").read_text(encoding="utf-8")
    )
    assert raw["history"][0]["kb_files"] == relative


def test_kb_files_absent_from_old_entries_stays_absent(tmp_path):
    session = _session()
    write_interview_session("meeting_old", session, out_dir=tmp_path)
    raw = json.loads(
        (tmp_path / "meeting_old.interview.json").read_text(encoding="utf-8")
    )
    assert "kb_files" not in raw["history"][0]
    loaded = load_interview_session("meeting_old", out_dir=tmp_path)
    assert loaded is not None
    assert "kb_files" not in loaded["history"][0]


def test_kb_files_list_keeps_only_nonempty_strings_in_order(tmp_path):
    session = _session()
    session["history"][0]["kb_files"] = [
        "cv.md", "", 7, None, {"path": "x.md"}, "project\\notes.md", "  ",
    ]
    write_interview_session("meeting_filter", session, out_dir=tmp_path)
    loaded = load_interview_session("meeting_filter", out_dir=tmp_path)
    assert loaded is not None
    assert loaded["history"][0]["kb_files"] == ["cv.md", "project\\notes.md", "  "]


@pytest.mark.parametrize("value", [None, "cv.md", {"path": "cv.md"}, 5, True])
def test_kb_files_invalid_non_list_types_are_dropped(tmp_path, value):
    session = _session()
    session["history"][0]["kb_files"] = value
    write_interview_session("meeting_bad_kb", session, out_dir=tmp_path)
    raw = json.loads(
        (tmp_path / "meeting_bad_kb.interview.json").read_text(encoding="utf-8")
    )
    assert "kb_files" not in raw["history"][0]
    loaded = load_interview_session("meeting_bad_kb", out_dir=tmp_path)
    assert loaded is not None
    assert "kb_files" not in loaded["history"][0]


def test_kb_files_empty_list_is_kept(tmp_path):
    session = _session()
    session["history"][0]["kb_files"] = []
    write_interview_session("meeting_empty_kb", session, out_dir=tmp_path)
    raw = json.loads(
        (tmp_path / "meeting_empty_kb.interview.json").read_text(encoding="utf-8")
    )
    assert raw["history"][0]["kb_files"] == []
    loaded = load_interview_session("meeting_empty_kb", out_dir=tmp_path)
    assert loaded is not None
    assert loaded["history"][0]["kb_files"] == []


def test_kb_files_are_not_exported_to_markdown(tmp_path):
    write_both(
        [Segment(0, 1, "hello", speaker="me"), Segment(1, 2, "How?", speaker="them")],
        "meeting_export_kb",
        out_dir=tmp_path,
    )
    session = _session()
    session["history"][0]["kb_files"] = ["SECRET-KB-FILE.md"]
    write_interview_session("meeting_export_kb", session, out_dir=tmp_path)
    text = export_markdown("meeting_export_kb", out_dir=tmp_path).read_text(
        encoding="utf-8"
    )
    assert "Q0" in text and "A0" in text
    assert "SECRET-KB-FILE.md" not in text
    assert "kb_files" not in text

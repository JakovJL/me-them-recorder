"""Tests for output.py (plan item 21).

Covers the fixed JSON schema (item 17), the text formatting, and the WAV
cleanup behavior (item 18) — including that WAVs survive a failed write.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from output import _hhmmss, write_analysis, write_both, write_json, write_text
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
    assert "[00:00:03] me   : Привет" in text
    assert "[00:00:07] them : Ответ" in text
    assert "[00:00:10] unknown: тишина" in text


def test_write_json_schema(tmp_path):
    """Item 17: fixed schema [{start,end,speaker,text,confidence}]."""
    segs = [
        Segment(3.0, 5.4, "x", speaker="me", confidence=0.9),
        Segment(7.0, 9.0, "y", speaker="them", confidence=None),
    ]
    path = tmp_path / "t.json"
    write_json(segs, path)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(data, list)
    assert len(data) == 2
    # Verify keys and types of the schema.
    keys = set(data[0].keys())
    assert keys == {"start", "end", "speaker", "text", "confidence"}
    assert data[0]["confidence"] == 0.9
    assert data[1]["confidence"] is None
    assert data[1]["speaker"] == "them"


def test_write_json_speaker_unknown_when_none(tmp_path):
    segs = [Segment(0.0, 1.0, "x", speaker=None)]
    path = tmp_path / "t.json"
    write_json(segs, path)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data[0]["speaker"] == "unknown"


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

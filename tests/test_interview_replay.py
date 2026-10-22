"""``tools/interview_replay.py`` dry run: rebuild the focus of saved requests."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import output

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import interview_replay  # noqa: E402


def _seg(start, end, text, speaker):
    return {"start": start, "end": end, "speaker": speaker, "speaker_name": None,
            "speaker_id": None, "text": text, "confidence": None, "language": None}


def test_dry_run_rebuilds_the_gray_fragment_as_a_related_tail(isolated_output_dir, capsys):
    output.write_interview_session("rehearsal", {
        "profile": {"cv_text": "", "position": "QA", "instructions": "", "language": "auto"},
        "segments": [
            _seg(0, 2, "Have you built a test framework from", "them"),
            _seg(4, 9, "We extended an existing core with our own runners.", "me"),
        ],
        "history": [{
            "question": "scratch?", "answer": "Yes.", "details": "", "model": "m",
            "created_at": 1.0, "segments_count": 1, "snapshot_end": 2.0,
            "tier": "quick", "request_id": 5,
        }],
    }, out_dir=isolated_output_dir)

    assert interview_replay.main(["rehearsal", "--out-dir", str(isolated_output_dir), "--json"]) == 0
    case = json.loads(capsys.readouterr().out.strip())
    assert case["captured_question"] == "scratch?"
    assert case["focus"] == {
        "interviewer": "Have you built a test framework from",
        "tail": "scratch?",
        "related": True,
        "hint": "Have you built a test framework from scratch?",
    }
    assert "replay" not in case, "the dry run never calls a provider"

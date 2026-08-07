"""Tests for diarize.merge and diarize.assign (plan item 21).

No models needed — these cover the interval-intersection fusion and the
me/them heuristic, which are pure functions over Segment/SpeakerTurn.
"""
from __future__ import annotations

import sys
from types import SimpleNamespace

import numpy as np

import diarize.pyannote_diar as pyannote_diar
from diarize.assign import (
    apply_mapping,
    assign_me_them,
    assign_speaker_ids,
    first_speaker,
)
from diarize.merge import SpeakerTurn, assign_dominant_speaker, merge
from transcribe.types import Segment


def test_dominant_speaker_by_overlap():
    seg = Segment(start=0.0, end=2.0, text="x")
    turns = [
        SpeakerTurn(0.0, 1.5, "A"),   # 1.5s overlap
        SpeakerTurn(1.5, 2.0, "B"),   # 0.5s overlap
    ]
    assert assign_dominant_speaker(seg, turns) == "A"


def test_tiebreak_earliest_start():
    seg = Segment(start=0.0, end=1.0, text="x")
    turns = [
        SpeakerTurn(0.5, 1.0, "B"),   # 0.5s, starts later
        SpeakerTurn(0.0, 0.5, "A"),   # 0.5s, starts earlier
    ]
    # Equal overlap -> earlier start wins.
    assert assign_dominant_speaker(seg, turns) == "A"


def test_no_overlap_returns_unknown():
    seg = Segment(start=10.0, end=11.0, text="x")
    turns = [SpeakerTurn(0.0, 1.0, "A")]
    assert assign_dominant_speaker(seg, turns) == "unknown"


def test_below_min_overlap_returns_unknown():
    seg = Segment(start=0.0, end=0.01, text="x")
    turns = [SpeakerTurn(0.0, 0.01, "A")]  # 0.01s < default 0.05
    assert assign_dominant_speaker(seg, turns) == "unknown"


def test_merge_attaches_speakers_in_place():
    segs = [
        Segment(0.0, 1.0, "один"),
        Segment(1.0, 2.0, "два"),
        Segment(5.0, 6.0, "три (пауза)"),
    ]
    turns = [
        SpeakerTurn(0.0, 1.0, "A"),
        SpeakerTurn(1.0, 2.0, "B"),
    ]
    merge(segs, turns)
    assert segs[0].speaker == "A"
    assert segs[1].speaker == "B"
    assert segs[2].speaker == "unknown"


def test_first_speaker_is_earliest_labeled():
    segs = [
        Segment(5.0, 6.0, "b", speaker="B"),
        Segment(0.0, 1.0, "a", speaker="A"),
        Segment(2.0, 3.0, "x", speaker="unknown"),
    ]
    assert first_speaker(segs) == "A"


def test_first_speaker_none_when_no_labels():
    segs = [Segment(0.0, 1.0, "a", speaker="unknown")]
    assert first_speaker(segs) is None


def test_assign_me_them_first_is_me():
    segs = [
        Segment(0.0, 1.0, "я начал", speaker="A"),
        Segment(1.0, 2.0, "ответ", speaker="B"),
        Segment(2.0, 3.0, "снова я", speaker="A"),
        Segment(3.0, 4.0, "третий", speaker="C"),
        Segment(4.0, 5.0, "тишина", speaker="unknown"),
    ]
    assign_speaker_ids(segs)
    assign_me_them(segs)
    assert segs[0].speaker == "me"
    assert segs[1].speaker == "them"
    assert segs[2].speaker == "me"
    assert segs[3].speaker == "them"
    assert segs[4].speaker == "unknown"  # unchanged
    assert [segment.speaker_id for segment in segs] == [
        "speaker_1",
        "speaker_2",
        "speaker_1",
        "speaker_3",
        None,
    ]


def test_apply_mapping_user_override():
    segs = [
        Segment(0.0, 1.0, "a", speaker="SPEAKER_00"),
        Segment(1.0, 2.0, "b", speaker="SPEAKER_01"),
        Segment(2.0, 3.0, "c", speaker="unknown"),
    ]
    # User flips the default: SPEAKER_00 was me, but they want it to be them.
    apply_mapping(segs, {"SPEAKER_00": "them", "SPEAKER_01": "me"})
    assert segs[0].speaker == "them"
    assert segs[1].speaker == "me"
    assert segs[2].speaker == "unknown"  # not in mapping, untouched


def test_assign_no_labels_is_noop():
    segs = [Segment(0.0, 1.0, "a", speaker=None)]
    assign_me_them(segs)
    assert segs[0].speaker is None


def test_assign_speaker_ids_unlabeled_stream_is_speaker_1():
    segs = [
        Segment(0.0, 1.0, "a", speaker=None),
        Segment(1.0, 2.0, "b", speaker=None),
    ]
    assign_speaker_ids(segs)
    assert [segment.speaker_id for segment in segs] == ["speaker_1", "speaker_1"]


def test_assign_speaker_ids_unknown_stays_unattributed():
    segs = [
        Segment(0.0, 1.0, "a", speaker="unknown"),
        Segment(1.0, 2.0, "b", speaker="unknown"),
    ]
    assign_speaker_ids(segs)
    assert [segment.speaker_id for segment in segs] == [None, None]


def test_assign_speaker_ids_online_me_role_not_numbered():
    # Online mode: the mic channel keeps its "me" role while the diarized
    # system channel is numbered by first appearance.
    segs = [
        Segment(0.0, 1.0, "я", speaker="me"),
        Segment(1.0, 2.0, "remote a", speaker="SPEAKER_00"),
        Segment(2.0, 3.0, "remote b", speaker="SPEAKER_01"),
        Segment(3.0, 4.0, "я снова", speaker="me"),
        Segment(4.0, 5.0, "remote a again", speaker="SPEAKER_00"),
    ]
    assign_speaker_ids(segs)
    assert [segment.speaker_id for segment in segs] == [
        None,
        "speaker_1",
        "speaker_2",
        None,
        "speaker_1",
    ]


def test_pyannote_receives_in_process_decoded_waveform(monkeypatch, tmp_path):
    captured = {}

    class FakeTensor:
        def __init__(self, samples):
            self.samples = samples

        def unsqueeze(self, axis):
            assert axis == 0
            return self

    class FakeAnnotation:
        def itertracks(self, yield_label=False):
            assert yield_label is True
            yield SimpleNamespace(start=0.0, end=1.0), None, "SPEAKER_00"

    def pipeline(audio, **kwargs):
        captured.update(audio=audio, kwargs=kwargs)
        return FakeAnnotation()

    monkeypatch.setattr(
        pyannote_diar,
        "load_pipeline",
        lambda: SimpleNamespace(pipeline=pipeline),
    )
    monkeypatch.setattr(
        "audio.io.load_audio_mono",
        lambda path, normalize: np.zeros(16000, dtype=np.float32),
    )
    monkeypatch.setitem(
        sys.modules,
        "torch",
        SimpleNamespace(from_numpy=lambda samples: FakeTensor(samples)),
    )

    turns = pyannote_diar.diarize(
        tmp_path / "meeting.opus", min_speakers=1, max_speakers=2,
    )

    assert captured["audio"]["sample_rate"] == 16000
    assert len(captured["audio"]["waveform"].samples) == 16000
    assert captured["kwargs"] == {"min_speakers": 1, "max_speakers": 2}
    assert turns == [SpeakerTurn(0.0, 1.0, "SPEAKER_00")]


def test_interleaved_tiebreak_picks_earliest_speaker():
    """Interleaved A,B,A,B with equal total overlap: A spoke first -> A wins.

    Regression test: the per-turn accumulator previously ranked by each
    speaker's LAST contributing turn start, so B (whose last turn at 1s was
    earlier than A's at 6s) won despite A speaking first.
    """
    seg = Segment(start=0.0, end=10.0, text="x")
    turns = [
        SpeakerTurn(0.0, 5.0, "A"),    # 5s total
        SpeakerTurn(5.0, 10.0, "B"),   # 5s total
    ]
    assert assign_dominant_speaker(seg, turns) == "A"


def test_dominant_uses_total_not_single_turn():
    seg = Segment(start=0.0, end=10.0, text="x")
    turns = [
        SpeakerTurn(0.0, 1.0, "A"),    # 1s
        SpeakerTurn(1.0, 4.0, "A"),    # 3s -> total 4s
        SpeakerTurn(4.0, 7.0, "B"),    # 3s (single longest turn)
    ]
    # A has more TOTAL overlap (4s) even though B's single turn is longest.
    assert assign_dominant_speaker(seg, turns) == "A"

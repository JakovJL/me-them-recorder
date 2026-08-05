from __future__ import annotations

import queue

from diarize.assign import apply_display_names
from transcribe.types import Segment


def _seg(speaker):
    return Segment(start=0.0, end=1.0, text="x", speaker=speaker)


def test_speaker_name_defaults_to_none():
    assert Segment(start=0, end=1, text="x").speaker_name is None


def test_apply_display_names_uses_custom_names():
    segs = [_seg("me"), _seg("them"), _seg("unknown")]
    apply_display_names(segs, "Alice", "Bob")
    assert segs[0].speaker_name == "Alice"
    assert segs[1].speaker_name == "Bob"
    assert segs[2].speaker_name is None


def test_apply_display_names_falls_back_to_role():
    segs = [_seg("me"), _seg("them")]
    apply_display_names(segs, "", "")
    assert segs[0].speaker_name == "me"
    assert segs[1].speaker_name == "them"


def test_apply_display_names_returns_same_list():
    segs = [_seg("me")]
    assert apply_display_names(segs, "A", "B") is segs


def test_save_outputs_preserves_loaded_speaker_name(monkeypatch, tmp_path):
    from gui.web_api import WebApi
    from settings import Settings

    loaded = Segment(0, 1, "x", speaker="them", speaker_name="Carol")
    calls = []

    def fake_write_both(segments, stem, wav_paths, delete_wav):
        calls.append((segments, stem, wav_paths, delete_wav))
        return {"txt": tmp_path / "meeting.txt", "json": tmp_path / "meeting.json"}

    monkeypatch.setattr("output.write_both", fake_write_both)
    api = WebApi.__new__(WebApi)
    api.session = None
    api._transcribing = False
    api._last_transcript_is_draft = False
    api.settings = Settings(me_name="Alice")
    api._them_name = "Other meeting"
    api._last_segments = [loaded]
    api._last_stem = "meeting"
    api._last_wavs = {}
    api._events = queue.Queue()
    api._meeting_history = lambda: []

    result = api.save_outputs(delete_wav=False)

    assert result["ok"] is True
    assert calls[0][0][0].speaker_name == "Carol"


from settings import Settings, load


def test_me_name_default_empty(tmp_path):
    assert Settings().me_name == ""


def test_me_name_load_trims_and_defaults(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text('{"me_name": "  Alice  "}', encoding="utf-8")
    assert load(path).me_name == "Alice"

    path.write_text('{"me_name": 123}', encoding="utf-8")
    assert load(path).me_name == ""


import json

from output import _segments_from_payload, write_json, write_text


def test_write_json_includes_speaker_name(tmp_path):
    segs = [_seg("me"), _seg("them")]
    apply_display_names(segs, "Alice", "Bob")
    path = tmp_path / "m.json"
    write_json(segs, path)
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload[0]["speaker"] == "me"
    assert payload[0]["speaker_name"] == "Alice"
    assert payload[1]["speaker_name"] == "Bob"


def test_write_text_uses_display_name(tmp_path):
    segs = [_seg("me"), _seg("them")]
    apply_display_names(segs, "Alice", "Bob")
    path = tmp_path / "m.txt"
    write_text(segs, path)
    text = path.read_text(encoding="utf-8")
    assert "Alice:" in text
    assert "Bob:" in text
    assert "me:" not in text


def test_round_trip_speaker_name(tmp_path):
    segs = [_seg("me")]
    apply_display_names(segs, "Alice", "Bob")
    path = tmp_path / "m.json"
    write_json(segs, path)
    loaded = _segments_from_payload(json.loads(path.read_text(encoding="utf-8")))
    assert loaded[0].speaker == "me"
    assert loaded[0].speaker_name == "Alice"


def test_round_trip_missing_speaker_name_is_none():
    loaded = _segments_from_payload(
        [{"start": 0, "end": 1, "speaker": "me", "text": "x", "confidence": None}]
    )
    assert loaded[0].speaker_name is None

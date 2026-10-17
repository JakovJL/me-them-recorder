from __future__ import annotations

import queue
import threading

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
    api._transcribe_state_lock = threading.Lock()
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
    segs[0].speaker_id = "speaker_1"
    apply_display_names(segs, "Alice", "Bob")
    path = tmp_path / "m.json"
    write_json(segs, path)
    loaded = _segments_from_payload(json.loads(path.read_text(encoding="utf-8")))
    assert loaded[0].speaker == "me"
    assert loaded[0].speaker_name == "Alice"
    assert loaded[0].speaker_id == "speaker_1"


def test_round_trip_missing_speaker_name_is_none():
    loaded = _segments_from_payload(
        [{"start": 0, "end": 1, "speaker": "me", "text": "x", "confidence": None}]
    )
    assert loaded[0].speaker_name is None


def test_set_speaker_names_updates_current_and_saved_transcript(monkeypatch, tmp_path):
    import config
    from gui.web_api import WebApi
    from output import load_saved_meeting, write_both

    monkeypatch.setattr(config, "OUTPUT_DIR", tmp_path)
    segments = [_seg("me"), _seg("them"), _seg("them")]
    for segment, speaker_id in zip(
        segments,
        ("speaker_1", "speaker_2", "speaker_3"),
    ):
        segment.speaker_id = speaker_id
    write_both(segments, "meeting", out_dir=tmp_path)

    api = WebApi.__new__(WebApi)
    api.settings = Settings(me_name="Default owner")
    api.session = None
    api._saving_recording = False
    api._transcribing = False
    api._analyzing = False
    api._asking_question = False
    api._last_transcript_is_draft = False
    api._last_segments = segments
    api._last_stem = "meeting"
    api._meeting_speaker_names = {}
    api._transcribe_state_lock = threading.Lock()
    api._output_lock = threading.Lock()
    api._content_gen = 0
    api._events = queue.Queue()
    api._meeting_history = lambda: []

    result = api.set_speaker_names({
        "speaker_1": " Alice ",
        "speaker_2": " Bob ",
        "speaker_3": " Carol ",
    })

    assert result["ok"] is True
    assert [segment.speaker_name for segment in segments] == [
        "Alice", "Bob", "Carol",
    ]
    assert [
        segment.speaker_name
        for segment in load_saved_meeting("meeting", out_dir=tmp_path)["segments"]
    ] == ["Alice", "Bob", "Carol"]
    assert api._meeting_speaker_names == {
        "meeting": {
            "speaker_1": "Alice",
            "speaker_2": "Bob",
            "speaker_3": "Carol",
        }
    }
    assert api._content_gen == 1


def test_set_speaker_names_updates_unassigned_import(monkeypatch, tmp_path):
    import config
    from gui.web_api import WebApi
    from output import load_saved_meeting, write_both

    monkeypatch.setattr(config, "OUTPUT_DIR", tmp_path)
    segments = [_seg(None), _seg("unknown")]
    write_both(segments, "plain-import", out_dir=tmp_path)

    api = WebApi.__new__(WebApi)
    api.settings = Settings(me_name="Default owner")
    api.session = None
    api._saving_recording = False
    api._transcribing = False
    api._analyzing = False
    api._asking_question = False
    api._last_transcript_is_draft = False
    api._last_segments = segments
    api._last_stem = "plain-import"
    api._meeting_speaker_names = {}
    api._transcribe_state_lock = threading.Lock()
    api._output_lock = threading.Lock()
    api._content_gen = 0
    api._events = queue.Queue()
    api._meeting_history = lambda: []

    result = api.set_speaker_names({"speaker_1": " Guest "})

    assert result["ok"] is True
    assert result["names"] == {"speaker_1": "Guest"}
    assert [segment.speaker for segment in api._last_segments] == [None, "unknown"]
    # The explicitly-unattributed segment keeps no identity and no name so it
    # stays visibly "unknown" instead of joining the renamed speaker.
    assert [segment.speaker_name for segment in api._last_segments] == [
        "Guest",
        None,
    ]
    assert api._meeting_speaker_names == {
        "plain-import": {"speaker_1": "Guest"}
    }
    assert [
        segment.speaker_name
        for segment in load_saved_meeting("plain-import", out_dir=tmp_path)[
            "segments"
        ]
    ] == ["Guest", None]


def test_set_speaker_names_rejects_overlong_name():
    from gui.web_api import WebApi

    api = WebApi.__new__(WebApi)
    api.settings = Settings()
    api.session = None
    api._saving_recording = False
    api._transcribing = False
    api._analyzing = False
    api._asking_question = False
    api._last_transcript_is_draft = False
    # A raw diarization label so ``_ensure_speaker_ids`` backfills speaker_1;
    # role labels (me/them) intentionally never receive numbered identities.
    api._last_segments = [_seg("SPEAKER_00")]
    api._transcribe_state_lock = threading.Lock()
    api._output_lock = threading.Lock()

    assert api.set_speaker_names({"speaker_1": "x" * 61}) == {
        "ok": False,
        "error": {"key": "error.speakerNameTooLong", "params": {}},
    }

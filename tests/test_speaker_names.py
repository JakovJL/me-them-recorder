from __future__ import annotations

import copy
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


def _loaded_meeting_api(stem, segments):
    """A ``__new__``-built bridge with a saved meeting open in the workspace."""
    from gui.web_api import WebApi

    api = WebApi.__new__(WebApi)
    api.session = None
    api._transcribing = False
    api._saving_recording = False
    api._analyzing = False
    api._asking_question = False
    api._batch_running = False
    api._last_transcript_is_draft = False
    api._loaded_stem = stem
    api._last_stem = stem
    api._last_mode = "call"
    api._last_segments = segments
    api._transcribe_state_lock = threading.Lock()
    api._content_gen = 0
    api._events = queue.Queue()
    api._meeting_history = lambda: []
    api._last_analysis = None
    api._analysis_saved = False
    api._analysis_state = "idle"
    api._analysis_error = ""
    api._question_history = []
    return api


def _undo_snapshot(segments):
    """A ``_template_apply_undo`` buffer shaped like the glossary apply."""
    return {
        "segments": copy.deepcopy(segments),
        "raw_segments": copy.deepcopy(segments),
        "analysis": None,
        "analysis_saved": False,
        "analysis_state": "idle",
        "analysis_error": "",
        "content_dirty": False,
        "saved_after_apply": True,
    }


def test_set_them_name_refuses_one_sided_call_without_them_segments(monkeypatch):
    """BUG-019: a Call with no "them" identity refuses instead of discarding.

    No them segment and no speaker_id means nothing can carry the name; the
    explicit conservative policy is ``ok: false`` plus the existing localized
    ``error.noSegmentsRemap``, with zero side effects (no RAM, raw-snapshot,
    Undo, generation, or persisted-text change).
    """
    import output as output_module

    segments = [Segment(0, 1, "Привет", speaker="me", speaker_name="Я")]
    api = _loaded_meeting_api("meeting_call", segments)
    api._last_segments_raw = copy.deepcopy(segments)
    api._template_apply_undo = _undo_snapshot(segments)
    written: list = []
    monkeypatch.setattr(
        output_module,
        "write_both",
        lambda segs, stem, out_dir: written.append((segs, stem)),
    )

    result = api.set_them_name("Анна")

    assert result == {
        "ok": False,
        "them_name": "",
        "error": {"key": "error.noSegmentsRemap", "params": {}},
    }
    assert segments[0].speaker_name == "Я"
    assert api._last_segments_raw[0].speaker_name == "Я"
    assert api._template_apply_undo["segments"][0].speaker_name == "Я"
    assert api._template_apply_undo["raw_segments"][0].speaker_name == "Я"
    assert api._content_gen == 0
    assert written == []
    assert api.poll() == []


def test_set_them_name_room_noop_keeps_previous_silent_behavior(monkeypatch):
    """Room/Online (stable speaker ids) keep the pre-fix no-op.

    Only a Call with neither a them segment nor any speaker_id is refused;
    a speaker-id meeting still answers ``ok: true`` with the honest empty
    value and touches nothing.
    """
    import output as output_module

    segments = [Segment(0, 1, "a", speaker="me", speaker_id="speaker_1")]
    api = _loaded_meeting_api("meeting_room", segments)
    api._last_segments_raw = copy.deepcopy(segments)
    written: list = []
    monkeypatch.setattr(
        output_module,
        "write_both",
        lambda segs, stem, out_dir: written.append((segs, stem)),
    )

    assert api.set_them_name("Имя") == {"ok": True, "them_name": ""}
    assert api._content_gen == 0
    assert written == []
    assert api.poll() == []


def test_set_them_name_accepted_call_edit_syncs_snapshots_and_undo(monkeypatch):
    """BUG-019: an accepted Call rename reaches raw text and the glossary Undo.

    The synced Undo buffer must keep the new name while a real
    ``undo_template_apply`` still restores the pre-apply words.
    """
    import output as output_module

    original = [
        Segment(0, 1, "Привет", speaker="me", speaker_name="Я"),
        Segment(1, 2, "colour", speaker="them", speaker_name="Боб"),
    ]
    current = copy.deepcopy(original)
    current[1].text = "color"  # the glossary apply already rewrote the words
    api = _loaded_meeting_api("meeting_call", current)
    api._last_segments_raw = copy.deepcopy(original)
    api._template_apply_undo = _undo_snapshot(original)
    written: list = []
    monkeypatch.setattr(
        output_module,
        "write_both",
        lambda segs, stem, out_dir: written.append((segs, stem)),
    )

    result = api.set_them_name("Анна")

    assert result["ok"] is True
    assert result["them_name"] == "Анна"
    assert result["segments"][1]["speaker_name"] == "Анна"
    assert written == [(current, "meeting_call")]
    assert current[1].speaker_name == "Анна"
    assert api._last_segments_raw[1].speaker_name == "Анна"
    assert api._template_apply_undo["segments"][1].speaker_name == "Анна"
    assert api._template_apply_undo["raw_segments"][1].speaker_name == "Анна"

    assert api.undo_template_apply() == {"ok": True, "undone": True}
    assert [segment.text for segment in api._last_segments] == ["Привет", "colour"]
    assert [segment.speaker_name for segment in api._last_segments] == ["Я", "Анна"]
    assert api._last_segments_raw[1].speaker_name == "Анна"


def test_set_them_name_failed_write_keeps_snapshots_and_reverts_ram(monkeypatch):
    """BUG-019: a failed transcript write must not propagate the new name."""
    import output as output_module

    original = [
        Segment(0, 1, "Привет", speaker="me", speaker_name="Я"),
        Segment(1, 2, "Здравствуйте", speaker="them", speaker_name="Боб"),
    ]
    current = copy.deepcopy(original)
    api = _loaded_meeting_api("meeting_call", current)
    api._last_segments_raw = copy.deepcopy(original)
    api._template_apply_undo = _undo_snapshot(original)

    def fail(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(output_module, "write_both", fail)

    result = api.set_them_name("Анна")

    assert result["ok"] is False
    assert result["error"]["key"] == "error.unexpected"
    assert result["them_name"] == "Боб"
    assert current[1].speaker_name == "Боб"
    assert api._last_segments_raw[1].speaker_name == "Боб"
    assert api._template_apply_undo["segments"][1].speaker_name == "Боб"
    assert api._template_apply_undo["raw_segments"][1].speaker_name == "Боб"
    assert api._content_gen == 0


def _room_api_with_snapshots(segments):
    from gui.web_api import WebApi

    api = WebApi.__new__(WebApi)
    api.session = None
    api._transcribing = False
    api._saving_recording = False
    api._analyzing = False
    api._asking_question = False
    api._batch_running = False
    api._last_transcript_is_draft = False
    api._last_segments = segments
    api._last_stem = "meeting"
    api._last_mode = "room"
    api._meeting_speaker_names = {}
    api._transcribe_state_lock = threading.Lock()
    api._output_lock = threading.Lock()
    api._content_gen = 0
    api._events = queue.Queue()
    api._meeting_history = lambda: []
    api._last_analysis = None
    api._analysis_saved = False
    api._analysis_state = "idle"
    api._analysis_error = ""
    api._question_history = []
    return api


def test_set_speaker_names_syncs_snapshots_and_survives_undo(monkeypatch, tmp_path):
    """BUG-019: Room renames reach raw text, disk, and the glossary Undo."""
    import config
    from output import load_saved_meeting, write_both

    monkeypatch.setattr(config, "OUTPUT_DIR", tmp_path)
    original = [
        Segment(0, 1, "Привет", speaker="me", speaker_id="speaker_1"),
        Segment(1, 2, "colour", speaker="them", speaker_id="speaker_2"),
    ]
    current = copy.deepcopy(original)
    current[1].text = "color"
    write_both(current, "meeting", out_dir=tmp_path)

    api = _room_api_with_snapshots(current)
    api._last_segments_raw = copy.deepcopy(original)
    api._template_apply_undo = _undo_snapshot(original)

    result = api.set_speaker_names({"speaker_2": "Анна"})

    assert result["ok"] is True
    assert current[1].speaker_name == "Анна"
    assert api._last_segments_raw[1].speaker_name == "Анна"
    assert api._template_apply_undo["segments"][1].speaker_name == "Анна"
    assert api._template_apply_undo["raw_segments"][1].speaker_name == "Анна"
    assert [
        segment.speaker_name
        for segment in load_saved_meeting("meeting", out_dir=tmp_path)["segments"]
    ] == [None, "Анна"]

    assert api.undo_template_apply() == {"ok": True, "undone": True}
    assert [segment.text for segment in api._last_segments] == ["Привет", "colour"]
    assert [segment.speaker_name for segment in api._last_segments] == [None, "Анна"]


def test_set_speaker_names_failed_write_keeps_snapshots(monkeypatch, tmp_path):
    """BUG-019: a rejected Room rename never lands in any snapshot or map."""
    import config
    import output as output_module
    from output import write_both

    monkeypatch.setattr(config, "OUTPUT_DIR", tmp_path)
    original = [
        Segment(0, 1, "Привет", speaker="me", speaker_id="speaker_1"),
        Segment(
            1, 2, "Здравствуйте", speaker="them", speaker_id="speaker_2",
            speaker_name="Боб",
        ),
    ]
    write_both(original, "meeting", out_dir=tmp_path)

    api = _room_api_with_snapshots(copy.deepcopy(original))
    api._last_segments_raw = copy.deepcopy(original)
    api._template_apply_undo = _undo_snapshot(original)

    def fail(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(output_module, "write_both", fail)

    result = api.set_speaker_names({"speaker_2": "Анна"})

    assert result["ok"] is False
    assert result["error"]["key"] == "error.unexpected"
    assert api._last_segments[1].speaker_name == "Боб"
    assert api._last_segments_raw[1].speaker_name == "Боб"
    assert api._template_apply_undo["segments"][1].speaker_name == "Боб"
    assert api._template_apply_undo["raw_segments"][1].speaker_name == "Боб"
    assert api._meeting_speaker_names == {}
    assert api._content_gen == 0


def test_set_me_name_length_checked_before_settings_side_effects(monkeypatch):
    """BUG-019: ``me_name`` shares the 60-char speaker-name limit.

    60 chars persist (settings save + settings event); 61 are rejected with
    the existing ``error.speakerNameTooLong`` before any settings mutation,
    persistence, or UI notification.
    """
    import gui.web_api as web_api
    from gui.web_api import WebApi

    saves: list = []
    monkeypatch.setattr(web_api, "save", lambda settings: saves.append(settings))

    api = WebApi.__new__(WebApi)
    api.settings = Settings()
    api._events = queue.Queue()

    accepted = api.set_me_name("x" * 60)
    assert accepted == {"ok": True, "me_name": "x" * 60}
    assert api.settings.me_name == "x" * 60
    assert len(saves) == 1
    assert api.poll() == [
        {"kind": "settings", "payload": {"me_name": "x" * 60}},
    ]

    rejected = api.set_me_name("y" * 61)
    assert rejected == {
        "ok": False,
        "error": {"key": "error.speakerNameTooLong", "params": {}},
    }
    assert api.settings.me_name == "x" * 60
    assert len(saves) == 1
    assert api.poll() == []

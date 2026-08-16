"""Q&A chat persistence wired into WebApi save/load paths."""
from __future__ import annotations

import queue
import threading

from settings import Settings
from transcribe.types import Segment


def _make_save_api(monkeypatch, tmp_path, out_dir=None):
    """A save-outputs-ready api with output redirected to a temp dir.

    Mirrors the wrapper pattern from
    ``test_auto_save_transcript_persists_pending_title``: output.py defaults
    are bound at import time, so write functions are wrapped to pass
    ``out_dir`` explicitly.
    """
    import gui.web_api as web_api
    import output as output_module
    from output import write_both as real_write_both
    from output import write_qa_history as real_write_qa

    out_dir = out_dir or (tmp_path / "out")
    monkeypatch.setattr(web_api, "OUTPUT_DIR", out_dir)
    monkeypatch.setattr(web_api, "_recordings_storage_state", lambda: {"bytes": 0})

    def fake_write_both(segments, stem, _out_dir=None, wav_paths=None,
                        delete_wav=False, *, draft=False):
        return real_write_both(segments, stem, out_dir=out_dir,
                               wav_paths=wav_paths, delete_wav=delete_wav,
                               draft=draft)

    def fake_write_qa(history, stem, _out_dir=None):
        return real_write_qa(history, stem, out_dir=out_dir)

    monkeypatch.setattr(output_module, "write_both", fake_write_both)
    monkeypatch.setattr(output_module, "write_qa_history", fake_write_qa)

    api = web_api.WebApi.__new__(web_api.WebApi)
    api.settings = Settings()
    api.session = None
    api._events = queue.Queue()
    api._transcribe_state_lock = threading.Lock()
    api._gen_lock = threading.Lock()
    api._gen = 0
    api._content_gen = 0
    api._output_lock = threading.Lock()
    api._meeting_title = ""
    api._last_wavs = {}
    api._them_name = ""
    api._meeting_glossary = []
    api._question_history = []
    api._apply_role_display_names = lambda segments, preserve_existing=True: None
    api._emit_meeting_history = lambda: None
    return api, out_dir


def test_save_outputs_persists_question_history(monkeypatch, tmp_path):
    from output import load_qa_history

    api, out_dir = _make_save_api(monkeypatch, tmp_path)
    api._last_stem = "meeting"
    api._last_segments = [Segment(0, 1, "hi", speaker="me")]
    api._question_history = [
        {"question": "Сроки?", "answer": {"answer": "Пятница"}, "draft": True},
    ]

    result = api.save_outputs(delete_wav=False)

    assert result["ok"] is True
    assert (out_dir / "meeting.qa.json").is_file()
    assert load_qa_history("meeting", out_dir=out_dir) == api._question_history


def test_auto_save_transcript_persists_question_history(monkeypatch, tmp_path):
    from output import load_qa_history

    api, out_dir = _make_save_api(monkeypatch, tmp_path)
    api._question_history = [{"question": "Q", "answer": {"answer": "A"}}]
    events = queue.Queue()

    ok = api._auto_save_transcript(
        lambda kind, payload: events.put((kind, payload)),
        segments=[Segment(0, 1, "hi", speaker="me")],
        stem="meeting",
    )

    assert ok is True
    assert load_qa_history("meeting", out_dir=out_dir) == api._question_history


def test_auto_save_draft_persists_question_history(monkeypatch, tmp_path):
    from output import load_qa_history

    api, out_dir = _make_save_api(monkeypatch, tmp_path)
    api._question_history = [{"question": "Q", "answer": {"answer": "A"}}]
    events = queue.Queue()

    api._auto_save_draft(
        lambda kind, payload: events.put((kind, payload)),
        segments=[Segment(0, 1, "hi", speaker="me")],
        stem="meeting",
    )

    assert load_qa_history("meeting", out_dir=out_dir) == api._question_history


def test_load_meeting_restores_question_history(monkeypatch, tmp_path):
    import gui.web_api as web_api
    import output as output_module

    saved_qa = [{"question": "Сроки?", "answer": {"answer": "Пятница"}, "draft": True}]
    segments = [Segment(0, 5, "текст", speaker="them")]
    meeting = {"stem": "meeting_saved", "saved_at": "2026-07-17T10:00:00+00:00"}
    monkeypatch.setattr(web_api, "RECORDINGS_DIR", tmp_path)
    monkeypatch.setattr(
        output_module,
        "load_saved_meeting",
        lambda stem: {
            "stem": stem,
            "segments": segments,
            "analysis": None,
            "saved_at": meeting["saved_at"],
            "draft": False,
            "qa_history": saved_qa,
        },
    )
    monkeypatch.setattr(output_module, "load_meeting_title", lambda stem: "")
    api = web_api.WebApi.__new__(web_api.WebApi)
    api.session = None
    api._saving_recording = False
    api._transcribing = False
    api._analyzing = False
    api._asking_question = False
    api._them_name = ""
    api._meeting_glossary = []
    api._transcribe_state_lock = threading.Lock()
    api._content_gen = 0
    api._events = queue.Queue()
    api._meeting_history = lambda: [meeting]

    result = api.load_meeting("meeting_saved")
    events = api.poll()

    assert result["ok"] is True
    assert api._question_history == saved_qa
    restore = next(
        event for event in events if event["kind"] == "question_restore"
    )
    assert restore["payload"] == saved_qa


def test_load_meeting_without_qa_clears_history(monkeypatch, tmp_path):
    import gui.web_api as web_api
    import output as output_module

    monkeypatch.setattr(web_api, "RECORDINGS_DIR", tmp_path)
    monkeypatch.setattr(
        output_module,
        "load_saved_meeting",
        lambda stem: {
            "stem": stem,
            "segments": [],
            "analysis": None,
            "saved_at": "2026-07-17T10:00:00+00:00",
            "draft": False,
        },
    )
    monkeypatch.setattr(output_module, "load_meeting_title", lambda stem: "")
    api = web_api.WebApi.__new__(web_api.WebApi)
    api.session = None
    api._saving_recording = False
    api._transcribing = False
    api._analyzing = False
    api._asking_question = False
    api._them_name = ""
    api._meeting_glossary = []
    api._transcribe_state_lock = threading.Lock()
    api._content_gen = 0
    api._events = queue.Queue()
    api._question_history = [{"question": "old"}]
    api._meeting_history = lambda: []

    api.load_meeting("meeting_saved")

    assert api._question_history == []


def test_commit_quick_transcript_adopts_live_questions(monkeypatch, tmp_path):
    """Ask/Keep Quick must keep the drawer's live Q&A.

    ``_adopt_live_questions`` used to run only inside ``_start_transcription``
    (the auto-improve path), so choosing Keep Quick or Ask left the live
    thread out of both the workspace Questions tab and the saved ``.qa.json``.
    """
    import output as output_module
    from output import load_qa_history

    api, out_dir = _make_save_api(monkeypatch, tmp_path)
    monkeypatch.setattr(
        output_module,
        "save_transcription_metadata",
        lambda *_args, **_kwargs: None,
    )
    live_entry = {
        "question": "Что решили?",
        "answer": {"answer": "Поставить фикс", "not_found": False},
        "draft": True,
    }
    api._live_question_history = [dict(live_entry)]

    from gui.web_api import WebApi  # noqa: F401  (method call below)

    ok = api._commit_quick_transcript(
        [Segment(0, 2, "быстрая версия", speaker="me")],
        "quick_stem",
        {"me": "a.wav", "them": "b.wav"},
        method="streaming",
        model_id="nemotron-q4",
        mode_key="call",
    )

    assert ok is True or ok is False  # return value is not the point here
    assert api._question_history == [live_entry]
    assert load_qa_history("quick_stem", out_dir=out_dir) == [live_entry]
    events = api.poll()
    assert any(e["kind"] == "question_restore" for e in events)

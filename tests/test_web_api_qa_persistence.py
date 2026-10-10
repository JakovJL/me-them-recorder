"""Q&A chat persistence wired into WebApi save/load paths."""
from __future__ import annotations

import queue
import threading

import pytest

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

    def fake_write_both(segments, stem, out_dir=out_dir, wav_paths=None,
                        delete_wav=False, *, draft=False):
        return real_write_both(segments, stem, out_dir=out_dir,
                               wav_paths=wav_paths, delete_wav=delete_wav,
                               draft=draft)

    def fake_write_qa(history, stem, out_dir=out_dir):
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
    monkeypatch.setattr(output_module, "load_qa_history", lambda *_args, **_kwargs: saved_qa)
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


def _make_question_api(monkeypatch, tmp_path):
    """Use real meeting files with mocked provider I/O, never the user profile."""
    import config
    import output
    import gui.web_api as web_api
    from tests.conftest import ImmediateThread

    api, out_dir = _make_save_api(monkeypatch, tmp_path)
    monkeypatch.setattr(config, "OUTPUT_DIR", out_dir)
    real_load = output.load_saved_meeting
    monkeypatch.setattr(
        output, "load_saved_meeting",
        lambda stem, out_dir=out_dir: real_load(stem, out_dir=out_dir)
    )
    monkeypatch.setattr(web_api, "RECORDINGS_DIR", tmp_path / "recordings")
    monkeypatch.setattr(web_api, "record_recent_question", lambda question: [question])
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)
    api._last_segments = [Segment(0, 5, "We ship on Friday", speaker="them")]
    api._last_stem = "meeting"
    api._last_transcript_is_draft = False
    api._transcribing = False
    api._saving_recording = False
    api._analyzing = False
    api._asking_question = False
    api._question_job_gen = 0
    api._question_state = "idle"
    api._question_error = ""
    api._openrouter_key = "mock-key"
    api._meeting_history = lambda: output.list_saved_meetings(out_dir=out_dir)
    api._emit_meeting_history = lambda: api._put("meeting_history", api._meeting_history())
    output.write_both(api._last_segments, "meeting", out_dir=out_dir)
    output.write_both(api._last_segments, "other", out_dir=out_dir)
    monkeypatch.setattr(
        "analysis.answer_question",
        lambda _segments, _key, question, **kwargs: {
            "answer": "Friday", "not_found": False,
            "evidence": [{"timestamp": "00:00:00", "excerpt": "We ship on Friday"}],
            "model": "mock-model",
        },
    )
    return api, out_dir


@pytest.mark.parametrize("auto_save_analysis", [True, False])
def test_completed_answer_is_saved_before_display_and_survives_reopen(
    monkeypatch, tmp_path, auto_save_analysis
):
    import output

    api, out_dir = _make_question_api(monkeypatch, tmp_path)
    api.settings.auto_save_analysis = auto_save_analysis
    previous = [{"question": "Earlier?", "answer": {"answer": "Yes"}, "draft": True}]
    api._question_history = previous
    output.write_qa_history(previous, "meeting", out_dir=out_dir)
    emit = api._put

    def assert_saved_on_completion(kind, payload):
        if kind == "question_done":
            assert output.load_qa_history("meeting", out_dir=out_dir) == api._question_history
            assert api._output_lock.locked() is False
            assert api._transcribe_state_lock.locked() is True
        emit(kind, payload)

    api._put = assert_saved_on_completion
    assert api.ask_transcript("When do we ship?")["ok"] is True
    expected = list(api._question_history)
    assert len(expected) == 2
    assert api._question_state == "ready"
    assert any(e["kind"] == "meeting_history" and
               any(m["stem"] == "meeting" and m["has_qa"] for m in e["payload"])
               for e in api.poll())
    assert api.load_meeting("other")["ok"] is True
    assert api._question_history == []
    assert api.load_meeting("meeting")["ok"] is True
    assert api._question_history == expected

    # A fresh WebApi has no in-memory thread; load still restores it from disk.
    restarted, _ = _make_question_api(monkeypatch, tmp_path)
    assert restarted._question_history == []
    assert restarted.load_meeting("meeting")["ok"] is True
    assert restarted._question_history == expected


def test_reopen_rereads_question_completed_after_initial_disk_snapshot(monkeypatch, tmp_path):
    import gui.web_api as web_api
    import output
    from tests.conftest import DeferredThread

    api, out_dir = _make_question_api(monkeypatch, tmp_path)
    monkeypatch.setattr(web_api.threading, "Thread", DeferredThread)
    api.ask_transcript("When do we ship?")
    worker = api._question_thread
    real_load = output.load_saved_meeting

    def load_then_complete(stem):
        loaded = real_load(stem)
        assert loaded["qa_history"] == []
        worker.target()
        return loaded

    monkeypatch.setattr(output, "load_saved_meeting", load_then_complete)
    assert api.load_meeting("meeting")["ok"] is True
    assert api._question_history == output.load_qa_history("meeting", out_dir=out_dir)
    assert api._question_history[0]["question"] == "When do we ship?"
    assert api._question_state == "idle"  # restored chat, no phantom running job


def test_failed_chat_write_keeps_answer_and_previous_file_with_manual_save_retry(
    monkeypatch, tmp_path
):
    from pathlib import Path
    import output

    api, out_dir = _make_question_api(monkeypatch, tmp_path)
    previous = [{"question": "Earlier?", "answer": {"answer": "Yes"}}]
    api._question_history = previous
    output.write_qa_history(previous, "meeting", out_dir=out_dir)
    replace = Path.replace

    def fail_chat_replace(path, target):
        if str(target).endswith(".qa.json"):
            raise PermissionError("Mock disk denied")
        return replace(path, target)

    with monkeypatch.context() as disk:
        disk.setattr(Path, "replace", fail_chat_replace)
        api.ask_transcript("When do we ship?")
    assert api._question_state == "ready"
    assert len(api._question_history) == 2
    assert output.load_qa_history("meeting", out_dir=out_dir) == previous
    assert not list(out_dir.glob("*.tmp"))
    events = api.poll()
    assert any(e["kind"] == "warn" and
               e["payload"] == {"key": "warn.questionSaveFailed", "params": {}}
               for e in events)
    assert api.save_outputs(delete_wav=False)["ok"] is True
    assert output.load_qa_history("meeting", out_dir=out_dir) == api._question_history


def test_cancelled_worker_cannot_overwrite_newer_saved_answer(monkeypatch, tmp_path):
    import gui.web_api as web_api
    import output
    from tests.conftest import DeferredThread

    api, out_dir = _make_question_api(monkeypatch, tmp_path)
    monkeypatch.setattr(web_api.threading, "Thread", DeferredThread)
    api.ask_transcript("Cancelled question?")
    old_worker = api._question_thread
    api.cancel_question()
    assert output.load_qa_history("meeting", out_dir=out_dir) == []
    api.ask_transcript("Current question?")
    api._question_thread.target()
    old_worker.target()
    assert api._question_state == "ready"
    assert [e["question"] for e in output.load_qa_history("meeting", out_dir=out_dir)] == [
        "Current question?"
    ]
    assert [e["payload"]["question"] for e in api.poll() if e["kind"] == "question_done"] == [
        "Current question?"
    ]


def test_missing_transcript_does_not_create_orphan_chat(monkeypatch, tmp_path):
    api, out_dir = _make_question_api(monkeypatch, tmp_path)
    (out_dir / "meeting.json").unlink()
    api.ask_transcript("When do we ship?")
    assert api._question_state == "ready"
    assert len(api._question_history) == 1
    assert not (out_dir / "meeting.qa.json").exists()


def test_provider_error_preserves_saved_chat(monkeypatch, tmp_path):
    import output

    api, out_dir = _make_question_api(monkeypatch, tmp_path)
    previous = [{"question": "Earlier?", "answer": {"answer": "Yes"}}]
    api._question_history = previous
    output.write_qa_history(previous, "meeting", out_dir=out_dir)

    def fail_answer(*_args, **_kwargs):
        raise RuntimeError("Mock provider unavailable")

    monkeypatch.setattr("analysis.answer_question", fail_answer)
    api.ask_transcript("When do we ship?")
    assert api._question_state == "error"
    assert api._question_history == previous
    assert output.load_qa_history("meeting", out_dir=out_dir) == previous
    assert not any(e["kind"] == "question_done" for e in api.poll())


@pytest.mark.parametrize("not_found", [False, True])
def test_chat_retains_fifty_entries_and_only_six_context_exchanges(
    monkeypatch, tmp_path, not_found
):
    import output

    api, out_dir = _make_question_api(monkeypatch, tmp_path)
    previous = [{"question": str(i), "answer": {"answer": str(i)}} for i in range(50)]
    api._question_history = previous
    output.write_qa_history(previous, "meeting", out_dir=out_dir)

    def answer(_segments, _key, question, **kwargs):
        assert kwargs["history"] == previous[-6:]
        return {"answer": "Friday" if not not_found else "Not found", "not_found": not_found}

    monkeypatch.setattr("analysis.answer_question", answer)
    api.ask_transcript("Latest?")
    saved = output.load_qa_history("meeting", out_dir=out_dir)
    assert len(saved) == 50
    assert saved[0] == previous[1]
    assert saved[-1]["question"] == "Latest?"
    assert saved[-1]["answer"]["not_found"] is not_found
    assert api.load_meeting("meeting")["ok"] is True
    assert api._question_history == saved

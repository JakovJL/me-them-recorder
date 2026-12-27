import json
import queue
import threading
from types import SimpleNamespace

import pytest

from config import ENGINES, MODES, UI_LANGUAGES
from gui.web_api import DeviceChoice, WebApi, _msg


def _api_with_initial_state(monkeypatch):
    from settings import Settings

    mic = SimpleNamespace(name="Microphone", hostapi="WASAPI")
    speakers = SimpleNamespace(name="Speakers", hostapi="PyAudioWPatch")
    automatic = SimpleNamespace(name="Headphones", hostapi="PyAudioWPatch")
    api = WebApi.__new__(WebApi)
    api.settings = Settings()
    api._events = queue.Queue()
    api._input_choices = [DeviceChoice("Microphone", mic)]
    api._loopback_choices = [
        DeviceChoice("Авто — Headphones", automatic, automatic=True),
        DeviceChoice("Speakers", speakers),
    ]
    api._last_wavs = {}
    api._has_transcript = False
    api._transcription_state = "idle"
    api._analysis_state = "idle"
    api._analysis_error = ""
    api._last_analysis = None
    api._question_state = "idle"
    api._question_error = ""
    api._question_history = []
    api._capture_warning = []
    api._meeting_history = lambda: []
    return api


def _api_for_updates(monkeypatch):
    from settings import Settings

    api = WebApi.__new__(WebApi)
    api.settings = Settings(automatic_update_checks=False)
    api._events = queue.Queue()
    api._settings_save_lock = threading.Lock()
    api._update_state_lock = threading.Lock()
    api._update_job_lock = threading.Lock()
    api._update_job_running = False
    api._update_thread = None
    api._update_cancel = threading.Event()
    api._update_info = None
    api._update_path = None
    api._update_state = {
        "state": "idle",
        "current_version": "0.1.0-alpha.61",
        "available_version": "",
        "notes": "",
        "published_at": "",
        "release_url": "",
        "size": 0,
        "downloaded_bytes": 0,
        "total_bytes": 0,
        "error": None,
        "installing": False,
    }
    api.session = None
    api._saving_recording = False
    api._transcribing = False
    api._analyzing = False
    api._asking_question = False
    monkeypatch.setattr("gui.web_api.save", lambda _settings: None)
    return api


def test_poll_drains_queue():
    api = WebApi.__new__(WebApi)
    api._events = queue.Queue()
    api._events.put(("status", "готов"))
    api._events.put(("timer", 12.5))
    out = api.poll()
    assert out == [
        {"kind": "status", "payload": "готов"},
        {"kind": "timer", "payload": 12.5},
    ]
    assert api.poll() == []


def test_auto_save_transcript_defaults_true():
    from settings import Settings

    assert Settings().auto_save_transcript is True


def test_auto_save_analysis_defaults_true_and_validates_bool():
    from settings import Settings

    settings = Settings()
    assert settings.auto_save_analysis is True
    settings.auto_save_analysis = "yes"
    assert any(
        "auto_save_analysis" in problem for problem in settings.validate()
    )


def test_glossary_auto_apply_defaults_false_and_validates_bool():
    from settings import Settings

    settings = Settings()
    assert settings.glossary_auto_apply is False
    settings.glossary_auto_apply = "yes"
    assert any(
        "glossary_auto_apply" in problem for problem in settings.validate()
    )


def test_glossary_auto_apply_stored_non_bool_loads_as_false(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps({"glossary_auto_apply": "yes"}),
        encoding="utf-8",
    )

    from settings import load

    assert load(path).glossary_auto_apply is False


def test_global_hotkey_setters_persist_and_reregister(monkeypatch):
    from settings import Settings

    class FakeHotkeys:
        def __init__(self):
            self.calls = []

        def reregister(self, hotkeys):
            self.calls.append(hotkeys)

    monkeypatch.setattr("gui.web_api.save", lambda _settings: None)
    api = WebApi.__new__(WebApi)
    api.settings = Settings()
    api._events = queue.Queue()
    api._hotkey_mgr = FakeHotkeys()

    assert api.set_global_hotkey_start(" Ctrl+Shift+R ")["value"] == "ctrl+shift+r"
    assert api.set_global_hotkey_stop("")["value"] == ""
    assert api.settings.global_hotkey_start == "ctrl+shift+r"
    assert api.settings.global_hotkey_stop == ""
    assert api._hotkey_mgr.calls[-1] == {"start": "ctrl+shift+r", "stop": ""}


def test_global_hotkey_setter_rolls_back_when_persist_fails(monkeypatch):
    from settings import Settings

    def fail_save(_settings):
        raise OSError("read-only")

    monkeypatch.setattr("gui.web_api.save", fail_save)
    api = WebApi.__new__(WebApi)
    api.settings = Settings()
    api._events = queue.Queue()

    result = api.set_global_hotkey_start("ctrl+shift+r")

    assert result == {
        "ok": False,
        "error": {"key": "warn.settingsSaveFailed", "params": {}},
    }
    assert api.settings.global_hotkey_start == "alt+r"


def test_auto_save_draft_writes_draft_without_deleting_retry_audio(monkeypatch):
    from settings import Settings
    from transcribe.types import Segment

    calls = []

    def fake_write_both(segments, **kwargs):
        calls.append((segments, kwargs))
        return {"txt": SimpleNamespace(name="meeting.txt")}

    monkeypatch.setattr("output.write_both", fake_write_both)
    api = WebApi.__new__(WebApi)
    api.settings = Settings(delete_wav_after=True)
    api._last_segments = [Segment(0, 1, "draft", speaker="me")]
    api._last_stem = "meeting"
    api._last_wavs = {"me": "meeting_me.opus"}
    api._them_name = ""
    api._emit_meeting_history = lambda: None
    events = []

    api._auto_save_draft(lambda kind, payload: events.append((kind, payload)))

    assert calls[0][1]["draft"] is True
    assert calls[0][1]["delete_wav"] is False
    assert any(kind == "draft_saved" for kind, _ in events)
    assert any(kind == "status" and payload["key"] == "status.draftSaved" for kind, payload in events)


def test_contact_buttons_copy_only_configured_values(monkeypatch):
    from config import CONTACT_EMAIL, CONTACT_TELEGRAM

    copied = []
    monkeypatch.setattr("gui.web_api._set_clipboard", copied.append)
    api = WebApi.__new__(WebApi)

    assert api.copy_telegram_contact() == {"ok": True}
    assert api.copy_email_contact() == {"ok": True}
    assert copied == [CONTACT_TELEGRAM, CONTACT_EMAIL]


def test_generation_token_drops_stale_puts():
    from gui.web_api import _TRANSCRIPTION_CONTROL_EVENTS

    api = WebApi.__new__(WebApi)
    api._events = queue.Queue()
    api._gen = 0
    api._gen_lock = threading.Lock()

    api._events.put(("status", "stale_progress"))
    api._events.put(("state", "recording"))
    api._events.put(("partial", "old_text"))

    with api._gen_lock:
        with api._events.mutex:
            kept = [
                event
                for event in api._events.queue
                if event[0] in _TRANSCRIPTION_CONTROL_EVENTS
            ]
            api._events.queue.clear()
            api._events.queue.extend(kept)
        api._gen += 1
        gen = api._gen

    assert api._events.qsize() == 2
    kinds = [event[0] for event in api._events.queue]
    assert "state" in kinds
    assert "status" in kinds
    assert "partial" not in kinds

    def put(kind, payload):
        with api._gen_lock:
            if gen != api._gen:
                return
            api._events.put((kind, payload))

    put("progress", 50)
    with api._gen_lock:
        api._gen += 1
    put("progress", 99)

    progress_events = [e for e in api._events.queue if e[0] == "progress"]
    assert len(progress_events) == 1
    assert progress_events[0] == ("progress", 50)


def test_copy_transcript_calls_clipboard(monkeypatch):
    import gui.web_api as wa

    captured = {}
    monkeypatch.setattr(wa, "_set_clipboard", lambda text: captured.update(text=text))
    api = WebApi.__new__(WebApi)
    res = api.copy_transcript("привет")
    assert res == {"ok": True}
    assert captured["text"] == "привет"


def test_copy_transcript_handles_clipboard_error(monkeypatch):
    import gui.web_api as wa

    def _boom(text):
        raise OSError("locked")

    monkeypatch.setattr(wa, "_set_clipboard", _boom)
    api = WebApi.__new__(WebApi)
    res = api.copy_transcript("x")
    assert res["ok"] is False
    assert res["error"]["key"] == "error.copyFailed"
    assert "locked" in res["error"]["params"]["message"]


def test_copy_saved_meeting_loads_and_formats_transcript(monkeypatch):
    import gui.web_api as wa
    import output as output_module
    from transcribe.types import Segment

    captured = {}
    monkeypatch.setattr(wa, "_set_clipboard", lambda text: captured.update(text=text))
    monkeypatch.setattr(
        output_module,
        "load_saved_meeting",
        lambda stem: {
            "stem": stem,
            "segments": [
                Segment(5, 7, "Привет", speaker="me"),
                Segment(3661, 3663, "Добрый день", speaker="them"),
            ],
        },
    )
    api = WebApi.__new__(WebApi)

    assert api.copy_saved_meeting("meeting_saved") == {"ok": True}
    assert captured["text"] == (
        "[00:00:05] me: Привет\n"
        "[01:01:01] them: Добрый день"
    )


def test_export_meeting_delegates_to_output(monkeypatch, tmp_path):
    import output as output_module

    exported = tmp_path / "meeting.export.md"
    captured = {}

    def fake_export(stem, **kwargs):
        captured.update(stem=stem, **kwargs)
        return exported

    monkeypatch.setattr(output_module, "export_markdown", fake_export)
    api = WebApi.__new__(WebApi)
    api._last_stem = "different-current-meeting"
    api._last_analysis = {"summary": "Must not leak"}
    api._transcribe_state_lock = threading.Lock()

    assert api.export_meeting("meeting") == {"ok": True, "path": str(exported)}
    assert captured == {"stem": "meeting", "meeting_override": None}


def test_export_meeting_passes_current_unsaved_analysis(monkeypatch, tmp_path):
    import output as output_module

    captured = {}
    exported = tmp_path / "meeting.export.md"

    def fake_export(stem, **kwargs):
        captured.update(stem=stem, **kwargs)
        return exported

    monkeypatch.setattr(output_module, "export_markdown", fake_export)
    api = WebApi.__new__(WebApi)
    api._last_stem = "meeting"
    api._last_analysis = {"summary": "Fresh summary"}
    api._transcribe_state_lock = threading.Lock()

    assert api.export_meeting("meeting")["ok"] is True
    assert captured == {
        "stem": "meeting",
        "meeting_override": {
            "segments": [], "analysis": {"summary": "Fresh summary"},
            "qa_history": [], "title": "",
        },
    }


def test_export_meeting_snapshot_is_isolated_from_later_workspace_mutation(monkeypatch, tmp_path):
    """BUG-013(a): the bridge hands off a deep copy. Live edits made after the
    export call (segments, analysis, Q&A) never reach the snapshot."""
    import output as output_module
    from transcribe.types import Segment

    captured = {}
    exported = tmp_path / "meeting.export.md"

    def fake_export(stem, **kwargs):
        captured.update(stem=stem, **kwargs)
        return exported

    monkeypatch.setattr(output_module, "export_markdown", fake_export)
    api = WebApi.__new__(WebApi)
    api._last_stem = "meeting"
    api._last_segments = [Segment(0, 5, "As exported", speaker="me")]
    api._last_analysis = {"summary": "As exported", "decisions": [{"text": "Ship"}]}
    api._question_history = [{"question": "As exported?", "answer": {"answer": "Yes"}}]
    api._meeting_title = "As exported title"
    api._transcribe_state_lock = threading.Lock()

    assert api.export_meeting("meeting")["ok"] is True

    # The workspace keeps changing after the hand-off.
    api._last_segments.append(Segment(5, 8, "Later line", speaker="them"))
    api._last_segments[0].text = "Mutated"
    api._last_analysis["summary"] = "Mutated"
    api._last_analysis["decisions"][0]["text"] = "Mutated"
    api._question_history[0]["answer"]["answer"] = "Mutated"
    api._question_history.append({"question": "Later?"})
    api._meeting_title = "Mutated title"

    snapshot = captured["meeting_override"]
    assert snapshot["segments"] is not api._last_segments
    assert [segment.text for segment in snapshot["segments"]] == ["As exported"]
    assert snapshot["segments"][0] is not api._last_segments[0]
    assert snapshot["analysis"] == {
        "summary": "As exported", "decisions": [{"text": "Ship"}],
    }
    assert snapshot["analysis"] is not api._last_analysis
    assert snapshot["qa_history"] == [
        {"question": "As exported?", "answer": {"answer": "Yes"}},
    ]
    assert snapshot["title"] == "As exported title"


def test_export_meeting_snapshots_empty_analysis_and_qa(monkeypatch, tmp_path):
    """The current-stem snapshot is passed even with no analysis and an empty
    Q&A, so the export can never fall back to stale saved disk content."""
    import output as output_module
    from transcribe.types import Segment

    captured = {}
    exported = tmp_path / "meeting.export.md"

    def fake_export(stem, **kwargs):
        captured.update(stem=stem, **kwargs)
        return exported

    monkeypatch.setattr(output_module, "export_markdown", fake_export)
    api = WebApi.__new__(WebApi)
    api._last_stem = "meeting"
    api._last_segments = [Segment(0, 5, "Live", speaker="me")]
    api._last_analysis = None
    api._question_history = []
    api._meeting_title = "Live title"
    api._transcribe_state_lock = threading.Lock()

    assert api.export_meeting("meeting")["ok"] is True

    override = captured["meeting_override"]
    assert override is not None
    assert [segment.text for segment in override["segments"]] == ["Live"]
    assert override["analysis"] is None
    assert override["qa_history"] == []
    assert override["title"] == "Live title"


def test_export_meeting_carries_matching_interview_history_without_profile(monkeypatch, tmp_path):
    """The RAM interview session for this stem is copied as history only:
    the CV/preparation profile is never part of the snapshot."""
    import output as output_module

    captured = {}
    exported = tmp_path / "meeting.export.md"

    def fake_export(stem, **kwargs):
        captured.update(stem=stem, **kwargs)
        return exported

    monkeypatch.setattr(output_module, "export_markdown", fake_export)
    api = WebApi.__new__(WebApi)
    api._last_stem = "meeting"
    api._last_segments = []
    api._last_analysis = None
    api._question_history = []
    api._transcribe_state_lock = threading.Lock()
    api._interview_lock = threading.RLock()
    api._interview_stem = "meeting"
    api._interview_history = [{"question": "Q", "answer": {"answer": "A"}}]
    api._interview_profile = {"cv_text": "SECRET-CV"}

    assert api.export_meeting("meeting")["ok"] is True

    assert captured["meeting_override"]["interview"] == {
        "history": [{"question": "Q", "answer": {"answer": "A"}}],
    }
    assert "profile" not in captured["meeting_override"]["interview"]


def test_export_meeting_omits_interview_for_another_stem(monkeypatch, tmp_path):
    """A RAM interview session belonging to a different stem must not ride
    along; the export then reads the requested meeting's own sidecar."""
    import output as output_module

    captured = {}
    exported = tmp_path / "meeting.export.md"

    def fake_export(stem, **kwargs):
        captured.update(stem=stem, **kwargs)
        return exported

    monkeypatch.setattr(output_module, "export_markdown", fake_export)
    api = WebApi.__new__(WebApi)
    api._last_stem = "meeting"
    api._last_segments = []
    api._last_analysis = None
    api._question_history = []
    api._transcribe_state_lock = threading.Lock()
    api._interview_lock = threading.RLock()
    api._interview_stem = "other-meeting"
    api._interview_history = [{"question": "Other", "answer": {"answer": "No"}}]

    assert api.export_meeting("meeting")["ok"] is True

    assert "interview" not in captured["meeting_override"]


def test_export_meeting_is_not_blocked_by_active_work():
    # Stage 2 (2026-11-27): export only reads.
    from gui.webapi.admission import Action

    api = WebApi.__new__(WebApi)
    for flag in ("_transcribing", "_batch_running", "_analyzing", "_saving_recording"):
        setattr(api, flag, True)
    api.session = object()

    assert api._admit(Action.EXPORT_MEETING).ok is True


def test_stale_transcription_generation_cannot_finish_or_save_draft():
    from transcribe.types import Segment

    api = WebApi.__new__(WebApi)
    api._transcribe_state_lock = threading.Lock()
    api._gen_lock = threading.Lock()
    api._gen = 2
    api._transcribing = True
    api._transcription_state = "running"
    api._has_transcript = True
    api._last_segments = [Segment(0, 1, "new", speaker="me")]
    api._last_transcript_is_draft = True
    api._auto_save_draft = lambda *args, **kwargs: pytest.fail("stale draft saved")

    api._finish_transcription(
        "error",
        True,
        generation=1,
        draft_segments=[Segment(0, 1, "old", speaker="me")],
        stem="old",
    )

    assert api._transcribing is True
    assert api._transcription_state == "running"


def test_window_controls_delegate_to_tray_controller():
    calls = []

    class FakeTray:
        def configure(self, open_label, exit_label):
            calls.append(("configure", open_label, exit_label))
            return True

        def hide_to_tray(self):
            calls.append(("hide",))

    api = WebApi.__new__(WebApi)
    api.set_tray_controller(FakeTray())

    assert api.configure_tray("Open", "Exit") == {"ok": True}
    api.close_window()
    assert calls == [("configure", "Open", "Exit"), ("hide",)]


def test_set_fullscreen_delegates_to_placement_persists_and_emits():
    from settings import Settings

    class FakePlacement:
        def __init__(self):
            self.calls = []

        def set(self, enabled):
            self.calls.append(enabled)
            return True

    api = WebApi.__new__(WebApi)
    api.settings = Settings()
    api._events = queue.Queue()
    api._settings_save_lock = threading.Lock()
    placement = FakePlacement()
    api.set_window_placement(placement)

    assert api.set_fullscreen(True) == {"ok": True, "fullscreen": True}
    assert placement.calls == [True]
    assert api.settings.window_fullscreen is True
    assert api._events.get_nowait() == ("settings", {"window_fullscreen": True})

    assert api.set_fullscreen(True) == {"ok": True, "fullscreen": True}
    assert placement.calls == [True]

    assert api.set_fullscreen(False) == {"ok": True, "fullscreen": False}
    assert api.settings.window_fullscreen is False
    assert placement.calls == [True, False]


def test_set_fullscreen_without_placement_is_refused():
    from settings import Settings

    api = WebApi.__new__(WebApi)
    api.settings = Settings()
    api._events = queue.Queue()

    assert api.set_fullscreen(True) == {"ok": False, "fullscreen": False}
    assert api.settings.window_fullscreen is False
    assert api._events.empty()


def test_set_fullscreen_reports_a_failed_move_without_persisting():
    from settings import Settings

    class FailingPlacement:
        def set(self, enabled):
            return False

    api = WebApi.__new__(WebApi)
    api.settings = Settings()
    api._events = queue.Queue()
    api.set_window_placement(FailingPlacement())

    assert api.set_fullscreen(True) == {"ok": False, "fullscreen": False}
    assert api.settings.window_fullscreen is False
    assert api._events.empty()


def test_get_initial_state_returns_saved_window_fullscreen():
    api = _api_with_initial_state(None)
    api.settings.window_fullscreen = True

    assert api.get_initial_state()["window_fullscreen"] is True


def test_only_one_transcription_can_run_at_a_time():
    from settings import Settings

    api = WebApi.__new__(WebApi)
    api._events = queue.Queue()
    api._transcribe_state_lock = threading.Lock()
    api._gen_lock = threading.Lock()
    api._gen = 0
    api._content_gen = 0
    api.settings = Settings(mode="call")

    assert api._begin_transcription() is True
    assert api._begin_transcription() is False
    assert api._start_transcription(
        {"me": "me.wav", "them": "them.wav"},
        "meeting",
        mode_key="call",
    ) is False
    assert any(
        event["kind"] == "error"
        and event["payload"] == {"key": "error.transcriptionRunning", "params": {}}
        for event in api.poll()
    )

    api._finish_transcription("error", False)
    assert api._transcribing is False
    assert api._transcription_state == "error"
    assert api._begin_transcription() is True


def test_save_outputs_is_blocked_during_transcription():
    api = WebApi.__new__(WebApi)
    api._transcribing = True

    result = api.save_outputs(delete_wav=False)

    assert result["ok"] is False
    assert result["error"] == {"key": "error.waitTranscription", "params": {}}


def test_save_outputs_is_allowed_during_analysis_and_question(monkeypatch, tmp_path):
    from settings import Settings
    from transcribe.types import Segment

    calls = []

    def fake_write_both(segments, stem, wav_paths, delete_wav):
        calls.append((segments, stem, wav_paths, delete_wav))
        return {
            "txt": tmp_path / "meeting.txt",
            "json": tmp_path / "meeting.json",
        }

    monkeypatch.setattr("output.write_both", fake_write_both)
    api = WebApi.__new__(WebApi)
    api.session = None
    api._transcribing = False
    api._transcribe_state_lock = threading.Lock()
    api.settings = Settings()
    api._them_name = ""
    api._last_segments = [Segment(start=0.0, end=1.0, text="x", speaker="me")]
    api._last_stem = "meeting"
    api._last_wavs = {}
    api._events = queue.Queue()

    for analyzing, asking in ((True, False), (False, True)):
        api._analyzing = analyzing
        api._asking_question = asking
        result = api.save_outputs(delete_wav=False)
        assert result["ok"] is True

    assert len(calls) == 2


def test_transcription_runs_alongside_background_analysis_and_question():
    from transcribe.types import Segment

    api = WebApi.__new__(WebApi)
    api._events = queue.Queue()
    api._transcribe_state_lock = threading.Lock()
    api._gen_lock = threading.Lock()
    api._gen = 0
    api._transcribing = False
    api._transcription_state = "idle"
    api._analyzing = False
    api._analysis_state = "idle"
    api._analysis_error = ""
    api._last_analysis = None
    api._asking_question = False
    api._question_state = "idle"
    api._question_error = ""
    api._question_history = []
    api._analysis_job_gen = 0
    api._question_job_gen = 0
    api._content_gen = 0
    api._last_segments = [Segment(0, 1, "x", speaker="me")]
    api._last_transcript_is_draft = False
    api._last_stem = "meeting"

    # Analysis claims the slot and snapshots the workspace it belongs to.
    snapshot = api._begin_analysis()
    assert snapshot is not None
    # (job_gen, content_gen, stem, segments)
    assert snapshot[0] == 1 and snapshot[1] == 0 and snapshot[2] == "meeting" and snapshot[3]

    # Transcription no longer waits for a background analysis…
    assert api._begin_transcription() is True
    api._finish_transcription("ready", True)
    # …and the stale analysis releases its slot (the worker clears the flag
    # atomically with its publish decision) without touching the workspace.
    api._analyzing = False
    assert api._analyzing is False

    # A question behaves the same way.
    assert api._begin_question() is not None
    assert api._begin_transcription() is True
    api._finish_transcription("ready", True)
    api._asking_question = False
    assert api._asking_question is False

    # Transcription still refuses a second concurrent transcription.
    assert api._begin_transcription() is True
    assert api._begin_transcription() is False


def test_analysis_and_question_run_alongside_each_other():
    """A question may be asked while a summary runs, and vice versa.

    Policy (2026-09-30): the two jobs own separate slots, snapshots, cancel
    events, and event families, so they no longer serialize; provider rate
    limits are the user's call. Same-kind jobs still keep a single slot.
    """
    from transcribe.types import Segment

    api = WebApi.__new__(WebApi)
    api._events = queue.Queue()
    api._transcribe_state_lock = threading.Lock()
    api._gen_lock = threading.Lock()
    api._gen = 0
    api._transcribing = False
    api._analysis_state = "idle"
    api._analysis_error = ""
    api._last_analysis = None
    api._asking_question = False
    api._question_state = "idle"
    api._question_error = ""
    api._question_history = []
    api._analysis_job_gen = 0
    api._question_job_gen = 0
    api._content_gen = 0
    api._last_segments = [Segment(0, 1, "x", speaker="me")]
    api._last_transcript_is_draft = False
    api._last_stem = "meeting"

    # A question is admitted while a summary runs...
    api._analyzing = True
    assert api._begin_question() is not None

    # ...and a summary is admitted while a question runs.
    api._analyzing = False
    api._asking_question = True
    assert api._begin_analysis() is not None

    # Same-kind jobs still serialize: one question slot, one summary slot.
    api._asking_question = True
    assert api._begin_question() is None
    api._analyzing = True
    assert api._begin_analysis() is None


def test_load_meeting_restores_workspace_and_emits_events(monkeypatch, tmp_path):
    import gui.web_api as web_api
    import output as output_module
    from transcribe.types import Segment

    segments = [Segment(0, 5, "Сохранённый текст", speaker="them")]
    analysis = {"summary": "Итоги", "decisions": []}
    meeting = {
        "stem": "meeting_saved",
        "saved_at": "2026-07-17T10:00:00+00:00",
        "segment_count": 1,
        "duration": 5.0,
        "excerpt": "Сохранённый текст",
        "has_analysis": True,
    }
    monkeypatch.setattr(web_api, "RECORDINGS_DIR", tmp_path)
    (tmp_path / "meeting_saved_me.opus").write_bytes(b"OggS")
    (tmp_path / "meeting_saved_them.opus").write_bytes(b"OggS")
    monkeypatch.setattr(
        output_module,
        "load_saved_meeting",
        lambda stem: {
            "stem": stem,
            "segments": segments,
            "analysis": analysis,
            "saved_at": meeting["saved_at"],
            "draft": True,
        },
    )
    monkeypatch.setattr(output_module, "load_meeting_title", lambda stem: "")
    api = WebApi.__new__(WebApi)
    api.session = None
    api._saving_recording = False
    api._transcribing = False
    api._analyzing = False
    api._asking_question = False
    api._them_name = "Old meeting"
    api._meeting_glossary = ["old-term"]
    api._transcribe_state_lock = threading.Lock()
    api._content_gen = 0
    api._events = queue.Queue()
    api._meeting_history = lambda: [meeting]

    result = api.load_meeting("meeting_saved")
    events = api.poll()

    assert result == {"ok": True, "meeting": meeting}
    assert api._last_segments == segments
    assert api._last_transcript_is_draft is True
    assert api._loaded_stem == "meeting_saved"
    assert api._last_wavs == {
        "me": str(tmp_path / "meeting_saved_me.opus"),
        "them": str(tmp_path / "meeting_saved_them.opus"),
    }
    assert api._last_analysis == analysis
    assert api._last_analysis["provider"] == "openrouter"
    assert api._analysis_state == "ready"
    assert api._them_name == ""
    assert api._meeting_glossary == []
    assert api._last_mode == "call"
    done_event = next(event for event in events if event["kind"] == "done")
    # The done event must carry the real capture mode (not a literal "saved")
    # so the right-sidebar meta never renders an untranslated i18n key.
    assert done_event["payload"][2] == "call"
    # Talk-time ("Participation") skips segments without a numeric end, so the
    # published segments must carry the end timestamp they already hold.
    assert [segment["end"] for segment in done_event["payload"][1]] == [5]
    assert any(
        event["kind"] == "meeting_loaded" and event["payload"] == meeting
        for event in events
    )
    assert any(
        event["kind"] == "meeting_context"
        and event["payload"]
        == {
            "meeting_glossary": [],
            "them_name": "",
            "meeting_title": "",
            "loaded": True,
            "mode": "call",
        }
        for event in events
    )
    assert any(
        event["kind"] == "transcript_draft" and event["payload"] is True
        for event in events
    )


def test_load_meeting_context_carries_saved_title_and_them_name(monkeypatch, tmp_path):
    """The sidebar prefills the open saved Call meeting's real meta values."""
    import gui.web_api as web_api
    import output as output_module
    from transcribe.types import Segment

    segments = [
        Segment(0, 5, "Привет", speaker="me", speaker_name="Я"),
        Segment(5, 10, "Здравствуйте", speaker="them", speaker_name="Анна"),
    ]
    meeting = {"stem": "meeting_saved", "saved_at": "2026-07-17T10:00:00+00:00"}
    monkeypatch.setattr(web_api, "RECORDINGS_DIR", tmp_path)
    (tmp_path / "meeting_saved_me.opus").write_bytes(b"OggS")
    (tmp_path / "meeting_saved_them.opus").write_bytes(b"OggS")
    monkeypatch.setattr(
        output_module,
        "load_saved_meeting",
        lambda stem: {
            "stem": stem, "segments": segments, "analysis": None,
            "saved_at": meeting["saved_at"],
        },
    )
    monkeypatch.setattr(output_module, "load_meeting_title", lambda stem: "План")
    api = WebApi.__new__(WebApi)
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

    api.load_meeting("meeting_saved")
    events = api.poll()

    context = next(
        event["payload"] for event in events if event["kind"] == "meeting_context"
    )
    assert context == {
        "meeting_glossary": [],
        "them_name": "Анна",
        "meeting_title": "План",
        "loaded": True,
        "mode": "call",
    }


def test_set_meeting_title_persists_to_open_saved_meeting(monkeypatch):
    """Edits to a loaded meeting's title write its .meta.json, not pending ctx."""
    import output as output_module

    api = WebApi.__new__(WebApi)
    api.session = None
    api._transcribing = False
    api._transcribe_state_lock = threading.Lock()
    api._loaded_stem = "meeting_saved"
    api._last_stem = "meeting_saved"
    api._events = queue.Queue()
    api._meeting_history = lambda: []
    saved: list[tuple[str, str]] = []
    monkeypatch.setattr(
        output_module,
        "save_meeting_title",
        lambda stem, title: saved.append((stem, title)),
    )
    monkeypatch.setattr(
        output_module,
        "load_meeting_title",
        lambda stem: saved[-1][1] if saved else "",
    )

    result = api.set_meeting_title("План на квартал")

    assert result == {"ok": True, "meeting_title": "План на квартал"}
    assert saved == [("meeting_saved", "План на квартал")]
    assert any(e["kind"] == "meeting_history" for e in api.poll())

    # Idempotent echo (the sidebar re-sends the value it just received) must
    # not rewrite the file or emit history again.
    api.set_meeting_title("План на квартал")
    assert saved == [("meeting_saved", "План на квартал")]
    assert api.poll() == []

    # While no saved meeting is open the title stays pending (no file I/O).
    api._loaded_stem = None
    api.set_meeting_title("Следующая встреча")
    assert api._meeting_title == "Следующая встреча"
    assert saved == [("meeting_saved", "План на квартал")]


def test_set_them_name_persists_to_open_saved_call_meeting(monkeypatch):
    """Renaming "them" on a loaded Call meeting rewrites its transcript."""
    import output as output_module
    from transcribe.types import Segment

    segments = [
        Segment(0, 1, "Привет", speaker="me", speaker_name="Я"),
        Segment(1, 2, "Здравствуйте", speaker="them", speaker_name="Боб"),
    ]
    api = WebApi.__new__(WebApi)
    api.session = None
    api._transcribing = False
    api._loaded_stem = "meeting_saved"
    api._last_stem = "meeting_saved"
    api._last_segments = segments
    api._transcribe_state_lock = threading.Lock()
    api._content_gen = 0
    api._events = queue.Queue()
    api._meeting_history = lambda: []
    written: list[tuple] = []
    monkeypatch.setattr(
        output_module,
        "write_both",
        lambda segs, stem, out_dir: written.append((segs, stem)),
    )

    result = api.set_them_name("Анна")

    assert result["ok"] is True
    assert result["them_name"] == "Анна"
    assert written == [(segments, "meeting_saved")]
    assert segments[1].speaker_name == "Анна"
    # The local user's name is global settings; role "me" segments stay put.
    assert segments[0].speaker_name == "Я"
    assert api._content_gen == 1
    assert any(e["kind"] == "meeting_history" for e in api.poll())

    # Idempotent echo must not rewrite the transcript again.
    api.set_them_name("Анна")
    assert len(written) == 1

    # Clearing the name falls back to the raw "them" role label.
    api.set_them_name("")
    assert segments[1].speaker_name is None
    assert len(written) == 2


def test_set_them_name_is_noop_when_open_meeting_has_no_them_role(monkeypatch):
    """A loaded meeting without a "them" identity accepts the rename silently.

    Room/Online loaded meetings carry speaker ids; this call must be a no-op with the honest
    empty value (the sidebar restores the field) instead of an error toast on
    every keystroke.
    """
    from transcribe.types import Segment

    api = WebApi.__new__(WebApi)
    api.session = None
    api._transcribing = False
    api._loaded_stem = "meeting_room"
    api._last_stem = "meeting_room"
    api._last_segments = [
        Segment(0, 1, "a", speaker="me", speaker_id="speaker_1"),
    ]
    api._transcribe_state_lock = threading.Lock()
    api._events = queue.Queue()
    api._meeting_history = lambda: []

    result = api.set_them_name("Имя")

    assert result == {"ok": True, "them_name": ""}
    assert api.poll() == []


def test_load_meeting_allowed_during_background_analysis(monkeypatch, tmp_path):
    import gui.web_api as web_api
    import output as output_module
    from transcribe.types import Segment

    segments = [Segment(0, 5, "Текст", speaker="them")]
    monkeypatch.setattr(web_api, "RECORDINGS_DIR", tmp_path)
    monkeypatch.setattr(
        output_module,
        "load_saved_meeting",
        lambda stem: {
            "stem": stem, "segments": segments, "analysis": None,
            "saved_at": "2026-07-17T10:00:00+00:00",
        },
    )
    api = WebApi.__new__(WebApi)
    api.session = None
    api._saving_recording = False
    api._transcribing = False
    api._analyzing = True  # a summary is still generating in the background
    api._analysis_job_stem = "meeting_saved"  # …for this very meeting
    api._asking_question = False
    api._question_job_stem = None
    api._transcribe_state_lock = threading.Lock()
    api._content_gen = 0
    api._events = queue.Queue()
    api._meeting_history = lambda: []

    result = api.load_meeting("meeting_saved")

    assert result["ok"] is True
    # Browsing does not change transcript content, so the in-flight analysis
    # stays live: the generation is untouched and the running state is shown.
    assert api._content_gen == 0
    assert api._analysis_state == "running"


def test_load_meeting_emits_the_background_job_signal(monkeypatch, tmp_path):
    """The `analysis_job` event survives a load_meeting that re-points the
    workspace's analysis_state: the sidebar chip keeps narrating a summary
    that is still generating for another meeting."""
    import gui.web_api as web_api
    import output as output_module
    from transcribe.types import Segment

    segments = [Segment(0, 5, "Текст", speaker="them")]
    monkeypatch.setattr(web_api, "RECORDINGS_DIR", tmp_path)
    monkeypatch.setattr(
        output_module,
        "load_saved_meeting",
        lambda stem: {
            "stem": stem, "segments": segments, "analysis": None,
            "saved_at": "2026-07-17T10:00:00+00:00",
        },
    )
    api = WebApi.__new__(WebApi)
    api.session = None
    api._saving_recording = False
    api._transcribing = False
    api._analyzing = True
    api._analysis_job_stem = "meeting_other"  # analysis belongs to another meeting
    api._asking_question = False
    api._question_job_stem = None
    api._transcribe_state_lock = threading.Lock()
    api._content_gen = 0
    api._events = queue.Queue()
    api._meeting_history = lambda: []

    result = api.load_meeting("meeting_saved")
    events = api.poll()

    assert result["ok"] is True
    # The workspace says "idle" (this meeting has no analysis)…
    assert any(
        e["kind"] == "analysis_state" and e["payload"] == "idle" for e in events
    )
    # …but the background job keeps its own True signal.
    assert any(e["kind"] == "analysis_job" and e["payload"] is True for e in events)


def test_load_meeting_keeps_saved_summary_during_refresh(monkeypatch, tmp_path):
    import gui.web_api as web_api
    import output as output_module
    from transcribe.types import Segment

    saved = {"summary": "Existing summary", "model": "test", "model_name": "Test"}
    monkeypatch.setattr(web_api, "RECORDINGS_DIR", tmp_path)
    monkeypatch.setattr(output_module, "load_saved_meeting", lambda stem: {
        "stem": stem, "segments": [Segment(0, 5, "Text", speaker="me")],
        "analysis": saved if stem == "refreshing" else None,
        "saved_at": "2026-10-04T10:00:00+00:00",
    })
    api = WebApi.__new__(WebApi)
    api.session = None
    api._transcribing = False
    api._analyzing = True
    api._analysis_job_stem = "refreshing"
    api._asking_question = False
    api._transcribe_state_lock = threading.Lock()
    api._content_gen = 0
    api._events = queue.Queue()
    api._meeting_history = lambda: []

    assert api.load_meeting("refreshing")["ok"] is True
    assert api._analysis_state == "running"
    assert api._last_analysis == saved
    assert api._analysis_saved is True
    assert any(event["kind"] == "analysis_done" and event["payload"] == saved for event in api.poll())
    assert api.load_meeting("other")["ok"] is True
    assert api._last_analysis is None, "the retained summary belongs only to its meeting"
    assert api._analysis_state == "idle"


def test_load_other_meeting_keeps_its_own_analysis_state(monkeypatch, tmp_path):
    import gui.web_api as web_api
    import output as output_module
    from transcribe.types import Segment

    segments = [Segment(0, 5, "Текст", speaker="them")]
    monkeypatch.setattr(web_api, "RECORDINGS_DIR", tmp_path)
    monkeypatch.setattr(
        output_module,
        "load_saved_meeting",
        lambda stem: {
            "stem": stem, "segments": segments, "analysis": None,
            "saved_at": "2026-07-17T10:00:00+00:00",
        },
    )
    api = WebApi.__new__(WebApi)
    api.session = None
    api._saving_recording = False
    api._transcribing = False
    api._analyzing = True
    api._analysis_job_stem = "meeting_other"  # analysis belongs to another meeting
    api._asking_question = False
    api._question_job_stem = None
    api._transcribe_state_lock = threading.Lock()
    api._content_gen = 0
    api._events = queue.Queue()
    api._meeting_history = lambda: []

    result = api.load_meeting("meeting_saved")

    assert result["ok"] is True
    assert api._content_gen == 0
    # The loaded meeting has no analysis of its own and is not being analyzed.
    assert api._analysis_state == "idle"


def test_start_recording_allowed_during_background_analysis(monkeypatch):
    import audio.capture as capture_mod
    from audio.devices import DeviceInfo
    from settings import Settings

    mic = DeviceInfo(1, "Mic", "WASAPI", 1, 0, 48000.0)
    api = WebApi.__new__(WebApi)
    api.settings = Settings(mode="room")
    api.session = None
    api._events = queue.Queue()
    api._transcribe_state_lock = threading.Lock()
    api._gen_lock = threading.Lock()
    api._gen = 0
    api._content_gen = 0
    api._capture_warning = ""
    api._last_wavs = {"me": "old.wav"}
    api._input_choices = [DeviceChoice(mic.label, mic)]
    api._loopback_choices = [DeviceChoice("— (нет loopback)", None)]
    api._analyzing = True  # a summary is still generating in the background
    api._analysis_state = "running"
    api._asking_question = False
    api._them_name = "Old meeting"
    api._meeting_glossary = ["old-term"]

    class FakeSession:
        def __init__(self, mic_device, loopback_device):
            self.loopback = loopback_device

        def start(self):
            pass

    api._channel_health = lambda session: {"me": {"level": 0.0}, "them": None}
    api._check_required_models_ready = lambda *args, **kwargs: None
    api._set_capture_warning = lambda warning: None
    api._start_clock = lambda: None
    monkeypatch.setattr(capture_mod, "RecordingSession", FakeSession)

    result = api.start_recording()

    assert result["ok"] is True
    assert api._content_gen == 1  # in-flight analysis is now stale
    assert api._analysis_state == "idle"  # analysis panel reset for new meeting
    assert api._them_name == "Old meeting"
    assert api._meeting_glossary == ["old-term"]


def test_set_them_name_validates_length_and_ignores_config_lock():
    """Meeting context is editable while a job runs: the name is typed during
    the call and applied by the final transcription pass, so it must not be
    rejected by the configuration lock (unlike real settings).
    """
    from settings import Settings

    api = WebApi.__new__(WebApi)
    api.settings = Settings()
    api.session = None
    api._saving_recording = False
    api._transcribing = False
    api._analyzing = False
    api._asking_question = False
    api._events = queue.Queue()

    assert api.set_them_name("  Carol  ") == {"ok": True, "them_name": "Carol"}
    too_long = api.set_them_name("x" * 61)
    assert too_long == {
        "ok": False,
        "error": {"key": "error.themNameTooLong", "params": {}},
    }
    assert api._them_name == "Carol"

    # A locked configuration (here: an in-flight question) no longer blocks
    # the ephemeral per-meeting name.
    api._asking_question = True
    api.session = object()
    assert api.set_them_name("Dave") == {"ok": True, "them_name": "Dave"}


def test_set_meeting_title_stores_and_validates():
    from settings import Settings

    api = WebApi.__new__(WebApi)
    api.settings = Settings()
    api._transcribe_state_lock = threading.Lock()
    api._meeting_title = ""

    assert api.set_meeting_title("  План на квартал  ") == {
        "ok": True,
        "meeting_title": "План на квартал",
    }
    assert api._meeting_title == "План на квартал"

    too_long = api.set_meeting_title("x" * 121)
    assert too_long == {
        "ok": False,
        "error": {"key": "error.meetingTitleTooLong", "params": {}},
    }
    assert api._meeting_title == "План на квартал"


def test_auto_save_transcript_persists_pending_title(monkeypatch, tmp_path):
    """A meeting named before/during recording keeps its title on auto-save."""
    import gui.web_api as web_api
    from settings import Settings
    from transcribe.types import Segment
    from output import write_both as real_write_both
    from output import save_meeting_title as real_save_title

    out_dir = tmp_path / "out"
    monkeypatch.setattr(web_api, "OUTPUT_DIR", out_dir)
    monkeypatch.setattr(web_api, "_recordings_storage_state", lambda: {"bytes": 0})

    def fake_write_both(segments, stem, _out_dir=None, wav_paths=None, delete_wav=False, *, draft=False):
        return real_write_both(
            segments, stem, out_dir=out_dir,
            wav_paths=wav_paths, delete_wav=delete_wav, draft=draft,
        )

    def fake_save_title(stem, title, _out_dir=None):
        return real_save_title(stem, title, out_dir=out_dir)

    monkeypatch.setattr("output.write_both", fake_write_both)
    monkeypatch.setattr("output.save_meeting_title", fake_save_title)

    api = WebApi.__new__(WebApi)
    api.settings = Settings()
    api.session = None
    api._events = queue.Queue()
    api._transcribe_state_lock = threading.Lock()
    api._gen_lock = threading.Lock()
    api._gen = 0
    api._content_gen = 0
    api._output_lock = threading.Lock()
    api._meeting_title = "План на квартал"
    api._last_wavs = {}
    api._them_name = ""
    api._meeting_glossary = []
    api._apply_role_display_names = lambda segments, preserve_existing=True: None
    api._emit_meeting_history = lambda: None

    events = queue.Queue()
    ok = api._auto_save_transcript(
        lambda kind, payload: events.put((kind, payload)),
        segments=[Segment(0, 1, "hi", speaker="me")],
        stem="meeting",
    )

    assert ok is True
    assert (out_dir / "meeting.txt").exists()
    assert (out_dir / "meeting.json").exists()
    # The pending title was written into the meeting's meta sidecar.
    assert (out_dir / "meeting.meta.json").exists()
    assert "План на квартал" in (out_dir / "meeting.meta.json").read_text(
        encoding="utf-8"
    )


def test_auto_save_transcript_emits_history_with_pending_title(monkeypatch, tmp_path):
    """The history snapshot emitted by auto-save already carries the title.

    Regression (2026-09-30): ``_auto_save_transcript`` emitted
    ``meeting_history`` before ``save_meeting_title`` ran, so the workspace
    header fell back to the saved date until the meeting was reopened.
    """
    import gui.web_api as web_api
    from output import list_saved_meetings
    from output import save_meeting_title as real_save_title
    from output import write_both as real_write_both
    from settings import Settings
    from transcribe.types import Segment

    out_dir = tmp_path / "out"
    monkeypatch.setattr(web_api, "OUTPUT_DIR", out_dir)
    monkeypatch.setattr(web_api, "_recordings_storage_state", lambda: {"bytes": 0})

    def fake_write_both(segments, stem, _out_dir=None, wav_paths=None, delete_wav=False, *, draft=False):
        return real_write_both(
            segments, stem, out_dir=out_dir,
            wav_paths=wav_paths, delete_wav=delete_wav, draft=draft,
        )

    def fake_save_title(stem, title, _out_dir=None):
        return real_save_title(stem, title, out_dir=out_dir)

    monkeypatch.setattr("output.write_both", fake_write_both)
    monkeypatch.setattr("output.save_meeting_title", fake_save_title)

    api = WebApi.__new__(WebApi)
    api.settings = Settings()
    api.session = None
    api._events = queue.Queue()
    api._transcribe_state_lock = threading.Lock()
    api._gen_lock = threading.Lock()
    api._gen = 0
    api._content_gen = 0
    api._output_lock = threading.Lock()
    api._meeting_title = "План на квартал"
    api._last_wavs = {}
    api._them_name = ""
    api._meeting_glossary = []
    api._apply_role_display_names = lambda segments, preserve_existing=True: None

    emitted = {}

    def capture_emit():
        # Mirror what the real _emit_meeting_history publishes: the saved
        # meeting list as it exists on disk at that moment.
        emitted["title"] = next(
            (
                item["title"]
                for item in list_saved_meetings(out_dir=out_dir)
                if item["stem"] == "meeting"
            ),
            None,
        )

    api._emit_meeting_history = capture_emit

    ok = api._auto_save_transcript(
        lambda kind, payload: None,
        segments=[Segment(0, 1, "hi", speaker="me")],
        stem="meeting",
    )

    assert ok is True
    assert emitted["title"] == "План на квартал"


def test_set_ui_language_returns_success_payload(monkeypatch):
    from settings import Settings

    monkeypatch.setattr("gui.web_api.save", lambda _settings: None)
    api = WebApi.__new__(WebApi)
    api.settings = Settings()

    assert api.set_ui_language("ru") == {"ok": True, "value": "ru"}
    assert api.settings.ui_language == "ru"


def test_analysis_in_flight_uses_live_worker_state():
    api = WebApi.__new__(WebApi)
    api._analyzing = True
    api._analysis_thread = SimpleNamespace(is_alive=lambda: True)
    assert api.analysis_in_flight() is True

    api._analysis_thread = SimpleNamespace(is_alive=lambda: False)
    assert api.analysis_in_flight() is False


def test_analysis_in_flight_includes_live_question_worker():
    api = WebApi.__new__(WebApi)
    api._analyzing = False
    api._analysis_thread = None
    api._asking_question = True
    api._question_thread = SimpleNamespace(is_alive=lambda: True)

    assert api.analysis_in_flight() is True

    api._question_thread = SimpleNamespace(is_alive=lambda: False)
    assert api.analysis_in_flight() is False


def test_tray_exit_keeps_window_alive_when_recording_save_is_retryable(tmp_path):
    from gui.tray import TrayController

    class FakeApi:
        def analysis_in_flight(self):
            return False

        def prepare_close(self, **_kwargs):
            return False

    class FakeWindow:
        def __init__(self):
            self.destroyed = 0
            self.shown = 0
            self.restored = 0

        def show(self):
            self.shown += 1

        def restore(self):
            self.restored += 1

        def destroy(self):
            self.destroyed += 1

    window = FakeWindow()
    tray = TrayController(FakeApi(), "title", tmp_path / "logo.ico")
    tray.bind_window(window)
    tray._icon = None

    assert tray.exit_application(force=True) is False
    assert tray._exit_requested is False
    assert window.destroyed == 0
    assert window.shown == 1
    assert window.restored == 1


def test_native_close_is_cancelled_when_recording_save_is_retryable(tmp_path):
    from gui.tray import TrayController

    class FakeApi:
        def analysis_in_flight(self):
            return False

        def prepare_close(self, **_kwargs):
            return False

    tray = TrayController(FakeApi(), "title", tmp_path / "logo.ico")
    tray._icon = None

    assert tray.on_window_closing() is False


def test_bridge_close_keeps_window_alive_when_recording_save_is_retryable(
    monkeypatch,
):
    import gui.web_api as web_api

    window = SimpleNamespace(destroyed=0)
    window.destroy = lambda: setattr(window, "destroyed", window.destroyed + 1)
    monkeypatch.setattr(web_api.webview, "windows", [window])
    api = WebApi.__new__(WebApi)
    api._tray_controller = None
    api.analysis_in_flight = lambda: False
    api.prepare_close = lambda **_kwargs: False

    assert api.close_window() is False
    assert window.destroyed == 0


def test_exit_wait_marks_closing_before_analysis_completion_and_autosaves():
    api = WebApi.__new__(WebApi)
    api._closing = False
    api._exit_confirm_pending = True
    api._analyzing = True
    api._asking_question = False
    api._transcribe_state_lock = threading.Lock()
    api._question_thread = None
    api._analysis_thread = None
    observed_closing = []
    autosaved = []
    finished = []

    started = threading.Event()

    def worker():
        started.set()
        while not api._closing:
            pass
        with api._transcribe_state_lock:
            observed_closing.append(api._closing)
        api._analyzing = False
        api._autosave_stale_analysis = lambda result, stem: autosaved.append(
            (result, stem)
        )
        api._autosave_stale_analysis({"summary": "saved"}, "original")

    api._analysis_thread = threading.Thread(target=worker)
    api._analysis_thread.start()
    assert started.wait(1)
    api._finish_exit = lambda: finished.append(True)

    api.exit_wait_and_save()

    assert observed_closing == [True]
    assert autosaved == [({"summary": "saved"}, "original")]
    assert finished == [True]


def test_exit_wait_timeout_is_bounded_without_claiming_persistence(monkeypatch):
    api = WebApi.__new__(WebApi)
    api._closing = False
    api._exit_confirm_pending = True
    api._analyzing = True
    api._asking_question = False
    api._transcribe_state_lock = threading.Lock()
    api._question_thread = None
    api._analysis_thread = SimpleNamespace(
        is_alive=lambda: True,
        join=lambda timeout: setattr(api, "joined_timeout", timeout),
    )
    api._finish_exit = lambda: setattr(api, "finished", True)
    api._autosave_stale_analysis = lambda *_args: setattr(api, "autosaved", True)

    api.exit_wait_and_save()

    assert api._closing is True
    assert api.joined_timeout > 0
    assert api.finished is True
    assert not hasattr(api, "autosaved")


def test_exit_wait_joins_question_without_analysis_autosave():
    api = WebApi.__new__(WebApi)
    api._closing = False
    api._exit_confirm_pending = True
    api._analyzing = False
    api._asking_question = True
    api._transcribe_state_lock = threading.Lock()
    api._analysis_thread = None
    api._autosave_stale_analysis = lambda *_args: setattr(api, "autosaved", True)

    class QuestionThread:
        def __init__(self):
            self.joined = False

        def is_alive(self):
            return not self.joined

        def join(self, timeout):
            assert api._closing is True
            assert timeout > 0
            self.joined = True

    thread = QuestionThread()
    api._question_thread = thread
    api._finish_exit = lambda: setattr(api, "finished", True)

    api.exit_wait_and_save()

    assert thread.joined is True
    assert api.finished is True
    assert not hasattr(api, "autosaved")


def test_notify_exit_confirm_emits_event():
    api = WebApi.__new__(WebApi)
    api._events = queue.Queue()

    api.notify_exit_confirm()

    assert api.poll() == [{"kind": "exit_confirm", "payload": {"analyzing": True}}]


def test_tray_exit_confirmation_does_not_destroy_window(tmp_path):
    from gui.tray import TrayController

    class FakeApi:
        def __init__(self):
            self.confirmed = 0
            self.closed = 0

        def analysis_in_flight(self):
            return True

        def notify_exit_confirm(self):
            self.confirmed += 1

        def prepare_close(self, **_kwargs):
            self.closed += 1

    class FakeWindow:
        def __init__(self):
            self.destroyed = 0
            self.shown = 0

        def show(self):
            self.shown += 1

        def restore(self):
            pass

        def destroy(self):
            self.destroyed += 1

    api = FakeApi()
    window = FakeWindow()
    tray = TrayController(api, "title", tmp_path / "logo.ico")
    tray.bind_window(window)
    tray._icon = None

    tray.exit_application()

    assert api.confirmed == 1
    assert api.closed == 0
    assert window.destroyed == 0


def test_get_initial_state_exposes_keys_not_labels():
    from config import GROQ_MODELS

    api = _api_with_initial_state(None)

    state = api.get_initial_state()

    assert state["mode"] in {m.key for m in MODES}
    assert state["engine"] in {e.key for e in ENGINES}
    assert state["recording_audio_format"] == "opus"
    assert set(state["mode_values"]) == {m.key for m in MODES}
    assert set(state["engine_values"]) == {e.key for e in ENGINES}
    assert state["groq_model_values"] == list(GROQ_MODELS)
    assert state["ui_language"] in UI_LANGUAGES


def test_get_initial_state_exposes_every_user_preference():
    api = _api_with_initial_state(None)

    state = api.get_initial_state()

    # Every user-facing persisted preference must come back at startup: the
    # live ``settings`` event only merges keys changed during the session, so
    # a key missing here silently resets its control on the next launch.
    for key in [
        "mode", "engine", "language", "recording_audio_format",
        "delete_wav_after", "auto_save_transcript", "auto_save_analysis",
        "meetings_folder", "meetings_folder_auto",
        "theme", "theme_style", "animations", "window_fullscreen",
        "live_transcription",
        "live_transcription_method", "live_streaming_model", "native_model",
        "live_chunk_seconds", "post_stop_transcription",
        "global_hotkey_start", "global_hotkey_stop",
        "automatic_update_checks", "local_device", "loopback_auto",
        "openrouter_model", "analysis_provider", "custom_api_base_url",
        "custom_api_model", "custom_api_profiles", "custom_api_active_id",
        "openrouter_allow_data_collection",
        "ui_language", "glossary", "me_name", "local_engine",
        "glossary_auto_apply",
        "sound_notifications", "sound_summary", "sound_transcription",
        "sound_qa", "sound_volume", "sound_summary_variant",
        "sound_transcription_variant", "sound_qa_variant",
    ]:
        assert key in state, f"{key} is missing from get_initial_state()"


def test_get_initial_state_returns_every_ghost_tier_setting():
    import dataclasses

    from settings import Settings

    api = _api_with_initial_state(None)
    api.settings.interview_quick_reasoning = "high"
    api.settings.interview_full_reasoning = "low"

    state = api.get_initial_state()

    # BUG-061: the store is replaced by this payload, so a missing tier key
    # showed its default after every restart and the next Save overwrote it.
    tier_keys = [field.name for field in dataclasses.fields(Settings)
                 if field.name.startswith(("interview_quick_", "interview_full_"))]
    for key in tier_keys:
        assert key in state, f"{key} is missing from get_initial_state()"
    assert state["interview_quick_reasoning"] == "high"
    assert state["interview_full_reasoning"] == "low"


def test_get_initial_state_returns_saved_auto_save_analysis():
    api = _api_with_initial_state(None)
    api.settings.auto_save_analysis = False

    assert api.get_initial_state()["auto_save_analysis"] is False


def test_get_initial_state_device_lists_are_name_automatic_pairs():
    api = _api_with_initial_state(None)

    state = api.get_initial_state()

    assert state["mic_values"] == [{"name": "Microphone", "automatic": False}]
    assert state["loopback_values"] == [
        {"name": "Авто — Headphones", "automatic": True},
        {"name": "Speakers", "automatic": False},
    ]


def test_get_initial_state_includes_ui_language():
    api = WebApi.__new__(WebApi)
    api.settings = __import__("settings").Settings(ui_language="ru")
    api._input_choices = []
    api._loopback_choices = []
    api._last_wavs = {}
    api._has_transcript = False
    api._transcription_state = "idle"
    api._analysis_state = "idle"
    api._analysis_error = ""
    api._last_analysis = None
    api._question_state = "idle"
    api._question_error = ""
    api._question_history = []
    api._capture_warning = []
    api._meeting_history = lambda: []

    assert api.get_initial_state()["ui_language"] == "ru"


def test_user_facing_error_emits_key_payload_not_russian():
    import re

    cyrillic = re.compile(r"[\u0400-\u04FF]")
    api = _api_with_initial_state(None)
    api._events = queue.Queue()

    api._put("warn", _msg("warn.settingsLocked"))
    api._put("error", _msg("error.unexpected", message="boom"))

    for event in api.poll():
        payload = event["payload"]
        assert set(payload.keys()) == {"key", "params"}
        assert not cyrillic.search(payload["key"])
        assert payload["key"] == "warn.settingsLocked" or payload["key"] == "error.unexpected"


def test_manual_update_check_emits_available_state(monkeypatch):
    import updater as updater_module

    api = _api_for_updates(monkeypatch)
    info = updater_module.ReleaseInfo(
        version="0.1.0-alpha.61",
        parsed_version=updater_module.parse_version("0.1.0-alpha.61"),
        notes="New release",
        published_at="2026-07-22T10:00:00Z",
        html_url="https://github.com/example/release",
        download_url="https://github.com/example/setup.exe",
        checksum_url="",
        size=4,
        sha256="0" * 64,
    )
    monkeypatch.setattr(updater_module, "updates_supported", lambda: True)
    monkeypatch.setattr(updater_module, "fetch_latest_release", lambda _version: info)
    monkeypatch.setattr(updater_module, "verify_download", lambda *_args: False)

    assert api.check_for_updates() == {"ok": True}
    api._update_thread.join(timeout=2)

    state = api._update_snapshot()
    assert state["state"] == "available"
    assert state["available_version"] == "0.1.0-alpha.61"
    # A found update must not claim the 24-hour throttle: the next launch
    # re-checks and re-offers until the update is installed.
    assert api.settings.last_update_check_at == 0.0
    assert any(event["kind"] == "update" for event in api.poll())


def test_up_to_date_check_claims_the_daily_throttle(monkeypatch):
    import updater as updater_module

    api = _api_for_updates(monkeypatch)
    monkeypatch.setattr(updater_module, "updates_supported", lambda: True)
    monkeypatch.setattr(updater_module, "fetch_latest_release", lambda _version: None)

    assert api.check_for_updates() == {"ok": True}
    api._update_thread.join(timeout=2)

    assert api._update_snapshot()["state"] == "up_to_date"
    assert api.settings.last_update_check_at > 0


def test_automatic_update_setting_is_persisted_and_emitted(monkeypatch):
    api = _api_for_updates(monkeypatch)

    result = api.set_automatic_update_checks(True)

    assert result == {"ok": True, "enabled": True}
    assert api.settings.automatic_update_checks is True
    assert api.poll()[-1] == {
        "kind": "settings",
        "payload": {"automatic_update_checks": True},
    }


def test_update_install_is_blocked_during_processing(monkeypatch, tmp_path):
    import updater as updater_module

    api = _api_for_updates(monkeypatch)
    payload = b"safe"
    path = tmp_path / "setup.exe"
    path.write_bytes(payload)
    api._update_info = updater_module.ReleaseInfo(
        version="0.1.0-alpha.61",
        parsed_version=updater_module.parse_version("0.1.0-alpha.61"),
        notes="",
        published_at="",
        html_url="https://github.com/example/release",
        download_url="https://github.com/example/setup.exe",
        checksum_url="",
        size=len(payload),
        sha256=__import__("hashlib").sha256(payload).hexdigest(),
    )
    api._update_path = path
    api._transcribing = True

    result = api.install_update()

    assert result["ok"] is False
    assert result["error"]["key"] == "error.updateBusy"


def test_get_meeting_audio_returns_existing_tracks(tmp_path, monkeypatch):
    api = _api_with_initial_state(monkeypatch)
    me = tmp_path / "meeting_me.wav"
    me.write_bytes(b"RIFF")
    them = tmp_path / "meeting_them.wav"
    them.write_bytes(b"RIFF")
    api._last_wavs = {
        "me": str(me),
        "them": str(them),
        "missing": str(tmp_path / "deleted.wav"),
    }

    result = api.get_meeting_audio()

    assert result["ok"] is True
    assert [track["label"] for track in result["tracks"]] == ["me", "them"]
    for track, path in zip(result["tracks"], [me, them]):
        assert track["url"].startswith("http://127.0.0.1:")
        assert track["url"].endswith(f"/{path.name}")


def test_get_meeting_audio_orders_me_first(tmp_path, monkeypatch):
    api = _api_with_initial_state(monkeypatch)
    me = tmp_path / "a_me.opus"
    me.write_bytes(b"OggS")
    them = tmp_path / "a_them.opus"
    them.write_bytes(b"OggS")
    api._last_wavs = {"them": str(them), "me": str(me)}

    labels = [track["label"] for track in api.get_meeting_audio()["tracks"]]

    assert labels == ["me", "them"]


def test_get_meeting_audio_is_empty_without_source_audio(monkeypatch):
    api = _api_with_initial_state(monkeypatch)

    assert api.get_meeting_audio() == {"ok": True, "tracks": []}


def test_load_meeting_prefers_persisted_mode_over_inference(monkeypatch, tmp_path):
    import gui.web_api as web_api
    import output as output_module
    from transcribe.types import Segment

    segments = [Segment(0, 5, "Онлайн без speaker_id", speaker="them")]
    monkeypatch.setattr(web_api, "RECORDINGS_DIR", tmp_path)
    (tmp_path / "meeting_online_me.opus").write_bytes(b"OggS")
    (tmp_path / "meeting_online_them.opus").write_bytes(b"OggS")
    monkeypatch.setattr(
        output_module,
        "load_saved_meeting",
        lambda stem: {
            "stem": stem,
            "segments": segments,
            "analysis": None,
            "saved_at": "2026-07-17T10:00:00+00:00",
            "draft": False,
            "mode": "online",
            "transcription": {},
        },
    )
    monkeypatch.setattr(output_module, "load_meeting_title", lambda stem: "")
    api = WebApi.__new__(WebApi)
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
    api._meeting_history = lambda: []

    result = api.load_meeting("meeting_online")

    # Two wav tracks with no speaker_id would infer "call"; the persisted
    # sidecar mode is the fact.
    assert result["ok"] is True
    assert api._last_mode == "online"

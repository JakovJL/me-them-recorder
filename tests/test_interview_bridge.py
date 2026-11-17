"""Bridge tests for the interview session lifecycle (INT-001..INT-007).

These exercise the real ``InterviewMixin`` paths through ``WebApi`` — Start
preflight, live-commit hooks, ask/retry/cancel, Stop drain, persistence
failures, and history restore — with a mocked provider transport and the
suite's isolated output directory. No network, no real profile.
"""
from __future__ import annotations

import copy
import queue
import threading
from types import SimpleNamespace

import gui.web_api as web_api
from conftest import DeferredThread, ImmediateThread
from settings import Settings
from transcribe.types import Segment


SNAPSHOT_KEYS = {
    "enabled", "session_id", "active", "profile", "state", "question",
    "submitted_question", "job_id", "draft", "history", "error", "save_error", "tiers", "knowledge",
}

PROFILE = {
    "cv_text": "5 years of API testing",
    "position": "QA engineer",
    "style": "",
    "style_template": "",
    "instructions": "Be concise",
    "language": "auto",
    "english_level": "normal",
    "answer_format": "current",
    "full_mode": "auto_continue",
    "experience_gap": "approach",
}


def _settings(**over) -> Settings:
    base = {
        "mode": "call",
        "engine": "nemotron",
        "live_transcription": True,
        "interview_enabled": True,
        "interview_profile": dict(PROFILE),
        "analysis_provider": "custom",
        "custom_api_base_url": "http://localhost:1234/v1",
        "custom_api_model": "test-model",
    }
    base.update(over)
    return Settings(**base)


def _make_api(monkeypatch, **over):
    api = web_api.WebApi.__new__(web_api.WebApi)
    settings_over = over.pop("settings_over", {})
    api.settings = _settings(**settings_over)
    if settings_over.get("interview_full_autostart") is False:
        # What loading such a settings file gives this profile.
        api.settings.interview_profile = {**api.settings.interview_profile, "full_mode": "standalone"}
    api.session = over.get("session", None)
    api._saving_recording = False
    api._transcribing = False
    api._batch_running = False
    api._analyzing = False
    api._asking_question = False
    api._transcribe_state_lock = threading.Lock()
    api._gen_lock = threading.Lock()
    api._gen = 0
    api._content_gen = 0
    api._output_lock = threading.Lock()
    api._events = queue.Queue()
    api._live_segments = []
    api._live_segments_lock = threading.Lock()
    api._live_gen = 0
    api._live_running = False
    api._live_attempted = False
    api._openrouter_key = ""
    api._groq_key = ""
    api._cerebras_key = ""
    api._custom_api_key = "sk-secret-xyz"
    api._openrouter_models_cache = None
    api._custom_models_cache = []
    api._last_stem = ""
    api._loaded_stem = None
    api._last_segments = []
    api._local_setup_thread = None
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)
    return api


def _begin_session(api, stem="meeting_2026-10-07_12-00-00"):
    api._live_gen = 1
    api._interview_handle_start_begin(stem)
    return stem


def _commit(api, stem, segments, generation=1):
    api._live_segments = list(segments)
    api._interview_on_live_commit(stem, generation)


def _fake_result(answer="I ran contract tests.", details="Postman first."):
    return {
        "answer": answer,
        "details": details,
        "model": "test-model",
        "requested_model": "test-model",
        "provider": "custom",
        "usage": {"prompt_tokens": 10, "completion_tokens": 5},
    }


def _install_fake(monkeypatch, seen=None, fail_first=0):
    calls = {"n": 0}

    def fake(segments, profile, history, question, **kwargs):
        calls["n"] += 1
        if seen is not None:
            seen.append({
                "segments": copy.deepcopy(segments),
                "history": copy.deepcopy(history),
                "question": question,
                "kwargs": kwargs,
            })
        if calls["n"] <= fail_first:
            from analysis.core import AnalysisError

            raise AnalysisError("boom")
        on_delta = kwargs.get("on_delta")
        if on_delta is not None:
            on_delta({"answer": "partial", "details": ""})
            on_delta({"answer": "I ran contract tests.", "details": "Postman first."})
        return _fake_result()

    monkeypatch.setattr(
        "analysis.interview.generate_interview_answer", fake
    )
    return calls


def _segs(*items):
    return [
        Segment(start, end, text, speaker=speaker)
        for start, end, text, speaker in items
    ]


def _drain(api):
    return api.poll()


def test_disabled_interview_still_protects_unsaved_previous_session(monkeypatch):
    api = _make_api(monkeypatch)
    stem = _begin_session(api)
    _commit(api, stem, _segs((0, 1, "Tell me about CI.", "them")))
    api.settings.interview_enabled = False
    api._interview_dirty = True
    def fail(*args, **kwargs):
        raise OSError("Disk unavailable")
    monkeypatch.setattr("output.write_interview_session", fail)
    assert api._interview_check_start()["key"] == "error.interviewSaveFailed"
    assert api.get_interview_session()["session"]["session_id"] == stem


def test_ordinary_start_clears_previous_interview_view(monkeypatch):
    api = _make_api(monkeypatch)
    _begin_session(api)
    api._interview_history = [{"question": "Old question", "answer": "Old answer"}]
    api._interview_handle_stop_begin(api._interview_session_id)
    api.settings.interview_enabled = False
    api._interview_handle_start_begin("ordinary")
    snapshot = api.get_interview_session()["session"]
    assert snapshot["session_id"] == ""
    assert snapshot["history"] == []
    assert snapshot["active"] is False


def test_start_refuses_invalid_persisted_preparation(monkeypatch):
    api = _make_api(monkeypatch, settings_over={"interview_profile": dict(PROFILE, cv_text="x" * 40001)})
    assert api._interview_check_start()["key"] == "error.interviewCvTooLong"


def test_click_snapshot_includes_commit_whose_archive_hook_is_pending(monkeypatch):
    api = _make_api(monkeypatch)
    stem = _begin_session(api)
    _commit(api, stem, _segs((0, 1, "How did you test?", "them")))
    # Recognition committed another turn, but its archive callback has not
    # acquired the interview lock yet when the user requests a suggestion.
    api._live_segments.extend(_segs((2, 3, "I used Postman.", "me"), (4, 5, "Why C#?", "them")))
    seen = []
    _install_fake(monkeypatch, seen)
    assert api.ask_interview_answer()["ok"] is True
    # Ordinary request sends no explicit question: the model infers the
    # latest request from the frozen conversation in the same one call.
    assert seen[0]["question"] == ""
    assert [seg.text for seg in seen[0]["segments"]] == ["How did you test?", "I used Postman.", "Why C#?"]
    # The selected block is retained as submitted/history metadata.
    session = api.get_interview_session()["session"]
    assert session["submitted_question"] == "Why C#?"
    assert session["history"][-1]["question"] == "Why C#?"


# -- public contract ----------------------------------------------------------


def test_snapshot_shape_and_control_events(monkeypatch):
    api = _make_api(monkeypatch)
    reply = api.get_interview_session()
    assert reply["ok"] is True
    assert set(reply["session"]) == SNAPSHOT_KEYS
    assert reply["session"]["draft"] == {"answer": "", "details": ""}
    assert reply["session"]["profile"] == PROFILE
    assert "sk-secret-xyz" not in str(reply["session"])
    for name in ("interview_session", "interview_delta", "interview_question"):
        assert name in web_api.transcription_control_events


def test_set_profile_validation_preserves_config(monkeypatch):
    api = _make_api(monkeypatch)
    bad = dict(PROFILE, cv_text="x" * 40001)
    reply = api.set_interview_profile(bad, True)
    assert reply["ok"] is False
    assert reply["error"] == {"key": "error.interviewCvTooLong", "params": {"max": 40000}}
    assert api.settings.interview_profile == PROFILE
    reply = api.set_interview_profile(dict(PROFILE, language="xx"), True)
    assert reply["ok"] is False
    assert reply["error"]["key"] == "error.interviewLanguageUnsupported"
    assert api.settings.interview_profile["language"] == "auto"
    reply = api.set_interview_profile(
        dict(PROFILE, position="Senior QA"), True
    )
    assert reply["ok"] is True
    assert api.settings.interview_profile["position"] == "Senior QA"


def test_enabled_switch_locked_while_recording_but_text_is_not(monkeypatch):
    api = _make_api(monkeypatch)
    stem = _begin_session(api)
    api.session = SimpleNamespace()
    reply = api.set_interview_profile(dict(PROFILE), False)
    assert reply["ok"] is False
    assert reply["error"]["key"] == "warn.settingsLocked"
    assert api.settings.interview_enabled is True
    reply = api.set_interview_profile(dict(PROFILE, position="Next"), True)
    assert reply["ok"] is True
    assert api.settings.interview_profile["position"] == "Next"
    # The live session keeps its frozen snapshot, not the edited text.
    frozen = api.get_interview_session()["session"]
    assert frozen["session_id"] == stem
    assert frozen["profile"]["position"] == "QA engineer"


def test_start_preflight_needs_call_live(monkeypatch):
    api = _make_api(monkeypatch)
    assert api._interview_check_start() is None
    api.settings.mode = "room"
    assert api._interview_check_start()["key"] == "error.interviewNeedsCall"
    api.settings.mode = "call"
    api.settings.live_transcription = False
    assert api._interview_check_start()["key"] == "error.interviewNeedsLive"
    api.settings.live_transcription = True
    # Preflight never mutates recording config.
    assert api.settings.mode == "call"
    assert api._interview_check_start() is None
    # Disabled interview skips every check.
    api.settings.interview_enabled = False
    api.settings.mode = "room"
    assert api._interview_check_start() is None


def test_start_skips_interview_silently_off_nemotron(monkeypatch):
    # Interview is a Nemotron-only scenario: every other engine neither
    # blocks Start nor opens a session (the setup row is hidden there too,
    # so a stale enabled flag must not trap the user).
    api = _make_api(monkeypatch, settings_over={"engine": "native"})
    assert api._interview_check_start() is None
    _begin_session(api, "meeting_2026-10-07_15-00-00")
    frozen = api.get_interview_session()["session"]
    assert frozen["active"] is False
    assert frozen["session_id"] == ""
    assert frozen["enabled"] is True


def test_missing_key_rejects_ask_not_preflight(monkeypatch):
    api = _make_api(monkeypatch, settings_over={
        "analysis_provider": "openrouter",
    })
    api._openrouter_key = ""
    assert api._interview_check_start() is None
    stem = _begin_session(api)
    _commit(api, stem, _segs((4, 5, "How did you test?", "them")))
    reply = api.ask_interview_answer()
    assert reply["ok"] is False
    assert reply["error"]["key"] == "error.noOpenrouterKey"


# -- full dialogue, frozen snapshots -------------------------------------------


def test_full_dialogue_after_six_suggestions_keeps_everything(monkeypatch):
    seen = []
    _install_fake(monkeypatch, seen)
    api = _make_api(monkeypatch)
    stem = _begin_session(api)
    dialogue = _segs(
        (0, 1, "How did you test the API?", "them"),
        (2, 3, "We used Postman at first.", "me"),
        (4, 5, "Why did you move to C#?", "them"),
    )
    _commit(api, stem, dialogue)
    history = [
        {"question": f"Q{i}", "answer": f"A{i}", "details": f"D{i}",
         "model": "m", "model_name": "m", "provider": "custom",
         "usage": None, "id": f"x#{i}", "created_at": 1.0,
         "segments_count": 1, "snapshot_end": 1.0}
        for i in range(7)
    ]
    api._interview_history = copy.deepcopy(history)
    reply = api.ask_interview_answer()
    assert reply["ok"] is True
    assert len(seen) == 1
    # Ordinary request: no explicit question reaches the provider; the full
    # frozen dialogue does, in the same single call.
    assert seen[0]["question"] == ""
    # No history[-6:] truncation: all seven prior suggestions are sent.
    assert len(seen[0]["history"]) == 7
    assert seen[0]["history"][0]["question"] == "Q0"
    # The candidate's real answer travels as dialogue, not as a suggestion.
    texts = [seg.text for seg in seen[0]["segments"]]
    assert "We used Postman at first." in texts
    assert len(seen[0]["segments"]) == 3
    # Completion appends exactly one flat entry; no key material in it.
    session = api.get_interview_session()["session"]
    assert len(session["history"]) == 8
    entry = session["history"][-1]
    assert entry["question"] == "Why did you move to C#?"
    assert entry["answer"] == "I ran contract tests."
    assert entry["segments_count"] == 3
    assert "sk-secret-xyz" not in str(session)


def test_duplicate_submission_admits_one_job(monkeypatch):
    started = []

    class CountingThread(DeferredThread):
        def __init__(self, target, **kwargs):
            super().__init__(target, **kwargs)
            started.append(target)

    api = _make_api(monkeypatch)
    monkeypatch.setattr(web_api.threading, "Thread", CountingThread)
    stem = _begin_session(api)
    _commit(api, stem, _segs((4, 5, "Why C#?", "them")))
    first = api.ask_interview_answer()
    assert first["ok"] is True
    second = api.ask_interview_answer()
    assert second["ok"] is False
    assert second["error"]["key"] == "error.waitCurrentOp"
    assert len(started) == 1
    assert second["session"]["job_id"] == first["job_id"]


def test_request_snapshot_frozen_while_speech_advances(monkeypatch):
    seen = []
    _install_fake(monkeypatch, seen)
    api = _make_api(monkeypatch)
    stem = _begin_session(api)
    _commit(api, stem, _segs((4, 5, "Why C#?", "them")))
    assert api.ask_interview_answer()["ok"] is True
    assert seen[0]["question"] == ""
    assert api.get_interview_session()["session"]["history"][-1]["question"] == "Why C#?"
    # New interviewer speech lands after admission: current job is unaffected,
    # the next request sees it.
    _commit(api, stem, _segs(
        (4, 5, "Why C#?", "them"),
        (6, 7, "And what about load testing?", "them"),
    ))
    assert api.get_interview_session()["session"]["question"] == (
        "Why C#? And what about load testing?"
    )
    assert api.ask_interview_answer()["ok"] is True
    assert seen[1]["question"] == ""
    assert api.get_interview_session()["session"]["history"][-1]["question"] == (
        "Why C#? And what about load testing?"
    )
    assert len(seen[1]["segments"]) == 2


def test_edited_question_freezes_request(monkeypatch):
    seen = []
    _install_fake(monkeypatch, seen)
    api = _make_api(monkeypatch)
    stem = _begin_session(api)
    _commit(api, stem, _segs((4, 5, "Why C#?", "them")))
    assert api.ask_interview_answer("Why C#, exactly?")["ok"] is True
    session = api.get_interview_session()["session"]
    assert seen[0]["question"] == "Why C#, exactly?"
    assert session["history"][-1]["question"] == "Why C#, exactly?"
    # Later speech never rewrites the frozen entry.
    _commit(api, stem, _segs(
        (4, 5, "Why C#?", "them"),
        (6, 7, "Something else", "them"),
    ))
    assert api.get_interview_session()["session"]["history"][-1]["question"] == (
        "Why C#, exactly?"
    )


class RecordingThread(DeferredThread):
    """Hold the worker target so the test can finish it late (stale)."""

    held: list = []

    def __init__(self, target, **kwargs):
        super().__init__(target, **kwargs)
        RecordingThread.held.append(target)


def test_stale_worker_after_cancel_cannot_publish(monkeypatch):
    _install_fake(monkeypatch)
    api = _make_api(monkeypatch)
    RecordingThread.held = []
    monkeypatch.setattr(web_api.threading, "Thread", RecordingThread)
    stem = _begin_session(api)
    _commit(api, stem, _segs((4, 5, "Why C#?", "them")))
    assert api.ask_interview_answer()["ok"] is True
    assert len(RecordingThread.held) == 1
    cancelled = api.cancel_interview_answer()
    assert cancelled["ok"] is True
    assert cancelled["cancelled"] is True
    assert cancelled["session"]["state"] == "idle"
    # The stale job finishes after cancel: nothing appends, slot stays idle.
    RecordingThread.held[0]()
    session = api.get_interview_session()["session"]
    assert session["history"] == []
    assert session["state"] == "idle"
    # The slot is free immediately: a fresh ask is admitted.
    assert api.ask_interview_answer()["ok"] is True


def test_new_start_invalidates_previous_job(monkeypatch):
    _install_fake(monkeypatch)
    api = _make_api(monkeypatch)
    RecordingThread.held = []
    monkeypatch.setattr(web_api.threading, "Thread", RecordingThread)
    stem1 = _begin_session(api, "stem-one")
    _commit(api, stem1, _segs((1, 2, "First?", "them")))
    assert api.ask_interview_answer()["ok"] is True
    _begin_session(api, "stem-two")
    RecordingThread.held[0]()
    session = api.get_interview_session()["session"]
    assert session["session_id"] == "stem-two"
    assert session["history"] == []


def test_frozen_retry_reuses_snapshot(monkeypatch):
    seen = []
    _install_fake(monkeypatch, seen, fail_first=1)
    api = _make_api(monkeypatch)
    stem = _begin_session(api)
    _commit(api, stem, _segs((4, 5, "Why C#?", "them")))
    failed = api.ask_interview_answer()
    assert failed["ok"] is True  # admission ok; generation fails in-band
    session = api.get_interview_session()["session"]
    assert session["state"] == "error"
    assert session["history"] == []
    _commit(api, stem, _segs(
        (4, 5, "Why C#?", "them"),
        (6, 7, "New talk", "them"),
    ))
    retry = api.retry_interview_answer()
    assert retry["ok"] is True
    # Retry replays the frozen first snapshot (automatic mode, same speech),
    # not the newer speech.
    assert seen[1]["question"] == ""
    assert len(seen[1]["segments"]) == 1
    assert api._interview_retry["question_override"] is False
    assert api.get_interview_session()["session"]["history"][-1]["question"] == "Why C#?"
    assert api.get_interview_session()["session"]["state"] == "ready"


def test_ask_after_stop_refused_and_retry_needs_session(monkeypatch):
    _install_fake(monkeypatch)
    api = _make_api(monkeypatch)
    stem = _begin_session(api)
    _commit(api, stem, _segs((4, 5, "Why C#?", "them")))
    api._interview_handle_stop_begin(stem)
    api._interview_handle_stop_archive(stem, list(api._live_segments))
    reply = api.ask_interview_answer()
    assert reply["ok"] is False
    assert reply["error"]["key"] == "error.interviewNotRecording"
    # Completed history stays readable after Stop.
    assert len(reply["session"]["history"]) == 0
    assert reply["session"]["active"] is False


# -- Stop drain, persistence, restore ------------------------------------------


def test_stop_archives_final_drain_to_sidecar(monkeypatch, isolated_output_dir):
    _install_fake(monkeypatch)
    api = _make_api(monkeypatch)
    stem = "meeting_2026-10-07_12-00-00"
    _begin_session(api, stem)
    draft = _segs(
        (0, 1, "How did you test?", "them"),
        (2, 3, "With Postman.", "me"),
        (4, 5, "Why move?", "them"),
    )
    _commit(api, stem, draft)
    assert api.ask_interview_answer()["ok"] is True
    api._interview_handle_stop_begin(stem)
    api._interview_handle_stop_archive(stem, draft)
    path = isolated_output_dir / f"{stem}.interview.json"
    assert path.is_file()
    import json

    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["version"] == 1
    assert len(payload["history"]) == 1
    assert len(payload["segments"]) == 3
    assert "sk-secret-xyz" not in path.read_text(encoding="utf-8")
    session = api.get_interview_session()["session"]
    assert session["active"] is False
    assert session["state"] == "ready"


def test_persistence_failure_blocks_start_load_exit_and_keeps_ram(monkeypatch):
    api = _make_api(monkeypatch)
    stem = _begin_session(api)
    _commit(api, stem, _segs((4, 5, "Why C#?", "them")))

    import output as output_module

    def boom(stem_arg, session, out_dir=None):
        raise OSError("disk full")

    monkeypatch.setattr(output_module, "write_interview_session", boom)
    api._interview_save_locked(force=True)
    session = api.get_interview_session()["session"]
    assert session["save_error"]["key"] == "error.interviewSaveFailed"
    # RAM is intact.
    assert len(api._interview_segments) == 1
    # New Start is refused without losing the old session.
    blocked = api._interview_check_start()
    assert blocked is not None
    assert blocked["key"] == "error.interviewSaveFailed"
    assert api._interview_session_id == stem
    # Opening another meeting is refused the same way.
    assert api._interview_check_switch_for_load() is not None
    # Exit is refused so the RAM session is not silently lost.
    assert api._interview_handle_prepare_close() is False


def test_restore_valid_and_malformed_sidecar(monkeypatch, isolated_output_dir):
    from output import write_interview_session

    stem = "meeting_2026-10-07_12-00-00"
    # NOTE: the suite output redirect does not wrap the interview sidecar
    # helpers, so the directory stays explicit here (as the bridge does).
    write_interview_session(stem, {
        "profile": dict(PROFILE),
        "segments": [
            {"start": 0.0, "end": 1.0, "speaker": "them",
             "speaker_name": None, "speaker_id": None, "text": "First?",
             "confidence": None, "language": None},
            {"start": 2.0, "end": 3.0, "speaker": "me",
             "speaker_name": None, "speaker_id": None, "text": "I used Postman.",
             "confidence": None, "language": None},
            {"start": 4.0, "end": 5.0, "speaker": "them",
             "speaker_name": None, "speaker_id": None, "text": "Why C#?",
             "confidence": None, "language": None},
        ],
        "history": [{
            "question": "First?", "answer": "A", "details": "D", "model": "m",
            "model_name": "m", "usage": None, "id": "x#1", "created_at": 1.0,
            "segments_count": 2, "snapshot_end": 3.0,
        }],
    }, out_dir=isolated_output_dir)
    api = _make_api(monkeypatch)
    api._interview_ensure()
    with api._interview_lock:
        api._interview_restore_for_stem(stem)
    session = api.get_interview_session()["session"]
    assert session["session_id"] == stem
    assert session["active"] is False
    assert len(session["history"]) == 1
    assert session["question"] == "Why C#?"
    assert session["profile"]["position"] == "QA engineer"

    bad_stem = "meeting_2026-10-07_13-00-00"
    (isolated_output_dir / f"{bad_stem}.interview.json").write_text(
        "{not json", encoding="utf-8"
    )
    api2 = _make_api(monkeypatch)
    api2._interview_ensure()
    with api2._interview_lock:
        api2._interview_restore_for_stem(bad_stem)  # must not raise
    events = api2.poll()
    assert any(e["kind"] == "warn" for e in events)
    reset = api2.get_interview_session()["session"]
    assert reset["session_id"] == ""
    assert reset["history"] == []
    # Prep config survives the reset.
    assert api2.settings.interview_enabled is True


def test_hooks_ignore_stale_stem_generation_and_tails(monkeypatch):
    api = _make_api(monkeypatch)
    stem = _begin_session(api)
    api._live_gen = 7
    fresh = _segs((1, 2, "Fresh?", "them"))
    api._live_segments = list(fresh)
    # Old worker (previous generation) must not pollute the archive.
    api._interview_on_live_commit(stem, 6)
    assert api._interview_segments == []
    # Wrong stem is ignored too.
    api._interview_on_live_commit("other-stem", 7)
    assert api._interview_segments == []
    # Matching hook archives committed segments only.
    api._interview_on_live_commit(stem, 7)
    assert [s.text for s in api._interview_segments] == ["Fresh?"]
    assert api.get_interview_session()["session"]["question"] == "Fresh?"


def test_delta_throttle_and_forced_frames(monkeypatch):
    api = _make_api(monkeypatch)
    _begin_session(api)
    api._interview_ensure()
    with api._interview_lock:
        api._interview_draft = {"answer": "a", "details": ""}
        api._interview_emit_delta_locked()
        api._interview_emit_delta_locked()
    kinds = [e["kind"] for e in _drain(api)]
    assert kinds.count("interview_delta") == 1
    with api._interview_lock:
        api._interview_emit_delta_locked(force=True)
    second = _drain(api)
    assert [e["kind"] for e in second] == ["interview_delta"]
    assert set(second[0]["payload"]["draft"]) == {"answer", "details"}


def test_delete_discards_session_only_after_success(monkeypatch, isolated_output_dir):
    from output import write_both, write_interview_session

    stem = "meeting_2026-10-07_12-00-00"
    write_both([Segment(0, 1, "hi", speaker="me")], stem)
    # Explicit dir: the suite redirect does not wrap the interview sidecar.
    write_interview_session(stem, {
        "profile": dict(PROFILE), "segments": [], "history": [],
    }, out_dir=isolated_output_dir)
    api = _make_api(monkeypatch)
    api._last_stem = stem
    api._last_segments = [Segment(0, 1, "hi", speaker="me")]
    api._last_segments_raw = []
    api._last_transcript_is_draft = False
    api._transcript_content_dirty = False
    api._meeting_speaker_names = {}
    api._loaded_stem = None
    api._has_transcript = True
    api._last_analysis = None
    api._analysis_state = "idle"
    api._analysis_error = ""
    api._analysis_saved = False
    api._question_state = "idle"
    api._question_error = ""
    api._question_history = []
    _begin_session(api, stem)
    assert api.delete_meeting("missing-stem")["ok"] is False
    # Failed delete keeps the RAM session.
    assert api._interview_session_id == stem
    assert api.delete_meeting(stem)["ok"] is True
    assert api._interview_session_id == ""
    assert not (isolated_output_dir / f"{stem}.interview.json").exists()
    # Enabled/prep config survives the delete.
    assert api.settings.interview_enabled is True
    assert api.settings.interview_profile["position"] == "QA engineer"


def test_interview_error_mapping_uses_stable_keys(monkeypatch):
    from analysis.core import AnalysisTruncatedError
    from analysis.interview import InterviewContextError
    from gui.webapi.interview import _interview_error_for

    assert _interview_error_for(AnalysisTruncatedError("cut"))["key"] == (
        "error.analysisResponseTruncated"
    )
    assert _interview_error_for(InterviewContextError("too big"))["key"] == (
        "error.interviewContextTooLarge"
    )


def test_empty_question_rejected_with_frozen_state_kept(monkeypatch):
    _install_fake(monkeypatch)
    api = _make_api(monkeypatch)
    stem = _begin_session(api)
    _commit(api, stem, _segs((2, 3, "I did X.", "me")))
    reply = api.ask_interview_answer()
    assert reply["ok"] is False
    assert reply["error"]["key"] == "error.interviewNoQuestion"
    # The question text is not lost: typing it manually still works.
    assert api.ask_interview_answer("Typed question?")["ok"] is True


def test_live_interviewer_tail_can_be_sent_without_becoming_archived(
    monkeypatch, isolated_output_dir,
):
    seen = []
    _install_fake(monkeypatch, seen)
    api = _make_api(monkeypatch)
    stem = _begin_session(api)
    draft = {
        "start": 2.0,
        "speaker": "them",
        "text": "Tell me about the API tests",
    }
    api._interview_note_live_delta(
        {"generation": 1, "stream": "them", "unstable": draft}, 1
    )

    reply = api.ask_interview_answer()

    assert reply["ok"] is True
    assert seen[0]["question"] == "", "automatic mode remains one provider request"
    assert seen[0]["segments"][-1].speaker == "them"
    assert seen[0]["segments"][-1].text == draft["text"]
    assert seen[0]["segments"][-1].provisional is True
    session = api.get_interview_session()["session"]
    assert session["history"][-1]["question"] == draft["text"]
    import json

    payload = json.loads(
        (isolated_output_dir / f"{stem}.interview.json").read_text(encoding="utf-8")
    )
    assert payload["segments"] == [], "the unstable tail must never enter the archive"


def test_live_interviewer_tail_is_frozen_for_retry(monkeypatch):
    seen = []
    _install_fake(monkeypatch, seen, fail_first=1)
    api = _make_api(monkeypatch)
    stem = _begin_session(api)
    api._interview_note_live_delta(
        {
            "generation": 1, "stream": "them",
            "unstable": {"start": 2.0, "speaker": "them", "text": "First draft"},
        },
        1,
    )

    assert api.ask_interview_answer()["ok"] is True
    api._interview_note_live_delta(
        {
            "generation": 1, "stream": "them",
            "unstable": {"start": 4.0, "speaker": "them", "text": "Later draft"},
        },
        1,
    )
    assert api.retry_interview_answer()["ok"] is True

    assert [segment.text for segment in seen[0]["segments"]] == ["First draft"]
    assert [segment.text for segment in seen[1]["segments"]] == ["First draft"]
    assert api._interview_segments == [], "retry drafts are still request-only"


def test_automatic_long_them_block_needs_no_manual_clarification(monkeypatch):
    seen = []
    calls = _install_fake(monkeypatch, seen)
    api = _make_api(monkeypatch)
    stem = _begin_session(api)
    long_block = "Tell me in detail about your load-testing experience; " * 120
    assert len(long_block) > 4000
    _commit(api, stem, _segs((0, 60, long_block, "them")))
    reply = api.ask_interview_answer()
    assert reply["ok"] is True
    # Exactly one provider request for the press, with no explicit question.
    assert calls["n"] == 1
    assert seen[0]["question"] == ""
    assert seen[0]["segments"][0].text == long_block
    session = api.get_interview_session()["session"]
    assert session["submitted_question"] == long_block.strip()
    assert session["history"][-1]["question"] == long_block.strip()


def test_manual_override_frozen_retry_replays_manual_text(monkeypatch):
    seen = []
    _install_fake(monkeypatch, seen, fail_first=1)
    api = _make_api(monkeypatch)
    stem = _begin_session(api)
    _commit(api, stem, _segs((4, 5, "Why C#?", "them")))
    failed = api.ask_interview_answer("Why C#, exactly?")
    assert failed["ok"] is True  # admission ok; generation fails in-band
    assert api.get_interview_session()["session"]["state"] == "error"
    _commit(api, stem, _segs(
        (4, 5, "Why C#?", "them"),
        (6, 7, "New talk", "them"),
    ))
    assert api.retry_interview_answer()["ok"] is True
    # Manual mode survives the frozen snapshot: same text, same speech.
    assert seen[1]["question"] == "Why C#, exactly?"
    assert len(seen[1]["segments"]) == 1
    assert api._interview_retry["question_override"] is True
    session = api.get_interview_session()["session"]
    assert session["history"][-1]["question"] == "Why C#, exactly?"
    assert session["state"] == "ready"


# -- answer-style templates (alpha.351) ------------------------------------------


def test_style_templates_persist_immediately_and_emit_settings(monkeypatch):
    api = _make_api(monkeypatch)
    monkeypatch.setattr(api, "_persist_settings", lambda: True)
    reply = api.set_interview_style_templates([{"id": "mine", "name": " Mine ", "text": "Short."}])
    assert reply == {"ok": True, "templates": [{"id": "mine", "name": "Mine", "text": "Short."}]}
    assert api.settings.interview_style_templates == reply["templates"]
    events = [event for event in api.poll() if event["kind"] == "settings"]
    assert events[-1]["payload"] == {"interview_style_templates": reply["templates"]}


def test_style_templates_reject_garbage_and_roll_back_on_save_failure(monkeypatch):
    api = _make_api(monkeypatch)
    api.settings.interview_style_templates = [{"id": "keep", "name": "Keep", "text": ""}]
    bad = api.set_interview_style_templates([{"id": "Bad Id", "name": "x"}])
    assert bad["ok"] is False and bad["error"]["key"] == "error.interviewTemplateInvalid"
    assert api.settings.interview_style_templates == [{"id": "keep", "name": "Keep", "text": ""}]
    monkeypatch.setattr(api, "_persist_settings", lambda: False)
    failed = api.set_interview_style_templates([{"id": "new", "name": "New", "text": ""}])
    assert failed["ok"] is False
    assert api.settings.interview_style_templates == [{"id": "keep", "name": "Keep", "text": ""}]

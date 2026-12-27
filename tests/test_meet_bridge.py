"""Meet auto-record bridge: start token, claim, discard, rules, link (MEET-001…006).

Runs the real ``MeetAutoMixin`` through ``WebApi`` with a fake capture
session, injected microphone presence and Meet identification, and the
suite's isolated output directory. No registry, window or network access.
"""
from __future__ import annotations

import logging
import queue
import threading
from types import SimpleNamespace

import pytest

import gui.webapi.meet_auto as meet_mod
from gui.web_api import DeviceChoice, WebApi
from meet_auto.identify import MeetCall
from settings import Settings

EDGE = frozenset({"msedge.exe"})
NONE = frozenset()
_NATIVE_IO_THREAD = threading.Thread
CALL = MeetCall("aqg-tvmq-bjs", "SECRET-TITLE", "msedge.exe")


class FakeSession:
    state = SimpleNamespace(name="RECORDING")
    elapsed_value = 5.0

    def __init__(self, **kwargs):
        self.stopped = False

    def start(self):
        pass

    def stop(self):
        self.stopped = True

    def elapsed(self):
        return FakeSession.elapsed_value


class FakeThread:
    started = []

    def __init__(self, target=None, args=(), name="", daemon=None):
        self.name = name

    def start(self):
        FakeThread.started.append(self.name)

    def is_alive(self):
        return True


@pytest.fixture
def api(monkeypatch):
    import audio.capture as capture_mod
    from audio.devices import DeviceInfo

    app = WebApi.__new__(WebApi)
    app.settings = Settings(mode="call", engine="groq", live_transcription=False,
                            loopback_auto=False, auto_save_transcript=False,
                            meet_engine="sidebar")
    # Groq keeps these tests off local models; a cloud capture needs its key.
    app._groq_key = "test-key"
    app.session = None
    app._events = queue.Queue()
    app._transcribe_state_lock = threading.Lock()
    app._gen_lock = threading.Lock()
    app._output_lock = threading.Lock()
    app._live_segments_lock = threading.Lock()
    app._live_segments = []
    app._live_gen = 0
    app._gen = 0
    app._content_gen = 0
    app._loaded_stem = None
    app._last_stem = ""
    app._last_mode = "call"
    app._last_wavs = {}
    app._last_segments = []
    app._meeting_title = ""
    app._them_name = ""
    app._transcribing = False
    app._saving_recording = False
    app._batch_running = False
    app._analyzing = False
    app._closing = False
    mic = DeviceInfo(1, "Mic", "WASAPI", 1, 0, 48000.0)
    loopback = DeviceInfo(2, "Output", "PyAudioWPatch", 2, 0, 48000.0, True)
    app._input_choices = [DeviceChoice(mic.label, mic)]
    app._loopback_choices = [DeviceChoice(loopback.label, loopback)]
    app.get_local_setup_plan = lambda *a: {"supported": False, "ready": True}
    app._check_required_models_ready = lambda *a, **kw: None
    app._channel_health = lambda session: {"mode": "call", "me": None, "them": None}
    app._set_capture_warning = lambda warning: None
    app._start_clock = lambda: None
    app._stop_live_worker = lambda: None
    monkeypatch.setattr(capture_mod, "RecordingSession", FakeSession)
    FakeSession.elapsed_value = 5.0
    app._meet_ensure()
    app.sent = []
    app.set_window_event_dispatcher(lambda name, detail: app.sent.append((name, detail)))
    app.presence = NONE
    app.call = CALL
    app.now = 100.0
    app._meet_presence = lambda: app.presence
    app._meet_identify = lambda _b: app.call
    app._meet_clock = lambda: app.now
    return app


def events(app, kind):
    found = []
    while True:
        try:
            item = app._events.get_nowait()
        except queue.Empty:
            return found
        if item[0] == kind:
            found.append(item[1])


def join_call(app):
    """First tick with no call, then the browser grabs the mic."""
    app._meet_tick()
    app.now += 2
    app.presence = EDGE
    app._meet_tick()
    name, detail = app.sent[-1]
    assert name == "meet-start"
    return detail


def start_and_claim(app):
    detail = join_call(app)
    assert app.start_recording()["ok"]
    assert app.claim_meet_session(detail["token"])["ok"]
    return detail


def test_off_reads_nothing_and_starts_no_thread(api, monkeypatch):
    api._meet_presence = lambda: pytest.fail("presence read while off")
    monkeypatch.setattr(meet_mod.threading, "Thread", FakeThread)
    FakeThread.started = []
    api._meet_startup()
    assert FakeThread.started == []
    state = api.get_meet_auto_state()
    assert state["available"] is None and state["settings"]["enabled"] is False


def test_switching_on_and_off_controls_the_watch_thread(api, monkeypatch):
    monkeypatch.setattr(meet_mod.threading, "Thread", FakeThread)
    FakeThread.started = []
    reply = api.set_meet_auto_settings({"enabled": True})
    assert reply["settings"]["enabled"] is True and FakeThread.started == ["meet-auto"]
    reply = api.set_meet_auto_settings({"enabled": False})
    assert reply["settings"]["enabled"] is False
    assert api._meet_stop_event.is_set()


def test_invalid_settings_patch_is_rejected(api):
    assert not api.set_meet_auto_settings({"stop": "never"})["ok"]
    assert not api.set_meet_auto_settings({"enabled": "yes"})["ok"]
    assert not api.set_meet_auto_settings({"unknown": 1})["ok"]


def test_new_meeting_start_is_dispatched_with_a_prompt(api):
    detail = join_call(api)
    assert detail["ask"] is True and detail["can_remember"] is True
    assert detail["title"] == "SECRET-TITLE"
    assert len(detail["token"]) == 32


def test_claim_binds_only_the_fresh_session_for_its_token(api):
    detail = join_call(api)
    assert not api.claim_meet_session(detail["token"])["ok"]  # nothing started yet
    assert api.start_recording()["ok"]
    assert not api.claim_meet_session("wrong")["ok"]
    assert api.claim_meet_session(detail["token"])["ok"]
    assert not api.claim_meet_session(detail["token"])["ok"]  # one-time
    assert api._meet_session is api.session


def test_the_recording_remembers_its_call_link_from_the_start(api, isolated_output_dir):
    import output

    start_and_claim(api)
    assert output.load_meeting_link(api._recording_stem) == "https://meet.google.com/aqg-tvmq-bjs"

    api.discard_recording()
    assert list(isolated_output_dir.iterdir()) == []


def test_a_call_without_a_code_stores_no_link(api, isolated_output_dir):
    api.call = MeetCall(None, "SECRET-TITLE", "msedge.exe")
    start_and_claim(api)
    assert list(isolated_output_dir.iterdir()) == []


def test_claim_refuses_a_session_started_before_the_token(api):
    assert api.start_recording()["ok"]  # a manual recording
    api._meet_tick()
    api.now += 2
    api.presence = EDGE
    api._meet_tick()
    assert api.sent == []  # busy: no auto start at all


def test_discard_drops_the_session_and_its_files(api):
    from gui.webapi.interview import InterviewMixin

    start_and_claim(api)
    stem = api._recording_stem
    out_dir = InterviewMixin._interview_out_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    trace = out_dir / f"{stem}.interview.trace.jsonl"
    trace.write_text("{}\n", encoding="utf-8")
    other = out_dir / "meeting_2020-01-01_00-00-00.txt"
    other.write_text("keep", encoding="utf-8")
    session = api.session
    reply = api.discard_recording()
    assert reply == {"ok": True, "discarded": True}
    assert api.session is None and session.stopped
    assert not trace.exists() and other.exists()
    assert "idle" in events(api, "state")


def test_rust_discard_removes_own_spool_despite_write_error(api, monkeypatch, tmp_path):
    from audio.capture import CaptureError
    from audio.rust_capture import AudioRuntimeClient, RustRecordingSession, runtime_executable
    import audio.rust_capture as rust_capture

    try:
        executable = runtime_executable()
    except CaptureError:
        pytest.skip("build the Rust audio runtime before its integration tests")
    # The bridge fixture parks ordinary background jobs. Native protocol I/O
    # needs real reader threads; model/live/clock work remains stubbed off.
    monkeypatch.setattr(threading, "Thread", _NATIVE_IO_THREAD)
    monkeypatch.setenv("ME_THEM_AUDIO_BACKEND", "rust")
    spool_root = tmp_path / "spools"
    older = spool_root / "older"
    older.mkdir(parents=True)
    (older / "keep.pcm").write_bytes(b"older meeting")

    class SyntheticClient(AudioRuntimeClient):
        def __init__(self, directory):
            super().__init__(directory, executable=executable, synthetic=True)

        def request(self, method, params=None, **kwargs):
            if method == "devices":
                return {"devices": [
                    {"id": "fixture-me", "name": "Mic", "stream": "me"},
                    {"id": "fixture-them", "name": "Output", "stream": "them"},
                ]}
            return super().request(method, params, **kwargs)

    class SyntheticSession(RustRecordingSession):
        def __init__(self, mic_device, loopback_device):
            super().__init__(mic_device, loopback_device, spool_root=spool_root, client_factory=SyntheticClient)

    monkeypatch.setattr(rust_capture, "RustRecordingSession", SyntheticSession)
    start_and_claim(api)
    session = api.session
    owned = session.spool_directory
    try:
        session._client.request("inject", {"stream": "me", "samples": [123] * 480})
        (owned / "checkpoint.json").mkdir()
        with pytest.raises(CaptureError):
            session._client.request("flush")
        assert api.discard_recording() == {"ok": True, "discarded": True}
        assert api.session is None
        assert session._client.process.poll() is not None
        assert not owned.exists()
        assert (older / "keep.pcm").read_bytes() == b"older meeting"
    finally:
        session.stop_for_discard()
        session.discard_spool()


def test_discard_does_not_report_success_when_spool_cleanup_fails(api):
    start_and_claim(api)
    session = api.session
    failures = [True, False]

    def discard_spool():
        if failures.pop(0):
            raise PermissionError("fixture: spool remains locked")

    session.discard_spool = discard_spool
    assert api.discard_recording()["ok"] is False
    assert api.session is session
    assert api.discard_recording() == {"ok": True, "discarded": True}
    assert api.session is None


def test_discard_reports_existing_file_delete_error_and_retries(api, monkeypatch):
    from pathlib import Path

    start_and_claim(api)
    session = api.session
    trace = api._interview_out_dir() / f"{api._recording_stem}.interview.trace.jsonl"
    trace.parent.mkdir(parents=True, exist_ok=True)
    trace.write_text("{}\n", encoding="utf-8")
    original = Path.unlink
    blocked = {"enabled": True}

    def unlink(path, *args, **kwargs):
        if path == trace and blocked["enabled"]:
            raise PermissionError("fixture: trace remains locked")
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", unlink)
    assert api.discard_recording()["ok"] is False
    assert api.session is session and trace.exists()
    blocked["enabled"] = False
    assert api.discard_recording() == {"ok": True, "discarded": True}
    assert not trace.exists()


def test_discard_keeps_an_older_file_of_the_same_stem(api):
    import os
    import time as _time

    from gui.webapi.interview import InterviewMixin

    detail = join_call(api)
    assert api.start_recording()["ok"]
    stem = api._recording_stem
    out_dir = InterviewMixin._interview_out_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    saved = out_dir / f"{stem}.txt"
    saved.write_text("an older meeting", encoding="utf-8")
    old = _time.time() - 3600
    os.utime(saved, (old, old))
    assert api.claim_meet_session(detail["token"])["ok"]
    assert api.discard_recording()["ok"]
    assert saved.exists()


def test_discard_removes_a_trace_written_between_start_and_claim(api):
    from gui.webapi.interview import InterviewMixin

    detail = join_call(api)
    assert api.start_recording()["ok"]
    stem = api._recording_stem
    out_dir = InterviewMixin._interview_out_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    trace = out_dir / f"{stem}.interview.trace.jsonl"
    trace.write_text("{\"type\": \"trace_begin\"}\n", encoding="utf-8")  # Interview writes it at Start
    assert api.claim_meet_session(detail["token"])["ok"]
    assert api.discard_recording()["ok"]
    assert not trace.exists()


def test_discard_is_refused_for_a_manual_session(api):
    assert api.start_recording()["ok"]
    reply = api.discard_recording()
    assert not reply["ok"] and reply["error"]["key"] == "error.meetDiscardUnavailable"
    assert api.session is not None


def test_discard_is_refused_after_35_seconds(api):
    start_and_claim(api)
    FakeSession.elapsed_value = meet_mod.DISCARD_LIMIT_S + 1
    reply = api.discard_recording()
    assert not reply["ok"] and reply["error"]["key"] == "error.meetDiscardExpired"
    assert api.session is not None


def test_prompt_always_remembers_the_meeting(api):
    start_and_claim(api)
    assert api.answer_meet_prompt("always")["ok"]
    rule = api.settings.meet_rules[CALL.code]
    assert rule["record"] == "always" and rule["title"] == "SECRET-TITLE"
    assert not api.answer_meet_prompt("always")["ok"]  # prompt already closed


def test_prompt_never_remembers_and_discards(api):
    start_and_claim(api)
    reply = api.answer_meet_prompt("never")
    assert reply == {"ok": True, "discarded": True}
    assert api.settings.meet_rules[CALL.code]["record"] == "never"
    assert api.session is None


def test_always_rule_starts_without_prompt_and_learns_edited_names(api):
    api.settings.meet_rules = {CALL.code: {
        "record": "always", "title": "Old title", "them_name": "", "mode": "call",
        "interview_profile": "", "summary": False, "last_seen": 1.0}}
    detail = start_and_claim(api)
    assert detail["ask"] is False and detail["title"] == "Old title"
    api._meeting_title, api._them_name = "Edited title", "Hanna"
    api._meet_tick()
    api.session = None  # the recording ended
    api._meet_tick()
    rule = api.settings.meet_rules[CALL.code]
    assert (rule["title"], rule["them_name"]) == ("Edited title", "Hanna")
    assert rule["last_seen"] > 1.0


def test_summary_runs_once_the_meeting_is_saved(api):
    api.settings.meet_rules = {CALL.code: {
        "record": "always", "title": "", "them_name": "", "mode": "call",
        "interview_profile": "", "summary": True, "last_seen": 1.0}}
    calls = []
    api.analyze_transcript = lambda focus=None: calls.append(1) or {"ok": True}
    start_and_claim(api)
    stem = api._recording_stem
    api.session = None
    api._meet_tick()
    assert calls == []  # not saved yet
    api._last_stem, api._last_segments = stem, ["segment"]
    # Recognition fell behind: the end of the text is still being added.
    api._deferred_queue = [{"stem": stem}]
    api._meet_tick()
    assert calls == []
    api._deferred_queue = []
    api._meet_tick()
    api._meet_tick()
    assert calls == [1]


def test_leave_dispatches_stop(api):
    start_and_claim(api)
    api.presence = NONE
    api._meet_tick()
    api.now += 61
    api._meet_tick()
    assert api.sent[-1] == ("meet-stop", {})


def test_meeting_mode_is_applied_and_restored(api):
    api.settings.mode = "room"
    applied = []

    def set_mode(value):
        applied.append(value)
        api.settings.mode = value
        return {"ok": True, "mode": value}

    api.set_mode = set_mode
    start_and_claim(api)
    assert api.settings.mode == "call"
    api.session = None
    api._meet_tick()
    assert applied == ["call", "room"]


def test_unready_interview_meeting_is_not_started(api):
    api.settings.meet_rules = {CALL.code: {
        "record": "always", "title": "", "them_name": "", "mode": "interview",
        "interview_profile": "", "summary": False, "last_seen": 1.0}}
    api.set_mode = lambda value: {"ok": False, "needs_local_setup": True}
    api._meet_tick()
    api.now += 2
    api.presence = EDGE
    api._meet_tick()
    assert api.sent == []
    assert any(w.get("key") == "warn.meetSetupNeeded" for w in events(api, "warn"))


def test_rule_edit_and_delete(api):
    assert not api.set_meet_rule("bad", {"record": "always"})["ok"]
    state = api.set_meet_rule(CALL.code, {"record": "always", "summary": True})
    assert state["rules"][0]["code"] == CALL.code and state["rules"][0]["summary"] is True
    assert not api.set_meet_rule(CALL.code, {"mode": "room"})["ok"]
    assert api.delete_meet_rule(CALL.code)["rules"] == []
    assert not api.delete_meet_rule(CALL.code)["ok"]


def test_pause_skips_the_next_call(api):
    api.set_meet_paused(True)
    api._meet_tick()
    api.now += 2
    api.presence = EDGE
    api._meet_tick()
    assert api.sent == []
    assert not api.set_meet_paused("yes")["ok"]


def test_start_detail_carries_the_notify_choice(api):
    api.settings.meet_notify = False
    assert join_call(api)["notify"] is False


def test_notification_only_for_a_claimed_auto_start(api):
    shown = []

    class Tray:
        def notify(self, title, message):
            shown.append((title, message))
            return True

    api._tray_controller = Tray()
    assert not api.notify_meet_recording("Recording started", "Meet: Sync")["ok"]  # nothing claimed
    start_and_claim(api)
    assert api.notify_meet_recording("Recording started" + "x" * 100, "Meet: " + "y" * 400)["ok"]
    title, message = shown[-1]
    assert len(title) == 63 and len(message) == 255
    assert not api.notify_meet_recording(None, "x")["ok"]
    api.settings.meet_notify = False
    assert not api.notify_meet_recording("Recording started", "Meet: Sync")["ok"]
    assert len(shown) == 1


def test_notify_setting_round_trips(api):
    reply = api.set_meet_auto_settings({"notify": False})
    assert reply["settings"]["notify"] is False and api.settings.meet_notify is False
    assert not api.set_meet_auto_settings({"notify": "off"})["ok"]


def test_titles_and_codes_never_reach_the_log(api, caplog):
    caplog.set_level(logging.DEBUG)
    start_and_claim(api)
    api.answer_meet_prompt("always")
    api.discard_recording()
    assert "SECRET-TITLE" not in caplog.text
    assert CALL.code not in caplog.text

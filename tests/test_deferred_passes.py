"""REC-006 stages 3-4: a Start defers the previous meeting's final pass.

The previous meeting keeps its quick text in history, its pass goes to an
in-memory queue and runs once capture and the new meeting's own pass are
done, writing only that meeting's files.
"""
from __future__ import annotations

import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

import gui.web_api as web_api
import gui.webapi.deferred_passes as deferred_passes
from gui.web_api import WebApi
from gui.webapi.admission import Action
import output
from test_history_after_cancelled_transcription import _history_stems, _real_passes
from test_nemotron_stop import _make_stop_api
from transcribe.types import Segment


class _ManualThread:
    """A thread the test runs by hand (``run_all``)."""

    started: list = []

    def __init__(self, target=None, args=(), kwargs=None, **_ignored):
        self.target = target
        self.args = args
        self.kwargs = kwargs or {}
        self.alive = False

    def start(self):
        self.alive = True
        _ManualThread.started.append(self)

    def run(self):
        try:
            self.target(*self.args, **self.kwargs)
        finally:
            self.alive = False

    def is_alive(self):
        return self.alive

    def join(self, timeout=None):
        return None


def _run_started():
    while _ManualThread.started:
        _ManualThread.started.pop(0).run()


_IDLE_THREAD = SimpleNamespace(join=lambda timeout=None: None, is_alive=lambda: False)


def _stopped_call(monkeypatch, tmp_path, *, stem="meeting_nemotron", live=True):
    api, _paths = _make_stop_api(monkeypatch, tmp_path)
    if not live:
        api._live_segments = []
    api._recording_stem = stem
    api._commit_quick_transcript = WebApi._commit_quick_transcript.__get__(api)
    api._auto_save_transcript = WebApi._auto_save_transcript.__get__(api)
    _real_passes(api, monkeypatch)
    monkeypatch.setattr(deferred_passes, "_PREEMPT_JOIN_SECONDS", 0.01)
    # Timers would run the queue behind the test's back; it pumps by hand.
    api._deferred_kick = lambda: None
    api.starts = []

    def fake_start(max_speakers=None):
        api.starts.append(max_speakers)
        api.session = SimpleNamespace(name="new recording")
        return {"ok": True}

    api._start_recording = fake_start
    api.engine_runs = []

    def fake_engine(**kwargs):
        api.engine_runs.append(kwargs)
        return [Segment(0.0, 1.0, "final text", speaker="me")], None

    api._run_pass_engine = fake_engine
    api.reopened = []
    api.load_meeting = lambda stem, refresh: api.reopened.append(stem) or {"ok": refresh}
    assert api.stop_recording()["ok"]
    assert api._transcribing and api._transcription_kind == "post_stop"
    api._transcription_thread = _IDLE_THREAD
    monkeypatch.setattr(threading, "Thread", _ManualThread)
    _ManualThread.started = []
    return api


def _saved(stem):
    return output.load_saved_meeting(stem, web_api.OUTPUT_DIR)


def _finish_new_recording(api):
    api.session = None


def _pump(api):
    api._deferred_pump()
    _run_started()


def test_start_during_the_final_pass_is_allowed_and_defers_it(monkeypatch, tmp_path):
    api = _stopped_call(monkeypatch, tmp_path)
    decision = api._admit(Action.START_RECORDING)
    assert (decision.ok, decision.defers) == (True, True)
    assert api._admission_payload()["actions"]["start_recording"] == {"ok": True, "defers": True}


def test_start_keeps_the_quick_meeting_and_queues_its_pass(monkeypatch, tmp_path):
    api = _stopped_call(monkeypatch, tmp_path)

    assert api.start_recording(3) == {"ok": True}

    assert api.starts == [3]
    assert api._transcribing is False
    assert "meeting_nemotron" in _history_stems(api)
    assert [row["stem"] for row in api._deferred_snapshot()] == ["meeting_nemotron"]
    assert api._deferred_snapshot()[0]["state"] == "queued"
    assert "meeting_nemotron" in api._admission_payload()["deferred_stems"]


def test_the_queue_waits_for_the_recording_then_writes_the_final(monkeypatch, tmp_path):
    api = _stopped_call(monkeypatch, tmp_path)
    api.start_recording()

    _pump(api)
    assert api.engine_runs == [], "never shares the engine with a capture"

    _finish_new_recording(api)
    api._last_stem = "meeting_new"  # the new meeting is the workspace now
    _pump(api)

    assert len(api.engine_runs) == 1
    run = api.engine_runs[0]
    assert (run["engine_key"], run["mode_key"]) == ("nemotron", "call")
    saved = _saved("meeting_nemotron")
    assert saved["draft"] is False
    assert [s.text for s in saved["segments"]] == ["final text"]
    assert saved["transcription"]["quality"] == "final"
    assert api._deferred_snapshot() == []
    assert api._deferred_running is None
    assert api.reopened == [], "another meeting is open: the workspace is untouched"


def test_the_open_meeting_is_reopened_after_its_pass(monkeypatch, tmp_path):
    api = _stopped_call(monkeypatch, tmp_path)
    api.start_recording()
    _finish_new_recording(api)
    api._last_stem = "meeting_nemotron"
    _pump(api)
    assert api.reopened == ["meeting_nemotron"]


def test_the_queue_waits_for_the_new_meetings_own_pass(monkeypatch, tmp_path):
    api = _stopped_call(monkeypatch, tmp_path)
    api.start_recording()
    _finish_new_recording(api)
    api._transcribing = True
    _pump(api)
    assert api.engine_runs == []
    api._transcribing = False
    api._stop_in_flight = True
    _pump(api)
    assert api.engine_runs == [], "a Stop between save and its own pass keeps the engine"
    api._stop_in_flight = False
    _pump(api)
    assert len(api.engine_runs) == 1


def test_a_cancelled_worker_still_running_holds_the_queue(monkeypatch, tmp_path):
    api = _stopped_call(monkeypatch, tmp_path)
    api.start_recording()
    _finish_new_recording(api)
    api._transcription_thread = SimpleNamespace(join=lambda timeout=None: None, is_alive=lambda: True)
    _pump(api)
    assert api.engine_runs == []


def test_two_interrupts_run_in_order(monkeypatch, tmp_path):
    api = _stopped_call(monkeypatch, tmp_path, stem="meeting_first")
    api.start_recording()
    # The second recording stops and its own pass is interrupted again.
    second = _make_second_stop(api, monkeypatch, tmp_path, "meeting_second")
    assert second["ok"]
    api.start_recording()
    assert [row["stem"] for row in api._deferred_snapshot()] == ["meeting_first", "meeting_second"]

    _finish_new_recording(api)
    _pump(api)
    _pump(api)

    assert [run["wavs"]["me"] for run in api.engine_runs] == [
        str(tmp_path / "meeting_nemotron_me.wav"),
        str(tmp_path / "meeting_second_me.wav"),
    ]
    assert _saved("meeting_first")["draft"] is False
    assert _saved("meeting_second")["draft"] is False


def _make_second_stop(api, monkeypatch, tmp_path, stem):
    paths = {
        "me": str(tmp_path / f"{stem}_me.wav"),
        "them": str(tmp_path / f"{stem}_them.wav"),
    }
    for value in paths.values():
        Path(value).write_bytes(b"RIFF")
    monkeypatch.setattr("audio.io.save_session", lambda streams, stem, audio_format: paths)
    api.session = SimpleNamespace(
        stop=lambda: None, elapsed=lambda: 2.0, streams=lambda: ["me", "them"], loopback=object(),
    )
    api._recording_stem = stem
    api._recording_mode = "call"
    api._live_attempted = True
    api._live_segments = [Segment(0.0, 1.0, "second quick", speaker="me")]
    monkeypatch.setattr(threading, "Thread", _real_passes_thread())
    result = api.stop_recording()
    api._transcription_thread = _IDLE_THREAD
    monkeypatch.setattr(threading, "Thread", _ManualThread)
    return result


def _real_passes_thread():
    from test_history_after_cancelled_transcription import _DeferredThread

    return _DeferredThread


def test_start_during_a_deferred_pass_requeues_it_first(monkeypatch, tmp_path):
    api = _stopped_call(monkeypatch, tmp_path)
    api.start_recording()
    _finish_new_recording(api)
    api._deferred_pump()  # started, not run yet
    worker = _ManualThread.started.pop(0)
    assert api._deferred_running["stem"] == "meeting_nemotron"
    assert api._admit(Action.START_RECORDING).defers is True

    assert api.start_recording() == {"ok": True}

    assert [row["stem"] for row in api._deferred_snapshot()] == ["meeting_nemotron", "meeting_nemotron"]
    assert api._deferred_snapshot()[0]["state"] == "stopping"
    worker.run()  # the cancelled worker ends without writing
    assert [s.text for s in _saved("meeting_nemotron")["segments"]] == ["quick text"]
    assert [row["state"] for row in api._deferred_snapshot()] == ["queued"]


def test_cancel_drops_a_queued_pass_and_keeps_the_draft(monkeypatch, tmp_path):
    api = _stopped_call(monkeypatch, tmp_path)
    api.start_recording()
    assert api.cancel_deferred_pass("meeting_nemotron") == {"ok": True, "cancelled": True}
    assert api._deferred_snapshot() == []
    _finish_new_recording(api)
    _pump(api)
    assert api.engine_runs == []
    assert "meeting_nemotron" in _history_stems(api)


def test_cancel_stops_a_running_pass(monkeypatch, tmp_path):
    api = _stopped_call(monkeypatch, tmp_path)
    api.start_recording()
    _finish_new_recording(api)
    api._deferred_pump()
    worker = _ManualThread.started.pop(0)
    api.cancel_deferred_pass("meeting_nemotron")
    worker.run()
    assert api._deferred_snapshot() == []
    assert api._deferred_running is None


def test_a_failed_pass_keeps_the_draft_and_says_so(monkeypatch, tmp_path):
    api = _stopped_call(monkeypatch, tmp_path)
    api.start_recording()
    _finish_new_recording(api)

    def broken(**_kwargs):
        raise RuntimeError("decoder crashed")

    api._run_pass_engine = broken
    _pump(api)

    assert api._deferred_snapshot() == []
    events = []
    while not api._events.empty():
        events.append(api._events.get_nowait())
    assert any(kind == "warn" and payload["key"] == "warn.deferredPassFailed" for kind, payload in events)
    assert "meeting_nemotron" in _history_stems(api)


def test_a_live_runtime_pass_that_holds_on_is_cut_off(monkeypatch, tmp_path):
    api = _stopped_call(monkeypatch, tmp_path)
    api._transcription_engine_key = "nemotron"
    api._transcription_thread = SimpleNamespace(join=lambda timeout=None: None, is_alive=lambda: True)
    retired = []
    monkeypatch.setattr(
        "live_runtime_client.retire_live_runtime_client",
        lambda client=None: retired.append(client),
    )

    assert api.start_recording()["ok"]

    assert retired == [None], "the shared runtime is retired; the recording gets a new one"
    assert api.starts == [None]


def test_a_local_pass_that_holds_on_refuses_the_start(monkeypatch, tmp_path):
    api = _stopped_call(monkeypatch, tmp_path)
    api._transcription_engine_key = "local"
    api._transcription_thread = SimpleNamespace(join=lambda timeout=None: None, is_alive=lambda: True)

    result = api.start_recording()

    assert result == {"ok": False, "error": {"key": "error.passStillStopping", "params": {}}}
    assert api.starts == [], "two passes never share the local engine"
    assert api._transcribing is False, "the pass stays cancelled"
    assert [row["stem"] for row in api._deferred_snapshot()] == ["meeting_nemotron"]
    api._transcription_thread = _IDLE_THREAD
    _pump(api)
    assert api.engine_runs == [], "the queue holds while the user retries Start"


@pytest.mark.parametrize("action", [Action.START_RECORDING, Action.LOAD_MEETING])
@pytest.mark.parametrize("kind", ["improve", "retranscribe", "import"])
def test_only_the_post_stop_pass_is_deferred(kind, action):
    api = WebApi.__new__(WebApi)
    api._transcription_kind = kind
    api._transcribing = True
    decision = api._admit(action)
    assert decision.ok is False and decision.reason == "error.waitTranscription"


@pytest.mark.parametrize("action", [Action.START_RECORDING, Action.LOAD_MEETING])
def test_a_batch_is_never_deferred(action):
    api = WebApi.__new__(WebApi)
    api._transcription_kind = "post_stop"
    api._transcribing = True
    api._batch_running = True
    assert api._admit(action).ok is False


# ------------------------------------------------ REC-007: open another meeting


def _saved_meeting(stem, text="saved text"):
    output.write_both([Segment(0.0, 1.0, text, speaker="me")], stem, out_dir=web_api.OUTPUT_DIR)


def _open(api, stem, monkeypatch):
    """The real ``load_meeting`` (``_stopped_call`` stubs it for reopens),
    reading the sandbox output directory like the writers do."""
    api._interview_check_switch_for_load = lambda: None
    real_load = output.load_saved_meeting
    monkeypatch.setattr(
        output, "load_saved_meeting",
        lambda name, out_dir=None: real_load(name, out_dir or web_api.OUTPUT_DIR),
    )
    return WebApi.load_meeting(api, stem)


def _notices(api):
    return [e["payload"]["key"] for e in api.poll() if e["kind"] == "notice"]


def test_opening_another_meeting_moves_the_final_pass_to_the_background(monkeypatch, tmp_path):
    api = _stopped_call(monkeypatch, tmp_path)
    _saved_meeting("meeting_other")
    decision = api._admit(Action.LOAD_MEETING)
    assert (decision.ok, decision.defers) == (True, True)
    assert api._admission_payload()["actions"]["load_meeting"] == {"ok": True, "defers": True}

    assert _open(api, "meeting_other", monkeypatch)["ok"] is True

    assert api._transcribing is False
    assert api._last_stem == "meeting_other"
    assert [s.text for s in api._last_segments] == ["saved text"]
    assert "meeting_nemotron" in _history_stems(api), "the quick meeting stays listed"
    rows = api._deferred_snapshot()
    assert [(r["stem"], r["state"], r["cause"]) for r in rows] == [("meeting_nemotron", "queued", "open")]
    assert _notices(api) == ["notice.passInBackground"]


def test_the_background_pass_runs_at_once_and_leaves_the_open_meeting(monkeypatch, tmp_path):
    api = _stopped_call(monkeypatch, tmp_path)
    _saved_meeting("meeting_other")
    _open(api, "meeting_other", monkeypatch)

    _pump(api)

    assert len(api.engine_runs) == 1, "no recording to wait for"
    saved = _saved("meeting_nemotron")
    assert saved["draft"] is False
    assert [s.text for s in saved["segments"]] == ["final text"]
    assert api.reopened == [], "the opened meeting stays on screen"
    assert api._last_stem == "meeting_other"
    assert [s.text for s in api._last_segments] == ["saved text"]


def test_opening_the_finishing_meeting_again_reopens_it_when_done(monkeypatch, tmp_path):
    api = _stopped_call(monkeypatch, tmp_path)
    _saved_meeting("meeting_other")
    _open(api, "meeting_other", monkeypatch)
    assert _open(api, "meeting_nemotron", monkeypatch)["ok"] is True, "its quick text opens meanwhile"
    _pump(api)
    assert api.reopened == ["meeting_nemotron"]


def test_asking_for_the_meeting_its_pass_writes_changes_nothing(monkeypatch, tmp_path):
    api = _stopped_call(monkeypatch, tmp_path)
    assert _open(api, "meeting_nemotron", monkeypatch) == {"ok": True, "current": True}
    assert api._transcribing is True
    assert api._deferred_snapshot() == []


def test_an_unreadable_meeting_leaves_the_pass_running(monkeypatch, tmp_path):
    api = _stopped_call(monkeypatch, tmp_path)
    result = _open(api, "meeting_missing", monkeypatch)
    assert result["ok"] is False
    assert api._transcribing is True
    assert api._deferred_snapshot() == []


def test_a_pass_that_finished_meanwhile_is_not_run_again(monkeypatch, tmp_path):
    api = _stopped_call(monkeypatch, tmp_path)
    _saved_meeting("meeting_other")

    def finished_first():
        # The pass commits between the admission check and the cancel.
        api._transcribing = False
        return {"ok": True, "cancelled": False}

    api.cancel_transcription = finished_first
    assert _open(api, "meeting_other", monkeypatch)["ok"] is True
    assert api._deferred_snapshot() == []
    assert _notices(api) == []


def test_a_start_during_a_background_pass_requeues_it_for_the_recording(monkeypatch, tmp_path):
    api = _stopped_call(monkeypatch, tmp_path)
    _saved_meeting("meeting_other")
    _open(api, "meeting_other", monkeypatch)
    api._deferred_pump()  # started, not run yet
    worker = _ManualThread.started.pop(0)
    assert api._deferred_running["cause"] == "open"

    assert api.start_recording() == {"ok": True}

    worker.run()  # the cancelled worker ends without writing
    rows = api._deferred_snapshot()
    assert [(r["stem"], r["state"], r["cause"]) for r in rows] == [("meeting_nemotron", "queued", "recording")]


def test_while_a_deferred_pass_runs():
    api = WebApi.__new__(WebApi)
    api._deferred_running = {"stem": "meeting_old", "_cancel": threading.Event()}
    api._last_stem = "meeting_other"
    assert api._admit(Action.START_RECORDING).defers is True
    assert api._admit(Action.LOAD_MEETING).ok is True
    assert api._admit(Action.ANALYZE_TRANSCRIPT).ok is True, "another meeting is open"
    for action in (Action.IMPROVE_TRANSCRIPT, Action.IMPORT_AUDIO, Action.TRANSCRIBE_LAST):
        assert api._admit(action).reason == "error.deferredPassRunning", action
    assert api._admit(Action.DELETE_MEETING, "meeting_old").reason == "error.meetingFinishing"
    assert api._admit(Action.RENAME_MEETING, "meeting_other").ok is True
    api._last_stem = "meeting_old"
    for action in (Action.ANALYZE_TRANSCRIPT, Action.ASK_TRANSCRIPT, Action.SAVE_OUTPUTS, Action.SPEAKER_NAMES):
        assert api._admit(action).reason == "error.meetingFinishing", action


def test_a_restart_starts_with_an_empty_queue():
    api = WebApi.__new__(WebApi)
    assert api._deferred_snapshot() == []
    assert api._admit(Action.START_RECORDING).defers is False


def test_the_kick_arms_one_timer(monkeypatch):
    api = WebApi.__new__(WebApi)
    api._deferred_queue = [{"stem": "meeting_old"}]
    armed = []

    class _Timer:
        def __init__(self, delay, fn):
            armed.append(delay)
            self.daemon = False

        def start(self):
            pass

    monkeypatch.setattr(deferred_passes.threading, "Timer", _Timer)
    api._deferred_kick()
    api._deferred_kick()
    assert armed == [deferred_passes._SETTLE_SECONDS]

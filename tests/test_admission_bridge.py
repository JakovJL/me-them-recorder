"""The admission event and the guard that keeps gates in one place."""

from __future__ import annotations

import ast
import pathlib
import queue
import re
import threading

from gui.web_api import WebApi
from gui.webapi.admission import Action

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _api():
    api = WebApi.__new__(WebApi)
    api._events = queue.Queue()
    return api


def _admission_events(api):
    return [e["payload"] for e in api.poll() if e["kind"] == "admission"]


def test_a_flag_change_publishes_the_new_decisions():
    api = _api()
    api._transcribing = True
    events = _admission_events(api)
    assert len(events) == 1
    start = events[0]["actions"]["start_recording"]
    assert start == {
        "ok": False,
        "reason": "error.waitTranscription",
        "resource": "engine",
    }
    assert events[0]["actions"]["rename_meeting"] == {"ok": True}

    api._transcribing = False
    events = _admission_events(api)
    assert events[0]["actions"]["start_recording"] == {"ok": True}


def test_revisions_grow_and_unchanged_decisions_are_not_resent():
    api = _api()
    api._analyzing = True
    first = _admission_events(api)
    api._analyzing = True  # same value: no event
    api._asking_question = True  # changes ask_transcript only
    second = _admission_events(api)
    assert len(first) == 1 and len(second) == 1
    assert second[0]["rev"] > first[0]["rev"]


def test_session_assignment_publishes():
    api = _api()
    api.session = object()
    events = _admission_events(api)
    assert events[-1]["actions"]["capture_config"]["resource"] == "capture"


def test_initial_state_carries_the_decisions():
    api = _api()
    api._batch_running = True
    payload = api._admission_payload()
    assert payload["actions"]["import_audio"]["reason"] == "error.batchRunning"
    assert set(payload["actions"]) == {action.value for action in Action}


def test_setup_thread_counts_only_while_alive():
    api = _api()
    gate = threading.Event()
    thread = threading.Thread(target=gate.wait, daemon=True)
    api._local_setup_thread = thread  # not started yet: not busy
    assert api._admit(Action.CAPTURE_CONFIG).ok
    thread.start()
    try:
        assert not api._admit(Action.CAPTURE_CONFIG).ok
    finally:
        gate.set()
        thread.join()
    assert api._admit(Action.CAPTURE_CONFIG).ok


def test_admission_events_survive_the_transcription_queue_filter():
    import gui.web_api as web_api

    assert "admission" in web_api.transcription_control_events


def test_bridge_refusal_uses_the_table_reason():
    api = _api()
    api._saving_recording = True
    assert api._admission_refusal(Action.START_RECORDING) == {
        "ok": False,
        "error": {"key": "error.waitSavePrevious", "params": {}},
    }


# --------------------------------------------------------------- source scan

FLAG_READ = re.compile(
    r'getattr\(self, "(session|_transcribing|_saving_recording|_batch_running'
    r'|_analyzing|_asking_question|_local_setup_thread)"'
    r"|self\.(session|_transcribing|_saving_recording|_batch_running|_analyzing"
    r"|_asking_question|_local_setup_thread)\b(?!\s*=[^=])"
)

# Public bridge methods that read work flags for something other than
# admission. Each one says why; a new entry needs the same justification.
ALLOWED_READERS = {
    "get_initial_state": "reports job flags to the page",
    "pause_recording": "controls the running session",
    "analysis_in_flight": "exit protection",
    "prepare_close": "exit protection",
    "analyze_transcript": "worker completion bookkeeping after admission",
    "ask_transcript": "worker completion bookkeeping after admission",
    "ask_live_question": "atomic check-and-set of the question slot under its lock",
    "cancel_transcription": "cancels the running pass",
    "cancel_analysis": "cancels the running summary",
    "cancel_question": "cancels the running question",
    "load_meeting": "publishes job state for the opened meeting after admission",
    "delete_meeting": "publishes job state after admission",
    "claim_meet_session": "binds to the running session",
    "discard_recording": "acts on the running session",
    "download_local_setup": "reports an already running setup by name",
    "set_recording_context": "edits the running session's context",
    "get_capture_envelope": "reads the running session",
}


def _public_flag_readers():
    files = [ROOT / "gui" / "web_api.py", *sorted((ROOT / "gui" / "webapi").glob("*.py"))]
    readers = set()
    for path in files:
        if path.name == "admission.py":
            continue
        source = path.read_text(encoding="utf-8")
        lines = source.splitlines()
        for cls in ast.parse(source).body:
            if not isinstance(cls, ast.ClassDef):
                continue
            for fn in cls.body:
                if isinstance(fn, ast.FunctionDef) and not fn.name.startswith("_"):
                    body = lines[fn.lineno - 1 : fn.end_lineno]
                    if any(FLAG_READ.search(line) for line in body):
                        readers.add(fn.name)
    return readers


def test_public_bridge_methods_gate_through_admission():
    unexpected = _public_flag_readers() - set(ALLOWED_READERS)
    assert not unexpected, (
        "these bridge methods read work flags directly; gate them with "
        f"_admit/_admission_refusal instead: {sorted(unexpected)}"
    )


def test_old_lock_helpers_are_gone():
    for path in [ROOT / "gui" / "web_api.py", *(ROOT / "gui" / "webapi").glob("*.py")]:
        text = path.read_text(encoding="utf-8")
        assert "_configuration_locked" not in text, path
        assert "_reject_locked_configuration" not in text, path

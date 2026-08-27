import queue
import threading

import pytest

import output
from gui.web_api import WebApi
from settings import Settings


@pytest.fixture
def api(monkeypatch):
    # WebApi construction fixture copied from tests/test_web_api_glossary.py,
    # extended with the minimal plumbing get_initial_state() touches (see
    # tests/test_web_api_misc.py's _api_with_initial_state usage).
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    monkeypatch.setattr("gui.web_api.save_templates", lambda store: None)
    api = WebApi.__new__(WebApi)
    api.settings = Settings()
    api._settings_save_lock = threading.Lock()
    api._events = queue.Queue()
    api._templates = {"version": 1, "templates": []}
    api._templates_lock = threading.RLock()
    api._transcribe_state_lock = threading.RLock()
    api._content_gen = 0
    api._last_segments_raw = []
    api._last_analysis = None
    api._analysis_state = "idle"
    api._analysis_error = ""
    api._question_state = "idle"
    api._question_error = ""
    api._question_history = []
    api._transcript_content_dirty = False
    api._input_choices = []
    api._loopback_choices = []
    api._last_wavs = {}
    api._has_transcript = False
    api._transcription_state = "idle"
    api._capture_warning = ""
    api._mic_test = None
    return api


# ------------------------------------------------------ first-run guide offer


def test_offer_fresh_on_first_launch(api, monkeypatch):
    monkeypatch.setattr(output, "list_saved_meetings", lambda *a, **k: [])
    api.settings.launch_count = 1
    assert api._first_run_offer() == "fresh"


def test_offer_none_on_second_launch(api, monkeypatch):
    monkeypatch.setattr(output, "list_saved_meetings", lambda *a, **k: [])
    api.settings.launch_count = 2
    assert api._first_run_offer() is None


def test_offer_stuck_from_third_launch(api, monkeypatch):
    monkeypatch.setattr(output, "list_saved_meetings", lambda *a, **k: [])
    api.settings.launch_count = 3
    assert api._first_run_offer() == "stuck"


def test_offer_none_with_history(api, monkeypatch):
    monkeypatch.setattr(output, "list_saved_meetings", lambda *a, **k: [{"stem": "x"}])
    for count in (1, 5):
        api.settings.launch_count = count
        assert api._first_run_offer() is None


def test_offer_none_when_flag_set(api, monkeypatch):
    monkeypatch.setattr(output, "list_saved_meetings", lambda *a, **k: [])
    api.settings.launch_count = 1
    api.settings.first_run_guide_done = True
    assert api._first_run_offer() is None


def test_initial_state_carries_offer(api, monkeypatch):
    monkeypatch.setattr(output, "list_saved_meetings", lambda *a, **k: [])
    api.settings.launch_count = 1
    assert api.get_initial_state()["first_run_offer"] == "fresh"


# ------------------------------------------------------ complete guide


def test_complete_guide_sets_flags(api):
    api.settings.first_run_guide_done = False
    api.settings.local_runtime_prompt_seen = False
    result = api.complete_first_run_guide()
    assert result == {"ok": True}
    assert api.settings.first_run_guide_done is True
    assert api.settings.local_runtime_prompt_seen is True


def test_complete_guide_refuses_while_busy(api, monkeypatch):
    monkeypatch.setattr(api, "_configuration_locked", lambda: True)
    result = api.complete_first_run_guide()
    assert result["ok"] is False


# ------------------------------------------------------ microphone test probe


def test_microphone_test_lifecycle(api, monkeypatch):
    started = {}

    class FakeMicTest:
        def start(self, device, on_level):
            started["device"] = device
            on_level(0.5)

        def stop(self):
            started["stopped"] = True

    monkeypatch.setattr("gui.web_api.MicTest", FakeMicTest)
    assert api.test_microphone_start() == {"ok": True}
    assert started["device"] is None
    # The level callback is published as a mic_test_level event (Task 8 reads it).
    assert any(
        event == {"kind": "mic_test_level", "payload": 0.5}
        for event in api.poll()
    )
    assert api.test_microphone_stop() == {"ok": True}
    assert started["stopped"] is True


def test_microphone_test_start_error(api, monkeypatch):
    class Boom:
        def start(self, device, on_level):
            raise OSError("no device")

    monkeypatch.setattr("gui.web_api.MicTest", Boom)
    result = api.test_microphone_start()
    assert result["ok"] is False
    assert result["error"]["key"] == "error.micTestFailed"

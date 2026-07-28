import queue
import threading
from types import SimpleNamespace

from gui.web_api import WebApi


def _api(monkeypatch):
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = WebApi.__new__(WebApi)
    from settings import Settings

    api.settings = Settings()
    api._settings_save_lock = threading.Lock()
    api._events = queue.Queue()
    return api


def test_set_glossary_persists_normalized_and_emits_settings(monkeypatch):
    api = _api(monkeypatch)

    result = api.set_glossary(["  Naliahach ", "naliahach", "", 7])

    assert result == {"ok": True, "glossary": ["Naliahach"]}
    assert api.settings.glossary == ["Naliahach"]
    events = {ev["kind"]: ev["payload"] for ev in api.poll()}
    assert events["settings"]["glossary"] == ["Naliahach"]


def test_set_glossary_rejected_while_locked(monkeypatch):
    api = _api(monkeypatch)
    api.session = SimpleNamespace()

    result = api.set_glossary(["X"])

    assert result["ok"] is False
    assert api.settings.glossary == []


def test_set_meeting_glossary_is_ephemeral(monkeypatch):
    save_calls = []
    monkeypatch.setattr("gui.web_api.save", lambda settings: save_calls.append(1))
    api = _api(monkeypatch)
    monkeypatch.setattr("gui.web_api.save", lambda settings: save_calls.append(1))

    result = api.set_meeting_glossary(["  Beta ", "beta", "Alpha"])

    assert result == {"ok": True, "meeting_glossary": ["Beta", "Alpha"]}
    assert api._meeting_glossary == ["Beta", "Alpha"]
    assert api.settings.glossary == []
    assert save_calls == []
    assert api.poll() == []


def test_initial_state_exposes_glossary_lists(monkeypatch):
    api = _api(monkeypatch)
    api.settings.glossary = ["Global"]
    api._meeting_glossary = ["Meeting"]
    api._last_wavs = []
    api._has_transcript = False
    api._transcription_state = "idle"
    api._analysis_state = "idle"
    api._analysis_error = ""
    api._last_analysis = None
    api._question_state = "idle"
    api._question_error = ""
    api._question_history = []
    api._capture_warning = ""
    api._models_snapshot = lambda: {}
    api._initial_local_setup_plan = lambda: {}
    api._device_state = lambda: {}
    api._update_snapshot = lambda: {}
    api._meeting_history = lambda: []
    monkeypatch.setattr("gui.web_api._recordings_storage_state", lambda: {})

    state = api.get_initial_state()

    assert state["glossary"] == ["Global"]
    assert state["meeting_glossary"] == ["Meeting"]

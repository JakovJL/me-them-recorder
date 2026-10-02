from __future__ import annotations

import queue
import threading
import time

from gui.web_api import WebApi
from settings import Settings


def _api() -> WebApi:
    api = WebApi.__new__(WebApi)
    api.settings = Settings(
        mode="call",
        engine="nemotron",
        live_transcription=True,
        live_transcription_method="streaming",
    )
    api.session = None
    api._events = queue.Queue()
    api._saving_recording = False
    api._transcribing = False
    api._batch_running = False
    api._live_download_lock = threading.Lock()
    api._live_download_thread = None
    api._live_download_cancel = threading.Event()
    api._live_download_state = None
    api.get_local_setup_plan = lambda: {"supported": False, "ready": True}
    api._check_required_models_ready = lambda *args, **kwargs: None
    return api


def test_start_refuses_streaming_before_capture_when_components_missing():
    api = _api()
    api._live_setup_snapshot = lambda: {
        "ready": False,
        "missing": ["runtime", api.settings.live_streaming_model],
    }

    result = api.start_recording()

    assert result["ok"] is False
    assert result["needs_live_setup"] is True
    assert result["error"]["key"] == "error.liveSetupRequired"
    assert api.session is None


def test_live_model_download_reports_progress_and_final_snapshot(monkeypatch):
    import live_model_manager

    api = _api()
    api._configuration_locked = lambda **_kwargs: False
    monkeypatch.setattr(
        live_model_manager,
        "download_model",
        lambda _model, progress=None, cancel=None: progress(10, 10),
    )
    api._models_snapshot = lambda: {
        "live_streaming": {"models": [], "runtime": {}, "download": None}
    }

    result = api.download_live_model(api.settings.live_streaming_model)
    assert result == {"ok": True}
    deadline = time.monotonic() + 5
    while api._live_download_thread is not None and time.monotonic() < deadline:
        time.sleep(0.01)

    events = api.poll()
    assert any(event["kind"] == "live_download" for event in events)
    assert events[-1]["kind"] == "models_state"


def test_get_live_setup_validates_selected_model(monkeypatch, tmp_path):
    import live_model_manager
    import live_runtime_manager

    api = _api()
    selected_id = api.settings.live_streaming_model
    monkeypatch.setattr(
        live_runtime_manager,
        "snapshot",
        lambda: {"ready": True, "version": "test"},
    )
    monkeypatch.setattr(
        live_model_manager,
        "snapshot",
        lambda: {
            "models": [{"id": selected_id, "downloaded": True}],
            "total_bytes": 1,
            "cache_path": str(tmp_path),
        },
    )
    path = tmp_path / "model.gguf"
    path.write_bytes(b"model")
    monkeypatch.setattr(live_model_manager, "validate_model", lambda _id: path)

    setup = api._live_setup_snapshot()

    assert setup["ready"] is True
    assert setup["missing"] == []
    assert api._live_validated_model == (selected_id, path)

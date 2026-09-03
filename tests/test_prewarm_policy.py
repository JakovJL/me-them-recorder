"""Startup prewarm policy: never warm an engine the session cannot use."""
from __future__ import annotations

import queue
import threading

import gui.web_api as web_api
from gui.web_api import WebApi
from settings import Settings


def _api(**overrides) -> WebApi:
    api = WebApi.__new__(WebApi)
    settings = Settings(
        engine="local",
        mode="call",
        whisper_model="medium",
        live_transcription=True,
        live_transcription_method="streaming",
        post_stop_transcription="keep_quick",
    )
    for key, value in overrides.items():
        setattr(settings, key, value)
    api.settings = settings
    api._events = queue.Queue()
    api._models_lock = threading.Lock()
    api._download_state = None
    api._prewarm_thread = None
    api._download_thread = None
    api._live_validated_model = None
    return api


def _idle_setup(monkeypatch, *, ready: bool, engine_calls: list) -> None:
    monkeypatch.setattr(web_api.runtime_manager, "use_external_runtime", lambda: False)
    monkeypatch.setattr(
        web_api.model_manager, "is_whisper_downloaded", lambda *_a, **_k: True
    )

    class FakeEngine:
        def _ensure_model(self, _params):
            engine_calls.append("warm")

    import transcribe.engine_pool as engine_pool

    def fake_get_engine(_key, _model=None):
        engine_calls.append("get")
        return FakeEngine()

    monkeypatch.setattr(engine_pool, "get_engine", fake_get_engine)
    monkeypatch.setattr(
        WebApi, "get_live_streaming_setup",
        lambda self, validate=True: {"ready": ready},
    )


def _join(api: WebApi) -> None:
    thread = api._prewarm_thread
    if thread is not None:
        thread.join(timeout=5)


def test_startup_prewarm_skipped_for_streaming_keep_quick(monkeypatch):
    """Call/Online + streaming live + ready setup + Keep Quick never uses
    the local Whisper engine: the native sidecar produces the transcript and
    no second pass runs. Loading gigabytes of WhisperX into VRAM at startup
    only competes with the Vulkan sidecar for memory."""
    api = _api()
    engine_calls: list = []
    _idle_setup(monkeypatch, ready=True, engine_calls=engine_calls)

    api._prewarm_at_startup()
    _join(api)

    assert engine_calls == []
    assert api._download_state is None
    assert api._prewarm_thread is None


def test_startup_prewarm_runs_when_improve_configured(monkeypatch):
    """auto_improve needs the engine at Stop; streaming readiness alone must
    not suppress the warm."""
    api = _api(post_stop_transcription="auto_improve")
    engine_calls: list = []
    _idle_setup(monkeypatch, ready=True, engine_calls=engine_calls)

    api._prewarm_at_startup()
    _join(api)

    assert engine_calls == ["get", "warm"]


def test_startup_prewarm_runs_when_streaming_not_installed(monkeypatch):
    """Without the streaming runtime/model the recording falls back to the
    ordinary paths, so the engine stays relevant."""
    api = _api()
    engine_calls: list = []
    _idle_setup(monkeypatch, ready=False, engine_calls=engine_calls)

    api._prewarm_at_startup()
    _join(api)

    assert engine_calls == ["get", "warm"]


def test_flipping_post_stop_back_to_improve_retriggers_prewarm(monkeypatch):
    """A settings change that makes the engine needed again must warm it —
    startup skipped it, so nothing else would."""
    api = _api()
    _idle_setup(monkeypatch, ready=True, engine_calls=[])
    api._configuration_locked = lambda: False
    api._persist_settings = lambda: None
    calls: list = []
    monkeypatch.setattr(api, "_prewarm_local_engine", lambda size: calls.append(size))

    assert api.set_post_stop_transcription("auto_improve") == {
        "ok": True, "value": "auto_improve",
    }
    assert calls == ["medium"]

    # Staying in a needed configuration must not spam re-warms.
    calls.clear()
    assert api.set_post_stop_transcription("ask")["ok"] is True
    assert calls == []


def test_explicit_prewarm_is_not_suppressed_in_idle_config(monkeypatch):
    """Picking a Whisper size (set_model/download finish) is intent to use
    the engine — the idle heuristic must not gate those explicit warms."""
    api = _api()
    engine_calls: list = []
    _idle_setup(monkeypatch, ready=True, engine_calls=engine_calls)

    api._prewarm_local_engine("medium")
    _join(api)

    assert engine_calls == ["get", "warm"]


def test_nemotron_engine_never_prewarms_whisper(monkeypatch):
    """The Nemotron engine never runs WhisperX in the session: its final is
    the native replay. Startup must not warm Whisper even when the live
    setup is missing, and regardless of the recording mode (Room falls
    back to Whisper, but that path loads on demand like a later Improve)."""
    api = _api(engine="nemotron")
    engine_calls: list = []
    _idle_setup(monkeypatch, ready=False, engine_calls=engine_calls)

    assert api._local_engine_idle_at_startup() is True
    api.settings.mode = "room"
    assert api._local_engine_idle_at_startup() is True

    api._prewarm_at_startup()
    _join(api)

    assert engine_calls == []
    assert api._prewarm_thread is None

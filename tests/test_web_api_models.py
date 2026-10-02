import queue
import threading
import time
from types import SimpleNamespace

import pytest

from conftest import make_whisper_cache
from gui.web_api import WebApi


def _models_api(monkeypatch, tmp_path):
    import gui.web_api as web_api

    monkeypatch.setattr(web_api, "MODELS_CACHE", tmp_path)
    api = WebApi.__new__(WebApi)
    from settings import Settings

    api.settings = Settings()
    api._events = queue.Queue()
    api._models_lock = threading.Lock()
    api._download_state = None
    api._download_thread = None
    api._prewarm_thread = None
    api._download_cancel = threading.Event()
    api._download_gen = 0
    api._hf_key = ""
    api.session = None
    api._saving_recording = False
    api._transcribing = False
    api._analyzing = False
    api._asking_question = False
    return api


def test_models_snapshot_reports_catalog_and_active(monkeypatch, tmp_path):
    api = _models_api(monkeypatch, tmp_path)
    make_whisper_cache(tmp_path, "medium", marker=False)

    state = api._models_snapshot()

    by_id = {m["id"]: m for m in state["models"]}
    assert by_id["whisper-medium"]["downloaded"] is True
    assert by_id["whisper-small"]["downloaded"] is False
    assert state["active_whisper"] == "large-v3-turbo"
    assert state["has_hf_token"] is False
    assert state["download"] is None


def test_download_model_runs_worker_and_emits_events(monkeypatch, tmp_path):
    import gui.web_api as web_api

    api = _models_api(monkeypatch, tmp_path)
    calls = []

    def fake_download(model_id, token="", cache=None, progress=None, cancel=None):
        calls.append((model_id, str(cache)))
        progress(50, 100)
        progress(100, 100)

    monkeypatch.setattr(web_api.model_manager, "download_model", fake_download)

    assert api.download_model("whisper-small") == {"ok": True}
    api._download_thread.join(timeout=5)

    events = api.poll()
    kinds = [e["kind"] for e in events]
    assert calls == [("whisper-small", str(tmp_path))]
    assert kinds.count("models_state") >= 2
    assert "model_download" in kinds
    final = [e for e in events if e["kind"] == "models_state"][-1]["payload"]
    assert final["download"] is None


def test_download_model_gate_ignores_analysis_but_not_transcription(monkeypatch, tmp_path):
    """Choosing an undownloaded model for the NEXT pass mid-analysis must be
    able to start its fetch; the capture-chain lock (transcription/recording)
    still refuses. ``find_model`` is stubbed to None so the test stops right
    after the lock gate without starting a real download thread."""
    api = _models_api(monkeypatch, tmp_path)
    monkeypatch.setattr("model_manager.find_model", lambda model_id: None)

    api._analyzing = True
    result = api.download_model("whisper-small")
    assert result["error"]["key"] == "error.modelNotFound", "analysis must not block the fetch"

    api._analyzing = False
    api._transcribing = True
    result = api.download_model("whisper-small")
    assert result["error"]["key"] == "error.modelsBusy", "capture work still locks downloads"


def test_download_live_model_gate_ignores_analysis(monkeypatch, tmp_path):
    api = _models_api(monkeypatch, tmp_path)
    monkeypatch.setattr("live_model_manager.find_live_model", lambda model_id: None)

    api._analyzing = True
    result = api.download_live_model("nemotron-3.5-asr-streaming-0.6b-Q4_K_M")

    assert result["error"]["key"] == "error.modelNotFound", "analysis must not block the fetch"


def test_downloaded_active_whisper_model_is_prewarmed(monkeypatch, tmp_path):
    import gui.web_api as web_api

    api = _models_api(monkeypatch, tmp_path)
    api.settings.engine = "local"
    api.settings.whisper_model = "medium"
    warmed = threading.Event()

    def fake_download(model_id, token="", cache=None, progress=None, cancel=None):
        make_whisper_cache(tmp_path, "medium", marker=False)

    class FakeEngine:
        def _ensure_model(self, params):
            warmed.set()

    monkeypatch.setattr(web_api.model_manager, "download_model", fake_download)
    monkeypatch.setattr(
        "transcribe.engine_pool.get_engine", lambda key, model=None: FakeEngine()
    )

    assert api.download_model("whisper-medium") == {"ok": True}
    download_thread = api._download_thread
    download_thread.join(timeout=5)

    assert warmed.wait(timeout=5)


def test_download_model_rejects_second_concurrent_download(monkeypatch, tmp_path):
    import gui.web_api as web_api

    api = _models_api(monkeypatch, tmp_path)
    release = threading.Event()

    def blocking_download(model_id, token="", cache=None, progress=None, cancel=None):
        release.wait(timeout=5)

    monkeypatch.setattr(web_api.model_manager, "download_model", blocking_download)

    assert api.download_model("whisper-small")["ok"] is True
    result = api.download_model("whisper-medium")
    assert result["ok"] is False
    assert result["error"]["key"] == "error.modelDownloadRunning"
    release.set()
    api._download_thread.join(timeout=5)


def test_download_pyannote_without_token_fails_fast(monkeypatch, tmp_path):
    api = _models_api(monkeypatch, tmp_path)
    result = api.download_model("pyannote-3.1")
    assert result["ok"] is False
    assert result["error"]["key"] == "error.modelNoToken"


def test_download_error_keeps_error_state_until_cancel(monkeypatch, tmp_path):
    import gui.web_api as web_api

    api = _models_api(monkeypatch, tmp_path)

    def failing_download(model_id, token="", cache=None, progress=None, cancel=None):
        raise web_api.model_manager.ModelError("network", "offline")

    monkeypatch.setattr(web_api.model_manager, "download_model", failing_download)

    api.download_model("whisper-small")
    api._download_thread.join(timeout=5)
    state = api._models_snapshot()
    assert state["download"]["state"] == "error"
    assert state["download"]["error"]["key"] == "error.modelNetwork"

    api.cancel_model_download()
    assert api._models_snapshot()["download"] is None


def test_delete_model_removes_dir_and_emits_state(monkeypatch, tmp_path):
    import model_manager

    api = _models_api(monkeypatch, tmp_path)
    target = make_whisper_cache(tmp_path, "small", b"x" * 10, marker=False)
    expected_freed = model_manager.dir_bytes(target)
    monkeypatch.setattr("transcribe.engine_pool.clear_engine_cache", lambda: None)

    result = api.delete_model("whisper-small")

    assert result["ok"] is True
    assert result["freed_bytes"] == expected_freed
    assert any(e["kind"] == "models_state" for e in api.poll())


def test_delete_active_model_is_refused(monkeypatch, tmp_path):
    api = _models_api(monkeypatch, tmp_path)
    make_whisper_cache(tmp_path, "large-v3-turbo", marker=False)

    result = api.delete_model("whisper-large-v3-turbo")

    assert result["ok"] is False
    assert result["error"]["key"] == "error.modelDeleteActive"


def test_delete_active_whisper_allowed_when_engine_is_not_local(monkeypatch, tmp_path):
    import model_manager

    api = _models_api(monkeypatch, tmp_path)
    api.settings.engine = "nemotron"
    target = make_whisper_cache(tmp_path, "small", b"x" * 10, marker=False)
    expected_freed = model_manager.dir_bytes(target)
    monkeypatch.setattr("transcribe.engine_pool.clear_engine_cache", lambda: None)

    result = api.delete_model("whisper-small")

    assert result["ok"] is True
    assert result["freed_bytes"] == expected_freed


def test_delete_connected_live_quant_is_refused(monkeypatch, tmp_path):
    api = _models_api(monkeypatch, tmp_path)
    api.settings.engine = "nemotron"
    api.settings.live_streaming_model = "nemotron-3.5-asr-streaming-q4"
    api._live_download_lock = threading.Lock()
    api._live_download_thread = None

    result = api.delete_live_model("nemotron-3.5-asr-streaming-q4")

    assert result["ok"] is False
    assert result["error"]["key"] == "error.modelDeleteActive"


def test_delete_is_blocked_while_busy(monkeypatch, tmp_path):
    api = _models_api(monkeypatch, tmp_path)
    api._transcribing = True
    make_whisper_cache(tmp_path, "small", marker=False)

    result = api.delete_model("whisper-small")

    assert result["ok"] is False
    assert result["error"]["key"] == "error.modelsBusy"


def test_delete_is_blocked_while_model_is_prewarming(monkeypatch, tmp_path):
    api = _models_api(monkeypatch, tmp_path)
    api._prewarm_thread = object()
    make_whisper_cache(tmp_path, "small", marker=False)

    result = api.delete_model("whisper-small")

    assert result["ok"] is False
    assert result["error"]["key"] == "error.modelsBusy"


def test_clear_all_models_removes_active_too(monkeypatch, tmp_path):
    import model_manager

    api = _models_api(monkeypatch, tmp_path)
    small = make_whisper_cache(tmp_path, "small", b"a" * 10, marker=False)
    medium = make_whisper_cache(tmp_path, "medium", b"b" * 20, marker=False)
    expected_freed = model_manager.dir_bytes(small) + model_manager.dir_bytes(medium)
    monkeypatch.setattr("transcribe.engine_pool.clear_engine_cache", lambda: None)

    result = api.clear_all_models()

    assert result["ok"] is True
    assert result["freed_bytes"] == expected_freed
    assert not small.exists()
    assert not medium.exists()


def test_set_model_emits_models_state_with_active_whisper(monkeypatch, tmp_path):
    api = _models_api(monkeypatch, tmp_path)
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api.settings.engine = "local"

    api.set_model("large-v3")

    states = [e["payload"] for e in api.poll() if e["kind"] == "models_state"]
    assert states, "set_model must push a models_state event"
    assert states[-1]["active_whisper"] == "large-v3"


@pytest.mark.parametrize(
    ("engine", "mode", "missing_name"),
    [
        ("local", "call", "Whisper small"),
        ("groq", "room", "pyannote 3.1"),
    ],
)
def test_transcription_worker_errors_when_required_model_missing(
    monkeypatch, tmp_path, engine, mode, missing_name,
):
    """Regression: after start_recording refuses, the only way to reach
    the transcription worker with a missing model is a direct call (e.g.
    user deletes the active model mid-recording). The worker MUST surface
    an error event and MUST NOT silently trigger a download."""
    import gui.web_api as web_api
    from settings import Settings

    monkeypatch.setattr(web_api, "MODELS_CACHE", tmp_path)
    api = WebApi.__new__(WebApi)
    api.settings = Settings(engine=engine, whisper_model="small", mode=mode)
    api._events = queue.Queue()
    api._gen_lock = threading.Lock()
    api._gen = 0
    api._transcribe_state_lock = threading.Lock()
    api._content_gen = 0
    api._transcribing = False
    api._analyzing = False
    api._asking_question = False
    api._has_transcript = False
    api._last_segments = []
    api._last_segments_raw = []
    api._last_transcript_is_draft = False
    api._last_mode = mode
    api._last_stem = "stem"
    api._channel_health = lambda s: {}
    api._groq_key = ""
    api._hf_key = ""
    api._openrouter_key = ""
    api._prewarm_thread = None
    api._live_segments = []
    api._live_segments_lock = threading.Lock()
    api._models_lock = threading.Lock()
    api._download_state = None
    api._download_thread = None
    api._download_cancel = threading.Event()
    api._download_gen = 0
    api._last_analysis = None
    api._question_state = "idle"
    api._question_history = []

    monkeypatch.setattr("credentials.activate_tokens", lambda *a, **k: None)
    monkeypatch.setattr(
        "transcribe.fallback.probe_cloud",
        lambda key: SimpleNamespace(ok=True, reason=""),
    )

    download_calls = []

    def boom_download(*args, **kwargs):
        download_calls.append((args, kwargs))
        raise AssertionError("silent auto-download triggered by transcription worker")

    monkeypatch.setattr(web_api.model_manager, "download_model", boom_download)
    monkeypatch.setattr(web_api, "save", lambda s: None)

    wav = {"me": str(tmp_path / "me.wav"), "them": str(tmp_path / "them.wav")}
    (tmp_path / "me.wav").write_bytes(b"")
    (tmp_path / "them.wav").write_bytes(b"")

    assert api._start_transcription(wav, stem="stem", mode_key=mode) is True
    for _ in range(50):
        done = all(
            not t.is_alive()
            for t in threading.enumerate()
            if t.name == "transcribe"
        )
        if done:
            break
        time.sleep(0.1)

    events = api.poll()
    assert download_calls == [], (
        f"silent auto-download triggered: {download_calls}"
    )
    errors = [e["payload"] for e in events if e["kind"] == "error"]
    assert errors, "worker must emit an error when a required model is missing"
    assert errors[-1]["params"]["name"] == missing_name


def test_set_model_prewarms_local_engine_in_background(monkeypatch, tmp_path):
    import gui.web_api as web_api

    monkeypatch.setattr(web_api, "MODELS_CACHE", tmp_path)
    api = _models_api(monkeypatch, tmp_path)
    api.settings.engine = "local"
    api.settings.whisper_model = "medium"
    api._prewarm_thread = None
    monkeypatch.setattr(web_api, "save", lambda s: None)

    make_whisper_cache(tmp_path, "small", marker=False)

    calls = []
    warmed = threading.Event()

    class _FakeEngine:
        def _ensure_model(self, params):
            calls.append(("ensure", params))
            warmed.set()

    def fake_get_engine(engine_key, model):
        calls.append(("get_engine", engine_key, model))
        return _FakeEngine()

    monkeypatch.setattr("transcribe.engine_pool.get_engine", fake_get_engine)

    api.set_model("small")
    assert warmed.wait(timeout=5)

    assert ("get_engine", "local", "small") in calls
    assert any(c[0] == "ensure" for c in calls)


def test_prewarm_skipped_when_model_not_downloaded(monkeypatch, tmp_path):
    import gui.web_api as web_api

    monkeypatch.setattr(web_api, "MODELS_CACHE", tmp_path)
    api = _models_api(monkeypatch, tmp_path)
    api.settings.engine = "local"
    api._prewarm_thread = None
    monkeypatch.setattr(web_api, "save", lambda s: None)

    api.set_model("small")
    assert api._prewarm_thread is None


def test_prewarm_does_not_restart_while_already_running(monkeypatch, tmp_path):
    import gui.web_api as web_api

    monkeypatch.setattr(web_api, "MODELS_CACHE", tmp_path)
    api = _models_api(monkeypatch, tmp_path)
    api.settings.engine = "local"
    api._prewarm_thread = None
    monkeypatch.setattr(web_api, "save", lambda s: None)

    make_whisper_cache(tmp_path, "small", marker=False)

    release = threading.Event()
    started = threading.Event()

    class _FakeEngine:
        def _ensure_model(self, params):
            started.set()
            release.wait(timeout=5)

    def fake_get_engine(engine_key, model):
        return _FakeEngine()

    monkeypatch.setattr("transcribe.engine_pool.get_engine", fake_get_engine)

    api.set_model("small")
    assert started.wait(timeout=2)
    first_thread = api._prewarm_thread
    api.set_model("small")
    assert api._prewarm_thread is first_thread
    release.set()
    first_thread.join(timeout=5)

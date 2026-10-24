import queue
import threading
import time
from types import SimpleNamespace

from gui.web_api import DeviceChoice, WebApi


def _api_with_settings(monkeypatch):
    api = WebApi.__new__(WebApi)
    from settings import Settings

    api.settings = Settings()
    api._settings_save_lock = threading.Lock()
    return api


def test_set_delete_wav(monkeypatch):
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = _api_with_settings(monkeypatch)
    api.set_delete_wav(True)
    assert api.settings.delete_wav_after is True
    api.set_delete_wav(0)
    assert api.settings.delete_wav_after is False


def test_set_auto_save_analysis(monkeypatch):
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()

    api.set_auto_save_analysis(False)

    assert api.settings.auto_save_analysis is False
    events = {ev["kind"]: ev["payload"] for ev in api.poll()}
    assert events["settings"]["auto_save_analysis"] is False


def test_set_glossary_auto_apply(monkeypatch):
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()

    api.set_glossary_auto_apply(True)

    assert api.settings.glossary_auto_apply is True
    events = {ev["kind"]: ev["payload"] for ev in api.poll()}
    assert events["settings"]["glossary_auto_apply"] is True

    api.set_glossary_auto_apply(0)
    assert api.settings.glossary_auto_apply is False


def test_set_analysis_reasoning(monkeypatch):
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()

    api.set_analysis_reasoning(False)

    assert api.settings.analysis_reasoning is False
    events = {ev["kind"]: ev["payload"] for ev in api.poll()}
    assert events["settings"]["analysis_reasoning"] is False

    api.set_analysis_reasoning(1)
    assert api.settings.analysis_reasoning is True


def test_set_glossary_auto_apply_refused_while_locked(monkeypatch):
    from gui.web_api import _msg

    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()
    monkeypatch.setattr(api, "_reject_locked_configuration", lambda: True)

    result = api.set_glossary_auto_apply(True)

    assert result["ok"] is False
    assert api.settings.glossary_auto_apply is False


def test_set_engine_updates_model_values(monkeypatch):
    from config import ENGINES, GROQ_MODELS, WHISPER_MODELS

    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()

    groq_label = next(e.key for e in ENGINES if e.key == "groq")
    whisper_label = next(e.key for e in ENGINES if e.key == "local")

    api.set_engine(groq_label)
    assert api.settings.engine == "groq"
    events = {ev["kind"]: ev["payload"] for ev in api.poll()}
    assert events["settings"]["model_values"] == list(GROQ_MODELS)
    assert events["settings"]["model"] in GROQ_MODELS

    api.set_engine(whisper_label)
    assert api.settings.engine == "local"
    events = {ev["kind"]: ev["payload"] for ev in api.poll()}
    assert events["settings"]["model_values"] == list(WHISPER_MODELS)
    assert events["settings"]["model"] in WHISPER_MODELS


# --- selection-time cloud probe -------------------------------------------


def _wait_cloud_probe_done(api, timeout=2.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and getattr(api, "_cloud_probe_active", False):
        time.sleep(0.005)


def test_cloud_selection_probe_pushes_reason_on_failure(monkeypatch):
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    from transcribe import fallback
    from transcribe.fallback import CloudProbe

    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()
    api._groq_key = "k"
    calls = []
    blocked = {"key": "error.cloudRegionBlocked", "params": {}}

    def _blocked(engine):
        calls.append(engine)
        return CloudProbe(False, blocked)

    monkeypatch.setattr(fallback, "probe_cloud", _blocked)

    api._warn_if_cloud_unreachable()
    _wait_cloud_probe_done(api)

    assert calls == ["groq"]
    warns = [ev["payload"] for ev in api.poll() if ev["kind"] == "warn"]
    assert warns == [blocked]


def test_cloud_selection_probe_silent_when_available(monkeypatch):
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    from transcribe import fallback
    from transcribe.fallback import CloudProbe

    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()
    api._groq_key = "k"
    monkeypatch.setattr(fallback, "probe_cloud", lambda engine: CloudProbe(True))

    api._warn_if_cloud_unreachable()
    _wait_cloud_probe_done(api)

    assert api.poll() == []


def test_cloud_selection_probe_skipped_without_key(monkeypatch):
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    from transcribe import fallback

    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()

    def _forbidden(engine):
        raise AssertionError("probe must not run without a key")

    monkeypatch.setattr(fallback, "probe_cloud", _forbidden)

    api._warn_if_cloud_unreachable()
    assert api.poll() == []
    assert getattr(api, "_cloud_probe_active", False) is False


def test_cloud_selection_probe_debounces_while_active(monkeypatch):
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    from transcribe import fallback

    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()
    api._groq_key = "k"
    api._cloud_probe_active = True

    def _forbidden(engine):
        raise AssertionError("probe must not run while one is active")

    monkeypatch.setattr(fallback, "probe_cloud", _forbidden)

    api._warn_if_cloud_unreachable()
    api._cloud_probe_active = False
    assert api.poll() == []


def test_set_engine_groq_runs_the_selection_probe(monkeypatch):
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    from transcribe import fallback
    from transcribe.fallback import CloudProbe

    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()
    api._groq_key = "k"
    blocked = {"key": "error.cloudRegionBlocked", "params": {}}
    monkeypatch.setattr(
        fallback, "probe_cloud", lambda engine: CloudProbe(False, blocked)
    )

    assert api.set_engine("groq")["ok"] is True
    _wait_cloud_probe_done(api)

    warns = [ev["payload"] for ev in api.poll() if ev["kind"] == "warn"]
    assert {"key": "warn.cloudEngine", "params": {}} in warns
    assert blocked in warns


def test_switching_away_from_local_releases_the_local_engine(monkeypatch):
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()
    api.settings.engine = "local"
    monkeypatch.setattr(
        api,
        "get_local_setup_plan",
        lambda engine, mode: {"supported": True, "ready": True},
    )
    released = []
    monkeypatch.setattr(
        "transcribe.engine_pool.release_local_engines",
        lambda: released.append(True) or 1,
    )

    api.set_engine("nemotron")

    assert api.settings.engine == "nemotron"
    assert released == [True], "a live engine must not inherit WhisperX's memory"
    # Unloading a resident model is a consequence the user must be told about.
    assert any(
        ev["kind"] == "warn"
        and ev["payload"] == {"key": "warn.localEngineReleased", "params": {}}
        for ev in api.poll()
    ), "releasing the engine must be reported"


def test_switching_engines_without_a_warm_engine_says_nothing(monkeypatch):
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()
    api.settings.engine = "local"
    monkeypatch.setattr(
        api,
        "get_local_setup_plan",
        lambda engine, mode: {"supported": True, "ready": True},
    )
    # Nothing was resident, so nothing was cleared and there is nothing to say.
    monkeypatch.setattr(
        "transcribe.engine_pool.release_local_engines", lambda: 0
    )

    api.set_engine("nemotron")

    assert [ev for ev in api.poll() if ev["kind"] == "warn"] == []


def test_staying_on_local_keeps_the_warmed_engine(monkeypatch):
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()
    api.settings.engine = "local"
    released = []
    monkeypatch.setattr(
        "transcribe.engine_pool.release_local_engines",
        lambda: released.append(True) or 1,
    )

    api.set_engine("local", "medium")

    assert api.settings.engine == "local"
    assert released == [], "a local-to-local change still needs the warmed model"


def test_prewarm_completing_after_an_engine_switch_reports_the_release(
    monkeypatch,
):
    """A prewarm that outlives the switch drops its model and must say so.

    The switch itself found nothing resident and stayed silent; the background
    load lands afterwards, is dropped here, and the next local pass pays a cold
    load — exactly the consequence the durable message log exists to surface.
    """
    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()
    api._models_lock = threading.Lock()
    api._prewarm_thread = None
    api._download_thread = None
    api._download_state = None
    api._models_snapshot = lambda: {}
    api.settings.engine = "local"

    entered = threading.Event()
    release = threading.Event()

    def warm(_params):
        entered.set()
        release.wait(timeout=5)

    warm_engine = SimpleNamespace(_ensure_model=warm)
    monkeypatch.setattr(
        "transcribe.engine_pool.get_engine", lambda key, model=None: warm_engine
    )
    monkeypatch.setattr(
        "model_manager.is_whisper_downloaded", lambda size, cache: True
    )
    monkeypatch.setattr(
        "transcribe.engine_pool.release_local_engines", lambda: 1
    )

    api._prewarm_local_engine("small")
    assert entered.wait(timeout=5), "the prewarm must reach the model load"
    # The user leaves the local engine while the background load is in flight.
    api.settings.engine = "nemotron"
    release.set()
    api._prewarm_thread.join(timeout=5)

    assert any(
        ev["kind"] == "warn"
        and ev["payload"] == {"key": "warn.localEngineReleased", "params": {}}
        for ev in api.poll()
    ), "the prewarm release must be reported like the switch's release"


def _prewarm_state() -> dict:
    return {
        "model_id": "whisper-large-v3-turbo",
        "state": "prewarming",
        "done_bytes": 0,
        "total_bytes": 0,
        "speed_bps": 0.0,
        "eta_seconds": 0.0,
        "error": None,
    }


def test_set_engine_clears_prewarm_state_when_leaving_local(monkeypatch):
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()
    api._models_lock = threading.Lock()
    api.settings.engine = "local"
    api._download_state = _prewarm_state()

    result = api.set_engine("groq")

    assert result["ok"] is True
    assert api._download_state is None, "leaving local must drop the prewarm state"
    kinds = [ev["kind"] for ev in api.poll()]
    assert "models_state" in kinds, "clearing prewarm must re-emit models_state"


def test_set_engine_keeps_prewarm_state_when_staying_or_returning_local(monkeypatch):
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()
    api._models_lock = threading.Lock()
    api.settings.engine = "groq"
    prewarm = _prewarm_state()
    api._download_state = prewarm

    result = api.set_engine("local")

    assert result["ok"] is True
    assert api._download_state is prewarm, "selecting local must keep the prewarm state"


def test_local_setup_plan_lists_runtime_and_active_whisper(monkeypatch):
    api = _api_with_settings(monkeypatch)
    api._hf_key = ""
    monkeypatch.setattr("runtime_manager.use_external_runtime", lambda: True)
    monkeypatch.setattr(
        "runtime_manager.runtime_snapshot",
        lambda: {
            "version": "test",
            "installed": False,
            "download_bytes": 100,
            "disk_bytes": 300,
        },
    )
    monkeypatch.setattr("model_manager.is_whisper_downloaded", lambda *args: False)

    plan = api.get_local_setup_plan("local", "call")

    assert plan["ready"] is False
    assert [item["id"] for item in plan["components"]] == [
        "runtime", "whisper-large-v3-turbo"
    ]
    assert plan["download_bytes"] > 100

    api.settings.engine = "groq"
    api.settings.local_runtime_prompt_seen = False
    api.settings.first_run_guide_done = True
    initial = api._initial_local_setup_plan()
    assert initial["engine"] == "local"
    assert initial["prompt_on_start"] is True


def test_local_setup_plan_labels_cpu_runtime(monkeypatch):
    api = _api_with_settings(monkeypatch)
    api._hf_key = ""
    monkeypatch.setattr("runtime_manager.use_external_runtime", lambda: True)
    monkeypatch.setattr(
        "runtime_manager.runtime_snapshot",
        lambda: {
            "version": "cpu-v3",
            "installed": False,
            "device": "cpu",
            "download_bytes": 100,
            "disk_bytes": 300,
        },
    )
    monkeypatch.setattr("model_manager.is_whisper_downloaded", lambda *args: True)

    plan = api.get_local_setup_plan("local", "call")

    assert plan["components"][0]["name_key"] == "localSetup.componentRuntimeCpu"


def test_local_setup_plan_can_price_whisper_small(monkeypatch):
    api = _api_with_settings(monkeypatch)
    api._hf_key = ""
    import model_manager

    monkeypatch.setattr("runtime_manager.use_external_runtime", lambda: True)
    monkeypatch.setattr(
        "runtime_manager.runtime_snapshot",
        lambda: {
            "version": "test",
            "installed": False,
            "download_bytes": 100,
            "disk_bytes": 300,
        },
    )
    monkeypatch.setattr("model_manager.is_whisper_downloaded", lambda *args: False)

    plan = api.get_local_setup_plan("local", "call", whisper_model="small")

    assert [item["id"] for item in plan["components"]] == [
        "runtime", "whisper-small"
    ]
    assert (
        plan["components"][1]["download_bytes"]
        == model_manager.find_model("whisper-small").approx_bytes
    )
    # The disclosure override prices a size without persisting it.
    assert api.settings.whisper_model == "large-v3-turbo"


def test_set_engine_selects_promised_model_before_setup_dialog(monkeypatch):
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()
    api.settings.engine = "groq"
    monkeypatch.setattr("runtime_manager.use_external_runtime", lambda: True)
    monkeypatch.setattr(
        "runtime_manager.runtime_snapshot",
        lambda: {
            "version": "test",
            "installed": False,
            "download_bytes": 100,
            "disk_bytes": 300,
        },
    )
    monkeypatch.setattr("model_manager.is_whisper_downloaded", lambda *args: False)

    result = api.set_engine("local", "small")

    assert result["needs_local_setup"] is True
    assert [item["id"] for item in result["local_setup"]["components"]] == [
        "runtime", "whisper-small"
    ]
    # The promised model is part of the engine intent: it is selected even
    # on the dialog path (the installer rereads it from settings), routed
    # by the TARGET engine, and never switches the engine itself.
    assert api.settings.whisper_model == "small"
    assert api.settings.groq_model == "whisper-large-v3-turbo"
    assert api.settings.engine == "groq"


def test_set_engine_missing_native_quant_skips_setup_dialog(monkeypatch):
    import live_model_manager
    from live_model_manager import DEFAULT_NATIVE_MODEL

    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()
    api.settings.engine = "groq"
    # The requested quant is stated instead of inherited: the bypass is keyed
    # by that exact id, so a change of the catalog default must not silently
    # retarget what this test exercises.
    api.settings.native_model = DEFAULT_NATIVE_MODEL
    monkeypatch.setattr("runtime_manager.use_external_runtime", lambda: True)
    monkeypatch.setattr(
        "runtime_manager.runtime_snapshot",
        lambda: {
            "version": "test",
            "installed": True,
            "download_bytes": 0,
            "disk_bytes": 0,
        },
    )
    monkeypatch.setattr(live_model_manager, "is_downloaded", lambda model_id: False)
    monkeypatch.setattr(
        live_model_manager,
        "find_live_model",
        lambda model_id: type(
            "Info", (), {"display_name": "Parakeet", "download_bytes": 514_000_000}
        )(),
    )
    monkeypatch.setattr(
        "live_runtime_manager.supports_offline", lambda: True
    )
    monkeypatch.setattr(
        api,
        "_live_setup_snapshot",
        lambda validate=False: {"runtime": {"ready": True}, "model": {"downloaded": False}},
    )

    result = api.set_engine("native", DEFAULT_NATIVE_MODEL)

    # The only missing piece is the requested model itself: the Models-tab
    # confirm flow owns that download, so the first-run setup dialog must
    # not replay here.
    assert "needs_local_setup" not in result
    assert result["ok"] is True
    assert result["engine"] == "native"
    assert api.settings.engine == "native"


def test_set_engine_local_missing_whisper_skips_setup_dialog(monkeypatch):
    """The whisper component is `whisper-{size}`, not a bare size: with a
    ready runtime an explicit Whisper pick is the same "download the model I
    just confirmed" flow as a live quant, so the setup dialog must not replay
    either (it used to, because only live ids were exempt)."""
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()
    api.settings.engine = "groq"
    monkeypatch.setattr("runtime_manager.use_external_runtime", lambda: True)
    monkeypatch.setattr(
        "runtime_manager.runtime_snapshot",
        lambda: {
            "version": "test",
            "installed": True,
            "download_bytes": 0,
            "disk_bytes": 0,
        },
    )
    monkeypatch.setattr("model_manager.is_whisper_downloaded", lambda *args: False)

    result = api.set_engine("local", "medium")

    assert "needs_local_setup" not in result
    assert result["ok"] is True
    assert result["engine"] == "local"
    assert result["model"] == "medium"
    assert api.settings.whisper_model == "medium"


def test_set_engine_local_without_requested_model_keeps_setup_dialog(monkeypatch):
    """The sidebar's Type segment calls set_engine(engine) with no model and
    no confirm of its own, so a missing remembered Whisper size must reach
    the consent dialog instead of silently activating an engine with nothing
    to run."""
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()
    api.settings.engine = "groq"
    monkeypatch.setattr("runtime_manager.use_external_runtime", lambda: True)
    monkeypatch.setattr(
        "runtime_manager.runtime_snapshot",
        lambda: {
            "version": "test",
            "installed": True,
            "download_bytes": 0,
            "disk_bytes": 0,
        },
    )
    monkeypatch.setattr("model_manager.is_whisper_downloaded", lambda *args: False)

    result = api.set_engine("local")

    assert result["needs_local_setup"] is True
    assert [item["id"] for item in result["local_setup"]["components"]] == [
        f"whisper-{api.settings.whisper_model}"
    ]
    assert api.settings.engine == "groq"


def test_set_engine_without_requested_model_keeps_setup_dialog(monkeypatch):
    """The no-model path (the sidebar's Type toggle) has no confirm behind
    it: a missing remembered quant must open the consent dialog rather than
    silently switching the engine to one that cannot run."""
    import live_model_manager
    from live_model_manager import DEFAULT_NATIVE_MODEL

    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()
    api.settings.engine = "groq"
    api.settings.native_model = DEFAULT_NATIVE_MODEL
    monkeypatch.setattr("runtime_manager.use_external_runtime", lambda: True)
    monkeypatch.setattr(
        "runtime_manager.runtime_snapshot",
        lambda: {
            "version": "test",
            "installed": True,
            "download_bytes": 0,
            "disk_bytes": 0,
        },
    )
    monkeypatch.setattr(live_model_manager, "is_downloaded", lambda model_id: False)
    monkeypatch.setattr(
        live_model_manager,
        "find_live_model",
        lambda model_id: type(
            "Info", (), {"display_name": "Parakeet", "download_bytes": 514_000_000}
        )(),
    )
    monkeypatch.setattr("live_runtime_manager.supports_offline", lambda: True)
    monkeypatch.setattr(
        api,
        "_live_setup_snapshot",
        lambda validate=False: {"runtime": {"ready": True}, "model": {"downloaded": False}},
    )

    result = api.set_engine("native")

    assert result["needs_local_setup"] is True
    assert [item["id"] for item in result["local_setup"]["components"]] == [
        DEFAULT_NATIVE_MODEL
    ]
    assert api.settings.engine == "groq"


def test_set_engine_nemotron_room_missing_whisper_still_asks_setup(monkeypatch):
    """A quant request exempts only that quant: Room mode also runs the
    Whisper-pipeline fallback final, so a missing Whisper size is a real
    framework component and keeps the consent dialog even though the user
    explicitly picked a model."""
    api = _api_with_live_setup(
        monkeypatch, runtime_ready=True, model_downloaded=True
    )
    api._events = queue.Queue()
    api.settings.engine = "groq"
    api.settings.mode = "room"
    monkeypatch.setattr("runtime_manager.use_external_runtime", lambda: True)
    monkeypatch.setattr(
        "runtime_manager.runtime_snapshot",
        lambda: {"version": "test", "installed": True},
    )
    monkeypatch.setattr("model_manager.is_pyannote_downloaded", lambda *args: True)
    monkeypatch.setattr("model_manager.is_whisper_downloaded", lambda *args: False)

    result = api.set_engine("nemotron", api.settings.live_streaming_model)

    assert result["needs_local_setup"] is True
    assert [item["id"] for item in result["local_setup"]["components"]] == [
        f"whisper-{api.settings.whisper_model}"
    ]
    assert api.settings.engine == "groq"


def test_set_engine_native_runtime_missing_still_asks_setup(monkeypatch):
    import live_model_manager
    from live_model_manager import DEFAULT_NATIVE_MODEL

    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()
    api.settings.engine = "groq"
    monkeypatch.setattr("runtime_manager.use_external_runtime", lambda: True)
    monkeypatch.setattr(
        "runtime_manager.runtime_snapshot",
        lambda: {
            "version": "test",
            "installed": False,
            "download_bytes": 100,
            "disk_bytes": 300,
        },
    )
    monkeypatch.setattr(live_model_manager, "is_downloaded", lambda model_id: False)
    monkeypatch.setattr(
        "live_runtime_manager.supports_offline", lambda: True
    )
    monkeypatch.setattr(
        api,
        "_live_setup_snapshot",
        lambda validate=False: {"runtime": {"ready": False}, "model": {"downloaded": False}},
    )

    result = api.set_engine("native", DEFAULT_NATIVE_MODEL)

    # A missing Live Runtime is a real framework component: the consent
    # dialog stays even though the requested quant is exempt.
    assert result["needs_local_setup"] is True
    assert "live-runtime" in [item["id"] for item in result["local_setup"]["components"]]


def test_set_engine_applies_promised_model_on_ready_switch(monkeypatch):
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()
    api.settings.engine = "groq"
    monkeypatch.setattr("runtime_manager.use_external_runtime", lambda: True)
    monkeypatch.setattr(
        "runtime_manager.runtime_snapshot",
        lambda: {
            "version": "test",
            "installed": True,
            "download_bytes": 0,
            "disk_bytes": 0,
        },
    )
    monkeypatch.setattr("model_manager.is_whisper_downloaded", lambda *args: True)

    result = api.set_engine("local", "small")

    assert result["ok"] is True
    assert result["engine"] == "local"
    assert result["model"] == "small"
    assert api.settings.whisper_model == "small"


def test_set_engine_ignores_model_invalid_for_target_engine(monkeypatch):
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()
    api.settings.engine = "local"

    result = api.set_engine("groq", "small")

    assert result["ok"] is True
    assert api.settings.engine == "groq"
    assert api.settings.groq_model == "whisper-large-v3-turbo"
    assert api.settings.whisper_model == "large-v3-turbo"


def test_set_local_device_switches_room_to_call_on_cpu(monkeypatch):
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    monkeypatch.setattr("runtime_manager.use_external_runtime", lambda: True)
    monkeypatch.setattr("runtime_manager.active_runtime_device", lambda: "cpu")
    api = _api_with_settings(monkeypatch)
    api.settings.mode = "room"
    api._events = queue.Queue()
    monkeypatch.setattr(api, "_models_snapshot", lambda: {"runtime": {"active_device": "cpu"}})
    monkeypatch.setattr(api, "_emit_local_setup", lambda *_args: api._put("local_setup", {}))

    result = api.set_local_device("cpu")

    assert result == {
        "ok": True,
        "local_device": "cpu",
        "resolved_device": "cpu",
        "mode": "call",
    }
    assert api.settings.mode == "call"
    events = api.poll()
    assert any(event == {"kind": "warn", "payload": {"key": "warn.roomDisabledOnCpu", "params": {}}} for event in events)
    assert any(event["kind"] == "models_state" for event in events)


def test_room_configuration_is_rejected_on_cpu_runtime(monkeypatch):
    monkeypatch.setattr("runtime_manager.use_external_runtime", lambda: True)
    monkeypatch.setattr("runtime_manager.active_runtime_device", lambda: "cpu")
    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()

    result = api.set_mode("room")

    assert result == {"ok": False, "error": {"key": "error.roomNeedsGpu", "params": {}}}
    assert api.settings.mode == "call"


def test_online_room_configuration_is_rejected_on_cpu_runtime(monkeypatch):
    monkeypatch.setattr("runtime_manager.use_external_runtime", lambda: True)
    monkeypatch.setattr("runtime_manager.active_runtime_device", lambda: "cpu")
    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()

    result = api.set_mode("online")

    assert result == {"ok": False, "error": {"key": "error.roomNeedsGpu", "params": {}}}
    assert api.settings.mode == "call"


def test_start_readiness_reports_room_cpu_guard(monkeypatch):
    monkeypatch.setattr("runtime_manager.use_external_runtime", lambda: True)
    monkeypatch.setattr("runtime_manager.active_runtime_device", lambda: "cpu")
    api = _api_with_settings(monkeypatch)
    api.settings.mode = "room"

    assert api._check_required_models_ready() == {
        "key": "error.roomNeedsGpu",
        "params": {},
    }


def test_defer_local_setup_explicitly_switches_to_call_groq(monkeypatch):
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()
    api._groq_key = ""

    result = api.defer_local_setup()

    assert result == {
        "ok": True,
        "engine": "groq",
        "mode": "call",
        "needs_groq_key": True,
    }
    assert api.settings.engine == "groq"
    assert api.settings.mode == "call"
    assert api.settings.local_runtime_prompt_seen is True


def test_defer_local_setup_coerces_streaming_and_emits_coupling(monkeypatch):
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()
    api._groq_key = ""
    api.settings.engine = "nemotron"
    api.settings.live_transcription = True
    api.settings.live_transcription_method = "streaming"
    api.settings.local_engine = "nemotron"

    result = api.defer_local_setup()

    assert result == {
        "ok": True,
        "engine": "groq",
        "mode": "call",
        "needs_groq_key": True,
    }
    assert api.settings.engine == "groq"
    # The remembered local engine survives the cloud switch, while the
    # lingering streaming method is coerced through the shared coupling.
    assert api.settings.local_engine == "nemotron"
    assert api.settings.live_transcription_method == "chunked"
    events = {event["kind"]: event["payload"] for event in api.poll()}
    payload = events["settings"]
    assert payload["engine"] == "groq"
    assert payload["local_engine"] == "nemotron"
    assert payload["live_transcription"] is True
    assert payload["live_transcription_method"] == "chunked"


def test_defer_local_setup_clears_an_active_interview(monkeypatch):
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()
    api._groq_key = ""
    api.settings.mode = "interview"
    api.settings.interview_enabled = True

    result = api.defer_local_setup()

    assert result["ok"] is True
    assert (api.settings.mode, api.settings.interview_enabled) == ("call", False)
    events = api.poll()
    assert any(
        event["kind"] == "settings"
        and event["payload"].get("interview_enabled") is False
        for event in events
    )


def test_local_setup_rolls_back_selection_when_settings_cannot_be_saved(monkeypatch):
    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()
    api._local_setup_lock = threading.Lock()
    api._local_setup_state = {"state": "running"}
    api._local_setup_thread = threading.current_thread()
    monkeypatch.setattr(
        api,
        "get_local_setup_plan",
        lambda *_args: {"components": [], "download_bytes": 0},
    )
    monkeypatch.setattr(api, "_persist_settings", lambda: False)
    monkeypatch.setattr(api, "_emit_local_setup", lambda *_args: None)

    api._run_local_setup("groq", "room", threading.Event())

    assert api.settings.local_runtime_prompt_seen is False
    assert api.settings.engine == "local"
    assert api.settings.mode == "call"
    assert api._local_setup_state["state"] == "error"
    assert api._local_setup_thread is None


def test_local_setup_completion_updates_local_engine(monkeypatch):
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()
    api._local_setup_lock = threading.Lock()
    api._local_setup_state = {"state": "running"}
    api._local_setup_thread = threading.current_thread()
    api.settings.engine = "groq"
    api.settings.local_engine = "nemotron"
    api.settings.live_transcription_method = "streaming"
    monkeypatch.setattr(
        api,
        "get_local_setup_plan",
        lambda *_args: {"components": [], "download_bytes": 0},
    )
    monkeypatch.setattr(api, "_persist_settings", lambda: True)
    monkeypatch.setattr(api, "_emit_local_setup", lambda *_args: None)
    monkeypatch.setattr(api, "_prewarm_local_engine", lambda *_args: None)
    monkeypatch.setattr(api, "_models_snapshot", lambda: {})

    api._run_local_setup("local", "call", threading.Event())

    assert api.settings.engine == "local"
    assert api.settings.local_engine == "local"
    assert api.settings.live_transcription_method == "chunked"
    assert api._local_setup_state["state"] == "complete"
    payloads = [
        event["payload"] for event in api.poll() if event["kind"] == "settings"
    ]
    assert any(
        payload.get("local_engine") == "local"
        and payload.get("live_transcription_method") == "chunked"
        for payload in payloads
    )


def test_local_setup_save_failure_rolls_back_live_coupling(monkeypatch):
    def fail_save(settings):
        raise OSError("disk full")

    monkeypatch.setattr("gui.web_api.save", fail_save)
    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()
    api._local_setup_lock = threading.Lock()
    api._local_setup_state = {"state": "running"}
    api._local_setup_thread = threading.current_thread()
    api.settings.engine = "nemotron"
    api.settings.live_transcription = True
    api.settings.live_transcription_method = "streaming"
    api.settings.local_engine = "nemotron"
    monkeypatch.setattr(
        api,
        "get_local_setup_plan",
        lambda *_args: {"components": [], "download_bytes": 0},
    )
    monkeypatch.setattr(api, "_emit_local_setup", lambda *_args: None)

    api._run_local_setup("local", "call", threading.Event())

    assert api.settings.engine == "nemotron"
    assert api.settings.local_engine == "nemotron"
    assert api.settings.live_transcription_method == "streaming"
    assert api._local_setup_state["state"] == "error"
    assert api._local_setup_thread is None


def _api_with_live_setup(monkeypatch, runtime_ready=False, model_downloaded=False):
    """Bare WebApi plus a stubbed live-streaming setup snapshot."""
    api = _api_with_settings(monkeypatch)
    api._hf_key = ""
    api._live_setup_snapshot = lambda validate=True: {
        "ready": runtime_ready and model_downloaded,
        "missing": []
        if (runtime_ready and model_downloaded)
        else (["runtime"] if not runtime_ready else [])
        + ([] if model_downloaded else [api.settings.live_streaming_model]),
        "runtime": {"ready": runtime_ready},
        "model": (
            {"id": api.settings.live_streaming_model, "downloaded": True}
            if model_downloaded
            else None
        ),
    }
    return api


def test_local_setup_plan_nemotron_lists_live_components(monkeypatch):
    import live_model_manager

    api = _api_with_live_setup(monkeypatch)

    plan = api.get_local_setup_plan("nemotron", "call")

    assert plan["supported"] is True
    assert plan["ready"] is False
    assert [item["id"] for item in plan["components"]] == [
        "live-runtime",
        api.settings.live_streaming_model,
    ]
    runtime_component, model_component = plan["components"]
    assert runtime_component["name_key"] == "localSetup.componentLiveRuntime"
    assert runtime_component["download_bytes"] == 81_000_000
    assert runtime_component["disk_bytes"] == 81_000_000
    info = live_model_manager.find_live_model(api.settings.live_streaming_model)
    assert model_component["name_key"] == "localSetup.componentNemotron"
    assert model_component["name"] == f"Nemotron 3.5 0.6B {info.quant}"
    assert model_component["download_bytes"] == info.download_bytes
    assert model_component["disk_bytes"] == info.download_bytes
    assert plan["download_bytes"] == 81_000_000 + info.download_bytes
    assert plan["disk_bytes"] == 81_000_000 + info.download_bytes


def test_local_setup_plan_nemotron_room_also_lists_torch_runtime(monkeypatch):
    import live_model_manager

    api = _api_with_live_setup(monkeypatch)
    monkeypatch.setattr("runtime_manager.use_external_runtime", lambda: True)
    monkeypatch.setattr(
        "runtime_manager.runtime_snapshot",
        lambda: {
            "version": "test",
            "installed": False,
            "download_bytes": 100,
            "disk_bytes": 300,
        },
    )
    monkeypatch.setattr("model_manager.is_pyannote_downloaded", lambda *args: True)
    monkeypatch.setattr("model_manager.is_whisper_downloaded", lambda *args: True)

    plan = api.get_local_setup_plan("nemotron", "room")

    quant_bytes = live_model_manager.find_live_model(
        api.settings.live_streaming_model
    ).download_bytes
    assert [item["id"] for item in plan["components"]] == [
        "live-runtime",
        api.settings.live_streaming_model,
        "runtime",
    ]
    assert plan["ready"] is False
    assert plan["download_bytes"] == 81_000_000 + quant_bytes + 100
    assert plan["disk_bytes"] == 81_000_000 + quant_bytes + 300


def test_local_setup_plan_nemotron_online_excludes_torch_runtime(monkeypatch):
    """Decision 7: the nemotron online final is the native replay itself,
    so its plan carries ONLY the live components — no Torch runtime and no
    pyannote (only Room's Whisper-pipeline fallback needs those)."""
    api = _api_with_live_setup(monkeypatch)
    monkeypatch.setattr("runtime_manager.use_external_runtime", lambda: True)
    monkeypatch.setattr(
        "runtime_manager.runtime_snapshot",
        lambda: {
            "version": "test",
            "installed": False,
            "download_bytes": 100,
            "disk_bytes": 300,
        },
    )
    monkeypatch.setattr("model_manager.is_pyannote_downloaded", lambda *args: False)

    plan = api.get_local_setup_plan("nemotron", "online")

    assert [item["id"] for item in plan["components"]] == [
        "live-runtime",
        api.settings.live_streaming_model,
    ]
    assert plan["ready"] is False


def _nemotron_plan_fully_installed(monkeypatch, api):
    """Everything a nemotron Room plan can need is present except Whisper."""
    monkeypatch.setattr("runtime_manager.use_external_runtime", lambda: True)
    monkeypatch.setattr(
        "runtime_manager.runtime_snapshot",
        lambda: {"version": "test", "installed": True},
    )
    monkeypatch.setattr("model_manager.is_pyannote_downloaded", lambda *args: True)
    return api


def test_local_setup_plan_nemotron_room_also_lists_whisper_model(monkeypatch):
    """Room finals on nemotron fall back to the local Whisper pipeline, so
    the plan must carry the active Whisper model when it is missing — a
    "complete" plan without it would let Stop later refuse on the model."""
    api = _api_with_live_setup(
        monkeypatch, runtime_ready=True, model_downloaded=True
    )
    _nemotron_plan_fully_installed(monkeypatch, api)
    monkeypatch.setattr("model_manager.is_whisper_downloaded", lambda *args: False)

    plan = api.get_local_setup_plan("nemotron", "room")

    assert [item["id"] for item in plan["components"]] == [
        f"whisper-{api.settings.whisper_model}"
    ]
    assert plan["ready"] is False
    assert plan["components"][0]["name_key"] == "localSetup.componentWhisper"
    assert plan["download_bytes"] > 0


def test_local_setup_plan_nemotron_room_ready_when_whisper_downloaded(monkeypatch):
    api = _api_with_live_setup(
        monkeypatch, runtime_ready=True, model_downloaded=True
    )
    _nemotron_plan_fully_installed(monkeypatch, api)
    monkeypatch.setattr("model_manager.is_whisper_downloaded", lambda *args: True)

    plan = api.get_local_setup_plan("nemotron", "room")

    assert plan["components"] == []
    assert plan["ready"] is True


def test_local_setup_plan_nemotron_call_excludes_whisper_model(monkeypatch):
    """The Call final is the native replay — Whisper is never required, so
    a missing Whisper model must not keep a nemotron Call plan ready."""
    api = _api_with_live_setup(
        monkeypatch, runtime_ready=True, model_downloaded=True
    )
    monkeypatch.setattr("runtime_manager.use_external_runtime", lambda: True)
    monkeypatch.setattr("model_manager.is_whisper_downloaded", lambda *args: False)

    plan = api.get_local_setup_plan("nemotron", "call")

    assert plan["components"] == []
    assert plan["ready"] is True


def test_required_models_nemotron_online_ready_without_torch_runtime(monkeypatch):
    """Same scoping at the recording gate: a nemotron online start must not
    demand the Torch runtime (the replay never touches it)."""
    api = _api_with_live_setup(
        monkeypatch, runtime_ready=True, model_downloaded=True
    )
    monkeypatch.setattr("runtime_manager.use_external_runtime", lambda: True)
    monkeypatch.setattr("runtime_manager.validate_runtime", lambda: False)
    monkeypatch.setattr("runtime_manager.active_runtime_device", lambda: "cuda")
    monkeypatch.setattr("model_manager.is_pyannote_downloaded", lambda *args: False)
    api.settings.engine = "nemotron"

    assert api._check_required_models_ready(mode_key="online") is None


def test_required_models_nemotron_room_still_needs_torch_runtime(monkeypatch):
    """Room genuinely runs the Whisper fallback final, so its gate keeps
    demanding the Torch runtime on the nemotron engine."""
    api = _api_with_live_setup(
        monkeypatch, runtime_ready=True, model_downloaded=True
    )
    monkeypatch.setattr("runtime_manager.use_external_runtime", lambda: True)
    monkeypatch.setattr("runtime_manager.validate_runtime", lambda: False)
    monkeypatch.setattr("runtime_manager.active_runtime_device", lambda: "cuda")
    api.settings.engine = "nemotron"

    result = api._check_required_models_ready(mode_key="room")

    assert result == {"key": "error.localRuntimeNotInstalled", "params": {}}


def _api_ready_for_nemotron_download(monkeypatch):
    api = _api_with_live_setup(monkeypatch)
    api._events = queue.Queue()
    api._models_lock = threading.Lock()
    api._download_thread = None
    api._prewarm_thread = None
    api._local_setup_lock = threading.Lock()
    api._local_setup_thread = None
    api._live_download_lock = threading.Lock()
    api._live_download_thread = None
    api._live_download_state = None
    api._models_snapshot = lambda: {}
    api._persist_settings = lambda: True
    return api


def _wait_setup_job_settled(api) -> None:
    deadline = time.monotonic() + 5
    while api._local_setup_state["state"] == "running" and time.monotonic() < deadline:
        time.sleep(0.01)


def test_download_local_setup_nemotron_drives_live_downloads(monkeypatch):
    api = _api_ready_for_nemotron_download(monkeypatch)
    started = []

    def fake_live_download(component):
        started.append(component)
        return {"ok": True}

    monkeypatch.setattr(api, "_start_live_download", fake_live_download)

    result = api.download_local_setup("nemotron", "call")

    assert result["ok"] is True
    _wait_setup_job_settled(api)
    assert started == ["runtime", api.settings.live_streaming_model]
    assert api._local_setup_state["state"] == "complete"
    assert api._local_setup_thread is None
    assert api.settings.engine == "nemotron"
    assert api.settings.mode == "call"
    assert api.settings.local_runtime_prompt_seen is True


def test_download_local_setup_nemotron_aborts_on_bad_component(monkeypatch):
    api = _api_ready_for_nemotron_download(monkeypatch)
    api.settings.engine = "local"
    api.settings.live_streaming_model = "nemotron-broken-quant"
    api._live_setup_snapshot = lambda validate=True: {
        "ready": False,
        "missing": ["nemotron-broken-quant"],
        "runtime": {"ready": True},
        "model": None,
    }
    calls = []

    def fake_live_download(component):
        calls.append(component)
        return {
            "ok": False,
            "error": {
                "key": "error.modelNotFound",
                "params": {"value": repr(component)},
            },
        }

    monkeypatch.setattr(api, "_start_live_download", fake_live_download)

    result = api.download_local_setup("nemotron", "call")

    assert result["ok"] is True
    _wait_setup_job_settled(api)
    assert calls == ["nemotron-broken-quant"]
    assert api._local_setup_state["state"] == "error"
    assert api._local_setup_state["error"]["key"] == "error.modelNotFound"
    assert api._local_setup_thread is None
    assert api.settings.engine == "local"


def test_download_local_setup_nemotron_coerces_chunked_to_streaming(monkeypatch):
    """The setup completion point owns set_engine's chunked->streaming
    coercion: selecting the engine returned needs_local_setup before
    set_engine could apply it, so persisting engine=nemotron without the
    coercion would leave a dead live method in settings."""
    api = _api_ready_for_nemotron_download(monkeypatch)
    api.settings.engine = "local"
    api.settings.live_transcription = True
    api.settings.live_transcription_method = "chunked"
    monkeypatch.setattr(
        api, "_start_live_download", lambda component: {"ok": True}
    )

    result = api.download_local_setup("nemotron", "call")

    assert result["ok"] is True
    _wait_setup_job_settled(api)
    assert api._local_setup_state["state"] == "complete"
    assert api.settings.engine == "nemotron"
    assert api.settings.local_engine == "nemotron"
    assert api.settings.live_transcription_method == "streaming"
    settings_events = [
        event for event in api.poll() if event["kind"] == "settings"
    ]
    assert any(
        event["payload"].get("live_transcription_method") == "streaming"
        for event in settings_events
    )
    assert any(
        event["payload"].get("local_engine") == "nemotron"
        for event in settings_events
    )


def test_download_local_setup_native_reports_the_installed_model(monkeypatch):
    """The completion payload must echo native_model.

    ``selectTranscriptionModel`` returns on ``needs_local_setup`` before
    ``mergeEngineSelection``, so the settings store only learns the installed
    native model from this event.
    """
    api = _api_ready_for_nemotron_download(monkeypatch)
    api.settings.engine = "local"
    api.settings.native_model = "gigaam-v3-e2e-rnnt-Q8_0"
    api.get_local_setup_plan = lambda engine, mode: {
        "components": [{"id": api.settings.native_model}],
        "download_bytes": 0,
    }
    monkeypatch.setattr(
        api, "_start_live_download", lambda component: {"ok": True}
    )

    result = api.download_local_setup("native", "call")

    assert result["ok"] is True
    _wait_setup_job_settled(api)
    assert api._local_setup_state["state"] == "complete"
    settings_events = [
        event for event in api.poll() if event["kind"] == "settings"
    ]
    assert any(
        event["payload"].get("native_model") == "gigaam-v3-e2e-rnnt-Q8_0"
        for event in settings_events
    )


def test_download_local_setup_nemotron_room_downloads_whisper_model(monkeypatch):
    """A Room plan's whisper component installs through the same managed
    model download the local branch uses, and success persists the engine."""
    api = _api_ready_for_nemotron_download(monkeypatch)
    api._live_setup_snapshot = lambda validate=True: {
        "ready": True,
        "missing": [],
        "runtime": {"ready": True},
        "model": {"id": api.settings.live_streaming_model, "downloaded": True},
    }
    monkeypatch.setattr("runtime_manager.use_external_runtime", lambda: True)
    monkeypatch.setattr("runtime_manager.active_runtime_device", lambda: "cuda")
    monkeypatch.setattr(
        "runtime_manager.runtime_snapshot",
        lambda: {"version": "test", "installed": True},
    )
    monkeypatch.setattr("model_manager.is_pyannote_downloaded", lambda *args: True)
    monkeypatch.setattr("model_manager.is_whisper_downloaded", lambda *args: False)
    downloads = []
    monkeypatch.setattr(
        "model_manager.download_model",
        lambda model_id, **kwargs: downloads.append(model_id),
    )

    result = api.download_local_setup("nemotron", "room")

    assert result["ok"] is True
    _wait_setup_job_settled(api)
    assert downloads == [f"whisper-{api.settings.whisper_model}"]
    assert api._local_setup_state["state"] == "complete"
    assert api._local_setup_thread is None
    assert api.settings.engine == "nemotron"
    assert api.settings.mode == "room"


def test_set_engine_requests_setup_before_selecting_missing_local(monkeypatch):
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()
    api.settings.engine = "groq"
    monkeypatch.setattr("runtime_manager.use_external_runtime", lambda: True)
    monkeypatch.setattr(
        "runtime_manager.runtime_snapshot",
        lambda: {
            "version": "test",
            "installed": False,
            "download_bytes": 100,
            "disk_bytes": 300,
        },
    )
    monkeypatch.setattr("model_manager.is_whisper_downloaded", lambda *args: False)

    result = api.set_engine("local")

    assert result["ok"] is False
    assert result["needs_local_setup"] is True
    assert api.settings.engine == "groq"


def test_all_user_setting_changes_are_persisted_immediately(monkeypatch):
    from config import ENGINES, GROQ_MODELS, MODES
    from settings import Settings

    snapshots = []
    monkeypatch.setattr(
        "gui.web_api.save",
        lambda settings: snapshots.append(settings.to_dict()),
    )
    mic = SimpleNamespace(name="Microphone", hostapi="WASAPI")
    speakers = SimpleNamespace(name="Speakers", hostapi="PyAudioWPatch")
    api = WebApi.__new__(WebApi)
    api.settings = Settings()
    api._settings_save_lock = threading.Lock()
    api.session = None
    api._events = queue.Queue()
    api._input_choices = [DeviceChoice("Microphone", mic)]
    api._loopback_choices = [DeviceChoice("Speakers", speakers)]

    api.set_mode(next(mode.key for mode in MODES if mode.key == "room"))
    api.set_engine(next(engine.key for engine in ENGINES if engine.key == "groq"))
    api.set_model(GROQ_MODELS[-1])
    api.set_openrouter_model("example/model:free")
    api.set_openrouter_data_collection(True)
    api.set_language("ru")
    api.set_theme("light")
    api.set_theme_style("indigo")
    api.set_animations(False)
    assert api.set_recording_audio_format("flac")["ok"] is True
    api.set_delete_wav(True)
    api.set_devices("Microphone", "Speakers")

    assert len(snapshots) == 12
    assert snapshots[-1] == api.settings.to_dict()
    expected = {
        "mode": "room",
        "engine": "groq",
        "groq_model": GROQ_MODELS[-1],
        "openrouter_model": "example/model:free",
        "openrouter_allow_data_collection": True,
        "language": "ru",
        "input_device": {"name": "Microphone", "hostapi": "WASAPI"},
        "loopback_device": {"name": "Speakers", "hostapi": "PyAudioWPatch"},
        "loopback_auto": False,
        "recording_audio_format": "flac",
        "delete_wav_after": True,
        "theme": "light",
        "theme_style": "indigo",
        "animations": False,
    }
    assert {key: snapshots[-1][key] for key in expected} == expected


def test_set_animations_persists_and_emits_settings_event(monkeypatch):
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()

    api.set_animations(False)
    assert api.settings.animations is False
    events = api.poll()
    assert any(
        event == {"kind": "settings", "payload": {"animations": False}}
        for event in events
    )

    api.set_animations(1)
    assert api.settings.animations is True
    events = api.poll()
    assert any(
        event == {"kind": "settings", "payload": {"animations": True}}
        for event in events
    )


def test_sound_setters_persist_and_emit_settings_events(monkeypatch):
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()

    api.set_sound_notifications(False)
    assert api.settings.sound_notifications is False
    assert (
        {"kind": "settings", "payload": {"sound_notifications": False}}
        in api.poll()
    )

    result = api.set_sound_event("summary", False)
    assert result["ok"] is True
    assert api.settings.sound_summary is False
    assert (
        {"kind": "settings", "payload": {"sound_summary": False}}
        in api.poll()
    )

    result = api.set_sound_volume(0.25)
    assert result == {"ok": True, "value": 0.25}
    assert api.settings.sound_volume == 0.25
    assert {"kind": "settings", "payload": {"sound_volume": 0.25}} in api.poll()


def test_set_sound_event_rejects_unknown_event(monkeypatch):
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()

    result = api.set_sound_event("bogus", True)

    assert result["ok"] is False
    assert result["error"]["key"] == "error.invalidSoundEvent"
    assert api.poll() == []


def test_set_sound_volume_clamps_and_rejects_non_numbers(monkeypatch):
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()

    assert api.set_sound_volume(9)["value"] == 1.0
    assert api.settings.sound_volume == 1.0
    assert api.set_sound_volume(-3)["value"] == 0.0
    assert api.settings.sound_volume == 0.0

    result = api.set_sound_volume("loud")
    assert result["ok"] is False
    assert result["error"]["key"] == "error.invalidSoundVolume"
    assert api.settings.sound_volume == 0.0


def test_set_sound_variant_persists_and_rejects_bad_input(monkeypatch):
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()

    result = api.set_sound_variant("summary", 3)
    assert result == {"ok": True, "event": "summary", "variant": 3}
    assert api.settings.sound_summary_variant == 3
    assert (
        {"kind": "settings", "payload": {"sound_summary_variant": 3}}
        in api.poll()
    )

    result = api.set_sound_variant("bogus", 2)
    assert result["ok"] is False
    assert result["error"]["key"] == "error.invalidSoundEvent"

    for bad in (0, 4, "2", True, None, 2.5):
        result = api.set_sound_variant("qa", bad)
        assert result["ok"] is False, bad
        assert result["error"]["key"] == "error.invalidSoundVariant"
    assert api.settings.sound_qa_variant == 1


def test_live_draft_setters_persist_and_emit_settings(monkeypatch):
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()
    api.session = None

    assert api.set_live_transcription_method("chunked") == {
        "ok": True,
        "value": "chunked",
    }
    assert api.set_live_streaming_model(
        "nemotron-3.5-asr-streaming-0.6b-Q8_0"
    ) == {"ok": True, "value": "nemotron-3.5-asr-streaming-0.6b-Q8_0"}
    assert api.set_post_stop_transcription("keep_quick") == {
        "ok": True,
        "value": "keep_quick",
    }
    assert api.settings.live_transcription_method == "chunked"
    assert api.settings.live_streaming_model.endswith("Q8_0")
    assert api.settings.post_stop_transcription == "keep_quick"
    payloads = [
        event["payload"] for event in api.poll() if event["kind"] == "settings"
    ]
    assert {"live_transcription_method": "chunked"} in payloads
    assert {
        "live_streaming_model": "nemotron-3.5-asr-streaming-0.6b-Q8_0"
    } in payloads
    assert {"post_stop_transcription": "keep_quick"} in payloads


def test_live_draft_setters_reject_unknown_values(monkeypatch):
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()
    api.session = None

    assert api.set_live_transcription_method("rolling")["ok"] is False
    assert api.set_live_streaming_model("../../model.gguf")["ok"] is False
    assert api.set_post_stop_transcription("silent-cloud")["ok"] is False
    assert api.settings.live_transcription_method == "chunked"
    assert api.settings.live_streaming_model.endswith("Q4_K_M")
    assert api.settings.post_stop_transcription == "auto"


def test_set_post_stop_transcription_accepts_auto_sentinel(monkeypatch):
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()
    api.session = None

    assert api.set_post_stop_transcription("auto") == {
        "ok": True,
        "value": "auto",
    }
    assert api.settings.post_stop_transcription == "auto"


def test_set_theme_style_persists_and_falls_back(monkeypatch):
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()

    api.set_theme_style("indigo")
    assert api.settings.theme_style == "indigo"
    events = api.poll()
    assert any(event == {"kind": "theme_style", "payload": "indigo"} for event in events)

    # Unknown styles fall back to the studio default instead of persisting junk.
    api.set_theme_style("sepia")
    assert api.settings.theme_style == "studio"
    events = api.poll()
    assert any(event == {"kind": "theme_style", "payload": "studio"} for event in events)


def test_setting_save_failure_does_not_break_ui_update(monkeypatch):
    def fail_save(settings):
        raise OSError("disk full")

    monkeypatch.setattr("gui.web_api.save", fail_save)
    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()

    api.set_theme("light")

    assert api.settings.theme == "light"
    events = api.poll()
    assert any(event == {"kind": "theme", "payload": "light"} for event in events)
    warning = next(event["payload"] for event in events if event["kind"] == "warn")
    assert warning == {"key": "warn.settingsSaveFailed", "params": {}}


def test_set_recording_audio_format_rejects_unknown_value(monkeypatch):
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = _api_with_settings(monkeypatch)

    result = api.set_recording_audio_format("mp3")

    assert result["ok"] is False
    assert result["error"]["key"] == "error.invalidAudioFormat"
    assert api.settings.recording_audio_format == "opus"


def test_get_credentials_returns_token_keys(monkeypatch):
    api = WebApi.__new__(WebApi)
    creds = api.get_credentials()
    assert {
        "GROQ_API_KEY",
        "HF_TOKEN",
        "OPENROUTER_API_KEY",
        "CUSTOM_API_KEY",
        "custom_profiles",
    } <= set(creds)


def test_get_credentials_maps_every_custom_profile_id_to_its_key(monkeypatch):
    from settings import Settings

    monkeypatch.setenv("CUSTOM_API_KEY_LOCAL", "local-secret")
    monkeypatch.setenv("CUSTOM_API_KEY", "legacy-secret")
    api = WebApi.__new__(WebApi)
    api.settings = Settings(
        custom_api_profiles=[
            {"id": "LOCAL", "name": "Local", "base_url": "http://x/v1", "model": "m",
             "key_env": "CUSTOM_API_KEY_LOCAL"},
            # A migrated profile still reports the legacy slot's value.
            {"id": "CUSTOM", "name": "Custom", "base_url": "", "model": "",
             "key_env": "CUSTOM_API_KEY"},
            {"id": "NOKEY", "name": "No key", "base_url": "", "model": ""},
        ],
        custom_api_active_id="LOCAL",
    )

    assert api.get_credentials()["custom_profiles"] == {
        "LOCAL": "local-secret",
        "CUSTOM": "legacy-secret",
        "NOKEY": "",
    }


def test_delete_credential_unknown_name(monkeypatch):
    api = WebApi.__new__(WebApi)
    res = api.delete_credential("NOT_A_TOKEN")
    assert res["ok"] is False


def test_delete_credential_accepts_a_custom_profile_key(tmp_path, monkeypatch):
    import credentials as credmod

    env = tmp_path / ".env"
    env.write_text('CUSTOM_API_KEY_LOCAL="local-secret"\n', encoding="utf-8")
    monkeypatch.setattr(credmod, "ENV_FILE", env)
    monkeypatch.setenv("CUSTOM_API_KEY_LOCAL", "local-secret")
    api = WebApi.__new__(WebApi)
    api._custom_models_cache = [{"id": "stale"}]
    api._custom_models_cache_identity = ("http://x/v1", "local-secret")

    res = api.delete_credential("CUSTOM_API_KEY_LOCAL")

    assert res["ok"] is True
    assert "CUSTOM_API_KEY_LOCAL" not in env.read_text(encoding="utf-8")
    # The cached catalogue belonged to the deleted key and must not be reused.
    assert api._custom_models_cache is None
    assert api._custom_models_cache_identity is None


def test_delete_credential_clears_value(monkeypatch, tmp_path):
    import config as config_mod
    import credentials as credmod

    env = tmp_path / ".env"
    env.write_text("GROQ_API_KEY=groqval\nHF_TOKEN=hfval\n", encoding="utf-8")
    monkeypatch.setattr(config_mod, "ENV_FILE", env)
    monkeypatch.setattr(credmod, "ENV_FILE", env)
    monkeypatch.setenv("GROQ_API_KEY", "groqval")
    monkeypatch.setenv("HF_TOKEN", "hfval")
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("CUSTOM_API_KEY", raising=False)

    api = WebApi.__new__(WebApi)
    res = api.delete_credential("GROQ_API_KEY")
    assert res["ok"] is True
    assert credmod.current_tokens()["GROQ_API_KEY"] == ""


def test_save_credentials_returns_status(monkeypatch, tmp_path):
    import config as config_mod
    import credentials as credmod

    env = tmp_path / ".env"
    monkeypatch.setattr(config_mod, "ENV_FILE", env)
    monkeypatch.setattr(credmod, "ENV_FILE", env)
    monkeypatch.setattr(credmod, "verify_groq", lambda k: {"ok": True, "message": "Groq подключён"})
    monkeypatch.setattr(credmod, "verify_hf", lambda t: {"ok": True, "message": "HF-токен валиден"})
    monkeypatch.setattr(credmod, "verify_openrouter", lambda t: {"ok": True, "message": "OpenRouter подключён"})
    api = WebApi.__new__(WebApi)
    res = api.save_credentials("gsk_x", "hf_y")
    assert res["ok"] is True
    assert res["groq"] == {"ok": True, "message": "Groq подключён"}
    assert res["hf"] == {"ok": True, "message": "HF-токен валиден"}


def test_save_credentials_keeps_existing_when_empty(monkeypatch, tmp_path):
    import config as config_mod
    import credentials as credmod

    env = tmp_path / ".env"
    env.write_text("GROQ_API_KEY=groqval\nHF_TOKEN=hfval\n", encoding="utf-8")
    monkeypatch.setattr(config_mod, "ENV_FILE", env)
    monkeypatch.setattr(credmod, "ENV_FILE", env)
    monkeypatch.setenv("GROQ_API_KEY", "groqval")
    monkeypatch.setenv("HF_TOKEN", "hfval")
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("CUSTOM_API_KEY", raising=False)
    monkeypatch.delenv("CEREBRAS_API_KEY", raising=False)
    saved = {}
    monkeypatch.setattr(
        credmod,
        "save_tokens",
        lambda g, h, path=None, openrouter_api_key="", custom_api_key="", cerebras_api_key="": saved.update(
            g=g, h=h, o=openrouter_api_key, c=custom_api_key, cb=cerebras_api_key
        ),
    )
    monkeypatch.setattr(credmod, "verify_groq", lambda k: {"ok": True, "message": "Groq подключён"})
    monkeypatch.setattr(credmod, "verify_hf", lambda t: {"ok": True, "message": "HF-токен валиден"})
    monkeypatch.setattr(credmod, "verify_openrouter", lambda t: {"ok": True, "message": "ok"})
    monkeypatch.setattr(credmod, "verify_cerebras", lambda t: {"ok": True, "message": "ok"})
    api = WebApi.__new__(WebApi)
    res = api.save_credentials("", "")
    assert res["ok"] is True
    assert saved == {
        "g": "groqval", "h": "hfval", "o": "", "c": "", "cb": ""
    }, "empty fields must keep existing tokens"


def test_verify_credentials_no_disk_write(monkeypatch):
    import credentials as credmod

    saved = {}
    monkeypatch.setattr(credmod, "verify_groq", lambda k: {"ok": True, "message": "ok"})
    monkeypatch.setattr(credmod, "verify_hf", lambda t: {"ok": True, "message": "ok"})
    monkeypatch.setattr(credmod, "verify_openrouter", lambda t: {"ok": True, "message": "ok"})
    monkeypatch.setattr(credmod, "verify_cerebras", lambda t: {"ok": True, "message": "ok"})
    monkeypatch.setattr(
        credmod,
        "save_tokens",
        lambda g, h, path=None, openrouter_api_key="", custom_api_key="": saved.update(g=g, h=h),
    )
    api = WebApi.__new__(WebApi)
    res = api.verify_credentials("gsk_x", "hf_y")
    assert "groq" in res and "hf" in res
    assert saved == {}, "verify_credentials must not call save_tokens"


def test_verify_credentials_keeps_existing_when_empty(monkeypatch):
    """Regression: empty field must fall back to the stored token, so opening
    Settings and clicking "Проверить" reports the saved key instead of "не указано"."""
    import credentials as credmod

    monkeypatch.setenv("GROQ_API_KEY", "groqval")
    monkeypatch.setenv("HF_TOKEN", "hfval")
    seen = {}
    monkeypatch.setattr(credmod, "verify_groq", lambda k: seen.update(g=k) or {"ok": True, "message": "ok"})
    monkeypatch.setattr(credmod, "verify_hf", lambda t: seen.update(h=t) or {"ok": True, "message": "ok"})
    monkeypatch.setattr(credmod, "verify_openrouter", lambda t: {"ok": True, "message": "ok"})
    api = WebApi.__new__(WebApi)
    res = api.verify_credentials("", "")
    assert seen == {"g": "groqval", "h": "hfval"}, "empty fields must resolve to stored tokens"
    assert res["groq"]["ok"] is True and res["hf"]["ok"] is True


def test_save_credentials_surfaces_save_failure(monkeypatch, tmp_path):
    import config as config_mod
    import credentials as credmod

    monkeypatch.setattr(config_mod, "ENV_FILE", tmp_path / ".env")
    monkeypatch.setattr(credmod, "ENV_FILE", tmp_path / ".env")

    def _boom(g, h, path=None, openrouter_api_key="", custom_api_key="", cerebras_api_key=""):
        raise OSError("disk full")
    monkeypatch.setattr(credmod, "save_tokens", _boom)
    api = WebApi.__new__(WebApi)
    res = api.save_credentials("gsk_x", "hf_y")
    assert res["ok"] is False
    assert res["error"]["key"] == "error.unexpected"
    assert "disk full" in res["error"]["params"]["message"]


def _ready_engine_api(monkeypatch):
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()
    api.session = None
    monkeypatch.setattr(
        api,
        "get_local_setup_plan",
        lambda engine, mode: {"supported": True, "ready": True},
    )
    monkeypatch.setattr("transcribe.engine_pool.release_local_engines", lambda: 0)
    return api


def test_set_engine_nemotron_forces_live_streaming(monkeypatch):
    api = _ready_engine_api(monkeypatch)

    result = api.set_engine("nemotron")

    assert result["ok"] is True
    assert api.settings.live_transcription is True
    assert api.settings.live_transcription_method == "streaming"
    assert api.settings.local_engine == "nemotron"
    assert result["local_engine"] == "nemotron"
    payloads = [
        event["payload"] for event in api.poll() if event["kind"] == "settings"
    ]
    assert {
        "live_transcription": True,
        "live_transcription_method": "streaming",
    } in payloads


def test_set_engine_whisper_coerces_streaming_to_chunked(monkeypatch):
    api = _ready_engine_api(monkeypatch)
    api.settings.engine = "nemotron"
    api.settings.live_transcription = True
    api.settings.live_transcription_method = "streaming"
    api.settings.local_engine = "nemotron"

    result = api.set_engine("local")

    assert result["ok"] is True
    assert api.settings.live_transcription is True
    assert api.settings.live_transcription_method == "chunked"
    assert api.settings.local_engine == "local"


def test_set_engine_cloud_keeps_local_engine_memory(monkeypatch):
    api = _ready_engine_api(monkeypatch)
    api.settings.local_engine = "nemotron"

    result = api.set_engine("groq")

    assert result["ok"] is True
    assert api.settings.local_engine == "nemotron"


def test_streaming_method_refused_off_nemotron(monkeypatch):
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()
    api.session = None

    result = api.set_live_transcription_method("streaming")

    assert result == {
        "ok": False,
        "error": {"key": "error.streamingNotSupported", "params": {}},
    }
    assert api.settings.live_transcription_method == "chunked"


def test_set_live_transcription_is_a_noop_on_nemotron(monkeypatch):
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()
    api.session = None
    api.settings.engine = "nemotron"
    api.settings.live_transcription = True
    api.settings.live_transcription_method = "streaming"

    api.set_live_transcription(False)

    assert api.settings.live_transcription is True
    assert api.settings.live_transcription_method == "streaming"
    assert [event for event in api.poll() if event["kind"] == "settings"] == []


def test_activate_engine_selection_couples_state(monkeypatch):
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = _api_with_settings(monkeypatch)

    payload = api._activate_engine_selection("nemotron")
    assert api.settings.engine == "nemotron"
    assert api.settings.local_engine == "nemotron"
    assert api.settings.live_transcription is True
    assert api.settings.live_transcription_method == "streaming"
    assert payload == {
        "live_transcription": True,
        "live_transcription_method": "streaming",
    }

    payload = api._activate_engine_selection("local")
    assert api.settings.local_engine == "local"
    assert api.settings.live_transcription_method == "chunked"
    assert payload == {"live_transcription_method": "chunked"}

    api.settings.engine = "nemotron"
    api.settings.local_engine = "nemotron"
    api.settings.live_transcription = True
    api.settings.live_transcription_method = "streaming"
    payload = api._activate_engine_selection("groq")
    assert api.settings.engine == "groq"
    assert api.settings.local_engine == "nemotron", "cloud keeps the local memory"
    assert api.settings.live_transcription_method == "chunked"
    assert payload == {"live_transcription_method": "chunked"}


def test_nemotron_model_values_exclude_offline_entries():
    from config import LIVE_STREAMING_MODELS
    from gui.web_api import _model_values

    assert set(_model_values("nemotron")) == set(LIVE_STREAMING_MODELS)


def test_activate_engine_selection_native_forces_live_off(monkeypatch):
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = _api_with_settings(monkeypatch)
    api.settings.live_transcription = True
    api.settings.live_transcription_method = "streaming"

    payload = api._activate_engine_selection("native")

    assert api.settings.engine == "native"
    assert api.settings.local_engine == "native"
    assert api.settings.live_transcription is False
    assert api.settings.live_transcription_method == "chunked"
    assert payload == {
        "live_transcription": False,
        "live_transcription_method": "chunked",
    }


def test_set_live_transcription_is_a_noop_on_native(monkeypatch):
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()
    api.settings.engine = "native"
    api.set_live_transcription(True)
    assert api.settings.live_transcription is False


def test_initial_state_exposes_recent_questions(monkeypatch):
    """The startup payload carries the ring: the Questions tab seeds its
    suggestions from it before the session's first ask."""
    import queue
    import threading

    import gui.web_api as web_api
    from settings import Settings

    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    monkeypatch.setattr(
        "gui.web_api.load_recent_questions",
        lambda: ["Вопрос один?", "Вопрос два?"],
    )
    api = web_api.WebApi.__new__(web_api.WebApi)
    api.settings = Settings()
    api._settings_save_lock = threading.Lock()
    api._events = queue.Queue()
    api._templates = {"version": 1, "templates": []}
    api._templates_lock = threading.RLock()
    api._meeting_glossary = []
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
    api._last_wavs = []
    api._has_transcript = False
    api._transcription_state = "idle"
    api._capture_warning = ""
    api._models_snapshot = lambda: {}
    api._initial_local_setup_plan = lambda: {}
    api._device_state = lambda: {}
    api._update_snapshot = lambda: {}
    api._meeting_history = lambda: []
    monkeypatch.setattr("gui.web_api._recordings_storage_state", lambda: {})

    state = api.get_initial_state()

    assert state["recent_questions"] == ["Вопрос один?", "Вопрос два?"]


def test_analysis_jobs_do_not_lock_the_transcription_pick(monkeypatch):
    """A running summary/question snapshots its provider/model/key at
    admission, so engine/model/language changes only shape the NEXT pass and
    must go through — the reported bug was a frozen model selector during a
    summary. Recording still locks the whole capture chain."""
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()
    api.session = None
    api._transcribing = False
    api._saving_recording = False
    api._batch_running = False

    api._analyzing = True
    assert api.set_engine("groq")["ok"] is True
    assert api.settings.engine == "groq"

    api._analyzing = False
    api._asking_question = True
    api.set_model("whisper-large-v3-turbo")
    assert api.settings.groq_model == "whisper-large-v3-turbo"

    api._asking_question = False
    api._analyzing = True
    api.set_language("ru")
    assert api.settings.language == "ru"

    # A recording is a real capture-chain change: the pick stays frozen.
    api._analyzing = False
    api.session = object()
    assert api.set_engine("local")["ok"] is False
    assert api.settings.engine == "groq"
    api.set_language("de")
    assert api.settings.language == "ru"


# --- Interview needs the streaming engine -----------------------------------


def _warn_keys(events):
    return [ev["payload"]["key"] for ev in events if ev["kind"] == "warn"]


def test_selecting_interview_switches_a_non_streaming_engine_to_nemotron(monkeypatch):
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = _api_with_live_setup(monkeypatch, runtime_ready=True, model_downloaded=True)
    api._events = queue.Queue()
    api.settings.engine = "native"
    api.settings.local_engine = "native"
    api.settings.live_transcription = False
    api.settings.interview_enabled = False

    result = api.set_mode("interview")

    assert result["ok"] is True
    assert result["mode"] == "interview"
    assert result["engine"] == "nemotron"
    assert result["model"] == api.settings.live_streaming_model
    assert result["live_transcription"] is True
    assert result["live_transcription_method"] == "streaming"
    assert api.settings.mode == "interview"
    assert api.settings.engine == "nemotron"
    assert api.settings.interview_enabled is True
    assert _warn_keys(api.poll()) == ["warn.interviewEngineSwitched"]


def test_selecting_interview_on_nemotron_keeps_the_engine_silently(monkeypatch):
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = _api_with_live_setup(monkeypatch, runtime_ready=True, model_downloaded=True)
    api._events = queue.Queue()
    api.settings.engine = "nemotron"

    result = api.set_mode("interview")

    assert result == {"ok": True, "mode": "interview"}
    assert _warn_keys(api.poll()) == []


def test_leaving_interview_clears_the_scenario_flag(monkeypatch):
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = _api_with_live_setup(monkeypatch, runtime_ready=True, model_downloaded=True)
    api._events = queue.Queue()
    api.settings.engine = "nemotron"

    entered = api.set_mode("interview")
    assert entered == {"ok": True, "mode": "interview"}
    assert api.settings.interview_enabled is True

    left = api.set_mode("call")
    assert left == {"ok": True, "mode": "call"}
    assert api.settings.interview_enabled is False
    events = api.poll()
    assert {"kind": "settings", "payload": {"mode": "call", "interview_enabled": False}} in events


def test_selecting_interview_without_nemotron_offers_its_setup(monkeypatch):
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = _api_with_live_setup(monkeypatch, runtime_ready=True, model_downloaded=False)
    api._events = queue.Queue()
    api.settings.engine = "native"

    result = api.set_mode("interview")

    assert result["needs_local_setup"] is True
    plan = result["local_setup"]
    assert (plan["engine"], plan["mode"]) == ("nemotron", "interview")
    assert [item["id"] for item in plan["components"]] == [api.settings.live_streaming_model]
    assert (api.settings.engine, api.settings.mode) == ("native", "call")
    assert _warn_keys(api.poll()) == ["warn.interviewEngineSetup"]


def test_a_non_streaming_pick_leaves_interview_for_call(monkeypatch):
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    monkeypatch.setattr("runtime_manager.use_external_runtime", lambda: False)
    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()
    api.settings.engine = "nemotron"
    api.settings.mode = "interview"
    api.settings.interview_enabled = True

    result = api.set_engine("groq")

    assert result["ok"] is True
    assert result["mode"] == "call"
    assert api.settings.mode == "call"
    assert api.settings.interview_enabled is False
    events = api.poll()
    assert {"kind": "settings", "payload": {"mode": "call", "interview_enabled": False}} in events
    assert "warn.interviewModeLeft" in _warn_keys(events)


def test_a_streaming_pick_keeps_interview(monkeypatch):
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = _api_with_live_setup(monkeypatch, runtime_ready=True, model_downloaded=True)
    api._events = queue.Queue()
    api.settings.engine = "nemotron"
    api.settings.mode = "interview"

    result = api.set_engine("nemotron", api.settings.live_streaming_model)

    assert result["mode"] == "interview"
    assert api.settings.mode == "interview"
    assert "warn.interviewModeLeft" not in _warn_keys(api.poll())


def test_setup_plan_for_a_non_streaming_pick_in_interview_targets_call(monkeypatch):
    import live_model_manager
    from live_model_manager import DEFAULT_NATIVE_MODEL

    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()
    api.settings.engine = "nemotron"
    api.settings.mode = "interview"
    monkeypatch.setattr(live_model_manager, "is_downloaded", lambda model_id: False)
    monkeypatch.setattr("live_runtime_manager.supports_offline", lambda: True)
    monkeypatch.setattr(
        api,
        "_live_setup_snapshot",
        lambda validate=False: {"runtime": {"ready": False}, "model": {"downloaded": False}},
    )

    result = api.set_engine("native", DEFAULT_NATIVE_MODEL)

    assert result["needs_local_setup"] is True
    assert result["local_setup"]["mode"] == "call"
    # Nothing changes until the setup completes; the user may still cancel.
    assert api.settings.mode == "interview"


def test_nemotron_setup_for_interview_applies_engine_and_mode_together(monkeypatch):
    api = _api_ready_for_nemotron_download(monkeypatch)
    api.settings.engine = "native"
    api.settings.interview_enabled = False
    monkeypatch.setattr(api, "_start_live_download", lambda component: {"ok": True})

    result = api.download_local_setup("nemotron", "interview")

    assert result["ok"] is True
    _wait_setup_job_settled(api)
    assert api._local_setup_state["state"] == "complete"
    assert (api.settings.engine, api.settings.mode) == ("nemotron", "interview")
    assert api.settings.interview_enabled is True
    events = api.poll()
    settings_events = [ev["payload"] for ev in events if ev["kind"] == "settings"]
    assert any(
        payload.get("mode") == "interview" and payload.get("interview_enabled") is True
        for payload in settings_events
    )
    assert any(ev["kind"] == "interview_session" for ev in events)


def test_setup_for_a_non_streaming_engine_never_persists_interview(monkeypatch):
    api = _api_ready_for_nemotron_download(monkeypatch)
    api.settings.engine = "nemotron"
    api.settings.mode = "interview"
    api.settings.interview_enabled = True
    monkeypatch.setattr(api, "_start_live_download", lambda component: {"ok": True})
    monkeypatch.setattr("live_runtime_manager.supports_offline", lambda: True)

    result = api.download_local_setup("native", "interview")

    assert result["ok"] is True
    _wait_setup_job_settled(api)
    assert (api.settings.engine, api.settings.mode) == ("native", "call")
    assert api.settings.interview_enabled is False
    assert "warn.interviewModeLeft" in _warn_keys(api.poll())

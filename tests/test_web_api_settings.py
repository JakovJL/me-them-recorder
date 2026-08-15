import queue
import threading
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


def test_live_draft_setters_persist_and_emit_settings(monkeypatch):
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()
    api.session = None

    assert api.set_live_transcription_method("streaming") == {
        "ok": True,
        "value": "streaming",
    }
    assert api.set_live_streaming_model(
        "nemotron-3.5-asr-streaming-0.6b-Q8_0"
    ) == {"ok": True, "value": "nemotron-3.5-asr-streaming-0.6b-Q8_0"}
    assert api.set_post_stop_transcription("keep_quick") == {
        "ok": True,
        "value": "keep_quick",
    }
    assert api.settings.live_transcription_method == "streaming"
    assert api.settings.live_streaming_model.endswith("Q8_0")
    assert api.settings.post_stop_transcription == "keep_quick"
    payloads = [
        event["payload"] for event in api.poll() if event["kind"] == "settings"
    ]
    assert {"live_transcription_method": "streaming"} in payloads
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
    } <= set(creds)


def test_delete_credential_unknown_name(monkeypatch):
    api = WebApi.__new__(WebApi)
    res = api.delete_credential("NOT_A_TOKEN")
    assert res["ok"] is False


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
    saved = {}
    monkeypatch.setattr(
        credmod,
        "save_tokens",
        lambda g, h, path=None, openrouter_api_key="", custom_api_key="": saved.update(
            g=g, h=h, o=openrouter_api_key, c=custom_api_key
        ),
    )
    monkeypatch.setattr(credmod, "verify_groq", lambda k: {"ok": True, "message": "Groq подключён"})
    monkeypatch.setattr(credmod, "verify_hf", lambda t: {"ok": True, "message": "HF-токен валиден"})
    monkeypatch.setattr(credmod, "verify_openrouter", lambda t: {"ok": True, "message": "ok"})
    api = WebApi.__new__(WebApi)
    res = api.save_credentials("", "")
    assert res["ok"] is True
    assert saved == {
        "g": "groqval", "h": "hfval", "o": "", "c": ""
    }, "empty fields must keep existing tokens"


def test_verify_credentials_no_disk_write(monkeypatch):
    import credentials as credmod

    saved = {}
    monkeypatch.setattr(credmod, "verify_groq", lambda k: {"ok": True, "message": "ok"})
    monkeypatch.setattr(credmod, "verify_hf", lambda t: {"ok": True, "message": "ok"})
    monkeypatch.setattr(credmod, "verify_openrouter", lambda t: {"ok": True, "message": "ok"})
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

    def _boom(g, h, path=None, openrouter_api_key="", custom_api_key=""):
        raise OSError("disk full")
    monkeypatch.setattr(credmod, "save_tokens", _boom)
    api = WebApi.__new__(WebApi)
    res = api.save_credentials("gsk_x", "hf_y")
    assert res["ok"] is False
    assert res["error"]["key"] == "error.unexpected"
    assert "disk full" in res["error"]["params"]["message"]

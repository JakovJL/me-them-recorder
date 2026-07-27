import queue
import threading
import os
import time
from types import SimpleNamespace

import pytest

from gui.web_api import (
    DeviceChoice,
    WebApi,
    _exception_msg,
    _msg,
    _recordings_storage_state,
    _stream_health,
)
from output import _hhmmss


def test_hhmmss():
    assert _hhmmss(0) == "[00:00:00]"
    assert _hhmmss(3661) == "[01:01:01]"


def test_poll_drains_queue():
    api = WebApi.__new__(WebApi)
    api._events = queue.Queue()
    api._events.put(("status", "готов"))
    api._events.put(("timer", 12.5))
    out = api.poll()
    assert out == [
        {"kind": "status", "payload": "готов"},
        {"kind": "timer", "payload": 12.5},
    ]
    assert api.poll() == []


def test_openrouter_errors_use_stable_localized_message_keys():
    from analysis.openrouter import AnalysisPrivacyError, AnalysisTruncatedError

    assert _exception_msg(AnalysisPrivacyError("provider detail")) == {
        "key": "error.openrouterPrivacyPolicy",
        "params": {},
    }
    assert _exception_msg(AnalysisTruncatedError("provider detail")) == {
        "key": "error.analysisResponseTruncated",
        "params": {},
    }


def test_contact_buttons_and_legacy_aliases_copy_only_configured_values(monkeypatch):
    from config import CONTACT_EMAIL, CONTACT_TELEGRAM

    copied = []
    monkeypatch.setattr("gui.web_api._set_clipboard", copied.append)
    api = WebApi.__new__(WebApi)

    assert api.copy_telegram_contact() == {"ok": True}
    assert api.open_telegram_contact() == {"ok": True}
    assert api.copy_email_contact() == {"ok": True}
    assert api.open_email_contact() == {"ok": True}
    assert copied == [CONTACT_TELEGRAM, CONTACT_TELEGRAM, CONTACT_EMAIL, CONTACT_EMAIL]


def test_generation_token_drops_stale_puts():
    api = WebApi.__new__(WebApi)
    api._events = queue.Queue()
    api._gen = 0
    api._gen_lock = __import__("threading").Lock()
    with api._gen_lock:
        api._events.queue.clear()
        api._gen += 1
        gen = api._gen
    captured = {}

    def put(kind, payload):
        with api._gen_lock:
            if gen != api._gen:
                return
            api._events.put({"kind": kind, "payload": payload})

    put("status", "a")
    with api._gen_lock:
        api._gen += 1
    put("status", "b")
    assert api._events.qsize() == 1
    assert api._events.get()["payload"] == "a"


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


def test_copy_transcript_calls_clipboard(monkeypatch):
    import gui.web_api as wa

    captured = {}
    monkeypatch.setattr(wa, "_set_clipboard", lambda text: captured.update(text=text))
    api = WebApi.__new__(WebApi)
    res = api.copy_transcript("привет")
    assert res == {"ok": True}
    assert captured["text"] == "привет"


def test_copy_transcript_handles_clipboard_error(monkeypatch):
    import gui.web_api as wa

    def _boom(text):
        raise OSError("locked")

    monkeypatch.setattr(wa, "_set_clipboard", _boom)
    api = WebApi.__new__(WebApi)
    res = api.copy_transcript("x")
    assert res["ok"] is False
    assert res["error"]["key"] == "error.copyFailed"
    assert "locked" in res["error"]["params"]["message"]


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
        "runtime", "whisper-medium"
    ]
    assert plan["download_bytes"] > 100

    api.settings.engine = "groq"
    api.settings.local_runtime_prompt_seen = False
    initial = api._initial_local_setup_plan()
    assert initial["engine"] == "local"
    assert initial["prompt_on_start"] is True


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
    assert api.set_recording_audio_format("flac")["ok"] is True
    api.set_delete_wav(True)
    api.set_devices("Microphone", "Speakers")

    assert len(snapshots) == 10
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
    }
    assert {key: snapshots[-1][key] for key in expected} == expected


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


def test_auto_loopback_is_refreshed_immediately_before_recording(monkeypatch):
    import audio.capture as capture_mod
    from audio.devices import DeviceInfo
    from settings import Settings

    mic = DeviceInfo(1, "Mic", "WASAPI", 1, 0, 48000.0)
    old_output = DeviceInfo(16, "Speakers", "PyAudioWPatch", 2, 0, 48000.0, True)
    new_output = DeviceInfo(17, "Headphones", "PyAudioWPatch", 2, 0, 48000.0, True)
    api = WebApi.__new__(WebApi)
    api.settings = Settings(
        mode="call",
        input_device={"name": mic.name, "hostapi": mic.hostapi},
        loopback_auto=True,
    )
    api.session = None
    api._events = queue.Queue()
    api._capture_warning = ""
    api._input_choices = [DeviceChoice(mic.label, mic)]
    api._loopback_choices = [DeviceChoice("Авто — Speakers", old_output, automatic=True)]

    def refresh_devices():
        api._input_choices = [DeviceChoice(mic.label, mic)]
        api._loopback_choices = [
            DeviceChoice("Авто — Headphones", new_output, automatic=True),
            DeviceChoice(new_output.label, new_output),
        ]

    selected = {}

    class FakeSession:
        def __init__(self, mic_device, loopback_device):
            selected.update(mic=mic_device, loopback=loopback_device)

        def start(self):
            pass

    api._populate_devices = refresh_devices
    api._check_required_models_ready = lambda *args, **kwargs: None
    api._channel_health = lambda session: {"me": {"level": 0.0}, "them": None}
    api._set_capture_warning = lambda warning: None
    api._start_clock = lambda: None
    monkeypatch.setattr(capture_mod, "RecordingSession", FakeSession)

    result = api.start_recording()

    assert result["ok"] is True
    assert selected["loopback"] is new_output


def test_room_mode_starts_without_loopback(monkeypatch):
    import audio.capture as capture_mod
    from audio.devices import DeviceInfo
    from settings import Settings

    mic = DeviceInfo(1, "Mic", "WASAPI", 1, 0, 48000.0)
    api = WebApi.__new__(WebApi)
    api.settings = Settings(mode="room")
    api.session = None
    api._events = queue.Queue()
    api._capture_warning = ""
    api._last_wavs = {"me": "old.wav"}
    api._input_choices = [DeviceChoice(mic.label, mic)]
    api._loopback_choices = [DeviceChoice("— (нет loopback)", None)]
    selected = {}

    class FakeSession:
        def __init__(self, mic_device, loopback_device):
            selected.update(mic=mic_device, loopback=loopback_device)
            self.loopback = loopback_device

        def start(self):
            pass

    api._channel_health = lambda session: {"me": {"level": 0.0}, "them": None}
    api._check_required_models_ready = lambda *args, **kwargs: None
    api._set_capture_warning = lambda warning: None
    api._start_clock = lambda: None
    monkeypatch.setattr(capture_mod, "RecordingSession", FakeSession)

    result = api.start_recording()

    assert result["ok"] is True
    assert selected == {"mic": mic, "loopback": None}
    assert api._last_wavs == {}
    assert any(
        event["kind"] == "has_wav" and event["payload"] is False
        for event in api.poll()
    )


def test_channel_health_marks_missing_then_recovers():
    stream = SimpleNamespace(
        chunks=[],
        peak_rms=0.0,
        duration=0.0,
        device=SimpleNamespace(name="System audio"),
        lock=threading.Lock(),
    )

    assert _stream_health(stream, 2.9)["state"] == "ok"
    assert _stream_health(stream, 3.0)["state"] == "missing"

    stream.chunks.append(SimpleNamespace(t_end=3.1, rms=0.01))
    stream.peak_rms = 0.01
    assert _stream_health(stream, 3.2)["state"] == "ok"


def test_channel_health_marks_fifteen_seconds_of_weak_signal():
    stream = SimpleNamespace(
        chunks=[SimpleNamespace(t_end=15.0, rms=0.001)],
        peak_rms=0.001,
        duration=0.0,
        device=SimpleNamespace(name="Quiet mic"),
        lock=threading.Lock(),
    )

    assert _stream_health(stream, 14.9)["state"] == "ok"
    assert _stream_health(stream, 15.0)["state"] == "silent"


def test_empty_loopback_produces_persistent_result_warning():
    health = {
        "me": {"state": "ok", "peak_dbfs": -20.0},
        "them": {"state": "silent", "peak_dbfs": -120.0},
    }

    warning = WebApi._warning_from_health(health, final=True)

    assert warning == [{"key": "warn.themNotRecorded", "params": {}}]

    api = WebApi.__new__(WebApi)
    api._events = queue.Queue()
    api._capture_warning = ""
    api._set_capture_warning([])
    assert api._capture_warning == ""
    assert api.poll() == []
    api._set_capture_warning(warning)
    assert api.poll() == [{"kind": "capture_warning", "payload": warning}]


def test_empty_channel_warning_does_not_block_automatic_transcription(monkeypatch, tmp_path):
    import audio.io as audio_io
    from settings import Settings

    api = WebApi.__new__(WebApi)
    api.settings = Settings(mode="call")
    api._events = queue.Queue()
    api._capture_warning = ""
    api._last_wavs = {}
    api._last_stem = ""
    api._last_mode = "call"
    api.session = SimpleNamespace(
        stop=lambda: None,
        streams=lambda: [],
        loopback=object(),
    )
    health = {
        "mode": "call",
        "me": {
            "state": "ok", "peak_dbfs": -20.0, "device": "Mic",
            "chunks": 10, "duration": 5.0,
        },
        "them": {
            "state": "missing", "peak_dbfs": -120.0, "device": "Output",
            "chunks": 0, "duration": 5.0,
        },
    }
    api._channel_health = lambda session: health
    api._log_channel_health = lambda payload: None
    saved = {"me": tmp_path / "me.wav", "them": tmp_path / "them.wav"}
    monkeypatch.setattr(
        audio_io,
        "save_session",
        lambda streams, stem, audio_format: saved,
    )
    started = {}
    api._start_transcription = lambda paths, stem, mode_key: started.update(
        paths=paths, stem=stem, mode=mode_key,
    )

    result = api.stop_recording()

    assert result["ok"] is True
    assert started["mode"] == "call"
    assert started["paths"]["them"].endswith("them.wav")
    assert {"key": "warn.themNotRecorded", "params": {}} in api._capture_warning


def test_repeated_stop_during_save_does_not_duplicate_recording(monkeypatch, tmp_path):
    import audio.io as audio_io
    import gui.web_api as web_api
    from settings import Settings

    save_started = threading.Event()
    allow_save = threading.Event()
    save_calls = []

    def blocking_save(streams, stem, audio_format):
        save_calls.append((streams, stem))
        save_started.set()
        assert allow_save.wait(timeout=2)
        return {"me": tmp_path / "me.wav", "them": tmp_path / "them.wav"}

    api = WebApi.__new__(WebApi)
    api.settings = Settings(mode="call")
    api._events = queue.Queue()
    api._recording_stop_lock = threading.Lock()
    api._saving_recording = False
    api._capture_warning = ""
    api._last_wavs = {}
    api._last_stem = ""
    api._last_mode = "call"
    api._closing = True
    api.session = SimpleNamespace(
        stop=lambda: None,
        streams=lambda: ["me", "them"],
        loopback=object(),
    )
    health = {
        "mode": "call",
        "me": {"state": "ok", "peak_dbfs": -20.0},
        "them": {"state": "ok", "peak_dbfs": -20.0},
    }
    api._channel_health = lambda session: health
    api._log_channel_health = lambda payload: None
    monkeypatch.setattr(audio_io, "save_session", blocking_save)
    monkeypatch.setattr(web_api, "_recordings_storage_state", lambda: {})

    first_result = {}
    first = threading.Thread(
        target=lambda: first_result.update(api.stop_recording()), daemon=True
    )
    first.start()
    assert save_started.wait(timeout=2)

    repeated = api.stop_recording()
    allow_save.set()
    first.join(timeout=2)

    assert repeated == {"ok": True, "saving": True}
    assert first_result["ok"] is True
    assert len(save_calls) == 1
    assert api.session is None
    assert api._saving_recording is False


def test_stop_freezes_capture_before_waiting_for_live_worker(monkeypatch, tmp_path):
    import audio.io as audio_io
    import gui.web_api as web_api
    from settings import Settings

    order = []
    api = WebApi.__new__(WebApi)
    api.settings = Settings(mode="call")
    api._events = queue.Queue()
    api._recording_stop_lock = threading.Lock()
    api._saving_recording = False
    api._capture_warning = ""
    api._last_wavs = {}
    api._last_stem = ""
    api._last_mode = "call"
    api._closing = True
    api._live_attempted = True
    api._live_segments = []
    api._live_segments_lock = threading.Lock()

    session = SimpleNamespace(loopback=object(), stopped=False)

    def stop_session():
        queued = list(api._events.queue)
        assert queued[:2] == [
            ("state", "saving"),
            ("status", {"key": "status.savingWav", "params": {}}),
        ]
        session.stopped = True
        order.append("capture")

    session.stop = stop_session
    session.elapsed = lambda: 17.5
    session.streams = lambda: ["me", "them"]
    api.session = session

    def stop_live_worker():
        assert session.stopped is True
        order.append("live")

    api._stop_live_worker = stop_live_worker
    health = {
        "mode": "call",
        "me": {"state": "ok", "peak_dbfs": -20.0},
        "them": {"state": "ok", "peak_dbfs": -20.0},
    }
    api._channel_health = lambda current: health
    api._log_channel_health = lambda payload: None

    def save_session(streams, stem, audio_format):
        assert session.stopped is True
        order.append("save")
        return {"me": tmp_path / "me.wav", "them": tmp_path / "them.wav"}

    monkeypatch.setattr(audio_io, "save_session", save_session)
    monkeypatch.setattr(web_api, "_recordings_storage_state", lambda: {})

    result = api.stop_recording()
    events = api.poll()

    assert result["ok"] is True
    assert order == ["capture", "live", "save"]
    assert [event["payload"] for event in events if event["kind"] == "state"] == [
        "saving",
        "idle",
    ]
    assert [event["payload"] for event in events if event["kind"] == "timer"] == [
        17.5
    ]


def test_stop_from_recording_reaches_idle(monkeypatch, tmp_path):
    import audio.io as audio_io
    import gui.web_api as web_api
    from audio.capture import SessionState
    from settings import Settings

    api = WebApi.__new__(WebApi)
    api.settings = Settings(mode="call")
    api._events = queue.Queue()
    api._recording_stop_lock = threading.Lock()
    api._saving_recording = False
    api._capture_warning = ""
    api._last_wavs = {}
    api._last_stem = ""
    api._last_mode = "call"
    api._closing = True
    api._live_attempted = False

    session = SimpleNamespace(
        state=SessionState.RECORDING,
        loopback=object(),
        stopped=False,
    )
    session.stop = lambda: setattr(session, "stopped", True)
    session.elapsed = lambda: 12.0
    session.streams = lambda: ["me", "them"]
    api.session = session

    health = {
        "mode": "call",
        "me": {"state": "ok", "peak_dbfs": -20.0},
        "them": {"state": "ok", "peak_dbfs": -20.0},
    }
    api._channel_health = lambda current: health
    api._log_channel_health = lambda payload: None
    monkeypatch.setattr(
        audio_io,
        "save_session",
        lambda streams, stem, audio_format: {
            "me": tmp_path / "me.wav",
            "them": tmp_path / "them.wav",
        },
    )
    monkeypatch.setattr(web_api, "_recordings_storage_state", lambda: {})

    result = api.stop_recording()
    events = api.poll()

    assert result["ok"] is True
    assert session.stopped is True
    assert api.session is None
    assert api._saving_recording is False
    assert [event["payload"] for event in events if event["kind"] == "state"] == [
        "saving",
        "idle",
    ]


def test_recordings_storage_counts_all_supported_source_audio(monkeypatch, tmp_path):
    import gui.web_api as web_api

    (tmp_path / "one.wav").write_bytes(b"a" * 25)
    (tmp_path / "two.flac").write_bytes(b"a" * 15)
    (tmp_path / "three.opus").write_bytes(b"a" * 10)
    (tmp_path / "transcript.txt").write_bytes(b"b" * 90)
    monkeypatch.setattr(web_api, "RECORDINGS_DIR", tmp_path)
    monkeypatch.setattr(web_api, "RECORDINGS_STORAGE_LIMIT_BYTES", 100)

    state = _recordings_storage_state()

    assert state["bytes"] == 50
    assert state["count"] == 3
    assert state["ratio"] == 0.5
    assert state["over_limit"] is False
    assert state["path"] == str(tmp_path.resolve())


def test_recordings_storage_turns_over_limit_only_above_threshold(monkeypatch, tmp_path):
    import gui.web_api as web_api

    wav = tmp_path / "recording.wav"
    monkeypatch.setattr(web_api, "RECORDINGS_DIR", tmp_path)
    monkeypatch.setattr(web_api, "RECORDINGS_STORAGE_LIMIT_BYTES", 5)
    wav.write_bytes(b"12345")
    assert _recordings_storage_state()["over_limit"] is False

    wav.write_bytes(b"123456")
    assert _recordings_storage_state()["over_limit"] is True


def test_restore_last_recording_accepts_flac_and_legacy_wav(monkeypatch, tmp_path):
    import gui.web_api as web_api

    old = tmp_path / "meeting_old_me.wav"
    current_me = tmp_path / "meeting_new_me.flac"
    current_them = tmp_path / "meeting_new_them.flac"
    for path in (old, current_me, current_them):
        path.write_bytes(b"audio")
    os.utime(old, (1, 1))
    os.utime(current_me, (2, 2))
    os.utime(current_them, (2, 2))
    monkeypatch.setattr(web_api, "RECORDINGS_DIR", tmp_path)
    api = WebApi.__new__(WebApi)
    api._last_wavs = {}

    api._restore_last_recording()

    assert api._last_stem == "meeting_new"
    assert api._last_mode == "call"
    assert api._last_wavs == {
        "me": str(current_me),
        "them": str(current_them),
    }


def test_clear_recordings_removes_source_audio_but_preserves_transcripts(monkeypatch, tmp_path):
    import gui.web_api as web_api

    wav = tmp_path / "meeting_me.wav"
    opus = tmp_path / "meeting_them.opus"
    flac = tmp_path / "meeting_room.flac"
    transcript = tmp_path / "meeting.txt"
    wav.write_bytes(b"audio")
    opus.write_bytes(b"compact")
    flac.write_bytes(b"lossless")
    transcript.write_text("keep", encoding="utf-8")
    monkeypatch.setattr(web_api, "RECORDINGS_DIR", tmp_path)
    api = WebApi.__new__(WebApi)
    api.session = None
    api._transcribing = False
    api._events = queue.Queue()
    api._last_wavs = {"me": str(wav)}

    result = api.clear_recordings()

    assert result["ok"] is True
    assert result["deleted"] == 3
    assert result["freed_bytes"] == 5 + 7 + 8
    assert not wav.exists()
    assert not opus.exists()
    assert not flac.exists()
    assert transcript.read_text(encoding="utf-8") == "keep"
    assert api._last_wavs == {}


def test_clear_recordings_is_blocked_while_busy(monkeypatch, tmp_path):
    import gui.web_api as web_api

    wav = tmp_path / "active.wav"
    wav.write_bytes(b"audio")
    monkeypatch.setattr(web_api, "RECORDINGS_DIR", tmp_path)
    api = WebApi.__new__(WebApi)
    api.session = object()
    api._transcribing = False

    result = api.clear_recordings()

    assert result["ok"] is False
    assert wav.exists()


def test_only_one_transcription_can_run_at_a_time():
    from settings import Settings

    api = WebApi.__new__(WebApi)
    api._events = queue.Queue()
    api._transcribe_state_lock = threading.Lock()
    api.settings = Settings(mode="call")

    assert api._begin_transcription() is True
    assert api._begin_transcription() is False
    assert api._start_transcription(
        {"me": "me.wav", "them": "them.wav"},
        "meeting",
        mode_key="call",
    ) is False
    assert any(
        event["kind"] == "error"
        and event["payload"] == {"key": "error.transcriptionRunning", "params": {}}
        for event in api.poll()
    )

    api._finish_transcription("error", False)
    assert api._transcribing is False
    assert api._transcription_state == "error"
    assert api._begin_transcription() is True


def test_configuration_is_locked_during_recording():
    from config import MODES
    from settings import Settings

    api = WebApi.__new__(WebApi)
    api.settings = Settings(mode="call")
    api.session = object()
    api._transcribing = False
    api._events = queue.Queue()
    room_label = next(mode.key for mode in MODES if mode.key == "room")

    api.set_mode(room_label)

    assert api.settings.mode == "call"
    event = api.poll()[0]
    assert event["kind"] == "warn"
    assert event["payload"] == {"key": "warn.settingsLocked", "params": {}}


def test_start_recording_is_blocked_during_transcription():
    api = WebApi.__new__(WebApi)
    api.session = None
    api._transcribing = True

    result = api.start_recording()

    assert result["ok"] is False
    assert result["error"] == {"key": "error.waitTranscription", "params": {}}


def test_save_outputs_is_blocked_during_transcription():
    api = WebApi.__new__(WebApi)
    api._transcribing = True

    result = api.save_outputs(delete_wav=False)

    assert result["ok"] is False
    assert result["error"] == {"key": "error.waitTranscription", "params": {}}


def test_save_outputs_is_allowed_during_analysis_and_question(monkeypatch, tmp_path):
    calls = []

    def fake_write_both(segments, stem, wav_paths, delete_wav):
        calls.append((segments, stem, wav_paths, delete_wav))
        return {
            "txt": tmp_path / "meeting.txt",
            "json": tmp_path / "meeting.json",
        }

    monkeypatch.setattr("output.write_both", fake_write_both)
    api = WebApi.__new__(WebApi)
    api.session = None
    api._transcribing = False
    api._last_segments = [object()]
    api._last_stem = "meeting"
    api._last_wavs = {}
    api._events = queue.Queue()

    for analyzing, asking in ((True, False), (False, True)):
        api._analyzing = analyzing
        api._asking_question = asking
        result = api.save_outputs(delete_wav=False)
        assert result["ok"] is True

    assert len(calls) == 2


def test_processing_admission_blocks_analysis_and_transcription_overlap():
    api = WebApi.__new__(WebApi)
    api._events = queue.Queue()
    api._transcribe_state_lock = threading.Lock()
    api._transcribing = False
    api._analyzing = False
    api._asking_question = False

    assert api._begin_analysis() is True
    assert api._begin_transcription() is False
    api._finish_analysis("error", "stop")
    assert api._begin_question() is True
    assert api._begin_transcription() is False
    api._finish_question("error", "stop")
    assert api._begin_transcription() is True


def test_set_openrouter_model_accepts_free_and_paid_models(monkeypatch):
    from settings import Settings

    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = WebApi.__new__(WebApi)
    api.settings = Settings()
    api.session = None
    api._transcribing = False
    api._analyzing = False
    api._asking_question = False

    monkeypatch.setattr(
        "analysis.list_models",
        lambda: [
            {
                "id": "example/model:free",
                "name": "Example Free",
                "context_length": 32_000,
                "expiration_date": None,
                "is_free": True,
                "prompt_price": 0,
                "completion_price": 0,
                "supports_structured_output": False,
            },
            {
                "id": "openai/gpt-4.1",
                "name": "GPT-4.1",
                "context_length": 1_000_000,
                "expiration_date": None,
                "is_free": False,
                "prompt_price": 2,
                "completion_price": 8,
                "supports_structured_output": True,
            },
        ],
    )

    rejected = api.set_openrouter_model("broken-id")
    assert api.set_openrouter_model("/model")["ok"] is False
    assert api.set_openrouter_model("provider/")["ok"] is False
    assert api.set_openrouter_model("provider/nested/model")["ok"] is False
    paid = api.set_openrouter_model("openai/gpt-4.1")
    free = api.set_openrouter_model("example/model:free")

    assert rejected["ok"] is False
    assert paid == {"ok": True, "model": "openai/gpt-4.1"}
    assert free == {"ok": True, "model": "example/model:free"}
    assert api.settings.openrouter_model == "example/model:free"
    assert api._openrouter_supports_structured_output("example/model:free") is False
    listed = api.list_openrouter_models()
    assert [model["id"] for model in listed["models"]] == [
        "openrouter/free",
        "example/model:free",
        "openai/gpt-4.1",
    ]
    assert api._openrouter_supports_structured_output("openrouter/free") is True
    assert api._openrouter_supports_structured_output("custom/model") is False
    api._openrouter_models_cache = None
    api._openrouter_models_cache_at = 0.0
    api._openrouter_models_cache_ttl = 300.0
    monkeypatch.setattr(
        "analysis.list_models",
        lambda: (_ for _ in ()).throw(RuntimeError("offline")),
    )
    assert api._openrouter_supports_structured_output("custom/model") is False
    consent = api.set_openrouter_data_collection(True)
    assert consent == {"ok": True, "enabled": True}
    assert api.settings.openrouter_allow_data_collection is True


def _custom_api_bridge(monkeypatch):
    from settings import Settings

    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api = WebApi.__new__(WebApi)
    api.settings = Settings()
    api.session = None
    api._events = queue.Queue()
    api._transcribing = False
    api._analyzing = False
    api._asking_question = False
    api._custom_api_key = ""
    api._custom_models_cache = None
    api._custom_models_cache_at = 0.0
    api._custom_models_cache_identity = None
    api._custom_models_cache_ttl = 300.0
    return api


def test_custom_model_catalogue_is_cached_and_force_refreshes(monkeypatch):
    api = _custom_api_bridge(monkeypatch)
    calls = []
    monkeypatch.setattr(
        "analysis.custom_api.list_models",
        lambda base_url, key: calls.append((base_url, key)) or [
            {"id": "local-model", "name": "Local Model"}
        ],
    )

    first = api.list_custom_models("http://localhost:1234/v1/", "secret")
    cached = api.list_custom_models("http://localhost:1234/v1", "secret")
    refreshed = api.list_custom_models(
        "http://localhost:1234/v1", "secret", force_refresh=True
    )

    assert first["ok"] is True and cached == first and refreshed == first
    assert calls == [
        ("http://localhost:1234/v1", "secret"),
        ("http://localhost:1234/v1", "secret"),
    ]


def test_custom_model_catalogue_uses_saved_key_when_field_is_blank(monkeypatch):
    api = _custom_api_bridge(monkeypatch)
    api._custom_api_key = "saved-secret"
    seen = {}
    monkeypatch.setattr(
        "analysis.custom_api.list_models",
        lambda base_url, key: seen.update(key=key) or [
            {"id": "local-model", "name": "Local Model"}
        ],
    )

    result = api.list_custom_models("http://localhost:1234/v1", "")

    assert result["ok"] is True
    assert seen["key"] == "saved-secret"


def test_save_custom_api_persists_key_and_switches_provider(monkeypatch):
    import credentials as credmod

    api = _custom_api_bridge(monkeypatch)
    saved = {}
    monkeypatch.setattr(
        "gui.web_api.current_tokens",
        lambda: {
            "GROQ_API_KEY": "groq",
            "HF_TOKEN": "hf",
            "OPENROUTER_API_KEY": "openrouter",
            "CUSTOM_API_KEY": "",
        },
    )
    monkeypatch.setattr(
        "analysis.custom_api.list_models",
        lambda base_url, key: [{"id": "local-model", "name": "Local Model"}],
    )
    monkeypatch.setattr(
        credmod,
        "save_tokens",
        lambda g, h, path=None, openrouter_api_key="", custom_api_key="": saved.update(
            g=g, h=h, o=openrouter_api_key, c=custom_api_key
        ),
    )

    result = api.save_custom_api(
        "http://localhost:1234/v1/", "local-model", "local-secret"
    )

    assert result["ok"] is True
    assert api.settings.analysis_provider == "custom"
    assert api.settings.custom_api_base_url == "http://localhost:1234/v1"
    assert api.settings.custom_api_model == "local-model"
    assert saved == {"g": "groq", "h": "hf", "o": "openrouter", "c": "local-secret"}

    switched = api.set_analysis_provider("openrouter")
    assert switched == {"ok": True, "provider": "openrouter"}
    assert api.settings.custom_api_model == "local-model"
    assert api._custom_api_key == "local-secret"


def test_custom_provider_cannot_activate_before_configuration(monkeypatch):
    api = _custom_api_bridge(monkeypatch)

    result = api.set_analysis_provider("custom")

    assert result == {
        "ok": False,
        "error": {"key": "error.customApiNotConfigured", "params": {}},
    }


def test_analyze_transcript_routes_to_custom_provider_without_key(monkeypatch):
    import gui.web_api as web_api
    from settings import Settings
    from transcribe.types import Segment

    seen = {}
    expected = {
        "summary": "Ready",
        "decisions": [],
        "tasks": [],
        "questions": [],
        "chapters": [],
        "model": "local-model",
        "provider": "custom",
    }

    def fake_analysis(segments, key, *, base_url, model, progress):
        seen.update(key=key, base_url=base_url, model=model)
        progress(1, 1)
        return expected

    class ImmediateThread:
        def __init__(self, target, **kwargs):
            self.target = target

        def start(self):
            self.target()

    monkeypatch.setattr("analysis.custom_api.analyze_transcript", fake_analysis)
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)
    api = WebApi.__new__(WebApi)
    api.settings = Settings(
        analysis_provider="custom",
        custom_api_base_url="http://localhost:1234/v1",
        custom_api_model="local-model",
    )
    api.session = None
    api._events = queue.Queue()
    api._transcribe_state_lock = threading.Lock()
    api._transcribing = False
    api._analyzing = False
    api._asking_question = False
    api._analysis_state = "idle"
    api._analysis_error = ""
    api._last_analysis = None
    api._last_segments = [Segment(0, 1, "Text", speaker="me")]
    api._last_stem = "meeting"
    api._custom_api_key = ""
    api._custom_models_cache = [{"id": "local-model", "name": "Local Model"}]

    result = api.analyze_transcript()

    assert result == {"ok": True}
    assert seen == {
        "key": "",
        "base_url": "http://localhost:1234/v1",
        "model": "local-model",
    }
    assert api._last_analysis["provider"] == "custom"
    assert api._last_analysis["model_name"] == "Local Model"


def test_ask_transcript_routes_to_custom_provider(monkeypatch):
    import gui.web_api as web_api
    from settings import Settings
    from transcribe.types import Segment

    seen = {}

    def fake_answer(
        segments, key, question, *, base_url, model, history, progress
    ):
        seen.update(
            key=key,
            question=question,
            base_url=base_url,
            model=model,
            history=history,
        )
        return {
            "answer": "Friday",
            "not_found": False,
            "evidence": [],
            "model": model,
            "provider": "custom",
        }

    class ImmediateThread:
        def __init__(self, target, **kwargs):
            self.target = target

        def start(self):
            self.target()

    monkeypatch.setattr("analysis.custom_api.answer_question", fake_answer)
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)
    api = WebApi.__new__(WebApi)
    api.settings = Settings(
        analysis_provider="custom",
        custom_api_base_url="http://localhost:1234/v1",
        custom_api_model="local-model",
    )
    api.session = None
    api._events = queue.Queue()
    api._transcribe_state_lock = threading.Lock()
    api._transcribing = False
    api._analyzing = False
    api._asking_question = False
    api._question_state = "idle"
    api._question_error = ""
    api._question_history = []
    api._last_segments = [Segment(0, 1, "We ship on Friday", speaker="them")]
    api._custom_api_key = "optional-secret"
    api._custom_models_cache = [{"id": "local-model", "name": "Local Model"}]

    result = api.ask_transcript("When do we ship?")

    assert result == {"ok": True}
    assert seen == {
        "key": "optional-secret",
        "question": "When do we ship?",
        "base_url": "http://localhost:1234/v1",
        "model": "local-model",
        "history": [],
    }
    assert api._question_history[0]["answer"]["provider"] == "custom"


def test_analyze_transcript_runs_worker_and_emits_result(monkeypatch):
    import analysis as analysis_module
    import gui.web_api as web_api
    from settings import Settings
    from transcribe.types import Segment

    expected = {
        "summary": "Готово",
        "decisions": [],
        "tasks": [],
        "questions": [],
        "chapters": [],
        "model": "model:free",
    }
    seen = {}

    def fake_analysis(
        segments,
        key,
        model,
        progress,
        allow_data_collection,
        structured_output,
    ):
        seen.update(
            segments=segments,
            key=key,
            model=model,
            allow_data_collection=allow_data_collection,
            structured_output=structured_output,
        )
        progress(1, 1)
        return expected

    class ImmediateThread:
        def __init__(self, target, **kwargs):
            self.target = target

        def start(self):
            self.target()

    monkeypatch.setattr(analysis_module, "analyze_transcript", fake_analysis)
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)
    api = WebApi.__new__(WebApi)
    api.settings = Settings()
    api.session = None
    api._events = queue.Queue()
    api._transcribe_state_lock = threading.Lock()
    api._transcribing = False
    api._analyzing = False
    api._analysis_state = "idle"
    api._analysis_error = ""
    api._last_analysis = None
    api._last_segments = [Segment(0, 1, "Текст", speaker="me")]
    api._last_stem = "meeting"
    api._openrouter_key = "sk-or-key"

    result = api.analyze_transcript()
    events = api.poll()

    assert result == {"ok": True}
    assert seen["key"] == "sk-or-key"
    assert seen["model"] == "openrouter/free"
    assert seen["allow_data_collection"] is False
    assert seen["structured_output"] is True
    assert api._last_analysis == expected
    assert api._analysis_state == "ready"
    assert any(e["kind"] == "analysis_progress" for e in events)
    assert any(e["kind"] == "analysis_done" and e["payload"] == expected for e in events)


def test_analyze_transcript_requires_key():
    from settings import Settings
    from transcribe.types import Segment

    api = WebApi.__new__(WebApi)
    api.settings = Settings()
    api.session = None
    api._last_segments = [Segment(0, 1, "Текст")]
    api._openrouter_key = ""

    result = api.analyze_transcript()

    assert result["ok"] is False
    assert result["error"] == {"key": "error.noOpenrouterKey", "params": {}}


def test_ask_transcript_runs_worker_and_appends_history(monkeypatch):
    import analysis as analysis_module
    import gui.web_api as web_api
    from settings import Settings
    from transcribe.types import Segment

    expected = {
        "answer": "В пятницу",
        "not_found": False,
        "evidence": [{
            "timestamp": "00:00:05",
            "speaker": "them",
            "excerpt": "В пятницу",
        }],
        "model": "model:free",
    }
    seen = {}

    def fake_answer(
        segments,
        key,
        question,
        model,
        history,
        progress,
        allow_data_collection,
        structured_output,
    ):
        seen.update(
            key=key,
            question=question,
            model=model,
            history=history,
            allow_data_collection=allow_data_collection,
            structured_output=structured_output,
        )
        progress(1, 1)
        return expected

    class ImmediateThread:
        def __init__(self, target, **kwargs):
            self.target = target

        def start(self):
            self.target()

    monkeypatch.setattr(analysis_module, "answer_question", fake_answer)
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)
    api = WebApi.__new__(WebApi)
    api.settings = Settings()
    api.session = None
    api._events = queue.Queue()
    api._transcribe_state_lock = threading.Lock()
    api._transcribing = False
    api._analyzing = False
    api._asking_question = False
    api._question_state = "idle"
    api._question_error = ""
    api._question_history = [{"question": "Раньше?", "answer": {"answer": "Да"}}]
    api._last_segments = [Segment(5, 7, "В пятницу", speaker="them")]
    api._openrouter_key = "sk-or-key"

    result = api.ask_transcript("Когда релиз?")
    events = api.poll()

    assert result == {"ok": True}
    assert seen["question"] == "Когда релиз?"
    assert len(seen["history"]) == 1
    assert seen["allow_data_collection"] is False
    assert seen["structured_output"] is True
    assert api._question_state == "ready"
    assert api._question_history[-1] == {
        "question": "Когда релиз?",
        "answer": expected,
    }
    assert any(e["kind"] == "question_progress" for e in events)
    assert any(e["kind"] == "question_done" for e in events)


def test_ask_transcript_validates_question_and_key():
    from settings import Settings
    from transcribe.types import Segment

    api = WebApi.__new__(WebApi)
    api.settings = Settings()
    api.session = None
    api._last_segments = [Segment(0, 1, "Текст")]
    api._openrouter_key = ""

    assert api.ask_transcript("Что?")["error"] == {
        "key": "error.noOpenrouterKey",
        "params": {},
    }
    api._openrouter_key = "key"
    assert api.ask_transcript("  ")["error"] == {
        "key": "error.emptyQuestion",
        "params": {},
    }


def test_clear_questions_resets_history_and_emits_event():
    api = WebApi.__new__(WebApi)
    api._events = queue.Queue()
    api._question_state = "ready"
    api._question_error = "old"
    api._question_history = [{"question": "Q", "answer": {"answer": "A"}}]

    api._clear_questions()

    assert api._question_history == []
    assert api._question_state == "idle"
    assert api._question_error == ""
    assert any(e["kind"] == "question_reset" for e in api.poll())


def test_analysis_estimate_uses_free_router_without_catalogue_request(monkeypatch):
    from settings import Settings
    from transcribe.types import Segment

    api = WebApi.__new__(WebApi)
    api.settings = Settings()
    api._last_segments = [Segment(0, 10, "Текст встречи", speaker="me")]
    monkeypatch.setattr(
        api,
        "list_openrouter_models",
        lambda: pytest.fail("free router price is already known"),
    )

    result = api.get_analysis_estimate()

    assert result["ok"] is True
    assert result["estimate"]["model"] == "openrouter/free"
    assert result["estimate"]["cost_usd"]["free"] is True


def test_list_openrouter_models_serves_fresh_cache_without_network(monkeypatch):
    from settings import Settings
    import time as time_module

    api = WebApi.__new__(WebApi)
    api._openrouter_models_cache = [{"id": "cached/model", "name": "Cached"}]
    api._openrouter_models_cache_at = time_module.monotonic()
    api._openrouter_models_cache_ttl = 300.0
    api._openrouter_key = ""
    api.settings = Settings()
    monkeypatch.setattr(
        "analysis.list_models",
        lambda: pytest.fail("fresh cache must not hit the network"),
    )

    result = api.list_openrouter_models()

    cached_ids = [model["id"] for model in result["models"]]
    assert "cached/model" in cached_ids
    assert result["ok"] is True


def test_list_openrouter_models_refreshes_when_cache_is_stale(monkeypatch):
    from settings import Settings
    import time as time_module

    api = WebApi.__new__(WebApi)
    api._openrouter_models_cache = [{"id": "stale/model"}]
    api._openrouter_models_cache_at = time_module.monotonic() - 600
    api._openrouter_models_cache_ttl = 300.0
    api._openrouter_key = ""
    api.settings = Settings()
    monkeypatch.setattr(
        "analysis.list_models",
        lambda: [{"id": "fresh/model", "name": "Fresh"}],
    )

    result = api.list_openrouter_models()

    cached_ids = [model["id"] for model in result["models"]]
    assert "stale/model" not in cached_ids
    assert "fresh/model" in cached_ids


def test_load_meeting_restores_workspace_and_emits_events(monkeypatch, tmp_path):
    import gui.web_api as web_api
    import output as output_module
    from transcribe.types import Segment

    segments = [Segment(0, 5, "Сохранённый текст", speaker="them")]
    analysis = {"summary": "Итоги", "decisions": []}
    meeting = {
        "stem": "meeting_saved",
        "saved_at": "2026-07-17T10:00:00+00:00",
        "segment_count": 1,
        "duration": 5.0,
        "excerpt": "Сохранённый текст",
        "has_analysis": True,
    }
    monkeypatch.setattr(web_api, "RECORDINGS_DIR", tmp_path)
    (tmp_path / "meeting_saved_me.opus").write_bytes(b"OggS")
    (tmp_path / "meeting_saved_them.opus").write_bytes(b"OggS")
    monkeypatch.setattr(
        output_module,
        "load_saved_meeting",
        lambda stem: {
            "stem": stem,
            "segments": segments,
            "analysis": analysis,
            "saved_at": meeting["saved_at"],
        },
    )
    api = WebApi.__new__(WebApi)
    api.session = None
    api._saving_recording = False
    api._transcribing = False
    api._analyzing = False
    api._asking_question = False
    api._events = queue.Queue()
    api._meeting_history = lambda: [meeting]

    result = api.load_meeting("meeting_saved")
    events = api.poll()

    assert result == {"ok": True, "meeting": meeting}
    assert api._last_segments == segments
    assert api._last_wavs == {
        "me": str(tmp_path / "meeting_saved_me.opus"),
        "them": str(tmp_path / "meeting_saved_them.opus"),
    }
    assert api._last_analysis == analysis
    assert api._last_analysis["provider"] == "openrouter"
    assert api._analysis_state == "ready"
    assert api._last_mode == "call"
    done_event = next(event for event in events if event["kind"] == "done")
    assert done_event["payload"][2] == "saved"
    assert any(
        event["kind"] == "meeting_loaded" and event["payload"] == meeting
        for event in events
    )


def test_resolve_model_name_uses_cached_catalogue_without_network(monkeypatch):
    api = WebApi.__new__(WebApi)
    api._openrouter_models_cache = [
        {"id": "cohere/north-mini-code:free", "name": "Cohere: North Mini Code (free)"},
    ]
    api._openrouter_models_cache_at = 0.0
    api._openrouter_models_cache_ttl = 300.0
    monkeypatch.setattr(
        "analysis.list_models",
        lambda: pytest.fail("resolve must use cache, not network"),
    )

    assert api._resolve_model_name("cohere/north-mini-code:free") == (
        "Cohere: North Mini Code (free)"
    )


def test_resolve_model_name_falls_back_to_id_when_cache_empty():
    api = WebApi.__new__(WebApi)
    api._openrouter_models_cache = None

    assert api._resolve_model_name("provider/model:free") == "provider/model:free"


def test_resolve_model_name_free_router_stays_locale_agnostic():
    api = WebApi.__new__(WebApi)
    api._openrouter_models_cache = None

    assert api._resolve_model_name("openrouter/free") == "openrouter/free"


def test_resolve_model_name_falls_back_to_id_for_unknown_model():
    api = WebApi.__new__(WebApi)
    api._openrouter_models_cache = [{"id": "other/model", "name": "Other"}]

    assert api._resolve_model_name("unknown/model") == "unknown/model"


# --------------------------------------------------------------------------
# UI localization: backend emits locale-agnostic {key, params} payloads and
# get_initial_state() exposes key-based mode/engine/device metadata.
# --------------------------------------------------------------------------
from config import ENGINES, MODES


def _api_with_initial_state(monkeypatch):
    from settings import Settings

    mic = SimpleNamespace(name="Microphone", hostapi="WASAPI")
    speakers = SimpleNamespace(name="Speakers", hostapi="PyAudioWPatch")
    automatic = SimpleNamespace(name="Headphones", hostapi="PyAudioWPatch")
    api = WebApi.__new__(WebApi)
    api.settings = Settings()
    api._events = queue.Queue()
    api._input_choices = [DeviceChoice("Microphone", mic)]
    api._loopback_choices = [
        DeviceChoice("Авто — Headphones", automatic, automatic=True),
        DeviceChoice("Speakers", speakers),
    ]
    api._last_wavs = {}
    api._has_transcript = False
    api._transcription_state = "idle"
    api._analysis_state = "idle"
    api._analysis_error = ""
    api._last_analysis = None
    api._question_state = "idle"
    api._question_error = ""
    api._question_history = []
    api._capture_warning = []
    api._meeting_history = lambda: []
    return api


def test_get_initial_state_exposes_keys_not_labels():
    api = _api_with_initial_state(None)

    state = api.get_initial_state()

    assert state["mode"] in {m.key for m in MODES}
    assert state["engine"] in {e.key for e in ENGINES}
    assert state["recording_audio_format"] == "opus"
    assert set(state["mode_values"]) == {m.key for m in MODES}
    assert set(state["engine_values"]) == {e.key for e in ENGINES}
    assert state["ui_language"] in {"en", "ru"}


def test_get_initial_state_device_lists_are_name_automatic_pairs():
    api = _api_with_initial_state(None)

    state = api.get_initial_state()

    assert state["mic_values"] == [{"name": "Microphone", "automatic": False}]
    assert state["loopback_values"] == [
        {"name": "Авто — Headphones", "automatic": True},
        {"name": "Speakers", "automatic": False},
    ]


def test_get_initial_state_includes_ui_language_for_both_values():
    api = WebApi.__new__(WebApi)
    api.settings = __import__("settings").Settings(ui_language="ru")
    api._input_choices = []
    api._loopback_choices = []
    api._last_wavs = {}
    api._has_transcript = False
    api._transcription_state = "idle"
    api._analysis_state = "idle"
    api._analysis_error = ""
    api._last_analysis = None
    api._question_state = "idle"
    api._question_error = ""
    api._question_history = []
    api._capture_warning = []
    api._meeting_history = lambda: []

    assert api.get_initial_state()["ui_language"] == "ru"


def test_user_facing_error_emits_key_payload_not_russian():
    import re

    cyrillic = re.compile(r"[\u0400-\u04FF]")
    api = _api_with_initial_state(None)
    api._events = queue.Queue()

    api._put("warn", _msg("warn.settingsLocked"))
    api._put("error", _msg("error.unexpected", message="boom"))

    for event in api.poll():
        payload = event["payload"]
        assert set(payload.keys()) == {"key", "params"}
        assert not cyrillic.search(payload["key"])
        assert payload["key"] == "warn.settingsLocked" or payload["key"] == "error.unexpected"


def _api_for_updates(monkeypatch):
    from settings import Settings

    api = WebApi.__new__(WebApi)
    api.settings = Settings(automatic_update_checks=False)
    api._events = queue.Queue()
    api._settings_save_lock = threading.Lock()
    api._update_state_lock = threading.Lock()
    api._update_job_lock = threading.Lock()
    api._update_job_running = False
    api._update_thread = None
    api._update_cancel = threading.Event()
    api._update_info = None
    api._update_path = None
    api._update_state = {
        "state": "idle",
        "current_version": "0.1.0-alpha.61",
        "available_version": "",
        "notes": "",
        "published_at": "",
        "release_url": "",
        "size": 0,
        "downloaded_bytes": 0,
        "total_bytes": 0,
        "error": None,
        "installing": False,
    }
    api.session = None
    api._saving_recording = False
    api._transcribing = False
    api._analyzing = False
    api._asking_question = False
    monkeypatch.setattr("gui.web_api.save", lambda _settings: None)
    return api


def test_manual_update_check_emits_available_state(monkeypatch):
    import updater as updater_module

    api = _api_for_updates(monkeypatch)
    info = updater_module.ReleaseInfo(
        version="0.1.0-alpha.61",
        parsed_version=updater_module.parse_version("0.1.0-alpha.61"),
        notes="New release",
        published_at="2026-07-22T10:00:00Z",
        html_url="https://github.com/example/release",
        download_url="https://github.com/example/setup.exe",
        checksum_url="",
        size=4,
        sha256="0" * 64,
    )
    monkeypatch.setattr(updater_module, "updates_supported", lambda: True)
    monkeypatch.setattr(updater_module, "fetch_latest_release", lambda _version: info)
    monkeypatch.setattr(updater_module, "verify_download", lambda *_args: False)

    assert api.check_for_updates() == {"ok": True}
    api._update_thread.join(timeout=2)

    state = api._update_snapshot()
    assert state["state"] == "available"
    assert state["available_version"] == "0.1.0-alpha.61"
    assert api.settings.last_update_check_at > 0
    assert any(event["kind"] == "update" for event in api.poll())


def test_automatic_update_setting_is_persisted_and_emitted(monkeypatch):
    api = _api_for_updates(monkeypatch)

    result = api.set_automatic_update_checks(True)

    assert result == {"ok": True, "enabled": True}
    assert api.settings.automatic_update_checks is True
    assert api.poll()[-1] == {
        "kind": "settings",
        "payload": {"automatic_update_checks": True},
    }


def test_update_install_is_blocked_during_processing(monkeypatch, tmp_path):
    import updater as updater_module

    api = _api_for_updates(monkeypatch)
    payload = b"safe"
    path = tmp_path / "setup.exe"
    path.write_bytes(payload)
    api._update_info = updater_module.ReleaseInfo(
        version="0.1.0-alpha.61",
        parsed_version=updater_module.parse_version("0.1.0-alpha.61"),
        notes="",
        published_at="",
        html_url="https://github.com/example/release",
        download_url="https://github.com/example/setup.exe",
        checksum_url="",
        size=len(payload),
        sha256=__import__("hashlib").sha256(payload).hexdigest(),
    )
    api._update_path = path
    api._transcribing = True

    result = api.install_update()

    assert result["ok"] is False
    assert result["error"]["key"] == "error.updateBusy"


def test_pause_recording_emits_paused_state():
    import audio.capture as capture_mod
    from audio.capture import SessionState

    class FakeSession:
        def __init__(self):
            self.state = SessionState.RECORDING
        def pause(self):
            self.state = SessionState.PAUSED
        def resume(self):
            self.state = SessionState.RECORDING

    api = WebApi.__new__(WebApi)
    api._events = queue.Queue()
    api._saving_recording = False
    api.session = FakeSession()

    api.pause_recording()

    states = [e["payload"] for e in api.poll() if e["kind"] == "state"]
    assert states == ["paused"], f"expected single 'paused' state, got {states}"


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


def _whisper_dir(tmp_path, size, payload=b"x" * 10):
    repo = tmp_path / f"models--Systran--faster-whisper-{size}"
    snap = repo / "snapshots" / "rev1"
    snap.mkdir(parents=True)
    (snap / "model.bin").write_bytes(payload)
    (snap / "config.json").write_bytes(b"{}")
    (snap / "tokenizer.json").write_bytes(b"{}")
    (snap / "vocabulary.json").write_bytes(b"{}")
    refs = repo / "refs"
    refs.mkdir()
    (refs / "main").write_text("rev1", encoding="utf-8")
    return repo


def test_get_models_state_reports_catalog_and_active(monkeypatch, tmp_path):
    api = _models_api(monkeypatch, tmp_path)
    _whisper_dir(tmp_path, "medium")

    state = api.get_models_state()

    by_id = {m["id"]: m for m in state["models"]}
    assert by_id["whisper-medium"]["downloaded"] is True
    assert by_id["whisper-small"]["downloaded"] is False
    assert state["active_whisper"] == "medium"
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


def test_downloaded_active_whisper_model_is_prewarmed(monkeypatch, tmp_path):
    import gui.web_api as web_api

    api = _models_api(monkeypatch, tmp_path)
    api.settings.engine = "local"
    api.settings.whisper_model = "medium"
    warmed = threading.Event()

    def fake_download(model_id, token="", cache=None, progress=None, cancel=None):
        _whisper_dir(tmp_path, "medium")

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
    state = api.get_models_state()
    assert state["download"]["state"] == "error"
    assert state["download"]["error"]["key"] == "error.modelNetwork"

    api.cancel_model_download()
    assert api.get_models_state()["download"] is None


def test_delete_model_removes_dir_and_emits_state(monkeypatch, tmp_path):
    import model_manager

    api = _models_api(monkeypatch, tmp_path)
    target = _whisper_dir(tmp_path, "small", b"x" * 10)
    expected_freed = model_manager.dir_bytes(target)
    monkeypatch.setattr("transcribe.engine_pool.clear_engine_cache", lambda: None)

    result = api.delete_model("whisper-small")

    assert result["ok"] is True
    assert result["freed_bytes"] == expected_freed
    assert any(e["kind"] == "models_state" for e in api.poll())


def test_delete_active_model_is_refused(monkeypatch, tmp_path):
    api = _models_api(monkeypatch, tmp_path)
    _whisper_dir(tmp_path, "medium")

    result = api.delete_model("whisper-medium")

    assert result["ok"] is False
    assert result["error"]["key"] == "error.modelDeleteActive"


def test_delete_is_blocked_while_busy(monkeypatch, tmp_path):
    api = _models_api(monkeypatch, tmp_path)
    api._transcribing = True
    _whisper_dir(tmp_path, "small")

    result = api.delete_model("whisper-small")

    assert result["ok"] is False
    assert result["error"]["key"] == "error.modelsBusy"


def test_delete_is_blocked_while_model_is_prewarming(monkeypatch, tmp_path):
    api = _models_api(monkeypatch, tmp_path)
    api._prewarm_thread = object()
    _whisper_dir(tmp_path, "small")

    result = api.delete_model("whisper-small")

    assert result["ok"] is False
    assert result["error"]["key"] == "error.modelsBusy"


def test_clear_all_models_removes_active_too(monkeypatch, tmp_path):
    import model_manager

    api = _models_api(monkeypatch, tmp_path)
    small = _whisper_dir(tmp_path, "small", b"a" * 10)
    medium = _whisper_dir(tmp_path, "medium", b"b" * 20)
    expected_freed = model_manager.dir_bytes(small) + model_manager.dir_bytes(medium)
    monkeypatch.setattr("transcribe.engine_pool.clear_engine_cache", lambda: None)

    result = api.clear_all_models()

    assert result["ok"] is True
    assert result["freed_bytes"] == expected_freed
    assert not small.exists()
    assert not medium.exists()


def test_activate_model_switches_whisper_size(monkeypatch, tmp_path):
    api = _models_api(monkeypatch, tmp_path)
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)

    result = api.activate_model("whisper-large-v3")

    assert result == {"ok": True, "model": "large-v3"}
    assert api.settings.whisper_model == "large-v3"


def test_activate_model_is_blocked_while_busy(monkeypatch, tmp_path):
    api = _models_api(monkeypatch, tmp_path)
    api._transcribing = True

    result = api.activate_model("whisper-large-v3")

    assert result["ok"] is False
    assert result["error"]["key"] == "error.modelsBusy"
    assert api.settings.whisper_model == "medium"


def test_set_model_emits_models_state_with_active_whisper(monkeypatch, tmp_path):
    api = _models_api(monkeypatch, tmp_path)
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    api.settings.engine = "local"

    api.set_model("large-v3")

    states = [e["payload"] for e in api.poll() if e["kind"] == "models_state"]
    assert states, "set_model must push a models_state event"
    assert states[-1]["active_whisper"] == "large-v3"


def test_activate_model_emits_models_state_so_cards_refresh(monkeypatch, tmp_path):
    api = _models_api(monkeypatch, tmp_path)
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)

    api.activate_model("whisper-large-v3")

    states = [e["payload"] for e in api.poll() if e["kind"] == "models_state"]
    assert states and states[-1]["active_whisper"] == "large-v3"


def test_start_recording_refuses_when_local_model_not_downloaded(monkeypatch, tmp_path):
    """start_recording MUST refuse with error.localModelNotDownloaded when
    the active local engine's Whisper size isn't on disk. No silent
    auto-download during recording; the frontend handles explicit consent."""
    import gui.web_api as web_api
    from settings import Settings

    monkeypatch.setattr(web_api, "MODELS_CACHE", tmp_path)
    api = WebApi.__new__(WebApi)
    api.settings = Settings(mode="call", engine="local", whisper_model="small")
    api._events = queue.Queue()
    api._saving_recording = False
    api._transcribing = False
    api._analyzing = False
    api._asking_question = False
    api.session = None
    api._prewarm_thread = None

    # Whisper NOT on disk — no _whisper_dir call.

    result = api.start_recording()
    assert result["ok"] is False
    assert result["error"]["key"] == "error.localModelNotDownloaded"
    assert result["error"]["params"]["name"] == "Whisper small"
    # No "recording" state was published (the gate stopped before audio capture).
    assert all(
        e["kind"] != "state" or e["payload"] != "recording"
        for e in api.poll()
    )


def test_start_recording_refuses_room_mode_without_pyannote(monkeypatch, tmp_path):
    api = _models_api(monkeypatch, tmp_path)
    api.settings.engine = "groq"
    api.settings.mode = "room"

    result = api.start_recording()

    assert result["ok"] is False
    assert result["error"]["key"] == "error.localModelNotDownloaded"
    assert result["error"]["params"]["name"] == "pyannote 3.1"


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
    # Drain the worker thread.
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


def test_stop_live_worker_returns_quickly_when_worker_wedged():
    """A wedged live worker (stuck inside whisperx.load_model) must not
    pin the JS bridge for 60 s. _stop_live_worker gives ~2 s and lets the
    daemon finish in the background. The shared engine operation lock keeps
    that live call serialized against final transcription."""
    api = WebApi.__new__(WebApi)
    api._events = queue.Queue()

    release = threading.Event()

    class _WedgedThread:
        def is_alive(self):
            return not release.is_set()

        def join(self, timeout=None):
            release.wait(timeout=timeout)

    api._live_thread = _WedgedThread()
    api._live_stop_event = threading.Event()

    start = time.monotonic()
    api._stop_live_worker()
    elapsed = time.monotonic() - start

    assert elapsed < 5.0, (
        f"_stop_live_worker blocked for {elapsed:.1f}s, expected ~2s + slack"
    )
    assert api._live_stop_event.is_set()
    release.set()


def test_set_model_prewarms_local_engine_in_background(monkeypatch, tmp_path):
    import gui.web_api as web_api

    monkeypatch.setattr(web_api, "MODELS_CACHE", tmp_path)
    api = _models_api(monkeypatch, tmp_path)
    api.settings.engine = "local"
    api.settings.whisper_model = "medium"
    api._prewarm_thread = None
    monkeypatch.setattr(web_api, "save", lambda s: None)

    _whisper_dir(tmp_path, "small")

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

    # NOT on disk — no _whisper_dir call.

    api.set_model("small")
    assert api._prewarm_thread is None


def test_prewarm_does_not_restart_while_already_running(monkeypatch, tmp_path):
    import gui.web_api as web_api

    monkeypatch.setattr(web_api, "MODELS_CACHE", tmp_path)
    api = _models_api(monkeypatch, tmp_path)
    api.settings.engine = "local"
    api._prewarm_thread = None
    monkeypatch.setattr(web_api, "save", lambda s: None)

    _whisper_dir(tmp_path, "small")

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

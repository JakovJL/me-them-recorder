"""Onboarding without a wizard: the record preflight and what the disc offers.

Start and the record disc ask the same preflight (``_recording_preflight``);
``get_record_readiness`` turns a refusal into the one install the readiness
row under the disc offers. A brand-new install starts on the engine that
suits its language, and the tray explains itself once.
"""
from __future__ import annotations

import json
import queue
from pathlib import Path

import pytest

import settings as settings_mod
from gui.web_api import WebApi
from settings import Settings


@pytest.fixture
def api(monkeypatch):
    api = WebApi.__new__(WebApi)
    api.settings = Settings(mode="call", engine="nemotron", ui_language="ru")
    api._events = queue.Queue()
    api._groq_key = ""
    api._hf_key = ""
    api.session = None
    monkeypatch.setattr(api, "_room_blocked_by_device", lambda: False)
    return api


def _plan(components, supported=True):
    return {
        "supported": supported,
        "ready": not components,
        "engine": "nemotron",
        "mode": "call",
        "components": components,
        "download_bytes": sum(c["download_bytes"] for c in components),
        "disk_bytes": sum(c["disk_bytes"] for c in components),
        "job": {"state": "idle"},
    }


LIVE = [
    {"id": "live-runtime", "name_key": "localSetup.componentLiveRuntime",
     "download_bytes": 81_000_000, "disk_bytes": 81_000_000},
    {"id": "nemotron-q4", "name_key": "localSetup.componentNemotron",
     "download_bytes": 495_831_520, "disk_bytes": 495_831_520},
]


# ------------------------------------------------------------ preflight


def test_groq_without_a_key_refuses_before_capture(api, monkeypatch):
    api.settings.engine = "groq"
    monkeypatch.setattr(api, "get_local_setup_plan", lambda *a, **k: _plan([]))
    reason, response = api._recording_preflight()
    assert reason == "key"
    assert response["needs_key"] == "groq"
    assert response["error"]["key"] == "error.groqKeyMissing"
    # Start gives the same answer and never opens a device.
    assert api._start_recording()["needs_key"] == "groq"
    assert api.session is None


def test_room_on_a_processor_is_blocked_before_any_download_is_offered(api, monkeypatch):
    api.settings.mode = "room"
    monkeypatch.setattr(api, "_room_blocked_by_device", lambda: True)
    asked = []
    monkeypatch.setattr(api, "get_local_setup_plan", lambda *a, **k: asked.append(a) or _plan(LIVE))
    reason, response = api._recording_preflight()
    assert reason == "blocked"
    assert response["error"]["key"] == "error.roomNeedsGpu"
    assert asked == [], "no install is priced for a mode this machine cannot record"


def test_preflight_passes_when_everything_is_installed(api, monkeypatch):
    api.settings.live_transcription = False
    monkeypatch.setattr(api, "get_local_setup_plan", lambda *a, **k: _plan([]))
    monkeypatch.setattr(api, "_check_required_models_ready", lambda *a, **k: None)
    assert api._recording_preflight(validate=False) is None
    assert api.get_record_readiness()["ready"] is True


def test_the_readiness_probe_never_hashes_the_live_model(api, monkeypatch):
    api.settings.live_transcription = True
    api.settings.live_transcription_method = "streaming"
    seen = {}
    monkeypatch.setattr(api, "get_local_setup_plan", lambda *a, **k: _plan([]))

    def models_ready(*args, **kwargs):
        seen["models"] = kwargs
        return None

    def live_setup(*args, **kwargs):
        seen["live"] = kwargs
        return {"ready": True}

    monkeypatch.setattr(api, "_check_required_models_ready", models_ready)
    monkeypatch.setattr(api, "_live_setup_snapshot", live_setup)
    assert api._recording_preflight(validate=False) is None
    assert seen == {"models": {"validate_live": False}, "live": {"validate": False}}


# ------------------------------------------------------------ readiness


def test_a_blank_install_is_offered_the_recommended_path_with_sizes(api, monkeypatch):
    monkeypatch.setattr(api, "_blank_local_slate", lambda: True)
    plans = []

    def plan(engine=None, mode=None, whisper=None):
        plans.append((engine, mode, whisper))
        return _plan(LIVE)

    monkeypatch.setattr(api, "get_local_setup_plan", plan)
    result = api.get_record_readiness()
    assert result["ready"] is False
    assert result["reason"] == "setup"
    assert result["blank_slate"] is True
    target = result["target"]
    assert target["engine"] == "nemotron"
    assert target["install"] == "setup"
    assert target["download_bytes"] == 576_831_520
    assert [c["id"] for c in target["components"]] == ["live-runtime", "nemotron-q4"]
    assert plans[-1] == ("nemotron", "call", None)


def test_a_language_nemotron_does_not_know_is_offered_whisper_small(api, monkeypatch):
    api.settings.engine = "local"
    api.settings.ui_language = "ko"
    monkeypatch.setattr(api, "_blank_local_slate", lambda: True)
    plans = []
    monkeypatch.setattr(
        api, "get_local_setup_plan",
        lambda engine=None, mode=None, whisper=None: plans.append((engine, whisper)) or _plan(LIVE),
    )
    target = api.get_record_readiness()["target"]
    assert (target["engine"], target["model"]) == ("local", "small")
    assert plans[-1] == ("local", "small")


def test_a_user_with_their_own_choice_is_offered_to_finish_it(api, monkeypatch):
    api.settings.engine = "local"
    api.settings.whisper_model = "large-v3-turbo"
    monkeypatch.setattr(api, "_blank_local_slate", lambda: False)
    plans = []
    monkeypatch.setattr(
        api, "get_local_setup_plan",
        lambda engine=None, mode=None, whisper=None: plans.append((engine, whisper)) or _plan(LIVE),
    )
    target = api.get_record_readiness()["target"]
    assert (target["engine"], target["model"]) == ("local", "large-v3-turbo")


def test_groq_without_a_key_keeps_a_local_fallback(api, monkeypatch):
    api.settings.engine = "groq"
    monkeypatch.setattr(api, "_blank_local_slate", lambda: False)
    monkeypatch.setattr(api, "get_local_setup_plan", lambda *a, **k: _plan(LIVE))
    result = api.get_record_readiness()
    assert result["reason"] == "key"
    assert result["target"]["engine"] == "nemotron"


def test_blocked_room_offers_no_download(api, monkeypatch):
    api.settings.mode = "room"
    monkeypatch.setattr(api, "_room_blocked_by_device", lambda: True)
    result = api.get_record_readiness()
    assert result["reason"] == "blocked"
    assert result["blocked"] == "room_gpu"
    assert result["target"] is None


def test_a_source_run_offers_the_bare_whisper_model(api, monkeypatch):
    class Info:
        id = "whisper-small"
        name = "Whisper small"
        approx_bytes = 483_000_000

    api.settings.engine = "local"
    api.settings.ui_language = "ko"
    monkeypatch.setattr(api, "_blank_local_slate", lambda: True)
    monkeypatch.setattr(api, "get_local_setup_plan", lambda *a, **k: _plan([], supported=False))
    monkeypatch.setattr(api, "_check_required_models_ready", lambda *a, **k: {"key": "error.localModelNotDownloaded"})
    monkeypatch.setattr("gui.webapi.models.runtime_manager.use_external_runtime", lambda: False)
    monkeypatch.setattr("gui.webapi.models.model_manager.find_model", lambda model_id: Info())
    monkeypatch.setattr("gui.webapi.models.model_manager.is_whisper_downloaded", lambda *a, **k: False)
    result = api.get_record_readiness()
    assert result["reason"] == "model"
    assert result["target"]["install"] == "model"
    assert result["target"]["download_bytes"] == 483_000_000


# ------------------------------------------------------------ keys


def test_saving_a_key_is_allowed_during_a_recording(api, monkeypatch, tmp_path):
    import credentials

    monkeypatch.setattr(credentials, "ENV_FILE", tmp_path / ".env")
    for name in ("verify_groq", "verify_hf", "verify_openrouter", "verify_cerebras"):
        monkeypatch.setattr(credentials, name, lambda *args, **kwargs: {"ok": True})
    asked = []

    def locked(**kwargs):
        asked.append(kwargs)
        return False

    monkeypatch.setattr(api, "_configuration_locked", locked)
    assert api.save_credentials("gsk_x", "")["ok"] is True
    assert asked == [{"ignore_capture": True}]
    events = [event for event in api.poll() if event["kind"] == "key_presence"]
    assert events[-1]["payload"]["groq"] is True


# ------------------------------------------------------------ fresh install


def test_fresh_install_starts_on_the_engine_that_suits_its_language():
    russian = settings_mod.fresh_install_settings("ru")
    assert (russian.engine, russian.local_engine) == ("nemotron", "nemotron")
    assert russian.live_transcription is True
    assert russian.live_transcription_method == "streaming"
    korean = settings_mod.fresh_install_settings("ko")
    assert (korean.engine, korean.whisper_model) == ("local", "small")
    unknown = settings_mod.fresh_install_settings("xx")
    assert unknown.ui_language == "en" and unknown.engine == "nemotron"
    assert russian.validate() == []
    assert korean.validate() == []


def test_the_first_engine_languages_follow_the_live_catalogue():
    import live_model_manager

    entry = next(
        model for model in live_model_manager.LIVE_MODEL_CATALOG
        if model.family.startswith("nemotron")
    )
    catalogue = {code for code in entry.languages if code != "auto"}
    assert set(settings_mod.NEMOTRON_FIRST_LANGUAGES) == catalogue


def test_a_missing_settings_file_seeds_the_first_engine(monkeypatch, tmp_path):
    monkeypatch.setattr(settings_mod, "detect_os_ui_language", lambda: "de")
    loaded = settings_mod.load(tmp_path / "settings.json")
    assert loaded.ui_language == "de"
    assert loaded.engine == "nemotron"


@pytest.mark.parametrize(
    ("stored", "expected"),
    [
        ({"launch_count": 12}, True),
        ({"launch_count": 1}, False),
        ({"launch_count": 12, "tray_hide_hint_seen": False}, False),
    ],
)
def test_upgrading_users_never_get_the_tray_notice(tmp_path, stored, expected):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps(stored), encoding="utf-8")
    assert settings_mod.load(path).tray_hide_hint_seen is expected


# ------------------------------------------------------------ tray


class _Window:
    def __init__(self):
        self.hidden = 0

    def hide(self):
        self.hidden += 1

    def show(self):
        pass

    def restore(self):
        pass


def _tray(api, tmp_path):
    from gui.tray import TrayController

    tray = TrayController(api, "Me/Them Recorder", tmp_path / "logo.ico")
    tray.bind_window(_Window())

    class Icon:
        HAS_NOTIFICATION = True

        def __init__(self):
            self.notes = []

        def notify(self, message, title):
            self.notes.append((title, message))

        def update_menu(self):
            pass

    tray._icon = Icon()
    return tray


def test_x_hides_to_the_tray_and_says_so_once(tmp_path):
    class Api:
        def __init__(self):
            self.hidden = 0
            self.shown = 0

        def _on_hidden_to_tray(self):
            self.hidden += 1

        def _on_window_shown(self):
            self.shown += 1

    api = Api()
    tray = _tray(api, tmp_path)
    assert tray.on_window_closing() is False
    tray.hide_to_tray()
    assert api.hidden == 2
    tray._show_from_tray()
    assert api.shown == 1

    tray.set_hide_hint("Me/Them keeps running", "x" * 400)
    assert tray.show_hide_hint() is True
    title, message = tray._icon.notes[-1]
    assert title == "Me/Them keeps running"
    assert len(message) == 255


def test_ghost_hides_are_not_hides_to_the_tray(tmp_path):
    class Api:
        hidden = 0

        def _ghost_hide(self):
            return True

        def _on_hidden_to_tray(self):
            Api.hidden += 1

    tray = _tray(Api(), tmp_path)
    tray.hide_to_tray()
    assert Api.hidden == 0


def test_a_notice_without_text_is_not_shown(tmp_path):
    tray = _tray(object(), tmp_path)
    assert tray.show_hide_hint() is False
    assert tray._icon.notes == []


def test_launch_count_still_counts_launches():
    # The settings writer refuses to let a brand-new snapshot overwrite a
    # lived-in settings.json; it reads launch_count, so it must keep counting.
    source = (Path(__file__).resolve().parents[1] / "gui" / "web_api.py").read_text(encoding="utf-8")
    assert "self.settings.launch_count = int(self.settings.launch_count or 0) + 1" in source

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

import settings as settings_mod
from gui.web_api import DeviceChoice, WebApi, _label_for
from settings import Settings, load, save


def test_old_prefixed_groq_model_is_migrated(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps({"groq_model": "groq/whisper-large-v3-turbo"}),
        encoding="utf-8",
    )
    settings = load(path)
    assert settings.groq_model == "whisper-large-v3-turbo"
    assert settings.validate() == []


def test_window_fullscreen_round_trips_and_normalizes(tmp_path):
    path = tmp_path / "settings.json"
    save(Settings(window_fullscreen=True), path)
    assert load(path).window_fullscreen is True

    path.write_text(json.dumps({"window_fullscreen": "yes"}), encoding="utf-8")
    assert load(path).window_fullscreen is False


def test_window_fullscreen_validate_rejects_junk():
    problems = Settings(window_fullscreen="yes").validate()
    assert any("window_fullscreen" in problem for problem in problems)


def test_save_round_trips_all_user_preferences(tmp_path):
    path = tmp_path / "settings.json"
    expected = Settings(
        mode="room",
        engine="groq",
        whisper_model="small",
        groq_model="whisper-large-v3",
        openrouter_model="example/model:free",
        openrouter_allow_data_collection=True,
        analysis_provider="custom",
        custom_api_profiles=[{
            "id": "LOCAL",
            "name": "Local server",
            "base_url": "http://localhost:1234/v1",
            "model": "local-model",
            "key_env": "CUSTOM_API_KEY_LOCAL",
        }],
        custom_api_active_id="LOCAL",
        custom_api_base_url="http://localhost:1234/v1",
        custom_api_model="local-model",
        language="ru",
        input_device={"name": "Microphone", "hostapi": "WASAPI"},
        loopback_device={"name": "Speakers", "hostapi": "PyAudioWPatch"},
        loopback_auto=False,
        recording_audio_format="flac",
        delete_wav_after=True,
        theme="light",
        theme_style="indigo",
    )

    save(expected, path)

    assert load(path) == expected


def test_glossary_accepts_structured_entries(tmp_path):
    path = tmp_path / "settings.json"
    expected = Settings(glossary=[
        "Acme Corp",
        {"term": "митап", "variants": ["митинг"]},
    ])
    assert expected.validate() == []

    save(expected, path)

    assert load(path).glossary == expected.glossary


def test_glossary_load_drops_malformed_entries(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps({"glossary": ["OK", 7, {"term": ""}, {"variants": ["x"]}, None]}),
        encoding="utf-8",
    )

    assert load(path).glossary == ["OK"]


def test_glossary_validate_flags_bad_entries():
    assert Settings(glossary=[42]).validate()
    assert Settings(glossary=[{"term": ""}]).validate()
    assert Settings(glossary=[{"term": "x", "variants": [42]}]).validate()
    assert Settings(glossary=[{"term": "x", "variants": "nope"}]).validate()


def test_save_propagates_file_errors_after_cleanup(tmp_path):
    path = tmp_path / "missing" / "settings.json"

    with pytest.raises(OSError):
        save(Settings(theme="light"), path)

    assert not path.with_suffix(".json.tmp").exists()


def test_old_settings_enable_loopback_auto_by_default(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps({
            "loopback_device": {"name": "Old speakers", "hostapi": "PyAudioWPatch"},
        }),
        encoding="utf-8",
    )

    settings = load(path)

    assert settings.loopback_auto is True
    assert settings.loopback_device["name"] == "Old speakers"


def test_old_settings_get_free_openrouter_default(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"language": "ru"}), encoding="utf-8")

    settings = load(path)

    assert settings.openrouter_model == "openrouter/free"
    assert settings.openrouter_allow_data_collection is False
    assert settings.analysis_provider == "openrouter"
    assert settings.custom_api_base_url == ""
    assert settings.custom_api_model == ""
    assert settings.theme == "dark"
    assert settings.theme_style == "studio"
    assert settings.validate() == []


def test_openrouter_model_id_accepts_free_and_paid_models():
    assert Settings(openrouter_model="openai/gpt-4.1").validate() == []
    assert Settings(openrouter_model="example/model:free").validate() == []
    assert Settings(openrouter_model="broken-id").validate()
    assert Settings(openrouter_model="openai/bad model").validate()
    assert Settings(openrouter_model="/model").validate()
    assert Settings(openrouter_model="provider/").validate()
    assert Settings(openrouter_model="provider/nested/model").validate()
    assert Settings(theme="light").validate() == []
    assert Settings(theme="sepia").validate()
    assert Settings(theme_style="indigo").validate() == []
    assert Settings(theme_style="sepia").validate()


def test_recording_audio_format_defaults_and_validation(tmp_path):
    assert load(tmp_path / "missing.json").recording_audio_format == "opus"
    assert Settings(recording_audio_format="flac").validate() == []
    assert Settings(recording_audio_format="wav").validate() == []
    assert Settings(recording_audio_format="mp3").validate()


def test_invalid_saved_audio_format_falls_back_to_opus(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps({"recording_audio_format": "mp3"}), encoding="utf-8",
    )

    assert load(path).recording_audio_format == "opus"


def test_valid_custom_api_settings_are_loaded(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({
        "analysis_provider": "custom",
        "custom_api_base_url": "http://localhost:1234/v1/",
        "custom_api_model": "local-model",
    }), encoding="utf-8")

    settings = load(path)

    assert settings.analysis_provider == "custom"
    assert settings.custom_api_base_url == "http://localhost:1234/v1"
    assert settings.custom_api_model == "local-model"
    assert settings.validate() == []


def test_legacy_single_custom_slot_migrates_into_a_named_profile(tmp_path):
    """A pre-profile file keeps working with no reconfiguration.

    The single base URL/model pair becomes profile #1 (named "Custom"), and
    the migrated entry keeps pointing at the legacy CUSTOM_API_KEY variable so
    the key the user already saved stays in use.
    """
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({
        "analysis_provider": "custom",
        "custom_api_base_url": "http://localhost:1234/v1/",
        "custom_api_model": "local-model",
    }), encoding="utf-8")

    settings = load(path)

    assert settings.custom_api_profiles == [{
        "id": "CUSTOM",
        "name": "Custom",
        "base_url": "http://localhost:1234/v1",
        "model": "local-model",
        "key_env": "CUSTOM_API_KEY",
    }]
    assert settings.custom_api_active_id == "CUSTOM"
    assert settings.validate() == []


def test_custom_profile_migration_keeps_an_empty_model(tmp_path):
    """"Save now, pick a model later" survives the migration too."""
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({
        "custom_api_base_url": "http://localhost:1234/v1",
        "custom_api_model": "",
    }), encoding="utf-8")

    settings = load(path)

    assert settings.custom_api_profiles[0]["base_url"] == "http://localhost:1234/v1"
    assert settings.custom_api_profiles[0]["model"] == ""
    assert settings.custom_api_active_id == "CUSTOM"
    assert settings.analysis_provider == "openrouter"


def test_no_legacy_custom_values_means_no_profile(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"theme": "light"}), encoding="utf-8")

    settings = load(path)

    assert settings.custom_api_profiles == []
    assert settings.custom_api_active_id == ""


def test_stored_profiles_win_over_the_legacy_pair(tmp_path):
    """After the migration the list is authoritative, not the old slot."""
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({
        "analysis_provider": "custom",
        "custom_api_base_url": "http://stale.example/v1",
        "custom_api_model": "stale-model",
        "custom_api_profiles": [
            {
                "id": "local",
                "name": "  Local  server ",
                "base_url": "http://127.0.0.1:11434/v1/",
                "model": " qwen3:8b ",
            },
        ],
        "custom_api_active_id": "LOCAL",
    }), encoding="utf-8")

    settings = load(path)

    assert settings.custom_api_profiles == [{
        "id": "LOCAL",
        "name": "Local server",
        "base_url": "http://127.0.0.1:11434/v1",
        "model": "qwen3:8b",
        "key_env": "CUSTOM_API_KEY_LOCAL",
    }]
    assert settings.custom_api_base_url == "http://127.0.0.1:11434/v1"
    assert settings.custom_api_model == "qwen3:8b"
    assert settings.analysis_provider == "custom"
    assert settings.validate() == []


def test_broken_stored_profiles_are_dropped_or_repaired(tmp_path):
    """A hand-edited list degrades entry by entry, never as a whole."""
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({
        "custom_api_profiles": [
            {"id": "bad id", "name": "Nope", "base_url": "http://x/v1", "model": "m"},
            {"id": "GOOD", "name": "", "base_url": "not a url", "model": "m"},
            {"id": "GOOD", "name": "Duplicate", "base_url": "", "model": ""},
            "junk",
            {"id": "OTHER", "name": "Other", "base_url": "http://y/v1", "model": "",
             "key_env": "BAD NAME"},
        ],
    }), encoding="utf-8")

    settings = load(path)

    assert settings.custom_api_profiles == [
        # The malformed URL loads empty so the entry stays repairable.
        {"id": "GOOD", "name": "GOOD", "base_url": "", "model": "m",
         "key_env": "CUSTOM_API_KEY_GOOD"},
        {"id": "OTHER", "name": "Other", "base_url": "http://y/v1", "model": "",
         "key_env": "CUSTOM_API_KEY_OTHER"},
    ]
    assert settings.validate() == []


def test_active_custom_id_falls_back_to_the_first_profile(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({
        "custom_api_profiles": [
            {"id": "A", "name": "A", "base_url": "http://a/v1", "model": "m"},
            {"id": "B", "name": "B", "base_url": "http://b/v1", "model": "m"},
        ],
        "custom_api_active_id": "missing",
    }), encoding="utf-8")

    settings = load(path)

    assert settings.custom_api_active_id == "A"
    assert settings.custom_api_base_url == "http://a/v1"


def test_custom_profile_ids_are_env_safe_and_unique():
    assert settings_mod.derive_custom_profile_id("Local server") == "LOCAL_SERVER"
    assert settings_mod.derive_custom_profile_id("Local server", ["LOCAL_SERVER"]) == "LOCAL_SERVER_2"
    # A Cyrillic name keeps no ASCII id: the fallback still yields a legal one.
    assert settings_mod.derive_custom_profile_id("Мой сервер") == "CUSTOM"
    assert settings_mod.custom_profile_key_env("LOCAL_SERVER") == "CUSTOM_API_KEY_LOCAL_SERVER"
    assert settings_mod.normalize_custom_profiles("junk") == []
    assert len(settings_mod.normalize_custom_profiles([
        {"id": f"P{index}", "name": "P", "base_url": "", "model": ""}
        for index in range(settings_mod.MAX_CUSTOM_PROFILES + 5)
    ])) == settings_mod.MAX_CUSTOM_PROFILES


def test_custom_profile_validation_flags_broken_shape():
    assert Settings(custom_api_profiles=[{"id": "lower"}]).validate()
    assert Settings(custom_api_profiles=["junk"]).validate()
    assert Settings(custom_api_profiles="nope").validate()
    assert Settings(custom_api_active_id=7).validate()
    assert Settings(
        custom_api_profiles=[{
            "id": "OK", "name": "OK", "base_url": "http://x/v1", "model": "m",
            "key_env": "CUSTOM_API_KEY_OK",
        }],
        custom_api_active_id="OK",
    ).validate() == []


@pytest.mark.parametrize("value", ["unknown", "", None])
def test_invalid_or_incomplete_custom_provider_migrates_to_openrouter(tmp_path, value):
    path = tmp_path / "settings.json"
    payload = {
        "analysis_provider": "custom",
        "custom_api_base_url": "http://localhost:1234/v1",
        "custom_api_model": "local-model",
    }
    if value == "unknown":
        payload["analysis_provider"] = value
    elif value == "":
        payload["custom_api_base_url"] = value
    else:
        payload["custom_api_model"] = value
    path.write_text(json.dumps(payload), encoding="utf-8")

    assert load(path).analysis_provider == "openrouter"


def test_fresh_install_detects_os_ui_language(tmp_path, monkeypatch):
    monkeypatch.setattr("settings.detect_os_ui_language", lambda: "ru")
    path = tmp_path / "settings.json"
    assert not path.exists()
    settings = load(path)
    assert settings.ui_language == "ru"
    assert settings.validate() == []


def test_fresh_install_unsupported_os_language_falls_back_to_en(tmp_path, monkeypatch):
    monkeypatch.setattr("settings.detect_os_ui_language", lambda: "cs")
    assert load(tmp_path / "settings.json").ui_language == "en"


def test_detect_os_ui_language_falls_back_when_windows_api_missing(monkeypatch):
    def boom():
        raise RuntimeError("not win32")

    monkeypatch.setattr("settings._windows_ui_language", boom)
    assert settings_mod.detect_os_ui_language() == "en"


def test_detect_os_ui_language_maps_windows_locale_name(monkeypatch):
    monkeypatch.setattr("settings._windows_ui_language", lambda: "pt_BR")
    assert settings_mod.detect_os_ui_language() == "pt"


def test_global_hotkey_defaults_and_invalid_saved_values_migrate(tmp_path):
    assert Settings().global_hotkey_start == "alt+r"
    assert Settings().global_hotkey_stop == "alt+s"
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps({"global_hotkey_start": None, "global_hotkey_stop": 123}),
        encoding="utf-8",
    )

    settings = load(path)

    assert settings.global_hotkey_start == "alt+r"
    assert settings.global_hotkey_stop == "alt+s"


def test_local_device_defaults_and_invalid_saved_value_migrates_to_auto(tmp_path):
    assert load(tmp_path / "missing.json").local_device == "auto"
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"local_device": "metal"}), encoding="utf-8")

    settings = load(path)

    assert settings.local_device == "auto"
    assert settings.validate() == []


def test_existing_install_without_key_defaults_ui_language_to_en(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"language": "ru"}), encoding="utf-8")

    settings = load(path)

    assert settings.ui_language == "en"
    assert settings.validate() == []


def test_explicit_ui_language_is_honored(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"ui_language": "en"}), encoding="utf-8")

    assert load(path).ui_language == "en"

    path.write_text(json.dumps({"ui_language": "ru"}), encoding="utf-8")
    assert load(path).ui_language == "ru"

    path.write_text(json.dumps({"ui_language": "vi"}), encoding="utf-8")
    assert load(path).ui_language == "vi"


def test_invalid_ui_language_is_flagged(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"ui_language": "xx"}), encoding="utf-8")

    settings = load(path)

    assert settings.ui_language == "xx"
    assert any("язык интерфейса" in p for p in settings.validate())


def test_room_mode_uses_display_label():
    from config import MODES
    assert _label_for(MODES, "room") == "Комната (диаризация)"


def test_device_selection_is_safe_before_enumeration():
    app = WebApi.__new__(WebApi)
    app._input_choices = []
    app._loopback_choices = []

    assert app._choice_info("mic", "—") is None
    assert app._choice_info("loopback", "—") is None


def test_auto_and_fixed_loopback_choices_preserve_user_intent(monkeypatch):
    monkeypatch.setattr("gui.web_api.save", lambda settings: None)
    automatic = SimpleNamespace(name="Headphones", hostapi="PyAudioWPatch")
    fixed = SimpleNamespace(name="Speakers", hostapi="PyAudioWPatch")
    mic = SimpleNamespace(name="Microphone", hostapi="WASAPI")
    app = WebApi.__new__(WebApi)
    app.settings = Settings(
        input_device={"name": mic.name, "hostapi": mic.hostapi},
        loopback_device={"name": fixed.name, "hostapi": fixed.hostapi},
        loopback_auto=True,
    )
    app._input_choices = [DeviceChoice("Microphone", mic)]
    app._loopback_choices = [
        DeviceChoice("Авто — Headphones", automatic, automatic=True),
        DeviceChoice("Speakers", fixed),
    ]

    assert app._current_device_label("loopback") == "Авто — Headphones"
    assert app._choice_info("loopback", app._current_device_label("loopback")) is automatic

    app.set_devices("Microphone", "Speakers")

    assert app.settings.loopback_auto is False
    assert app.settings.loopback_device == {
        "name": "Speakers",
        "hostapi": "PyAudioWPatch",
    }


def test_update_settings_default_to_daily_checks(tmp_path):
    settings = load(tmp_path / "missing.json")

    assert settings.automatic_update_checks is True
    assert settings.last_update_check_at == 0.0
    assert settings.validate() == []


def test_invalid_update_settings_migrate_to_safe_defaults(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps({
            "automatic_update_checks": "yes",
            "last_update_check_at": float("nan"),
        }),
        encoding="utf-8",
    )

    settings = load(path)

    assert settings.automatic_update_checks is True
    assert settings.last_update_check_at == 0.0


def test_ui_language_round_trips_through_save(tmp_path):
    path = tmp_path / "settings.json"
    settings = Settings(ui_language="ru")
    save(settings, path)
    assert load(path).ui_language == "ru"


def test_animations_defaults_on_and_invalid_saved_value_migrates(tmp_path):
    assert Settings().animations is True
    assert Settings(animations=False).validate() == []
    assert Settings(animations="yes").validate(), "non-bool must be flagged"

    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"animations": "yes"}), encoding="utf-8")
    assert load(path).animations is True
    assert load(path).validate() == []

    path.write_text(json.dumps({"animations": False}), encoding="utf-8")
    assert load(path).animations is False


def test_sound_notification_defaults_and_validation():
    settings = Settings()

    assert settings.sound_notifications is True
    assert settings.sound_summary is True
    assert settings.sound_transcription is True
    assert settings.sound_qa is True
    assert settings.sound_volume == 0.6
    assert settings.sound_summary_variant == 1
    assert settings.sound_transcription_variant == 1
    assert settings.sound_qa_variant == 1
    assert settings.validate() == []
    assert Settings(sound_summary_variant=3, sound_qa_variant=2).validate() == []
    assert Settings(sound_summary_variant=0).validate()
    assert Settings(sound_transcription_variant=4).validate()
    assert Settings(sound_qa_variant="2").validate()
    assert Settings(sound_qa_variant=True).validate()
    assert Settings(sound_notifications=False, sound_summary=False).validate() == []
    assert Settings(sound_notifications="yes").validate()
    assert Settings(sound_summary=1).validate()
    assert Settings(sound_transcription=None).validate()
    assert Settings(sound_qa="on").validate()
    assert Settings(sound_volume="loud").validate()
    assert Settings(sound_volume=float("nan")).validate()
    assert Settings(sound_volume=1.5).validate()
    assert Settings(sound_volume=True).validate()


def test_sound_settings_invalid_saved_values_migrate(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps({
            "sound_notifications": "yes",
            "sound_summary": 1,
            "sound_transcription": False,
            "sound_qa": None,
            "sound_volume": "loud",
        }),
        encoding="utf-8",
    )

    loaded = load(path)

    assert loaded.sound_notifications is True
    assert loaded.sound_summary is True
    assert loaded.sound_transcription is False
    assert loaded.sound_qa is True
    assert loaded.sound_volume == 0.6
    assert loaded.validate() == []


def test_sound_volume_clamps_to_the_unit_range(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"sound_volume": 4.5}), encoding="utf-8")
    assert load(path).sound_volume == 1.0

    path.write_text(json.dumps({"sound_volume": -2}), encoding="utf-8")
    assert load(path).sound_volume == 0.0


def test_sound_variants_round_trip_and_invalid_values_migrate(tmp_path):
    path = tmp_path / "settings.json"
    settings = Settings(
        sound_summary_variant=2,
        sound_transcription_variant=3,
        sound_qa_variant=1,
    )
    save(settings, path)
    loaded = load(path)
    assert (
        loaded.sound_summary_variant,
        loaded.sound_transcription_variant,
        loaded.sound_qa_variant,
    ) == (2, 3, 1)
    assert loaded.validate() == []

    path.write_text(
        json.dumps({
            "sound_summary_variant": 9,
            "sound_transcription_variant": "2",
            "sound_qa_variant": None,
        }),
        encoding="utf-8",
    )
    migrated = load(path)
    assert (
        migrated.sound_summary_variant,
        migrated.sound_transcription_variant,
        migrated.sound_qa_variant,
    ) == (1, 1, 1)
    assert migrated.validate() == []


def test_live_draft_settings_defaults_and_validation():
    settings = Settings()

    assert settings.live_transcription_method == "chunked"
    assert settings.live_streaming_model == (
        "nemotron-3.5-asr-streaming-0.6b-Q4_K_M"
    )
    assert settings.post_stop_transcription == "auto"
    assert settings.validate() == []
    assert Settings(live_transcription_method="rolling").validate()
    assert Settings(live_streaming_model="../../model.gguf").validate()
    assert Settings(post_stop_transcription="silent-cloud").validate()


def test_resolve_post_stop_action_defaults_per_live_method():
    from config import resolve_post_stop_action

    # The "auto" sentinel is the fresh-install default: streaming keeps the
    # native quick transcript (no second full pass), chunked asks.
    assert resolve_post_stop_action("auto", "streaming") == "keep_quick"
    assert resolve_post_stop_action("auto", "chunked") == "ask"
    # Explicit choices (and the auto_improve migration value) pass through.
    assert resolve_post_stop_action("ask", "streaming") == "ask"
    assert resolve_post_stop_action("auto_improve", "streaming") == "auto_improve"
    assert resolve_post_stop_action("keep_quick", "chunked") == "keep_quick"


def test_resolve_post_stop_action_nemotron_engine():
    from config import resolve_post_stop_action

    assert (
        resolve_post_stop_action("auto", "streaming", engine="nemotron")
        == "nemotron_final"
    )
    assert (
        resolve_post_stop_action("auto", "off", engine="nemotron")
        == "nemotron_final"
    )
    assert resolve_post_stop_action("auto", "streaming") == "keep_quick"
    assert (
        resolve_post_stop_action("keep_quick", "streaming", engine="nemotron")
        == "keep_quick"
    )


def test_existing_settings_preserve_chunked_automatic_final_pass(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps({"live_transcription": True, "live_chunk_seconds": 30}),
        encoding="utf-8",
    )

    settings = load(path)

    assert settings.live_transcription_method == "chunked"
    assert settings.post_stop_transcription == "auto_improve"


def test_explicit_post_stop_choice_is_preserved(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps({
            "engine": "nemotron",
            "live_transcription": True,
            "live_transcription_method": "streaming",
            "live_streaming_model": "nemotron-3.5-asr-streaming-0.6b-Q8_0",
            "post_stop_transcription": "keep_quick",
        }),
        encoding="utf-8",
    )

    settings = load(path)

    assert settings.live_transcription_method == "streaming"
    assert settings.live_streaming_model.endswith("Q8_0")
    assert settings.post_stop_transcription == "keep_quick"


def test_invalid_saved_live_draft_settings_migrate_safely(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps({
            "live_transcription_method": "rolling",
            "live_streaming_model": "../../model.gguf",
            "post_stop_transcription": "silent-cloud",
        }),
        encoding="utf-8",
    )

    settings = load(path)

    assert settings.live_transcription_method == "chunked"
    assert settings.live_streaming_model.endswith("Q4_K_M")
    assert settings.post_stop_transcription == "auto_improve"
    assert settings.validate() == []


def test_first_run_guide_defaults(tmp_path):
    path = tmp_path / "settings.json"
    assert not path.exists()
    settings = load(path)
    assert settings.first_run_guide_done is False
    assert settings.launch_count == 0


def test_first_run_guide_migrated_from_legacy_file(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"mode": "call"}), encoding="utf-8")
    settings = load(path)
    assert settings.first_run_guide_done is False
    assert settings.launch_count == 0


def test_first_run_guide_rejects_wrong_types(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps({"first_run_guide_done": "yes", "launch_count": "3"}),
        encoding="utf-8",
    )
    settings = load(path)
    assert settings.first_run_guide_done is False
    assert settings.launch_count == 0


def test_load_normalizes_local_streaming_to_chunked(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps({
            "engine": "local",
            "live_transcription": True,
            "live_transcription_method": "streaming",
        }),
        encoding="utf-8",
    )

    settings = load(path)

    assert settings.engine == "local"
    assert settings.live_transcription is True
    assert settings.live_transcription_method == "chunked"
    assert settings.local_engine == "local"


def test_load_forces_nemotron_to_streaming_and_remembers_local_engine(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps({
            "engine": "nemotron",
            "live_transcription": False,
            "live_transcription_method": "chunked",
        }),
        encoding="utf-8",
    )

    settings = load(path)

    assert settings.live_transcription is True
    assert settings.live_transcription_method == "streaming"
    assert settings.local_engine == "nemotron"


def test_load_keeps_local_engine_memory_across_cloud(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps({"engine": "groq", "local_engine": "nemotron"}),
        encoding="utf-8",
    )

    settings = load(path)

    assert settings.engine == "groq"
    assert settings.local_engine == "nemotron"
    assert settings.live_transcription_method == "chunked"


def test_settings_rejects_unknown_local_engine():
    assert Settings(local_engine="cpu").validate()


def test_resolve_post_stop_action_native_runs_the_final():
    from config import resolve_post_stop_action

    assert resolve_post_stop_action("auto", "chunked", "native") == "native_final"
    assert resolve_post_stop_action("auto", "streaming", "native") == "native_final"
    assert resolve_post_stop_action("ask", "chunked", "native") == "ask"


def test_load_forces_native_engine_offline(tmp_path, monkeypatch):
    import json

    import settings as settings_module
    from live_model_manager import DEFAULT_NATIVE_MODEL

    path = tmp_path / "settings.json"
    path.write_text(json.dumps({
        "engine": "native",
        "live_transcription": True,
        "live_transcription_method": "streaming",
        "local_engine": "local",
    }), encoding="utf-8")
    loaded = settings_module.load(path)
    assert loaded.engine == "native"
    assert loaded.live_transcription is False
    assert loaded.live_transcription_method == "chunked"
    assert loaded.local_engine == "native"
    assert loaded.native_model == DEFAULT_NATIVE_MODEL


def test_load_replaces_unknown_native_model(tmp_path):
    import json

    import settings as settings_module
    from live_model_manager import DEFAULT_NATIVE_MODEL

    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"native_model": "bogus"}), encoding="utf-8")
    assert settings_module.load(path).native_model == DEFAULT_NATIVE_MODEL


def test_record_recent_question_ring_order_and_dedupe(tmp_path):
    import settings as settings_module

    ring_path = tmp_path / "recent_questions.json"
    for question in ["Один?", "Два?", "Три?"]:
        settings_module.record_recent_question(question, ring_path)
    assert settings_module.load_recent_questions(ring_path) == [
        "Три?", "Два?", "Один?",
    ]

    # Case-insensitive: the repeat moves the entry to the front and the
    # newest spelling wins.
    settings_module.record_recent_question("  один?  ", ring_path)
    assert settings_module.load_recent_questions(ring_path) == [
        "один?", "Три?", "Два?",
    ]


def test_record_recent_question_caps_and_ignores_junk(tmp_path):
    import settings as settings_module

    ring_path = tmp_path / "recent_questions.json"
    for i in range(15):
        settings_module.record_recent_question(f"Вопрос {i}?", ring_path)
    ring = settings_module.load_recent_questions(ring_path)
    assert len(ring) == settings_module.RECENT_QUESTIONS_LIMIT
    assert ring[0] == "Вопрос 14?"

    before = list(ring)
    settings_module.record_recent_question("   ", ring_path)
    assert settings_module.load_recent_questions(ring_path) == before


def test_record_recent_question_rereads_concurrent_writes(tmp_path):
    """Each ask re-reads the sidecar, so another instance's entry survives."""
    import json

    import settings as settings_module

    ring_path = tmp_path / "recent_questions.json"
    settings_module.record_recent_question("Мой вопрос?", ring_path)
    # Another instance appended behind our back.
    ring_path.write_text(
        json.dumps(["Чужой вопрос?", "Мой вопрос?"], ensure_ascii=False),
        encoding="utf-8",
    )

    ring = settings_module.record_recent_question("Мой вопрос?", ring_path)

    assert ring == ["Мой вопрос?", "Чужой вопрос?"]


# --- clobber-proof persistence (alpha.247) ------------------------------------

def _write_raw(path, payload):
    if isinstance(payload, str):
        path.write_text(payload, encoding="utf-8")
    else:
        path.write_text(json.dumps(payload), encoding="utf-8")


def test_save_refuses_fresh_snapshot_over_lived_in_file(tmp_path):
    # Twice a fresh Settings() snapshot written straight over the live file
    # deleted the Custom API profiles, me_name, and the global glossary.
    # Such a write is now refused and the on-disk file is rescued.
    path = tmp_path / "settings.json"
    _write_raw(path, {"launch_count": 12, "me_name": "Яков", "theme": "light"})

    with pytest.raises(settings_mod.SettingsClobberError):
        save(Settings(), path)

    assert json.loads(path.read_text(encoding="utf-8"))["me_name"] == "Яков"
    rescued = list(tmp_path.glob("settings.rescued-*.json"))
    assert len(rescued) == 1
    assert json.loads(rescued[0].read_text(encoding="utf-8"))["launch_count"] == 12


def test_first_launch_edits_of_the_loaded_snapshot_keep_saving(tmp_path):
    # BUG-056: on a first launch the user's own Interview on/off left a
    # snapshot that looked fresh while the file already said Interview, so
    # every later save was refused and the settings stopped being kept. A
    # snapshot that descends from the file on disk is the user's own edit.
    path = tmp_path / "settings.json"
    settings = load(path)  # no file yet: a first launch
    settings.launch_count = 1
    save(settings, path)  # the boot save
    settings.mode, settings.interview_enabled = "interview", True
    save(settings, path)
    settings.mode, settings.interview_enabled = "call", False
    save(settings, path)

    on_disk = json.loads(path.read_text(encoding="utf-8"))
    assert (on_disk["mode"], on_disk["interview_enabled"]) == ("call", False)
    assert not list(tmp_path.glob("settings.rescued-*.json"))


def test_a_loaded_snapshot_is_refused_once_another_writer_filled_the_file(tmp_path):
    # Descent covers only the file as this snapshot last saw it: when
    # someone else filled the file in meanwhile, the guard judges it again.
    path = tmp_path / "settings.json"
    settings = load(path)
    settings.launch_count = 1
    save(settings, path)
    _write_raw(path, {"launch_count": 7, "me_name": "Яков"})

    with pytest.raises(settings_mod.SettingsClobberError):
        save(settings, path)

    assert json.loads(path.read_text(encoding="utf-8"))["me_name"] == "Яков"
    # A stray Settings() built in the same process is no descendant either.
    with pytest.raises(settings_mod.SettingsClobberError):
        save(Settings(), path)


def test_save_allows_lived_in_snapshots_and_fresh_targets(tmp_path):
    path = tmp_path / "settings.json"
    # A normal boot re-saves the loaded file with launch_count bumped.
    _write_raw(path, {"launch_count": 4, "theme": "dark"})
    save(Settings(launch_count=5), path)
    assert json.loads(path.read_text(encoding="utf-8"))["launch_count"] == 5

    # A genuinely fresh data root is written as-is.
    fresh = tmp_path / "fresh" / "settings.json"
    fresh.parent.mkdir()
    save(Settings(), fresh)
    assert json.loads(fresh.read_text(encoding="utf-8"))["theme"] == "dark"


def test_fresh_snapshot_may_replace_only_a_fresh_file(tmp_path):
    # The already-damaged state (a fresh file on disk) stays overwritable,
    # otherwise a wiped install could never save again.
    path = tmp_path / "settings.json"
    _write_raw(path, {"launch_count": 0})
    save(Settings(launch_count=1), path)
    assert json.loads(path.read_text(encoding="utf-8"))["launch_count"] == 1


def test_fresh_snapshot_may_replace_a_mangled_file(tmp_path):
    # A hand-mangled file must read as garbage, never as irreplaceable
    # user data: the boot save goes through instead of wedging on it.
    path = tmp_path / "settings.json"
    _write_raw(path, {"launch_count": "n/a", "glossary": [42]})

    save(Settings(launch_count=1), path)

    assert json.loads(path.read_text(encoding="utf-8"))["launch_count"] == 1


def test_backups_keep_two_generations_and_skip_noops(tmp_path):
    path = tmp_path / "settings.json"
    bak = tmp_path / "settings.json.bak"
    bak2 = tmp_path / "settings.json.bak2"

    save(Settings(theme="dark", launch_count=2), path)
    save(Settings(theme="light", launch_count=3), path)
    save(Settings(theme="dark", launch_count=4), path)

    assert json.loads(bak.read_text(encoding="utf-8"))["theme"] == "light"
    assert json.loads(bak2.read_text(encoding="utf-8"))["theme"] == "dark"
    on_disk = json.loads(path.read_text(encoding="utf-8"))
    assert (on_disk["theme"], on_disk["launch_count"]) == ("dark", 4)

    # Re-saving identical content must not burn the older generation.
    save(Settings(theme="dark", launch_count=4), path)
    assert json.loads(bak.read_text(encoding="utf-8"))["theme"] == "light"
    assert json.loads(bak2.read_text(encoding="utf-8"))["theme"] == "dark"


def test_load_recovers_when_the_main_file_vanishes(tmp_path):
    path = tmp_path / "settings.json"
    _write_raw(path.with_suffix(".json.bak"), {"theme": "light", "me_name": "Яков"})

    loaded = load(path)

    assert loaded.theme == "light"
    assert loaded.me_name == "Яков"


def test_load_recovery_falls_back_to_the_second_generation(tmp_path):
    path = tmp_path / "settings.json"
    _write_raw(path.with_suffix(".json.bak"), "{damaged")
    _write_raw(path.with_suffix(".json.bak2"), {"me_name": "Яков"})

    assert load(path).me_name == "Яков"


def test_load_still_defaults_when_no_copy_survives(tmp_path):
    path = tmp_path / "settings.json"
    _write_raw(path, "{damaged")

    loaded = load(path)

    assert loaded.theme == "dark"
    assert loaded.me_name == ""


def test_load_recent_questions_tolerates_damage(tmp_path):
    import settings as settings_module

    missing = tmp_path / "absent.json"
    assert settings_module.load_recent_questions(missing) == []

    junk = tmp_path / "junk.json"
    junk.write_text("{not json", encoding="utf-8")
    assert settings_module.load_recent_questions(junk) == []

    mixed = tmp_path / "mixed.json"
    mixed.write_text('["ok?", 42, null, "  ", "тоже ok?"]', encoding="utf-8")
    assert settings_module.load_recent_questions(mixed) == ["ok?", "тоже ok?"]


def test_unknown_keys_survive_a_load_save_round_trip(tmp_path):
    # An older build that saves over a newer file must round-trip fields it
    # does not understand instead of deleting them (the alpha lost the whole
    # custom_api_profiles list to a stale snapshot this way).
    path = tmp_path / "settings.json"
    payload = {"theme": "light", "future_field": {"nested": [1, 2]}}
    path.write_text(json.dumps(payload), encoding="utf-8")

    save(load(path), path)

    on_disk = json.loads(path.read_text(encoding="utf-8"))
    assert on_disk["theme"] == "light"
    assert on_disk["future_field"] == {"nested": [1, 2]}


def test_extra_stash_never_overrides_a_promoted_field(tmp_path):
    # When a formerly unknown key later becomes a real Settings field, the
    # dataclass value wins and the stale stash copy is dropped.
    path = tmp_path / "settings.json"
    payload = {"theme": "dark", "new_field": "from-file"}
    path.write_text(json.dumps(payload), encoding="utf-8")

    loaded = load(path)
    loaded._extra["theme"] = "stale-stash-copy"  # simulate a rename collision
    on_disk = loaded.to_dict()

    assert on_disk["theme"] == "dark"
    assert on_disk["new_field"] == "from-file"


def test_load_turns_stale_interview_on_non_streaming_engine_into_call(tmp_path):
    # Interview answers from the streaming transcript only; older builds could
    # persist it beside Parakeet, which hid every Interview control.
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"mode": "interview", "engine": "native"}), encoding="utf-8")

    assert load(path).mode == "call"

    path.write_text(json.dumps({"mode": "interview", "engine": "nemotron"}), encoding="utf-8")

    assert load(path).mode == "interview"

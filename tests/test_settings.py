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
        output_dir="custom-output",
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


def test_settings_accepts_nemotron_engine():
    from config import ENGINES

    assert "nemotron" in {e.key for e in ENGINES}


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

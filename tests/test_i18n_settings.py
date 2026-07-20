from __future__ import annotations

import json

from settings import Settings, load


def test_new_install_defaults_ui_language_to_en(tmp_path):
    path = tmp_path / "settings.json"
    assert not path.exists()
    settings = load(path)
    assert settings.ui_language == "en"
    assert settings.validate() == []


def test_existing_install_without_key_defaults_ui_language_to_ru(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"language": "ru"}), encoding="utf-8")

    settings = load(path)

    assert settings.ui_language == "ru"
    assert settings.validate() == []


def test_explicit_ui_language_is_honored(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"ui_language": "en"}), encoding="utf-8")
    assert load(path).ui_language == "en"

    path.write_text(json.dumps({"ui_language": "ru"}), encoding="utf-8")
    assert load(path).ui_language == "ru"


def test_invalid_ui_language_is_flagged(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"ui_language": "fr"}), encoding="utf-8")

    settings = load(path)

    assert settings.ui_language == "fr"
    assert any("язык интерфейса" in p for p in settings.validate())


def test_ui_language_round_trips_through_save(tmp_path):
    path = tmp_path / "settings.json"
    settings = Settings(ui_language="ru")
    save = __import__("settings").save
    save(settings, path)
    assert load(path).ui_language == "ru"

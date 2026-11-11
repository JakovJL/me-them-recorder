"""Tests for additive interview settings (INT-001, SET-001)."""
from __future__ import annotations

import json

import pytest

from settings import Settings, SettingsClobberError, load, save


def test_defaults_disabled_empty_profile():
    settings = Settings()
    assert settings.interview_enabled is False
    assert settings.interview_profile == {
        "cv_text": "", "position": "", "style": "", "style_template": "",
        "instructions": "", "language": "auto", "english_level": "normal",
        "answer_format": "spoken-points", "full_mode": "auto_continue",
        "experience_gap": "approach",
    }
    assert settings.interview_style_templates == []
    assert settings.validate() == []


def test_old_file_without_keys_loads_safely(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"mode": "call"}), encoding="utf-8")
    settings = load(path)
    assert settings.interview_enabled is False
    assert settings.interview_profile["language"] == "auto"
    assert not any("interview" in problem for problem in settings.validate())


def test_malformed_types_fall_back_safely(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps({"interview_enabled": "yes", "interview_profile": ["bad"]}),
        encoding="utf-8",
    )
    settings = load(path)
    assert settings.interview_enabled is False
    assert settings.interview_profile["language"] == "auto"


def test_missing_profile_fields_default_safely(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"interview_profile": {"position": "Dev"}}), encoding="utf-8")
    settings = load(path)
    assert settings.interview_profile["position"] == "Dev"
    assert settings.interview_profile["cv_text"] == ""
    assert settings.interview_profile["language"] == "auto"


def test_over_limit_profile_flagged_not_clipped(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps({"interview_profile": {"cv_text": "x" * 40001}}), encoding="utf-8"
    )
    settings = load(path)
    # Load keeps user data so nothing is silently lost...
    assert settings.interview_profile["cv_text"] == "x" * 40001
    # ...but validation rejects it for the write API/bridge.
    assert any("interview_profile" in problem for problem in settings.validate())
    bad = Settings(interview_profile={"cv_text": "x" * 40001, "position": "",
                                       "instructions": "", "language": "auto"})
    assert any("interview_profile" in problem for problem in bad.validate())


def test_unknown_language_flagged(tmp_path):
    settings = Settings(interview_profile={"cv_text": "", "position": "",
                                            "instructions": "", "language": "xx"})
    assert any("interview_profile" in problem for problem in settings.validate())


def test_roundtrip_profile(tmp_path):
    path = tmp_path / "settings.json"
    expected = Settings(
        interview_profile={"cv_text": "Python", "position": "Dev", "style": "",
                           "style_template": "", "instructions": "Be concise",
                           "language": "en", "english_level": "b1", "experience_gap": "own"},
        interview_style_templates=[{"id": "mine", "name": "Mine", "text": "Short."}],
    )
    expected.interview_profile.update({"answer_format": "spoken-points", "full_mode": "auto_continue"})
    save(expected, path)
    assert load(path) == expected


def test_saved_answer_style_moves_into_the_personal_rules(tmp_path):
    # The preparation dialog has no style section any more: a saved style must
    # stay visible and editable, so it joins the rules it was sent next to.
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"interview_profile": {
        "cv_text": "CV", "style": "Short answers.\n", "style_template": "user:mine",
        "instructions": "No client names.\n"}}), encoding="utf-8")
    profile = load(path).interview_profile
    assert profile["instructions"] == "No client names.\n\nShort answers."
    assert profile["style"] == "" and profile["style_template"] == ""

    path.write_text(json.dumps({"interview_profile": {"style": "Only a style."}}), encoding="utf-8")
    assert load(path).interview_profile["instructions"] == "Only a style."


def test_the_largest_style_and_rules_of_the_old_dialog_still_fold(tmp_path):
    # 4000 + 4000 was the most the former dialog could save.
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"interview_profile": {
        "style": "s" * 4000, "style_template": "star", "instructions": "r" * 4000}}), encoding="utf-8")
    profile = load(path).interview_profile
    assert profile["style"] == "" and profile["style_template"] == ""
    assert profile["instructions"] == "r" * 4000 + "\n\n" + "s" * 4000


def test_answer_style_stays_when_the_joined_rules_would_not_fit(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"interview_profile": {
        "style": "s" * 4000, "style_template": "star", "instructions": "r" * 9000}}), encoding="utf-8")
    profile = load(path).interview_profile
    assert profile["style"] == "s" * 4000 and profile["style_template"] == "star"
    assert profile["instructions"] == "r" * 9000


def test_unknown_experience_rule_resets_to_the_default(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"interview_profile": {"cv_text": "CV", "experience_gap": "invent"}}),
                    encoding="utf-8")
    assert load(path).interview_profile["experience_gap"] == "approach"


def test_interview_flag_mirrors_the_mode_on_load(tmp_path):
    # The scenario belongs to the Interview mode; a stale flag from an older
    # build must not arm it in Call/Room/Online.
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps({"mode": "call", "interview_enabled": True}), encoding="utf-8"
    )
    assert load(path).interview_enabled is False

    path.write_text(
        json.dumps({
            "mode": "interview", "engine": "nemotron", "interview_enabled": False,
        }),
        encoding="utf-8",
    )
    loaded = load(path)
    assert (loaded.mode, loaded.interview_enabled) == ("interview", True)

    path.write_text(
        json.dumps({
            "mode": "interview", "engine": "native", "interview_enabled": True,
        }),
        encoding="utf-8",
    )
    loaded = load(path)
    assert (loaded.mode, loaded.interview_enabled) == ("call", False)


def test_old_four_field_profile_loads_into_the_new_shape(tmp_path):
    # Pre-alpha.351 files: preferences stay intact (now shown as personal
    # rules); the new fields default without touching user text.
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"interview_profile": {
        "cv_text": "CV", "position": "Dev", "instructions": "Length: 20-40 s. NDA.",
        "language": "en"}}), encoding="utf-8")
    profile = load(path).interview_profile
    assert profile == {"cv_text": "CV", "position": "Dev", "style": "", "style_template": "",
                       "instructions": "Length: 20-40 s. NDA.", "language": "en",
                       "english_level": "normal", "answer_format": "spoken-points",
                       "full_mode": "auto_continue", "experience_gap": "approach"}


def test_garbage_ui_fields_and_templates_are_coerced_on_load(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({
        "interview_profile": {"cv_text": "CV", "english_level": "c2", "style_template": 7},
        "interview_style_templates": [{"id": "ok", "name": "OK", "text": "x"}, "junk",
                                      {"id": "Bad Id", "name": "x"}],
    }), encoding="utf-8")
    settings = load(path)
    assert settings.interview_profile["english_level"] == "normal"
    assert settings.interview_profile["style_template"] == ""
    assert settings.interview_profile["cv_text"] == "CV"
    assert settings.interview_style_templates == [{"id": "ok", "name": "OK", "text": "x"}]
    assert not any("interview" in problem for problem in settings.validate())
    bad = Settings(interview_style_templates=[{"id": "x", "name": ""}])
    assert any("interview_style_templates" in problem for problem in bad.validate())


def _interview_disk_payload(**overrides):
    payload = {
        "launch_count": 0,
        "interview_enabled": False,
        "interview_profile": {"cv_text": "", "position": "",
                              "instructions": "", "language": "auto"},
    }
    payload.update(overrides)
    return payload


def test_fresh_snapshot_refused_over_interview_only_file(tmp_path):
    # An interview-only lived-in file (no launch_count history, no glossary,
    # no me_name) must survive a default first-launch clobber.
    cases = [
        _interview_disk_payload(interview_enabled=True),
        _interview_disk_payload(interview_profile={
            "cv_text": "Python dev, 5 years", "position": "",
            "instructions": "", "language": "auto"}),
        _interview_disk_payload(interview_profile={
            "cv_text": "", "position": "Backend",
            "instructions": "", "language": "auto"}),
        _interview_disk_payload(interview_profile={
            "cv_text": "", "position": "",
            "instructions": "Be concise", "language": "auto"}),
        _interview_disk_payload(interview_profile={
            "cv_text": "", "position": "",
            "instructions": "", "language": "en"}),
    ]
    for index, disk in enumerate(cases):
        path = tmp_path / f"settings_{index}.json"
        path.write_text(json.dumps(disk), encoding="utf-8")
        with pytest.raises(SettingsClobberError):
            save(Settings(), path)
        assert json.loads(path.read_text(encoding="utf-8")) == disk


def test_interview_only_first_launch_save_allowed(tmp_path):
    # A valid interview-only first-launch snapshot counts as configured
    # incoming, so it may overwrite a lived-in file instead of being refused.
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps({"launch_count": 12, "me_name": "Яков"}), encoding="utf-8"
    )
    incoming_cases = [
        Settings(launch_count=1, interview_enabled=True),
        Settings(launch_count=1, interview_profile={
            "cv_text": "Python dev", "position": "",
            "instructions": "", "language": "auto"}),
        Settings(launch_count=1, interview_profile={
            "cv_text": "", "position": "",
            "instructions": "", "language": "en"}),
    ]
    for incoming in incoming_cases:
        save(incoming, path)
    on_disk = json.loads(path.read_text(encoding="utf-8"))
    assert on_disk["interview_profile"]["language"] == "en"


def test_mangled_interview_values_do_not_count_as_configured(tmp_path):
    # Mangled booleans/profiles/types read as garbage, never as user data:
    # a fresh snapshot may still replace such a file.
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps({
            "launch_count": 0,
            "interview_enabled": "yes",
            "interview_profile": {"cv_text": 42, "position": "",
                                  "instructions": "", "language": "xx"},
        }),
        encoding="utf-8",
    )
    save(Settings(launch_count=1), path)
    assert json.loads(path.read_text(encoding="utf-8"))["launch_count"] == 1

    # And a mangled incoming snapshot is still fresh: it cannot overwrite a
    # lived-in file.
    lived_in = tmp_path / "lived_in.json"
    lived_in.write_text(
        json.dumps({"launch_count": 12, "me_name": "Яков"}), encoding="utf-8"
    )
    mangled_incoming = Settings(launch_count=1)
    mangled_incoming.interview_enabled = "yes"  # type: ignore[assignment]
    mangled_incoming.interview_profile = ["bad"]  # type: ignore[assignment]
    with pytest.raises(SettingsClobberError):
        save(mangled_incoming, lived_in)


def test_tier_reasoning_levels_default_and_coerce_on_load(tmp_path):
    settings = Settings()
    assert settings.interview_quick_reasoning == "off"
    assert settings.interview_full_reasoning == "medium"
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({
        "interview_quick_reasoning": "HIGH", "interview_full_reasoning": ["bad"],
    }), encoding="utf-8")
    loaded = load(path)
    assert loaded.interview_quick_reasoning == "high"
    assert loaded.interview_full_reasoning == "medium"
    assert not any("reasoning" in problem for problem in loaded.validate())


def test_unknown_tier_reasoning_level_is_flagged():
    settings = Settings(interview_full_reasoning="max")
    assert any("interview_full_reasoning" in problem for problem in settings.validate())


def test_knowledge_dir_defaults_and_old_files(tmp_path):
    assert Settings().interview_knowledge_dir == ""
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps({"mode": "call", "theme": "light"}), encoding="utf-8"
    )
    loaded = load(path)
    assert loaded.interview_knowledge_dir == ""
    # Unrelated stored settings and dataclass defaults stay intact.
    assert loaded.theme == "light"
    assert loaded.interview_profile["language"] == "auto"
    assert not any(
        "interview_knowledge_dir" in problem for problem in loaded.validate()
    )


def test_knowledge_dir_roundtrip_preserves_the_exact_string(tmp_path):
    path = tmp_path / "settings.json"
    folder = (
        "C:\\Users\\Яков\\Документы\\Собеседование 2026\\"
        "Knowledge Base\\"
    )
    expected = Settings(interview_knowledge_dir=folder)
    save(expected, path)
    loaded = load(path)
    assert loaded.interview_knowledge_dir == folder
    assert loaded == expected


@pytest.mark.parametrize(
    "value",
    [None, 42, 1.5, True, [], {}, ["C:\\knowledge"], {"dir": "C:\\knowledge"}],
)
def test_knowledge_dir_invalid_disk_types_coerce_to_empty(tmp_path, value):
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps({"interview_knowledge_dir": value, "theme": "light"}),
        encoding="utf-8",
    )
    loaded = load(path)
    assert loaded.interview_knowledge_dir == ""
    assert loaded.theme == "light"
    assert not any(
        "interview_knowledge_dir" in problem for problem in loaded.validate()
    )


def test_knowledge_dir_non_string_in_memory_is_flagged():
    settings = Settings()
    settings.interview_knowledge_dir = 42  # type: ignore[assignment]
    assert any(
        "interview_knowledge_dir" in problem for problem in settings.validate()
    )
    assert not any(
        "interview_knowledge_dir" in problem for problem in Settings().validate()
    )


def test_fresh_snapshot_refused_over_knowledge_dir_only_file(tmp_path):
    path = tmp_path / "settings.json"
    disk = _interview_disk_payload(
        interview_knowledge_dir="C:\\Users\\Яков\\Knowledge"
    )
    path.write_text(json.dumps(disk), encoding="utf-8")
    with pytest.raises(SettingsClobberError):
        save(Settings(), path)
    assert json.loads(path.read_text(encoding="utf-8")) == disk


def test_knowledge_dir_first_launch_save_allowed(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps({"launch_count": 12, "me_name": "Яков"}), encoding="utf-8"
    )
    incoming = Settings(
        launch_count=1, interview_knowledge_dir="D:\\Знания\\Интервью"
    )
    save(incoming, path)
    assert (
        json.loads(path.read_text(encoding="utf-8"))["interview_knowledge_dir"]
        == "D:\\Знания\\Интервью"
    )


def test_knowledge_dir_invalid_types_do_not_count_as_configured(tmp_path):
    # A mangled on-disk folder reads as garbage, so a fresh snapshot may
    # still replace that file.
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps({
            "launch_count": 0,
            "interview_knowledge_dir": 42,
        }),
        encoding="utf-8",
    )
    save(Settings(launch_count=1), path)
    assert json.loads(path.read_text(encoding="utf-8"))["launch_count"] == 1

    # An empty folder is not configuration either.
    empty_path = tmp_path / "empty.json"
    empty_path.write_text(
        json.dumps({"launch_count": 0, "interview_knowledge_dir": ""}),
        encoding="utf-8",
    )
    save(Settings(launch_count=1), empty_path)
    assert json.loads(empty_path.read_text(encoding="utf-8"))["launch_count"] == 1

    # And a mangled incoming snapshot cannot overwrite a lived-in file.
    lived_in = tmp_path / "lived_in.json"
    lived_in.write_text(
        json.dumps({"launch_count": 12, "me_name": "Яков"}), encoding="utf-8"
    )
    mangled_incoming = Settings(launch_count=1)
    mangled_incoming.interview_knowledge_dir = ["bad"]  # type: ignore[assignment]
    with pytest.raises(SettingsClobberError):
        save(mangled_incoming, lived_in)

"""Switchable Interview preparation profiles (INT-001)."""
from __future__ import annotations

import json

import pytest

import gui.web_api as web_api
from analysis import interview_profiles as profiles_core
from output import load_interview_session, write_interview_session
from settings import SettingsClobberError, load, save
from test_interview_bridge import PROFILE, _begin_session, _make_api


def _saved_files(monkeypatch):
    """Settings as each successful write would put them in settings.json."""
    writes = []
    monkeypatch.setattr(web_api, "save", lambda settings: writes.append(settings.to_dict()))
    return writes


def _events(api, kind="settings"):
    found = []
    while not api._events.empty():
        event_kind, payload = api._events.get_nowait()
        if event_kind == kind:
            found.append(payload)
    return found


def test_a_preparation_from_before_profiles_is_the_one_migrated_profile(monkeypatch):
    api = _make_api(monkeypatch)
    state = api._interview_profiles_state()
    assert state["interview_profiles"] == [{"id": "main", "name": ""}]
    assert state["interview_active_profile"] == "main"
    # Nothing is written until a profile action needs the list.
    assert api.settings.interview_profiles == []


def test_create_a_copy_switches_to_it_and_keeps_the_original(monkeypatch):
    writes = _saved_files(monkeypatch)
    api = _make_api(monkeypatch)
    api.settings.interview_knowledge_dir = "D:/kb/sample-role"
    api.settings.interview_check_questions = "How big is your team?"
    reply = api.create_interview_profile("Acme QA", True)
    assert reply["ok"] is True
    new_id = reply["interview_active_profile"]
    assert new_id != "main"
    assert reply["interview_profiles"] == [{"id": "main", "name": ""}, {"id": new_id, "name": "Acme QA"}]
    assert reply["interview_profile"]["cv_text"] == PROFILE["cv_text"]
    assert reply["interview_knowledge_dir"] == "D:/kb/sample-role"
    assert reply["interview_check_questions"] == "How big is your team?"
    stored = writes[-1]["interview_profiles"]
    assert [entry["id"] for entry in stored] == ["main", new_id]
    assert stored[0]["profile"]["cv_text"] == PROFILE["cv_text"]
    assert stored[0]["knowledge_dir"] == "D:/kb/sample-role"
    assert _events(api)[-1]["interview_active_profile"] == new_id


def test_an_empty_profile_starts_blank(monkeypatch):
    api = _make_api(monkeypatch)
    api.settings.interview_knowledge_dir = "D:/kb"
    reply = api.create_interview_profile("Blank", False)
    assert reply["ok"] is True
    assert reply["interview_profile"]["cv_text"] == ""
    assert reply["interview_profile"]["instructions"] == ""
    assert reply["interview_knowledge_dir"] == ""
    assert reply["interview_check_questions"] == ""


def test_edits_saved_in_one_profile_survive_switching_away_and_back(monkeypatch):
    writes = _saved_files(monkeypatch)
    api = _make_api(monkeypatch)
    first = api.create_interview_profile("First", True)["interview_active_profile"]
    assert api.set_interview_profile(dict(PROFILE, position="Lead QA"), True, None, "Q1\nQ2")["ok"] is True
    assert api.set_interview_knowledge_dir("D:/kb/first")["ok"] is True
    second = api.create_interview_profile("Second", False)["interview_active_profile"]
    assert api.settings.interview_profile["position"] == ""
    reply = api.select_interview_profile(first)
    assert reply["ok"] is True
    assert reply["interview_profile"]["position"] == "Lead QA"
    assert reply["interview_check_questions"] == "Q1\nQ2"
    assert reply["interview_knowledge_dir"] == "D:/kb/first"
    assert api.settings.interview_active_profile == first
    by_id = {entry["id"]: entry for entry in writes[-1]["interview_profiles"]}
    assert by_id[second]["profile"]["position"] == ""
    assert by_id[first]["profile"]["position"] == "Lead QA"


def test_selecting_the_active_profile_writes_nothing(monkeypatch):
    writes = _saved_files(monkeypatch)
    api = _make_api(monkeypatch)
    reply = api.select_interview_profile("main")
    assert reply["ok"] is True
    assert writes == []


def test_a_failed_write_leaves_every_key_as_it_was(monkeypatch):
    api = _make_api(monkeypatch)
    api.create_interview_profile("Other", False)
    before = {
        name: json.dumps(getattr(api.settings, name), sort_keys=True)
        for name in ("interview_profiles", "interview_active_profile", "interview_profile",
                     "interview_knowledge_dir", "interview_check_questions")
    }
    monkeypatch.setattr(api, "_persist_settings", lambda: False)
    for reply in (
        api.select_interview_profile("main"),
        api.create_interview_profile("Third", True),
        api.rename_interview_profile("main", "Renamed"),
        api.delete_interview_profile("main"),
    ):
        assert reply == {"ok": False, "error": {"key": "warn.settingsSaveFailed", "params": {}}}
    after = {name: json.dumps(getattr(api.settings, name), sort_keys=True) for name in before}
    assert after == before


@pytest.mark.parametrize(("name", "key"), [
    ("   ", "error.interviewProfileNameEmpty"),
    ("x" * 61, "error.interviewProfileNameTooLong"),
    ("acme qa", "error.interviewProfileNameTaken"),
    (None, "error.interviewProfileNameEmpty"),
])
def test_names_are_checked(monkeypatch, name, key):
    api = _make_api(monkeypatch)
    assert api.create_interview_profile("Acme QA", False)["ok"] is True
    reply = api.create_interview_profile(name, False)
    assert reply["ok"] is False
    assert reply["error"]["key"] == key


def test_renaming_to_its_own_name_in_another_case_is_allowed(monkeypatch):
    api = _make_api(monkeypatch)
    created = api.create_interview_profile("Acme QA", False)["interview_active_profile"]
    reply = api.rename_interview_profile(created, "ACME QA")
    assert reply["ok"] is True
    assert {"id": created, "name": "ACME QA"} in reply["interview_profiles"]


def test_the_profile_count_is_limited(monkeypatch):
    api = _make_api(monkeypatch)
    for index in range(profiles_core.MAX_PROFILES - 1):
        assert api.create_interview_profile(f"P{index}", False)["ok"] is True
    reply = api.create_interview_profile("One too many", False)
    assert reply["error"] == {"key": "error.interviewProfileLimit", "params": {"max": profiles_core.MAX_PROFILES}}


def test_the_last_profile_cannot_be_deleted(monkeypatch):
    api = _make_api(monkeypatch)
    reply = api.delete_interview_profile("main")
    assert reply["error"]["key"] == "error.interviewProfileLast"


def test_deleting_the_active_profile_opens_its_neighbour(monkeypatch):
    api = _make_api(monkeypatch)
    middle = api.create_interview_profile("Middle", False)["interview_active_profile"]
    last = api.create_interview_profile("Last", False)["interview_active_profile"]
    api.select_interview_profile(middle)
    reply = api.delete_interview_profile(middle)
    assert reply["ok"] is True
    assert reply["interview_active_profile"] == "main"
    assert [entry["id"] for entry in reply["interview_profiles"]] == ["main", last]
    assert reply["interview_profile"]["cv_text"] == PROFILE["cv_text"]


def test_deleting_another_profile_keeps_the_active_one(monkeypatch):
    api = _make_api(monkeypatch)
    other = api.create_interview_profile("Other", False)["interview_active_profile"]
    api.select_interview_profile("main")
    reply = api.delete_interview_profile(other)
    assert reply["interview_active_profile"] == "main"
    assert reply["interview_profiles"] == [{"id": "main", "name": ""}]


def test_unknown_ids_are_refused(monkeypatch):
    api = _make_api(monkeypatch)
    for reply in (
        api.select_interview_profile("nope"),
        api.rename_interview_profile("nope", "Name"),
        api.delete_interview_profile(42),
    ):
        assert reply["error"]["key"] == "error.interviewProfileMissing"


def test_a_profile_naming_a_deleted_own_format_falls_back_to_the_default(monkeypatch):
    api = _make_api(monkeypatch)
    api.settings.interview_answer_formats = [{
        "id": "mine", "name": "Mine", "shared": "", "quick": "Q", "quick_core": "QC",
        "full": "F", "full_continue": "FC",
    }]
    api.set_interview_profile(dict(PROFILE, answer_format="user:mine"), True)
    api.create_interview_profile("Other", False)
    api.settings.interview_answer_formats = []
    reply = api.select_interview_profile("main")
    assert reply["ok"] is True
    assert reply["interview_profile"]["answer_format"] == "spoken-points"


def test_check_questions_over_the_limit_are_refused(monkeypatch):
    api = _make_api(monkeypatch)
    reply = api.set_interview_profile(
        dict(PROFILE), True, None, "q" * (profiles_core.MAX_CHECK_QUESTIONS_CHARS + 1),
    )
    assert reply["ok"] is False
    assert reply["error"]["key"] == "error.interviewProfileInvalid"
    assert api.settings.interview_check_questions == ""


def test_the_settings_snapshot_lists_profiles_without_their_text(monkeypatch):
    api = _make_api(monkeypatch)
    api.create_interview_profile("Acme", True)
    state = api._interview_profiles_state()
    assert all(set(entry) == {"id", "name"} for entry in state["interview_profiles"])


def test_the_session_file_names_the_profile_it_used(monkeypatch, tmp_path):
    api = _make_api(monkeypatch)
    created = api.create_interview_profile("Acme QA", True)["interview_active_profile"]
    _begin_session(api)
    with api._interview_lock:
        payload = api._interview_payload_locked()
    assert payload["preparation_profile"] == {"id": created, "name": "Acme QA"}
    write_interview_session("meeting_2026-11-13_10-00-00", payload, out_dir=tmp_path)
    loaded = load_interview_session("meeting_2026-11-13_10-00-00", out_dir=tmp_path)
    assert loaded["preparation_profile"] == {"id": created, "name": "Acme QA"}


def test_an_edit_by_a_build_without_profiles_reaches_the_active_profile(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({
        "interview_profile": dict(PROFILE, position="Edited by an older build"),
        "interview_knowledge_dir": "D:/kb/new",
        "interview_active_profile": "main",
        "interview_profiles": [
            {"id": "main", "name": "", "profile": dict(PROFILE), "knowledge_dir": "D:/kb/old",
             "check_questions": ""},
            {"id": "other", "name": "Other", "profile": dict(PROFILE, position="Other role"),
             "knowledge_dir": "", "check_questions": "Q"},
        ],
    }), encoding="utf-8")
    settings = load(path)
    by_id = {entry["id"]: entry for entry in settings.interview_profiles}
    assert by_id["main"]["profile"]["position"] == "Edited by an older build"
    assert by_id["main"]["knowledge_dir"] == "D:/kb/new"
    assert by_id["other"]["profile"]["position"] == "Other role"
    assert settings.validate() == []


def test_an_unknown_active_id_never_overwrites_a_stored_profile(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({
        "interview_profile": dict(PROFILE, position="Top level"),
        "interview_active_profile": "gone",
        "interview_profiles": [
            {"id": "keep", "name": "Keep", "profile": dict(PROFILE, position="Kept"),
             "knowledge_dir": "", "check_questions": ""},
            "garbage",
            {"id": "keep", "name": "Duplicate id", "profile": "bad"},
        ],
    }), encoding="utf-8")
    settings = load(path)
    assert [entry["name"] for entry in settings.interview_profiles] == ["Keep", "Duplicate id", ""]
    assert settings.interview_profiles[0]["profile"]["position"] == "Kept"
    assert settings.interview_profiles[1]["id"] != "keep"
    assert settings.interview_profiles[1]["profile"]["cv_text"] == ""
    active = profiles_core.find(settings.interview_profiles, settings.interview_active_profile)
    assert active["profile"]["position"] == "Top level"


def test_garbage_new_keys_load_safely(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({
        "interview_profiles": "bad", "interview_active_profile": 5, "interview_check_questions": ["x"],
    }), encoding="utf-8")
    settings = load(path)
    assert settings.interview_profiles == []
    assert settings.interview_active_profile == ""
    assert settings.interview_check_questions == ""
    assert settings.validate() == []


def test_a_file_with_profiles_is_never_replaced_by_a_fresh_snapshot(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({
        "interview_active_profile": "main",
        "interview_profiles": [
            {"id": "main", "name": "", "profile": {}},
            {"id": "two", "name": "", "profile": {}},
        ],
    }), encoding="utf-8")
    from settings import Settings

    with pytest.raises(SettingsClobberError):
        save(Settings(), path)

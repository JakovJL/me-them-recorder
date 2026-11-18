"""Meet auto-record settings keys and remembered meetings (MEET-001/003)."""
from __future__ import annotations

import json

import settings as settings_mod
from meet_auto import rules
from settings import Settings

RULE = {"record": "always", "title": "AI Experts: Sync", "them_name": "", "mode": "call",
        "interview_profile": "", "summary": False, "last_seen": 10.0}


def test_defaults_keep_the_feature_off():
    s = Settings()
    assert (s.meet_auto_record, s.meet_new_meeting, s.meet_stop, s.meet_engine, s.meet_rules) == (
        False, "ask", "leave", "nemotron", {})
    assert s.meet_notify is True
    assert s.validate() == []


def test_invalid_notify_value_falls_back_to_on(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"ui_language": "en", "meet_notify": "loud"}), encoding="utf-8")
    assert settings_mod.load(path).meet_notify is True
    path.write_text(json.dumps({"ui_language": "en", "meet_notify": False}), encoding="utf-8")
    assert settings_mod.load(path).meet_notify is False


def test_old_settings_file_loads_with_the_feature_off(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"mode": "call", "ui_language": "en"}), encoding="utf-8")
    loaded = settings_mod.load(path)
    assert loaded.meet_auto_record is False
    assert loaded.meet_rules == {}


def test_invalid_values_fall_back_to_defaults(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({
        "ui_language": "en",
        "meet_auto_record": "yes",
        "meet_new_meeting": "maybe",
        "meet_stop": 3,
        "meet_engine": "groq",
        "meet_rules": {
            "aqg-tvmq-bjs": RULE,
            "AQG-TVMQ-BJX": {**RULE, "title": "Upper"},
            "not-a-code": RULE,
            "abc-defg-hij": {"record": "sometimes"},
            "xyz-abcd-efg": {**RULE, "mode": "room", "summary": "yes", "last_seen": -5,
                             "title": "x" * 300},
        },
    }), encoding="utf-8")
    loaded = settings_mod.load(path)
    assert (loaded.meet_auto_record, loaded.meet_new_meeting, loaded.meet_stop, loaded.meet_engine) == (
        False, "ask", "leave", "nemotron")
    assert set(loaded.meet_rules) == {"aqg-tvmq-bjs", "aqg-tvmq-bjx", "xyz-abcd-efg"}
    odd = loaded.meet_rules["xyz-abcd-efg"]
    assert (odd["mode"], odd["summary"], odd["last_seen"], len(odd["title"])) == ("call", False, 0.0, 120)
    assert loaded.validate() == []


def test_settings_round_trip(tmp_path):
    path = tmp_path / "settings.json"
    s = Settings(meet_auto_record=True, meet_new_meeting="record", meet_stop="manual",
                 meet_engine="sidebar", meet_rules={"aqg-tvmq-bjs": dict(RULE)})
    settings_mod.save(s, path)
    loaded = settings_mod.load(path)
    assert loaded.meet_rules == {"aqg-tvmq-bjs": RULE}
    assert (loaded.meet_auto_record, loaded.meet_new_meeting, loaded.meet_stop, loaded.meet_engine) == (
        True, "record", "manual", "sidebar")


def test_rules_are_capped_by_last_seen():
    many = {}
    for index in range(rules.MAX_RULES + 3):
        code = f"aaa-{index:04d}-zzz".replace("0", "a").replace("1", "b").replace("2", "c") \
            .replace("3", "d").replace("4", "e").replace("5", "f").replace("6", "g") \
            .replace("7", "h").replace("8", "i").replace("9", "j")
        many[code] = {**RULE, "last_seen": float(index)}
    capped = rules.normalize_rules(many)
    assert len(capped) == rules.MAX_RULES
    assert min(rule["last_seen"] for rule in capped.values()) == 3.0


def test_merge_rule_validates_edits():
    assert rules.merge_rule(RULE, {"summary": True})["summary"] is True
    assert rules.merge_rule(RULE, {"mode": "interview", "interview_profile": "p1"})["mode"] == "interview"
    assert rules.merge_rule(RULE, {"record": "sometimes"}) is None
    assert rules.merge_rule(RULE, {"summary": "yes"}) is None
    assert rules.merge_rule(None, {"title": "x"}) is None  # a new rule needs a choice
    assert rules.merge_rule(None, {"record": "never"})["record"] == "never"

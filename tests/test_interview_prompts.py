"""Answer formats: exact built-in texts, one honest request path, a safe library."""
from __future__ import annotations

import hashlib
import json

import pytest

from analysis import interview
from analysis.interview_prompts import (
    DEFAULT_FORMAT_ID, FORMAT_TEXT_FIELDS, MAX_FORMAT_TEXT_CHARS, MAX_USER_FORMATS, coerce_user_formats,
    default_format_texts, format_catalog, format_exists, normalize_user_formats, resolve_format_texts,
    split_shared, tier_field,
)
from settings import Settings, load, save
from transcribe.types import Segment

SEGMENTS = [Segment(0, 1, "How do you test?", speaker="them")]
BUILTIN_IDS = {"current", "spoken-points", "by-question", "compact-points", "plain", "pauses", "cues"}


def _texts(**over):
    return {**{field: "" for field in FORMAT_TEXT_FIELDS}, **over}


def _user(format_id="mine", name="Mine", **over):
    return {"id": format_id, "name": name, **_texts(**over)}


def _system(profile, tier, **kwargs):
    return interview.build_messages(SEGMENTS, interview.normalize_profile(profile), [], "", tier=tier, **kwargs)[0]["content"]


BASIS = {"resolved_question": "How do you test?", "answer": "I automate it.", "details": ""}


def test_catalog_lists_every_format_with_all_its_texts():
    catalog = format_catalog()
    assert {entry["id"] for entry in catalog} == BUILTIN_IDS
    for entry in catalog:
        assert all(isinstance(entry[field], str) for field in FORMAT_TEXT_FIELDS)
        assert all(entry[field].strip() for field in FORMAT_TEXT_FIELDS if field != "shared")
        assert all(len(entry[field]) <= MAX_FORMAT_TEXT_CHARS for field in FORMAT_TEXT_FIELDS)
    catalog[0]["quick"] = "changed"
    assert format_catalog()[0]["quick"] != "changed"


def test_older_formats_bring_back_the_speech_rules_of_their_versions():
    by_id = {entry["id"]: entry for entry in format_catalog()}
    assert "bridge into them" in by_id["spoken-points"]["shared"]
    assert "never joins parts of a sentence" in by_id["spoken-points"]["shared"]
    assert "Spoken form check" in by_id["spoken-points"]["shared"]
    assert "Sound like a real person" in by_id["compact-points"]["shared"]
    assert "Spoken form check" not in by_id["compact-points"]["shared"]
    assert "never joins parts of a sentence" not in by_id["compact-points"]["shared"]
    for key in ("plain", "pauses", "cues"):
        assert by_id[key]["shared"] == ""


@pytest.mark.parametrize("tier,follows,continuing,field", [
    ("quick", True, False, "quick_core"), ("quick", False, False, "quick"),
    ("full", False, True, "full_continue"), ("full", False, False, "full"),
])
def test_exactly_one_text_goes_out_for_each_situation(tier, follows, continuing, field):
    assert tier_field(tier, follows, continuing) == field
    marker = {name: f"MARK[{name}]" for name in FORMAT_TEXT_FIELDS if name != "shared"}
    profile = {"format_texts": _texts(**marker)}
    system = _system(profile, tier, full_follows=follows, basis=BASIS if continuing else None)
    assert f"MARK[{field}]" in system
    assert sum(value in system for value in marker.values()) == 1


def test_the_default_format_sends_no_technical_line_of_its_own():
    system = _system({}, "quick", full_follows=True)
    assert "This is QUICK. Put the requested" not in system
    assert default_format_texts()["quick_core"] in system


def test_changing_one_word_changes_only_that_word():
    texts = default_format_texts()
    edited = {**texts, "quick_core": texts["quick_core"].replace("within seconds", "right away")}
    before = _system({"format_texts": texts}, "quick", full_follows=True)
    after = _system({"format_texts": edited}, "quick", full_follows=True)
    assert after == before.replace("within seconds", "right away")
    assert "Sound like a real person" in after and "Spoken form check" in after


def test_editing_the_closing_paragraph_does_not_move_it():
    texts = default_format_texts()
    edited = {**texts, "shared": texts["shared"].replace("Spoken form check", "Spoken form checks")}
    before = _system({"format_texts": texts, "cv_text": "CV body"}, "quick")
    after = _system({"format_texts": edited, "cv_text": "CV body"}, "quick")
    assert after == before.replace("Spoken form check", "Spoken form checks")
    assert after.index("CV body") < after.index("Spoken form checks")


def test_built_in_formats_keep_their_closing_paragraph_shape():
    by_id = {entry["id"]: entry for entry in format_catalog()}
    assert split_shared(by_id["current"]["shared"])[1].startswith("Spoken form check")
    assert split_shared(by_id["spoken-points"]["shared"])[1].startswith("Spoken form check")
    assert split_shared(by_id["compact-points"]["shared"])[1] == ""


def test_every_rule_about_form_comes_from_the_format():
    profile = {"format_texts": _texts(quick="Use pause lines and two short points.")}
    system = _system(profile, "quick")
    assert "Use pause lines and two short points." in system
    assert "about 50-90 words" not in system
    assert "Spoken form check" not in system
    assert "Sound like a real person" not in system
    assert "never joins parts of a sentence" not in system
    assert "Never contradict or replace stated projects" in system
    assert "Final check, over every preference above" in system


def test_common_rules_apply_to_both_tiers_and_the_closing_check_goes_last():
    shared = "Rule one.\nRule two.\n\nSpoken form check, last: no dashes."
    profile = {"format_texts": _texts(shared=shared, quick="Q text", full="F text"), "cv_text": "CV body"}
    for tier in ("quick", "full"):
        system = _system(profile, tier)
        assert "Rule one.\nRule two." in system
        assert system.index("Rule two.") < system.index("CV body") < system.index("Spoken form check, last")
        assert system.index("Spoken form check, last") < system.index("Final check, over every preference")


@pytest.mark.parametrize("value,expected", [
    ("", ("", "")), ("Only rules", ("Only rules", "")),
    ("Top\n\nSpoken form check: x", ("Top", "Spoken form check: x")),
    ("One\n\nTwo\n\nEdited closing words", ("One\n\nTwo", "Edited closing words")),
    ("Mentions Spoken form check inline", ("Mentions Spoken form check inline", "")),
])
def test_split_shared(value, expected):
    assert split_shared(value) == expected


@pytest.mark.parametrize("kwargs,needle", [
    ({"tier": "quick"}, 'This is QUICK. Put the requested core answer in "answer"'),
    ({"tier": "full"}, 'This is FULL without a successful Quick.'),
    ({"tier": "full", "basis": BASIS}, 'Output only new content in "story"'),
])
def test_the_app_says_where_the_answer_goes_when_the_format_does_not(kwargs, needle):
    profile = {"format_texts": _texts(quick="Short.", full="Long.", full_continue="More.")}
    assert needle in _system(profile, **kwargs)


def test_the_app_adds_no_field_line_when_the_format_names_the_field():
    profile = {"format_texts": _texts(quick='Write it all in "answer".', full_continue='Write it in "story".')}
    assert "This is QUICK. Put" not in _system(profile, "quick")
    assert "This is FULL continuing" not in _system(profile, "full", basis=BASIS)


def test_older_format_sends_its_own_rules():
    system = _system({"answer_format": "spoken-points"}, "quick", full_follows=True)
    texts = resolve_format_texts("spoken-points")
    assert split_shared(texts["shared"])[0] in system and texts["quick_core"] in system
    assert "There is no minimum length and no mandatory list" not in system


def test_format_outranks_style_length_wishes():
    system = _system({"format_texts": _texts(quick="Short."), "style": "Answer in 10 minutes."}, "quick")
    assert "when they conflict with the tier rules, the tier rules win" in system


def test_resolve_falls_back_for_an_unknown_or_deleted_format():
    assert resolve_format_texts("user:gone", []) == default_format_texts()
    assert resolve_format_texts("nonsense") == default_format_texts()
    library = [_user(quick="Mine")]
    assert resolve_format_texts("user:mine", library)["quick"] == "Mine"
    assert format_exists("user:mine", library) and format_exists(DEFAULT_FORMAT_ID)
    assert not format_exists("user:other", library)


def test_library_validation_rejects_rather_than_clips():
    assert normalize_user_formats([_user(name="  Mine  ")])[0]["name"] == "Mine"
    bad = [
        "text", [1], [_user(format_id="Bad id")], [_user(name=" ")], [_user(name="x" * 61)],
        [_user(quick="x" * (MAX_FORMAT_TEXT_CHARS + 1))], [_user(), _user()],
        [_user("one", "Same"), _user("two", "same")],
        [_user(f"id-{n}", f"Name {n}") for n in range(MAX_USER_FORMATS + 1)],
    ]
    for value in bad:
        with pytest.raises(ValueError):
            normalize_user_formats(value)


def test_load_recovers_valid_entries_from_a_damaged_library():
    assert [entry["id"] for entry in coerce_user_formats([_user("good", "Good"), {"id": "BAD"}])] == ["good"]
    assert coerce_user_formats("nope") == []


def test_settings_roundtrip_and_a_deleted_selection_falls_back(tmp_path):
    path = tmp_path / "settings.json"
    save(Settings(
        interview_profile=interview.normalize_profile({"answer_format": "user:mine"}),
        interview_answer_formats=[_user(quick="Mine")],
    ), path)
    loaded = load(path)
    assert loaded.interview_profile["answer_format"] == "user:mine"
    assert loaded.interview_answer_formats[0]["quick"] == "Mine"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["interview_answer_formats"] = []
    path.write_text(json.dumps(data), encoding="utf-8")
    assert load(path).interview_profile["answer_format"] == DEFAULT_FORMAT_ID


def test_development_prompt_fields_are_dropped_on_load(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"interview_profile": {
        "cv_text": "Synthetic", "quick_prompt": "old", "quick_prompt_template": "current",
        "full_prompt": "old", "full_prompt_template": "current", "full_mode": "legacy",
    }}), encoding="utf-8")
    profile = load(path).interview_profile
    assert profile["cv_text"] == "Synthetic"
    assert not {"quick_prompt", "full_prompt", "quick_prompt_template", "full_prompt_template"} & set(profile)


def test_normalize_rejects_bad_formats():
    with pytest.raises(interview.InterviewContextError):
        interview.normalize_profile({"answer_format": 5})
    with pytest.raises(interview.InterviewContextError):
        interview.normalize_profile({"format_texts": {"quick": "x" * (MAX_FORMAT_TEXT_CHARS + 1)}})


def test_spoken_points_is_the_default_format():
    assert DEFAULT_FORMAT_ID == "spoken-points"
    assert interview.normalize_profile({})["answer_format"] == "spoken-points"
    assert default_format_texts() == resolve_format_texts("spoken-points")
    assert default_format_texts()["quick_core"] in _system({}, "quick", full_follows=True)


def test_connected_answer_keeps_its_exact_text():
    digest = hashlib.sha256(
        "\n".join(resolve_format_texts("current")[field] for field in FORMAT_TEXT_FIELDS).encode("utf-8")
    ).hexdigest()
    assert digest == "eebd843c01b124e94feb2548d802f8a6ef712c2ab9c63aba1e81ca8192270e5c"


def _format_api(monkeypatch, **settings_over):
    from test_interview_bridge import PROFILE, _make_api

    return _make_api(monkeypatch, settings_over={
        "interview_profile": {**PROFILE, "answer_format": "user:mine"},
        "interview_answer_formats": [_user(quick="Frozen text")], **settings_over,
    })


def test_start_freezes_the_selected_texts_against_later_library_changes(monkeypatch):
    from test_interview_bridge import _begin_session

    api = _format_api(monkeypatch)
    _begin_session(api)
    api.settings.interview_answer_formats = [_user(quick="Changed later")]
    assert api._interview_profile["format_texts"]["quick"] == "Frozen text"
    assert "format_texts" not in api.get_interview_session()["session"]["profile"]


def test_profile_and_library_are_saved_in_one_write(monkeypatch):
    from test_interview_bridge import PROFILE

    api = _format_api(monkeypatch)
    writes = []
    monkeypatch.setattr(api, "_persist_settings", lambda: writes.append(1) or True)
    reply = api.set_interview_profile(
        {**PROFILE, "answer_format": "user:new", "full_mode": "standalone"}, True,
        [_user("new", "New", quick="New text")],
    )
    assert reply["ok"] and len(writes) == 1
    assert api.settings.interview_profile["answer_format"] == "user:new"
    assert api.settings.interview_profile["full_mode"] == "standalone"
    assert [entry["id"] for entry in api.settings.interview_answer_formats] == ["new"]
    assert reply["formats"][0]["quick"] == "New text"


def test_saving_without_a_library_keeps_it(monkeypatch):
    from test_interview_bridge import PROFILE

    api = _format_api(monkeypatch)
    monkeypatch.setattr(api, "_persist_settings", lambda: True)
    assert api.set_interview_profile({**PROFILE, "answer_format": "user:mine"}, True)["ok"]
    assert api.settings.interview_answer_formats[0]["quick"] == "Frozen text"


@pytest.mark.parametrize("answer_format,formats", [
    ("user:gone", []), ("nonsense", None), ("current", [{"id": "BAD"}]),
])
def test_a_selection_without_its_format_is_refused(monkeypatch, answer_format, formats):
    from test_interview_bridge import PROFILE

    api = _format_api(monkeypatch)
    monkeypatch.setattr(api, "_persist_settings", lambda: pytest.fail("must not write"))
    reply = api.set_interview_profile({**PROFILE, "answer_format": answer_format}, True, formats)
    assert reply["error"]["key"] == "error.interviewFormatInvalid"
    assert api.settings.interview_profile["answer_format"] == "user:mine"


def test_a_failed_write_rolls_the_profile_and_library_back(monkeypatch):
    from test_interview_bridge import PROFILE

    api = _format_api(monkeypatch)
    monkeypatch.setattr(api, "_persist_settings", lambda: False)
    reply = api.set_interview_profile({**PROFILE, "answer_format": "current"}, True, [])
    assert reply["ok"] is False
    assert api.settings.interview_profile["answer_format"] == "user:mine"
    assert api.settings.interview_answer_formats[0]["id"] == "mine"


def test_bootstrap_offers_the_catalog_and_the_library(monkeypatch):
    api = _format_api(monkeypatch)
    from gui.web_api import _interview_format_catalog

    assert {entry["id"] for entry in _interview_format_catalog()} == BUILTIN_IDS
    assert api.settings.interview_answer_formats


def test_by_question_format_shapes_the_answer_by_the_kind_of_question():
    texts = resolve_format_texts("by-question")
    rules, closing = split_shared(texts["shared"])
    assert "Never write one long block" in rules
    assert "A yes or no, either-or or one-fact question gets one to three sentences and no list" in rules
    assert "The answer never starts with a bullet" in rules
    assert closing.startswith("Spoken form check")
    assert "No block of text is longer than three sentences" in closing
    assert "40 to 80 words" in texts["quick_core"]
    # The continuation picks its own opening and may stay empty.
    assert "do not begin every continuation with \"For example,\"" in texts["full_continue"]
    assert "Leave \"story\" empty" in texts["full_continue"]
    for field in ("quick", "quick_core", "full"):
        assert "bridge" not in texts[field]

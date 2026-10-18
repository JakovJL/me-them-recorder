from __future__ import annotations

import json

import pytest

from templates import (
    STORE_VERSION,
    delete_template,
    empty_store,
    find_template,
    load_templates,
    load_templates_with_fallback,
    merge_local_templates,
    normalize_store,
    save_templates,
    serialize_entries,
    upsert_template,
    validate_store,
)
from transcribe.glossary import TemplateEntry


def _store(**overrides) -> dict:
    store = empty_store()
    store.update(overrides)
    return store


# ---------------------------------------------------------------- load / save


def test_load_missing_file_returns_empty_store(tmp_path):
    store = load_templates(tmp_path / "templates.json")
    assert store == empty_store()


def test_load_corrupt_json_returns_empty_store(tmp_path):
    path = tmp_path / "templates.json"
    path.write_text("{not json", encoding="utf-8")
    assert load_templates(path) == empty_store()


def test_load_non_dict_json_returns_empty_store(tmp_path):
    path = tmp_path / "templates.json"
    path.write_text("[1, 2, 3]", encoding="utf-8")
    assert load_templates(path) == empty_store()


def test_load_fallback_seeds_only_when_writable_store_is_absent(tmp_path):
    writable = tmp_path / "data" / "templates.json"
    bundled = tmp_path / "bundle" / "templates.json"
    bundled.parent.mkdir()
    bundled.write_text(
        json.dumps(_store(templates=[{"name": "Starter", "terms": ["Alpha"]}])),
        encoding="utf-8",
    )

    assert load_templates_with_fallback(writable, bundled)["templates"][0]["name"] == "Starter"

    writable.parent.mkdir()
    writable.write_text(json.dumps(empty_store()), encoding="utf-8")
    assert load_templates_with_fallback(writable, bundled) == empty_store()


def test_load_sanitizes_bad_templates_and_keeps_good_ones(tmp_path):
    path = tmp_path / "templates.json"
    path.write_text(
        json.dumps({
            "version": 1,
            "templates": [
                {"name": "Acme", "terms": ["Acme Corp", {"term": "митап", "variants": ["митинг"]}]},
                {"name": "Acme", "terms": ["dup"]},   # duplicate name -> dropped
                {"name": "", "terms": ["x"]},          # empty name -> dropped
                {"terms": ["no name"]},                  # missing name -> dropped
                "not a dict",                          # -> dropped
                {"name": "Second", "terms": "oops"},   # invalid terms -> normalized to empty
            ],
        }),
        encoding="utf-8",
    )

    store = load_templates(path)

    assert store == _store(templates=[
        {
            "name": "Acme",
            "terms": ["Acme Corp", {"term": "митап", "variants": ["митинг"]}],
        },
        {"name": "Second", "terms": []},
    ])


def test_save_round_trips_through_load(tmp_path):
    path = tmp_path / "templates.json"
    store = _store(templates=[
        {"name": "Acme kickoff", "terms": ["Acme Corp", {"term": "митап", "variants": ["митинг"]}]},
    ])

    save_templates(store, path)

    assert load_templates(path) == store


def test_save_round_trip_keeps_prompt_flag(tmp_path):
    path = tmp_path / "templates.json"
    store = _store(templates=[
        {"name": "Acme kickoff", "terms": [
            "Acme Corp",
            {"term": "митап", "variants": ["митинг"], "prompt": False},
        ]},
    ])

    save_templates(store, path)

    assert load_templates(path) == store


def test_save_writes_utf8_and_indent(tmp_path):
    path = tmp_path / "templates.json"
    save_templates(_store(templates=[{"name": "митап", "terms": ["митинг"]}]), path)

    text = path.read_text(encoding="utf-8")
    assert "митап" in text
    assert "\\u" not in text


def test_save_propagates_file_errors_after_cleanup(tmp_path):
    path = tmp_path / "missing" / "templates.json"

    with pytest.raises(OSError):
        save_templates(_store(), path)

    assert not path.with_suffix(".json.tmp").exists()


# ---------------------------------------------------------------- serialization


def test_serialize_entries_collapses_plain_terms_to_strings():
    entries = [TemplateEntry(term="Acme Corp"), TemplateEntry(term="митап", variants=("митинг",))]
    assert serialize_entries(entries) == [
        "Acme Corp",
        {"term": "митап", "variants": ["митинг"]},
    ]


def test_serialize_entries_keeps_excluded_flag():
    entries = [
        TemplateEntry(term="Acme Corp"),
        TemplateEntry(term="митап", variants=("митинг",)),
        TemplateEntry(term="Out", variants=("outt",), prompt=False),
        TemplateEntry(term="Bare", prompt=False),
    ]
    assert serialize_entries(entries) == [
        "Acme Corp",
        {"term": "митап", "variants": ["митинг"]},
        {"term": "Out", "variants": ["outt"], "prompt": False},
        {"term": "Bare", "prompt": False},
    ]


# ---------------------------------------------------------------- store ops


def test_find_template_is_casefold_insensitive():
    store = _store(templates=[{"name": "Acme", "terms": ["Acme Corp"]}])
    assert find_template(store, "acme")["name"] == "Acme"
    assert find_template(store, "  ACME  ")["name"] == "Acme"
    assert find_template(store, "missing") is None
    assert find_template(store, "") is None


def test_upsert_inserts_and_replaces_keeping_position():
    store = _store(templates=[{"name": "First", "terms": []}, {"name": "Second", "terms": []}])

    upsert_template(store, "Third", ["term"])
    assert [t["name"] for t in store["templates"]] == ["First", "Second", "Third"]

    upsert_template(store, "SECOND", ["x", {"term": "митап", "variants": ["митинг"]}])
    assert [t["name"] for t in store["templates"]] == ["First", "SECOND", "Third"]
    assert store["templates"][1] == {
        "name": "SECOND",
        "terms": ["x", {"term": "митап", "variants": ["митинг"]}],
    }


def test_upsert_normalizes_and_serializes_terms():
    store = _store()
    upsert_template(store, "Acme", [" Acme Corp ", {"term": "митап", "variants": ["митап", "митинг"]}])
    assert store["templates"][0]["terms"] == [
        "Acme Corp",
        {"term": "митап", "variants": ["митинг"]},
    ]


def test_upsert_rejects_empty_name():
    with pytest.raises(ValueError):
        upsert_template(_store(), "   ", ["term"])


def test_delete_template_removes_and_reports():
    store = _store(templates=[{"name": "Acme", "terms": []}])
    assert delete_template(store, "acme") is True
    assert store["templates"] == []
    assert delete_template(store, "acme") is False
    assert delete_template(store, "") is False


# ---------------------------------------------------------------- validation


def test_validate_store_accepts_valid_store():
    store = _store(templates=[{"name": "Acme", "terms": ["Acme Corp", {"term": "митап", "variants": ["митинг"]}]}])
    assert validate_store(store) == []


def test_validate_store_flags_shape_problems():
    assert validate_store("oops")
    assert validate_store(_store(version=99))
    assert validate_store(_store(templates="nope"))
    assert validate_store(_store(templates=[42]))


def test_validate_store_flags_name_problems():
    store = _store(templates=[
        {"name": "Acme", "terms": []},
        {"name": "acme", "terms": []},
        {"name": "", "terms": []},
        {"name": "x" * 100, "terms": []},
    ])
    problems = validate_store(store)
    assert any("дубликат" in problem for problem in problems)
    assert any("пустое имя" in problem for problem in problems)
    assert any("длиннее" in problem for problem in problems)


def test_validate_store_flags_term_problems():
    store = _store(templates=[{
        "name": "Acme",
        "terms": [
            "",
            "x" * 90,
            42,
            {"term": ""},
            {"term": "митап", "variants": "notalist"},
            {"term": "митап", "variants": [f"v{i}" for i in range(20)]},
            {"term": "митап", "variants": [42]},
        ],
    }])
    problems = validate_store(store)
    assert any("пустой термин" in problem for problem in problems)
    assert any("длиннее" in problem for problem in problems)
    assert any("строкой или словарём" in problem for problem in problems)
    assert any("term должен быть непустой строкой" in problem for problem in problems)
    assert any("variants должно быть списком" in problem for problem in problems)
    assert any("больше 8 вариантов" in problem for problem in problems)
    assert any("variants[0]: должно быть строкой" in problem for problem in problems)


def test_validate_store_flags_missing_terms():
    problems = validate_store(_store(templates=[{"name": "Acme"}]))
    assert any("terms должно быть списком" in problem for problem in problems)


# ---------------------------------------------------------------- local merge


def test_merge_local_templates_appends_local_and_returns_names():
    store = _store(templates=[{"name": "Shared", "terms": ["Alpha"]}])
    local = _store(templates=[{"name": "Personal", "terms": ["Бета"]}])

    merged, names = merge_local_templates(store, local)

    assert merged is store
    assert [t["name"] for t in store["templates"]] == ["Shared", "Personal"]
    assert names == {"personal"}


def test_merge_local_templates_local_wins_on_name_collision():
    store = _store(templates=[{"name": "QA", "terms": ["test case"]}])
    local = _store(templates=[{"name": "qa", "terms": ["тест-кейс"]}])

    merge_local_templates(store, local)

    assert [t["name"] for t in store["templates"]] == ["qa"]
    assert store["templates"][0]["terms"] == ["тест-кейс"]


def test_merge_local_templates_ignores_malformed_entries():
    store = _store(templates=[{"name": "Shared", "terms": []}])
    local = _store(templates=[
        "not a dict",
        {"terms": ["no name"]},
        {"name": "  ", "terms": ["x"]},
        {"name": "OK", "terms": ["x"]},
    ])

    merged, names = merge_local_templates(store, local)

    assert [t["name"] for t in store["templates"]] == ["Shared", "OK"]
    assert names == {"ok"}


def test_merge_local_templates_empty_local_is_noop():
    store = _store(templates=[{"name": "Shared", "terms": []}])

    merged, names = merge_local_templates(store, empty_store())

    assert [t["name"] for t in store["templates"]] == ["Shared"]
    assert names == set()

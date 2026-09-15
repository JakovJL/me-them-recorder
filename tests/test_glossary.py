from transcribe.glossary import (
    MAX_VARIANTS,
    BudgetResult,
    TemplateEntry,
    apply_entries,
    build_context_snippet,
    build_glossary_prompt,
    combine_prompt,
    entries_to_terms,
    normalize_entries,
    normalize_terms,
    prompt_budget,
)
from transcribe.types import Segment


def seg(text: str) -> Segment:
    return Segment(start=0.0, end=1.0, text=text)


def test_normalize_trims_dedups_and_drops_empty():
    assert normalize_terms(["  Naliahach ", "naliahach", "", None, 5, "Granola"]) == [
        "Naliahach",
        "Granola",
    ]


def test_normalize_caps_term_length_and_count():
    long = "x" * 80
    result = normalize_terms([long] + [f"t{i}" for i in range(300)])
    assert len(result[0]) == 80
    assert len(result) == 250


def test_normalize_rejects_non_list():
    assert normalize_terms("oops") == []
    assert normalize_terms(None) == []


def test_build_prompt_empty_when_no_terms():
    assert build_glossary_prompt([], []) == ""
    assert build_glossary_prompt(None, None) == ""


def test_build_prompt_orders_global_before_meeting():
    assert build_glossary_prompt(["Alpha"], ["Beta"]) == "Familiar terms: Alpha, Beta."


def test_build_prompt_dedups_across_lists():
    assert build_glossary_prompt(["Alpha"], ["alpha", "Beta"]) == "Familiar terms: Alpha, Beta."


def test_build_prompt_accepts_structured_entries_and_flattens_variants():
    assert build_glossary_prompt(
        ["Acme Corp", {"term": "митап", "variants": ["митинг"]}],
        [{"term": "тест-кейс", "variants": ["тест кейс"]}],
    ) == "Familiar terms: Acme Corp, митап, митинг, тест-кейс, тест кейс."


def test_build_prompt_truncates_by_chars_without_cutting_terms():
    terms = [f"term{i:03d}" for i in range(30)]
    prompt = build_glossary_prompt(terms, max_chars=40)
    assert prompt
    assert len(prompt) <= 40
    assert prompt.endswith(".")
    for piece in prompt.removeprefix("Familiar terms: ").removesuffix(".").split(", "):
        assert piece in terms


# -------------------------------------------------------------- prompt budget


def test_prompt_budget_all_terms_fit():
    result = prompt_budget(["Alpha", "Beta"])
    assert result.included == ["Alpha", "Beta"]
    assert result.excluded == []
    assert result.prompt == "Familiar terms: Alpha, Beta."
    assert result.boundaries == [("Alpha", True), ("Beta", True)]


def test_prompt_budget_empty_input():
    assert prompt_budget([]) == BudgetResult(included=[], excluded=[], prompt="", boundaries=[])


def test_prompt_budget_marks_overflow_boundary():
    result = prompt_budget(["aaaaaaaaaa", "bbbbbbbbbb", "cc"], max_chars=40)
    assert result.included == ["aaaaaaaaaa", "bbbbbbbbbb"]
    assert result.excluded == ["cc"]
    assert result.prompt == "Familiar terms: aaaaaaaaaa, bbbbbbbbbb."
    assert result.boundaries == [
        ("aaaaaaaaaa", True),
        ("bbbbbbbbbb", True),
        ("cc", False),
    ]


def test_prompt_budget_mirrors_build_prompt_with_meeting_terms():
    result = prompt_budget(["Alpha"], ["alpha", "Beta"])
    assert result.prompt == build_glossary_prompt(["Alpha"], ["alpha", "Beta"])
    assert result.included == ["Alpha", "Beta"]
    assert result.boundaries == [("Alpha", True), ("Beta", True)]


def test_prompt_budget_omits_flag_excluded_terms():
    result = prompt_budget([{"term": "Alpha"}, {"term": "Out", "prompt": False}])
    assert result.included == ["Alpha"]
    assert result.excluded == []
    assert result.boundaries == [("Alpha", True)]


def test_build_prompt_skips_excluded_entries():
    prompt = build_glossary_prompt([
        {"term": "Alpha"},
        {"term": "Secret", "prompt": False},
        "Beta",
    ])
    assert prompt == "Familiar terms: Alpha, Beta."
    assert "Secret" not in prompt
    assert "prompt" not in prompt


def test_normalize_entries_keeps_prompt_flag():
    assert normalize_entries([
        "Plain",
        {"term": "In", "prompt": True},
        {"term": "Out", "variants": ["outt"], "prompt": False},
    ]) == [
        TemplateEntry(term="Plain"),
        TemplateEntry(term="In"),
        TemplateEntry(term="Out", variants=("outt",), prompt=False),
    ]


def test_normalize_entries_treats_unknown_flag_values_as_included():
    assert normalize_entries([{"term": "A", "prompt": "no"}]) == [TemplateEntry(term="A")]


def test_entries_to_terms_skips_excluded():
    assert entries_to_terms([
        {"term": "In", "variants": ["inn"]},
        {"term": "Out", "variants": ["outt"], "prompt": False},
    ]) == ["In", "inn"]


def test_apply_entries_ignores_prompt_flag():
    segments = [seg("akme corp и аутт")]
    _, stats = apply_entries(segments, [
        {"term": "Acme", "variants": ["akme"], "prompt": False},
        {"term": "Вне", "variants": ["аутт"], "prompt": False},
    ])
    assert segments[0].text == "Acme corp и Вне"
    assert stats == {"Acme": 1, "Вне": 1}


def test_combine_prompt_prioritizes_glossary_and_bounds_context():
    assert combine_prompt("Familiar terms: Alpha.", "previous words") == (
        "Familiar terms: Alpha. previous words"
    )
    assert combine_prompt("", "previous words") == "previous words"
    assert combine_prompt("Familiar terms: Alpha.", "previous words", max_chars=25) == (
        "Familiar terms: Alpha."
    )


def test_normalize_entries_accepts_strings_and_objects():
    assert normalize_entries(["Acme Corp", {"term": "митап", "variants": ["митинг"]}]) == [
        TemplateEntry(term="Acme Corp"),
        TemplateEntry(term="митап", variants=("митинг",)),
    ]


def test_normalize_entries_trims_and_dedups_terms_casefold():
    assert normalize_entries(["  Naliahach ", "naliahach", {"term": "Granola"}]) == [
        TemplateEntry(term="Naliahach"),
        TemplateEntry(term="Granola"),
    ]


def test_normalize_entries_drops_variant_equal_to_own_term():
    assert normalize_entries([{"term": "митап", "variants": ["митап", "митинг"]}]) == [
        TemplateEntry(term="митап", variants=("митинг",)),
    ]


def test_normalize_entries_dedups_variants_casefold():
    assert normalize_entries([{"term": "митап", "variants": ["Митинг", "митинг"]}]) == [
        TemplateEntry(term="митап", variants=("Митинг",)),
    ]


def test_normalize_entries_caps_variants_per_entry():
    entries = normalize_entries([{"term": "term", "variants": [f"v{i}" for i in range(20)]}])
    assert len(entries[0].variants) == MAX_VARIANTS


def test_normalize_entries_caps_term_and_variant_length():
    entries = normalize_entries([{"term": "t" * 90, "variants": ["v" * 90]}])
    assert len(entries[0].term) == 80
    assert len(entries[0].variants[0]) == 80


def test_normalize_entries_caps_total_count():
    entries = normalize_entries([f"t{i}" for i in range(300)])
    assert len(entries) == 250


def test_normalize_entries_rejects_non_list_and_unknown_shapes():
    assert normalize_entries("oops") == []
    assert normalize_entries(None) == []
    assert normalize_entries([5, None, {"no_term": True}, {"term": ""}, {"term": 5}]) == []


def test_normalize_entries_ignores_non_list_variants():
    assert normalize_entries([{"term": "term", "variants": "notalist"}]) == [
        TemplateEntry(term="term"),
    ]


def test_entries_to_terms_flattens_canonical_and_variants():
    entries = [
        {"term": "митап", "variants": ["митинг", "mitap"]},
        "Acme Corp",
    ]
    assert entries_to_terms(entries) == ["митап", "митинг", "mitap", "Acme Corp"]


def test_entries_to_terms_dedups_across_entries():
    entries = [
        {"term": "митап", "variants": ["митинг"]},
        "митинг",
        "МИТАП",
    ]
    assert entries_to_terms(entries) == ["митап", "митинг"]


def test_entries_to_terms_caps_at_max_terms():
    entries = [{"term": f"t{i}", "variants": [f"v{i}"]} for i in range(200)]
    assert len(entries_to_terms(entries)) == 250


def test_apply_entries_rewrites_variants_to_canonical():
    segments = [seg("Обсудили митинг и снова митинг")]
    segments, stats = apply_entries(
        segments,
        [{"term": "митап", "variants": ["митинг"]}],
    )
    assert segments[0].text == "Обсудили митап и снова митап"
    assert stats == {"митап": 2}


def test_apply_entries_is_case_insensitive():
    segments = [seg("МИТИНГ Митинг митинг")]
    segments, stats = apply_entries(
        segments,
        [{"term": "митап", "variants": ["митинг"]}],
    )
    assert segments[0].text == "Митап Митап митап"
    assert stats == {"митап": 3}


def test_apply_entries_preserves_first_letter_case():
    segments = [seg("Митап и митап")]
    segments, _ = apply_entries(segments, ["митап"])
    assert segments[0].text == "Митап и митап"


def test_apply_entries_does_not_match_inside_inflected_forms():
    segments = [seg("митинги митингом митинг")]
    segments, stats = apply_entries(
        segments,
        [{"term": "митап", "variants": ["митинг"]}],
    )
    assert segments[0].text == "митинги митингом митап"
    assert stats == {"митап": 1}


def test_apply_entries_supports_multiword_terms():
    segments = [seg("acme corp построила Acme Corp")]
    segments, stats = apply_entries(segments, ["Acme Corp"])
    assert segments[0].text == "Acme Corp построила Acme Corp"
    # Only the actual change counts; the already-canonical occurrence is a no-op.
    assert stats == {"Acme Corp": 1}


def test_apply_entries_longer_candidate_wins_over_variant():
    segments = [seg("Acme Corp и Acme")]
    segments, stats = apply_entries(
        segments,
        [{"term": "Acme Corp", "variants": ["Acme"]}],
    )
    assert segments[0].text == "Acme Corp и Acme Corp"
    assert stats == {"Acme Corp": 1}


def test_apply_entries_handles_terms_with_non_word_edges():
    segments = [seg("C++11 и C++")]
    segments, stats = apply_entries(
        segments,
        [{"term": "Cpp", "variants": ["C++"]}],
    )
    # ``C++`` matches standalone but not inside ``C++11`` (word edge after ++).
    assert segments[0].text == "C++11 и Cpp"
    assert stats == {"Cpp": 1}


def test_apply_entries_mutates_dict_segments_too():
    segments = [{"start": 0.0, "text": "митинг"}]
    segments, stats = apply_entries(segments, [{"term": "митап", "variants": ["митинг"]}])
    assert segments[0]["text"] == "митап"
    assert stats == {"митап": 1}


def test_apply_entries_empty_template_is_noop():
    segments = [seg("митинг")]
    segments, stats = apply_entries(segments, [])
    assert segments[0].text == "митинг"
    assert stats == {}


def test_apply_entries_skips_non_string_text():
    segments = [{"start": 0.0, "text": None}, seg("митинг")]
    segments, stats = apply_entries(segments, [{"term": "митап", "variants": ["митинг"]}])
    assert segments[0]["text"] is None
    assert segments[1].text == "митап"
    assert stats == {"митап": 1}


def test_apply_entries_aggregates_stats_across_segments():
    segments = [seg("митинг и митинг"), seg("митинг")]
    segments, stats = apply_entries(
        segments,
        [{"term": "митап", "variants": ["митинг"]}],
    )
    assert segments[0].text == "митап и митап"
    assert segments[1].text == "митап"
    assert stats == {"митап": 3}


def test_entries_to_terms_empty_input():
    assert entries_to_terms([]) == []
    assert entries_to_terms(None) == []


def test_build_context_snippet_uses_last_two_segments_and_word_boundary():
    segments = [
        {"text": "old"},
        {"text": "second segment"},
        {"text": "third segment"},
    ]
    assert build_context_snippet(segments) == "second segment third segment"
    assert build_context_snippet(segments, max_chars=15) == "second segment"
    assert build_context_snippet([{"text": "  "}]) == ""

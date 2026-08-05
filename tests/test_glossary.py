from transcribe.glossary import (
    build_context_snippet,
    build_glossary_prompt,
    combine_prompt,
    normalize_terms,
)


def test_normalize_trims_dedups_and_drops_empty():
    assert normalize_terms(["  Naliahach ", "naliahach", "", None, 5, "Granola"]) == [
        "Naliahach",
        "Granola",
    ]


def test_normalize_caps_term_length_and_count():
    long = "x" * 80
    result = normalize_terms([long] + [f"t{i}" for i in range(100)])
    assert len(result[0]) == 80
    assert len(result) == 80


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


def test_build_prompt_truncates_by_chars_without_cutting_terms():
    terms = [f"term{i:03d}" for i in range(30)]
    prompt = build_glossary_prompt(terms, max_chars=40)
    assert prompt
    assert len(prompt) <= 40
    assert prompt.endswith(".")
    for piece in prompt.removeprefix("Familiar terms: ").removesuffix(".").split(", "):
        assert piece in terms


def test_combine_prompt_prioritizes_glossary_and_bounds_context():
    assert combine_prompt("Familiar terms: Alpha.", "previous words") == (
        "Familiar terms: Alpha. previous words"
    )
    assert combine_prompt("", "previous words") == "previous words"
    assert combine_prompt("Familiar terms: Alpha.", "previous words", max_chars=25) == (
        "Familiar terms: Alpha."
    )


def test_build_context_snippet_uses_last_two_segments_and_word_boundary():
    segments = [
        {"text": "old"},
        {"text": "second segment"},
        {"text": "third segment"},
    ]
    assert build_context_snippet(segments) == "second segment third segment"
    assert build_context_snippet(segments, max_chars=15) == "second segment"
    assert build_context_snippet([{"text": "  "}]) == ""

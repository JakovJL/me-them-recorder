from transcribe.glossary import build_glossary_prompt, normalize_terms


def test_normalize_trims_dedups_and_drops_empty():
    assert normalize_terms(["  Naliahach ", "naliahach", "", None, 5, "Granola"]) == [
        "Naliahach",
        "Granola",
    ]


def test_normalize_caps_term_length_and_count():
    long = "x" * 80
    result = normalize_terms([long] + [f"t{i}" for i in range(50)])
    assert len(result[0]) == 40
    assert len(result) == 40


def test_normalize_rejects_non_list():
    assert normalize_terms("oops") == []
    assert normalize_terms(None) == []


def test_build_prompt_empty_when_no_terms():
    assert build_glossary_prompt([], []) == ""
    assert build_glossary_prompt(None, None) == ""


def test_build_prompt_orders_global_before_meeting():
    assert build_glossary_prompt(["Alpha"], ["Beta"]) == "Alpha, Beta"


def test_build_prompt_dedups_across_lists():
    assert build_glossary_prompt(["Alpha"], ["alpha", "Beta"]) == "Alpha, Beta"


def test_build_prompt_truncates_by_chars_without_cutting_terms():
    terms = [f"term{i:03d}" for i in range(30)]
    prompt = build_glossary_prompt(terms, max_chars=40)
    assert prompt
    assert len(prompt) <= 40
    for piece in prompt.split(", "):
        assert piece in terms

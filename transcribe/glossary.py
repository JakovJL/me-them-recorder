from __future__ import annotations

MAX_TERMS = 40
MAX_TERM_CHARS = 40
MAX_PROMPT_CHARS = 240


def _clean(term: object) -> str:
    if not isinstance(term, str):
        return ""
    value = " ".join(term.split())
    if len(value) > MAX_TERM_CHARS:
        value = value[:MAX_TERM_CHARS].strip()
    return value


def normalize_terms(terms: object) -> list[str]:
    if not isinstance(terms, list):
        return []
    seen: set[str] = set()
    out: list[str] = []
    for raw in terms:
        value = _clean(raw)
        if not value:
            continue
        key = value.casefold()
        if key in seen:
            continue
        seen.add(key)
        out.append(value)
        if len(out) >= MAX_TERMS:
            break
    return out


def build_glossary_prompt(
    global_terms: object,
    meeting_terms: object = (),
    max_chars: int = MAX_PROMPT_CHARS,
) -> str:
    combined = normalize_terms(
        list(global_terms or []) + list(meeting_terms or [])
    )
    if not combined:
        return ""
    parts: list[str] = []
    length = 0
    for term in combined:
        addition = len(term) + (2 if parts else 0)
        if parts and length + addition > max_chars:
            break
        parts.append(term)
        length += addition
    return ", ".join(parts)

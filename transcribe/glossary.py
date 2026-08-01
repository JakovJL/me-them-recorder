from __future__ import annotations

MAX_TERMS = 80
MAX_TERM_CHARS = 80
MAX_PROMPT_CHARS = 1024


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
    prefix = "Familiar terms: "
    parts: list[str] = []
    for term in combined:
        candidate = prefix + ", ".join(parts + [term]) + "."
        if len(candidate) > max_chars:
            break
        parts.append(term)
    if not parts:
        return ""
    return prefix + ", ".join(parts) + "."


def combine_prompt(
    glossary_prompt: str,
    context: str,
    max_chars: int = MAX_PROMPT_CHARS,
) -> str:
    """Combine glossary priority text with a bounded rolling context."""
    glossary = (glossary_prompt or "").strip()
    context = (context or "").strip()
    if not glossary:
        return context[:max_chars]
    if not context or len(glossary) >= max_chars:
        return glossary
    available = max_chars - len(glossary) - 1
    if available <= 0:
        return glossary
    original_context = context
    context = context[:available].rstrip()
    if len(context) < len(original_context):
        if " " not in context:
            context = ""
        else:
            context = context[: context.rfind(" ")].rstrip()
    return f"{glossary} {context}" if context else glossary


def build_context_snippet(segments: list, max_chars: int = 200) -> str:
    """Build a word-boundary snippet from the last two finalized segments."""
    texts: list[str] = []
    for segment in segments[-2:]:
        if isinstance(segment, dict):
            text = segment.get("text", "")
        else:
            text = getattr(segment, "text", "")
        text = str(text or "").strip()
        if text:
            texts.append(text)
    value = " ".join(texts)
    if len(value) <= max_chars:
        return value
    clipped = value[:max_chars]
    if not clipped.endswith(" ") and " " in clipped:
        clipped = clipped[:clipped.rfind(" ")].rstrip()
    return clipped.rstrip()

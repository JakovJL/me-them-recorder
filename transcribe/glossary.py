from __future__ import annotations

import re
from dataclasses import dataclass

MAX_TERMS = 250
MAX_TERM_CHARS = 80
MAX_PROMPT_CHARS = 1024
# Alternative spellings per template entry; keeps templates predictable and
# the flattened prompt bounded.
MAX_VARIANTS = 8


@dataclass(frozen=True)
class TemplateEntry:
    """Canonical term plus alternative spellings (glossary templates).

    The canonical ``term`` is the spelling the user wants in the transcript;
    ``variants`` are other spellings to feed the engine prompt and to rewrite
    to the canonical form in the post-transcription pass. A plain-string
    template entry is the legacy form with no variants. ``prompt=False``
    keeps the entry out of the engine prompt (no prompt budget spent) while
    the deterministic post pass still rewrites its spellings.
    """

    term: str
    variants: tuple[str, ...] = ()
    prompt: bool = True


@dataclass(frozen=True)
class BudgetResult:
    """Where the ``MAX_PROMPT_CHARS`` cut line falls for one glossary list.

    ``included`` are the flattened terms inside ``prompt`` (in order),
    ``excluded`` the remainder that did not fit, and ``boundaries`` marks
    every budget-eligible term as in/out of the prompt. Entries excluded by
    their ``prompt: false`` flag appear in none of the three — the flag
    itself already says they are out.
    """

    included: list[str]
    excluded: list[str]
    prompt: str
    boundaries: list[tuple[str, bool]]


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


def normalize_entries(entries: object) -> list[TemplateEntry]:
    """Normalize a mixed list of plain strings and ``{term, variants}`` objects.

    Mirrors ``normalize_terms`` for the richer template format: trims,
    collapses whitespace, dedups by casefold, and applies the same bounds
    (``MAX_TERMS`` entries, ``MAX_TERM_CHARS`` per term/variant) plus the
    per-entry ``MAX_VARIANTS`` cap. A variant equal to its own canonical term
    is dropped; unknown shapes and empty terms are skipped. A dict entry's
    ``prompt`` key is carried through: only an explicit ``False`` excludes
    the term from the prompt, absent/true/junk stays included.
    """
    if not isinstance(entries, list):
        return []
    seen_terms: set[str] = set()
    out: list[TemplateEntry] = []
    for raw in entries:
        in_prompt = True
        if isinstance(raw, str):
            term = _clean(raw)
            raw_variants: object = ()
        elif isinstance(raw, dict):
            term = _clean(raw.get("term"))
            raw_variants = raw.get("variants")
            in_prompt = raw.get("prompt") is not False
        else:
            continue
        if not term:
            continue
        key = term.casefold()
        if key in seen_terms:
            continue
        seen_terms.add(key)
        variants: list[str] = []
        if isinstance(raw_variants, list):
            seen_variants: set[str] = set()
            for value in raw_variants:
                variant = _clean(value)
                if not variant:
                    continue
                vkey = variant.casefold()
                if vkey == key or vkey in seen_variants:
                    continue
                seen_variants.add(vkey)
                variants.append(variant)
                if len(variants) >= MAX_VARIANTS:
                    break
        out.append(TemplateEntry(term=term, variants=tuple(variants), prompt=in_prompt))
        if len(out) >= MAX_TERMS:
            break
    return out


def _replacement_pairs(entries: object) -> list[tuple[str, str]]:
    """Ordered ``(candidate, canonical)`` pairs for the post pass.

    Every candidate (canonical term + variants) maps to its canonical
    spelling. Candidates are deduplicated by casefold and sorted longest-first
    (stable), so ``Acme Corp`` always wins over the variant ``Acme`` at the
    same position and the canonical spelling is never re-matched by a shorter
    variant inside its own replacement.
    """
    pairs: list[tuple[str, str]] = []
    seen: set[str] = set()
    for entry in normalize_entries(entries):
        for candidate in (entry.term, *entry.variants):
            key = candidate.casefold()
            if key in seen:
                continue
            seen.add(key)
            pairs.append((candidate, entry.term))
    pairs.sort(key=lambda pair: len(pair[0]), reverse=True)
    return pairs


def _smart_case(matched: str, canonical: str) -> str:
    """Keep the matched text's first-letter case on the canonical spelling.

    ``Митап`` -> ``Митап``, ``митап`` -> ``митап``, ``ACME CORP`` ->
    ``Acme Corp`` (first word smart-cased, the rest canonical).
    """
    if matched and matched[0].isupper() and canonical:
        return canonical[0].upper() + canonical[1:]
    return canonical


def apply_entries(segments: list, entries: object) -> tuple[list, dict]:
    """Rewrite segment text so every term is spelled with its canonical form.

    The deterministic post-transcription pass: for each candidate (canonical
    term + variants) every occurrence is replaced with the canonical spelling.
    Matching is case-insensitive (casefold) and whole-word — a candidate never
    matches inside an inflected form (``митап`` does not match ``митапы``)
    — with Unicode-aware word edges so Cyrillic and Latin both work, and
    multi-word terms are supported. The matched text's first-letter case is
    preserved (``_smart_case``).

    Segments may be ``Segment`` objects or dicts; their ``text`` is mutated
    in place. Returns ``(segments, stats)`` where ``stats`` maps each
    canonical term to the number of replacements made. With an empty template
    or no matches this is a no-op.
    """
    pairs = _replacement_pairs(entries)
    if not pairs or not segments:
        return segments, {}
    pattern = re.compile(
        r"(?<!\w)(?:" + "|".join(re.escape(c) for c, _ in pairs) + r")(?!\w)",
        re.IGNORECASE,
    )
    canonicals = {candidate.casefold(): canonical for candidate, canonical in pairs}
    stats: dict[str, int] = {}
    for segment in segments:
        if isinstance(segment, dict):
            text = segment.get("text")
        else:
            text = getattr(segment, "text", None)
        if not isinstance(text, str):
            continue
        counts: dict[str, int] = {}

        def repl(match: "re.Match[str]") -> str:
            canonical = canonicals.get(match.group(0).casefold(), match.group(0))
            replaced = _smart_case(match.group(0), canonical)
            # Count only matches that actually change the text: an occurrence
            # already spelled canonically (or differing only in the preserved
            # first-letter case) is a no-op, not an "applied" replacement.
            if replaced != match.group(0):
                counts[canonical] = counts.get(canonical, 0) + 1
            return replaced

        new_text = pattern.sub(repl, text)
        if new_text != text:
            if isinstance(segment, dict):
                segment["text"] = new_text
            else:
                segment.text = new_text
        for term, count in counts.items():
            stats[term] = stats.get(term, 0) + count
    return segments, stats


def entries_to_terms(entries: object) -> list[str]:
    """Flatten template entries into the plain term list used by prompts/chips.

    Canonical terms and their variants are combined, deduplicated by
    casefold, and capped at ``MAX_TERMS`` — the same shape ``normalize_terms``
    produces, so a template slots into the existing glossary pipeline without
    any changes there. Entries carrying ``prompt: false`` are skipped: they
    still belong to the post pass, but spend no prompt budget.
    """
    seen: set[str] = set()
    out: list[str] = []
    for entry in normalize_entries(entries):
        if not entry.prompt:
            continue
        for value in (entry.term, *entry.variants):
            key = value.casefold()
            if key in seen:
                continue
            seen.add(key)
            out.append(value)
            if len(out) >= MAX_TERMS:
                return out
    return out


def prompt_budget(
    entries: object,
    meeting_terms: object = (),
    max_chars: int = MAX_PROMPT_CHARS,
) -> BudgetResult:
    """Simulate the greedy prompt fill and report where the cut line falls.

    Pure mirror of the fill ``build_glossary_prompt`` performs: both lists
    may hold plain strings or ``{term, variants}`` entries; flag-excluded
    entries never enter the budget. Returns the ordered IN list, the OUT
    remainder, the final prompt string (byte-identical to
    :func:`build_glossary_prompt`), and a per-term ``(term, in_prompt)``
    boundary list the editor renders as the visible budget cut.
    """
    combined = entries_to_terms(list(entries or []) + list(meeting_terms or []))
    prefix = "Familiar terms: "
    parts: list[str] = []
    for term in combined:
        candidate = prefix + ", ".join(parts + [term]) + "."
        if len(candidate) > max_chars:
            break
        parts.append(term)
    prompt = prefix + ", ".join(parts) + "." if parts else ""
    return BudgetResult(
        included=parts,
        excluded=combined[len(parts):],
        prompt=prompt,
        boundaries=[(term, True) for term in parts]
        + [(term, False) for term in combined[len(parts):]],
    )


def build_glossary_prompt(
    global_terms: object,
    meeting_terms: object = (),
    max_chars: int = MAX_PROMPT_CHARS,
) -> str:
    # Both lists may hold plain strings or {term, variants} entries (the
    # structured glossary model); flatten to the plain term list at this
    # boundary — the only place the engine prompt needs a flat shape.
    return prompt_budget(
        global_terms, meeting_terms=meeting_terms, max_chars=max_chars
    ).prompt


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

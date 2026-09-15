"""AI draft of a glossary template from a short role/topic description.

The only user input that leaves the machine is the description itself (plus
the UI language name for phrasing); no transcript, meeting, or glossary data
is ever sent. The provider response is parsed against a strict JSON schema
(the same OpenAI-compatible ``response_format`` envelope the analysis core
uses, with the same plain-JSON fallback) and sanitized through the shared
glossary normalizer, so a draft is byte-compatible with a hand-written
template. Nothing is persisted: the caller decides what to do with the list.
"""

from __future__ import annotations

import copy
import json
from typing import Any, Callable

from analysis.core import (
    AnalysisError,
    AnalysisResultError,
    _json_from_response,
    _request_validated,
)
from analysis.core import (
    UI_LANGUAGE_NAMES,  # noqa: F401  (re-exported for the bridge/tests)
)
from transcribe.glossary import (
    MAX_TERMS,
    MAX_VARIANTS,
    MAX_TERM_CHARS,
    entries_to_terms,
    normalize_entries,
)

from templates import serialize_entries

_DESCRIPTION_CAP = 500
# Default "how many terms to generate" when the caller passes nothing usable.
# The prompt budget still carries only the first ~40-70 flattened terms to
# the model; everything beyond keeps rewriting spellings through the
# deterministic post pass.
_DRAFT_DEFAULT_TARGET = 100

DraftTransport = Callable[[dict[str, Any], str], dict[str, Any]]


class DraftDescriptionError(AnalysisError):
    """The user submitted no usable description."""

    message_key = "error.draftDescriptionRequired"


class DraftProviderError(AnalysisError):
    """No provider/model is ready for draft generation."""

    message_key = "error.draftProviderNotReady"


_DRAFT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "entries": {
            "type": "array",
            "maxItems": MAX_TERMS,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "term": {"type": "string", "maxLength": MAX_TERM_CHARS},
                    "variants": {
                        "type": "array",
                        "maxItems": MAX_VARIANTS,
                        "items": {"type": "string", "maxLength": MAX_TERM_CHARS},
                    },
                },
                "required": ["term", "variants"],
            },
        },
    },
    "required": ["entries"],
}

_SYSTEM_PROMPT = (
    "You design glossaries for a meeting-transcription app. The user "
    "describes a role or meeting topic; you return the domain terms, product "
    "names, abbreviations, and proper nouns likely to be misheard or "
    "misspelled in such meetings. Each entry has the canonical spelling "
    "(`term`) and common mishearings or alternative spellings (`variants`). "
    "Terms use the script of the described domain. Respond with JSON only."
)


def _target_value(value: object) -> int:
    """Clamp the user's requested term count into the schema's bounds."""
    if value is None or isinstance(value, bool):
        return _DRAFT_DEFAULT_TARGET
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        # OverflowError: int(float('inf')) — junk falls back to the default.
        return _DRAFT_DEFAULT_TARGET
    return min(MAX_TERMS, max(10, number))


def clean_description(value: object) -> str:
    """Collapse whitespace and cap the description that leaves the machine."""
    if not isinstance(value, str):
        return ""
    text = " ".join(value.split())
    if len(text) > _DESCRIPTION_CAP:
        text = text[:_DESCRIPTION_CAP].strip()
    return text


def _payload(
    model: str,
    description: str,
    output_language: str | None,
    *,
    structured_output: bool,
    target: int = _DRAFT_DEFAULT_TARGET,
    existing_terms: object = (),
    disable_reasoning: bool = False,
    disable_thinking: bool = False,
    disable_reasoning_effort: bool = False,
    provider_options: dict[str, Any] | None = None,
) -> dict[str, Any]:
    system_prompt = (
        f"{_SYSTEM_PROMPT}\nReturn approximately {target} high-value entries."
    )
    existing = entries_to_terms(existing_terms) if existing_terms else []
    if existing:
        system_prompt = (
            f"{system_prompt}\nThe glossary already contains these terms: "
            f"{', '.join(existing)}. Return only NEW entries that are not in "
            "this list."
        )
    if output_language:
        name = UI_LANGUAGE_NAMES.get(output_language)
        if name:
            system_prompt = (
                f"{system_prompt}\nWrite term spellings the user would expect "
                f"in {name} ({output_language})."
            )
    # The schema always travels in the prompt: providers that silently ignore
    # ``response_format`` (observed on z.ai/GLM) still learn the required
    # ``{"entries": [...]}`` envelope instead of guessing the shape.
    system_prompt = (
        f"{system_prompt}\nReturn one JSON object matching this schema exactly:\n"
        f"{json.dumps(_DRAFT_SCHEMA, ensure_ascii=False, separators=(',', ':'))}"
    )
    user_prompt = f"Role or meeting topic: {description}"
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": 0.4,
        # No ``max_tokens``: reasoning models spend a fixed output budget on
        # hidden reasoning first (observed: 1.5k reasoning tokens and an
        # empty answer on GLM flash), so any app-set cap starves the actual
        # JSON. The provider's own ceiling bounds runaway output and the
        # adaptive retry answers a truncated result honestly.
    }
    if provider_options is not None:
        payload["provider"] = copy.deepcopy(provider_options)
    if structured_output:
        payload["response_format"] = {
            "type": "json_schema",
            "json_schema": {
                "name": "glossary_draft",
                "strict": True,
                "schema": _DRAFT_SCHEMA,
            },
        }
    if disable_reasoning:
        # OpenRouter's unified reasoning switch: hybrid-reasoning models
        # (DeepSeek V4 and the like) skip the hidden-reasoning pass instead
        # of burning minutes before writing any JSON. Drafting a term list
        # is a divergent task that does not need it; providers that do not
        # support the switch ignore the field.
        payload["reasoning"] = {"enabled": False}
    if disable_thinking:
        # GLM endpoints control the same thing with their own field; the
        # Custom transport strips it and retries when an endpoint rejects it.
        payload["thinking"] = {"type": "disabled"}
    if disable_reasoning_effort:
        # Groq and Cerebras mirror core._payload: qwen accepts "none" (a true
        # disable), the gpt-oss family only low/medium/high so "low"
        # minimizes the hidden pass, groq/compound has no switch and stays
        # untouched. A 400 on the field is answered by the transport's
        # strip-and-retry.
        if model.startswith("qwen"):
            payload["reasoning_effort"] = "none"
        elif not model.startswith("groq/compound"):
            payload["reasoning_effort"] = "low"
    return payload


def _entries_from_value(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, dict) or not isinstance(value.get("entries"), list):
        raise AnalysisResultError("Модель вернула черновик неверной структуры")
    return serialize_entries(normalize_entries(value["entries"]))


def _entries_from_response(response: dict[str, Any]) -> list[dict[str, Any]]:
    value, _model = _json_from_response(response)
    return _entries_from_value(value)


def _json_from_text(text: object) -> Any:
    """Parse a pasted AI answer: tolerate code fences and surrounding prose.

    Deterministic salvage in three attempts — the raw text, the block between
    the outermost ``` fences (dropping a language tag line), and the substring
    from the first ``{`` to the last ``}`` — with the last JSON error's
    position kept as the paste-back detail.
    """
    value = str(text or "").strip()
    candidates = [value]
    if "```" in value:
        first = value.index("```")
        last = value.rfind("```")
        if last > first:
            block_lines = value[first + 3: last].splitlines()
            if block_lines and not block_lines[0].lstrip().startswith(("{", "[")):
                block_lines = block_lines[1:]
            candidates.append("\n".join(block_lines))
    first_brace = value.find("{")
    last_brace = value.rfind("}")
    if 0 <= first_brace < last_brace:
        candidates.append(value[first_brace: last_brace + 1])
    detail = "no JSON found"
    for candidate in candidates:
        try:
            return json.loads(candidate)
        except json.JSONDecodeError as exc:
            detail = str(exc)
    raise AnalysisResultError(f"Модель вернула невалидный JSON: {detail}") from None


def parse_glossary_draft_text(text: object) -> list[dict[str, Any]]:
    """Parse a manually pasted external-AI answer into a draft entry list."""
    return _entries_from_value(_json_from_text(text))


def build_glossary_draft_prompt(
    description: object,
    target: object = None,
    output_language: str | None = None,
) -> str:
    """The paste-ready prompt text for the manual external-AI draft flow.

    The same instruction the API path sends (schema envelope, target count,
    language line), joined as plain text — no ``response_format`` exists
    outside an HTTP payload.
    """
    clean = clean_description(description)
    if not clean:
        raise DraftDescriptionError("Описание роли или темы обязательно")
    payload = _payload(
        "external",
        clean,
        output_language,
        structured_output=False,
        target=_target_value(target),
    )
    return "\n\n".join(
        str(message.get("content") or "")
        for message in payload["messages"]
    )


def _parse_draft_entries(response: dict[str, Any]) -> tuple[list[dict[str, Any]], str]:
    """Adapter for ``core._request_validated`` (parser returns value + model)."""
    return _entries_from_response(response), ""


def generate_glossary_draft(
    description: object,
    *,
    provider: str,
    transport: DraftTransport,
    model: str,
    api_key: str,
    base_url: str = "",
    output_language: str | None = None,
    structured_output: bool = True,
    target: object = None,
    existing: object = None,
    disable_reasoning: bool = False,
    disable_thinking: bool = False,
    disable_reasoning_effort: bool = False,
    provider_options: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Generate a template draft; returns the serialized entry list.

    ``target`` is the requested entry count (clamped to 10..MAX_TERMS; junk
    and None fall back to 100) — the model is asked for approximately that
    many entries. ``existing`` lists terms the draft already contains; the
    prompt then asks for NEW entries only (the caller merges and de-duplicates
    — first occurrence keeps its position). ``transport`` is the analysis
    provider's ``request_json``
    callable (the bridge passes OpenRouter's or Custom API's). Raises
    ``DraftDescriptionError`` for an empty description and
    ``DraftProviderError`` when no provider/model is configured;
    transport/parse failures go through the shared adaptive
    retry (``core._request_validated``): a truncated output retries with a
    compact instruction, a rejected ``response_format`` downgrades to plain
    JSON, and every adaptation is logged. Exhaustion surfaces as an
    ``AnalysisError`` subclass with a localized message key.
    """
    text = clean_description(description)
    if not text:
        raise DraftDescriptionError("Описание роли или темы обязательно")
    if not str(provider or "").strip():
        raise DraftProviderError("Провайдер черновика не выбран")
    if not str(model or "").strip():
        raise DraftProviderError("Модель черновика не выбрана")

    payload = _payload(
        model,
        text,
        output_language,
        structured_output=structured_output,
        target=_target_value(target),
        existing_terms=existing,
        disable_reasoning=disable_reasoning,
        disable_thinking=disable_thinking,
        disable_reasoning_effort=disable_reasoning_effort,
        provider_options=provider_options,
    )
    entries, _model = _request_validated(
        payload,
        api_key,
        _parse_draft_entries,
        request_json=transport,
        provider_name="Glossary draft",
    )
    return entries

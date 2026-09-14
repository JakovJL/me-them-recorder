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
    normalize_entries,
)

from templates import serialize_entries

_DESCRIPTION_CAP = 500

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
    "Prefer 5-15 high-value entries over a long generic list. Terms use the "
    "script of the described domain. Respond with JSON only."
)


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
    provider_options: dict[str, Any] | None = None,
) -> dict[str, Any]:
    system_prompt = _SYSTEM_PROMPT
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
    return payload


def _entries_from_response(response: dict[str, Any]) -> list[dict[str, Any]]:
    value, _model = _json_from_response(response)
    if not isinstance(value, dict) or not isinstance(value.get("entries"), list):
        raise AnalysisResultError("Модель вернула черновик неверной структуры")
    return serialize_entries(normalize_entries(value["entries"]))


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
    provider_options: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Generate a template draft; returns the serialized entry list.

    ``transport`` is the analysis provider's ``request_json`` callable (the
    bridge passes OpenRouter's or Custom API's). Raises ``DraftDescriptionError``
    for an empty description and ``DraftProviderError`` when no provider/model
    is configured; transport/parse failures go through the shared adaptive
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

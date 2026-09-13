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
    MAX_RETRIES,
    AnalysisError,
    AnalysisResultError,
    StructuredOutputUnsupported,
    _json_from_response,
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
    user_prompt = f"Role or meeting topic: {description}"
    if not structured_output:
        # The analysis core's plain-JSON mode: without ``response_format`` the
        # schema travels inside the prompt, otherwise the model has no way to
        # know the expected ``{"entries": [...]}`` envelope at all.
        system_prompt = (
            f"{system_prompt}\nReturn one JSON object matching this schema exactly:\n"
            f"{json.dumps(_DRAFT_SCHEMA, ensure_ascii=False, separators=(',', ':'))}"
        )
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": 0.4,
        "max_tokens": 1_500,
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


def _plain_retry(payload: dict[str, Any]) -> dict[str, Any] | None:
    """The analysis core's downgrade: schema instruction in the prompt."""
    if "response_format" not in payload:
        return None
    downgraded = dict(payload)
    downgraded.pop("response_format", None)
    schema = _DRAFT_SCHEMA
    downgraded["messages"] = list(payload["messages"])
    downgraded["messages"][-1] = {
        "role": "user",
        "content": (
            f"{payload['messages'][-1]['content']}\n"
            "Return one JSON object matching this schema exactly:\n"
            f"{json.dumps(schema, ensure_ascii=False, separators=(',', ':'))}"
        ),
    }
    return downgraded


def _entries_from_response(response: dict[str, Any]) -> list[dict[str, Any]]:
    value, _model = _json_from_response(response)
    if not isinstance(value, dict) or not isinstance(value.get("entries"), list):
        raise AnalysisResultError("Модель вернула черновик неверной структуры")
    return serialize_entries(normalize_entries(value["entries"]))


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
    is configured; any transport/parse failure surfaces as an ``AnalysisError``
    subclass with a localized message key.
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
    for attempt in range(MAX_RETRIES):
        try:
            response = transport(payload, api_key)
        except StructuredOutputUnsupported:
            downgraded = _plain_retry(payload)
            if downgraded is None:
                raise
            payload = downgraded
            continue
        try:
            return _entries_from_response(response)
        except AnalysisError as exc:
            if attempt == MAX_RETRIES - 1:
                raise AnalysisResultError(
                    f"{exc} (после {attempt + 1} попыток)"
                ) from exc
            downgraded = _plain_retry(payload)
            if downgraded is None:
                raise AnalysisResultError(str(exc)) from exc
            payload = downgraded
    raise AnalysisResultError("Провайдер не вернул корректный черновик")

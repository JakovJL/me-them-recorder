"""OpenRouter adapter for the provider-neutral analysis core."""
from __future__ import annotations

import json
import logging
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from analysis import core
from config import DEFAULT_OPENROUTER_MODEL, valid_openrouter_model_id
from transcribe.types import Segment

log = logging.getLogger(__name__)

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
OPENROUTER_MODELS_URL = "https://openrouter.ai/api/v1/models"

AnalysisCancelled = core.AnalysisCancelled
AnalysisError = core.AnalysisError
AnalysisResultError = core.AnalysisResultError
AnalysisTruncatedError = core.AnalysisTruncatedError


class AnalysisPrivacyError(AnalysisError):
    """OpenRouter rejected the request under the account data policy."""

    message_key = "error.openrouterPrivacyPolicy"

# Compatibility aliases retained for focused tests and existing internal users.
_chunk_transcript = core._chunk_transcript
_content_from_response = core._content_from_response


def _selected_model(model: str) -> str:
    value = model.strip() if isinstance(model, str) and model.strip() else DEFAULT_OPENROUTER_MODEL
    if not valid_openrouter_model_id(value):
        raise AnalysisError("Некорректный идентификатор OpenRouter-модели")
    return value


def _price_per_million(value: Any) -> float | None:
    try:
        price = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    if price < 0:
        return None
    return float(price * 1_000_000)


def list_models() -> list[dict[str, Any]]:
    """Fetch current OpenRouter models that accept and return text."""
    request = urllib.request.Request(
        OPENROUTER_MODELS_URL,
        headers={"Accept": "application/json", "X-Title": "Me/Them Recorder"},
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise AnalysisError("Не удалось загрузить список моделей OpenRouter") from exc

    entries = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(entries, list):
        raise AnalysisError("OpenRouter вернул некорректный список моделей")

    today = date.today()
    models: list[dict[str, Any]] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        model_id = str(entry.get("id") or "").strip()
        pricing = entry.get("pricing") or {}
        if not model_id or model_id == DEFAULT_OPENROUTER_MODEL or not isinstance(pricing, dict):
            continue
        prompt_price = _price_per_million(pricing.get("prompt"))
        completion_price = _price_per_million(pricing.get("completion"))
        if prompt_price is None or completion_price is None:
            continue

        supported = set(entry.get("supported_parameters") or [])
        supports_structured_output = bool({"structured_outputs", "response_format"} & supported)
        architecture = entry.get("architecture") or {}
        if not isinstance(architecture, dict):
            continue
        input_modalities = architecture.get("input_modalities")
        output_modalities = architecture.get("output_modalities")
        if isinstance(input_modalities, list) and "text" not in input_modalities:
            continue
        if isinstance(output_modalities, list) and set(output_modalities) != {"text"}:
            continue

        expiration = entry.get("expiration_date")
        if isinstance(expiration, str) and expiration:
            try:
                if date.fromisoformat(expiration[:10]) < today:
                    continue
            except ValueError:
                expiration = None
        else:
            expiration = None

        try:
            context_length = int(entry.get("context_length") or 0)
        except (TypeError, ValueError):
            context_length = 0
        models.append({
            "id": model_id,
            "name": str(entry.get("name") or model_id),
            "context_length": context_length or None,
            "expiration_date": expiration,
            "is_free": prompt_price == 0 and completion_price == 0,
            "prompt_price": prompt_price,
            "completion_price": completion_price,
            "supports_structured_output": supports_structured_output,
        })

    models.sort(key=lambda model: (
        not model["is_free"],
        model["name"].casefold(),
        model["id"].casefold(),
    ))
    return models


def _read_error(exc: urllib.error.HTTPError) -> str:
    try:
        data = json.loads(exc.read().decode("utf-8", errors="replace"))
        return str(data.get("error", {}).get("message") or "").strip()
    except (OSError, UnicodeError, json.JSONDecodeError, AttributeError):
        return ""


def _request_json(payload: dict[str, Any], api_key: str) -> dict[str, Any]:
    """POST once with bounded retries for rate limits and server failures."""
    for attempt in range(core.MAX_RETRIES):
        # The body is rebuilt per attempt: a retry may carry a modified
        # payload (e.g. the reasoning switch stripped after a 400).
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(
            OPENROUTER_URL,
            data=body,
            method="POST",
            headers={
                "Authorization": f"Bearer {api_key.strip()}",
                "Content-Type": "application/json",
                "X-Title": "Me/Them Recorder",
            },
        )
        try:
            with urllib.request.urlopen(
                request, timeout=core.request_timeout_for(payload)
            ) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            message = _read_error(exc)
            if exc.code == 401:
                raise AnalysisError("Невалидный ключ OpenRouter (401)") from exc
            privacy_failure = any(marker in message.lower() for marker in (
                "data policy",
                "privacy settings",
                "free model training",
            ))
            if exc.code == 404 and privacy_failure:
                raise AnalysisPrivacyError(
                    "Нет бесплатной модели с текущей политикой данных. "
                    "Включите разрешение на обработку данных в настройках приложения "
                    "и Free model training в Privacy Settings OpenRouter."
                ) from exc
            if (
                exc.code == 400
                and "reasoning" in payload
                and "reasoning" in message.lower()
                and attempt < core.MAX_RETRIES - 1
            ):
                # A mandatory-reasoning model rejects the disable switch:
                # strip it and retry with reasoning left on. On the last
                # attempt fall through so the real error message surfaces.
                payload = {
                    key: value for key, value in payload.items()
                    if key != "reasoning"
                }
                continue
            if exc.code not in {429, 500, 502, 503, 504} or attempt == core.MAX_RETRIES - 1:
                suffix = f": {message}" if message else ""
                raise AnalysisError(f"OpenRouter: HTTP {exc.code}{suffix}") from exc
            retry_after = exc.headers.get("Retry-After") if exc.headers else None
            try:
                delay = min(10.0, max(0.0, float(retry_after)))
            except (TypeError, ValueError):
                delay = float(2**attempt)
            time.sleep(delay)
        except urllib.error.URLError as exc:
            if attempt == core.MAX_RETRIES - 1:
                raise AnalysisError("Нет соединения с OpenRouter") from exc
            log.warning(
                "OpenRouter connection failed, retrying (%d/%d): %s",
                attempt + 1,
                core.MAX_RETRIES,
                exc.reason,
            )
            time.sleep(float(2**attempt))
        except (UnicodeError, json.JSONDecodeError) as exc:
            if attempt == core.MAX_RETRIES - 1:
                raise AnalysisError("OpenRouter вернул некорректный ответ") from exc
            log.warning(
                "OpenRouter returned invalid transport JSON, retrying (%d/%d)",
                attempt + 1,
                core.MAX_RETRIES,
            )
            time.sleep(float(2**attempt))
    raise AnalysisError("OpenRouter не ответил")


def estimate_analysis(
    segments: list[Segment],
    *,
    prompt_price: float | None = None,
    completion_price: float | None = None,
) -> dict[str, Any]:
    return core.estimate_analysis(
        segments,
        prompt_price=prompt_price,
        completion_price=completion_price,
    )


def analyze_transcript(
    segments: list[Segment],
    api_key: str,
    model: str = DEFAULT_OPENROUTER_MODEL,
    progress: Callable[[int, int], None] | None = None,
    allow_data_collection: bool = False,
    structured_output: bool = True,
    *,
    cancel: threading.Event | None = None,
    output_language: str | None = None,
    focus: dict[str, Any] | None = None,
    disable_reasoning: bool = False,
    max_chunk_chars: int = core.MAX_CHUNK_CHARS,
) -> dict[str, Any]:
    return core.analyze_transcript(
        segments,
        api_key,
        model=model,
        progress=progress,
        allow_data_collection=allow_data_collection,
        structured_output=structured_output,
        provider="openrouter",
        request_json=_request_json,
        model_validator=_selected_model,
        provider_name="OpenRouter",
        cancel=cancel,
        output_language=output_language,
        focus=focus,
        disable_reasoning=disable_reasoning,
        max_chunk_chars=max_chunk_chars,
    )


def answer_question(
    segments: list[Segment],
    api_key: str,
    question: str,
    model: str = DEFAULT_OPENROUTER_MODEL,
    history: list[dict[str, Any]] | None = None,
    progress: Callable[[int, int], None] | None = None,
    allow_data_collection: bool = False,
    structured_output: bool = True,
    *,
    cancel: threading.Event | None = None,
    max_chunk_chars: int = core.MAX_CHUNK_CHARS,
) -> dict[str, Any]:
    return core.answer_question(
        segments,
        api_key,
        question,
        model=model,
        history=history,
        progress=progress,
        allow_data_collection=allow_data_collection,
        structured_output=structured_output,
        provider="openrouter",
        request_json=_request_json,
        model_validator=_selected_model,
        provider_name="OpenRouter",
        cancel=cancel,
        max_chunk_chars=max_chunk_chars,
    )


__all__ = [
    "AnalysisCancelled",
    "AnalysisError",
    "AnalysisPrivacyError",
    "AnalysisResultError",
    "AnalysisTruncatedError",
    "analyze_transcript",
    "answer_question",
    "estimate_analysis",
    "list_models",
]

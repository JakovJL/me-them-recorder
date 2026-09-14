"""OpenAI-compatible Custom API adapter for analysis and transcript Q&A."""
from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from typing import Any

from analysis import core
from transcribe.types import Segment


class CustomApiError(core.AnalysisError):
    """Base class for localized Custom API failures."""


AnalysisCancelled = core.AnalysisCancelled

# Local servers are an explicitly supported Custom API target. A machine-wide
# proxy (VPN clients commonly install one on 127.0.0.1) would otherwise
# swallow loopback requests: urllib routes them through the proxy, which then
# drops the local destination. Remote hosts keep the system proxy, which may
# be the only route to the internet.
_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


def _urlopen(request: urllib.request.Request, timeout: float):
    """Open ``request`` directly when it targets a loopback host."""
    host = urllib.parse.urlsplit(request.full_url).hostname or ""
    if host.lower() in _LOOPBACK_HOSTS:
        return urllib.request.build_opener(
            urllib.request.ProxyHandler({})
        ).open(request, timeout=timeout)
    return urllib.request.urlopen(request, timeout=timeout)


class CustomApiUrlError(CustomApiError):
    message_key = "error.customApiInvalidUrl"


class CustomApiAuthError(CustomApiError):
    message_key = "error.customApiAuth"


class CustomApiModelsError(CustomApiError):
    message_key = "error.customApiModels"


class CustomApiEmptyModelsError(CustomApiModelsError):
    message_key = "error.customApiEmptyModels"


class CustomApiNotFoundError(CustomApiError):
    message_key = "error.customApiNotFound"


class CustomApiRateLimitError(CustomApiError):
    message_key = "error.customApiRateLimit"


class CustomApiConnectionError(CustomApiError):
    message_key = "error.customApiConnection"


class CustomApiResponseError(CustomApiError):
    message_key = "error.customApiInvalidResponse"


def normalize_base_url(value: str) -> str:
    """Validate and normalize an HTTP(S) API root such as ``.../v1``."""
    candidate = str(value or "").strip().rstrip("/")
    try:
        parsed = urllib.parse.urlsplit(candidate)
    except ValueError as exc:
        raise CustomApiUrlError("Invalid Custom API URL") from exc
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        raise CustomApiUrlError("Invalid Custom API URL")
    lowered_path = parsed.path.rstrip("/").lower()
    if lowered_path.endswith("/models") or lowered_path.endswith("/chat/completions"):
        raise CustomApiUrlError("Enter the API base URL, not a method endpoint")
    return candidate


def _headers(api_key: str, *, json_body: bool = False) -> dict[str, str]:
    headers = {"Accept": "application/json"}
    if json_body:
        headers["Content-Type"] = "application/json"
    clean_key = str(api_key or "").strip()
    if clean_key:
        headers["Authorization"] = f"Bearer {clean_key}"
    return headers


def _error_message(exc: urllib.error.HTTPError) -> str:
    try:
        payload = json.loads(exc.read().decode("utf-8", errors="replace"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return ""
    if not isinstance(payload, dict):
        return ""
    error = payload.get("error")
    if isinstance(error, dict):
        return str(error.get("message") or "").strip()
    return str(error or "").strip()


def _retry_delay(exc: urllib.error.HTTPError, attempt: int) -> float:
    retry_after = exc.headers.get("Retry-After") if exc.headers else None
    try:
        return min(10.0, max(0.0, float(retry_after)))
    except (TypeError, ValueError):
        return float(2**attempt)


def _structured_output_rejected(message: str) -> bool:
    lowered = message.lower()
    return any(
        marker in lowered
        for marker in (
            "response_format",
            "json_schema",
            "json schema",
            "structured output",
            "structured response",
        )
    ) and any(
        marker in lowered
        for marker in ("unsupported", "not support", "unknown", "invalid")
    )


def list_models(base_url: str, api_key: str = "") -> list[dict[str, str]]:
    """Return the OpenAI-compatible ``GET /models`` catalogue."""
    url = f"{normalize_base_url(base_url)}/models"
    request = urllib.request.Request(url, headers=_headers(api_key))
    for attempt in range(core.MAX_RETRIES):
        try:
            with _urlopen(request, timeout=15) as response:
                payload = json.loads(response.read().decode("utf-8"))
            break
        except urllib.error.HTTPError as exc:
            message = _error_message(exc)
            if exc.code in {401, 403}:
                raise CustomApiAuthError(message or "Custom API authentication failed") from exc
            if exc.code == 404:
                raise CustomApiNotFoundError(message or "Custom API /models not found") from exc
            if exc.code == 429 and attempt == core.MAX_RETRIES - 1:
                raise CustomApiRateLimitError(message or "Custom API rate limit") from exc
            if exc.code not in {429, 500, 502, 503, 504}:
                raise CustomApiModelsError(message or f"Custom API HTTP {exc.code}") from exc
            if attempt == core.MAX_RETRIES - 1:
                raise CustomApiModelsError(message or f"Custom API HTTP {exc.code}") from exc
            time.sleep(_retry_delay(exc, attempt))
        except urllib.error.URLError as exc:
            if attempt == core.MAX_RETRIES - 1:
                raise CustomApiConnectionError(str(exc.reason)) from exc
            time.sleep(float(2**attempt))
        except (UnicodeError, json.JSONDecodeError) as exc:
            raise CustomApiModelsError("Custom API returned invalid model JSON") from exc
    else:  # pragma: no cover - loop always returns or raises
        raise CustomApiModelsError("Custom API model request failed")

    entries = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(entries, list):
        raise CustomApiModelsError("Custom API model list has no data array")
    models: list[dict[str, str]] = []
    seen: set[str] = set()
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        model_id = str(entry.get("id") or "").strip()
        if not model_id or model_id in seen:
            continue
        seen.add(model_id)
        models.append({
            "id": model_id,
            "name": str(entry.get("name") or model_id).strip() or model_id,
        })
    models.sort(key=lambda model: (model["name"].casefold(), model["id"].casefold()))
    if not models:
        raise CustomApiEmptyModelsError("Custom API returned no selectable models")
    return models


def _request_json(
    payload: dict[str, Any],
    api_key: str,
    *,
    base_url: str,
) -> dict[str, Any]:
    """POST one Chat Completions request with bounded transport retries."""
    url = f"{normalize_base_url(base_url)}/chat/completions"
    for attempt in range(core.MAX_RETRIES):
        # The body is rebuilt per attempt: a retry may carry a modified
        # payload (e.g. the thinking field stripped after a 400).
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(
            url,
            data=body,
            method="POST",
            headers=_headers(api_key, json_body=True),
        )
        try:
            with _urlopen(
                request, timeout=core.request_timeout_for(payload)
            ) as response:
                value = json.loads(response.read().decode("utf-8"))
            if not isinstance(value, dict):
                raise CustomApiResponseError("Custom API response is not an object")
            return value
        except urllib.error.HTTPError as exc:
            message = _error_message(exc)
            if (
                exc.code in {400, 422}
                and "response_format" in payload
                and _structured_output_rejected(message)
            ):
                raise core.StructuredOutputUnsupported(message) from exc
            if (
                exc.code in {400, 422}
                and "thinking" in payload
                and "thinking" in message.lower()
                and attempt < core.MAX_RETRIES - 1
            ):
                # The endpoint does not know GLM-style reasoning switches;
                # strip the field and retry without it. On the last attempt
                # fall through so the endpoint's real message surfaces.
                payload = {
                    key: value for key, value in payload.items()
                    if key != "thinking"
                }
                continue
            if exc.code in {401, 403}:
                raise CustomApiAuthError(message or "Custom API authentication failed") from exc
            if exc.code == 404:
                raise CustomApiNotFoundError(message or "Custom API endpoint not found") from exc
            if exc.code == 429 and attempt == core.MAX_RETRIES - 1:
                raise CustomApiRateLimitError(message or "Custom API rate limit") from exc
            if exc.code not in {429, 500, 502, 503, 504}:
                raise CustomApiResponseError(message or f"Custom API HTTP {exc.code}") from exc
            if attempt == core.MAX_RETRIES - 1:
                raise CustomApiResponseError(message or f"Custom API HTTP {exc.code}") from exc
            time.sleep(_retry_delay(exc, attempt))
        except urllib.error.URLError as exc:
            if attempt == core.MAX_RETRIES - 1:
                raise CustomApiConnectionError(str(exc.reason)) from exc
            time.sleep(float(2**attempt))
        except (UnicodeError, json.JSONDecodeError) as exc:
            if attempt == core.MAX_RETRIES - 1:
                raise CustomApiResponseError("Custom API returned invalid JSON") from exc
            time.sleep(float(2**attempt))
    raise CustomApiResponseError("Custom API did not respond")


def _selected_model(value: str) -> str:
    model = str(value or "").strip()
    if not model or len(model) > 512 or any(ord(char) < 32 for char in model):
        raise CustomApiModelsError("Invalid Custom API model ID")
    return model


def analyze_transcript(
    segments: list[Segment],
    api_key: str,
    *,
    base_url: str,
    model: str,
    progress: Callable[[int, int], None] | None = None,
    cancel: threading.Event | None = None,
    output_language: str | None = None,
    focus: dict[str, Any] | None = None,
    disable_reasoning: bool = False,
) -> dict[str, Any]:
    request_json = lambda payload, key: _request_json(  # noqa: E731
        payload, key, base_url=base_url
    )
    return core.analyze_transcript(
        segments,
        api_key,
        model=model,
        progress=progress,
        structured_output=True,
        provider="custom",
        require_api_key=False,
        request_json=request_json,
        model_validator=_selected_model,
        provider_name="Custom API",
        cancel=cancel,
        output_language=output_language,
        focus=focus,
        disable_reasoning=disable_reasoning,
    )


def answer_question(
    segments: list[Segment],
    api_key: str,
    question: str,
    *,
    base_url: str,
    model: str,
    history: list[dict[str, Any]] | None = None,
    progress: Callable[[int, int], None] | None = None,
    cancel: threading.Event | None = None,
) -> dict[str, Any]:
    request_json = lambda payload, key: _request_json(  # noqa: E731
        payload, key, base_url=base_url
    )
    return core.answer_question(
        segments,
        api_key,
        question,
        model=model,
        history=history,
        progress=progress,
        structured_output=True,
        provider="custom",
        require_api_key=False,
        request_json=request_json,
        model_validator=_selected_model,
        provider_name="Custom API",
        cancel=cancel,
    )


__all__ = [
    "AnalysisCancelled",
    "CustomApiError",
    "analyze_transcript",
    "answer_question",
    "list_models",
    "normalize_base_url",
]

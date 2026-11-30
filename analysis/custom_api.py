"""OpenAI-compatible Custom API adapter for analysis and transcript Q&A."""
from __future__ import annotations

import http.client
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
# swallow local requests: urllib routes them through the proxy, which then
# drops the local destination. Remote hosts keep the system proxy, which may
# be the only route to the internet.
_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


def _is_local_host(host: str) -> bool:
    """Whether a Custom API host is a local/intranet target.

    Mirrors WinINET's ``<local>`` exemption: loopback, private-range IPs, and
    single-label intranet names must bypass the system proxy, while public
    hosts keep it.
    """
    host = (host or "").lower().strip("[]")
    if not host:
        return False
    if host in _LOOPBACK_HOSTS or "." not in host:
        return True
    try:
        import ipaddress

        return ipaddress.ip_address(host).is_private
    except ValueError:
        return False


def _urlopen(request: urllib.request.Request, timeout: float):
    """Open ``request`` directly when it targets a local/intranet host."""
    host = urllib.parse.urlsplit(request.full_url).hostname or ""
    if _is_local_host(host):
        return urllib.request.build_opener(
            urllib.request.ProxyHandler({})
        ).open(request, timeout=timeout)
    return urllib.request.urlopen(request, timeout=timeout)


def _open(
    request: urllib.request.Request,
    timeout: float,
    cancel: threading.Event | None = None,
):
    """Open one chat request; with ``cancel`` its socket closes on cancel."""
    if cancel is None:
        return _urlopen(request, timeout)
    host = urllib.parse.urlsplit(request.full_url).hostname or ""
    return core.open_url(
        request, timeout, cancel=cancel, direct=_is_local_host(host)
    )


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


# Shared with the Groq transport via the provider-neutral core; the alias
# keeps the historical private import path working.
_structured_output_rejected = core.structured_output_rejected


def _stream_rejected(message: str) -> bool:
    """True when a 400 message blames the stream/stream_options switches.

    OpenAI-compatible servers disagree on streaming support; the rejection
    names the switch it does not know ("stream_options is not supported",
    "Unknown parameter: 'stream'", OpenAI's "Unrecognized request argument
    supplied: stream_options", pydantic-style "Extra inputs are not
    permitted", "streaming is not supported for this model").
    """
    lowered = message.lower()
    return any(
        marker in lowered
        for marker in (
            "stream",
            "unknown parameter",
            "unrecognized request argument",
            "extra inputs",
        )
    ) and any(
        marker in lowered
        for marker in (
            "unsupported",
            "not support",
            "unknown",
            "invalid",
            "unexpected",
            "unrecognized",
            "not permitted",
        )
    )


def _streaming_body(payload: dict[str, Any]) -> dict[str, Any]:
    """The streaming-branch request body (never mutates the input payload)."""
    return {
        **payload,
        "stream": True,
        "stream_options": {"include_usage": True},
    }


def _decode_line(raw: Any) -> str:
    if isinstance(raw, bytes):
        return raw.decode("utf-8", errors="replace")
    return raw


def _read_stream(
    response: Any,
    on_delta: Callable[[str, str], None] | None,
    cancel: threading.Event | None,
) -> dict[str, Any]:
    """Consume one SSE chat-completion stream into the blocking response shape.

    Mirrors the OpenRouter streaming reader: reasoning and content delta
    texts are forwarded through ``on_delta`` as they arrive; the returned
    dict keeps the exact blocking-path shape so ``_usage_of``, the JSON
    extraction, and the adaptive retries in ``core._request_validated`` work
    unchanged. The cancel flag is observed between lines; ``[DONE]`` ends the
    stream; a non-dict JSON event is skipped. Custom servers report hidden
    reasoning DeepSeek-style (``delta.reasoning_content``) or as
    ``delta.reasoning`` — both map to the reasoning kind, non-empty strings
    only.
    """
    content_parts: list[str] = []
    last_model = ""
    usage: dict[str, Any] | None = None
    finish_reason = "stop"
    if cancel is not None and cancel.is_set():
        raise AnalysisCancelled()
    for raw_line in response:
        line = _decode_line(raw_line)
        # Between-lines cancel checkpoint, ahead of every skip branch: the
        # silent phase of a reasoning model (blank lines, keep-alive
        # comments, non-dict events) must honor a cancel too, not only lines
        # that carry a delta. A line whose read observed the cancel is
        # dropped — its text would be discarded by the consumer anyway.
        if cancel is not None and cancel.is_set():
            raise AnalysisCancelled()
        if not line.strip():
            continue
        if line.lstrip().startswith("{"):
            # The server ignored ``stream`` and answered a plain JSON body
            # (SSE keep-alive comments may have preceded it): degrade
            # gracefully to the blocking parse, still honoring a cancel
            # between the body's lines.
            parts = [line]
            for part in response:
                if cancel is not None and cancel.is_set():
                    raise AnalysisCancelled()
                parts.append(_decode_line(part))
            return json.loads("".join(parts))
        event = core.parse_sse_line(line)
        if event is None or not isinstance(event, dict):
            continue
        if event.get("_done"):
            break
        if event.get("error") is not None:
            # Some gateways report upstream failures as SSE error events;
            # surface the real message instead of assembling an empty
            # completion that would burn adaptive retries.
            detail = event["error"]
            message = (
                str(detail.get("message") or "").strip()
                if isinstance(detail, dict)
                else ""
            )
            raise CustomApiResponseError(
                message or "Custom API returned an error in the streaming response"
            )
        model = event.get("model")
        if isinstance(model, str) and model:
            last_model = model
        if isinstance(event.get("usage"), dict):
            usage = event["usage"]
        choices = event.get("choices")
        if not isinstance(choices, list) or not choices:
            continue
        choice = choices[0] if isinstance(choices[0], dict) else None
        if isinstance(choice, dict):
            # OpenAI-compatible servers report the finish reason on the
            # choice, not the event; the event-level fallback tolerates
            # servers that flatten it. The blocking shape (and with it the
            # adaptive length/truncation handling in core) depends on this.
            reason = choice.get("finish_reason") or event.get("finish_reason")
            if isinstance(reason, str) and reason:
                finish_reason = reason
        delta = choice.get("delta") if isinstance(choice, dict) else None
        if not isinstance(delta, dict):
            continue
        reasoning = delta.get("reasoning_content")
        if not (isinstance(reasoning, str) and reasoning):
            reasoning = delta.get("reasoning")
        if isinstance(reasoning, str) and reasoning and on_delta is not None:
            on_delta("reasoning", reasoning)
        text = delta.get("content")
        if isinstance(text, str) and text:
            content_parts.append(text)
            if on_delta is not None:
                on_delta("content", text)
    return {
        "choices": [
            {"message": {"content": "".join(content_parts)},
             "finish_reason": finish_reason}
        ],
        "model": last_model,
        **({"usage": usage} if usage is not None else {}),
    }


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
    on_delta: Callable[[str, str], None] | None = None,
    cancel: threading.Event | None = None,
) -> dict[str, Any]:
    """POST one Chat Completions request with bounded transport retries.

    The keyword-only ``on_delta``/``cancel`` pair selects the streaming
    branch: SSE chunks are consumed incrementally, reasoning/content deltas
    travel through ``on_delta(kind, text)``, and a read that fails mid-stream
    (silence past ``core.IDLE_TIMEOUT_S``, dropped connection, cut-short body)
    re-enters the same bounded retry path as a connection failure. Every
    streaming attempt begins with ``on_delta("reset", "")`` so a consumer can
    discard partial text from earlier attempts. A server that rejects the
    stream switches (HTTP 400 naming stream/stream_options/unknown parameter)
    gets exactly one automatic blocking retry. With both keyword arguments
    absent the historical blocking request runs unchanged.
    """
    url = f"{normalize_base_url(base_url)}/chat/completions"
    streaming = on_delta is not None or cancel is not None
    force_blocking = False
    for attempt in range(core.MAX_RETRIES):
        # The body is rebuilt per attempt: a retry may carry a modified
        # payload (e.g. the thinking field stripped after a 400, or the
        # stream switches dropped when the server rejected them).
        use_stream = streaming and not force_blocking
        body_payload = _streaming_body(payload) if use_stream else payload
        body = json.dumps(body_payload, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(
            url,
            data=body,
            method="POST",
            headers=_headers(api_key, json_body=True),
        )
        try:
            if not use_stream:
                with _open(
                    request, core.request_timeout_for(payload), cancel
                ) as response:
                    value = json.loads(response.read().decode("utf-8"))
                if not isinstance(value, dict):
                    raise CustomApiResponseError("Custom API response is not an object")
                return value
            try:
                if on_delta is not None:
                    # Every attempt re-streams from scratch; the reset lets a
                    # consumer discard partial text from earlier attempts
                    # instead of appending onto it.
                    on_delta("reset", "")
                with _open(request, core.IDLE_TIMEOUT_S, cancel) as response:
                    return _read_stream(response, on_delta, cancel)
            except (
                TimeoutError,
                ConnectionError,
                http.client.HTTPException,
            ) as exc:
                # Streaming read failures: the silence guard (TimeoutError),
                # a dropped TCP connection (ConnectionResetError and
                # friends), or a body cut short (IncompleteRead). Re-surface
                # them as connection failures so the shared bounded retry
                # path below handles them exactly like a dead socket.
                # (Deliberately not OSError: HTTPError must reach the status
                # handling above untouched.)
                raise urllib.error.URLError(
                    f"stream failed: {exc}"
                ) from exc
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
            if (
                use_stream
                and not force_blocking
                and exc.code == 400
                and attempt < core.MAX_RETRIES - 1
                and _stream_rejected(message)
            ):
                # The endpoint does not accept the stream switches; fall
                # back to the plain blocking request once. On the last
                # attempt fall through so the endpoint's real message
                # surfaces.
                force_blocking = True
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
            core._interruptible_sleep(_retry_delay(exc, attempt), cancel)
        except urllib.error.URLError as exc:
            if attempt == core.MAX_RETRIES - 1:
                raise CustomApiConnectionError(str(exc.reason)) from exc
            core._interruptible_sleep(float(2**attempt), cancel)
        except (UnicodeError, json.JSONDecodeError) as exc:
            if attempt == core.MAX_RETRIES - 1:
                raise CustomApiResponseError("Custom API returned invalid JSON") from exc
            core._interruptible_sleep(float(2**attempt), cancel)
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
    on_event: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    def request_json(payload: dict[str, Any], key: str) -> dict[str, Any]:
        return _request_json(
            payload, key, base_url=base_url,
            **core.stream_kwargs(on_event, cancel),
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
        on_event=on_event,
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
    on_answer: Callable[[str, bool], None] | None = None,
) -> dict[str, Any]:
    def request_json(
        payload: dict[str, Any],
        key: str,
        on_event: Callable[[dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        return _request_json(
            payload, key, base_url=base_url, **core.stream_kwargs(on_event, cancel)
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
        on_answer=on_answer,
    )


__all__ = [
    "AnalysisCancelled",
    "CustomApiError",
    "analyze_transcript",
    "answer_question",
    "list_models",
    "normalize_base_url",
]

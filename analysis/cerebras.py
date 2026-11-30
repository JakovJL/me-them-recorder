"""Cerebras adapter for the provider-neutral analysis core.

Cerebras's API is OpenAI-compatible (``https://api.cerebras.ai/v1``) and uses
its own credential (``CEREBRAS_API_KEY``). The catalog in
``config.CEREBRAS_ANALYSIS_MODELS`` carries the per-model chunk ceiling that
keeps one request inside the account's tokens-per-minute window; the transport
logs the real remaining budget from the ``x-ratelimit-*`` response headers
after every pass. Rate-limit and server-error retries additionally report
themselves through ``on_retry`` so the UI can show that the provider is making
the run wait instead of silently stalling.
"""
from __future__ import annotations

import http.client
import json
import logging
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import Any

from analysis import core
from config import DEFAULT_CEREBRAS_ANALYSIS_MODEL, USER_AGENT, cerebras_analysis_model
from transcribe.types import Segment

log = logging.getLogger(__name__)

CEREBRAS_URL = "https://api.cerebras.ai/v1/chat/completions"

AnalysisCancelled = core.AnalysisCancelled
AnalysisError = core.AnalysisError
AnalysisResultError = core.AnalysisResultError
AnalysisTruncatedError = core.AnalysisTruncatedError

_chunk_transcript = core._chunk_transcript
_content_from_response = core._content_from_response
_read_stream = core._read_stream
_structured_output_rejected = core._structured_output_rejected
_streaming_body = core._streaming_body


def _selected_model(model: str) -> str:
    value = (
        model.strip()
        if isinstance(model, str) and model.strip()
        else DEFAULT_CEREBRAS_ANALYSIS_MODEL
    )
    if cerebras_analysis_model(value) is None:
        raise AnalysisError("Некорректная модель Cerebras")
    return value


def _read_error(exc: urllib.error.HTTPError) -> str:
    try:
        data = json.loads(exc.read().decode("utf-8", errors="replace"))
        return str(data.get("error", {}).get("message") or "").strip()
    except (OSError, UnicodeError, json.JSONDecodeError, AttributeError):
        return ""


def _log_rate_limits(headers: Any, model: str) -> None:
    """Log the provider's real remaining budget after one HTTP pass."""
    if headers is None:
        return
    remaining_requests = headers.get("x-ratelimit-remaining-requests")
    remaining_tokens = headers.get("x-ratelimit-remaining-tokens")
    if remaining_requests is None and remaining_tokens is None:
        return
    log.info(
        "Cerebras rate limits remaining (%s): requests=%s tokens=%s",
        model or "unknown model",
        remaining_requests,
        remaining_tokens,
    )


def _notify_retry(
    on_retry: Callable[[dict[str, Any]], None] | None,
    attempt: int,
    delay: float,
    reason: str,
) -> None:
    if on_retry is None:
        return
    try:
        on_retry({
            "attempt": attempt,
            "total": core.MAX_RETRIES,
            "delay": delay,
            "reason": reason,
        })
    except Exception:  # noqa: BLE001
        log.exception("Cerebras retry notification failed")


def _prepare_body(
    payload: dict[str, Any],
    reasoning_effort: str | None = None,
) -> dict[str, Any]:
    """Per-attempt request body (never mutates the input payload)."""
    body = dict(payload)
    effort = str(reasoning_effort or "").strip().lower()
    if effort and "reasoning_effort" not in body:
        body["reasoning_effort"] = effort
    return body


def _request_json(
    payload: dict[str, Any],
    api_key: str,
    *,
    on_delta: Callable[[str, str], None] | None = None,
    cancel: threading.Event | None = None,
    on_retry: Callable[[dict[str, Any]], None] | None = None,
    reasoning_effort: str | None = None,
) -> dict[str, Any]:
    """POST once with bounded retries for rate limits and server failures.

    Same streaming contract as the other transports: ``on_delta``/``cancel``
    select the SSE branch, reasoning/content deltas travel through
    ``on_delta(kind, text)``, and every attempt begins with
    ``on_delta("reset", "")``. ``on_retry`` is invoked before each backoff
    sleep with ``{attempt, total, delay, reason}`` so callers can surface the
    wait. With both streaming keyword arguments absent the blocking request
    runs unchanged.
    """
    streaming = on_delta is not None or cancel is not None
    effort = reasoning_effort
    for attempt in range(core.MAX_RETRIES):
        # The body is rebuilt per attempt: a retry may carry a modified
        # payload (e.g. a rejected reasoning switch stripped after a 400).
        base = _prepare_body(payload, effort)
        body_payload = _streaming_body(base) if streaming else base
        body = json.dumps(body_payload, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(
            CEREBRAS_URL,
            data=body,
            method="POST",
            headers={
                "Authorization": f"Bearer {api_key.strip()}",
                "Content-Type": "application/json",
                "User-Agent": USER_AGENT,
            },
        )
        try:
            if not streaming:
                with core.open_url(
                    request, core.request_timeout_for(payload)
                ) as response:
                    _log_rate_limits(response.headers, str(payload.get("model") or ""))
                    return json.loads(response.read().decode("utf-8"))
            try:
                if on_delta is not None:
                    on_delta("reset", "")
                with core.open_url(
                    request, core.IDLE_TIMEOUT_S, cancel=cancel
                ) as response:
                    result = core._read_stream(
                        response, on_delta, cancel, provider_name="Cerebras"
                    )
                    _log_rate_limits(
                        response.headers, str(payload.get("model") or "")
                    )
                    return result
            except (
                TimeoutError,
                ConnectionError,
                http.client.HTTPException,
            ) as exc:
                raise urllib.error.URLError(
                    f"stream failed: {exc}"
                ) from exc
        except urllib.error.HTTPError as exc:
            message = _read_error(exc)
            if exc.code == 401:
                raise AnalysisError("Невалидный ключ Cerebras (401)") from exc
            if exc.code == 402:
                # Cerebras has no permanent free tier: the trial credits are
                # granted only after a payment method is attached, and an
                # account without active billing gets 402 on every request.
                raise AnalysisError(
                    "Cerebras: нужен активный биллинг (HTTP 402) — добавьте "
                    "способ оплаты или кредиты в консоли Cerebras"
                ) from exc
            if (
                exc.code in {400, 422}
                and "response_format" in payload
                and _structured_output_rejected(message)
            ):
                raise core.StructuredOutputUnsupported(message) from exc
            if (
                exc.code in {400, 422}
                and ("reasoning_effort" in payload or effort)
                and "reasoning_effort" in message.lower()
                and attempt < core.MAX_RETRIES - 1
            ):
                # The model does not accept the reasoning-effort switch: strip
                # it (both the payload copy and the per-attempt level, so the
                # next body does not re-add it) and retry with the model's
                # default behavior. On the last attempt fall through so the
                # real error surfaces.
                payload = {
                    key: value for key, value in payload.items()
                    if key != "reasoning_effort"
                }
                effort = None
                log.warning(
                    "Cerebras rejected reasoning_effort, stripped and retrying "
                    "(%d/%d): %s",
                    attempt + 1,
                    core.MAX_RETRIES,
                    message,
                )
                continue
            if (
                exc.code not in {429, 500, 502, 503, 504}
                or attempt == core.MAX_RETRIES - 1
            ):
                suffix = f": {message}" if message else ""
                if exc.code == 429:
                    raise AnalysisError(
                        f"Cerebras: сработал лимит запросов/токенов (HTTP 429){suffix}"
                    ) from exc
                raise AnalysisError(f"Cerebras: HTTP {exc.code}{suffix}") from exc
            retry_after = exc.headers.get("Retry-After") if exc.headers else None
            try:
                delay = min(10.0, max(0.0, float(retry_after)))
            except (TypeError, ValueError):
                delay = float(2**attempt)
            reason = "rate_limit" if exc.code == 429 else "server"
            _notify_retry(on_retry, attempt + 1, delay, reason)
            # Interview passes no on_retry: without this line a 10 s
            # Retry-After wait is invisible in the log and the trace.
            log.warning(
                "Cerebras HTTP %s, retrying in %.1f s (%d/%d)",
                exc.code,
                delay,
                attempt + 1,
                core.MAX_RETRIES,
            )
            core._interruptible_sleep(delay, cancel)
        except urllib.error.URLError as exc:
            if attempt == core.MAX_RETRIES - 1:
                raise AnalysisError("Нет соединения с Cerebras") from exc
            delay = float(2**attempt)
            _notify_retry(on_retry, attempt + 1, delay, "connection")
            log.warning(
                "Cerebras connection failed, retrying (%d/%d): %s",
                attempt + 1,
                core.MAX_RETRIES,
                exc.reason,
            )
            core._interruptible_sleep(delay, cancel)
        except (UnicodeError, json.JSONDecodeError) as exc:
            if attempt == core.MAX_RETRIES - 1:
                raise AnalysisError("Cerebras вернул некорректный ответ") from exc
            delay = float(2**attempt)
            _notify_retry(on_retry, attempt + 1, delay, "invalid_response")
            log.warning(
                "Cerebras returned invalid transport JSON, retrying (%d/%d)",
                attempt + 1,
                core.MAX_RETRIES,
            )
            core._interruptible_sleep(delay, cancel)
    raise AnalysisError("Cerebras не ответил")


def analyze_transcript(
    segments: list[Segment],
    api_key: str,
    model: str = DEFAULT_CEREBRAS_ANALYSIS_MODEL,
    progress: Callable[[int, int], None] | None = None,
    allow_data_collection: bool = False,
    structured_output: bool = True,
    *,
    cancel: threading.Event | None = None,
    output_language: str | None = None,
    focus: dict[str, Any] | None = None,
    disable_reasoning: bool = False,
    max_chunk_chars: int = core.MAX_CHUNK_CHARS,
    reasoning_effort: str | None = None,
    on_event: Callable[[dict[str, Any]], None] | None = None,
    on_retry: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    def request_json(
        payload: dict[str, Any], key: str
    ) -> dict[str, Any]:
        return _request_json(
            payload,
            key,
            on_retry=on_retry,
            reasoning_effort=reasoning_effort,
            **core.stream_kwargs(on_event, cancel),
        )

    return core.analyze_transcript(
        segments,
        api_key,
        model=model,
        progress=progress,
        allow_data_collection=allow_data_collection,
        structured_output=structured_output,
        provider="cerebras",
        request_json=request_json,
        model_validator=_selected_model,
        provider_name="Cerebras",
        cancel=cancel,
        output_language=output_language,
        focus=focus,
        disable_reasoning=disable_reasoning,
        max_chunk_chars=max_chunk_chars,
        on_event=on_event,
    )


def answer_question(
    segments: list[Segment],
    api_key: str,
    question: str,
    model: str = DEFAULT_CEREBRAS_ANALYSIS_MODEL,
    history: list[dict[str, Any]] | None = None,
    progress: Callable[[int, int], None] | None = None,
    allow_data_collection: bool = False,
    structured_output: bool = True,
    *,
    cancel: threading.Event | None = None,
    max_chunk_chars: int = core.MAX_CHUNK_CHARS,
    reasoning_effort: str | None = None,
    on_retry: Callable[[dict[str, Any]], None] | None = None,
    on_answer: Callable[[str, bool], None] | None = None,
) -> dict[str, Any]:
    def request_json(
        payload: dict[str, Any],
        key: str,
        on_event: Callable[[dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        return _request_json(
            payload,
            key,
            on_retry=on_retry,
            reasoning_effort=reasoning_effort,
            **core.stream_kwargs(on_event, cancel),
        )

    return core.answer_question(
        segments,
        api_key,
        question,
        model=model,
        history=history,
        progress=progress,
        allow_data_collection=allow_data_collection,
        structured_output=structured_output,
        provider="cerebras",
        request_json=request_json,
        model_validator=_selected_model,
        provider_name="Cerebras",
        cancel=cancel,
        max_chunk_chars=max_chunk_chars,
        on_answer=on_answer,
    )


__all__ = [
    "AnalysisCancelled",
    "AnalysisError",
    "AnalysisResultError",
    "AnalysisTruncatedError",
    "analyze_transcript",
    "answer_question",
]

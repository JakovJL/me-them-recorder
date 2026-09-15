"""Groq adapter for the provider-neutral analysis core.

Groq's API is OpenAI-compatible (``https://api.groq.com/openai/v1``) and
reuses the transcription credential (``GROQ_API_KEY``). The catalog in
``config.GROQ_ANALYSIS_MODELS`` carries the per-model chunk ceiling that
keeps one request inside the free tier's tokens-per-minute window; the
transport logs the real remaining budget from the ``X-RateLimit-*``
response headers after every pass.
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
from config import APP_VERSION, DEFAULT_GROQ_ANALYSIS_MODEL, groq_analysis_model
from transcribe.types import Segment

log = logging.getLogger(__name__)

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
# Groq's API sits behind Cloudflare, which 403s (error 1010) the bare
# python-urllib signature before the request ever reaches the API. The
# transcription engine never noticed because the official groq SDK sends
# its own User-Agent; the raw transport must do the same.
USER_AGENT = f"MeThemRecorder/{APP_VERSION}"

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
        else DEFAULT_GROQ_ANALYSIS_MODEL
    )
    if groq_analysis_model(value) is None:
        raise AnalysisError("Некорректная модель Groq")
    return value


def _read_error(exc: urllib.error.HTTPError) -> str:
    try:
        data = json.loads(exc.read().decode("utf-8", errors="replace"))
        return str(data.get("error", {}).get("message") or "").strip()
    except (OSError, UnicodeError, json.JSONDecodeError, AttributeError):
        return ""


def _log_rate_limits(headers: Any, model: str) -> None:
    """Log the provider's real remaining budget after one HTTP pass.

    Groq echoes ``X-RateLimit-Remaining-Requests``/``-Tokens`` on every
    response; these are the only honest limit numbers this app can show
    (the published tiers float), so they go to the log verbatim.
    """
    if headers is None:
        return
    remaining_requests = headers.get("x-ratelimit-remaining-requests")
    remaining_tokens = headers.get("x-ratelimit-remaining-tokens")
    if remaining_requests is None and remaining_tokens is None:
        return
    log.info(
        "Groq rate limits remaining (%s): requests=%s tokens=%s",
        model or "unknown model",
        remaining_requests,
        remaining_tokens,
    )


def _prepare_body(payload: dict[str, Any]) -> dict[str, Any]:
    """Per-attempt request body (never mutates the input payload).

    qwen reasoning models default to ``reasoning_format: "raw"``, which Groq
    rejects outright under JSON mode with a 400; ``"parsed"`` is accepted and
    routes the reasoning into ``delta.reasoning`` so the live reasoning
    phase keeps working.
    """
    body = dict(payload)
    if "response_format" in body and str(body.get("model") or "").startswith("qwen/"):
        body["reasoning_format"] = "parsed"
    return body


def _request_json(
    payload: dict[str, Any],
    api_key: str,
    *,
    on_delta: Callable[[str, str], None] | None = None,
    cancel: threading.Event | None = None,
) -> dict[str, Any]:
    """POST once with bounded retries for rate limits and server failures.

    Same streaming contract as the OpenRouter transport: the keyword-only
    ``on_delta``/``cancel`` pair selects the SSE branch, reasoning/content
    deltas travel through ``on_delta(kind, text)``, the cancel flag is
    checked between lines, a read that fails mid-stream re-enters the same
    bounded retry path as a connection failure, and every attempt begins
    with ``on_delta("reset", "")``. With both keyword arguments absent the
    blocking request runs unchanged.
    """
    streaming = on_delta is not None or cancel is not None
    for attempt in range(core.MAX_RETRIES):
        # The body is rebuilt per attempt: a retry may carry a modified
        # payload (e.g. a rejected reasoning switch stripped after a 400).
        base = _prepare_body(payload)
        body_payload = _streaming_body(base) if streaming else base
        body = json.dumps(body_payload, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(
            GROQ_URL,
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
                with urllib.request.urlopen(
                    request, timeout=core.request_timeout_for(payload)
                ) as response:
                    _log_rate_limits(response.headers, str(payload.get("model") or ""))
                    return json.loads(response.read().decode("utf-8"))
            try:
                if on_delta is not None:
                    # Every attempt re-streams from scratch; the reset lets a
                    # consumer discard partial text from earlier attempts
                    # instead of appending onto it.
                    on_delta("reset", "")
                with urllib.request.urlopen(
                    request, timeout=core.IDLE_TIMEOUT_S
                ) as response:
                    result = core._read_stream(
                        response, on_delta, cancel, provider_name="Groq"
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
                # Streaming read failures: the silence guard (TimeoutError),
                # a dropped TLS/TCP connection, or a body cut short
                # (IncompleteRead). Re-surface them as connection failures so
                # the shared bounded retry path below handles them exactly
                # like a dead socket. (Deliberately not OSError: HTTPError
                # must reach the status handling above untouched.)
                raise urllib.error.URLError(
                    f"stream failed: {exc}"
                ) from exc
        except urllib.error.HTTPError as exc:
            message = _read_error(exc)
            if exc.code == 401:
                raise AnalysisError("Невалидный ключ Groq (401)") from exc
            if (
                exc.code in {400, 422}
                and "response_format" in payload
                and _structured_output_rejected(message)
            ):
                # The model rejected structured output: the core's
                # plain-JSON downgrade takes over.
                raise core.StructuredOutputUnsupported(message) from exc
            if (
                exc.code in {400, 422}
                and "reasoning_effort" in payload
                and "reasoning_effort" in message.lower()
                and attempt < core.MAX_RETRIES - 1
            ):
                # The model does not accept the reasoning-effort switch:
                # strip it and retry with the model's default behavior. On
                # the last attempt fall through so the real error surfaces.
                payload = {
                    key: value for key, value in payload.items()
                    if key != "reasoning_effort"
                }
                log.warning(
                    "Groq rejected reasoning_effort, stripped and retrying "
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
                        f"Groq: сработал лимит запросов/токенов (HTTP 429){suffix}"
                    ) from exc
                raise AnalysisError(f"Groq: HTTP {exc.code}{suffix}") from exc
            retry_after = exc.headers.get("Retry-After") if exc.headers else None
            try:
                delay = min(10.0, max(0.0, float(retry_after)))
            except (TypeError, ValueError):
                delay = float(2**attempt)
            time.sleep(delay)
        except urllib.error.URLError as exc:
            if attempt == core.MAX_RETRIES - 1:
                raise AnalysisError("Нет соединения с Groq") from exc
            log.warning(
                "Groq connection failed, retrying (%d/%d): %s",
                attempt + 1,
                core.MAX_RETRIES,
                exc.reason,
            )
            time.sleep(float(2**attempt))
        except (UnicodeError, json.JSONDecodeError) as exc:
            if attempt == core.MAX_RETRIES - 1:
                raise AnalysisError("Groq вернул некорректный ответ") from exc
            log.warning(
                "Groq returned invalid transport JSON, retrying (%d/%d)",
                attempt + 1,
                core.MAX_RETRIES,
            )
            time.sleep(float(2**attempt))
    raise AnalysisError("Groq не ответил")


def analyze_transcript(
    segments: list[Segment],
    api_key: str,
    model: str = DEFAULT_GROQ_ANALYSIS_MODEL,
    progress: Callable[[int, int], None] | None = None,
    allow_data_collection: bool = False,
    structured_output: bool = True,
    *,
    cancel: threading.Event | None = None,
    output_language: str | None = None,
    focus: dict[str, Any] | None = None,
    disable_reasoning: bool = False,
    max_chunk_chars: int = core.MAX_CHUNK_CHARS,
    on_event: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    request_json: Callable[[dict[str, Any], str], dict[str, Any]] = _request_json
    if on_event is not None:
        def request_json(
            payload: dict[str, Any], key: str
        ) -> dict[str, Any]:
            return _request_json(
                payload,
                key,
                on_delta=lambda kind, text: on_event({"type": kind, "text": text}),
                cancel=cancel,
            )

    return core.analyze_transcript(
        segments,
        api_key,
        model=model,
        progress=progress,
        allow_data_collection=allow_data_collection,
        structured_output=structured_output,
        provider="groq",
        request_json=request_json,
        model_validator=_selected_model,
        provider_name="Groq",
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
    model: str = DEFAULT_GROQ_ANALYSIS_MODEL,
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
        provider="groq",
        request_json=_request_json,
        model_validator=_selected_model,
        provider_name="Groq",
        cancel=cancel,
        max_chunk_chars=max_chunk_chars,
    )


__all__ = [
    "AnalysisCancelled",
    "AnalysisError",
    "AnalysisResultError",
    "AnalysisTruncatedError",
    "analyze_transcript",
    "answer_question",
]

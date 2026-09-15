"""Cerebras analysis transport and bridge wiring.

All network access is faked by monkeypatching ``urllib.request.urlopen`` — the
same pattern as the Groq transport tests. The provider-specific facts under
test: the effort level passed when reasoning stays on, the per-model disable
switch (qwen accepts "none", gpt-oss-120b only low/medium/high), the 429 retry
callback that drives the visible "retrying" status, the structured-output
downgrade, and the ``x-ratelimit-*`` logging.
"""
from __future__ import annotations

import json
import logging
import queue
import threading
import urllib.error
import urllib.request

import pytest

from analysis import cerebras, core
from transcribe.types import Segment


def _sse(event: dict) -> bytes:
    return ("data: " + json.dumps(event) + "\n").encode("utf-8")


class FakeStreamResponse:
    def __init__(self, lines: list[bytes], headers: dict | None = None):
        self._lines = list(lines)
        self._index = 0
        self.headers = headers or {}

    def __iter__(self):
        return self

    def __next__(self):
        if self._index >= len(self._lines):
            raise StopIteration
        line = self._lines[self._index]
        self._index += 1
        return line

    def read(self):
        data = b"".join(self._lines[self._index:])
        self._index = len(self._lines)
        return data

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class ReadOnlyResponse:
    def __init__(self, body: bytes, headers: dict | None = None):
        self._body = body
        self.headers = headers or {}

    def read(self):
        return self._body

    def __iter__(self):
        raise AssertionError("blocking path must not iterate lines")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def _http_error(code: int, message: str, headers: dict | None = None):
    exc = urllib.error.HTTPError(
        cerebras.CEREBRAS_URL, code, message, hdrs=headers or {}, fp=None
    )
    error_json = json.dumps({"error": {"message": message}}).encode("utf-8")
    exc.read = lambda: error_json
    exc.headers = headers or {}
    return exc


def _blocking_body(payload: dict) -> bytes:
    return json.dumps(payload).encode("utf-8")


def _ok_response() -> dict:
    return {
        "choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}],
        "model": "qwen-3.8-27b",
    }


def _install_urlopen(monkeypatch, responses):
    calls: list[dict] = []
    pending = list(responses)

    def fake_urlopen(request, timeout=None):
        body = json.loads(request.data.decode("utf-8"))
        calls.append({
            "payload": body,
            "timeout": timeout,
            "headers": dict(request.headers),
        })
        outcome = pending.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    return calls


# ---------------------------------------------------------------------------
# Payload shaping
# ---------------------------------------------------------------------------


def test_requests_carry_an_app_user_agent(monkeypatch):
    calls = _install_urlopen(
        monkeypatch, [ReadOnlyResponse(_blocking_body(_ok_response()))]
    )
    cerebras._request_json({"model": "qwen-3.8-27b", "messages": []}, "key")
    assert calls[0]["headers"].get("User-agent", "").startswith("MeThemRecorder/")


def test_reasoning_effort_level_is_sent_when_provided(monkeypatch):
    calls = _install_urlopen(
        monkeypatch, [ReadOnlyResponse(_blocking_body(_ok_response()))]
    )
    cerebras._request_json(
        {"model": "qwen-3.8-27b", "messages": []},
        "key",
        reasoning_effort="high",
    )
    assert calls[0]["payload"]["reasoning_effort"] == "high"


def test_no_reasoning_effort_without_a_choice(monkeypatch):
    calls = _install_urlopen(
        monkeypatch, [ReadOnlyResponse(_blocking_body(_ok_response()))]
    )
    cerebras._request_json({"model": "qwen-3.8-27b", "messages": []}, "key")
    assert "reasoning_effort" not in calls[0]["payload"]


def test_reasoning_effort_disable_switch_per_model():
    from analysis.core import _payload

    qwen = _payload("qwen-3.8-27b", "p", reasoning_field="reasoning_effort")
    assert qwen["reasoning_effort"] == "none"
    gptoss = _payload("gpt-oss-120b", "p", reasoning_field="reasoning_effort")
    assert gptoss["reasoning_effort"] == "low"
    # No switch at all when reasoning stays enabled.
    assert "reasoning_effort" not in _payload("qwen-3.8-27b", "p")


def test_reasoning_disable_fields_map_cerebras_to_reasoning_effort():
    assert core.REASONING_DISABLE_FIELDS["cerebras"] == "reasoning_effort"


def test_reasoning_effort_400_is_stripped_and_retried(monkeypatch):
    calls = _install_urlopen(monkeypatch, [
        _http_error(400, "reasoning_effort is not supported by this model"),
        ReadOnlyResponse(_blocking_body(_ok_response())),
    ])
    result = cerebras._request_json(
        {"model": "gpt-oss-120b", "messages": [], "reasoning_effort": "high"},
        "key",
    )
    assert result["choices"][0]["message"]["content"] == "ok"
    assert "reasoning_effort" in calls[0]["payload"]
    assert "reasoning_effort" not in calls[1]["payload"]


def test_reasoning_effort_400_strips_the_level_kwarg_too(monkeypatch):
    # The bridge passes the chosen level as the ``reasoning_effort`` kwarg
    # (the payload itself has no field), so the strip-and-retry must clear
    # both the payload copy and the per-attempt level.
    calls = _install_urlopen(monkeypatch, [
        _http_error(400, "reasoning_effort is not supported by this model"),
        ReadOnlyResponse(_blocking_body(_ok_response())),
    ])
    result = cerebras._request_json(
        {"model": "gpt-oss-120b", "messages": []},
        "key",
        reasoning_effort="high",
    )
    assert result["choices"][0]["message"]["content"] == "ok"
    assert calls[0]["payload"]["reasoning_effort"] == "high"
    assert "reasoning_effort" not in calls[1]["payload"]


# ---------------------------------------------------------------------------
# HTTP status handling and the visible retry signal
# ---------------------------------------------------------------------------


def test_429_reports_retry_and_recovers(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda seconds: None)
    retries: list[dict] = []
    _install_urlopen(monkeypatch, [
        _http_error(429, "rate limit exceeded", headers={"Retry-After": "3"}),
        ReadOnlyResponse(_blocking_body(_ok_response())),
    ])
    result = cerebras._request_json(
        {"model": "gpt-oss-120b", "messages": []},
        "key",
        on_retry=lambda info: retries.append(info),
    )
    assert result["choices"][0]["message"]["content"] == "ok"
    assert len(retries) == 1
    assert retries[0]["attempt"] == 1
    assert retries[0]["total"] == core.MAX_RETRIES
    assert retries[0]["delay"] == 3.0
    assert retries[0]["reason"] == "rate_limit"


def test_401_maps_to_invalid_key(monkeypatch):
    _install_urlopen(monkeypatch, [_http_error(401, "invalid api key")])
    with pytest.raises(cerebras.AnalysisError, match="401"):
        cerebras._request_json({"model": "qwen-3.8-27b", "messages": []}, "key")


def test_402_names_the_billing_requirement(monkeypatch):
    _install_urlopen(monkeypatch, [_http_error(402, "payment required")])
    with pytest.raises(cerebras.AnalysisError, match="биллинг.*402"):
        cerebras._request_json({"model": "qwen-3.8-27b", "messages": []}, "key")


def test_persistent_429_names_the_rate_limit(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda seconds: None)
    _install_urlopen(
        monkeypatch,
        [_http_error(429, "rate limit exceeded") for _ in range(core.MAX_RETRIES)],
    )
    with pytest.raises(cerebras.AnalysisError, match="429"):
        cerebras._request_json({"model": "qwen-3.8-27b", "messages": []}, "key")


def test_structured_output_rejection_raises_downgrade_signal(monkeypatch):
    _install_urlopen(monkeypatch, [
        _http_error(400, "response_format json_schema is not supported")
    ])
    with pytest.raises(core.StructuredOutputUnsupported):
        cerebras._request_json(
            {
                "model": "qwen-3.8-27b",
                "messages": [],
                "response_format": {"type": "json_schema"},
            },
            "key",
        )


# ---------------------------------------------------------------------------
# Streaming and rate-limit logging
# ---------------------------------------------------------------------------


def test_stream_assembles_content_and_reports_usage(monkeypatch):
    lines = [
        _sse({"choices": [{"delta": {"reasoning": "Hmm"}}]}),
        _sse({"choices": [{"delta": {"content": "Hi"}}]}),
        _sse({"choices": [{"delta": {}, "finish_reason": "stop"}],
              "usage": {"prompt_tokens": 5, "completion_tokens": 2,
                        "total_tokens": 7}}),
        b"data: [DONE]\n",
    ]
    calls = _install_urlopen(monkeypatch, [FakeStreamResponse(lines)])
    deltas: list[tuple[str, str]] = []
    result = cerebras._request_json(
        {"model": "qwen-3.8-27b", "messages": []},
        "key",
        on_delta=lambda kind, text: deltas.append((kind, text)),
    )
    assert deltas == [("reset", ""), ("reasoning", "Hmm"), ("content", "Hi")]
    assert result["choices"][0]["message"]["content"] == "Hi"
    assert result["usage"]["total_tokens"] == 7
    assert calls[0]["payload"]["stream"] is True
    assert calls[0]["timeout"] == core.IDLE_TIMEOUT_S


def test_rate_limit_headers_are_logged(monkeypatch, caplog):
    response = ReadOnlyResponse(
        _blocking_body(_ok_response()),
        headers={
            "x-ratelimit-remaining-requests": "41",
            "x-ratelimit-remaining-tokens": "69000",
        },
    )
    _install_urlopen(monkeypatch, [response])
    with caplog.at_level(logging.INFO, logger="analysis.cerebras"):
        cerebras._request_json({"model": "qwen-3.8-27b", "messages": []}, "key")
    assert "requests=41" in caplog.text
    assert "tokens=69000" in caplog.text


# ---------------------------------------------------------------------------
# analyze_transcript wrapper
# ---------------------------------------------------------------------------


def test_analyze_transcript_defaults_to_qwen(monkeypatch):
    response = ReadOnlyResponse(_blocking_body({
        "choices": [{
            "message": {"content": json.dumps({"summary": "s", "icon": "mic"})},
            "finish_reason": "stop",
        }],
        "model": "qwen-3.8-27b",
    }))
    calls = _install_urlopen(monkeypatch, [response])
    segments = [Segment(0.0, 1.0, "hello", speaker="me", language="en")]
    result = cerebras.analyze_transcript(segments, "key")
    assert result["provider"] == "cerebras"
    assert result["requested_model"] == "qwen-3.8-27b"
    assert calls[0]["payload"]["model"] == "qwen-3.8-27b"


def test_analyze_transcript_rejects_unknown_model():
    segments = [Segment(0.0, 1.0, "hello", speaker="me")]
    with pytest.raises(cerebras.AnalysisError):
        cerebras.analyze_transcript(segments, "key", model="not-a-cerebras-model")


# ---------------------------------------------------------------------------
# Bridge wiring
# ---------------------------------------------------------------------------


def _make_api():
    from gui.web_api import WebApi
    from settings import Settings

    api = WebApi.__new__(WebApi)
    api.settings = Settings()
    api.session = None
    api._events = queue.Queue()
    api._transcribing = False
    api._analyzing = False
    api._asking_question = False
    api._custom_api_key = ""
    api._openrouter_key = ""
    api._groq_key = ""
    api._cerebras_key = ""
    api._custom_models_cache = None
    return api


def test_set_analysis_provider_accepts_cerebras():
    api = _make_api()
    r = api.set_analysis_provider("cerebras")
    assert r["ok"] is True
    assert api.settings.analysis_provider == "cerebras"


def test_set_cerebras_analysis_model_validates_against_catalog():
    api = _make_api()
    ok = api.set_cerebras_analysis_model("gpt-oss-120b")
    assert ok["ok"] is True
    assert api.settings.cerebras_model == "gpt-oss-120b"
    bad = api.set_cerebras_analysis_model("llama3.1-8b")
    assert bad["ok"] is False
    assert api.settings.cerebras_model == "gpt-oss-120b"


def test_set_cerebras_reasoning_effort_validates():
    api = _make_api()
    for value in ("low", "medium", "high"):
        r = api.set_cerebras_reasoning_effort(value)
        assert r["ok"] is True
        assert api.settings.cerebras_reasoning_effort == value
    bad = api.set_cerebras_reasoning_effort("max")
    assert bad["ok"] is False
    assert api.settings.cerebras_reasoning_effort == "high"


def test_cerebras_chunk_cap_comes_from_the_catalog():
    api = _make_api()
    assert api._resolve_chunk_cap("cerebras", "qwen-3.8-27b") == 24000
    assert api._resolve_chunk_cap("cerebras", "gpt-oss-120b") == 12000


def test_cerebras_model_name_resolution_uses_the_catalog():
    api = _make_api()
    assert (
        api._resolve_analysis_model_name("cerebras", "qwen-3.8-27b")
        == "Qwen 3.8 27B"
    )
    assert api._resolve_analysis_model_name("cerebras", "nope") == "nope"


def test_cerebras_draft_readiness_follows_the_key():
    api = _make_api()
    api.settings.analysis_provider = "cerebras"
    assert api._glossary_draft_readiness() == ("cerebras", False)
    api._cerebras_key = "csk_key"
    assert api._glossary_draft_readiness() == ("cerebras", True)


def test_cerebras_estimate_uses_catalog_prices():
    api = _make_api()
    api.settings.analysis_provider = "cerebras"
    api._last_segments = [Segment(0.0, 1.0, "hello", speaker="me")]

    result = api.get_analysis_estimate()

    assert result["ok"] is True
    estimate = result["estimate"]
    assert estimate["provider"] == "cerebras"
    assert estimate["model"] == "qwen-3.8-27b"
    assert estimate["cost_usd"]["known"] is True
    # Catalog prices are USD per one million tokens, like the estimate's
    # contract: a per-token mixup would understate this by 1e6.
    assert estimate["cost_usd"]["high"] > 0.001


def test_settings_load_normalizes_unknown_cerebras_model(tmp_path):
    from settings import load

    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps({"cerebras_model": "removed-model"}),
        encoding="utf-8",
    )
    assert load(path).cerebras_model == "qwen-3.8-27b"
    path.write_text(
        json.dumps({
            "cerebras_model": "gpt-oss-120b",
            "cerebras_reasoning_effort": "weird",
        }),
        encoding="utf-8",
    )
    loaded = load(path)
    assert loaded.cerebras_model == "gpt-oss-120b"
    assert loaded.cerebras_reasoning_effort == "medium"


def test_analyze_transcript_passes_effort_and_reports_retry(monkeypatch):
    from conftest import ImmediateThread
    import analysis.cerebras as cerebras_module
    from gui.web_api import WebApi

    monkeypatch.setattr(
        "gui.web_api.threading.Thread", ImmediateThread
    )

    api = WebApi.__new__(WebApi)
    from settings import Settings

    api.settings = Settings()
    api.settings.analysis_provider = "cerebras"
    api.settings.cerebras_reasoning_effort = "high"
    api.settings.auto_save_analysis = False
    api.session = None
    api._events = queue.Queue()
    api._transcribe_state_lock = threading.Lock()
    api._output_lock = threading.Lock()
    api._content_gen = 0
    api._transcribing = False
    api._analyzing = False
    api._analysis_state = "idle"
    api._analysis_error = ""
    api._last_analysis = None
    api._analysis_job_gen = 0
    api._last_segments = [Segment(0, 1, "Текст", speaker="me")]
    api._last_stem = "meeting"
    api._cerebras_key = "csk_key"

    captured: dict = {}

    def fake_analysis(segments, key, **kwargs):
        captured.update(kwargs)
        captured["key"] = key
        kwargs["on_retry"]({
            "attempt": 1,
            "total": core.MAX_RETRIES,
            "delay": 2.0,
            "reason": "rate_limit",
        })
        return {
            "provider": "cerebras",
            "model": kwargs.get("model") or "qwen-3.8-27b",
            "summary": "s",
            "parts": 1,
            "usage": {},
        }

    monkeypatch.setattr(cerebras_module, "analyze_transcript", fake_analysis)

    result = api.analyze_transcript()

    assert result == {"ok": True}
    assert captured["reasoning_effort"] == "high"
    assert captured["max_chunk_chars"] == 24000
    assert captured["key"] == "csk_key"
    statuses = [
        event["payload"]
        for event in api.poll()
        if event["kind"] == "status"
    ]
    assert any(
        payload["key"] == "status.analysisRateLimited"
        and payload["params"]["seconds"] == 2.0
        for payload in statuses
    )

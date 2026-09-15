"""Groq analysis transport: payload shaping, retries, downgrade, streaming.

All network access is faked by monkeypatching ``urllib.request.urlopen`` —
the same pattern as the OpenRouter streaming tests. The provider-specific
facts under test: the qwen ``reasoning_format`` guard for JSON mode, the
per-family ``reasoning_effort`` disable switch, the 400 strip-and-retry,
the structured-output downgrade, and the ``X-RateLimit-*`` logging.
"""
from __future__ import annotations

import json
import logging
import queue
import urllib.error
import urllib.request

import pytest

from analysis import core, groq
from transcribe.types import Segment


def _sse(event: dict) -> bytes:
    return ("data: " + json.dumps(event) + "\n").encode("utf-8")


class FakeStreamResponse:
    """A urlopen response that yields byte lines and supports ``read()``."""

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
    """A blocking-path response: only ``read()`` exists."""

    def __init__(self, body: bytes, headers: dict | None = None):
        self._body = body
        self.headers = headers or {}

    def read(self):
        return self._body

    def __iter__(self):
        raise AssertionError("legacy blocking path must not iterate lines")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def _http_error(code: int, message: str, headers: dict | None = None):
    exc = urllib.error.HTTPError(
        groq.GROQ_URL, code, message, hdrs=headers or {}, fp=None
    )
    # HTTPError.read() pulls from fp; give it a JSON body like the real wire.
    exc.fp = None
    error_json = json.dumps({"error": {"message": message}}).encode("utf-8")
    exc.read = lambda: error_json
    exc.headers = headers or {}
    return exc


def _blocking_body(payload: dict) -> bytes:
    return json.dumps(payload).encode("utf-8")


def _ok_response() -> dict:
    return {
        "choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}],
        "model": "groq/compound",
    }


def _install_urlopen(monkeypatch, responses):
    calls: list[dict] = []
    queue = list(responses)

    def fake_urlopen(request, timeout=None):
        body = json.loads(request.data.decode("utf-8"))
        calls.append({
            "payload": body,
            "timeout": timeout,
            "headers": dict(request.headers),
        })
        outcome = queue.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    return calls


# ---------------------------------------------------------------------------
# Payload shaping
# ---------------------------------------------------------------------------


def test_requests_carry_an_app_user_agent(monkeypatch):
    # Groq's Cloudflare 403s the bare python-urllib signature (error 1010)
    # before the request reaches the API — the UA header is load-bearing.
    calls = _install_urlopen(
        monkeypatch, [ReadOnlyResponse(_blocking_body(_ok_response()))]
    )
    groq._request_json({"model": "groq/compound", "messages": []}, "key")
    assert calls[0]["headers"].get("User-agent", "").startswith("MeThemRecorder/")


def test_qwen_json_mode_gets_reasoning_format_parsed(monkeypatch):
    calls = _install_urlopen(
        monkeypatch, [ReadOnlyResponse(_blocking_body(_ok_response()))]
    )
    groq._request_json(
        {
            "model": "qwen/qwen3.8-27b",
            "messages": [],
            "response_format": {"type": "json_schema"},
        },
        "key",
    )
    body = calls[0]["payload"]
    assert body["reasoning_format"] == "parsed"


def test_compound_and_gpt_oss_do_not_get_reasoning_format(monkeypatch):
    for model in ("groq/compound", "openai/gpt-oss-120b"):
        calls = _install_urlopen(
            monkeypatch, [ReadOnlyResponse(_blocking_body(_ok_response()))]
        )
        groq._request_json(
            {
                "model": model,
                "messages": [],
                "response_format": {"type": "json_schema"},
            },
            "key",
        )
        assert "reasoning_format" not in calls[0]["payload"]


def test_reasoning_effort_disable_switch_per_family():
    from analysis.core import _payload

    qwen = _payload(
        "qwen/qwen3.8-27b", "p", reasoning_field="reasoning_effort"
    )
    assert qwen["reasoning_effort"] == "none"
    gptoss = _payload(
        "openai/gpt-oss-120b", "p", reasoning_field="reasoning_effort"
    )
    assert gptoss["reasoning_effort"] == "low"
    compound = _payload(
        "groq/compound", "p", reasoning_field="reasoning_effort"
    )
    assert "reasoning_effort" not in compound
    # No switch at all when reasoning stays enabled.
    assert "reasoning_effort" not in _payload("qwen/qwen3.8-27b", "p")


def test_reasoning_disable_fields_map_groq_to_reasoning_effort():
    assert core.REASONING_DISABLE_FIELDS["groq"] == "reasoning_effort"
    assert core.REASONING_DISABLE_FIELDS["openrouter"] == "reasoning"
    assert core.REASONING_DISABLE_FIELDS["custom"] == "thinking"


# ---------------------------------------------------------------------------
# HTTP status handling
# ---------------------------------------------------------------------------


def test_reasoning_effort_400_is_stripped_and_retried(monkeypatch):
    calls = _install_urlopen(monkeypatch, [
        _http_error(400, "reasoning_effort is not supported by this model"),
        ReadOnlyResponse(_blocking_body(_ok_response())),
    ])
    result = groq._request_json(
        {
            "model": "groq/compound",
            "messages": [],
            "reasoning_effort": "low",
        },
        "key",
    )
    assert result["choices"][0]["message"]["content"] == "ok"
    assert "reasoning_effort" in calls[0]["payload"]
    assert "reasoning_effort" not in calls[1]["payload"]


def test_401_maps_to_invalid_key(monkeypatch):
    _install_urlopen(monkeypatch, [_http_error(401, "invalid api key")])
    with pytest.raises(groq.AnalysisError, match="401"):
        groq._request_json({"model": "groq/compound", "messages": []}, "key")


def test_persistent_429_names_the_rate_limit(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda seconds: None)
    _install_urlopen(
        monkeypatch,
        [_http_error(429, "rate limit exceeded") for _ in range(core.MAX_RETRIES)],
    )
    with pytest.raises(groq.AnalysisError, match="429"):
        groq._request_json({"model": "groq/compound", "messages": []}, "key")


def test_structured_output_rejection_raises_downgrade_signal(monkeypatch):
    _install_urlopen(monkeypatch, [
        _http_error(400, "response_format json_schema is not supported")
    ])
    with pytest.raises(core.StructuredOutputUnsupported):
        groq._request_json(
            {
                "model": "groq/compound",
                "messages": [],
                "response_format": {"type": "json_schema"},
            },
            "key",
        )


# ---------------------------------------------------------------------------
# Streaming (shared reader with the OpenRouter transport)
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
    calls = _install_urlopen(
        monkeypatch, [FakeStreamResponse(lines)]
    )
    deltas: list[tuple[str, str]] = []
    result = groq._request_json(
        {"model": "groq/compound", "messages": []},
        "key",
        on_delta=lambda kind, text: deltas.append((kind, text)),
    )
    assert deltas == [("reset", ""), ("reasoning", "Hmm"), ("content", "Hi")]
    assert result["choices"][0]["message"]["content"] == "Hi"
    assert result["usage"]["total_tokens"] == 7
    assert calls[0]["payload"]["stream"] is True
    assert calls[0]["timeout"] == core.IDLE_TIMEOUT_S


def test_qwen_stream_body_carries_parsed_reasoning_format(monkeypatch):
    calls = _install_urlopen(
        monkeypatch, [FakeStreamResponse([b"data: [DONE]\n"])]
    )
    groq._request_json(
        {
            "model": "qwen/qwen3.8-27b",
            "messages": [],
            "response_format": {"type": "json_schema"},
        },
        "key",
        on_delta=lambda kind, text: None,
    )
    assert calls[0]["payload"]["stream"] is True
    assert calls[0]["payload"]["reasoning_format"] == "parsed"


# ---------------------------------------------------------------------------
# Rate-limit header logging (the honest post-factum budget)
# ---------------------------------------------------------------------------


def test_rate_limit_headers_are_logged(monkeypatch, caplog):
    response = ReadOnlyResponse(
        _blocking_body(_ok_response()),
        headers={
            "x-ratelimit-remaining-requests": "41",
            "x-ratelimit-remaining-tokens": "69000",
        },
    )
    _install_urlopen(monkeypatch, [response])
    with caplog.at_level(logging.INFO, logger="analysis.groq"):
        groq._request_json({"model": "groq/compound", "messages": []}, "key")
    assert "requests=41" in caplog.text
    assert "tokens=69000" in caplog.text


def test_missing_rate_limit_headers_stay_silent(monkeypatch, caplog):
    _install_urlopen(
        monkeypatch, [ReadOnlyResponse(_blocking_body(_ok_response()))]
    )
    with caplog.at_level(logging.INFO, logger="analysis.groq"):
        groq._request_json({"model": "groq/compound", "messages": []}, "key")
    assert "rate limits remaining" not in caplog.text


# ---------------------------------------------------------------------------
# analyze_transcript wrapper
# ---------------------------------------------------------------------------


def test_analyze_transcript_defaults_to_compound(monkeypatch):
    response = ReadOnlyResponse(_blocking_body({
        "choices": [{
            "message": {
                "content": json.dumps({"summary": "s", "icon": "mic"}),
            },
            "finish_reason": "stop",
        }],
        "model": "groq/compound",
    }))
    calls = _install_urlopen(monkeypatch, [response])
    segments = [Segment(0.0, 1.0, "hello", speaker="me", language="en")]
    result = groq.analyze_transcript(segments, "key")
    assert result["provider"] == "groq"
    assert result["requested_model"] == "groq/compound"
    assert calls[0]["payload"]["model"] == "groq/compound"


def test_analyze_transcript_rejects_unknown_model():
    segments = [Segment(0.0, 1.0, "hello", speaker="me")]
    with pytest.raises(groq.AnalysisError):
        groq.analyze_transcript(segments, "key", model="not-a-groq-model")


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
    api._custom_models_cache = None
    return api


def test_set_analysis_provider_accepts_groq(monkeypatch):
    api = _make_api()
    r = api.set_analysis_provider("groq")
    assert r["ok"] is True
    assert api.settings.analysis_provider == "groq"


def test_set_groq_analysis_model_validates_against_catalog(monkeypatch):
    api = _make_api()
    ok = api.set_groq_analysis_model("openai/gpt-oss-120b")
    assert ok["ok"] is True
    assert api.settings.groq_analysis_model == "openai/gpt-oss-120b"
    bad = api.set_groq_analysis_model("llama-3.3-70b-versatile")
    assert bad["ok"] is False


def test_groq_chunk_cap_comes_from_the_catalog():
    api = _make_api()
    assert api._resolve_chunk_cap("groq", "groq/compound") == 24000
    assert api._resolve_chunk_cap("groq", "openai/gpt-oss-120b") == 12000
    assert api._resolve_chunk_cap("groq", "qwen/qwen3.8-27b") == 12000


def test_groq_model_name_resolution_uses_the_catalog():
    api = _make_api()
    assert api._resolve_analysis_model_name("groq", "groq/compound") == "Compound"
    assert api._resolve_analysis_model_name("groq", "grox") == "grox"


def test_groq_draft_readiness_follows_the_shared_key():
    api = _make_api()
    api.settings.analysis_provider = "groq"
    assert api._glossary_draft_readiness() == ("groq", False)
    api._groq_key = "gsk_key"
    assert api._glossary_draft_readiness() == ("groq", True)


def test_settings_load_normalizes_unknown_groq_analysis_model(tmp_path):
    from settings import load

    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps({"groq_analysis_model": "removed-model"}),
        encoding="utf-8",
    )
    assert load(path).groq_analysis_model == "groq/compound"
    # A catalog model survives the round trip untouched.
    path.write_text(
        json.dumps({"groq_analysis_model": "groq/compound-mini"}),
        encoding="utf-8",
    )
    assert load(path).groq_analysis_model == "groq/compound-mini"

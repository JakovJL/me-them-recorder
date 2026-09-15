"""Tests for the OpenAI-compatible Custom API analysis provider."""
from __future__ import annotations

import io
import json
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from analysis import core, custom_api
from transcribe.types import Segment


def _analysis() -> dict:
    return {
        "summary": "Short summary",
        "decisions": [],
        "tasks": [],
        "questions": [],
        "chapters": [],
    }


def _response(value: dict, model: str = "local-model", finish_reason: str = "stop") -> dict:
    return {
        "model": model,
        "choices": [{
            "finish_reason": finish_reason,
            "message": {"content": json.dumps(value)},
        }],
    }


class _Response:
    def __init__(self, value):
        self.value = value

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return json.dumps(self.value).encode("utf-8")


def _http_error(code: int, message: str = "failure") -> urllib.error.HTTPError:
    return urllib.error.HTTPError(
        "http://localhost:1234/v1/models",
        code,
        message,
        {},
        io.BytesIO(json.dumps({"error": {"message": message}}).encode()),
    )


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("http://localhost:1234/v1/", "http://localhost:1234/v1"),
        ("https://example.test/api/v1", "https://example.test/api/v1"),
    ],
)
def test_normalize_base_url_accepts_http_https_and_localhost(value, expected):
    assert custom_api.normalize_base_url(value) == expected


@pytest.mark.parametrize(
    "value",
    [
        "ftp://localhost/v1",
        "http://user:secret@localhost/v1",
        "http://localhost/v1?token=secret",
        "http://localhost/v1/models",
        "http://localhost/v1/chat/completions",
    ],
)
def test_normalize_base_url_rejects_unsafe_or_endpoint_urls(value):
    with pytest.raises(custom_api.CustomApiUrlError):
        custom_api.normalize_base_url(value)


def test_list_models_supports_no_key_and_sorts_catalogue(monkeypatch):
    seen = {}

    def urlopen(request, timeout):
        seen["url"] = request.full_url
        seen["authorization"] = request.get_header("Authorization")
        return _Response({"data": [
            {"id": "z-model", "name": "Zulu"},
            {"id": "a-model"},
            {"id": "a-model"},
        ]})

    monkeypatch.setattr(custom_api, "_urlopen", urlopen)

    models = custom_api.list_models("http://localhost:1234/v1")

    assert models == [
        {"id": "a-model", "name": "a-model"},
        {"id": "z-model", "name": "Zulu"},
    ]
    assert seen == {
        "url": "http://localhost:1234/v1/models",
        "authorization": None,
    }


def test_list_models_sends_optional_bearer(monkeypatch):
    seen = {}

    def urlopen(request, timeout):
        seen["authorization"] = request.get_header("Authorization")
        return _Response({"data": [{"id": "local-model"}]})

    monkeypatch.setattr(custom_api, "_urlopen", urlopen)

    custom_api.list_models("http://localhost:1234/v1", "secret")

    assert seen["authorization"] == "Bearer secret"


def test_list_models_rejects_empty_catalogue(monkeypatch):
    monkeypatch.setattr(
        custom_api,
        "_urlopen",
        lambda request, timeout: _Response({"data": []}),
    )

    with pytest.raises(custom_api.CustomApiEmptyModelsError) as error:
        custom_api.list_models("http://localhost:1234/v1")

    assert error.value.message_key == "error.customApiEmptyModels"


@pytest.mark.parametrize(
    ("status", "error_type", "message_key"),
    [
        (401, custom_api.CustomApiAuthError, "error.customApiAuth"),
        (404, custom_api.CustomApiNotFoundError, "error.customApiNotFound"),
        (429, custom_api.CustomApiRateLimitError, "error.customApiRateLimit"),
    ],
)
def test_list_models_maps_common_http_errors(
    monkeypatch, status, error_type, message_key
):
    monkeypatch.setattr(custom_api.time, "sleep", lambda _: None)
    monkeypatch.setattr(
        custom_api,
        "_urlopen",
        lambda request, timeout: (_ for _ in ()).throw(_http_error(status)),
    )

    with pytest.raises(error_type) as error:
        custom_api.list_models("http://localhost:1234/v1")

    assert error.value.message_key == message_key


def test_analysis_payload_has_no_openrouter_provider_fields(monkeypatch):
    calls = []

    def request(payload, api_key, *, base_url):
        calls.append((payload, api_key, base_url))
        return _response(_analysis())

    monkeypatch.setattr(custom_api, "_request_json", request)

    result = custom_api.analyze_transcript(
        [Segment(0, 1, "Hello", speaker="me")],
        "",
        base_url="http://localhost:1234/v1",
        model="local-model",
    )

    payload, key, base_url = calls[0]
    assert "provider" not in payload
    assert payload["response_format"]["json_schema"]["strict"] is True
    assert key == ""
    assert base_url == "http://localhost:1234/v1"
    assert result["provider"] == "custom"
    assert result["model"] == "local-model"


def test_explicit_schema_rejection_falls_back_once_to_plain_json(monkeypatch):
    payloads = []

    def request(payload, api_key, *, base_url):
        payloads.append(payload)
        if len(payloads) == 1:
            raise core.StructuredOutputUnsupported("json_schema unsupported")
        return _response(_analysis())

    monkeypatch.setattr(custom_api, "_request_json", request)

    result = custom_api.analyze_transcript(
        [Segment(0, 1, "Hello")],
        "",
        base_url="http://localhost:1234/v1",
        model="local-model",
    )

    assert result["summary"] == "Short summary"
    assert len(payloads) == 2
    assert "response_format" in payloads[0]
    assert "response_format" not in payloads[1]
    assert "provider" not in payloads[1]


def test_thinking_rejection_strips_the_field_and_retries(monkeypatch):
    monkeypatch.setattr(custom_api.time, "sleep", lambda _: None)
    seen = []

    class _Ok:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return json.dumps({
                "model": "local-model",
                "choices": [{
                    "message": {"content": '{"summary":"ok"}'},
                    "finish_reason": "stop",
                }],
            }).encode()

    def fake_urlopen(request, timeout):
        seen.append(json.loads(request.data.decode("utf-8")))
        if len(seen) == 1:
            raise _http_error(400, "Invalid request: 'thinking' is not supported by this model")
        return _Ok()

    monkeypatch.setattr(custom_api, "_urlopen", fake_urlopen)

    result = custom_api._request_json(
        {"model": "local-model", "messages": [], "thinking": {"type": "disabled"}},
        "",
        base_url="http://localhost:1234/v1",
    )

    assert result["choices"][0]["message"]["content"] == '{"summary":"ok"}'
    assert len(seen) == 2
    assert "thinking" in seen[0]
    assert "thinking" not in seen[1]


def test_truncated_custom_result_changes_request_before_retry(monkeypatch):
    payloads = []

    def request(payload, api_key, *, base_url):
        payloads.append(payload)
        if len(payloads) == 1:
            return {
                "model": "local-model",
                "choices": [{
                    "finish_reason": "length",
                    "message": {"content": '{"summary":"cut off"'},
                }],
            }
        return _response(_analysis())

    monkeypatch.setattr(custom_api, "_request_json", request)
    monkeypatch.setattr(core.time, "sleep", lambda _: None)

    custom_api.analyze_transcript(
        [Segment(0, 1, "Hello")],
        "",
        base_url="http://localhost:1234/v1",
        model="local-model",
    )

    assert len(payloads) == 2
    assert payloads[1] != payloads[0]
    # No explicit output cap: the provider's own ceiling caused the
    # truncation, so the retry adapts the prompt (compact instruction)
    # instead of raising a limit the app never set.
    assert "max_tokens" not in payloads[0]
    assert "max_tokens" not in payloads[1]
    assert "compact" in payloads[1]["messages"][0]["content"].lower()


def test_custom_reasoning_disable_uses_thinking_field(monkeypatch):
    payloads = []

    def request(payload, api_key, *, base_url):
        payloads.append(payload)
        return _response(_analysis())

    monkeypatch.setattr(custom_api, "_request_json", request)

    custom_api.analyze_transcript(
        [Segment(0, 1, "Hello")],
        "",
        base_url="http://localhost:1234/v1",
        model="local-model",
        disable_reasoning=True,
    )

    assert payloads[0]["thinking"] == {"type": "disabled"}
    assert "reasoning" not in payloads[0]


def test_custom_question_returns_provider_and_validated_evidence(monkeypatch):
    question = {
        "answer": "Friday",
        "not_found": False,
        "evidence": [{
            "timestamp": "[00:00:05]",
            "speaker": "them",
            "excerpt": "We ship on Friday",
        }],
    }
    monkeypatch.setattr(
        custom_api,
        "_request_json",
        lambda payload, api_key, *, base_url: _response(question),
    )

    result = custom_api.answer_question(
        [Segment(5, 7, "We ship on Friday", speaker="them")],
        "",
        "When do we ship?",
        base_url="http://localhost:1234/v1",
        model="local-model",
    )

    assert result["provider"] == "custom"
    assert result["answer"] == "Friday"
    assert result["evidence"][0]["excerpt"] == "We ship on Friday"


@pytest.mark.parametrize(
    ("status", "error_type", "message_key"),
    [
        (401, custom_api.CustomApiAuthError, "error.customApiAuth"),
        (404, custom_api.CustomApiNotFoundError, "error.customApiNotFound"),
        (429, custom_api.CustomApiRateLimitError, "error.customApiRateLimit"),
        (500, custom_api.CustomApiResponseError, "error.customApiInvalidResponse"),
    ],
)
def test_chat_completions_maps_http_failures(
    monkeypatch, status, error_type, message_key
):
    monkeypatch.setattr(custom_api.time, "sleep", lambda _: None)
    monkeypatch.setattr(
        custom_api,
        "_urlopen",
        lambda request, timeout: (_ for _ in ()).throw(_http_error(status)),
    )

    with pytest.raises(error_type) as error:
        custom_api._request_json(
            {"model": "local-model", "messages": []},
            "",
            base_url="http://localhost:1234/v1",
        )

    assert error.value.message_key == message_key


def test_chat_completions_maps_connection_failure(monkeypatch):
    monkeypatch.setattr(custom_api.time, "sleep", lambda _: None)
    monkeypatch.setattr(
        custom_api,
        "_urlopen",
        lambda request, timeout: (_ for _ in ()).throw(
            urllib.error.URLError("offline")
        ),
    )

    with pytest.raises(custom_api.CustomApiConnectionError) as error:
        custom_api._request_json(
            {"model": "local-model", "messages": []},
            "",
            base_url="http://localhost:1234/v1",
        )

    assert error.value.message_key == "error.customApiConnection"


def test_long_custom_analysis_uses_part_requests_and_merge(monkeypatch):
    payloads = []
    monkeypatch.setattr(
        custom_api,
        "_request_json",
        lambda payload, api_key, *, base_url: payloads.append(payload)
        or _response(_analysis()),
    )

    result = custom_api.analyze_transcript(
        [
            Segment(0, 1, "a" * 13_000, speaker="me"),
            Segment(2, 3, "b" * 13_000, speaker="them"),
        ],
        "",
        base_url="http://localhost:1234/v1",
        model="local-model",
    )

    assert result["parts"] == 2
    assert len(payloads) == 3
    assert all("provider" not in payload for payload in payloads)


def test_real_local_openai_compatible_mock_smoke():
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def _send(self, value):
            body = json.dumps(value).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            requests.append(("GET", self.path, self.headers.get("Authorization")))
            self._send({"data": [{"id": "mock-model"}]})

        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            payload = json.loads(self.rfile.read(length))
            requests.append(("POST", self.path, payload))
            self._send(_response(_analysis(), model="mock-model"))

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{server.server_port}/v1"
    try:
        assert custom_api.list_models(base_url) == [
            {"id": "mock-model", "name": "mock-model"}
        ]
        result = custom_api.analyze_transcript(
            [Segment(0, 1, "Local smoke")],
            "",
            base_url=base_url,
            model="mock-model",
        )
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert result["provider"] == "custom"
    assert requests[0] == ("GET", "/v1/models", None)
    assert requests[1][0:2] == ("POST", "/v1/chat/completions")
    assert "provider" not in requests[1][2]


def test_loopback_requests_bypass_system_proxy(monkeypatch):
    """A system proxy (VPN clients set one machine-wide) must not swallow
    requests to local Custom API servers: urllib would route 127.0.0.1
    through the proxy, which drops the loopback target. Localhost goes
    through a direct no-proxy opener instead."""
    captured = {}

    class StubResponse:
        pass

    class StubOpener:
        def open(self, request, timeout=None):
            captured["timeout"] = timeout
            return StubResponse()

    def fake_build_opener(*handlers):
        captured["proxies"] = getattr(handlers[0], "proxies", "missing")
        return StubOpener()

    monkeypatch.setattr(urllib.request, "build_opener", fake_build_opener)
    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("loopback must not go through urlopen proxies")
        ),
    )
    request = urllib.request.Request("http://127.0.0.1:9/v1/models")

    response = custom_api._urlopen(request, timeout=7)

    assert isinstance(response, StubResponse)
    assert captured["proxies"] == {}
    assert captured["timeout"] == 7


def test_private_and_intranet_hosts_bypass_system_proxy(monkeypatch):
    """WinINET's ``<local>`` exemption survives the env-proxy bootstrap:
    loopback, private-range IPs, and single-label intranet names keep the
    direct opener, while public hosts keep the system proxy."""
    opened: list[str] = []

    class StubResponse:
        pass

    class StubOpener:
        def open(self, request, timeout=None):
            return StubResponse()

    monkeypatch.setattr(
        urllib.request, "build_opener", lambda *handlers: StubOpener()
    )
    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        lambda request, timeout=None: opened.append(request.full_url) or object(),
    )

    for url in (
        "http://192.168.1.50:1234/v1/models",
        "http://gpu-box:11434/v1/models",
        "http://[fd00::1]:8080/v1/models",
    ):
        assert isinstance(
            custom_api._urlopen(urllib.request.Request(url), timeout=5),
            StubResponse,
        )

    for url in (
        "http://8.8.8.8/v1/models",
        "http://api.example.test/v1/models",
    ):
        custom_api._urlopen(urllib.request.Request(url), timeout=5)
    assert opened == [
        "http://8.8.8.8/v1/models",
        "http://api.example.test/v1/models",
    ]


def test_remote_requests_keep_system_urlopen(monkeypatch):
    """Remote Custom API hosts keep the ordinary urlopen path (and therefore
    the system proxy, which may be the only route to the internet)."""
    marker = object()

    def fake_urlopen(request, timeout):
        captured["timeout"] = timeout
        return marker

    captured = {}
    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    request = urllib.request.Request("http://api.example.test/v1/models")

    assert custom_api._urlopen(request, timeout=3) is marker
    assert captured["timeout"] == 3


# ---------------------------------------------------------------------------
# Streaming transport: SSE assembly, deltas, cancel, blocking fallback
# ---------------------------------------------------------------------------


def _sse(event: dict) -> bytes:
    return ("data: " + json.dumps(event) + "\n").encode("utf-8")


class _SseResponse:
    """A streaming response: stateful byte-line iteration plus ``read()``.

    Iteration is stateful (``__iter__`` returns ``self``), so a consumer
    that partially iterates and then reads sees only the remaining bytes —
    like a real socket.
    """

    def __init__(self, lines: list[bytes]):
        self._lines = list(lines)
        self._index = 0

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


class _ReadOnlyResponse:
    """A blocking-path response: only ``read()`` exists, like today's wire."""

    def __init__(self, value):
        self._value = value

    def __iter__(self):
        raise AssertionError("legacy blocking path must not iterate lines")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return json.dumps(self._value).encode("utf-8")


def _install_urlopen(monkeypatch, responses):
    """Queue ``_urlopen`` results; each call captures (payload, timeout)."""
    calls: list[dict] = []
    queue = list(responses)

    def fake_urlopen(request, timeout=None):
        body = json.loads(request.data.decode("utf-8"))
        calls.append({"payload": body, "timeout": timeout})
        outcome = queue.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    monkeypatch.setattr(custom_api, "_urlopen", fake_urlopen)
    return calls


def test_streaming_happy_path_assembles_blocking_shape(monkeypatch):
    lines = [
        b": keep-alive\n",
        _sse({"choices": [{"delta": {"reasoning_content": "Think"}}],
              "model": "local-model"}),
        b"\n",
        _sse({"choices": [{"delta": {"reasoning_content": "ing"}}]}),
        _sse({"choices": [{"delta": {"content": '{"summary"'}}]}),
        _sse({"choices": [{"delta": {"content": ':"S"}'}}]}),
        _sse({"choices": [{"delta": {}, "finish_reason": "stop"}],
              "usage": {"prompt_tokens": 11, "completion_tokens": 7,
                        "total_tokens": 18}}),
        b"data: [DONE]\n",
    ]
    calls = _install_urlopen(monkeypatch, [_SseResponse(lines)])
    deltas: list[tuple[str, str]] = []

    result = custom_api._request_json(
        {"model": "local-model", "messages": []},
        "",
        base_url="http://localhost:1234/v1",
        on_delta=lambda kind, text: deltas.append((kind, text)),
    )

    assert deltas == [
        ("reset", ""),
        ("reasoning", "Think"),
        ("reasoning", "ing"),
        ("content", '{"summary"'),
        ("content", ':"S"}'),
    ]
    assert result == {
        "choices": [
            {"message": {"content": '{"summary":"S"}'}, "finish_reason": "stop"}
        ],
        "model": "local-model",
        "usage": {"prompt_tokens": 11, "completion_tokens": 7,
                  "total_tokens": 18},
    }
    # The streaming body travels with the SSE switches; the timeout is the
    # per-read silence guard, not the blocking payload-scaled timeout.
    assert calls[0]["payload"]["stream"] is True
    assert calls[0]["payload"]["stream_options"] == {"include_usage": True}
    assert calls[0]["timeout"] == core.IDLE_TIMEOUT_S


def test_streaming_reasoning_convention_maps_to_reasoning_kind(monkeypatch):
    # Some servers send the OpenRouter-style ``reasoning`` field instead of
    # DeepSeek-style ``reasoning_content``; an empty reasoning_content is
    # never forwarded (non-empty strings only).
    lines = [
        _sse({"choices": [
            {"delta": {"reasoning_content": "", "reasoning": "ponder"}},
        ]}),
        _sse({"choices": [{"delta": {"content": "done"}}]}),
        b"data: [DONE]\n",
    ]
    _install_urlopen(monkeypatch, [_SseResponse(lines)])
    deltas: list[tuple[str, str]] = []

    custom_api._request_json(
        {"model": "local-model", "messages": []},
        "",
        base_url="http://localhost:1234/v1",
        on_delta=lambda kind, text: deltas.append((kind, text)),
    )

    assert deltas == [("reset", ""), ("reasoning", "ponder"), ("content", "done")]


@pytest.mark.parametrize(
    "message",
    [
        "Unknown parameter: 'stream_options'",
        "Unrecognized request argument supplied: stream_options",
    ],
)
def test_stream_rejection_400_falls_back_to_blocking_once(monkeypatch, message):
    calls = _install_urlopen(
        monkeypatch,
        [
            _http_error(400, message),
            _ReadOnlyResponse(_response(_analysis(), model="local-model")),
        ],
    )
    deltas: list[tuple[str, str]] = []

    result = custom_api._request_json(
        {"model": "local-model", "messages": []},
        "",
        base_url="http://localhost:1234/v1",
        on_delta=lambda kind, text: deltas.append((kind, text)),
    )

    assert result["choices"][0]["message"]["content"] == json.dumps(_analysis())
    assert len(calls) == 2
    assert calls[0]["payload"]["stream"] is True
    # The fallback retry carries no stream keys and uses the blocking
    # payload-scaled timeout again.
    assert "stream" not in calls[1]["payload"]
    assert "stream_options" not in calls[1]["payload"]
    assert calls[1]["timeout"] == core.request_timeout_for(
        {"model": "local-model", "messages": []}
    )
    # Only the streaming attempt emitted a reset; the blocking retry has no
    # deltas.
    assert deltas == [("reset", "")]


def test_streaming_other_400_fails_normally(monkeypatch):
    calls = _install_urlopen(
        monkeypatch,
        [_http_error(400, "Invalid model name")],
    )

    with pytest.raises(custom_api.CustomApiResponseError):
        custom_api._request_json(
            {"model": "local-model", "messages": []},
            "",
            base_url="http://localhost:1234/v1",
            on_delta=lambda kind, text: None,
        )

    assert len(calls) == 1


def test_streaming_cancel_between_lines_raises_analysis_cancelled(monkeypatch):
    cancel = threading.Event()
    lines = [
        _sse({"choices": [{"delta": {"content": "first"}}]}),
        _sse({"choices": [{"delta": {"content": "second"}}]}),
    ]

    response = _SseResponse(lines)
    original_next = _SseResponse.__next__

    def cancelling_next(self):
        line = original_next(self)
        cancel.set()  # observed at the top of the next loop iteration
        return line

    monkeypatch.setattr(_SseResponse, "__next__", cancelling_next)
    _install_urlopen(monkeypatch, [response])
    deltas: list[tuple[str, str]] = []

    with pytest.raises(core.AnalysisCancelled):
        custom_api._request_json(
            {"model": "local-model", "messages": []},
            "",
            base_url="http://localhost:1234/v1",
            on_delta=lambda kind, text: deltas.append((kind, text)),
            cancel=cancel,
        )

    # The checkpoint sits ahead of every skip branch, so the line whose
    # read observed the cancel is dropped — its text would be discarded
    # by the consumer anyway — and no further read happens.
    assert deltas == [("reset", "")]


def test_legacy_blocking_call_is_untouched(monkeypatch):
    calls = _install_urlopen(
        monkeypatch,
        [_ReadOnlyResponse(_response(_analysis(), model="local-model"))],
    )

    result = custom_api._request_json(
        {"model": "local-model", "messages": []},
        "",
        base_url="http://localhost:1234/v1",
    )

    assert result["choices"][0]["message"]["content"] == json.dumps(_analysis())
    assert calls[0]["timeout"] == core.request_timeout_for(
        {"model": "local-model", "messages": []}
    )
    assert "stream" not in calls[0]["payload"]
    assert "stream_options" not in calls[0]["payload"]


def test_streaming_non_sse_json_body_is_parsed_as_blocking(monkeypatch):
    # The server ignored stream:true: SSE-style keep-alive comments may
    # precede a plain JSON body, split over two "lines" to prove the rest of
    # the body is collected before parsing.
    lines = [
        b": ping\n",
        b'{"choices": [{"message": {"content":',
        b' "{\\"summary\\":\\"S\\"}"}}], "model": "local-model"}\n',
    ]
    _install_urlopen(monkeypatch, [_SseResponse(lines)])
    deltas: list[tuple[str, str]] = []

    result = custom_api._request_json(
        {"model": "local-model", "messages": []},
        "",
        base_url="http://localhost:1234/v1",
        on_delta=lambda kind, text: deltas.append((kind, text)),
    )

    assert result["choices"][0]["message"]["content"] == '{"summary":"S"}'
    assert deltas == [("reset", "")]


def test_analyze_transcript_on_event_forwards_delta_events(monkeypatch):
    lines = [
        _sse({"choices": [{"delta": {"reasoning_content": "thinking"}}],
              "model": "local-model"}),
        _sse({"choices": [{"delta": {"content": json.dumps(_analysis())}}]}),
        b"data: [DONE]\n",
    ]
    _install_urlopen(monkeypatch, [_SseResponse(lines)])
    events: list[dict] = []

    result = custom_api.analyze_transcript(
        [Segment(0, 1, "Hello", speaker="me")],
        "",
        base_url="http://localhost:1234/v1",
        model="local-model",
        on_event=events.append,
    )

    assert result["summary"] == "Short summary"
    assert {"phase": "send", "part": 1, "parts": 1} in events
    assert {"type": "reset", "text": ""} in events
    assert {"type": "reasoning", "text": "thinking"} in events
    assert {"type": "content", "text": json.dumps(_analysis())} in events


def test_streaming_truncation_finish_reason_is_preserved(monkeypatch):
    # OpenAI-compatible servers report finish_reason on the choice, not the
    # event; the assembled blocking shape must carry it so core's adaptive
    # length/truncation handling works on streamed results too.
    lines = [
        _sse({"choices": [{"delta": {"content": '{"summary":"cut"'},
                          "finish_reason": None}]}),
        _sse({"choices": [{"delta": {}, "finish_reason": "length"}],
              "usage": {"prompt_tokens": 5, "completion_tokens": 3,
                        "total_tokens": 8}}),
        b"data: [DONE]\n",
    ]
    _install_urlopen(monkeypatch, [_SseResponse(lines)])

    result = custom_api._request_json(
        {"model": "local-model", "messages": []},
        "",
        base_url="http://localhost:1234/v1",
        on_delta=lambda kind, text: None,
    )

    assert result["choices"][0]["finish_reason"] == "length"


def test_streaming_cancel_is_honored_during_keep_alive_silence(monkeypatch):
    # Reasoning models go quiet between keep-alive comments; a cancel must
    # not wait for the next real delta (or the idle timeout) to be observed.
    cancel = threading.Event()
    response = _SseResponse([b": ping\n", b": ping\n", b": ping\n"])
    original_next = _SseResponse.__next__

    def cancelling_next(self):
        line = original_next(self)
        cancel.set()  # observed at the top of the next loop iteration
        return line

    monkeypatch.setattr(_SseResponse, "__next__", cancelling_next)
    _install_urlopen(monkeypatch, [response])
    deltas: list[tuple[str, str]] = []

    with pytest.raises(core.AnalysisCancelled):
        custom_api._request_json(
            {"model": "local-model", "messages": []},
            "",
            base_url="http://localhost:1234/v1",
            on_delta=lambda kind, text: deltas.append((kind, text)),
            cancel=cancel,
        )

    assert deltas == [("reset", "")]

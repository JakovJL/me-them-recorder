"""OpenRouter streaming transport: SSE assembly, deltas, cancel, retries.

All network access is faked by monkeypatching ``urllib.request.urlopen`` —
the streaming branch reads the response by line iteration, the legacy
blocking branch by ``read()``, and the fakes support both so either path can
be exercised.
"""
from __future__ import annotations

import json
import threading
import urllib.request

import pytest

from analysis import core, openrouter
from transcribe.types import Segment


def _sse(event: dict) -> bytes:
    return ("data: " + json.dumps(event) + "\n").encode("utf-8")


class FakeStreamResponse:
    """A urlopen response that yields byte lines and supports ``read()``.

    Iteration is stateful (``__iter__`` returns ``self``), so a consumer that
    partially iterates and then reads sees only the remaining bytes — like a
    real socket. ``read()`` drains whatever is left.
    """

    def __init__(self, lines: list[bytes]):
        self._lines = list(lines)
        self._index = 0
        self.iterated = False

    def __iter__(self):
        self.iterated = True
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


class StallAfterFirstLine(FakeStreamResponse):
    """A stream that goes silent forever after its first line."""

    def __next__(self):
        if self._index >= len(self._lines):
            raise TimeoutError("simulated idle socket")
        line = self._lines[self._index]
        self._index += 1
        return line


class ConnectionResetDrop(FakeStreamResponse):
    """A stream whose TLS/TCP connection dies mid-body."""

    def __next__(self):
        if self._index >= len(self._lines):
            raise ConnectionResetError(10054, "simulated reset")
        line = self._lines[self._index]
        self._index += 1
        return line


class ReadOnlyResponse:
    """A blocking-path response: only ``read()`` exists, like today's wire."""

    def __init__(self, body: bytes):
        self._body = body

    def read(self):
        return self._body

    def __iter__(self):
        raise AssertionError("legacy blocking path must not iterate lines")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def _install_urlopen(monkeypatch, responses):
    """Queue urlopen results; each call captures (payload, timeout)."""
    calls: list[dict] = []
    queue = list(responses)

    def fake_urlopen(request, timeout=None):
        body = json.loads(request.data.decode("utf-8"))
        calls.append({"payload": body, "timeout": timeout})
        outcome = queue.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    return calls


def _happy_lines() -> list[bytes]:
    return [
        b": openrouter keep-alive\n",
        _sse({"choices": [{"delta": {"reasoning": "Think"}}],
              "model": "model/a"}),
        b"\n",
        _sse({"choices": [{"delta": {"reasoning": "ing hard"}}]}),
        _sse({"choices": [{"delta": {"content": "Hel"}}],
              "model": "model/b"}),
        _sse({"choices": [{"delta": {"content": "lo"}}]}),
        _sse({"choices": [{"delta": {}, "finish_reason": "stop"}],
              "model": "model/b",
              "usage": {"prompt_tokens": 11, "completion_tokens": 7,
                        "total_tokens": 18}}),
        b"data: [DONE]\n",
    ]


# ---------------------------------------------------------------------------
# 1. Happy path: deltas, model, usage, assembled blocking shape
# ---------------------------------------------------------------------------


def test_stream_assembles_content_and_fires_ordered_deltas(monkeypatch):
    calls = _install_urlopen(monkeypatch, [FakeStreamResponse(_happy_lines())])
    deltas: list[tuple[str, str]] = []

    result = openrouter._request_json(
        {"model": "model/a", "messages": []},
        " key ",
        on_delta=lambda kind, text: deltas.append((kind, text)),
    )

    assert deltas == [
        ("reset", ""),
        ("reasoning", "Think"),
        ("reasoning", "ing hard"),
        ("content", "Hel"),
        ("content", "lo"),
    ]
    assert result == {
        "choices": [
            {"message": {"content": "Hello"}, "finish_reason": "stop"}
        ],
        "model": "model/b",
        "usage": {"prompt_tokens": 11, "completion_tokens": 7,
                  "total_tokens": 18},
    }
    # The streaming body travels with the SSE switches; the timeout is the
    # per-read silence guard, not the blocking payload-scaled timeout.
    assert calls[0]["payload"]["stream"] is True
    assert calls[0]["payload"]["stream_options"] == {"include_usage": True}
    assert calls[0]["timeout"] == core.IDLE_TIMEOUT_S


# ---------------------------------------------------------------------------
# 2. [DONE] ends iteration
# ---------------------------------------------------------------------------


def test_done_sentinel_stops_the_stream(monkeypatch):
    lines = [
        _sse({"choices": [{"delta": {"content": "kept"}}]}),
        b"data: [DONE]\n",
        # Anything after [DONE] must never be parsed: a bad frame here would
        # raise through parse_sse_line if the loop kept going.
        b"data: {broken json\n",
        _sse({"choices": [{"delta": {"content": "-dropped"}}]}),
    ]
    _install_urlopen(monkeypatch, [FakeStreamResponse(lines)])

    result = openrouter._request_json({"model": "m"}, "key", on_delta=lambda *a: None)

    assert result["choices"][0]["message"]["content"] == "kept"


# ---------------------------------------------------------------------------
# 3. Cancel between lines
# ---------------------------------------------------------------------------


def test_cancel_between_lines_raises_analysis_cancelled(monkeypatch):
    cancel = threading.Event()
    lines = [
        _sse({"choices": [{"delta": {"content": "first"}}]}),
        _sse({"choices": [{"delta": {"content": "second"}}]}),
    ]

    response = FakeStreamResponse(lines)
    original_next = FakeStreamResponse.__next__

    def cancelling_next(self):
        line = original_next(self)
        cancel.set()  # observed at the top of the next loop iteration
        return line

    monkeypatch.setattr(FakeStreamResponse, "__next__", cancelling_next)
    _install_urlopen(monkeypatch, [response])
    deltas: list[tuple[str, str]] = []

    with pytest.raises(core.AnalysisCancelled):
        openrouter._request_json(
            {"model": "m"}, "key",
            on_delta=lambda kind, text: deltas.append((kind, text)),
            cancel=cancel,
        )

    # The checkpoint sits ahead of every skip branch, so the line whose
    # read observed the cancel is dropped — its text would be discarded
    # by the consumer anyway — and no further read happens.
    assert deltas == [("reset", "")]


# ---------------------------------------------------------------------------
# 4. Non-SSE first line: graceful degradation to the blocking parse
# ---------------------------------------------------------------------------


def test_non_sse_body_is_parsed_as_blocking_json(monkeypatch):
    # The server ignored stream:true: SSE-style keep-alive comments may
    # precede a plain JSON body, split over two "lines" to prove the rest of
    # the body is collected before parsing.
    lines = [
        b": ping\n",
        b'{"choices": [{"message": {"content":',
        b' "{}"}}], "model": "plain/m"}\n',
    ]
    _install_urlopen(monkeypatch, [FakeStreamResponse(lines)])
    deltas: list[tuple[str, str]] = []

    result = openrouter._request_json(
        {"model": "m"}, "key", on_delta=lambda kind, text: deltas.append((kind, text))
    )

    assert result == {
        "choices": [{"message": {"content": "{}"}}],
        "model": "plain/m",
    }
    assert deltas == [("reset", "")]


# ---------------------------------------------------------------------------
# 5. core.analyze_transcript on_event phases
# ---------------------------------------------------------------------------


def _segment(text: str, speaker: str) -> Segment:
    return Segment(start=0.0, end=1.0, text=text, speaker=speaker)


def _analysis_response(summary: str) -> dict:
    return {
        "model": "test-model",
        "choices": [
            {"message": {"content": json.dumps({"summary": summary})},
             "finish_reason": "stop"}
        ],
    }


def test_core_emits_send_events_for_each_part_and_merge():
    responses = [
        _analysis_response("p1"),
        _analysis_response("p2"),
        _analysis_response("m"),
    ]

    def fake(payload, key):
        return responses.pop(0)

    # Two ~13k-char lines exceed the 24,000-char chunk cap -> exactly 2 parts
    # (the same pattern tests/test_analysis_usage.py pins).
    segments = [
        _segment("а" * 13_000, "me"),
        _segment("б" * 13_000, "them"),
    ]
    events: list[dict] = []
    result = core.analyze_transcript(
        segments,
        "key",
        model="test-model",
        request_json=fake,
        model_validator=lambda m: m,
        require_api_key=False,
        on_event=events.append,
    )

    assert result["parts"] == 2
    assert events == [
        {"phase": "send", "part": 1, "parts": 2},
        {"phase": "send", "part": 2, "parts": 2},
        {"phase": "merge"},
    ]


def test_core_emits_no_merge_event_for_single_part():
    events: list[dict] = []
    core.analyze_transcript(
        [_segment("short", "me")],
        "key",
        model="test-model",
        request_json=lambda payload, key: _analysis_response("s"),
        model_validator=lambda m: m,
        require_api_key=False,
        on_event=events.append,
    )
    assert events == [{"phase": "send", "part": 1, "parts": 1}]


def test_openrouter_adapter_turns_deltas_into_events(monkeypatch):
    analysis_json = json.dumps({"summary": "S"})
    lines = [
        _sse({"choices": [{"delta": {"reasoning": "thinking"}}],
              "model": "model/a"}),
        _sse({"choices": [{"delta": {"content": analysis_json}}],
              "model": "model/a"}),
        b"data: [DONE]\n",
    ]
    _install_urlopen(monkeypatch, [FakeStreamResponse(lines)])
    events: list[dict] = []

    result = openrouter.analyze_transcript(
        [_segment("hello", "me")],
        "key",
        model="model/a",
        on_event=events.append,
    )

    assert result["summary"] == "S"
    assert {"phase": "send", "part": 1, "parts": 1} in events
    assert {"type": "reset", "text": ""} in events
    assert {"type": "reasoning", "text": "thinking"} in events
    assert {"type": "content", "text": analysis_json} in events


# ---------------------------------------------------------------------------
# 6. Mid-stream idle timeout maps onto the bounded connection-failure retry
# ---------------------------------------------------------------------------


def test_mid_stream_timeout_is_retried_like_a_connection_failure(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda seconds: None)
    good = FakeStreamResponse([
        _sse({"choices": [{"delta": {"content": "recovered"}}],
              "model": "model/a"}),
        b"data: [DONE]\n",
    ])
    calls = _install_urlopen(
        monkeypatch,
        # First attempt: one comment line arrives, then the socket goes
        # silent past IDLE_TIMEOUT_S. Second attempt: a healthy stream.
        [StallAfterFirstLine([b": ping\n"]), good],
    )
    deltas: list[tuple[str, str]] = []

    result = openrouter._request_json(
        {"model": "m"}, "key",
        on_delta=lambda kind, text: deltas.append((kind, text)),
    )

    assert result["choices"][0]["message"]["content"] == "recovered"
    assert len(calls) == 2  # retried once, within MAX_RETRIES
    assert all(call["timeout"] == core.IDLE_TIMEOUT_S for call in calls)
    # Each attempt opens with a reset so the consumer can discard the
    # earlier attempt's partial text; only the healthy attempt had content.
    assert deltas == [("reset", ""), ("reset", ""), ("content", "recovered")]


def test_mid_stream_connection_drop_is_retried_like_a_timeout(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda seconds: None)
    good = FakeStreamResponse([
        _sse({"choices": [{"delta": {"content": "back"}}],
              "model": "model/a"}),
        b"data: [DONE]\n",
    ])
    calls = _install_urlopen(
        monkeypatch,
        [ConnectionResetDrop([_sse({"choices": [{"delta": {"content": "par"}}]})]), good],
    )

    result = openrouter._request_json(
        {"model": "m"}, "key", on_delta=lambda *a: None,
    )

    assert result["choices"][0]["message"]["content"] == "back"
    assert len(calls) == 2


def test_stream_error_event_surfaces_the_provider_message(monkeypatch):
    lines = [
        _sse({"error": {"message": "Provider is down", "code": 502}}),
        b"data: [DONE]\n",
    ]
    _install_urlopen(monkeypatch, [FakeStreamResponse(lines)])

    with pytest.raises(core.AnalysisError, match="Provider is down"):
        openrouter._request_json({"model": "m"}, "key", on_delta=lambda *a: None)


# ---------------------------------------------------------------------------
# Regression guards: legacy path and callback-free streaming
# ---------------------------------------------------------------------------


def test_legacy_blocking_call_is_untouched(monkeypatch):
    body = json.dumps({"choices": [{"message": {"content": "ok"}}]}).encode()
    calls = _install_urlopen(monkeypatch, [ReadOnlyResponse(body)])

    result = openrouter._request_json({"model": "m", "messages": ["x"]}, "key")

    assert result["choices"][0]["message"]["content"] == "ok"
    assert calls[0]["timeout"] == core.request_timeout_for(
        {"model": "m", "messages": ["x"]}
    )
    assert "stream" not in calls[0]["payload"]


def test_streaming_without_callbacks_still_stream_reads(monkeypatch):
    calls = _install_urlopen(monkeypatch, [FakeStreamResponse(_happy_lines())])

    result = openrouter._request_json(
        {"model": "m"}, "key", cancel=threading.Event()
    )

    assert result["choices"][0]["message"]["content"] == "Hello"
    assert calls[0]["payload"]["stream"] is True


def test_non_dict_json_event_is_skipped(monkeypatch):
    lines = [
        b"data: 5\n",
        _sse({"choices": [{"delta": {"content": "ok"}}]}),
        b"data: [DONE]\n",
    ]
    _install_urlopen(monkeypatch, [FakeStreamResponse(lines)])

    result = openrouter._request_json({"model": "m"}, "key", on_delta=lambda *a: None)

    assert result["choices"][0]["message"]["content"] == "ok"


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
    _install_urlopen(monkeypatch, [FakeStreamResponse(lines)])

    result = openrouter._request_json({"model": "m"}, "key", on_delta=lambda *a: None)

    assert result["choices"][0]["finish_reason"] == "length"


def test_streaming_cancel_is_honored_during_keep_alive_silence(monkeypatch):
    # Reasoning models go quiet between keep-alive comments; a cancel must
    # not wait for the next real delta (or the idle timeout) to be observed.
    cancel = threading.Event()
    response = FakeStreamResponse([b": ping\n", b": ping\n", b": ping\n"])
    original_next = FakeStreamResponse.__next__

    def cancelling_next(self):
        line = original_next(self)
        cancel.set()  # observed at the top of the next loop iteration
        return line

    monkeypatch.setattr(FakeStreamResponse, "__next__", cancelling_next)
    _install_urlopen(monkeypatch, [response])
    deltas: list[tuple[str, str]] = []

    with pytest.raises(core.AnalysisCancelled):
        openrouter._request_json(
            {"model": "m"}, "key",
            on_delta=lambda kind, text: deltas.append((kind, text)),
            cancel=cancel,
        )

    assert deltas == [("reset", "")]

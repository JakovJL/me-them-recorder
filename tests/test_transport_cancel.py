"""Provider requests really close on Cancel (BUG-037).

A local socket server plays the provider. Each scenario blocks the client in
a different phase — waiting for the status line, inside a slow body, inside
one endless SSE line, in a non-SSE body, after a Custom ``force_blocking``
downgrade, and in a retry pause — and the test proves the worker raises
``AnalysisCancelled`` within a second of the cancel and the server sees the
connection drop.
"""
from __future__ import annotations

import json
import socket
import threading
import time
import urllib.request

import pytest

from analysis import core, custom_api
from analysis.core import AnalysisCancelled
from transcribe.types import Segment

CANCEL_AFTER_S = 0.3
EXIT_BUDGET_S = 1.0


def _read_request(conn):
    """Consume one whole HTTP request (unread bytes would make close() an RST)."""
    data = b""
    while b"\r\n\r\n" not in data:
        chunk = conn.recv(65536)
        if not chunk:
            return
        data += chunk
    head, _, body = data.partition(b"\r\n\r\n")
    length = 0
    for line in head.split(b"\r\n")[1:]:
        name, _, value = line.partition(b":")
        if name.strip().lower() == b"content-length":
            length = int(value.strip())
    while len(body) < length:
        chunk = conn.recv(65536)
        if not chunk:
            return
        body += chunk


class _Provider:
    """One-connection-at-a-time fake provider driven by a script function."""

    def __init__(self, script):
        self._script = script
        self._server = socket.socket()
        self._server.bind(("127.0.0.1", 0))
        self._server.listen(4)
        self.port = self._server.getsockname()[1]
        self.dropped = threading.Event()
        self.requests = 0
        self._stop = threading.Event()
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        self._server.settimeout(0.2)
        while not self._stop.is_set():
            try:
                conn, _ = self._server.accept()
            except OSError:
                continue
            self.requests += 1
            threading.Thread(
                target=self._handle, args=(conn, self.requests), daemon=True
            ).start()

    def _handle(self, conn, index):
        try:
            _read_request(conn)
            self._script(conn, index, self)
        except OSError:
            self.dropped.set()
        finally:
            conn.close()

    def wait_drop(self, conn, seconds=5.0):
        """Block like a generating provider until the client goes away."""
        conn.settimeout(seconds)
        try:
            while conn.recv(4096):
                pass
            self.dropped.set()
        except OSError:
            self.dropped.set()

    def close(self):
        self._stop.set()
        self._server.close()


@pytest.fixture()
def provider():
    servers = []

    def make(script):
        server = _Provider(script)
        servers.append(server)
        return server

    yield make
    for server in servers:
        server.close()


def _request(port, body=b"{}"):
    return urllib.request.Request(
        f"http://127.0.0.1:{port}/v1/chat/completions",
        data=body,
        method="POST",
        headers={"Content-Type": "application/json"},
    )


def _cancel_later(cancel, delay=CANCEL_AFTER_S):
    timer = threading.Timer(delay, cancel.set)
    timer.daemon = True
    timer.start()
    return timer


def _run_until_cancelled(work):
    """Run ``work(cancel)``; return (raised AnalysisCancelled, seconds after cancel)."""
    cancel = threading.Event()
    _cancel_later(cancel)
    started = time.monotonic()
    with pytest.raises(AnalysisCancelled):
        work(cancel)
    return time.monotonic() - started - CANCEL_AFTER_S


def test_cancel_interrupts_a_request_waiting_for_the_status_line(provider):
    server = provider(lambda conn, _i, srv: srv.wait_drop(conn))

    def work(cancel):
        with core.open_url(_request(server.port), 60, cancel=cancel, direct=True) as response:
            response.read()

    assert _run_until_cancelled(work) < EXIT_BUDGET_S
    assert server.dropped.wait(2.0)


def test_cancel_interrupts_a_slow_body(provider):
    def script(conn, _index, srv):
        conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 100000\r\n\r\n")
        for _ in range(100):
            conn.sendall(b"x")
            time.sleep(0.05)

    server = provider(script)

    def work(cancel):
        with core.open_url(_request(server.port), 60, cancel=cancel, direct=True) as response:
            response.read()

    assert _run_until_cancelled(work) < EXIT_BUDGET_S


def test_cancel_interrupts_one_endless_sse_line(provider):
    def script(conn, _index, srv):
        conn.sendall(
            b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n\r\n"
            b'data: {"choices": [{"delta": {"content": "'
        )
        srv.wait_drop(conn)

    server = provider(script)

    def work(cancel):
        with core.open_url(_request(server.port), 60, cancel=cancel, direct=True) as response:
            core._read_stream(response, None, cancel)

    assert _run_until_cancelled(work) < EXIT_BUDGET_S
    assert server.dropped.wait(2.0)


def test_cancel_interrupts_a_non_sse_body_degrade(provider):
    def script(conn, _index, srv):
        conn.sendall(b"HTTP/1.1 200 OK\r\n\r\n{\"choices\": [\n")
        srv.wait_drop(conn)

    server = provider(script)

    def work(cancel):
        with core.open_url(_request(server.port), 60, cancel=cancel, direct=True) as response:
            core._read_stream(response, None, cancel)

    assert _run_until_cancelled(work) < EXIT_BUDGET_S


def test_custom_force_blocking_request_is_cancellable(provider):
    rejection = json.dumps({"error": {"message": "stream_options is not supported"}})

    def script(conn, index, srv):
        if index == 1:
            body = rejection.encode("utf-8")
            conn.sendall(
                b"HTTP/1.1 400 Bad Request\r\nContent-Type: application/json\r\n"
                + f"Content-Length: {len(body)}\r\n\r\n".encode("ascii")
                + body
            )
            return
        srv.wait_drop(conn)

    server = provider(script)

    def work(cancel):
        custom_api._request_json(
            {"model": "m", "messages": []},
            "",
            base_url=f"http://127.0.0.1:{server.port}/v1",
            cancel=cancel,
        )

    assert _run_until_cancelled(work) < EXIT_BUDGET_S
    assert server.requests == 2
    assert server.dropped.wait(2.0)


def test_cancel_interrupts_a_retry_pause(provider):
    def script(conn, _index, srv):
        conn.sendall(b"HTTP/1.1 503 Busy\r\nContent-Length: 0\r\nRetry-After: 30\r\n\r\n")

    server = provider(script)

    def work(cancel):
        custom_api._request_json(
            {"model": "m", "messages": []},
            "",
            base_url=f"http://127.0.0.1:{server.port}/v1",
            on_delta=lambda kind, text: None,
            cancel=cancel,
        )

    assert _run_until_cancelled(work) < EXIT_BUDGET_S


def test_cancel_before_open_never_connects(provider):
    server = provider(lambda conn, _i, srv: srv.wait_drop(conn))
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(AnalysisCancelled):
        with core.open_url(_request(server.port), 60, cancel=cancel, direct=True):
            pass
    time.sleep(0.1)
    assert server.requests == 0


def test_finished_request_is_not_disturbed_by_a_later_cancel(provider):
    def script(conn, _index, srv):
        conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok")

    server = provider(script)
    cancel = threading.Event()
    with core.open_url(_request(server.port), 60, cancel=cancel, direct=True) as response:
        assert response.read() == b"ok"
    cancel.set()
    time.sleep(2 * core._CANCEL_POLL_S)


def test_adaptive_retry_of_one_summary_part_observes_cancel():
    """Per-part ``_request_validated`` now receives the job's cancel."""
    cancel = threading.Event()
    calls = []

    def request_json(payload, key):
        calls.append(payload)
        cancel.set()
        return {"model": "m", "choices": [{"message": {"content": "not json"}}]}

    with pytest.raises(AnalysisCancelled):
        core.analyze_transcript(
            [Segment(0, 1, "hello", speaker="me")],
            "key",
            model="m",
            request_json=request_json,
            model_validator=lambda model: model or "m",
            provider_name="Test",
            cancel=cancel,
        )
    assert len(calls) == 1


@pytest.mark.parametrize("module_name", ["openrouter", "groq", "cerebras"])
def test_question_requests_carry_the_cancel_event(monkeypatch, module_name):
    import importlib

    module = importlib.import_module(f"analysis.{module_name}")
    seen = []

    def fake_request_json(payload, key, **kwargs):
        seen.append(kwargs.get("cancel"))
        value = {"answer": "a", "not_found": False, "evidence": []}
        return {"model": "m", "choices": [{"message": {"content": json.dumps(value)}}]}

    monkeypatch.setattr(module, "_request_json", fake_request_json)
    cancel = threading.Event()
    module.answer_question(
        [Segment(0, 1, "hello", speaker="me")], "key", "What?", model="", cancel=cancel,
    )
    assert seen and all(item is cancel for item in seen)


def test_custom_question_requests_carry_the_cancel_event(monkeypatch):
    seen = []

    def fake_request_json(payload, key, *, base_url, **kwargs):
        seen.append(kwargs.get("cancel"))
        value = {"answer": "a", "not_found": False, "evidence": []}
        return {"model": "m", "choices": [{"message": {"content": json.dumps(value)}}]}

    monkeypatch.setattr(custom_api, "_request_json", fake_request_json)
    cancel = threading.Event()
    custom_api.answer_question(
        [Segment(0, 1, "hello", speaker="me")], "", "What?",
        base_url="http://127.0.0.1:9/v1", model="m", cancel=cancel,
    )
    assert seen == [cancel]

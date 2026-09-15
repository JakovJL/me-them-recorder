"""Release helpers on the persistent Local Runtime client.

Every request serializes on one lock, and a cold WhisperX load can hold it for
minutes. The bridge-facing engine switch must be able to ask the worker to stop
without waiting that long, and must be able to tell whether a worker exists
without taking the lock at all.
"""
from __future__ import annotations

import threading
import time

import local_runtime_client
from local_runtime_client import RuntimeWorkerClient, shutdown_runtime_client_soon


def test_process_running_reports_without_taking_the_request_lock():
    client = RuntimeWorkerClient()
    assert client.process_running() is False

    class Process:
        def poll(self):
            return None

    client._process = Process()
    try:
        assert client.process_running() is True
    finally:
        client._process = None


def test_shutdown_soon_stops_inline_when_the_worker_is_idle(monkeypatch):
    client = RuntimeWorkerClient()
    calls: list[bool] = []
    monkeypatch.setattr(client, "shutdown", lambda: calls.append(True))

    client.shutdown_soon()

    assert calls == [True], "an idle worker must be stopped before returning"


def test_shutdown_soon_defers_while_a_request_holds_the_lock(monkeypatch):
    client = RuntimeWorkerClient()
    calls: list[bool] = []
    release = threading.Event()

    def slow_shutdown():
        release.wait(timeout=5)
        calls.append(True)

    monkeypatch.setattr(client, "shutdown", slow_shutdown)

    # The request lives on another thread (a prewarm or a pass worker); the
    # reentrant lock makes a same-thread holder look free, so hold it for real.
    holder_ready = threading.Event()
    drop_holder = threading.Event()

    def hold():
        client._lock.acquire()
        holder_ready.set()
        drop_holder.wait(timeout=5)
        client._lock.release()

    holder = threading.Thread(target=hold)
    holder.start()
    assert holder_ready.wait(timeout=2)
    try:
        client.shutdown_soon()
        assert calls == [], "the bridge-facing call must not wait for the lock"
    finally:
        drop_holder.set()
        holder.join(timeout=5)
    release.set()
    deadline = time.monotonic() + 2
    while not calls and time.monotonic() < deadline:
        time.sleep(0.01)
    assert calls == [True], "the deferred stop must still run"


def test_module_shutdown_soon_uses_the_singleton(monkeypatch):
    client = local_runtime_client._CLIENT
    calls: list[bool] = []
    monkeypatch.setattr(client, "shutdown", lambda: calls.append(True))

    shutdown_runtime_client_soon()

    assert calls == [True]

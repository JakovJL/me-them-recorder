from __future__ import annotations

import base64

import numpy as np

from live_runtime_client import LiveRuntimeClient


def test_supports_offline_reads_hello_capabilities_once(monkeypatch):
    client = LiveRuntimeClient()
    requested = []

    def fake_request(method, params, timeout=30.0):
        requested.append((method, params, timeout))
        return {"protocol_version": 1, "capabilities": ["streaming", "offline"]}

    monkeypatch.setattr(client, "_request", fake_request)
    assert client.supports_offline() is True
    assert client.supports_offline() is True
    assert [method for method, _, _ in requested] == ["hello"]


def test_offline_begin_sends_language(monkeypatch):
    client = LiveRuntimeClient()
    captured = {}

    def fake_request(method, params, timeout=30.0):
        captured.update({"method": method, "params": params})
        return {}

    monkeypatch.setattr(client, "_request", fake_request)
    client.offline_begin("ru")
    assert captured == {"method": "offline_begin", "params": {"language": "ru"}}


def test_offline_feed_encodes_little_endian_pcm16(monkeypatch):
    client = LiveRuntimeClient()
    captured = {}

    def fake_request(method, params, timeout=30.0):
        captured.update(params)
        return {"buffered_ms": 1}

    monkeypatch.setattr(client, "_request", fake_request)
    result = client.offline_feed(np.array([1, -2, 32767], dtype=np.int16))
    raw = base64.b64decode(captured["pcm16"])
    assert np.frombuffer(raw, dtype="<i2").tolist() == [1, -2, 32767]
    assert result == {"buffered_ms": 1}


def test_offline_run_timeout_scales_with_duration(monkeypatch):
    client = LiveRuntimeClient()
    captured = {}

    def fake_request(method, params, timeout=30.0):
        captured["timeout"] = timeout
        return {}

    monkeypatch.setattr(client, "_request", fake_request)
    client.offline_run(duration_seconds=3600.0)
    assert captured["timeout"] >= 3600.0 * 2.0


class _EndedProcess:
    def __init__(self) -> None:
        self.stdout = ""
        self.killed = False

    def poll(self):
        return 0

    def kill(self) -> None:
        self.killed = True


def test_worker_death_clears_cached_hello_result():
    client = LiveRuntimeClient()
    process = _EndedProcess()
    client._process = process
    client._hello_result = {"protocol_version": 1, "capabilities": ["offline"]}

    client._read_stdout(process)

    assert client._process is None
    assert client._hello_result is None

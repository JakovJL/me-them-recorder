from __future__ import annotations

import io
import threading
from pathlib import Path

import numpy as np
import pytest

from live_runtime_client import LiveRuntimeClient, LiveRuntimeWorkerError


class _StdoutProcess:
    def __init__(self, stdout: str) -> None:
        self.stdout = io.StringIO(stdout)
        self.killed = False

    def poll(self):
        return None

    def kill(self) -> None:
        self.killed = True


def test_client_sends_two_streams_and_pcm16(monkeypatch, tmp_path):
    model_root = tmp_path / "models"
    model_root.mkdir()
    model = model_root / "model.gguf"
    model.write_bytes(b"model")
    client = LiveRuntimeClient(model_root=model_root, executable=tmp_path / "worker.exe")
    calls = []

    def request(method, params, timeout=30.0):
        calls.append((method, params))
        if method == "hello":
            return {"protocol_version": 1}
        return {"committed": "", "unstable": ""}

    monkeypatch.setattr(client, "_request", request)

    client.hello()
    client.load_model(model, "cpu")
    client.begin("me", "en-US")
    client.begin("them", "en-US")
    client.feed("me", np.array([-1, 0, 1], dtype=np.int16))
    client.finalize("them")

    assert [item[0] for item in calls] == [
        "hello", "load_model", "begin", "begin", "feed", "finalize"
    ]
    assert calls[4][1]["pcm16"] == "//8AAAEA"


def test_begin_omits_context_right_unless_requested():
    import live_runtime_client as lrc

    recorded = {}

    class Fake(lrc.LiveRuntimeClient):
        def _request(self, method, params, timeout=None):
            recorded["call"] = (method, dict(params))
            return {}

    fake = Fake()
    fake.begin("me", "ru-RU")
    assert recorded["call"] == ("begin", {"stream": "me", "language": "ru-RU"})
    fake.begin("me", "ru-RU", context_right=13)
    assert recorded["call"] == (
        "begin", {"stream": "me", "language": "ru-RU", "context_right": 13},
    )


def test_client_rejects_model_outside_root(monkeypatch, tmp_path):
    root = tmp_path / "models"
    root.mkdir()
    client = LiveRuntimeClient(model_root=root, executable=tmp_path / "worker.exe")
    monkeypatch.setattr(client, "_request", lambda *_args, **_kwargs: {})
    with pytest.raises(LiveRuntimeWorkerError):
        client.load_model(tmp_path / "outside.gguf")


def test_client_rejects_wrong_protocol(monkeypatch, tmp_path):
    client = LiveRuntimeClient(model_root=tmp_path, executable=tmp_path / "worker.exe")
    monkeypatch.setattr(client, "_request", lambda *_args, **_kwargs: {"protocol_version": 2})
    monkeypatch.setattr(client, "close", lambda **_kwargs: None)
    with pytest.raises(LiveRuntimeWorkerError, match="protocol mismatch"):
        client.hello()


@pytest.mark.parametrize(
    ("stdout", "error"),
    [
        ("not-json\n", "invalid JSON"),
        ("[]\n", "object required"),
        ('{"id":99,"ok":true,"result":{}}\n', "unknown response id 99"),
    ],
)
def test_client_terminates_worker_on_protocol_desync(tmp_path, stdout, error):
    client = LiveRuntimeClient(model_root=tmp_path, executable=tmp_path / "worker.exe")
    process = _StdoutProcess(stdout)
    event = threading.Event()
    slot = {}
    client._process = process
    client._pending[1] = (event, slot)

    client._read_stdout(process)

    assert process.killed is True
    assert client._process is None
    assert event.is_set()
    assert slot["error"].endswith(error)

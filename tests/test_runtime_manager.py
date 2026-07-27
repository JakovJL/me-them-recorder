import io
import json
import queue
import tarfile
import threading
from pathlib import Path

import pytest

import runtime_manager


def _runtime_root(tmp_path: Path) -> Path:
    root = tmp_path / runtime_manager.LOCAL_RUNTIME_VERSION
    root.mkdir(parents=True)
    worker = root / runtime_manager.RUNTIME_WORKER_EXE
    worker.write_bytes(b"worker")
    (root / runtime_manager.RUNTIME_MANIFEST).write_text(
        json.dumps({
            "runtime_version": runtime_manager.LOCAL_RUNTIME_VERSION,
            "protocol_version": runtime_manager.RUNTIME_PROTOCOL_VERSION,
            "files": [{"path": runtime_manager.RUNTIME_WORKER_EXE, "size": 6}],
        }),
        encoding="utf-8",
    )
    return root


def _archive(tmp_path: Path, members: dict[str, bytes]) -> Path:
    import zstandard

    path = tmp_path / "runtime.tar.zst"
    with path.open("wb") as raw:
        with zstandard.ZstdCompressor().stream_writer(raw, closefd=False) as compressed:
            with tarfile.open(fileobj=compressed, mode="w|") as archive:
                for name, value in members.items():
                    info = tarfile.TarInfo(name)
                    info.size = len(value)
                    archive.addfile(info, io.BytesIO(value))
    return path


def test_validate_runtime_accepts_complete_size_manifest(tmp_path):
    _runtime_root(tmp_path)
    assert runtime_manager.validate_runtime(tmp_path) is True


def test_validate_runtime_rejects_changed_file_size(tmp_path):
    root = _runtime_root(tmp_path)
    (root / runtime_manager.RUNTIME_WORKER_EXE).write_bytes(b"truncated")
    assert runtime_manager.validate_runtime(tmp_path) is False


@pytest.mark.parametrize(
    "name",
    [
        "../escape",
        "/absolute",
        f"{runtime_manager.LOCAL_RUNTIME_VERSION}/stream:data",
    ],
)
def test_safe_member_path_rejects_archive_escape(name):
    with pytest.raises(runtime_manager.LocalRuntimeError):
        runtime_manager._safe_member_path(name)


def test_extract_runtime_installs_valid_archive_atomically(tmp_path):
    manifest = json.dumps({
        "runtime_version": runtime_manager.LOCAL_RUNTIME_VERSION,
        "protocol_version": runtime_manager.RUNTIME_PROTOCOL_VERSION,
        "files": [{"path": runtime_manager.RUNTIME_WORKER_EXE, "size": 6}],
    }).encode()
    prefix = runtime_manager.LOCAL_RUNTIME_VERSION
    archive = _archive(tmp_path, {
        f"{prefix}/{runtime_manager.RUNTIME_MANIFEST}": manifest,
        f"{prefix}/{runtime_manager.RUNTIME_WORKER_EXE}": b"worker",
    })
    destination = tmp_path / "installed"

    root = runtime_manager._extract_runtime(
        archive, threading.Event(), None, destination
    )

    assert root == destination / runtime_manager.LOCAL_RUNTIME_VERSION
    assert runtime_manager.validate_runtime(destination) is True


def test_extract_runtime_rejects_traversal_member(tmp_path):
    prefix = runtime_manager.LOCAL_RUNTIME_VERSION
    archive = _archive(tmp_path, {f"{prefix}/../escape.exe": b"bad"})
    with pytest.raises(runtime_manager.LocalRuntimeError):
        runtime_manager._extract_runtime(
            archive, threading.Event(), None, tmp_path / "installed"
        )
    assert not (tmp_path / "installed" / "escape.exe").exists()


def test_external_runtime_is_disabled_inside_worker(monkeypatch):
    monkeypatch.setattr(runtime_manager, "IS_FROZEN", True)
    monkeypatch.setenv("ME_THEM_RUNTIME_WORKER", "1")
    assert runtime_manager.use_external_runtime() is False
    monkeypatch.delenv("ME_THEM_RUNTIME_WORKER")
    assert runtime_manager.use_external_runtime() is True


def test_worker_request_rejects_stale_response_and_times_out(monkeypatch, tmp_path):
    import local_runtime_client

    class Sink:
        def write(self, _value):
            return None

        def flush(self):
            return None

    class Process:
        def __init__(self):
            self.stdin = Sink()
            self.killed = False

        def poll(self):
            return None

        def kill(self):
            self.killed = True

    stale_client = local_runtime_client.RuntimeWorkerClient(tmp_path)
    stale_process = Process()
    stale_client._process = stale_process
    stale_client._stdout_queue.put(json.dumps({"id": 99, "ok": True}) + "\n")

    with pytest.raises(
        local_runtime_client.LocalRuntimeWorkerError,
        match="unexpected response",
    ):
        stale_client._request("ping", {})
    assert stale_process.killed is True
    assert stale_client._process is None

    timeout_client = local_runtime_client.RuntimeWorkerClient(tmp_path)
    timeout_process = Process()
    timeout_client._process = timeout_process
    timeout_client._stdout_queue = queue.Queue()
    monkeypatch.setattr(
        local_runtime_client, "RUNTIME_WORKER_RESPONSE_TIMEOUT_SECONDS", 0.01
    )

    with pytest.raises(
        local_runtime_client.LocalRuntimeWorkerError,
        match="timed out",
    ):
        timeout_client._request("ping", {})
    assert timeout_process.killed is True
    assert timeout_client._process is None

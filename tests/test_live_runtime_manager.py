from __future__ import annotations

import hashlib
import json
import zipfile
from pathlib import Path

import pytest

import live_runtime_manager


def _runtime_archive(tmp_path: Path, *, executable: bytes = b"worker") -> Path:
    manifest = {
        "runtime_version": live_runtime_manager.LIVE_RUNTIME_VERSION,
        "protocol_version": live_runtime_manager.LIVE_RUNTIME_PROTOCOL,
        "executable": live_runtime_manager.LIVE_RUNTIME_EXE,
        "capabilities": ["streaming", "multi-session"],
        "files": [{
            "path": live_runtime_manager.LIVE_RUNTIME_EXE,
            "size": len(executable),
            "sha256": hashlib.sha256(executable).hexdigest(),
        }],
    }
    archive = tmp_path / "runtime.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr(live_runtime_manager.LIVE_RUNTIME_EXE, executable)
        bundle.writestr(
            live_runtime_manager.LIVE_RUNTIME_MANIFEST,
            json.dumps(manifest),
        )
    return archive


def test_install_archive_validates_and_installs_atomically(tmp_path):
    archive = _runtime_archive(tmp_path)
    destination = tmp_path / "installed"

    installed = live_runtime_manager.install_archive(archive, directory=destination)

    assert installed == destination / live_runtime_manager.LIVE_RUNTIME_VERSION
    assert live_runtime_manager.executable_path(destination).read_bytes() == b"worker"
    assert live_runtime_manager.snapshot(destination)["ready"] is True


def test_validate_install_detects_changed_binary(tmp_path):
    destination = tmp_path / "installed"
    installed = live_runtime_manager.install_archive(
        _runtime_archive(tmp_path), directory=destination
    )
    (installed / live_runtime_manager.LIVE_RUNTIME_EXE).write_bytes(b"changed")
    with pytest.raises(live_runtime_manager.LiveRuntimeError) as exc:
        live_runtime_manager.validate_install(installed)
    assert exc.value.code == "size_mismatch"


@pytest.mark.parametrize("name", ["../escape", "/absolute", "stream:data"])
def test_safe_relative_rejects_escape(name):
    with pytest.raises(live_runtime_manager.LiveRuntimeError):
        live_runtime_manager._safe_relative(name)


def test_install_archive_rejects_traversal(tmp_path):
    archive = tmp_path / "bad.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("../escape.exe", b"bad")
    with pytest.raises(live_runtime_manager.LiveRuntimeError):
        live_runtime_manager.install_archive(archive, directory=tmp_path / "installed")
    assert not (tmp_path / "escape.exe").exists()


def test_install_archive_rejects_excessive_expanded_size(monkeypatch, tmp_path):
    archive = _runtime_archive(tmp_path, executable=b"worker")
    monkeypatch.setattr(live_runtime_manager, "MAX_INSTALLED_BYTES", 5)

    with pytest.raises(live_runtime_manager.LiveRuntimeError) as exc:
        live_runtime_manager.install_archive(
            archive, directory=tmp_path / "installed"
        )

    assert exc.value.code == "unsafe_archive"


def test_download_and_install_removes_verified_staging_archive(monkeypatch, tmp_path):
    archive = _runtime_archive(tmp_path)
    index = {
        "runtime_version": live_runtime_manager.LIVE_RUNTIME_VERSION,
        "protocol_version": live_runtime_manager.LIVE_RUNTIME_PROTOCOL,
        "url": "https://example.test/runtime.zip",
        "size": archive.stat().st_size,
        "sha256": "0" * 64,
    }
    monkeypatch.setattr(live_runtime_manager, "fetch_release_index", lambda _url: index)
    monkeypatch.setattr(
        live_runtime_manager,
        "_download",
        lambda *args, **kwargs: archive,
    )

    installed = live_runtime_manager.download_and_install(
        directory=tmp_path / "installed",
        downloads=tmp_path / "downloads",
        index_url="https://example.test/index.json",
    )

    assert installed.is_dir()
    assert not archive.exists()


def test_supports_offline_capability(monkeypatch):
    monkeypatch.setattr(
        live_runtime_manager,
        "snapshot",
        lambda *a, **k: {"capabilities": ["streaming", "offline"]},
    )
    assert live_runtime_manager.supports_offline() is True

    monkeypatch.setattr(
        live_runtime_manager,
        "snapshot",
        lambda *a, **k: {"capabilities": ["streaming"]},
    )
    assert live_runtime_manager.supports_offline() is False

"""Old frozen shortcut paths must reach the renamed application safely."""
from __future__ import annotations

import subprocess
import sys

import pytest

from app import forward_legacy_launcher


@pytest.mark.parametrize("frozen", [False, True])
def test_source_or_new_executable_does_not_forward(monkeypatch, tmp_path, frozen):
    monkeypatch.setattr(sys, "frozen", frozen, raising=False)
    name = "MeThem.exe" if frozen else "MeThemRecorder.exe"
    monkeypatch.setattr(sys, "executable", str(tmp_path / name))
    monkeypatch.setattr(subprocess, "Popen", lambda *args, **kwargs: pytest.fail("Unexpected forwarding"))
    assert forward_legacy_launcher() is False


def test_legacy_launcher_preserves_argv_and_inherits_profile_and_cwd(monkeypatch, tmp_path):
    bundle = tmp_path / "Candidate App"
    bundle.mkdir()
    target = bundle / "MeThem.exe"
    target.touch()
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(bundle / "MeThemRecorder.EXE"))
    arguments = ["--diagnostic-test", 'quoted "value"', "C:\\path with spaces\\", "", "путь 日本語"]
    monkeypatch.setattr(sys, "argv", ["legacy.exe", *arguments])
    monkeypatch.setenv("ME_THEM_DATA_DIR", str(tmp_path / "existing profile"))
    calls = []
    monkeypatch.setattr(subprocess, "Popen", lambda *args, **kwargs: calls.append((args, kwargs)))
    assert forward_legacy_launcher() is True
    # No shell, env replacement or cwd override: Popen owns Windows quoting,
    # and the child inherits the exact launcher environment and directory.
    assert calls == [(([str(target), *arguments],), {"close_fds": True})]


def test_missing_new_executable_fails_before_starting_another_process(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "MeThemRecorder.exe"))
    monkeypatch.setattr(subprocess, "Popen", lambda *args, **kwargs: pytest.fail("Unexpected process"))
    with pytest.raises(FileNotFoundError, match="MeThem.exe"):
        forward_legacy_launcher()


def test_real_entry_forwards_before_importing_gui_or_profile(monkeypatch, tmp_path):
    import app
    import builtins
    import runpy

    target = tmp_path / "MeThem.exe"
    target.touch()
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "MeThemRecorder.exe"))
    monkeypatch.setattr(sys, "argv", ["legacy.exe", "ordinary argument"])
    calls = []
    monkeypatch.setattr(subprocess, "Popen", lambda *args, **kwargs: calls.append(args))
    original_import = builtins.__import__

    def import_without_startup(name, *args, **kwargs):
        if name in ("logger", "storage", "credentials", "gui.host"):
            pytest.fail(f"Legacy entry imported {name}")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", import_without_startup)
    with pytest.raises(SystemExit) as result:
        runpy.run_path(app.__file__, run_name="__main__")
    assert result.value.code == 0 and calls == [([str(target), "ordinary argument"],)]


def test_legacy_smoke_waits_for_and_returns_the_real_child_status(monkeypatch, tmp_path):
    from types import SimpleNamespace

    (tmp_path / "MeThem.exe").touch()
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "MeThemRecorder.exe"))
    monkeypatch.setattr(sys, "argv", ["legacy.exe", "--release-smoke-test"])
    waits = []
    child = SimpleNamespace(wait=lambda **kwargs: waits.append(kwargs) or 23)
    monkeypatch.setattr(subprocess, "Popen", lambda *args, **kwargs: child)
    with pytest.raises(SystemExit) as result:
        forward_legacy_launcher()
    assert result.value.code == 23 and waits == [{"timeout": 285}]


def test_legacy_smoke_timeout_terminates_only_its_own_child(monkeypatch, tmp_path):
    (tmp_path / "MeThem.exe").touch()
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "MeThemRecorder.exe"))
    monkeypatch.setattr(sys, "argv", ["legacy.exe", "--release-smoke-test"])
    calls = []

    class Child:
        def wait(self, timeout):
            calls.append(("wait", timeout))
            if timeout == 285:
                raise subprocess.TimeoutExpired("owned child", timeout)
            return 1

        def kill(self):
            calls.append(("kill",))

    monkeypatch.setattr(subprocess, "Popen", lambda *args, **kwargs: Child())
    with pytest.raises(SystemExit) as result:
        forward_legacy_launcher()
    assert result.value.code == 1
    assert calls == [("wait", 285), ("kill",), ("wait", 5)]


@pytest.mark.parametrize(
    ("frozen", "label"), [(False, "from source"), (True, "installed build")]
)
def test_startup_banner_names_the_build(monkeypatch, caplog, frozen, label):
    import logging

    from app import log_startup_banner
    from config import APP_VERSION

    monkeypatch.setattr(sys, "frozen", frozen, raising=False)
    with caplog.at_level(logging.INFO, logger="app"):
        log_startup_banner()
    messages = [r.getMessage() for r in caplog.records if r.name == "app"]
    assert len(messages) == 1
    assert messages[0].startswith(f"Me/Them Recorder {APP_VERSION} starting ({label}, ")

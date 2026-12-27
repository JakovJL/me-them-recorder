"""The process must end cleanly after the window closes (BUG-092, BUG-107)."""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

# A real pywebview Qt window with one bridge method, closed the way the app
# closes it: from the tray thread, or from inside a bridge call. In the second
# case the reply of that call goes out when the event loop has already ended,
# which is the order that left the process running forever.
PROBE = """
import sys, threading
import webview
from webview.platforms import qt as backend
from gui import host
from gui.ghost_window import GhostWindowController

loop_ended = threading.Event()

class Api:
    def leave(self):
        reply = backend.BrowserView.evaluate_js

        def late_reply(view, script):
            loop_ended.wait(20)
            return reply(view, script)

        backend.BrowserView.evaluate_js = late_reply
        window.destroy()

window = webview.create_window(
    "exit probe", html="<p>probe</p>", js_api=Api(), hidden=True, frameless=True,
)
held = []

def drive():
    window.events.loaded.wait(20)
    held.append(host._hold_qt_window(GhostWindowController(window, 0)))
    if sys.argv[1] == "bridge":
        window.evaluate_js("window.pywebview.api.leave(); 1")
    else:
        window.destroy()

webview.start(drive, gui="qt")
loop_ended.set()
host._finish_bridge_calls(held[0])
print("closed", flush=True)
"""


@pytest.mark.skipif(
    os.name != "nt" or importlib.util.find_spec("PySide6") is None,
    reason="needs the Windows Qt renderer",
)
@pytest.mark.parametrize("way", ["tray", "bridge"])
def test_process_ends_with_code_zero_after_the_window_closes(tmp_path, way):
    result = subprocess.run(
        [sys.executable, "-c", PROBE, way],
        cwd=ROOT, capture_output=True, text=True, timeout=40,
        env={**os.environ, "QT_API": "pyside6", "ME_THEM_DATA_DIR": str(tmp_path)},
    )
    assert "closed" in result.stdout, result.stderr[-2000:]
    assert result.returncode == 0, result.stderr[-2000:]


class _Waiters:
    """The part of the adapter the exit uses: semaphores nobody else releases."""

    def __init__(self) -> None:
        self.semaphore = threading.Semaphore(0)
        self.releases = 0

    def release_bridge_waiters(self) -> None:
        self.releases += 1
        self.semaphore.release()


def _bridge_thread(target) -> threading.Thread:
    # pywebview starts its bridge calls as ``Thread(target=_call)``.
    def _call():
        target()

    thread = threading.Thread(target=_call, daemon=True)
    thread.start()
    return thread


def test_a_bridge_call_waiting_for_the_closed_page_is_released():
    import gui.host as host

    qt = _Waiters()
    thread = _bridge_thread(lambda: qt.semaphore.acquire())
    host._finish_bridge_calls(qt)
    thread.join(1)
    assert not thread.is_alive()


def test_a_bridge_call_doing_real_work_does_not_block_the_exit():
    import gui.host as host

    done = threading.Event()
    thread = _bridge_thread(lambda: done.wait(5))
    started = time.monotonic()
    host._finish_bridge_calls(_Waiters(), timeout=0.1)
    assert time.monotonic() - started < 1.0
    assert thread.is_alive(), "the running call is left to finish on its own"
    done.set()
    thread.join(1)


def test_an_exit_without_bridge_calls_does_not_wait():
    import gui.host as host

    qt = _Waiters()
    host._finish_bridge_calls(qt)
    assert qt.releases == 0


def test_a_window_without_a_qt_backend_has_nothing_to_hold():
    import gui.host as host

    class WinForms:
        def _qt_window(self):
            return None

    class Broken:
        def _qt_window(self):
            raise RuntimeError("window is gone")

    assert host._hold_qt_window(WinForms()) is None
    assert host._hold_qt_window(Broken()) is None

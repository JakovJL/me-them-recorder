"""UI-thread operations for pywebview's transparent Qt window."""
from __future__ import annotations

import threading
import time

from qtpy.QtCore import QObject, QThread, Qt, Signal, Slot
from qtpy.QtWidgets import QApplication


class QtWindowAdapter(QObject):
    requested = Signal(object)

    def __init__(self, widget) -> None:
        super().__init__()
        self.widget = widget
        self._ordinary_flags = None
        self.requested.connect(self._execute, Qt.QueuedConnection)
        self.moveToThread(QApplication.instance().thread())

    @Slot(object)
    def _execute(self, request) -> None:
        action, done, result, deadline = request
        try:
            if deadline is None or time.monotonic() < deadline:
                result["value"] = action()
            else:
                result["error"] = OSError("The native UI operation expired")
        except Exception as exc:
            result["error"] = exc
        finally:
            if done is not None:
                done.set()

    def call(self, action):
        if QThread.currentThread() == self.thread():
            return action()
        done, result = threading.Event(), {}
        self.requested.emit((action, done, result, time.monotonic() + 3))
        if not done.wait(3.2):
            raise OSError("The native UI thread did not respond")
        if "error" in result:
            raise OSError(str(result["error"])) from result["error"]
        return result.get("value")

    def post(self, action) -> None:
        self.requested.emit((action, None, {}, time.monotonic() + 3))

    def release_bridge_waiters(self) -> None:
        """Free bridge calls that wait for JavaScript from a closed window.

        Every bridge call returns its result through ``evaluate_js``, which
        waits for the page without a timeout. Once the event loop has ended
        nobody answers, and the waiting non-daemon thread keeps the process.
        """
        for entry in list(self.widget._js_results.values()):
            entry["semaphore"].release()

    def background_available(self) -> bool:
        return bool(self.call(lambda: (
            self.widget.testAttribute(Qt.WA_TranslucentBackground)
            and self.widget.view.page().backgroundColor().alpha() == 0
        )))

    def minimum(self, width: int, height: int, scale: float) -> tuple[int, int]:
        def apply():
            previous = (round(self.widget.minimumWidth() * scale),
                        round(self.widget.minimumHeight() * scale))
            self.widget.setMinimumSize(round(width / scale), round(height / scale))
            return previous
        return self.call(apply)

    def switch_flags(self, ghost: bool) -> int:
        def apply():
            if self._ordinary_flags is None:
                self._ordinary_flags = self.widget.windowFlags()
            flags = self._ordinary_flags
            if ghost:
                flags = (flags & ~Qt.WindowType_Mask) | Qt.Tool | Qt.WindowStaysOnTopHint
            self.widget.hide()
            self.widget.setWindowFlags(flags)
            # Changing Qt window type can replace the HWND. Keep it hidden
            # until the controller has installed capture exclusion on this HWND.
            return int(self.widget.winId())
        return self.call(apply)

    def place(self, geometry: dict, scale: float) -> None:
        # Keep Qt's pending geometry in sync while hidden. A subsequent show
        # otherwise restores the old ordinary-window size over SetWindowPos.
        self.call(lambda: self.widget.setGeometry(
            *(round(geometry[key] / scale) for key in ("x", "y", "w", "h"))
        ))

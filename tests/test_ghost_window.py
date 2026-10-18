"""Native failure recovery without opening a real window."""
from __future__ import annotations

import ctypes
import threading
from types import SimpleNamespace

import pytest

from gui.ghost_window import GhostWindowController, WS_EX_LAYERED, WS_EX_TRANSPARENT


def test_failed_click_through_restores_the_exact_original_style(monkeypatch):
    controller = GhostWindowController.__new__(GhostWindowController)
    controller._lock = threading.RLock()
    controller.enabled = controller.visible = True
    controller.click_through = False
    controller.hwnd = 1
    original = 0x80
    styles = []
    controller._style = lambda: original
    controller._set_style = styles.append

    def reject_layered_attributes(*args):
        return False

    controller._u = SimpleNamespace(SetLayeredWindowAttributes=reject_layered_attributes)
    monkeypatch.setattr(ctypes, "get_last_error", lambda: 0, raising=False)
    with pytest.raises(OSError, match="initialize the layered window"):
        controller.set_click_through(True)
    assert styles == [original | WS_EX_LAYERED | WS_EX_TRANSPARENT, original]
    assert controller.click_through is False

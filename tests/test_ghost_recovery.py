"""Failed native restoration must remain truthful and retryable (BUG-022)."""
from __future__ import annotations

import copy
from pathlib import Path
import threading
from types import SimpleNamespace

import pytest

from gui.ghost_window import GhostWindowController, WDA_EXCLUDEFROMCAPTURE, WS_EX_LAYERED, WS_EX_TRANSPARENT
from gui.tray import TrayController
from gui.webapi.ghost import GhostMixin
from settings import Settings


def _controller():
    ctrl = GhostWindowController.__new__(GhostWindowController)
    ctrl._lock = threading.RLock()
    original = {"style": 0x40000, "title": "Original", "affinity": 0,
                "rect": {"x": 40, "y": 40, "w": 1100, "h": 760}}
    native = {"style": 0x88 | WS_EX_LAYERED | WS_EX_TRANSPARENT,
              "title": "Me/Them", "affinity": WDA_EXCLUDEFROMCAPTURE,
              "rect": {"x": 80, "y": 80, "w": 900, "h": 540},
              "fail": set(), "calls": []}
    ctrl.hwnd = 1
    ctrl.enabled = ctrl.visible = ctrl.click_through = ctrl.capture_excluded = True
    ctrl.background_opacity_supported = ctrl.compact_geometry_supported = True
    ctrl.opacity, ctrl.capture_error, ctrl.last_geometry = 85, "", {}
    ctrl._saved = copy.deepcopy(original)
    ctrl._minimum_saved, ctrl._background_saved = (900, 640), ("original", "original")
    ctrl._u = SimpleNamespace(IsWindow=lambda hwnd: True)
    ctrl.window = SimpleNamespace(show=lambda: native["calls"].append("show"),
                                  restore=lambda: native["calls"].append("restore"))
    ctrl._style, ctrl._title = lambda: native["style"], lambda: native["title"]
    ctrl._affinity, ctrl._rect = lambda: native["affinity"], lambda: dict(native["rect"])
    ctrl._clamp = lambda geometry: dict(geometry)
    ctrl._place = lambda geometry, **kwargs: native.update(rect=dict(geometry))
    ctrl._set_title = lambda title: native.update(title=title)
    ctrl._minimum = lambda *args: "minimum" not in native["fail"]

    def style(value):
        if "style" in native["fail"]:
            raise OSError("style denied")
        native["style"] = value

    def affinity(value):
        if (value == 0 and "affinity" in native["fail"]) or (value == WDA_EXCLUDEFROMCAPTURE and "capture" in native["fail"]):
            raise OSError("affinity denied")
        native["affinity"] = value

    def background(enabled):
        if "background" in native["fail"]:
            return False
        ctrl._background_saved = ("original", "original") if enabled else None
        return True

    ctrl._set_style, ctrl._set_affinity, ctrl._background_composition = style, affinity, background
    return ctrl, native, original


def test_affinity_failure_preserves_original_snapshot_across_reentry():
    ctrl, native, original = _controller()
    native["fail"].add("affinity")
    reply = ctrl.exit()
    assert reply["restoration_pending"] and reply["capture_excluded"]
    assert not reply["enabled"]
    with pytest.raises(OSError, match="affinity denied"):
        ctrl.enter()
    assert ctrl._saved == original
    native["fail"].clear()
    reply = ctrl.exit()
    assert not reply["restoration_pending"] and not reply["capture_excluded"]
    assert native["affinity"] == 0 and ctrl._saved is None


def test_failed_exit_keeps_hotkey_escape_and_relaunch_retries():
    ctrl, native, original = _controller()

    class Manager:
        registered = set()

        def reregister(self, bindings):
            self.registered = {name for name, value in bindings.items() if value}

    class Api(GhostMixin):
        def __init__(self):
            self.settings = Settings(mode="interview", engine="nemotron", global_hotkey_start="", global_hotkey_stop="")
            self._hotkey_mgr = Manager()
            self.events = []
            self._ghost_attach(ctrl)
            self._tray_controller = TrayController(self, "Test", Path("unused.ico"))
            self._tray_controller.bind_window(ctrl.window)

        def _persist_settings(self):
            return True

        def _put(self, kind, payload):
            self.events.append((kind, payload))

    api = Api()
    native["fail"].add("style")
    reply = api.set_interview_ghost_mode(False)
    assert not reply["ok"] and reply["error"]["key"] == "ghost.restoreFailed"
    assert reply["state"]["click_through"] and reply["state"]["restoration_pending"]
    assert "ghost_window" in api._hotkey_mgr.registered
    assert api._ghost_hide() is True  # Failed recovery cannot become a silent hide.
    assert any(kind == "warn" for kind, _ in api.events)
    native["fail"].clear()
    api.ghost_hotkey("window")
    assert ctrl._saved is None and native["style"] == original["style"]
    assert not ctrl.click_through and not api._hotkey_mgr.registered
    assert "restore" in native["calls"]


@pytest.mark.parametrize("failure", ["minimum", "background"])
def test_compositor_or_minimum_restore_failure_does_not_discard_original(failure):
    ctrl, native, original = _controller()
    native["fail"].add(failure)
    reply = ctrl.exit()
    assert reply["restoration_pending"] and reply["capture_error"]
    assert ctrl._saved == original
    native["fail"].clear()
    assert ctrl.exit()["restoration_pending"] is False


def test_capture_refusal_stays_visible_without_claiming_exclusion():
    ctrl, native, _ = _controller()
    ctrl.exit()
    native["fail"].add("capture")
    reply = ctrl.enter()
    assert reply["enabled"] and not reply["capture_excluded"]
    assert "affinity denied" in reply["capture_error"]
    assert not reply["restoration_pending"]
    assert ctrl.exit()["restoration_pending"] is False


def test_destroyed_window_discards_unrestorable_native_references():
    ctrl, _, _ = _controller()
    ctrl.capture_error = "old failure"
    ctrl._u.IsWindow = lambda hwnd: False
    state = ctrl.exit()
    assert not any(state[key] for key in ("enabled", "visible", "click_through", "capture_excluded", "restoration_pending", "background_opacity_supported", "compact_geometry_supported"))
    assert state["capture_error"] == ""
    assert ctrl._saved is ctrl._minimum_saved is ctrl._background_saved is None

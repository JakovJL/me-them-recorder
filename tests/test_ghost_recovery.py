"""Failed native restoration must remain truthful and retryable (BUG-022)."""
from __future__ import annotations

import copy
import ctypes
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
    ctrl._u = SimpleNamespace(IsWindow=lambda hwnd: True, IsWindowVisible=lambda hwnd: True)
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


def _hidden_restore_controller():
    ctrl, native, original = _controller()
    native['visible'] = ctrl.visible = False
    native['calls'] = []
    ctrl._u.IsWindowVisible = lambda hwnd: native['visible']
    ctrl._affinity = lambda: native['affinity'] if native['visible'] else 0
    ctrl._flush_composition = lambda: native['calls'].append(('flush', None))

    def raw_affinity(hwnd, value):
        assert not native['visible'], 'Protection must never be cleared while visible'
        native['calls'].append(('affinity', value))
        native['affinity'] = value
        return True

    def show():
        native['calls'].append(('show', native['affinity']))
        native['visible'] = True

    ctrl._u.SetWindowDisplayAffinity = raw_affinity
    ctrl.window.show = show
    return ctrl, native, original


def test_hidden_restore_primes_exclusion_before_show_without_losing_snapshot():
    ctrl, native, original = _hidden_restore_controller()
    result = ctrl.restore_reachable()
    assert native['calls'][:4] == [('affinity', 0), ('affinity', WDA_EXCLUDEFROMCAPTURE), ('flush', None), ('show', WDA_EXCLUDEFROMCAPTURE)]
    assert result['visible'] and result['capture_excluded'] and not result['capture_error']
    assert not result['click_through'] and ctrl._saved == original


def test_visible_activation_never_clears_capture_protection():
    ctrl, native, _ = _hidden_restore_controller()
    native['visible'] = ctrl.visible = True
    assert ctrl.restore_reachable()['capture_excluded']
    assert not any(call[0] == 'affinity' for call in native['calls'] if isinstance(call, tuple))


@pytest.mark.parametrize('failed_value', [0, WDA_EXCLUDEFROMCAPTURE])
def test_hidden_prime_failure_retries_capture_install_after_show(monkeypatch, failed_value):
    ctrl, native, original = _hidden_restore_controller()
    set_affinity = ctrl._u.SetWindowDisplayAffinity

    def fail(hwnd, value):
        return False if value == failed_value else set_affinity(hwnd, value)

    monkeypatch.setattr(ctypes, 'get_last_error', lambda: 5, raising=False)
    ctrl._u.SetWindowDisplayAffinity = fail
    result = ctrl.restore_reachable()
    assert result['visible'] and not result['click_through']
    assert result['capture_excluded'] and not result['capture_error']
    assert native['affinity'] == WDA_EXCLUDEFROMCAPTURE
    assert native['visible'] and ctrl._saved == original


def test_hidden_and_visible_install_failure_reports_error_without_losing_escape(monkeypatch):
    ctrl, native, original = _hidden_restore_controller()
    raw_affinity = ctrl._u.SetWindowDisplayAffinity
    ctrl._u.SetWindowDisplayAffinity = lambda hwnd, value: False if value else raw_affinity(hwnd, value)
    monkeypatch.setattr(ctypes, 'get_last_error', lambda: 5, raising=False)

    def fail_install(value):
        raise OSError('visible capture denied')

    ctrl._set_affinity = fail_install
    result = ctrl.restore_reachable()
    assert result['visible'] and not result['click_through']
    assert not result['capture_excluded'] and 'visible capture denied' in result['capture_error']
    assert native['visible'] and native['affinity'] == 0 and ctrl._saved == original

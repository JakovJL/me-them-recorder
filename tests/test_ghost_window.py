"""Native failure recovery without opening a real window."""
from __future__ import annotations

import ctypes
import json
import threading
import sys
from types import SimpleNamespace

import pytest

from gui.ghost_window import GhostWindowController, WS_EX_LAYERED, WS_EX_TRANSPARENT
from gui.webapi.ghost import GhostMixin
from settings import Settings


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


def test_content_fit_preserves_width_and_caps_height_to_monitor():
    controller = GhostWindowController.__new__(GhostWindowController)
    controller._lock = threading.RLock()
    controller.enabled = controller.compact_geometry_supported = True
    controller.hwnd = 1
    current = {"x": 180, "y": 60, "w": 640, "h": 300}
    placements = []

    def work_area(hwnd, pointer):
        pointer._obj.rcWork.left, pointer._obj.rcWork.top = 0, 0
        pointer._obj.rcWork.right, pointer._obj.rcWork.bottom = 1920, 1000
        return True

    controller._u = SimpleNamespace(MonitorFromRect=lambda *args: 1, GetMonitorInfoW=work_area)
    controller._rect = lambda: dict(current)
    controller.snapshot = lambda: {"geometry": dict(current)}

    def place(geometry, **kwargs):
        placements.append(dict(geometry))
        current.update(geometry)

    controller._place = place
    controller.fit_height(800)
    assert current == {"x": 180, "y": 60, "w": 640, "h": 800}
    controller.fit_height(4000)
    assert current["h"] == 900 and current["w"] == 640
    assert current["y"] + current["h"] <= 1000
    controller.fit_height(40)
    assert current["h"] == 180
    before = len(placements)
    controller.fit_height(40)
    assert len(placements) == before  # No redundant SetWindowPos loop.
    controller.enabled = False
    with pytest.raises(ValueError):
        controller.fit_height(600)


@pytest.mark.parametrize("height,scale", [(True, 1), (float("nan"), 1), (float("inf"), 1),
                                          (0, 1), (100001, 1), (300, True), (300, .1), (300, 5)])
def test_height_bridge_rejects_invalid_dimensions_without_native_calls(height, scale):
    api = GhostMixin()
    assert api.fit_ghost_height(height, scale)["ok"] is False


def test_height_bridge_scales_css_pixels_without_settings_writes():
    api = GhostMixin()
    heights = []
    api._ghost_attach(SimpleNamespace(enabled=True,
        fit_height=lambda height: heights.append(height) or {"geometry": {"h": height}}))
    result = api.fit_ghost_height(301.5, 1.5)
    assert result == {"ok": True, "state": {"geometry": {"h": 453}}}
    assert heights == [453]
    api._ghost_window.enabled = False
    assert api.fit_ghost_height(300)["ok"] is False


def test_width_handle_moves_only_the_right_edge_within_the_work_area():
    controller = GhostWindowController.__new__(GhostWindowController)
    controller._lock = threading.RLock()
    controller.enabled = controller.compact_geometry_supported = True
    controller.hwnd = 1
    current = {"x": 1000, "y": 60, "w": 600, "h": 420}
    placements = []

    # Two side-by-side monitors; a rect belongs to the one it overlaps most.
    def monitor_from_rect(pointer, flags):
        rect = pointer._obj
        left = max(0, min(rect.right, 1920) - max(rect.left, 0))
        right = max(0, min(rect.right, 3840) - max(rect.left, 1920))
        return 2 if right > left else 1

    def work_area(monitor, pointer):
        offset = 0 if monitor == 1 else 1920
        pointer._obj.rcWork.left, pointer._obj.rcWork.top = offset, 0
        pointer._obj.rcWork.right, pointer._obj.rcWork.bottom = offset + 1920, 1000
        return True

    controller._u = SimpleNamespace(MonitorFromRect=monitor_from_rect, GetMonitorInfoW=work_area)
    controller._rect = lambda: dict(current)
    controller._dpi_scale = lambda: 1.0
    controller.snapshot = lambda: {"geometry": dict(current)}

    def place(geometry, **kwargs):
        placements.append(dict(geometry))
        current.update(geometry)

    controller._place = place
    controller.set_width(900)
    assert current == {"x": 1000, "y": 60, "w": 900, "h": 420}
    controller.set_width(300)
    assert current["w"] == 520  # the compact minimum
    # A drag far past the edge of this monitor stops at it: the left edge
    # stays and the window never jumps to the neighbouring monitor.
    controller.set_width(2840)
    assert current == {"x": 1000, "y": 60, "w": 920, "h": 420}
    before = len(placements)
    controller.set_width(5000)
    assert len(placements) == before
    controller.enabled = False
    with pytest.raises(ValueError):
        controller.set_width(700)


@pytest.mark.parametrize("width,scale", [(True, 1), (float("nan"), 1), (0, 1), (100001, 1), (700, 5)])
def test_width_bridge_rejects_invalid_dimensions_without_native_calls(width, scale):
    api = GhostMixin()
    assert api.resize_ghost_width(width, scale)["ok"] is False


def test_width_bridge_scales_css_pixels_without_settings_writes():
    api = GhostMixin()
    widths = []
    api._ghost_attach(SimpleNamespace(enabled=True,
        set_width=lambda width: widths.append(width) or {"geometry": {"w": width}}))
    assert api.resize_ghost_width(800.4, 1.25) == {"ok": True, "state": {"geometry": {"w": 1001}}}
    assert widths == [1001]
    api._ghost_window.enabled = False
    assert api.resize_ghost_width(800)["ok"] is False


def test_keyboard_move_is_queued_on_ui_without_holding_controller_lock(monkeypatch):
    controller = GhostWindowController.__new__(GhostWindowController)
    controller._lock = threading.RLock()
    controller.enabled = controller.visible = True
    controller.click_through = False
    controller.hwnd = 1
    controller.window = SimpleNamespace(uid="owned")
    queued, calls = [], []

    def queue(action):
        assert not controller._lock._is_owned()
        queued.append(action)

    monkeypatch.setitem(sys.modules, "System", SimpleNamespace(Action=lambda action: action))
    monkeypatch.setitem(sys.modules, "webview.platforms.winforms", SimpleNamespace(
        BrowserView=SimpleNamespace(instances={"owned": SimpleNamespace(BeginInvoke=queue)})))
    controller._u = SimpleNamespace(ReleaseCapture=lambda: calls.append("release"),
        SendMessageW=lambda *args: calls.append(args))
    controller.begin_move(True)
    assert calls == [] and len(queued) == 1
    queued.pop()()
    assert calls == ["release", (1, 0x0112, 0xF010, 0)]
    calls.clear()
    controller.begin_move(True)
    controller.enabled = False
    queued.pop()()
    assert calls == []  # A queued move cannot revive after Ghost exits.


def test_existing_per_pixel_layer_is_not_reinitialized_with_global_alpha():
    controller = GhostWindowController.__new__(GhostWindowController)
    controller._lock = threading.RLock()
    controller.enabled = controller.visible = True
    controller.click_through = False
    controller.hwnd = 1
    controller._saved = {"style": WS_EX_LAYERED}
    styles = [WS_EX_LAYERED]
    controller._style = lambda: styles[-1]
    controller._set_style = styles.append
    controller.snapshot = lambda: {"click_through": controller.click_through}
    controller._u = SimpleNamespace()  # No global-alpha API is allowed here.
    assert controller.set_click_through(True)["click_through"]
    assert styles[-1] == WS_EX_LAYERED | WS_EX_TRANSPARENT
    assert not controller.set_click_through(False)["click_through"]
    assert styles[-1] == WS_EX_LAYERED


def test_windowed_backend_does_not_claim_desktop_alpha_from_dwm_acceptance():
    controller = GhostWindowController.__new__(GhostWindowController)
    controller._qt_window = lambda: None
    assert controller._background_composition(True) is False


def _help_controller(**overrides):
    state = {
        "enabled": True, "visible": True, "click_through": False,
        "restoration_pending": False, "capture_excluded": True,
        "capture_error": "", "background_opacity_supported": True,
        "compact_geometry_supported": True, "opacity": 85, "geometry": {},
    }
    state.update(overrides)
    calls = []
    controller = SimpleNamespace(**state)

    def restore_reachable():
        calls.append("restore")
        state.update(visible=True, click_through=False)
        controller.visible = True
        controller.click_through = False
        return dict(state)

    controller.calls = calls
    controller.restore_reachable = restore_reachable
    controller.snapshot = lambda: dict(state)
    return controller


class _HelpApi(GhostMixin):
    def __init__(self, controller, manager=None):
        self.settings = Settings(
            mode="interview", engine="nemotron",
            global_hotkey_start="", global_hotkey_stop="",
        )
        self.events = []
        self.asked = []
        self._hotkey_mgr = manager or SimpleNamespace(
            registered=set(), reregister=lambda bindings: None,
        )
        self._ghost_attach(controller)

    def _persist_settings(self):
        return True

    def _put(self, kind, payload):
        self.events.append((kind, payload))

    def ask_interview_answer(self, question, tier):
        self.asked.append((question, tier))
        return {"ok": True}


def test_help_hotkey_opens_help_without_asking_a_provider():
    controller = _help_controller()
    api = _HelpApi(controller)

    api.ghost_hotkey("help")

    assert controller.calls == []
    assert api.asked == []
    assert api.events == [("ghost_action", {"action": "help"})]


@pytest.mark.parametrize("overrides", [{"visible": False}, {"click_through": True}])
def test_help_hotkey_restores_an_unreachable_overlay_before_opening_help(overrides):
    controller = _help_controller(**overrides)
    api = _HelpApi(controller)

    api.ghost_hotkey("help")

    assert controller.calls == ["restore"]
    assert [kind for kind, _ in api.events] == ["ghost_state", "ghost_action"]
    assert api.events[0][1]["visible"] is True
    assert api.events[0][1]["click_through"] is False
    assert api.events[1] == ("ghost_action", {"action": "help"})
    assert api.asked == []


@pytest.mark.parametrize("overrides", [{"enabled": False}, {"restoration_pending": True}])
def test_help_hotkey_is_inert_when_ghost_is_not_active(overrides):
    controller = _help_controller(**overrides)
    api = _HelpApi(controller)

    api.ghost_hotkey("help")

    assert controller.calls == []
    assert api.events == []
    assert api.asked == []


def test_help_hotkey_registers_only_while_ghost_is_active():
    calls = []
    manager = SimpleNamespace(
        registered=set(), reregister=lambda bindings: calls.append(bindings),
    )
    controller = _help_controller()
    api = _HelpApi(controller, manager)

    api._ghost_update_hotkeys()
    assert calls[-1]["ghost_help"] == "alt+9"

    controller.enabled = False
    api._ghost_update_hotkeys()
    assert "ghost_help" not in calls[-1]


def test_ghost_hotkey_failure_reports_windows_conflict_and_retry_updates_state():
    from gui.webapi.ghost import GHOST_HOTKEYS

    class Manager:
        registered = {f"ghost_{action}" for action in GHOST_HOTKEYS} - {"ghost_quick_answer"}
        registration_errors = {"ghost_quick_answer": 1409}
        calls = 0

        def retry_failed(self):
            self.calls += 1
            self.registered.add("ghost_quick_answer")
            self.registration_errors = {}
            return True

    manager = Manager()
    api = _HelpApi(_help_controller(), manager)
    before = api.get_interview_ghost_state()
    assert before["hotkeys_ok"] is False
    assert before["hotkey_errors"] == [{"key": "ghost.hotkeyInUse", "params": {"key": "alt+1"}}]
    reply = api.retry_interview_ghost_hotkeys()
    assert reply["ok"] is True
    assert reply["state"]["hotkey_errors"] == []
    assert reply["state"]["hotkeys_ok"] is True
    assert manager.calls == 1
    assert api.settings.interview_hotkey_quick_answer == "alt+1"
    assert api.events[-1] == ("ghost_state", reply["state"])


def test_ghost_hotkey_retry_keeps_persistent_failure_and_never_changes_bindings():
    from gui.webapi.ghost import GHOST_HOTKEYS

    manager = SimpleNamespace(
        registered={f"ghost_{action}" for action in GHOST_HOTKEYS} - {"ghost_quick_answer"},
        registration_errors={"ghost_quick_answer": 5}, retry_failed=lambda: True,
    )
    api = _HelpApi(_help_controller(), manager)
    reply = api.retry_interview_ghost_hotkeys()
    assert reply["ok"] is False
    assert reply["state"]["hotkey_errors"] == [{
        "key": "ghost.hotkeySystemError", "params": {"key": "alt+1", "code": 5},
    }]
    assert api.settings.interview_hotkey_quick_answer == "alt+1"


def test_ghost_hotkey_retry_is_inert_after_leaving_ghost():
    called = []
    manager = SimpleNamespace(registered=set(), retry_failed=lambda: called.append(True))
    api = _HelpApi(_help_controller(enabled=False), manager)
    assert api.retry_interview_ghost_hotkeys()["ok"] is False
    assert called == []


def test_help_setting_validation_and_reregistration_include_the_new_key():
    calls = []
    manager = SimpleNamespace(
        registered=set(), reregister=lambda bindings: calls.append(bindings),
    )
    api = _HelpApi(_help_controller(), manager)

    assert api.set_interview_ghost_setting("interview_hotkey_help", "")["ok"] is True
    assert api.settings.interview_hotkey_help == ""
    assert calls[-1]["ghost_help"] == ""

    assert api.set_interview_ghost_setting("interview_hotkey_help", "ctrl+shift+h")["ok"] is True
    assert api.settings.interview_hotkey_help == "ctrl+shift+h"
    assert calls[-1]["ghost_help"] == "ctrl+shift+h"

    assert api.set_interview_ghost_setting("interview_hotkey_help", 9)["ok"] is False


def test_help_hotkey_default_does_not_change_existing_defaults():
    defaults = Settings()
    assert defaults.interview_hotkey_help == "alt+9"
    assert defaults.interview_hotkey_quick_answer == "alt+1"
    assert defaults.interview_hotkey_full_answer == "alt+2"
    assert defaults.interview_hotkey_window == "alt+3"
    assert defaults.interview_hotkey_click_through == "alt+4"
    assert defaults.interview_hotkey_opacity_down == "alt+5"
    assert defaults.interview_hotkey_opacity_up == "alt+6"


@pytest.mark.parametrize(
    ("stored", "expected"),
    [("", ""), ("ctrl+shift+h", "ctrl+shift+h"), (None, "alt+9"), (9, "alt+9")],
)
def test_help_hotkey_load_preserves_valid_bindings_and_sanitizes_bad_types(
    tmp_path, stored, expected,
):
    from settings import load as load_settings

    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"interview_hotkey_help": stored}), encoding="utf-8")
    assert load_settings(path).interview_hotkey_help == expected

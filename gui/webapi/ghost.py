"""Ghost presentation, preferences and native actions over an interview session."""
from __future__ import annotations

import copy
import math
import threading
import time

from config import STREAMING_ENGINE_KEYS
from gui.webapi.admission import Action
from gui.webapi._common import msg

GHOST_HOTKEYS = {
    "quick_answer": "interview_hotkey_quick_answer",
    "full_answer": "interview_hotkey_full_answer",
    "window": "interview_hotkey_window",
    "click_through": "interview_hotkey_click_through",
    "opacity_down": "interview_hotkey_opacity_down",
    "opacity_up": "interview_hotkey_opacity_up",
    "help": "interview_hotkey_help",
}
GHOST_BOOLEANS = {"interview_ghost_default", "interview_full_autostart", "interview_save_meeting"}


class GhostMixin:
    def _ghost_ensure(self) -> None:
        if getattr(self, "_ghost_lock", None) is None:
            self._ghost_lock = threading.RLock()
        self.__dict__.setdefault("_ghost_window", None)

    def _ghost_attach(self, controller) -> None:
        self._ghost_ensure()
        with self._ghost_lock:
            self._ghost_window = controller

    def _ghost_settings_snapshot(self) -> dict:
        keys = set(GHOST_HOTKEYS.values()) | GHOST_BOOLEANS | {
            "interview_ghost_opacity", "interview_ghost_window",
        }
        # The frontend store is replaced by this startup payload: a tier key
        # missing here shows its default after every restart (BUG-061).
        keys |= {f"interview_{tier}_{suffix}" for tier in ("quick", "full")
                 for suffix in ("provider", "model", "fallback_provider", "fallback_model",
                                "reasoning")}
        return {key: copy.deepcopy(getattr(self.settings, key)) for key in keys
                if hasattr(self.settings, key)}

    def get_interview_ghost_state(self) -> dict:
        self._ghost_ensure()
        with self._ghost_lock:
            controller = self._ghost_window
            state = controller.snapshot() if controller is not None else {
                "enabled": False, "visible": True, "click_through": False,
                "capture_excluded": False, "capture_error": "",
                "background_opacity_supported": False,
                "compact_geometry_supported": False,
                "restoration_pending": False,
                "opacity": getattr(self.settings, "interview_ghost_opacity", 85),
                "geometry": {},
            }
            manager = getattr(self, "_hotkey_mgr", None)
            registered = manager.registered if manager is not None else set()
            failures = getattr(manager, "registration_errors", {})
            missing = []
            active = state["enabled"] or state.get("restoration_pending", False)
            if active:
                for action, key in GHOST_HOTKEYS.items():
                    binding = getattr(self.settings, key, "")
                    name = f"ghost_{action}"
                    if not binding or name in registered:
                        continue
                    code = failures.get(name, 0)
                    if code == 1409:
                        missing.append({"key": "ghost.hotkeyInUse", "params": {"key": binding}})
                    elif code:
                        missing.append({"key": "ghost.hotkeySystemError", "params": {"key": binding, "code": code}})
                    else:
                        missing.append(binding)
            state["hotkey_errors"] = missing
            state["hotkeys_ok"] = manager is not None and not missing
            tray = getattr(self, "_tray_controller", None)
            state["tray_hidden"] = bool(tray is None or getattr(tray, "hidden", False)) if active else False
            return state

    def _ghost_emit(self) -> dict:
        state = self.get_interview_ghost_state()
        self._put("ghost_state", state)
        return state

    def retry_interview_ghost_hotkeys(self) -> dict:
        """Retry unavailable shortcuts without changing settings or good keys."""
        self._ghost_ensure()
        with self._ghost_lock:
            controller = self._ghost_window
            manager = getattr(self, "_hotkey_mgr", None)
            if manager is None or controller is None or not (
                controller.enabled or getattr(controller, "restoration_pending", False)
            ):
                return {"ok": False, "state": self.get_interview_ghost_state()}
            completed = manager.retry_failed()
            state = self._ghost_emit()
            return {"ok": bool(completed and state["hotkeys_ok"]), "state": state}

    def _ghost_update_hotkeys(self) -> None:
        manager = getattr(self, "_hotkey_mgr", None)
        if manager is None:
            return
        controller = getattr(self, "_ghost_window", None)
        active = bool(controller and (controller.enabled or getattr(controller, "restoration_pending", False)))
        bindings = {"start": getattr(self.settings, "global_hotkey_start", ""),
                    "stop": getattr(self.settings, "global_hotkey_stop", "")}
        if active:
            bindings.update({f"ghost_{action}": getattr(self.settings, key, "")
                             for action, key in GHOST_HOTKEYS.items()})
        manager.reregister(bindings)

    def set_interview_ghost_mode(self, enabled: bool) -> dict:
        self._ghost_ensure()
        if not isinstance(enabled, bool):
            return {"ok": False, "error": msg("ghost.invalidSetting")}
        with self._ghost_lock:
            controller = self._ghost_window
            if controller is None:
                return {"ok": False, "error": msg("ghost.windowUnavailable"), "state": self.get_interview_ghost_state()}
            if enabled:
                if getattr(self.settings, "engine", "") not in STREAMING_ENGINE_KEYS:
                    return {"ok": False, "error": msg("error.interviewNeedsLive")}
                if getattr(self.settings, "mode", "") not in ("call", "interview"):
                    return {"ok": False, "error": msg("error.interviewNeedsCall")}
                try:
                    controller.enter(getattr(self.settings, "interview_ghost_window", {}),
                                     getattr(self.settings, "interview_ghost_opacity", 85))
                except (OSError, ValueError) as exc:
                    self._ghost_update_hotkeys()
                    return {"ok": False, "error": msg("ghost.captureFailed", reason=str(exc)), "state": self._ghost_emit()}
            else:
                controller.exit()
                if controller.last_geometry:
                    self.settings.interview_ghost_window = dict(controller.last_geometry)
                    self._persist_settings()
            self._ghost_update_hotkeys()
            tray = getattr(self, "_tray_controller", None)
            if tray is not None:
                tray.set_hidden(enabled)
            if not enabled and getattr(controller, "restoration_pending", False):
                return {"ok": False,
                        "error": msg("ghost.restoreFailed", reason=controller.capture_error),
                        "state": self._ghost_emit()}
            return {"ok": True, "state": self._ghost_emit()}

    def set_interview_ghost_setting(self, name: str, value) -> dict:
        self._ghost_ensure()
        if name == "interview_ghost_opacity":
            return self.set_ghost_opacity(value)
        allowed_hotkeys = set(GHOST_HOTKEYS.values())
        if name not in GHOST_BOOLEANS | allowed_hotkeys:
            return {"ok": False, "error": msg("ghost.invalidSetting")}
        if name in GHOST_BOOLEANS and not isinstance(value, bool):
            return {"ok": False, "error": msg("ghost.invalidSetting")}
        if name == "interview_save_meeting" and self._reject_unadmitted(Action.GHOST_SAVE_MEETING):
            return {"ok": False, "error": msg("warn.settingsLocked")}
        if name in allowed_hotkeys:
            from hotkey import HotkeyManager

            if not isinstance(value, str) or len(value) > 80:
                return {"ok": False, "error": msg("ghost.invalidSetting")}
            value = value.strip().lower()
            if value and HotkeyManager._parse(value)[0] is None:
                return {"ok": False, "error": msg("ghost.invalidSetting")}
            # Collisions within this application are knowable without taking
            # ownership of another application's shortcuts.
            others = (allowed_hotkeys | {"global_hotkey_start", "global_hotkey_stop"}) - {name}
            if value and any(str(getattr(self.settings, key, "")).strip().lower() == value for key in others):
                return {"ok": False, "error": msg("ghost.hotkeyFailed", keys=value)}
        with self._ghost_lock:
            previous = getattr(self.settings, name)
            setattr(self.settings, name, value)
            if not self._persist_settings():
                setattr(self.settings, name, previous)
                return {"ok": False, "error": msg("warn.settingsSaveFailed")}
            if name in allowed_hotkeys:
                self._ghost_update_hotkeys()
            changed = {name: value}
            self._put("settings", changed)
            return {"ok": True, "settings": changed, "state": self._ghost_emit()}

    def set_ghost_opacity(self, value) -> dict:
        self._ghost_ensure()
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 20 <= value <= 100:
            return {"ok": False, "error": msg("ghost.invalidSetting")}
        with self._ghost_lock:
            previous = self.settings.interview_ghost_opacity
            self.settings.interview_ghost_opacity = int(value)
            if not self._persist_settings():
                self.settings.interview_ghost_opacity = previous
                return {"ok": False, "error": msg("warn.settingsSaveFailed")}
            if self._ghost_window is not None:
                self._ghost_window.set_opacity(int(value))
            changed = {"interview_ghost_opacity": int(value)}
            self._put("settings", changed)
            return {"ok": True, "settings": changed, "state": self._ghost_emit()}

    def set_ghost_click_through(self, enabled: bool) -> dict:
        self._ghost_ensure()
        with self._ghost_lock:
            if not isinstance(enabled, bool) or self._ghost_window is None:
                return {"ok": False, "error": msg("ghost.clickThroughUnavailable")}
            try:
                self._ghost_window.set_click_through(enabled)
            except (OSError, ValueError) as exc:
                return {"ok": False, "error": msg("ghost.clickThroughUnavailable"), "reason": str(exc), "state": self._ghost_emit()}
            return {"ok": True, "state": self._ghost_emit()}

    def toggle_ghost_window(self) -> dict:
        self._ghost_ensure()
        with self._ghost_lock:
            if self._ghost_window is None or not self._ghost_window.enabled:
                return {"ok": False, "error": msg("ghost.windowUnavailable")}
            try:
                self._ghost_window.toggle_visible()
            except (OSError, ValueError) as exc:
                return {"ok": False, "error": msg("ghost.windowUnavailable"), "reason": str(exc)}
            return {"ok": True, "state": self._ghost_emit()}

    def begin_ghost_drag(self, keyboard: bool = False) -> dict:
        self._ghost_ensure()
        controller = self._ghost_window
        if not isinstance(keyboard, bool) or controller is None or not controller.enabled:
            return {"ok": False, "error": msg("ghost.windowUnavailable")}
        try:
            controller.begin_move(keyboard)
        except OSError:
            return {"ok": False, "error": msg("ghost.windowUnavailable")}
        return {"ok": True}

    def fit_ghost_height(self, height, scale=1.0) -> dict:
        """Accept CSS content height; the native controller clamps to a monitor."""
        # Fitting must not persist every streaming token or rehydrate the
        # frontend native-state store, which would cause a resize loop.
        return self._ghost_resize("fit_height", height, scale)

    def resize_ghost_width(self, width, scale=1.0) -> dict:
        """Accept a CSS window width from the right-edge handle.

        Like height fitting it neither persists nor emits state: the width is
        saved with the rest of the geometry when Ghost mode ends.
        """
        return self._ghost_resize("set_width", width, scale)

    def _ghost_resize(self, method: str, value, scale) -> dict:
        self._ghost_ensure()
        if (isinstance(value, bool) or not isinstance(value, (int, float))
                or not math.isfinite(value) or not 1 <= value <= 100000
                or isinstance(scale, bool) or not isinstance(scale, (int, float))
                or not math.isfinite(scale) or not .5 <= scale <= 4):
            return {"ok": False, "error": msg("ghost.invalidSetting")}
        with self._ghost_lock:
            controller = self._ghost_window
            if controller is None or not controller.enabled:
                return {"ok": False, "error": msg("ghost.windowUnavailable")}
            try:
                state = getattr(controller, method)(math.ceil(value * scale))
            except (OSError, ValueError):
                return {"ok": False, "error": msg("ghost.windowUnavailable")}
            return {"ok": True, "state": state}

    def ghost_hotkey(self, action: str) -> None:
        self._ghost_ensure()
        if self._ghost_window is None:
            return
        if getattr(self._ghost_window, "restoration_pending", False):
            if action in ("window", "click_through"):
                tray = getattr(self, "_tray_controller", None)
                if tray is not None:
                    tray.restore_window()
                else:
                    self._ghost_restore()
            return
        if not self._ghost_window.enabled:
            return
        if action in ("quick_answer", "full_answer"):
            tier = "quick" if action == "quick_answer" else "full"
            # Trace-only context: the native hotkey has no UI snapshot; the
            # backend admission snapshot is the frozen input either way.
            reply = self.ask_interview_answer(
                "", tier, {"source": "hotkey", "handler_ts": time.time() * 1000.0}
            )
            self._put("ghost_action", {"action": tier})
            if not reply.get("ok") and reply.get("error"):
                self._put("warn", reply["error"])
        elif action == "window":
            self.toggle_ghost_window()
        elif action == "click_through":
            self.set_ghost_click_through(not self._ghost_window.click_through)
        elif action in ("opacity_down", "opacity_up"):
            step = -10 if action == "opacity_down" else 10
            self.set_ghost_opacity(max(20, min(100, self._ghost_window.opacity + step)))
        elif action == "help":
            # Help only presents UI. It must never ask a provider or start a
            # recording; if the overlay is out of reach, make it reachable so
            # the shortcuts remain usable.
            if not self._ghost_window.visible or self._ghost_window.click_through:
                self._ghost_window.restore_reachable()
                self._ghost_emit()
            self._put("ghost_action", {"action": "help"})

    def _ghost_restore(self) -> bool:
        """Single-instance activation is an unconditional mouse-control escape."""
        self._ghost_ensure()
        with self._ghost_lock:
            if self._ghost_window is None:
                return False
            if getattr(self._ghost_window, "restoration_pending", False):
                reply = self.set_interview_ghost_mode(False)
                if not reply.get("ok"):
                    self._put("warn", reply["error"])
                # Continue through the tray's ordinary show/restore path.
                return False
            if not self._ghost_window.enabled:
                return False
            self._ghost_window.restore_reachable()
            self._ghost_emit()
            return True

    def _ghost_hide(self) -> bool:
        self._ghost_ensure()
        with self._ghost_lock:
            if self._ghost_window is None:
                return False
            if getattr(self._ghost_window, "restoration_pending", False):
                reply = self.set_interview_ghost_mode(False)
                if not reply.get("ok"):
                    self._put("warn", reply["error"])
                    return True  # Keep a failed restore visible and retryable.
                return False
            if not self._ghost_window.enabled:
                return False
            if self._ghost_window.visible:
                self._ghost_window.toggle_visible()
            self._ghost_emit()
            return True

    def _ghost_shutdown(self) -> None:
        self._ghost_ensure()
        if self._ghost_window is not None and (self._ghost_window.enabled or getattr(self._ghost_window, "restoration_pending", False)):
            self.set_interview_ghost_mode(False)

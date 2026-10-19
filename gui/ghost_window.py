"""Reversible native Ghost window state, without recording/session ownership.

The private DLL handle deliberately avoids changing pywebview's shared ctypes
prototypes. Display affinity is installed and flushed before the UI changes.
Background-only alpha is a capability, never simulated by fading the text.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes as W
import logging
import os
import threading

log = logging.getLogger(__name__)
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x80
WS_EX_APPWINDOW = 0x40000
WS_EX_LAYERED = 0x80000
WS_EX_TRANSPARENT = 0x20
WS_EX_TOPMOST = 0x8
WDA_EXCLUDEFROMCAPTURE = 0x11
SWP_NOACTIVATE = 0x10
SWP_FRAMECHANGED = 0x20
HWND_TOPMOST = -1
HWND_NOTOPMOST = -2


class _MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", W.DWORD), ("rcMonitor", W.RECT), ("rcWork", W.RECT), ("dwFlags", W.DWORD)]


class _MARGINS(ctypes.Structure):
    _fields_ = [("left", ctypes.c_int), ("right", ctypes.c_int),
                ("top", ctypes.c_int), ("bottom", ctypes.c_int)]


class _BLURBEHIND(ctypes.Structure):
    _fields_ = [("flags", W.DWORD), ("enabled", W.BOOL),
                ("region", W.HRGN), ("transition", W.BOOL)]


class GhostWindowController:
    """Own one real top-level HWND and restore precisely the state we changed."""

    def __init__(self, window, hwnd: int) -> None:
        self.window = window
        self.hwnd = int(hwnd)
        self._lock = threading.RLock()
        self.enabled = False
        self.visible = True
        self.click_through = False
        self.opacity = 85
        self.capture_excluded = False
        self.capture_error = ""
        self.background_opacity_supported = False
        self.compact_geometry_supported = False
        self._saved = None
        self._background_saved = None
        self._minimum_saved = None
        self.last_geometry: dict = {}
        if os.name != "nt":
            raise OSError("Ghost window control requires Windows")
        self._u = ctypes.WinDLL("user32", use_last_error=True)
        prototypes = {
            "GetWindowLongPtrW": ([W.HWND, ctypes.c_int], ctypes.c_ssize_t),
            "SetWindowLongPtrW": ([W.HWND, ctypes.c_int, ctypes.c_ssize_t], ctypes.c_ssize_t),
            "SetWindowDisplayAffinity": ([W.HWND, W.DWORD], W.BOOL),
            "GetWindowDisplayAffinity": ([W.HWND, ctypes.POINTER(W.DWORD)], W.BOOL),
            "GetWindowRect": ([W.HWND, ctypes.POINTER(W.RECT)], W.BOOL),
            "SetWindowPos": ([W.HWND, W.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, W.UINT], W.BOOL),
            "GetWindowTextLengthW": ([W.HWND], ctypes.c_int),
            "GetWindowTextW": ([W.HWND, W.LPWSTR, ctypes.c_int], ctypes.c_int),
            "SetWindowTextW": ([W.HWND, W.LPCWSTR], W.BOOL),
            "MonitorFromRect": ([ctypes.POINTER(W.RECT), W.DWORD], W.HMONITOR),
            "GetMonitorInfoW": ([W.HMONITOR, ctypes.POINTER(_MONITORINFO)], W.BOOL),
            "IsWindow": ([W.HWND], W.BOOL),
            "IsWindowVisible": ([W.HWND], W.BOOL),
        }
        for name, (args, result) in prototypes.items():
            function = getattr(self._u, name)
            function.argtypes, function.restype = args, result

    def _style(self) -> int:
        return int(self._u.GetWindowLongPtrW(self.hwnd, GWL_EXSTYLE))

    def _set_style(self, style: int) -> None:
        ctypes.set_last_error(0)
        previous = self._u.SetWindowLongPtrW(self.hwnd, GWL_EXSTYLE, style)
        if not previous and ctypes.get_last_error():
            raise ctypes.WinError(ctypes.get_last_error())

    def _rect(self) -> dict:
        rect = W.RECT()
        if not self._u.GetWindowRect(self.hwnd, ctypes.byref(rect)):
            raise ctypes.WinError(ctypes.get_last_error())
        return {"x": rect.left, "y": rect.top, "w": rect.right - rect.left, "h": rect.bottom - rect.top}

    def _title(self) -> str:
        buffer = ctypes.create_unicode_buffer(self._u.GetWindowTextLengthW(self.hwnd) + 1)
        self._u.GetWindowTextW(self.hwnd, buffer, len(buffer))
        return buffer.value

    def _set_title(self, title: str) -> None:
        ctypes.set_last_error(0)
        if not self._u.SetWindowTextW(self.hwnd, title):
            error = ctypes.get_last_error()
            raise ctypes.WinError(error) if error else OSError("Could not change the window title")

    def _affinity(self) -> int:
        value = W.DWORD()
        if not self._u.GetWindowDisplayAffinity(self.hwnd, ctypes.byref(value)):
            raise ctypes.WinError(ctypes.get_last_error())
        return value.value

    def _set_affinity(self, value: int) -> None:
        if not self._u.SetWindowDisplayAffinity(self.hwnd, value):
            raise ctypes.WinError(ctypes.get_last_error())
        if self._affinity() != value:
            raise OSError("The window capture-exclusion flag was not retained")
        # A successful API call applies on the next desktop composition.
        self._flush_composition()

    @staticmethod
    def _flush_composition() -> None:
        ctypes.WinDLL("dwmapi").DwmFlush()

    def _minimum(self, width: int, height: int) -> bool:
        """Change WinForms MinimumSize on its UI thread, without recreating HWND."""
        try:
            from System import Action
            from System.Drawing import Size
            from webview.platforms.winforms import BrowserView

            form = BrowserView.instances.get(self.window.uid)
            if form is None:
                return False

            def change():
                if self._minimum_saved is None:
                    self._minimum_saved = (form.MinimumSize.Width, form.MinimumSize.Height)
                form.MinimumSize = Size(width, height)

            if form.InvokeRequired:
                form.Invoke(Action(change))
            else:
                change()
            return True
        except Exception:
            log.debug("Could not change native window minimum", exc_info=True)
            return False

    def _background_composition(self, enabled: bool) -> bool:
        """Expose WebView2's alpha surface to DWM without a color-key window.

        Global layered-window alpha would fade the text too. Keep the HWND
        opaque at that level and let CSS paint only the background's alpha.
        This path must pass the native visual check before release acceptance.
        """
        try:
            from System import Action
            from System.Drawing import Color
            from webview.platforms.winforms import BrowserView

            form = BrowserView.instances.get(self.window.uid)
            if form is None:
                return False
            dwm = ctypes.WinDLL("dwmapi")
            dwm.DwmExtendFrameIntoClientArea.argtypes = [W.HWND, ctypes.POINTER(_MARGINS)]
            dwm.DwmExtendFrameIntoClientArea.restype = ctypes.c_long
            dwm.DwmEnableBlurBehindWindow.argtypes = [W.HWND, ctypes.POINTER(_BLURBEHIND)]
            dwm.DwmEnableBlurBehindWindow.restype = ctypes.c_long

            def apply():
                if enabled:
                    self._background_saved = (form.BackColor, form.browser.web_view.DefaultBackgroundColor)
                    form.BackColor = Color.Black
                    form.browser.web_view.DefaultBackgroundColor = Color.Transparent
                elif self._background_saved is not None:
                    form.BackColor, form.browser.web_view.DefaultBackgroundColor = self._background_saved
                form.Invalidate(True)
                form.Update()

            if form.InvokeRequired:
                form.Invoke(Action(apply))
            else:
                apply()
            edge = -1 if enabled else (1 if getattr(self.window, "shadow", False) else 0)
            margins = _MARGINS(edge, edge, edge, edge)
            frame_result = dwm.DwmExtendFrameIntoClientArea(self.hwnd, ctypes.byref(margins))
            blur = _BLURBEHIND(1, bool(enabled), None, False)
            blur_result = dwm.DwmEnableBlurBehindWindow(self.hwnd, ctypes.byref(blur))
            if frame_result < 0 or blur_result < 0:
                raise OSError(f"DWM composition failed: frame={frame_result}, alpha={blur_result}")
            dwm.DwmFlush()
            if not enabled:
                self._background_saved = None
            return True
        except Exception:
            log.debug("Background alpha composition is unavailable", exc_info=True)
            if enabled and self._background_saved is not None:
                self._background_composition(False)
            return False

    def _restore_minimum(self) -> None:
        if self._minimum_saved is not None and not self._minimum(*self._minimum_saved):
            raise OSError("Could not restore the native window minimum size")

    def _restore_background(self) -> None:
        if self._background_saved is not None and not self._background_composition(False):
            raise OSError("Could not restore the native window background")

    @property
    def restoration_pending(self) -> bool:
        with self._lock:
            return self._saved is not None and not self.enabled

    def _clamp(self, geometry: dict) -> dict:
        current = self._rect()
        values = {key: int(geometry.get(key, current[key])) for key in ("x", "y", "w", "h")}
        rect = W.RECT(values["x"], values["y"], values["x"] + values["w"], values["y"] + values["h"])
        monitor = self._u.MonitorFromRect(ctypes.byref(rect), 2)
        info = _MONITORINFO()
        info.cbSize = ctypes.sizeof(info)
        if monitor and self._u.GetMonitorInfoW(monitor, ctypes.byref(info)):
            work = info.rcWork
            minimum = (560, 320) if self.compact_geometry_supported else (900, 640)
            values["w"] = min(max(minimum[0], values["w"]), work.right - work.left)
            values["h"] = min(max(minimum[1], values["h"]), work.bottom - work.top)
            values["x"] = max(work.left, min(values["x"], work.right - values["w"]))
            values["y"] = max(work.top, min(values["y"], work.bottom - values["h"]))
        return values

    def _place(self, geometry: dict, *, topmost: bool) -> None:
        if not self._u.SetWindowPos(
            self.hwnd, W.HWND(HWND_TOPMOST if topmost else HWND_NOTOPMOST),
            geometry["x"], geometry["y"], geometry["w"], geometry["h"],
            SWP_NOACTIVATE | SWP_FRAMECHANGED,
        ):
            raise ctypes.WinError(ctypes.get_last_error())

    def enter(self, geometry: dict | None = None, opacity: int = 85) -> dict:
        with self._lock:
            if self.enabled:
                return self.snapshot()
            # A failed exit still owns the original snapshot. Do not replace
            # it with a partially restored window on the next entry.
            if self._saved is not None:
                self.exit()
                if self.restoration_pending:
                    raise OSError(self.capture_error or "Window restoration is incomplete")
            self._saved = {"style": self._style(), "rect": self._rect(), "title": self._title(), "affinity": self._affinity()}
            self.capture_error = ""
            try:
                self._set_affinity(WDA_EXCLUDEFROMCAPTURE)
                self.capture_excluded = True
            except OSError as exc:
                self.capture_excluded = False
                self.capture_error = str(exc)
            try:
                self.background_opacity_supported = self._background_composition(True)
                self.compact_geometry_supported = self._minimum(560, 320)
                self._set_style((self._style() | WS_EX_TOOLWINDOW) & ~WS_EX_APPWINDOW & ~WS_EX_TRANSPARENT)
                self._set_title("Me/Them")
                self.opacity = max(20, min(100, int(opacity)))
                self.enabled = True
                self.visible = True
                self.click_through = False
                self._place(self._clamp(geometry or {**self._saved["rect"], "w": 900, "h": 540}), topmost=True)
            except Exception:
                self.exit()
                raise
            return self.snapshot()

    def exit(self) -> dict:
        with self._lock:
            if not self._u.IsWindow(self.hwnd):
                self.enabled = False
                self.visible = False
                self.click_through = False
                self.capture_excluded = False
                self.capture_error = ""
                self.background_opacity_supported = False
                self.compact_geometry_supported = False
                self._saved = None
                self._minimum_saved = None
                self._background_saved = None
                return self.snapshot()
            if self._saved is None:
                return self.snapshot()
            if self.enabled:
                self.last_geometry = self._rect()
            saved = self._saved
            # Restore input first; failures must never leave an invisible mouse trap.
            errors = []
            for restore in (
                lambda: self._set_style(saved["style"]),
                self._restore_minimum,
                self._restore_background,
                lambda: self._set_title(saved["title"]),
                lambda: self._place(saved["rect"], topmost=bool(saved["style"] & WS_EX_TOPMOST)),
                lambda: self._set_affinity(saved["affinity"]),
            ):
                try:
                    restore()
                except Exception as exc:
                    errors.append(str(exc))
                    log.warning("Could not restore Ghost window state: %s", exc)
            self.enabled = False
            self.background_opacity_supported = False
            # Report effective OS state even when a restore call failed.
            for field, read in (
                ("click_through", lambda: bool(self._style() & WS_EX_TRANSPARENT)),
                ("capture_excluded", lambda: self._affinity() == WDA_EXCLUDEFROMCAPTURE),
            ):
                try:
                    setattr(self, field, read())
                except Exception as exc:
                    errors.append(str(exc))
            if not self.visible:
                try:
                    self.window.show()
                    self.visible = True
                except Exception as exc:
                    errors.append(str(exc))
            self.capture_error = "; ".join(errors)
            if not errors:
                self._saved = None
                self._minimum_saved = None
            return self.snapshot()

    def set_opacity(self, value: int) -> dict:
        with self._lock:
            self.opacity = max(20, min(100, int(value)))
            # The Svelte surface only applies background alpha if the native
            # compositor supports it. Global window alpha would dim all text.
            return self.snapshot()

    def set_click_through(self, enabled: bool) -> dict:
        with self._lock:
            if enabled and (not self.enabled or not self.visible):
                raise ValueError("Click-through requires a visible Ghost window")
            style = self._style()
            if enabled:
                previous_style = style
                style |= WS_EX_LAYERED | WS_EX_TRANSPARENT
                # Layered windows require initialization; alpha 255 preserves
                # the text rather than simulating background-only transparency.
                self._set_style(style)
                function = self._u.SetLayeredWindowAttributes
                function.argtypes = [W.HWND, W.DWORD, W.BYTE, W.DWORD]
                function.restype = W.BOOL
                if not function(self.hwnd, 0, 255, 2):
                    error = ctypes.get_last_error()
                    self._set_style(previous_style)
                    raise ctypes.WinError(error) if error else OSError("Could not initialize the layered window")
            else:
                style &= ~WS_EX_TRANSPARENT
                if self._saved is not None and not self._saved["style"] & WS_EX_LAYERED:
                    style &= ~WS_EX_LAYERED
                self._set_style(style)
            self.click_through = bool(enabled)
            return self.snapshot()

    def toggle_visible(self) -> dict:
        with self._lock:
            self.set_click_through(False)
            if self.visible:
                self.window.hide()
                self.visible = False
            else:
                self.restore_reachable()
            return self.snapshot()

    def begin_move(self, keyboard: bool = False) -> None:
        """Use the native move loop, including its arrow/Enter/Escape behavior."""
        with self._lock:
            if not self.enabled or not self.visible or self.click_through:
                return
            self._u.ReleaseCapture.argtypes = []
            self._u.ReleaseCapture.restype = W.BOOL
            self._u.SendMessageW.argtypes = [W.HWND, W.UINT, W.WPARAM, W.LPARAM]
            self._u.SendMessageW.restype = ctypes.c_ssize_t
            self._u.ReleaseCapture()
            if keyboard:
                self._u.SendMessageW(self.hwnd, 0x0112, 0xF010, 0)
            else:
                self._u.SendMessageW(self.hwnd, 0x00A1, 2, 0)

    def restore_reachable(self) -> dict:
        with self._lock:
            self.set_click_through(False)
            exclusion_error = ""
            if self.enabled and not self._u.IsWindowVisible(self.hwnd):
                try:
                    # Win10 can restore a protected hidden window as a black
                    # capture surface. Reset only while hidden, then prime
                    # exclusion before Show; never clear it on a visible window.
                    # GetWindowDisplayAffinity reports 0 while hidden, so defer
                    # readback until after Show rather than using _set_affinity.
                    for affinity in (0, WDA_EXCLUDEFROMCAPTURE):
                        if not self._u.SetWindowDisplayAffinity(self.hwnd, affinity):
                            raise ctypes.WinError(ctypes.get_last_error())
                    self._flush_composition()
                except OSError as exc:
                    exclusion_error = str(exc)
            self.window.show()
            self.window.restore()
            if self.enabled:
                self._place(self._clamp(self._rect()), topmost=True)
                try:
                    # Retry even after a hidden prime failure: clearing 0 may
                    # have succeeded, so never leave the visible install out.
                    self._set_affinity(WDA_EXCLUDEFROMCAPTURE)
                    self.capture_excluded = True
                    self.capture_error = ""
                except OSError as exc:
                    self.capture_excluded = False
                    self.capture_error = "; ".join(part for part in (exclusion_error, str(exc)) if part)
            self.visible = True
            return self.snapshot()

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "enabled": self.enabled, "visible": self.visible,
                "capture_excluded": self.capture_excluded, "capture_error": self.capture_error,
                "click_through": self.click_through, "opacity": self.opacity,
                "background_opacity_supported": self.background_opacity_supported,
                "compact_geometry_supported": self.compact_geometry_supported,
                "restoration_pending": self.restoration_pending,
                "geometry": self._rect() if self.enabled else dict(self.last_geometry),
            }

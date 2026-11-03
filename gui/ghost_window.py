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
import sys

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
        self._qt_adapter = None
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
        if self._style() == style:
            return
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
            qt = self._qt_window()
            if qt is not None:
                previous = qt.minimum(width, height, self._dpi_scale())
                if self._minimum_saved is None:
                    self._minimum_saved = previous
                return True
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

    def _qt_window(self):
        backend = sys.modules.get("webview.platforms.qt")
        if backend is None:
            return None
        adapter = getattr(self, "_qt_adapter", None)
        if adapter is None:
            widget = backend.BrowserView.instances.get(self.window.uid)
            if widget is None:
                return None
            from gui.qt_window import QtWindowAdapter
            adapter = self._qt_adapter = QtWindowAdapter(widget)
        return adapter

    def _background_composition(self, enabled: bool) -> bool:
        """Use a real alpha-capable surface; API acceptance alone is no proof."""
        try:
            qt = self._qt_window()
            if qt is not None:
                # Qt allocates a per-pixel surface before showing the HWND.
                # Ordinary UI paints its own opaque CSS on the same surface.
                return not enabled or qt.background_available()
            # Windowed WinForms/WebView2 flattened the transparent page onto
            # white in our real backdrop check. DWM S_OK must not claim support.
            return False
        except Exception:
            log.debug("Background alpha composition is unavailable", exc_info=True)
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
            scale = self._dpi_scale()
            minimum = (round(520 * scale), round(180 * scale)) if self.compact_geometry_supported else (900, 640)
            values["w"] = min(max(minimum[0], values["w"]), work.right - work.left)
            values["h"] = min(max(minimum[1], values["h"]), work.bottom - work.top)
            values["x"] = max(work.left, min(values["x"], work.right - values["w"]))
            values["y"] = max(work.top, min(values["y"], work.bottom - values["h"]))
        return values

    def _dpi_scale(self) -> float:
        function = getattr(self._u, "GetDpiForWindow", None)
        if function is None:
            return 1.0
        function.argtypes, function.restype = [W.HWND], W.UINT
        return (function(self.hwnd) or 96) / 96

    def fit_height(self, height: int) -> dict:
        """Fit answer content without changing width or leaving the work area."""
        with self._lock:
            if not self.enabled:
                raise ValueError("Ghost mode is not active")
            current = self._rect()
            requested = {**current, "h": height}
            rect = W.RECT(current["x"], current["y"], current["x"] + current["w"], current["y"] + current["h"])
            monitor = self._u.MonitorFromRect(ctypes.byref(rect), 2)
            info = _MONITORINFO()
            info.cbSize = ctypes.sizeof(info)
            if monitor and self._u.GetMonitorInfoW(monitor, ctypes.byref(info)):
                requested["h"] = min(height, round((info.rcWork.bottom - info.rcWork.top) * .9))
            target = self._clamp(requested)
            if target != current:
                self._place(target, topmost=True)
            return self.snapshot()

    def set_width(self, width: int) -> dict:
        """Move the right edge; position and height stay, the work area bounds it."""
        with self._lock:
            if not self.enabled:
                raise ValueError("Ghost mode is not active")
            current = self._rect()
            requested = {**current, "w": width}
            # Bound the right edge by the CURRENT monitor before ``_clamp``:
            # an oversized rect would otherwise pick a neighbouring monitor
            # and move the window onto it.
            rect = W.RECT(current["x"], current["y"], current["x"] + current["w"], current["y"] + current["h"])
            monitor = self._u.MonitorFromRect(ctypes.byref(rect), 2)
            info = _MONITORINFO()
            info.cbSize = ctypes.sizeof(info)
            if monitor and self._u.GetMonitorInfoW(monitor, ctypes.byref(info)):
                requested["w"] = min(width, info.rcWork.right - current["x"])
            target = self._clamp(requested)
            if target != current:
                self._place(target, topmost=True)
            return self.snapshot()

    def _place(self, geometry: dict, *, topmost: bool) -> None:
        qt = self._qt_window()
        if qt is not None:
            qt.place(geometry, self._dpi_scale())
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
            qt = self._qt_window()
            if qt is not None:
                self._replace_qt_handle(qt.switch_flags(True))
                self.visible = False
            try:
                if qt is not None:
                    if not self._u.SetWindowDisplayAffinity(self.hwnd, WDA_EXCLUDEFROMCAPTURE):
                        raise ctypes.WinError(ctypes.get_last_error())
                    self._flush_composition()
                else:
                    self._set_affinity(WDA_EXCLUDEFROMCAPTURE)
                self.capture_excluded = True
            except OSError as exc:
                self.capture_excluded = False
                self.capture_error = str(exc)
            try:
                self.background_opacity_supported = self._background_composition(True)
                scale = self._dpi_scale()
                self.compact_geometry_supported = self._minimum(round(520 * scale), round(180 * scale))
                self._set_style((self._style() | WS_EX_TOOLWINDOW) & ~WS_EX_APPWINDOW & ~WS_EX_TRANSPARENT)
                self._set_title("Me/Them")
                self.opacity = max(20, min(100, int(opacity)))
                self.enabled = True
                self.visible = True
                self.click_through = False
                self._place(self._clamp(geometry or {**self._saved["rect"], "w": round(600 * scale), "h": round(220 * scale)}), topmost=True)
                if qt is not None:
                    qt.call(qt.widget.show)
                    try:
                        self._set_affinity(WDA_EXCLUDEFROMCAPTURE)
                        self.capture_excluded, self.capture_error = True, ""
                    except OSError as exc:
                        self.capture_excluded, self.capture_error = False, str(exc)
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
            qt = self._qt_window()
            if qt is not None:
                try:
                    self._replace_qt_handle(qt.switch_flags(False))
                    self.visible = False
                except OSError as exc:
                    errors.append(str(exc))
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
                    if qt is not None:
                        qt.call(qt.widget.show)
                    else:
                        self.window.show()
                    self.visible = True
                except Exception as exc:
                    errors.append(str(exc))
            self.capture_error = "; ".join(errors)
            if not errors:
                self._saved = None
                self._minimum_saved = None
            return self.snapshot()

    def _replace_qt_handle(self, hwnd: int) -> None:
        self.hwnd = hwnd
        callback = getattr(self, "on_handle_changed", None)
        if callback is not None:
            callback(hwnd)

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
                if not previous_style & WS_EX_LAYERED:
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
                qt = self._qt_window()
                if qt is not None:
                    qt.call(qt.widget.hide)
                else:
                    self.window.hide()
                self.visible = False
            else:
                self.restore_reachable()
            return self.snapshot()

    def begin_move(self, keyboard: bool = False) -> None:
        """Enter the native move loop on the HWND's owning UI thread."""
        with self._lock:
            if not self.enabled or not self.visible or self.click_through:
                return
        def move():
            if not self.enabled or not self.visible or self.click_through:
                return
            self._u.ReleaseCapture.argtypes, self._u.ReleaseCapture.restype = [], W.BOOL
            self._u.SendMessageW.argtypes = [W.HWND, W.UINT, W.WPARAM, W.LPARAM]
            self._u.SendMessageW.restype = ctypes.c_ssize_t
            self._u.ReleaseCapture()
            self._u.SendMessageW(self.hwnd, 0x0112 if keyboard else 0x00A1,
                                 0xF010 if keyboard else 2, 0)

        # The system move loop runs until Enter/Escape or mouse-up. Do not
        # keep an RPC or the controller lock waiting for that user action.
        qt = self._qt_window()
        if qt is not None:
            qt.post(move)
            return
        from System import Action
        from webview.platforms.winforms import BrowserView

        form = BrowserView.instances.get(self.window.uid)
        if form is None:
            raise OSError("The native window is not available")
        form.BeginInvoke(Action(move))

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
            qt = self._qt_window()
            if qt is not None:
                qt.call(qt.widget.show)
                qt.call(qt.widget.showNormal)
            else:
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

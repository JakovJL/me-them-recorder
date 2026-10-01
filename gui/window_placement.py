"""Work-area expansion for the frameless window.

A WinForms borderless (and pywebview ``toggle_fullscreen``) window maximized
to the monitor covers the Windows taskbar. The app's full-screen mode instead
fills the monitor's WORK area — the taskbar stays visible — and restores the
exact previous rectangle on exit. Geometry only: the window stays frameless,
no border style is touched.
"""
from __future__ import annotations

import ctypes
import logging
import os
from ctypes import wintypes

log = logging.getLogger(__name__)

MONITOR_DEFAULTTONEAREST = 2
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010

Rect = tuple[int, int, int, int]

_user32_ready = False


class _RECT(ctypes.Structure):
    _fields_ = [
        ("left", wintypes.LONG),
        ("top", wintypes.LONG),
        ("right", wintypes.LONG),
        ("bottom", wintypes.LONG),
    ]


class _MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", _RECT),
        ("rcWork", _RECT),
        ("dwFlags", wintypes.DWORD),
    ]


def _user32():
    """The configured user32; argtypes keep 64-bit handles intact."""
    global _user32_ready
    user32 = ctypes.windll.user32
    if not _user32_ready:
        user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(_RECT)]
        user32.GetWindowRect.restype = wintypes.BOOL
        user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
        user32.MonitorFromWindow.restype = wintypes.HMONITOR
        user32.GetMonitorInfoW.argtypes = [
            wintypes.HMONITOR,
            ctypes.POINTER(_MONITORINFO),
        ]
        user32.GetMonitorInfoW.restype = wintypes.BOOL
        user32.SetWindowPos.argtypes = [
            wintypes.HWND,
            wintypes.HWND,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.UINT,
        ]
        user32.SetWindowPos.restype = wintypes.BOOL
        _user32_ready = True
    return user32


def window_rect(hwnd: int) -> Rect | None:
    """The window's current (left, top, width, height), or None."""
    if os.name != "nt":
        return None
    rect = _RECT()
    try:
        if not _user32().GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect)):
            return None
    except (AttributeError, OSError, TypeError, ValueError):
        return None
    return (rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top)


def work_area(hwnd: int) -> Rect | None:
    """The work area (left, top, width, height) of the window's monitor."""
    if os.name != "nt":
        return None
    try:
        user32 = _user32()
        monitor = user32.MonitorFromWindow(
            wintypes.HWND(hwnd), MONITOR_DEFAULTTONEAREST
        )
        info = _MONITORINFO()
        info.cbSize = ctypes.sizeof(_MONITORINFO)
        if not monitor or not user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
            return None
    except (AttributeError, OSError, TypeError, ValueError):
        return None
    work = info.rcWork
    return (work.left, work.top, work.right - work.left, work.bottom - work.top)


def move_window(hwnd: int, rect: Rect) -> bool:
    """Place the window at ``rect`` without touching z-order or focus."""
    if os.name != "nt":
        return False
    left, top, width, height = rect
    try:
        return bool(
            _user32().SetWindowPos(
                wintypes.HWND(hwnd),
                None,
                left,
                top,
                width,
                height,
                SWP_NOZORDER | SWP_NOACTIVATE,
            )
        )
    except (AttributeError, OSError, TypeError, ValueError):
        return False


class WorkAreaMaximizer:
    """Toggle one window between its saved rectangle and the monitor work area.

    The saved rectangle is captured on expansion, so the exact window size and
    position come back on exit. Failures never leave a half-applied state: a
    failed expansion stays windowed, a failed restore stays expanded (and the
    request can be retried).
    """

    def __init__(self, hwnd: int) -> None:
        self._hwnd = hwnd
        self._saved: Rect | None = None

    @property
    def active(self) -> bool:
        return self._saved is not None

    def set(self, enabled: bool) -> bool:
        """Apply the requested state; False when the window could not move."""
        if bool(enabled) == self.active:
            return True
        if enabled:
            rect = window_rect(self._hwnd)
            area = work_area(self._hwnd)
            if rect is None or area is None or not move_window(self._hwnd, area):
                return False
            self._saved = rect
            return True
        saved = self._saved
        if saved is None:
            return True
        if not move_window(self._hwnd, saved):
            return False
        self._saved = None
        return True

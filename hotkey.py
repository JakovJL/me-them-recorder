"""Windows global hotkey registration through a hidden message window."""
from __future__ import annotations

import ctypes
import logging
import threading
from ctypes import wintypes
from typing import Callable

log = logging.getLogger(__name__)

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312
WM_CLOSE = 0x0010
WM_DESTROY = 0x0002
WM_REREGISTER_HOTKEYS = 0x8007
WM_RETRY_HOTKEYS = 0x8008

VK_MAP = {
    **{chr(code + 0x41).lower(): code + 0x41 for code in range(26)},
    **{f"f{code}": 0x6F + code for code in range(1, 13)},
    "space": 0x20,
    "enter": 0x0D,
    "esc": 0x1B,
    "tab": 0x09,
    **{str(code): 0x30 + code for code in range(10)},
}

MOD_MAP = {
    "alt": MOD_ALT,
    "ctrl": MOD_CONTROL,
    "control": MOD_CONTROL,
    "shift": MOD_SHIFT,
    "win": MOD_WIN,
}


class HotkeyManager:
    """Register start/stop hotkeys and dispatch callbacks on a worker thread."""

    HOTKEY_IDS = {
        "start": 1, "stop": 2,
        "ghost_quick_answer": 3, "ghost_full_answer": 4,
        "ghost_window": 5, "ghost_click_through": 6,
        "ghost_opacity_down": 7, "ghost_opacity_up": 8,
        "ghost_help": 9,
    }

    def __init__(self, callbacks: dict[str, Callable], hotkeys: dict[str, str]) -> None:
        self._callbacks = callbacks
        self._hotkeys = dict(hotkeys)
        self._thread: threading.Thread | None = None
        self._running = False
        self._registered: set[str] = set()
        self._registration_errors: dict[str, int] = {}
        self._hwnd = None
        self._wndproc = None
        self._lock = threading.RLock()
        self._registration_ready = threading.Event()

    @property
    def registered(self) -> set[str]:
        with self._lock:
            return set(self._registered)

    @property
    def registration_errors(self) -> dict[str, int]:
        with self._lock:
            return dict(self._registration_errors)

    @staticmethod
    def _parse(hotkey: str) -> tuple[int | None, int | None]:
        """Parse a value such as ``alt+r`` into RegisterHotKey arguments."""
        parts = str(hotkey or "").strip().lower().split("+")
        if not parts or not any(parts):
            return None, None
        modifiers = MOD_NOREPEAT
        virtual_key = None
        for part in parts:
            part = part.strip()
            if part in MOD_MAP:
                modifiers |= MOD_MAP[part]
            elif part in VK_MAP and virtual_key is None:
                virtual_key = VK_MAP[part]
            else:
                return None, None
        if virtual_key is None:
            return None, None
        return modifiers, virtual_key

    def start(self) -> None:
        if self._thread is not None:
            return
        self._running = True
        self._thread = threading.Thread(
            target=self._message_loop,
            name="hotkey",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        with self._lock:
            self._running = False
            hwnd = self._hwnd
        if hwnd is not None:
            try:
                user32 = ctypes.windll.user32
                user32.PostMessageW.argtypes = [
                    wintypes.HWND,
                    wintypes.UINT,
                    wintypes.WPARAM,
                    wintypes.LPARAM,
                ]
                user32.PostMessageW.restype = wintypes.BOOL
                user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
            except (AttributeError, OSError):
                log.debug("could not close hotkey window", exc_info=True)
        if self._thread is not None:
            self._thread.join(timeout=2)
            self._thread = None
        with self._lock:
            self._registered.clear()
            self._registration_errors.clear()

    def reregister(self, hotkeys: dict[str, str]) -> None:
        with self._lock:
            self._hotkeys = dict(hotkeys)
        self._post_registration_command(WM_REREGISTER_HOTKEYS)

    def retry_failed(self) -> bool:
        """Retry missing bindings on the owner thread, keeping working ones."""
        return self._post_registration_command(WM_RETRY_HOTKEYS)

    def _post_registration_command(self, message: int) -> bool:
        with self._lock:
            if self._hwnd is None:
                return False
            self._registration_ready.clear()
            hwnd = self._hwnd
        # RegisterHotKey belongs to the thread owning the message window.
        # A bridge/GUI thread must ask that thread to change registrations.
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.PostMessageW.restype = wintypes.BOOL
        if user32.PostMessageW(hwnd, message, 0, 0):
            return self._registration_ready.wait(timeout=2)
        log.warning("could not request hotkey registration: Windows error %s", ctypes.get_last_error())
        return False

    def _register_all(self) -> None:
        with self._lock:
            self._register_all_locked()

    def _register_all_locked(self) -> None:
        user32 = ctypes.windll.user32
        for name, value in self._hotkeys.items():
            if name in self._registered:
                continue
            hotkey_id = self.HOTKEY_IDS.get(name)
            if hotkey_id is None or not str(value or "").strip():
                continue
            modifiers, virtual_key = self._parse(value)
            if modifiers is None or virtual_key is None:
                self._registration_errors[name] = 87  # ERROR_INVALID_PARAMETER
                log.warning("invalid hotkey %s: %s", name, value)
                continue
            if user32.RegisterHotKey(self._hwnd, hotkey_id, modifiers, virtual_key):
                self._registered.add(name)
                self._registration_errors.pop(name, None)
                log.info("registered hotkey %s: %s", name, value)
            else:
                # windll does not mirror the native error into ctypes' private
                # last-error slot. Read it immediately, before logging calls.
                try:
                    code = int(ctypes.windll.kernel32.GetLastError())
                except (AttributeError, OSError):
                    code = 0
                self._registration_errors[name] = code
                log.warning("could not register hotkey %s: %s (Windows error %s)", name, value, code)

    def _message_loop(self) -> None:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32

        WNDPROCTYPE = ctypes.WINFUNCTYPE(
            ctypes.c_ssize_t,
            wintypes.HWND,
            wintypes.UINT,
            wintypes.WPARAM,
            wintypes.LPARAM,
        )

        class WNDCLASS(ctypes.Structure):
            _fields_ = [
                ("style", wintypes.UINT),
                ("lpfnWndProc", WNDPROCTYPE),
                ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int),
                ("hInstance", wintypes.HINSTANCE),
                ("hIcon", wintypes.HICON),
                ("hCursor", wintypes.HANDLE),
                ("hbrBackground", wintypes.HBRUSH),
                ("lpszMenuName", wintypes.LPCWSTR),
                ("lpszClassName", wintypes.LPCWSTR),
            ]

        user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASS)]
        user32.RegisterClassW.restype = wintypes.ATOM
        user32.CreateWindowExW.argtypes = [
            wintypes.DWORD,
            wintypes.LPCWSTR,
            wintypes.LPCWSTR,
            wintypes.DWORD,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.HWND,
            wintypes.HMENU,
            wintypes.HINSTANCE,
            wintypes.LPVOID,
        ]
        user32.CreateWindowExW.restype = wintypes.HWND
        user32.RegisterHotKey.argtypes = [
            wintypes.HWND,
            ctypes.c_int,
            wintypes.UINT,
            wintypes.UINT,
        ]
        user32.RegisterHotKey.restype = wintypes.BOOL
        user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.UnregisterHotKey.restype = wintypes.BOOL
        user32.DestroyWindow.argtypes = [wintypes.HWND]
        user32.DestroyWindow.restype = wintypes.BOOL
        user32.GetMessageW.argtypes = [
            ctypes.POINTER(wintypes.MSG),
            wintypes.HWND,
            wintypes.UINT,
            wintypes.UINT,
        ]
        user32.GetMessageW.restype = wintypes.BOOL
        user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
        user32.TranslateMessage.restype = wintypes.BOOL
        user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
        user32.DispatchMessageW.restype = ctypes.c_ssize_t
        user32.DefWindowProcW.argtypes = [
            wintypes.HWND,
            wintypes.UINT,
            wintypes.WPARAM,
            wintypes.LPARAM,
        ]
        user32.DefWindowProcW.restype = ctypes.c_ssize_t
        kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
        kernel32.GetModuleHandleW.restype = wintypes.HMODULE
        user32.PostQuitMessage.argtypes = [ctypes.c_int]
        user32.PostQuitMessage.restype = None

        def wndproc(hwnd, message, wparam, lparam):
            if message in (WM_REREGISTER_HOTKEYS, WM_RETRY_HOTKEYS):
                with self._lock:
                    if message == WM_REREGISTER_HOTKEYS:
                        for hotkey_id in self.HOTKEY_IDS.values():
                            user32.UnregisterHotKey(hwnd, hotkey_id)
                        self._registered.clear()
                        self._registration_errors.clear()
                    try:
                        self._register_all_locked()
                    finally:
                        self._registration_ready.set()
                return 0
            if message == WM_HOTKEY:
                for name, hotkey_id in self.HOTKEY_IDS.items():
                    if hotkey_id == wparam and name in self._callbacks:
                        try:
                            # Provider admission, native UI Invoke and settings
                            # writes must not block the hotkey message pump.
                            threading.Thread(target=self._callbacks[name], name=f"action-{name}", daemon=True).start()
                        except Exception:  # noqa: BLE001
                            log.exception("hotkey callback error: %s", name)
                return 0
            if message == WM_CLOSE:
                user32.DestroyWindow(hwnd)
                return 0
            if message == WM_DESTROY:
                with self._lock:
                    self._running = False
                    if self._hwnd == hwnd:
                        self._hwnd = None
                user32.PostQuitMessage(0)
                return 0
            return user32.DefWindowProcW(hwnd, message, wparam, lparam)

        self._wndproc = WNDPROCTYPE(wndproc)
        window_class = WNDCLASS()
        window_class.lpfnWndProc = self._wndproc
        window_class.lpszClassName = "MeThemHotkeyWindow"
        window_class.hInstance = kernel32.GetModuleHandleW(None)
        if not user32.RegisterClassW(ctypes.byref(window_class)):
            log.error("could not register hotkey window class")
            return

        self._hwnd = user32.CreateWindowExW(
            0,
            window_class.lpszClassName,
            "MeThemHotkey",
            0,
            0,
            0,
            0,
            0,
            wintypes.HWND(-3),  # HWND_MESSAGE
            None,
            window_class.hInstance,
            None,
        )
        if not self._hwnd:
            log.error("could not create hotkey window")
            return

        with self._lock:
            if not self._running:
                user32.DestroyWindow(self._hwnd)
                self._hwnd = None
                return
            self._register_all_locked()
        message = wintypes.MSG()
        while self._running:
            result = user32.GetMessageW(ctypes.byref(message), 0, 0, 0)
            if result <= 0:
                break
            user32.TranslateMessage(ctypes.byref(message))
            user32.DispatchMessageW(ctypes.byref(message))

        with self._lock:
            hwnd = self._hwnd
            if hwnd is not None:
                for hotkey_id in self.HOTKEY_IDS.values():
                    user32.UnregisterHotKey(hwnd, hotkey_id)
                self._registered.clear()
                self._registration_errors.clear()
                self._hwnd = None
        if hwnd is not None:
            user32.DestroyWindow(hwnd)

"""Single-instance guard: one application process per writable data root.

The settings model is "in-memory snapshot, atomically rewritten on save".
Two processes sharing one data root therefore hold two snapshots, and
whichever saves later silently deletes everything the other wrote between
its load and its save — an alpha build lost a whole Custom API profiles
list that way. The guard closes the class at the source: a second launch
against the same data root never becomes a second writer. It signals the
running instance (which restores its window through the tray's path) and
exits instead.

The lock is keyed on the resolved data root, so deliberately parallel
copies keep working: release smoke tests, ``ME_THEM_DATA_DIR`` sandboxes,
and a dev run beside an installed build all use different roots and never
contend.
"""
from __future__ import annotations

import ctypes
import hashlib
import logging
import os
import threading
from ctypes import wintypes
from pathlib import Path
from typing import Callable, Optional

log = logging.getLogger(__name__)

ERROR_ALREADY_EXISTS = 183
WAIT_FAILED = 0xFFFFFFFF
INFINITE = 0xFFFFFFFF
EVENT_MODIFY_STATE = 0x0002

_MUTEX_PREFIX = "Local\\MeThemRecorder-Instance-"
_EVENT_PREFIX = "Local\\MeThemRecorder-Activate-"

if os.name == "nt":
    # use_last_error=True is required: the plain windll accessor lets
    # intervening ctypes calls clobber GetLastError, and a false
    # ERROR_ALREADY_EXISTS would refuse a perfectly legal first launch.
    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _CreateMutexW = _k32.CreateMutexW
    _CreateMutexW.restype = ctypes.c_void_p
    _CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    _CreateEventW = _k32.CreateEventW
    _CreateEventW.restype = ctypes.c_void_p
    _CreateEventW.argtypes = [
        ctypes.c_void_p,
        wintypes.BOOL,
        wintypes.BOOL,
        wintypes.LPCWSTR,
    ]
    _OpenEventW = _k32.OpenEventW
    _OpenEventW.restype = ctypes.c_void_p
    _OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    _SetEvent = _k32.SetEvent
    _SetEvent.argtypes = [ctypes.c_void_p]
    _ResetEvent = _k32.ResetEvent
    _ResetEvent.argtypes = [ctypes.c_void_p]
    _WaitForSingleObject = _k32.WaitForSingleObject
    _WaitForSingleObject.argtypes = [ctypes.c_void_p, wintypes.DWORD]
    _CloseHandle = _k32.CloseHandle
    _CloseHandle.argtypes = [ctypes.c_void_p]


def names_for(data_root: Path) -> tuple[str, str]:
    """Stable (mutex, event) kernel-object names for one data root."""
    token = hashlib.sha256(
        str(data_root.resolve()).lower().encode("utf-8")
    ).hexdigest()[:16]
    return f"{_MUTEX_PREFIX}{token}", f"{_EVENT_PREFIX}{token}"


def _close(handle: Optional[int]) -> None:
    if handle:
        _CloseHandle(ctypes.c_void_p(handle))


class SingleInstanceGuard:
    """Owns the per-root mutex; listens for activation requests.

    ``acquire`` returns ``None`` when another process already holds the
    lock — after poking that process to bring its window back. The primary
    keeps both handles alive for the process lifetime (a waiter thread
    blocks on the activation event) and may ``release`` them explicitly,
    which exists for tests: Windows closes the handles on process exit
    regardless.
    """

    def __init__(self) -> None:
        self._mutex: Optional[int] = None
        self._event: Optional[int] = None
        self._waiter: Optional[threading.Thread] = None

    @property
    def primary(self) -> bool:
        return self._mutex is not None

    def start_waiter(self, on_activate: Callable[[], None]) -> None:
        """Wake ``on_activate`` every time another instance asks for focus.

        Safe to call only on the primary. The thread is a daemon: process
        exit must never wait on it. The event is auto-reset; the explicit
        ResetEvent is belt-and-suspenders should it ever become manual.
        """
        if not self._event:
            return
        event = ctypes.c_void_p(self._event)

        def _wait() -> None:
            while True:
                if _WaitForSingleObject(event, INFINITE) == WAIT_FAILED:
                    return  # handle closed during shutdown
                _ResetEvent(event)
                try:
                    on_activate()
                except Exception:  # noqa: BLE001 - the waiter must survive
                    log.exception("single-instance activation failed")

        self._waiter = threading.Thread(
            target=_wait, name="single-instance", daemon=True
        )
        self._waiter.start()

    def release(self) -> None:
        _close(self._event)
        _close(self._mutex)
        self._event = None
        self._mutex = None


def acquire(data_root: Path) -> Optional[SingleInstanceGuard]:
    """Claim the data root, or ``None`` when an instance already runs there.

    Non-Windows platforms have no guard (the app is Windows-first; the
    function stays usable everywhere for tests and future ports).
    """
    if os.name != "nt":
        return SingleInstanceGuard()

    mutex_name, event_name = names_for(data_root)
    mutex = _CreateMutexW(None, False, mutex_name)
    if not mutex:
        log.warning(
            "single-instance: could not create the mutex (error %d)",
            ctypes.get_last_error(),
        )
        return SingleInstanceGuard()
    if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        _close(mutex)
        # Ask the running instance to surface. The event may not exist for
        # a moment (the primary creates it slightly later in its boot);
        # losing the poke is fine — the primary shows its own window then.
        event = _OpenEventW(EVENT_MODIFY_STATE, False, event_name)
        if event:
            _SetEvent(ctypes.c_void_p(event))
            _close(event)
        return None

    guard = SingleInstanceGuard()
    guard._mutex = mutex
    guard._event = _CreateEventW(None, False, False, event_name)
    return guard

"""Which browsers hold the microphone right now (Windows privacy store).

Windows records, per program, when it last opened and released the mic under
``HKCU\\...\\CapabilityAccessManager\\ConsentStore\\microphone\\NonPackaged``.
While a program holds the mic its ``LastUsedTimeStop`` is 0. Verified
2026-11-17: a Meet call in Edge keeps ``msedge.exe`` marked for the whole call,
also while muted and while the tab is in the background; the mark clears a few
seconds after leaving.
"""
from __future__ import annotations

from typing import Callable, Iterable, Optional

try:  # Windows only; elsewhere presence is simply unavailable.
    import winreg
except ImportError:  # pragma: no cover - non-Windows
    winreg = None  # type: ignore[assignment]

MIC_STORE = (
    r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager"
    r"\ConsentStore\microphone\NonPackaged"
)
BROWSER_EXES = frozenset({
    "chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "vivaldi.exe",
})

# One entry per program: (subkey name, LastUsedTimeStop or None when absent).
Entry = tuple[str, Optional[int]]


def exe_name(subkey: str) -> str:
    """``C:#Program Files#...#msedge.exe`` -> ``msedge.exe``."""
    return str(subkey or "").replace("\\", "#").rsplit("#", 1)[-1].lower()


def read_registry_entries() -> Optional[list[Entry]]:
    """All NonPackaged entries, or None when the store cannot be read."""
    if winreg is None:
        return None
    try:
        root = winreg.OpenKey(winreg.HKEY_CURRENT_USER, MIC_STORE)
    except OSError:
        return None
    entries: list[Entry] = []
    with root:
        index = 0
        while True:
            try:
                sub = winreg.EnumKey(root, index)
            except OSError:
                break
            index += 1
            stop: Optional[int] = None
            try:
                with winreg.OpenKey(root, sub) as key:
                    value, _kind = winreg.QueryValueEx(key, "LastUsedTimeStop")
                    if isinstance(value, int):
                        stop = value
            except OSError:
                stop = None
            entries.append((sub, stop))
    return entries


def browsers_holding_mic(
    read: Callable[[], Optional[Iterable[Entry]]] = read_registry_entries,
) -> Optional[frozenset[str]]:
    """Browser exe names that hold the mic now; None when unavailable."""
    try:
        entries = read()
    except Exception:  # noqa: BLE001 - a broken store means "unavailable"
        return None
    if entries is None:
        return None
    holding = set()
    for subkey, stop in entries:
        name = exe_name(subkey)
        if name in BROWSER_EXES and stop == 0:
            holding.add(name)
    return frozenset(holding)

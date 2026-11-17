"""Which Google Meet call a browser is in: link code and meeting name.

Verified 2026-11-17 on a real call in Edge:

* the window title is ``Meet - <meeting name>`` plus Edge's localized tail
  (``и еще 13 страниц — Личный: Microsoft Edge``) and carries no link code;
* the address bar (UI Automation, via pythonnet and .NET
  ``UIAutomationClient``) holds ``https://meet.google.com/aqg-tvmq-bjs``; its
  accessible name is localized, so the first Edit with a Meet URL is used;
* the selected tab's accessible name is the page title plus an Edge tail
  after ``NBSP–`` (``Google Meet\\xa0– Использование памяти\\xa0– 208 МБ``).

Window titles, tab names and addresses never reach the log.
"""
from __future__ import annotations

import ctypes
import logging
import re
import threading
from dataclasses import dataclass
from typing import Callable, Iterable, Optional

log = logging.getLogger(__name__)

MEET_URL_RE = re.compile(
    r"^(?:https?://)?meet\.google\.com/([a-z]{3}-[a-z]{4}-[a-z]{3})(?:[/?#]|$)",
    re.IGNORECASE,
)
_MEET_PREFIX_RE = re.compile(r"^\s*Meet\s+[-–—]\s+(.*)$", re.DOTALL)
_BARE_MEET_TITLES = {"meet", "google meet"}
# `` - Google Chrome``, `` — Личный: Microsoft​ Edge``, `` — Mozilla Firefox``…
_BROWSER_SUFFIX_RE = re.compile(
    r"\s+[-–—]\s+(?:[^-–—]*?:\s+)?"
    r"(?:Google Chrome|Microsoft​?\s*Edge|Mozilla Firefox|Brave|Opera|Vivaldi)\s*$"
)
# Accessible tab names carry Edge's memory/audio notes after NBSP + dash.
_TAB_NOTE_RE = re.compile(r" [-–—]")
MAX_TITLE_CHARS = 120
UIA_TIMEOUT_S = 4.0
_NET_ASSEMBLY = "Version=4.0.0.0, Culture=neutral, PublicKeyToken=31bf3856ad364e35"
_BROWSER_WINDOW_CLASSES = ("Chrome_WidgetWin_1", "MozillaWindowClass")


@dataclass(frozen=True)
class BrowserWindow:
    browser: str
    address: str = ""
    tab_name: str = ""
    window_title: str = ""


@dataclass(frozen=True)
class MeetCall:
    code: Optional[str]
    title: str
    browser: str


# ------------------------------------------------------------------ parsing
def code_from_address(address: str) -> Optional[str]:
    match = MEET_URL_RE.match(str(address or "").strip())
    return match.group(1).lower() if match else None


def page_title_from_tab_name(tab_name: str) -> str:
    """Drop Edge's accessible notes (memory use, audio) after ``NBSP–``."""
    return _TAB_NOTE_RE.split(str(tab_name or ""), maxsplit=1)[0].strip()


def page_title_from_window_title(window_title: str) -> str:
    """Drop the browser/profile tail; Edge's "N more pages" part may stay."""
    title = str(window_title or "").strip()
    return _BROWSER_SUFFIX_RE.sub("", title).strip()


def meeting_title(page_title: str) -> tuple[bool, str]:
    """(looks like Meet, meeting name) for a page title."""
    text = str(page_title or "").strip()
    if text.lower() in _BARE_MEET_TITLES:
        return True, ""
    match = _MEET_PREFIX_RE.match(text)
    if not match:
        return False, ""
    return True, match.group(1).strip()[:MAX_TITLE_CHARS]


def call_from_windows(windows: Iterable[BrowserWindow]) -> Optional[MeetCall]:
    """Pick the Meet call among the browser windows; a link code wins."""
    fallback: Optional[MeetCall] = None
    for window in windows:
        code = code_from_address(window.address)
        is_meet, title = (False, "")
        if window.tab_name:
            is_meet, title = meeting_title(page_title_from_tab_name(window.tab_name))
        if not is_meet:
            is_meet, title = meeting_title(page_title_from_window_title(window.window_title))
        if code:
            return MeetCall(code, title, window.browser)
        if is_meet and fallback is None:
            fallback = MeetCall(None, title, window.browser)
    return fallback


# ------------------------------------------------------------------ readers
def _process_exe(pid: int) -> str:
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.OpenProcess(0x1000, False, int(pid))  # QUERY_LIMITED_INFORMATION
    if not handle:
        return ""
    try:
        size = ctypes.c_ulong(1024)
        buf = ctypes.create_unicode_buffer(size.value)
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return buf.value.rsplit("\\", 1)[-1].lower()
        return ""
    finally:
        kernel32.CloseHandle(handle)


_uia_module = None
_uia_lock = threading.Lock()


def _uia():
    global _uia_module
    with _uia_lock:
        if _uia_module is None:
            import clr  # pythonnet, shipped with the app

            clr.AddReference(f"UIAutomationClient, {_NET_ASSEMBLY}")
            clr.AddReference(f"UIAutomationTypes, {_NET_ASSEMBLY}")
            import System.Windows.Automation as automation  # type: ignore[import-not-found]

            _uia_module = automation
        return _uia_module


def read_windows_uia(browsers: frozenset[str]) -> list[BrowserWindow]:
    """Address, selected tab name and title of each top-level browser window."""
    A = _uia()
    root = A.AutomationElement.RootElement
    class_conditions = [
        A.PropertyCondition(A.AutomationElement.ClassNameProperty, name)
        for name in _BROWSER_WINDOW_CLASSES
    ]
    windows = root.FindAll(A.TreeScope.Children, A.OrCondition(*class_conditions))
    edit = A.PropertyCondition(A.AutomationElement.ControlTypeProperty, A.ControlType.Edit)
    tab = A.PropertyCondition(A.AutomationElement.ControlTypeProperty, A.ControlType.TabItem)
    found: list[BrowserWindow] = []
    for window in windows:
        exe = _process_exe(window.Current.ProcessId)
        if exe not in browsers:
            continue
        address = ""
        box = window.FindFirst(A.TreeScope.Descendants, edit)
        if box is not None:
            try:
                address = str(box.GetCurrentPattern(A.ValuePattern.Pattern).Current.Value or "")
            except Exception:  # noqa: BLE001 - no value pattern: no address
                address = ""
        tab_name = ""
        for item in window.FindAll(A.TreeScope.Descendants, tab):
            try:
                if item.GetCurrentPattern(A.SelectionItemPattern.Pattern).Current.IsSelected:
                    tab_name = str(item.Current.Name or "")
                    break
            except Exception:  # noqa: BLE001
                continue
        found.append(BrowserWindow(exe, address, tab_name, str(window.Current.Name or "")))
    return found


def read_windows_titles(browsers: frozenset[str]) -> list[BrowserWindow]:
    """Fallback without UI Automation: visible top-level window titles only."""
    user32 = ctypes.windll.user32
    found: list[BrowserWindow] = []
    hwnd_t = ctypes.c_void_p
    callback_t = ctypes.WINFUNCTYPE(ctypes.c_bool, hwnd_t, ctypes.c_void_p)

    def visit(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        pid = ctypes.c_ulong()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        exe = _process_exe(pid.value)
        if exe not in browsers:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        found.append(BrowserWindow(exe, window_title=buf.value))
        return True

    user32.EnumWindows(callback_t(visit), 0)
    return found


def _with_timeout(read: Callable[[frozenset[str]], list[BrowserWindow]],
                  browsers: frozenset[str], timeout: float) -> Optional[list[BrowserWindow]]:
    box: dict = {}

    def run() -> None:
        try:
            box["value"] = read(browsers)
        except Exception as exc:  # noqa: BLE001
            box["error"] = exc

    worker = threading.Thread(target=run, name="meet-identify", daemon=True)
    worker.start()
    worker.join(timeout)
    if worker.is_alive():
        log.warning("meet identify: UI Automation timed out")
        return None
    if "error" in box:
        log.info("meet identify: UI Automation unavailable (%s)", type(box["error"]).__name__)
        return None
    return box.get("value")


def identify_meet(browsers: frozenset[str]) -> Optional[MeetCall]:
    """The Meet call of the browsers holding the mic, or None (not Meet)."""
    if not browsers:
        return None
    windows = _with_timeout(read_windows_uia, browsers, UIA_TIMEOUT_S)
    call = call_from_windows(windows or [])
    if call is not None and call.code:
        return call
    try:
        titles = read_windows_titles(browsers)
    except Exception:  # noqa: BLE001
        log.debug("meet identify: window titles unavailable", exc_info=True)
        titles = []
    return call_from_windows(titles) or call

"""pywebview host: build the window and start the event loop."""
from __future__ import annotations

import ctypes
import importlib.util
import json
import logging
import os
import queue
import threading
import time
from ctypes import wintypes
from urllib.parse import urlencode

import webview

from config import APP_VERSION, DATA_DIR, RESOURCE_DIR, SETTINGS_FILE
from gui.tray import TrayController
from gui.web_api import WebApi
from gui.window_placement import WorkAreaMaximizer
from gui.ghost_window import GhostWindowController
from gui.webapi.ghost import GHOST_HOTKEYS
from hotkey import HotkeyManager
from settings import Settings, load
from single_instance import acquire as acquire_single_instance

log = logging.getLogger(__name__)

DIST = RESOURCE_DIR / "frontend" / "dist" / "index.html"
APP_ICON = RESOURCE_DIR / "frontend" / "src" / "assets" / "logo.ico"
WINDOWS_APP_ID = "MeThemRecorder.Desktop"
_ICON_HANDLES: list[int] = []


def _set_windows_app_id() -> None:
    """Give the Python-hosted window a stable Windows taskbar identity."""
    if os.name != "nt":
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            WINDOWS_APP_ID
        )
    except (AttributeError, OSError):
        log.warning("Could not set Windows AppUserModelID", exc_info=True)


def _find_process_window(title: str) -> int:
    user32 = ctypes.windll.user32
    current_pid = os.getpid()
    found = 0
    callback_type = ctypes.WINFUNCTYPE(
        wintypes.BOOL, wintypes.HWND, wintypes.LPARAM
    )

    @callback_type
    def callback(hwnd, _lparam):
        nonlocal found
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value != current_pid:
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buffer, len(buffer))
        if buffer.value == title:
            found = int(hwnd)
            return False
        return True

    user32.EnumWindows(callback, 0)
    return found


def _apply_window_icon(title: str) -> None:
    """Replace pywebview's inherited Python icon after its HWND exists."""
    if os.name != "nt" or not APP_ICON.exists():
        return
    hwnd = 0
    for _attempt in range(30):
        hwnd = _find_process_window(title)
        if hwnd:
            break
        time.sleep(0.1)
    if not hwnd:
        log.warning("Could not find application window for icon setup")
        return

    user32 = ctypes.windll.user32
    user32.LoadImageW.argtypes = [
        wintypes.HINSTANCE,
        wintypes.LPCWSTR,
        wintypes.UINT,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.UINT,
    ]
    user32.LoadImageW.restype = wintypes.HANDLE
    user32.SendMessageW.argtypes = [
        wintypes.HWND,
        wintypes.UINT,
        wintypes.WPARAM,
        wintypes.LPARAM,
    ]
    user32.SendMessageW.restype = ctypes.c_ssize_t

    image_icon = 1
    load_from_file = 0x0010
    wm_seticon = 0x0080
    icon_small, icon_big = 0, 1
    big = user32.LoadImageW(
        None,
        str(APP_ICON),
        image_icon,
        user32.GetSystemMetrics(11),
        user32.GetSystemMetrics(12),
        load_from_file,
    )
    small = user32.LoadImageW(
        None,
        str(APP_ICON),
        image_icon,
        user32.GetSystemMetrics(49),
        user32.GetSystemMetrics(50),
        load_from_file,
    )
    if big:
        user32.SendMessageW(hwnd, wm_seticon, icon_big, big)
        _ICON_HANDLES.append(int(big))
    if small:
        user32.SendMessageW(hwnd, wm_seticon, icon_small, small)
        _ICON_HANDLES.append(int(small))
    if big or small:
        log.info("Windows application icon applied: %s", APP_ICON)


def _set_window_icon(title: str) -> None:
    try:
        _apply_window_icon(title)
    except (AttributeError, OSError, TypeError, ValueError):
        log.exception("Could not apply Windows application icon")


def _window_started(title: str) -> None:
    _set_window_icon(title)


def _window_renderer() -> str | None:
    """Prefer the alpha-capable renderer when its pinned dependency exists."""
    configured = os.environ.get("PYWEBVIEW_GUI", "").strip().lower()
    if configured:
        return configured
    if os.name == "nt" and importlib.util.find_spec("PySide6") is not None:
        os.environ.setdefault("QT_API", "pyside6")
        return "qt"
    return None


def _guard_shiboken_import_hook() -> None:
    """Keep Shiboken's import hook from failing unrelated imports.

    Importing shiboken6 replaces ``builtins.__import__`` with a hook that
    reads the source of every newly imported module to learn whether it uses
    PySide6. That probe tolerates only TypeError/OSError/SyntaxError, while on
    Python 3.12 reading ``six.moves`` raises AttributeError (the repr of six's
    lazy module fails). The hook then aborts the import that reached
    six.moves: WhisperX -> transformers -> scikit-learn -> pandas -> dateutil,
    so every in-process Local transcription failed with "cannot import name
    'GenerationMixin'". A module whose source cannot be read does not use
    PySide6, so any probe failure answers False, as the hook already does for
    built-in and source-less modules.
    """
    try:
        import shiboken6  # noqa: F401  # installs the hook
        import shibokensupport.feature as feature  # type: ignore
        probe = feature._mod_uses_pyside
    except Exception:  # noqa: BLE001 - an unknown Shiboken layout stays as is
        log.warning("could not guard the Shiboken import hook", exc_info=True)
        return
    if getattr(probe, "me_them_guarded", False):
        return

    def guarded_probe(module) -> bool:
        try:
            return probe(module)
        except Exception:  # noqa: BLE001 - unreadable source never uses PySide6
            return False

    guarded_probe.me_them_guarded = True
    feature._mod_uses_pyside = guarded_probe


def _hold_qt_window(controller: GhostWindowController):
    """Keep the Qt window object alive until the event loop has ended.

    pywebview drops its last reference in the middle of the close event. The
    window then dies together with its page, and the page's own child page is
    destroyed by the wrong destructor: a pure virtual call that aborted the
    process on every exit (BUG-092). Returns the adapter, or None without Qt.
    """
    try:
        return controller._qt_window()
    except Exception:  # noqa: BLE001 - the window itself works without this
        log.warning("could not hold the Qt window for a clean exit", exc_info=True)
        return None


def _finish_bridge_calls(qt, timeout: float = 2.0) -> None:
    """Let bridge calls that outlived the window return, so the process ends.

    An exit requested in the page runs inside such a call, and the event poll
    can be in flight during any exit. A call that is still doing real work is
    not cut short: it ends on its own, as before.
    """
    deadline = time.monotonic() + timeout
    # pywebview names its bridge threads after their target function.
    while any(t.name.endswith("(_call)") for t in threading.enumerate()):
        qt.release_bridge_waiters()
        if time.monotonic() >= deadline:
            log.info("exit continues while a bridge call is still running")
            return
        time.sleep(0.02)


def _hotkey_action(api: WebApi, action: str) -> None:
    """Forward a native hotkey to the Svelte recorder controls."""
    if action.startswith("ghost_"):
        api.ghost_hotkey(action[len("ghost_"):])
        return
    if action not in {"start", "stop"}:
        return
    try:
        webview.windows[0].evaluate_js(
            f"window.dispatchEvent(new CustomEvent('hotkey-{action}'))"
        )
    except Exception:  # noqa: BLE001
        log.debug("could not dispatch hotkey action %s", action, exc_info=True)


def _window_event(name: str, detail: dict) -> None:
    """Deliver a CustomEvent with a JSON detail to the Svelte app."""
    script = "window.dispatchEvent(new CustomEvent(%s, {detail: %s}))" % (
        json.dumps(str(name)),
        json.dumps(detail or {}, ensure_ascii=False),
    )
    try:
        webview.windows[0].evaluate_js(script)
    except Exception:  # noqa: BLE001
        log.debug("could not dispatch window event %s", name, exc_info=True)


def _frontend_url(base: str, settings: Settings) -> str:
    """Attach the first-paint boot fragment to the frontend URL.

    index.html applies these parameters synchronously before its first
    paint, so a window whose saved look differs from the built-in default
    (indigo style, light theme, another UI language) never flashes the
    default look for the startup beat while the bridge is still answering.

    The parameters travel in the URL fragment, and ``base`` must stay the
    plain dist path: pywebview serves local paths through its built-in HTTP
    server (a ``file://`` URL would skip the server, and ES modules cannot
    load across file origins, which leaves a white window), and its URL
    resolution — ``os.path.relpath`` + ``urljoin`` — passes the fragment
    through untouched while a fragment never reaches the asset server. The
    fragment only seeds the first paint; the backend settings stay
    authoritative once the frontend mounts.
    """
    fragment = urlencode(
        {
            "boot-theme": settings.theme,
            "boot-style": settings.theme_style,
            "boot-motion": "on" if settings.animations else "off",
            "boot-locale": settings.ui_language,
        }
    )
    return f"{base}#{fragment}"


def webview_storage_path() -> str:
    """Keep the WebView2 profile inside the writable data root.

    pywebview defaults to a ``<exe>.WebView2`` folder next to the installed
    executable. That profile is app-generated cache the Inno uninstaller
    cannot know about, so it survived uninstalls. Pointing ``storage_path``
    at the data root keeps the installation folder to Setup-installed files
    and lets the uninstaller treat the profile as part of the data root.
    """
    return str(DATA_DIR / "webview")


def run(dev: bool = False) -> None:
    # One process per data root, claimed before any persistent state loads: a
    # second launch would hold a second settings snapshot whose saves delete
    # whatever the first instance wrote in between.
    guard = acquire_single_instance(SETTINGS_FILE.parent)
    if guard is None:
        log.info(
            "another Me/Them Recorder instance already runs on this data "
            "root; asked it to show its window and exiting"
        )
        return
    _set_windows_app_id()
    renderer = _window_renderer()
    if renderer == "qt":
        # Import six's Win32 tray backend before Shiboken installs its import
        # feature hook; lazy six.moves modules are incompatible with that hook.
        import pystray  # noqa: F401
        # Guard the hook before WebApi starts the startup prewarm thread: its
        # WhisperX import chain reaches six.moves again through dateutil.
        _guard_shiboken_import_hook()
    settings = load()
    api = WebApi(settings)
    if dev:
        url = os.environ.get("VITE_DEV_URL", "http://localhost:5173")
    else:
        # The plain path on purpose: pywebview starts its local asset server
        # for paths it does not recognize as URLs (see _frontend_url).
        url = str(DIST) if DIST.exists() else "http://localhost:5173"
    url = _frontend_url(url, settings)
    title = f"Me/Them Recorder {APP_VERSION}"
    tray = TrayController(api, title, APP_ICON)
    window = webview.create_window(
        title,
        url=url,
        js_api=api,
        width=1100,
        height=760,
        min_size=(900, 640),
        frameless=True,
        easy_drag=False,
        text_select=True,
        transparent=renderer == "qt",
    )
    tray.bind_window(window)
    api.set_tray_controller(tray)

    # The window is only identified once it is shown, so the work-area
    # expander is attached here; the persisted full-screen state is applied
    # through the ordinary bridge path. Never pass ``fullscreen`` to
    # ``create_window``: pywebview and a borderless WinForms maximize cover
    # the taskbar, and the create-time style snapshot would restore the native
    # border (two title bars) on exit.
    placement_lock = threading.Lock()
    qt_window = None

    def attach_window_placement() -> None:
        nonlocal qt_window
        with placement_lock:
            if getattr(api, "_ghost_window", None) is not None:
                return
            # Qt's shown event is published just before QWidget.show creates
            # its HWND. Wait for the real handle rather than missing entry.
            hwnd = 0
            for _attempt in range(30):
                hwnd = _find_process_window(title)
                if hwnd:
                    break
                time.sleep(.05)
            if not hwnd:
                log.warning("could not find the application window for placement")
                return
            api.set_window_placement(WorkAreaMaximizer(hwnd))
            controller = GhostWindowController(window, hwnd)
            controller.on_handle_changed = lambda current: api.set_window_placement(WorkAreaMaximizer(current))
            api._ghost_attach(controller)
            qt_window = _hold_qt_window(controller)
            if settings.window_fullscreen:
                api.set_fullscreen(True)

    shown_event = getattr(window.events, "shown", None)
    if shown_event is not None:
        shown_event += attach_window_placement
    if guard.primary:
        guard.start_waiter(tray.restore_window)

    pending_hotkeys: queue.Queue = queue.Queue()
    frontend_ready = threading.Event()

    def dispatch_hotkey(action: str) -> None:
        if not frontend_ready.is_set():
            pending_hotkeys.put(action)
            return
        _hotkey_action(api, action)

    def dispatch_window_event(name: str, detail: dict) -> None:
        # Same queue as the hotkeys: nothing is lost before the app mounts.
        if not frontend_ready.is_set():
            pending_hotkeys.put((name, detail))
            return
        _window_event(name, detail)

    def flush_pending_hotkeys() -> None:
        frontend_ready.set()
        while True:
            try:
                item = pending_hotkeys.get_nowait()
            except queue.Empty:
                return
            if isinstance(item, tuple):
                _window_event(*item)
            else:
                _hotkey_action(api, item)

    api.set_window_event_dispatcher(dispatch_window_event)

    loaded_event = getattr(window.events, "loaded", None)
    if loaded_event is not None:
        loaded_event += attach_window_placement
        loaded_event += flush_pending_hotkeys

    hotkey_mgr = HotkeyManager(
        callbacks={
            "start": lambda: dispatch_hotkey("start"),
            "stop": lambda: dispatch_hotkey("stop"),
            **{f"ghost_{action}": (lambda name=action: dispatch_hotkey(f"ghost_{name}"))
               for action in GHOST_HOTKEYS},
        },
        hotkeys={
            "start": settings.global_hotkey_start,
            "stop": settings.global_hotkey_stop,
        },
    )
    api._hotkey_mgr = hotkey_mgr
    window.events.closing += tray.on_window_closing
    window.events.closed += api.prepare_close
    # The recorder's sound check listens only while the window is on screen;
    # a minimize frees the devices even if the page never learns of it.
    minimized_event = getattr(window.events, "minimized", None)
    if minimized_event is not None:
        minimized_event += api._on_window_hidden
    restored_event = getattr(window.events, "restored", None)
    if restored_event is not None:
        restored_event += api._on_window_shown
    try:
        hotkey_mgr.start()
        webview.start(
            _window_started,
            args=(title,),
            storage_path=webview_storage_path(),
            gui=renderer,
        )
    finally:
        api._ghost_shutdown()
        hotkey_mgr.stop()
        tray.stop()
        guard.release()
        if qt_window is not None:
            _finish_bridge_calls(qt_window)

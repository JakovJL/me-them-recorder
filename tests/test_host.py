from dataclasses import replace
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]


def test_transparent_renderer_selection_honors_explicit_backend(monkeypatch):
    import gui.host as host
    monkeypatch.setenv("PYWEBVIEW_GUI", "edgechromium")
    assert host._window_renderer() == "edgechromium"
    monkeypatch.delenv("PYWEBVIEW_GUI")
    monkeypatch.setattr(host.importlib.util, "find_spec", lambda name: object())
    assert host._window_renderer() == "qt"
    monkeypatch.setattr(host.importlib.util, "find_spec", lambda name: None)
    assert host._window_renderer() is None


@pytest.mark.parametrize("persisted_fullscreen", [False, True])
@pytest.mark.parametrize("renderer", [None, "qt"])
def test_run_builds_window_with_api(monkeypatch, tmp_path, persisted_fullscreen, renderer):
    import gui.host as host

    # The renderer contract is tested separately; startup wiring must work
    # with both backends, regardless of optional Qt packages on this machine.
    monkeypatch.setattr(host, "_window_renderer", lambda: renderer)
    # The real guard imports shiboken6, whose import hook would then stay
    # installed for the rest of the pytest session.
    startup_order = []
    monkeypatch.setattr(
        host, "_guard_shiboken_import_hook", lambda: startup_order.append("guard")
    )

    # run() claims the per-root single-instance mutex before anything else:
    # against the real data root this test would collide with a live
    # instance (and fail while it runs). Sandbox the root instead.
    monkeypatch.setattr(host, "SETTINGS_FILE", tmp_path / "settings.json")

    # The real WebApi constructor runs the startup model prewarm against the
    # developer's real settings and model cache; without this stub the test
    # loads real WhisperX models in a daemon thread that outlives the test
    # (and can still be mid-load when pytest exits).
    import gui.web_api as web_api

    monkeypatch.setattr(
        web_api.WebApi,
        "_prewarm_at_startup",
        lambda self: startup_order.append("prewarm"),
    )

    # `load()` binds its default path at definition time, so flip the field on
    # the really loaded settings instead of redirecting the file.
    real_load = host.load
    monkeypatch.setattr(
        host,
        "load",
        lambda: replace(real_load(), window_fullscreen=persisted_fullscreen),
    )

    captured = {}

    class FakeEvent:
        def __iadd__(self, fn):
            self.fn = fn
            return self

    class FakeEvents:
        def __init__(self):
            self.closing = FakeEvent()
            self.closed = FakeEvent()
            self.loaded = FakeEvent()
            self.shown = FakeEvent()

    class FakeWindow:
        def __init__(self, **kwargs):
            captured.update(kwargs)
            self.events = FakeEvents()
            self.evaluate_js_calls = []

    window_holder = {}

    def fake_create_window(*_args, **kwargs):
        window = FakeWindow(**kwargs)
        window_holder["window"] = window
        return window

    monkeypatch.setattr(host.webview, "create_window", fake_create_window)
    started = {}

    def fake_start(func=None, args=None, **kwargs):
        started.update(func=func, args=args, **kwargs)

    monkeypatch.setattr(host, "_set_windows_app_id", lambda: None)
    monkeypatch.setattr(host.webview, "start", fake_start)

    class FakeHotkeyManager:
        def __init__(self, callbacks, hotkeys):
            self.callbacks = callbacks
            self.hotkeys = hotkeys
            self.started = False
            self.stopped = False

        def start(self):
            self.started = True
            self.callbacks["start"]()

        def stop(self):
            self.stopped = True

    monkeypatch.setattr(host, "HotkeyManager", FakeHotkeyManager)
    actions = []
    monkeypatch.setattr(host, "_hotkey_action", lambda _api, action: actions.append(action))

    class FakePlacement:
        def __init__(self, hwnd):
            self.hwnd = hwnd
            self.calls = []

        def set(self, enabled):
            self.calls.append(enabled)
            return True

    placements = []
    monkeypatch.setattr(host, "_find_process_window", lambda _title: 4242)
    monkeypatch.setattr(
        host,
        "WorkAreaMaximizer",
        lambda hwnd: placements.append(FakePlacement(hwnd)) or placements[-1],
    )

    original_start = fake_start

    def fake_start(func=None, args=None, **_kwargs):
        original_start(func, args, **_kwargs)
        assert actions == []
        window_holder["window"].events.shown.fn()
        window_holder["window"].events.loaded.fn()

    monkeypatch.setattr(host.webview, "start", fake_start)
    host.run(dev=False)
    assert "js_api" in captured
    assert captured["js_api"] is not None
    # ``create_window`` must stay windowed (a create-time full screen would
    # cover the taskbar and restore the native border on exit). The host
    # attaches the work-area expander once shown and applies the persisted
    # state through the ordinary bridge path.
    assert "fullscreen" not in captured
    assert [(p.hwnd, p.calls) for p in placements] == [
        (4242, [True] if persisted_fullscreen else [])
    ]
    assert started == {
        "func": host._window_started,
        "args": (f"Me/Them Recorder {host.APP_VERSION}",),
        # The WebView2 profile stays in the writable data root, never next to
        # the installed executable (APP-010).
        "storage_path": host.webview_storage_path(),
        "gui": renderer,
    }
    assert Path(started["storage_path"]).parent == host.DATA_DIR
    assert Path(started["storage_path"]).name == "webview"
    assert host.APP_ICON.exists()
    assert actions == ["start"]
    # The startup prewarm thread imports WhisperX; under Qt the hook must be
    # guarded before that thread exists.
    assert startup_order == (
        ["guard", "prewarm"] if renderer == "qt" else ["prewarm"]
    )


def test_shiboken_probe_guard_turns_probe_failures_into_no_pyside(monkeypatch):
    import sys
    import types

    import gui.host as host

    def probe(module):
        if module == "six.moves":
            raise AttributeError("'_SixMetaPathImporter' object has no attribute '_path'")
        return module == "uses_pyside"

    feature = types.ModuleType("shibokensupport.feature")
    feature._mod_uses_pyside = probe
    support = types.ModuleType("shibokensupport")
    support.feature = feature
    monkeypatch.setitem(sys.modules, "shiboken6", types.ModuleType("shiboken6"))
    monkeypatch.setitem(sys.modules, "shibokensupport", support)
    monkeypatch.setitem(sys.modules, "shibokensupport.feature", feature)

    host._guard_shiboken_import_hook()
    guarded = feature._mod_uses_pyside
    assert guarded is not probe
    assert guarded("six.moves") is False
    assert guarded("uses_pyside") is True
    assert guarded("plain") is False

    host._guard_shiboken_import_hook()
    assert feature._mod_uses_pyside is guarded


def test_shiboken_probe_guard_keeps_six_moves_importable_under_real_hook():
    import importlib.util
    import subprocess
    import sys

    # find_spec, not importorskip: importing shiboken6 here would install its
    # hook for the rest of the pytest session.
    if importlib.util.find_spec("shiboken6") is None or importlib.util.find_spec("six") is None:
        pytest.skip("PySide6 and six are needed for the real import hook")
    command = "import shiboken6\nfrom six.moves import _thread\n"
    unguarded = subprocess.run(
        [sys.executable, "-c", command],
        cwd=ROOT, capture_output=True, text=True, timeout=120,
    )
    if unguarded.returncode == 0:
        pytest.skip("this Shiboken/Python pair no longer breaks six.moves")
    if "_SixMetaPathImporter" not in unguarded.stderr:
        # E.g. a PySide6 install whose Qt DLLs cannot load: not this bug.
        pytest.skip("shiboken6 failed for another reason: " + unguarded.stderr[-300:])

    guarded = subprocess.run(
        [
            sys.executable, "-c",
            "from gui.host import _guard_shiboken_import_hook\n"
            "_guard_shiboken_import_hook()\n" + command,
        ],
        cwd=ROOT, capture_output=True, text=True, timeout=120,
    )
    assert guarded.returncode == 0, guarded.stderr


def test_tray_controller_hides_restores_and_exits(tmp_path):
    from gui.tray import TrayController

    class FakeApi:
        def __init__(self):
            self.close_count = 0

        def prepare_close(self):
            self.close_count += 1

    class FakeWindow:
        def __init__(self):
            self.hidden = 0
            self.shown = 0
            self.restored = 0
            self.destroyed = 0

        def hide(self):
            self.hidden += 1

        def show(self):
            self.shown += 1

        def restore(self):
            self.restored += 1

        def destroy(self):
            self.destroyed += 1

    class FakeIcon:
        def __init__(self):
            self.stopped = 0
            self.title = ""
            self.menu_updates = 0

        def stop(self):
            self.stopped += 1

        def update_menu(self):
            self.menu_updates += 1

    api = FakeApi()
    window = FakeWindow()
    icon = FakeIcon()
    tray = TrayController(api, "Me/Them Recorder", tmp_path / "logo.ico")
    tray.bind_window(window)
    tray._icon = icon

    tray.update_tooltip("Me/Them Recorder — Recording...")
    assert icon.title == "Me/Them Recorder — Recording..."
    assert icon.menu_updates == 1

    tray.hide_to_tray()
    assert tray.on_window_closing() is False
    tray._show_from_tray()
    tray.exit_application()

    assert window.hidden == 2
    assert window.shown == 1
    assert window.restored == 1
    assert window.destroyed == 1
    assert icon.stopped == 1
    assert api.close_count == 1
    assert tray.on_window_closing() is None


def test_production_html_cannot_install_fake_pywebview_api():
    html = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
    bridge = (ROOT / "frontend" / "src" / "lib" / "bridge.js").read_text(
        encoding="utf-8"
    )

    assert "window.pywebview =" not in html
    assert "if (import.meta.env.DEV)" in bridge


def test_frontend_url_attaches_boot_query():
    import gui.host as host

    class FakeSettings:
        theme = "light"
        theme_style = "indigo"
        animations = False
        ui_language = "ru"

    url = host._frontend_url(r"C:\app\dist\index.html", FakeSettings())
    assert url == (
        r"C:\app\dist\index.html"
        "#boot-theme=light&boot-style=indigo&boot-motion=off&boot-locale=ru"
    )


def test_frontend_url_seeds_dev_http_url():
    import gui.host as host

    class FakeSettings:
        theme = "dark"
        theme_style = "studio"
        animations = True
        ui_language = "en"

    url = host._frontend_url("http://localhost:5173", FakeSettings())
    assert url == (
        "http://localhost:5173"
        "#boot-theme=dark&boot-style=studio&boot-motion=on&boot-locale=en"
    )

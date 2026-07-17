from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_run_builds_window_with_api(monkeypatch):
    import gui.host as host

    captured = {}

    class FakeEvent:
        def __iadd__(self, fn):
            self.fn = fn
            return self

    class FakeEvents:
        def __init__(self):
            self.closed = FakeEvent()

    class FakeWindow:
        def __init__(self, **kwargs):
            captured.update(kwargs)
            self.events = FakeEvents()

    monkeypatch.setattr(host.webview, "create_window", lambda *a, **k: FakeWindow(**k))
    started = {}

    def fake_start(func=None, args=None, **_kwargs):
        started.update(func=func, args=args)

    monkeypatch.setattr(host, "_set_windows_app_id", lambda: None)
    monkeypatch.setattr(host.webview, "start", fake_start)
    host.run(dev=False)
    assert "js_api" in captured
    assert captured["js_api"] is not None
    assert started == {
        "func": host._set_window_icon,
        "args": (f"Me/Them Recorder {host.APP_VERSION}",),
    }
    assert host.APP_ICON.exists()


def test_production_html_cannot_install_fake_pywebview_api():
    html = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
    bridge = (ROOT / "frontend" / "src" / "lib" / "bridge.js").read_text(
        encoding="utf-8"
    )

    assert "window.pywebview =" not in html
    assert "if (import.meta.env.DEV)" in bridge

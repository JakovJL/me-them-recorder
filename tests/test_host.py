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
    monkeypatch.setattr(host.webview, "start", lambda *a, **k: None)
    host.run(dev=False)
    assert "js_api" in captured
    assert captured["js_api"] is not None

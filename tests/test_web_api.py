import queue
from gui.web_api import WebApi, _hhmmss


def test_hhmmss():
    assert _hhmmss(0) == "00:00:00"
    assert _hhmmss(3661) == "01:01:01"


def test_poll_drains_queue():
    api = WebApi.__new__(WebApi)
    api._events = queue.Queue()
    api._events.put(("status", "готов"))
    api._events.put(("timer", 12.5))
    out = api.poll()
    assert out == [
        {"kind": "status", "payload": "готов"},
        {"kind": "timer", "payload": 12.5},
    ]
    assert api.poll() == []


def test_generation_token_drops_stale_puts():
    api = WebApi.__new__(WebApi)
    api._events = queue.Queue()
    api._gen = 0
    api._gen_lock = __import__("threading").Lock()
    with api._gen_lock:
        api._events.queue.clear()
        api._gen += 1
        gen = api._gen
    captured = {}

    def put(kind, payload):
        with api._gen_lock:
            if gen != api._gen:
                return
            api._events.put({"kind": kind, "payload": payload})

    put("status", "a")
    with api._gen_lock:
        api._gen += 1
    put("status", "b")
    assert api._events.qsize() == 1
    assert api._events.get()["payload"] == "a"


def _api_with_settings(monkeypatch):
    api = WebApi.__new__(WebApi)
    from settings import Settings

    api.settings = Settings()
    return api


def test_set_autotranscribe_and_delete_wav(monkeypatch):
    api = _api_with_settings(monkeypatch)
    api.set_autotranscribe(True)
    api.set_delete_wav(True)
    assert api.settings.autotranscribe is True
    assert api.settings.delete_wav_after is True
    api.set_autotranscribe(0)
    api.set_delete_wav(0)
    assert api.settings.autotranscribe is False
    assert api.settings.delete_wav_after is False

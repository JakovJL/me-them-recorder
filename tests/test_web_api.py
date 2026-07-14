import queue
from gui.web_api import WebApi
from output import _hhmmss


def test_hhmmss():
    assert _hhmmss(0) == "[00:00:00]"
    assert _hhmmss(3661) == "[01:01:01]"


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


def test_set_delete_wav(monkeypatch):
    api = _api_with_settings(monkeypatch)
    api.set_delete_wav(True)
    assert api.settings.delete_wav_after is True
    api.set_delete_wav(0)
    assert api.settings.delete_wav_after is False


def test_copy_transcript_calls_clipboard(monkeypatch):
    import gui.web_api as wa

    captured = {}
    monkeypatch.setattr(wa, "_set_clipboard", lambda text: captured.update(text=text))
    api = WebApi.__new__(WebApi)
    res = api.copy_transcript("привет")
    assert res == {"ok": True}
    assert captured["text"] == "привет"


def test_copy_transcript_handles_clipboard_error(monkeypatch):
    import gui.web_api as wa

    def _boom(text):
        raise OSError("locked")

    monkeypatch.setattr(wa, "_set_clipboard", _boom)
    api = WebApi.__new__(WebApi)
    res = api.copy_transcript("x")
    assert res["ok"] is False
    assert "locked" in res["error"]


def test_set_engine_updates_model_values(monkeypatch):
    from config import ENGINES, GROQ_MODELS, WHISPER_MODELS

    api = _api_with_settings(monkeypatch)
    api._events = queue.Queue()
    api._active_engine_key = api.settings.engine

    groq_label = next(e.label for e in ENGINES if e.key == "groq")
    whisper_label = next(e.label for e in ENGINES if e.key == "local")

    api.set_engine(groq_label)
    assert api.settings.engine == "groq"
    events = {ev["kind"]: ev["payload"] for ev in api.poll()}
    assert events["settings"]["model_values"] == list(GROQ_MODELS)
    assert events["settings"]["model"] in GROQ_MODELS

    api.set_engine(whisper_label)
    assert api.settings.engine == "local"
    events = {ev["kind"]: ev["payload"] for ev in api.poll()}
    assert events["settings"]["model_values"] == list(WHISPER_MODELS)
    assert events["settings"]["model"] in WHISPER_MODELS


def test_get_credentials_returns_token_keys(monkeypatch):
    api = WebApi.__new__(WebApi)
    creds = api.get_credentials()
    assert "GROQ_API_KEY" in creds and "HF_TOKEN" in creds


def test_delete_credential_unknown_name(monkeypatch):
    api = WebApi.__new__(WebApi)
    res = api.delete_credential("NOT_A_TOKEN")
    assert res["ok"] is False


def test_delete_credential_clears_value(monkeypatch, tmp_path):
    import config as config_mod
    import credentials as credmod

    env = tmp_path / ".env"
    env.write_text("GROQ_API_KEY=groqval\nHF_TOKEN=hfval\n", encoding="utf-8")
    monkeypatch.setattr(config_mod, "ENV_FILE", env)
    monkeypatch.setattr(credmod, "ENV_FILE", env)
    monkeypatch.setenv("GROQ_API_KEY", "groqval")
    monkeypatch.setenv("HF_TOKEN", "hfval")

    api = WebApi.__new__(WebApi)
    res = api.delete_credential("GROQ_API_KEY")
    assert res["ok"] is True
    assert credmod.current_tokens()["GROQ_API_KEY"] == ""


def test_save_credentials_returns_status(monkeypatch, tmp_path):
    import config as config_mod
    import credentials as credmod

    env = tmp_path / ".env"
    monkeypatch.setattr(config_mod, "ENV_FILE", env)
    monkeypatch.setattr(credmod, "ENV_FILE", env)
    monkeypatch.setattr(credmod, "verify_groq", lambda k: {"ok": True, "message": "Groq подключён"})
    monkeypatch.setattr(credmod, "verify_hf", lambda t: {"ok": True, "message": "HF-токен валиден"})
    api = WebApi.__new__(WebApi)
    res = api.save_credentials("gsk_x", "hf_y")
    assert res["ok"] is True
    assert res["groq"] == {"ok": True, "message": "Groq подключён"}
    assert res["hf"] == {"ok": True, "message": "HF-токен валиден"}


def test_save_credentials_keeps_existing_when_empty(monkeypatch, tmp_path):
    import config as config_mod
    import credentials as credmod

    env = tmp_path / ".env"
    env.write_text("GROQ_API_KEY=groqval\nHF_TOKEN=hfval\n", encoding="utf-8")
    monkeypatch.setattr(config_mod, "ENV_FILE", env)
    monkeypatch.setattr(credmod, "ENV_FILE", env)
    monkeypatch.setenv("GROQ_API_KEY", "groqval")
    monkeypatch.setenv("HF_TOKEN", "hfval")
    saved = {}
    monkeypatch.setattr(credmod, "save_tokens", lambda g, h, path=None: saved.update(g=g, h=h))
    monkeypatch.setattr(credmod, "verify_groq", lambda k: {"ok": True, "message": "Groq подключён"})
    monkeypatch.setattr(credmod, "verify_hf", lambda t: {"ok": True, "message": "HF-токен валиден"})
    api = WebApi.__new__(WebApi)
    res = api.save_credentials("", "")
    assert res["ok"] is True
    assert saved == {"g": "groqval", "h": "hfval"}, "empty fields must keep existing tokens"


def test_verify_credentials_no_disk_write(monkeypatch):
    import credentials as credmod

    saved = {}
    monkeypatch.setattr(credmod, "verify_groq", lambda k: {"ok": True, "message": "ok"})
    monkeypatch.setattr(credmod, "verify_hf", lambda t: {"ok": True, "message": "ok"})
    monkeypatch.setattr(credmod, "save_tokens", lambda g, h, path=None: saved.update(g=g, h=h))
    api = WebApi.__new__(WebApi)
    res = api.verify_credentials("gsk_x", "hf_y")
    assert "groq" in res and "hf" in res
    assert saved == {}, "verify_credentials must not call save_tokens"


def test_verify_credentials_keeps_existing_when_empty(monkeypatch):
    """Regression: empty field must fall back to the stored token, so opening
    Settings and clicking "Проверить" reports the saved key instead of "не указано"."""
    import credentials as credmod

    monkeypatch.setenv("GROQ_API_KEY", "groqval")
    monkeypatch.setenv("HF_TOKEN", "hfval")
    seen = {}
    monkeypatch.setattr(credmod, "verify_groq", lambda k: seen.update(g=k) or {"ok": True, "message": "ok"})
    monkeypatch.setattr(credmod, "verify_hf", lambda t: seen.update(h=t) or {"ok": True, "message": "ok"})
    api = WebApi.__new__(WebApi)
    res = api.verify_credentials("", "")
    assert seen == {"g": "groqval", "h": "hfval"}, "empty fields must resolve to stored tokens"
    assert res["groq"]["ok"] is True and res["hf"]["ok"] is True


def test_save_credentials_surfaces_save_failure(monkeypatch, tmp_path):
    import config as config_mod
    import credentials as credmod

    monkeypatch.setattr(config_mod, "ENV_FILE", tmp_path / ".env")
    monkeypatch.setattr(credmod, "ENV_FILE", tmp_path / ".env")

    def _boom(g, h, path=None):
        raise OSError("disk full")
    monkeypatch.setattr(credmod, "save_tokens", _boom)
    api = WebApi.__new__(WebApi)
    res = api.save_credentials("gsk_x", "hf_y")
    assert res["ok"] is False
    assert "disk full" in res["error"]

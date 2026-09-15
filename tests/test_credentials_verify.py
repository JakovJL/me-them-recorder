from __future__ import annotations
import credentials


def test_verify_groq_ok(monkeypatch):
    import groq
    fake = type("C", (), {"models": type("M", (), {"list": lambda self: []})()})()
    monkeypatch.setattr(groq, "Groq", lambda api_key, **kw: fake)
    res = credentials.verify_groq("gsk_valid")
    assert res == {
        "ok": True,
        "message": {
            "key": "credentials.connected",
            "params": {"provider": "Groq"},
        },
    }


def test_verify_groq_401(monkeypatch):
    import groq
    import httpx
    def boom(api_key, **kw):
            raise groq.AuthenticationError(
                "401",
                response=httpx.Response(401, request=httpx.Request("GET", "http://x")),
                body=None,
            )
    monkeypatch.setattr(groq, "Groq", boom)
    res = credentials.verify_groq("gsk_bad")
    assert res["ok"] is False
    assert res["message"]["key"] == "credentials.invalid"


def test_verify_groq_network_error(monkeypatch):
    import groq
    import httpx
    def boom(api_key, **kw):
        raise groq.APIConnectionError(
            message="boom", request=httpx.Request("GET", "http://x")
        )
    monkeypatch.setattr(groq, "Groq", boom)
    res = credentials.verify_groq("gsk_valid")
    assert res["ok"] is False
    assert res["message"]["key"] == "credentials.connection"


def test_verify_groq_rate_limit(monkeypatch):
    import groq
    import httpx
    def boom(api_key, **kw):
        raise groq.RateLimitError(
            "429",
            response=httpx.Response(429, request=httpx.Request("GET", "http://x")),
            body=None,
        )
    monkeypatch.setattr(groq, "Groq", boom)
    res = credentials.verify_groq("gsk_valid")
    assert res["ok"] is False
    assert res["message"]["key"] == "credentials.rateLimit"


def test_verify_groq_passes_max_retries_zero(monkeypatch):
    """The timeout must be a real ceiling: max_retries=0 disables SDK backoff."""
    import groq
    captured = {}
    fake = type("C", (), {"models": type("M", (), {"list": lambda self: []})()})()

    def spy(api_key, **kw):
        captured.update(kw)
        return fake
    monkeypatch.setattr(groq, "Groq", spy)
    credentials.verify_groq("gsk_valid")
    assert captured.get("max_retries") == 0
    assert captured.get("timeout") == 10


def test_verify_groq_empty():
    assert credentials.verify_groq("") == {
        "ok": False,
        "message": {"key": "credentials.notProvided", "params": {}},
    }


import io
import urllib.error
from unittest.mock import MagicMock


def _fake_urlopen(status=200, body=b"{}"):
    resp = MagicMock()
    resp.status = status
    resp.read.return_value = body
    resp.__enter__.return_value = resp
    return resp


def _raise(err):
    def _inner(req, timeout=10):
        raise err
    return _inner


def test_verify_hf_ok(monkeypatch):
    import urllib.request
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=10: _fake_urlopen(200))
    res = credentials.verify_hf("hf_valid")
    assert res == {
        "ok": True,
        "message": {
            "key": "credentials.valid",
            "params": {"provider": "HF"},
        },
    }


def test_verify_hf_401(monkeypatch):
    import urllib.request
    err = urllib.error.HTTPError("u", 401, "no", {}, io.BytesIO(b"{}"))
    monkeypatch.setattr(urllib.request, "urlopen", _raise(err))
    res = credentials.verify_hf("hf_bad")
    assert res["ok"] is False
    assert res["message"]["key"] == "credentials.invalid"


def test_verify_hf_connection_error(monkeypatch):
    import urllib.request
    err = urllib.error.URLError("down")
    monkeypatch.setattr(urllib.request, "urlopen", _raise(err))
    res = credentials.verify_hf("hf_valid")
    assert res["ok"] is False
    assert res["message"]["key"] == "credentials.connection"


def test_verify_hf_empty():
    res = credentials.verify_hf("")
    assert res == {
        "ok": True,
        "message": {"key": "credentials.optionalNotProvided", "params": {}},
    }


def test_verify_openrouter_ok(monkeypatch):
    import urllib.request
    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        lambda req, timeout=10: _fake_urlopen(200),
    )
    res = credentials.verify_openrouter("sk-or-valid")
    assert res == {
        "ok": True,
        "message": {
            "key": "credentials.connected",
            "params": {"provider": "OpenRouter"},
        },
    }


def test_verify_openrouter_401(monkeypatch):
    import urllib.request
    err = urllib.error.HTTPError("u", 401, "no", {}, io.BytesIO(b"{}"))
    monkeypatch.setattr(urllib.request, "urlopen", _raise(err))
    res = credentials.verify_openrouter("sk-or-bad")
    assert res["ok"] is False
    assert res["message"]["key"] == "credentials.invalid"


def test_verify_openrouter_connection_error(monkeypatch):
    import urllib.request
    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        _raise(urllib.error.URLError("down")),
    )
    res = credentials.verify_openrouter("sk-or-valid")
    assert res["ok"] is False
    assert res["message"]["key"] == "credentials.connection"


def test_verify_openrouter_empty_is_optional():
    assert credentials.verify_openrouter("") == {
        "ok": True,
        "message": {"key": "credentials.optionalNotProvided", "params": {}},
    }


def test_verify_cerebras_ok(monkeypatch):
    import urllib.request
    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        lambda req, timeout=10: _fake_urlopen(200),
    )
    res = credentials.verify_cerebras("csk-valid")
    assert res == {
        "ok": True,
        "message": {
            "key": "credentials.connected",
            "params": {"provider": "Cerebras"},
        },
    }


def test_verify_cerebras_401(monkeypatch):
    import urllib.request
    err = urllib.error.HTTPError("u", 401, "no", {}, io.BytesIO(b"{}"))
    monkeypatch.setattr(urllib.request, "urlopen", _raise(err))
    res = credentials.verify_cerebras("csk-bad")
    assert res["ok"] is False
    assert res["message"]["key"] == "credentials.invalid"


def test_verify_cerebras_402_names_billing(monkeypatch):
    import urllib.request
    err = urllib.error.HTTPError("u", 402, "payment required", {}, io.BytesIO(b"{}"))
    monkeypatch.setattr(urllib.request, "urlopen", _raise(err))
    res = credentials.verify_cerebras("csk-nocredit")
    assert res["ok"] is False
    assert res["message"]["key"] == "credentials.billing"


def test_verify_cerebras_connection_error(monkeypatch):
    import urllib.request
    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        _raise(urllib.error.URLError("down")),
    )
    res = credentials.verify_cerebras("csk-valid")
    assert res["ok"] is False
    assert res["message"]["key"] == "credentials.connection"


def test_verify_cerebras_empty_is_optional():
    assert credentials.verify_cerebras("") == {
        "ok": True,
        "message": {"key": "credentials.optionalNotProvided", "params": {}},
    }

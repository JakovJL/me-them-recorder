from __future__ import annotations
import credentials


def test_verify_groq_ok(monkeypatch):
    import groq
    fake = type("C", (), {"models": type("M", (), {"list": lambda self: []})()})()
    monkeypatch.setattr(groq, "Groq", lambda api_key: fake)
    res = credentials.verify_groq("gsk_valid")
    assert res == {"ok": True, "message": "Groq підключено"}


def test_verify_groq_401(monkeypatch):
    import groq
    import httpx
    def boom(api_key):
            raise groq.AuthenticationError(
                "401",
                response=httpx.Response(401, request=httpx.Request("GET", "http://x")),
                body=None,
            )
    monkeypatch.setattr(groq, "Groq", boom)
    res = credentials.verify_groq("gsk_bad")
    assert res["ok"] is False
    assert "401" in res["message"]


def test_verify_groq_network_error(monkeypatch):
    import groq
    import httpx
    def boom(api_key):
        raise groq.APIConnectionError(
            message="boom", request=httpx.Request("GET", "http://x")
        )
    monkeypatch.setattr(groq, "Groq", boom)
    res = credentials.verify_groq("gsk_valid")
    assert res["ok"] is False
    assert "зʼєднан" in res["message"]


def test_verify_groq_empty():
    assert credentials.verify_groq("") == {"ok": False, "message": "не вказано"}

"""System proxy bootstrap: WinINET registry settings -> process environment."""
from __future__ import annotations

import system_proxy


def _settings(**overrides):
    values = {
        "ProxyEnable": 1,
        "ProxyServer": "http=127.0.0.1:62704;https=127.0.0.1:62704",
        "ProxyOverride": "",
        "AutoConfigURL": "",
    }
    values.update(overrides)
    return values


def test_apply_mirrors_per_scheme_proxy(monkeypatch):
    monkeypatch.setattr(system_proxy, "_read_wininet_settings", lambda: _settings())
    env: dict = {}

    applied = system_proxy.apply_system_proxy(env)

    assert applied["HTTP_PROXY"] == "http://127.0.0.1:62704"
    assert applied["HTTPS_PROXY"] == "http://127.0.0.1:62704"
    assert env["HTTP_PROXY"] == "http://127.0.0.1:62704"
    assert env["HTTPS_PROXY"] == "http://127.0.0.1:62704"
    # Loopback must stay exempt even when WinINET lists no overrides.
    assert env["NO_PROXY"] == "127.0.0.1,localhost,::1"


def test_bare_host_port_applies_to_both_schemes(monkeypatch):
    monkeypatch.setattr(
        system_proxy,
        "_read_wininet_settings",
        lambda: _settings(ProxyServer="proxy.corp:8080"),
    )
    env: dict = {}

    applied = system_proxy.apply_system_proxy(env)

    assert applied["HTTP_PROXY"] == "http://proxy.corp:8080"
    assert applied["HTTPS_PROXY"] == "http://proxy.corp:8080"


def test_existing_environment_proxy_wins(monkeypatch):
    monkeypatch.setattr(system_proxy, "_read_wininet_settings", lambda: _settings())
    env = {"HTTPS_PROXY": "http://env-proxy:1"}

    applied = system_proxy.apply_system_proxy(env)

    assert applied == {}
    assert env == {"HTTPS_PROXY": "http://env-proxy:1"}


def test_disabled_proxy_is_ignored(monkeypatch):
    monkeypatch.setattr(
        system_proxy,
        "_read_wininet_settings",
        lambda: _settings(ProxyEnable=0),
    )
    env: dict = {}

    assert system_proxy.apply_system_proxy(env) == {}
    assert env == {}


def test_pac_script_is_not_guessed(monkeypatch):
    monkeypatch.setattr(
        system_proxy,
        "_read_wininet_settings",
        lambda: _settings(AutoConfigURL="http://wpad/wpad.dat"),
    )
    env: dict = {}

    assert system_proxy.apply_system_proxy(env) == {}
    assert env == {}


def test_socks_only_entry_yields_nothing(monkeypatch):
    monkeypatch.setattr(
        system_proxy,
        "_read_wininet_settings",
        lambda: _settings(ProxyServer="socks=127.0.0.1:62703"),
    )
    env: dict = {}

    assert system_proxy.apply_system_proxy(env) == {}


def test_proxy_override_merges_into_no_proxy(monkeypatch):
    monkeypatch.setattr(
        system_proxy,
        "_read_wininet_settings",
        lambda: _settings(ProxyOverride="*.corp.example;<local>;10.0.0.0/8"),
    )
    env = {"NO_PROXY": "127.0.0.1,localhost"}

    applied = system_proxy.apply_system_proxy(env)

    # `*.corp.example` is normalized to the suffix form urllib/httpx match;
    # `<local>` becomes the always-present loopback set; the CIDR entry is
    # dropped because NO_PROXY cannot express it.
    assert env["NO_PROXY"] == "127.0.0.1,localhost,::1,corp.example"
    assert applied["NO_PROXY"] == env["NO_PROXY"]


def test_interior_wildcards_are_dropped(monkeypatch):
    monkeypatch.setattr(
        system_proxy,
        "_read_wininet_settings",
        lambda: _settings(ProxyOverride="10.*;*.corp.example;host*"),
    )
    env: dict = {}

    system_proxy.apply_system_proxy(env)

    assert env["NO_PROXY"] == "127.0.0.1,localhost,::1,corp.example"


def test_missing_registry_is_a_no_op(monkeypatch):
    monkeypatch.setattr(system_proxy, "winreg", None)
    assert system_proxy._read_wininet_settings() == {}
    assert system_proxy.apply_system_proxy({}) == {}

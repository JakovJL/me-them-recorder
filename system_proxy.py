"""System (WinINET) proxy bootstrap.

Python's ``urllib.getproxies()`` reads proxy environment variables first and
falls back to the Windows registry only when that returns an empty mapping.
A single ``NO_PROXY`` entry makes the environment lookup non-empty, so on
machines whose VPN client configures WinINET (Internet Options) instead of
environment variables, every Python HTTP client — urllib, httpx, the Groq
SDK, requests — silently goes DIRECT while the browser and .NET apps use the
proxy. That breaks providers whose Cloudflare edge blocks the user's direct
IP (observed: Cerebras returns "Sorry, you have been blocked" 403).

``apply_system_proxy`` mirrors the user's WinINET settings into the process
environment once at startup, unless proxy environment variables are already
set (explicit environment wins). PAC (``AutoConfigURL``) cannot be resolved
without a JS engine and is left alone.
"""
from __future__ import annotations

import os
from typing import MutableMapping, Optional

try:  # pragma: no cover - import guard, exercised on non-Windows hosts
    import winreg
except ImportError:  # pragma: no cover
    winreg = None  # type: ignore[assignment]

_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Internet Settings"
# urllib's environment bypass only does literal suffix matching; loopback must
# always stay excluded so local services keep working once env proxies are set.
_LOCAL_BYPASS = ("127.0.0.1", "localhost", "::1")
_PROXY_ENV_NAMES = (
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "ALL_PROXY",
    "http_proxy",
    "https_proxy",
    "all_proxy",
)


def _read_wininet_settings() -> dict:
    """Read the WinINET proxy values; empty mapping when unavailable."""
    if winreg is None:
        return {}
    values: dict = {}
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _REG_PATH) as key:
            for name in (
                "ProxyEnable",
                "ProxyServer",
                "ProxyOverride",
                "AutoConfigURL",
            ):
                try:
                    value, _ = winreg.QueryValueEx(key, name)
                except OSError:
                    continue
                values[name] = value
    except OSError:
        return {}
    return values


def _proxy_map(settings: dict) -> dict[str, str]:
    """Parse ``ProxyServer`` into urllib's per-scheme proxy mapping."""
    if not settings.get("ProxyEnable"):
        return {}
    if str(settings.get("AutoConfigURL") or "").strip():
        # A PAC script needs a JS engine; never guess an endpoint from it.
        return {}
    server = str(settings.get("ProxyServer") or "").strip()
    if not server:
        return {}
    proxies: dict[str, str] = {}
    for part in server.split(";"):
        part = part.strip()
        if not part:
            continue
        scheme, separator, hostport = part.partition("=")
        if not separator:
            scheme, hostport = "", part
        scheme = scheme.strip().lower()
        hostport = hostport.strip()
        if not hostport:
            continue
        if scheme in ("http", "https"):
            proxies[scheme] = f"http://{hostport}"
        elif not scheme:
            # A bare host:port applies to every scheme.
            proxies.setdefault("http", f"http://{hostport}")
            proxies.setdefault("https", f"http://{hostport}")
    return proxies


def _bypass_entries(settings: dict) -> list[str]:
    """Translate WinINET override entries into NO_PROXY suffix entries.

    urllib's environment bypass is literal suffix matching, so it cannot
    express WinINET's ``?``/``*`` globs or CIDR ranges: ``*.corp.example``
    becomes ``corp.example`` (matching itself and every subdomain, which is
    also how httpx reads NO_PROXY), while interior-wildcard and CIDR entries
    are dropped instead of becoming dead rules. ``<local>`` is handled by the
    caller as the always-present loopback exemption.
    """
    entries: list[str] = []
    override = str(settings.get("ProxyOverride") or "")
    for raw in override.replace(";", ",").split(","):
        entry = raw.strip().lower()
        if not entry or entry == "<local>":
            continue
        if "/" in entry or "*" in entry.lstrip("*."):
            continue
        if entry.startswith("*."):
            entry = entry[2:]
        elif entry.startswith("*"):
            continue
        if entry and entry not in entries:
            entries.append(entry)
    return entries


def apply_system_proxy(
    environ: Optional[MutableMapping[str, str]] = None,
) -> dict[str, str]:
    """Mirror WinINET proxy settings into the environment.

    Returns the mapping that was applied (empty when the environment already
    declares a proxy or WinINET has none). Explicit proxy environment
    variables always win over the registry.
    """
    env = os.environ if environ is None else environ
    if any(env.get(name) for name in _PROXY_ENV_NAMES):
        return {}
    settings = _read_wininet_settings()
    proxies = _proxy_map(settings)
    if not proxies:
        return {}
    applied: dict[str, str] = {}
    if "http" in proxies:
        env["HTTP_PROXY"] = proxies["http"]
        applied["HTTP_PROXY"] = proxies["http"]
    if "https" in proxies:
        env["HTTPS_PROXY"] = proxies["https"]
        applied["HTTPS_PROXY"] = proxies["https"]
    bypass = list(_LOCAL_BYPASS)
    for entry in _bypass_entries(settings):
        if entry not in bypass:
            bypass.append(entry)
    current = env.get("NO_PROXY") or env.get("no_proxy") or ""
    merged = [item.strip() for item in current.split(",") if item.strip()]
    for entry in bypass:
        if entry not in merged:
            merged.append(entry)
    env["NO_PROXY"] = ",".join(merged)
    applied["NO_PROXY"] = env["NO_PROXY"]
    return applied

"""Offline-fallback helper (plan item 19).

When the user picks the cloud engine but the network is down or the key is
missing, we don't want a hard crash. This module centralizes the probe and
the fallback decision so the GUI/pipeline can call one function.
"""
from __future__ import annotations

import logging
import os
import threading
import urllib.error
import urllib.request
from dataclasses import dataclass, field

from config import APP_VERSION

log = logging.getLogger(__name__)

# Hard ceiling for the whole cloud probe. The HTTP request below has its own
# timeout, but DNS resolution (getaddrinfo) has none on Windows and can hang
# for the system resolver's full retry window. We bound the entire probe so
# the UI's worker thread can't stall.
_PROBE_TIMEOUT = 6.0

# Same rule as analysis/groq.py: the API sits behind Cloudflare, which
# rejects the bare python-urllib signature (error 1010) before the request
# ever reaches the API.
_USER_AGENT = f"MeThemRecorder/{APP_VERSION}"

_MODELS_URL = "https://api.groq.com/openai/v1/models"


def _msg(key: str, **params) -> dict:
    """Locale-agnostic message payload, the same shape gui.webapi._common.msg
    builds. Duplicated here so the transcription layer never imports gui;
    the frontend i18n dictionaries own every human-readable string.
    """
    return {"key": key, "params": params}


def _http_probe(api_key: str) -> int:
    """One authenticated GET /models. Returns the HTTP status code.

    Raises OSError (URLError and friends) when the host is unreachable.
    """
    req = urllib.request.Request(
        _MODELS_URL,
        headers={"Authorization": f"Bearer {api_key}", "User-Agent": _USER_AGENT},
    )
    try:
        with urllib.request.urlopen(req, timeout=3.0) as resp:
            return int(resp.status)
    except urllib.error.HTTPError as exc:
        return int(exc.code)


@dataclass
class CloudProbe:
    """Result of a cloud-engine readiness check.

    ``message`` is the locale-agnostic UI payload (i18n key + params) shown
    when ok is False; ``reason`` is an English detail string for logs only
    and is never surfaced raw to the user.
    """

    ok: bool
    message: dict = field(default_factory=dict)
    reason: str = ""


def probe_cloud(engine_key: str) -> CloudProbe:
    """Quick readiness check for a cloud engine.

    For "groq" we check the API key presence and one authenticated request
    to the /models endpoint. A bare TCP connect is not enough: Groq's region
    blocks answer on the HTTP layer, so a blocked client passes a socket
    probe and only meets the raw 403 after the recording, when the failed
    transcript surfaces as a generic error. 401/403 are permanent (bad key,
    blocked region/network) and stop the engine before recording starts;
    any other outcome (200, or a transient 5xx the socket path reached) is
    left to the engine's own retry logic. Local engines are always
    considered available (the heavy torch check happens lazily in the
    engine).
    """
    if engine_key in ("local", "native"):
        return CloudProbe(True, reason="local engine")

    if engine_key != "groq":
        return CloudProbe(
            False,
            message=_msg("error.unknownEngine", value=engine_key),
            reason=f"unknown engine {engine_key!r}",
        )

    api_key = os.environ.get("GROQ_API_KEY")
    if not api_key:
        return CloudProbe(
            False,
            message=_msg("error.groqKeyMissing"),
            reason="no GROQ_API_KEY",
        )

    result = CloudProbe(False, message=_msg("error.cloudUnreachable"),
                        reason="probe join timeout")

    def _probe():
        try:
            status = _http_probe(api_key)
        except OSError as exc:
            result.ok = False
            result.message = _msg("error.cloudUnreachable")
            result.reason = f"connection failed: {exc}"
            return
        if status == 401:
            result.ok = False
            result.message = _msg("error.cloudKeyRejected")
            result.reason = "API key rejected (401)"
        elif status == 403:
            result.ok = False
            result.message = _msg("error.cloudRegionBlocked")
            result.reason = "access denied (403), region or network block"
        else:
            # 200 — available. 5xx is transient: the endpoint was reached,
            # and the engine's own retries handle it far better than a
            # preflight that blocks recording on a blip.
            result.ok = True
            result.reason = f"HTTP {status}"

    t = threading.Thread(target=_probe, name="cloud-probe", daemon=True)
    t.start()
    t.join(timeout=_PROBE_TIMEOUT)
    return result

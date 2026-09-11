"""Offline-fallback helper (plan item 19).

When the user picks the cloud engine but the network is down or the key is
missing, we don't want a hard crash. This module centralizes the probe and
the fallback decision so the GUI/pipeline can call one function.
"""
from __future__ import annotations

import logging
import os
import socket
import threading
from dataclasses import dataclass

log = logging.getLogger(__name__)

# Hard ceiling for the whole cloud probe. socket.create_connection has its
# own per-attempt timeout, but DNS resolution (gethostbyname / getaddrinfo)
# has none on Windows and can hang for the system resolver's full retry
# window. We bound the entire probe so the UI's worker thread can't stall.
_PROBE_TIMEOUT = 4.0


@dataclass
class CloudProbe:
    """Result of a cloud-engine readiness check."""

    ok: bool
    reason: str  # human-friendly, shown to the user when ok is False


def probe_cloud(engine_key: str) -> CloudProbe:
    """Quick readiness check for a cloud engine.

    For "groq" we check the API key presence and a 2-second TCP connect to
    api.groq.com. Local engines are always considered available (the heavy
    torch check happens lazily in the engine).
    """
    if engine_key in ("local", "native"):
        return CloudProbe(True, "локальный движок")

    if engine_key != "groq":
        return CloudProbe(False, f"неизвестный движок {engine_key!r}")

    if not os.environ.get("GROQ_API_KEY"):
        return CloudProbe(
            False,
            "Нет Groq API key. Введите его в приложении, нажмите «Сохранить ключи» "
            "или переключитесь на локальный движок.",
        )

    # Cheap reachability check: TCP connect to the API host. We run the
    # whole thing under a hard timeout because DNS resolution has no
    # per-call timeout on Windows and could otherwise hang the worker.
    result = {"ok": False, "reason": "превышен таймаут проверки сети"}

    def _probe():
        try:
            socket.gethostbyname("api.groq.com")
            with socket.create_connection(("api.groq.com", 443), timeout=2.0):
                pass
            result["ok"] = True
            result["reason"] = "Groq доступен"
        except OSError as exc:
            result["ok"] = False
            result["reason"] = (
                f"Нет соединения с api.groq.com ({exc}). "
                f"Переключитесь на локальный движок."
            )

    t = threading.Thread(target=_probe, name="cloud-probe", daemon=True)
    t.start()
    t.join(timeout=_PROBE_TIMEOUT)
    return CloudProbe(result["ok"], result["reason"])

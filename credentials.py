"""Load and persist application API tokens without putting them in settings.json."""
from __future__ import annotations

import os
from pathlib import Path

from config import ENV_FILE


TOKEN_NAMES = ("GROQ_API_KEY", "HF_TOKEN")


def load_tokens(path: Path = ENV_FILE) -> None:
    """Load tokens from ``.env`` while preserving explicitly set env vars."""
    from dotenv import load_dotenv

    load_dotenv(dotenv_path=path, override=False)


def current_tokens() -> dict[str, str]:
    """Return the current token values for populating masked GUI entries."""
    return {name: os.environ.get(name, "") for name in TOKEN_NAMES}


def activate_tokens(groq_api_key: str, hf_token: str) -> None:
    """Apply entry values to this process without writing them to disk."""
    values = {"GROQ_API_KEY": groq_api_key.strip(), "HF_TOKEN": hf_token.strip()}
    for name, value in values.items():
        if value:
            os.environ[name] = value
        else:
            os.environ.pop(name, None)


def save_tokens(groq_api_key: str, hf_token: str, path: Path = ENV_FILE) -> None:
    """Persist tokens to the git-ignored ``.env`` and activate them now."""
    from dotenv import set_key

    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.touch()

    values = {
        "GROQ_API_KEY": groq_api_key.strip(),
        "HF_TOKEN": hf_token.strip(),
    }
    for name, value in values.items():
        set_key(str(path), name, value, quote_mode="always")
    activate_tokens(groq_api_key, hf_token)


def mask_token(value: str) -> str:
    """Return a display-safe mask like ``gsk_••••aB3x`` for a stored token."""
    if not value:
        return ""
    prefix = value.split("_", 1)[0]
    return f"{prefix}_••••{value[-4:]}"


def delete_token(name: str) -> None:
    """Remove a single token from ``.env`` and from the process environment."""
    if name not in TOKEN_NAMES:
        return
    path = ENV_FILE
    if path.exists():
        lines = path.read_text(encoding="utf-8").splitlines()
        kept = [ln for ln in lines if not ln.startswith(f"{name}=")]
        path.write_text(("\n".join(kept)).strip() + "\n", encoding="utf-8")
    os.environ.pop(name, None)


def verify_groq(api_key: str) -> dict:
    """Lightweight Groq key check via models.list() (no audio upload)."""
    if not api_key or not api_key.strip():
        return {"ok": False, "message": "не вказано"}
    try:
        from groq import AuthenticationError, APIConnectionError, Groq
    except ImportError:
        return {"ok": False, "message": "Бібліотека groq не встановлена"}
    try:
        client = Groq(api_key=api_key.strip())
        client.models.list()
    except AuthenticationError:
        return {"ok": False, "message": "Невалідний ключ (401)"}
    except APIConnectionError:
        return {"ok": False, "message": "Немає зʼєднання з Groq"}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "message": f"Groq: {type(exc).__name__}"}
    return {"ok": True, "message": "Groq підключено"}


def verify_hf(token: str) -> dict:
    """Lightweight HF token check via the whoami-v2 API (stdlib urllib)."""
    if not token or not token.strip():
        return {"ok": True, "message": "не вказано (необовʼязково)"}
    import json
    import urllib.error
    import urllib.request

    url = "https://huggingface.co/api/whoami-v2"
    req = urllib.request.Request(
        url, headers={"Authorization": f"Bearer {token.strip()}"}
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            status = getattr(resp, "status", 200)
            if status != 200:
                return {"ok": False, "message": f"HF: HTTP {status}"}
    except urllib.error.HTTPError as exc:
        if exc.code == 401:
            return {"ok": False, "message": "Невалідний HF-токен (401)"}
        return {"ok": False, "message": f"HF: HTTP {exc.code}"}
    except urllib.error.URLError:
        return {"ok": False, "message": "Немає зʼєднання з HF"}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "message": f"HF: {type(exc).__name__}"}
    return {"ok": True, "message": "HF-токен валідний"}

"""Load and persist API tokens outside settings.json.

Source runs use the project-local git-ignored ``.env``; frozen releases resolve
the same private file format under the current user's LocalAppData.

Besides the fixed provider tokens there is one key per named Custom API
profile, stored as ``CUSTOM_API_KEY_<ID>`` (see ``settings.py`` for the profile
model). ``CUSTOM_API_KEY`` remains the single pre-profile slot: a migrated
profile keeps pointing at it until its key is saved under the canonical name.
"""
from __future__ import annotations

import contextlib
import os
from pathlib import Path

from config import ENV_FILE

from settings import CUSTOM_PROFILE_KEY_PREFIX, LEGACY_CUSTOM_KEY_ENV


TOKEN_NAMES = (
    "GROQ_API_KEY",
    "HF_TOKEN",
    "OPENROUTER_API_KEY",
    LEGACY_CUSTOM_KEY_ENV,
    "CEREBRAS_API_KEY",
)


def is_custom_profile_token(name: str) -> bool:
    """Whether ``name`` addresses a named Custom API profile's key."""
    return str(name).startswith(CUSTOM_PROFILE_KEY_PREFIX) and bool(
        str(name)[len(CUSTOM_PROFILE_KEY_PREFIX):]
    )


def custom_profile_key(profile: dict) -> str:
    """The stored key of one profile; empty means an unauthenticated server.

    The variable name comes from the profile's own ``key_env``, so a migrated
    profile keeps reading the legacy ``CUSTOM_API_KEY`` until a key is saved
    for it, and every other profile addresses exactly its own variable.
    """
    name = str((profile or {}).get("key_env") or "").strip()
    if not name:
        profile_id = str((profile or {}).get("id") or "").strip().upper()
        name = f"{CUSTOM_PROFILE_KEY_PREFIX}{profile_id}"
    return (os.environ.get(name, "") or "").strip()


def write_token(name: str, value: str) -> None:
    """Write one ``.env`` variable atomically and activate it in-process.

    Same crash-safety contract as ``delete_token``: the file is read, the one
    line is replaced (or removed for an empty value), and a sibling
    ``.env.tmp`` is renamed over the original, so an interrupted write can
    never truncate the file or drop the other tokens.
    """
    path = ENV_FILE
    prefix = f"{name}="
    kept: list[str] = []
    if path.exists():
        kept = [
            line for line in path.read_text(encoding="utf-8").splitlines()
            if not line.startswith(prefix)
        ]
    clean = str(value or "").strip()
    if clean:
        kept.append(f'{name}="{clean}"')
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    try:
        tmp.write_text(("\n".join(kept)).strip() + "\n", encoding="utf-8")
        tmp.replace(path)
    except BaseException:
        with contextlib.suppress(OSError):
            tmp.unlink(missing_ok=True)
        raise
    if clean:
        os.environ[name] = clean
    else:
        os.environ.pop(name, None)


def _msg(key: str, **params) -> dict:
    """Return a locale-agnostic frontend message payload."""
    return {"key": key, "params": params}


def load_tokens(path: Path | None = None) -> None:
    """Load tokens from ``.env`` while preserving explicitly set env vars.

    ``path`` defaults to the current ``config.ENV_FILE`` resolved at call time
    (NOT at import time) so tests that monkeypatch it are honored.
    """
    from dotenv import load_dotenv

    if path is None:
        path = ENV_FILE
    load_dotenv(dotenv_path=path, override=False)


def current_tokens() -> dict[str, str]:
    """Return the current token values for populating masked GUI entries."""
    return {name: os.environ.get(name, "") for name in TOKEN_NAMES}


def activate_tokens(
    groq_api_key: str,
    hf_token: str,
    openrouter_api_key: str = "",
    custom_api_key: str = "",
    cerebras_api_key: str = "",
) -> None:
    """Apply entry values atomically without writing them to disk."""
    values = {
        "GROQ_API_KEY": groq_api_key.strip(),
        "HF_TOKEN": hf_token.strip(),
        "OPENROUTER_API_KEY": openrouter_api_key.strip(),
        "CUSTOM_API_KEY": custom_api_key.strip(),
        "CEREBRAS_API_KEY": cerebras_api_key.strip(),
    }
    previous = {name: os.environ.get(name) for name in values}
    try:
        for name, value in values.items():
            if value:
                os.environ[name] = value
            else:
                os.environ.pop(name, None)
    except Exception:
        for name, value in previous.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        raise


def save_tokens(
    groq_api_key: str,
    hf_token: str,
    path: Path | None = None,
    *,
    openrouter_api_key: str = "",
    custom_api_key: str = "",
    cerebras_api_key: str = "",
) -> None:
    """Persist tokens to the git-ignored ``.env`` and activate them now.

    ``path`` defaults to the current ``config.ENV_FILE`` resolved at call time
    (NOT at import time). The old ``path: Path = ENV_FILE`` default captured
    the real path once at import, which made test monkeypatches of
    ``credentials.ENV_FILE`` ineffective — so tests silently wrote ``gsk_x`` /
    ``hf_y`` into the real ``.env``, wiping the user's saved keys every run.
    """
    from dotenv import set_key

    if path is None:
        path = ENV_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.touch()

    values = {
        "GROQ_API_KEY": groq_api_key.strip(),
        "HF_TOKEN": hf_token.strip(),
        "OPENROUTER_API_KEY": openrouter_api_key.strip(),
        "CUSTOM_API_KEY": custom_api_key.strip(),
        "CEREBRAS_API_KEY": cerebras_api_key.strip(),
    }
    for name, value in values.items():
        set_key(str(path), name, value, quote_mode="always")
    activate_tokens(
        groq_api_key,
        hf_token,
        openrouter_api_key,
        custom_api_key,
        cerebras_api_key,
    )


def delete_token(name: str) -> None:
    """Remove a single token from ``.env`` and from the process environment.

    Rewrites the file atomically: a sibling ``.env.tmp`` is written and then
    ``os.replace``-d onto ``.env``, so a crash mid-write can never truncate the
    file or wipe the other tokens (the original ``.env`` stays intact until the
    rename succeeds). Mirrors ``output._atomic_write_text``.
    """
    if name not in TOKEN_NAMES and not is_custom_profile_token(name):
        return
    path = ENV_FILE
    if path.exists():
        kept = [
            ln for ln in path.read_text(encoding="utf-8").splitlines()
            if not ln.startswith(f"{name}=")
        ]
        tmp = path.with_name(path.name + ".tmp")
        try:
            tmp.write_text(("\n".join(kept)).strip() + "\n", encoding="utf-8")
            tmp.replace(path)
        except BaseException:
            with contextlib.suppress(OSError):
                tmp.unlink(missing_ok=True)
            raise
    os.environ.pop(name, None)


def verify_groq(api_key: str) -> dict:
    """Lightweight Groq key check via models.list() (no audio upload)."""
    if not api_key or not api_key.strip():
        return {"ok": False, "message": _msg("credentials.notProvided")}
    try:
        from groq import (
            APIConnectionError,
            APIStatusError,
            AuthenticationError,
            Groq,
            RateLimitError,
        )
    except ImportError:
        return {
            "ok": False,
            "message": _msg("credentials.libraryMissing", name="groq"),
        }
    try:
        # max_retries=0 so the timeout=10 is the real ceiling: with the SDK
        # default (2 retries + backoff) a hanging endpoint can take ~30s.
        client = Groq(api_key=api_key.strip(), timeout=10, max_retries=0)
        client.models.list()
    except AuthenticationError:
        return {
            "ok": False,
            "message": _msg("credentials.invalid", provider="Groq"),
        }
    except RateLimitError:
        return {
            "ok": False,
            "message": _msg("credentials.rateLimit", provider="Groq"),
        }
    except APIConnectionError:
        return {
            "ok": False,
            "message": _msg("credentials.connection", provider="Groq"),
        }
    except APIStatusError as exc:  # 4xx/5xx not covered above
        return {"ok": False, "message": f"Groq: HTTP {exc.status_code}"}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "message": f"Groq: {type(exc).__name__}"}
    return {
        "ok": True,
        "message": _msg("credentials.connected", provider="Groq"),
    }


def verify_hf(token: str) -> dict:
    """Lightweight HF token check via the whoami-v2 API (stdlib urllib)."""
    if not token or not token.strip():
        return {"ok": True, "message": _msg("credentials.optionalNotProvided")}
    import urllib.error
    import urllib.request

    url = "https://huggingface.co/api/whoami-v2"
    req = urllib.request.Request(
        url, headers={"Authorization": f"Bearer {token.strip()}"}
    )
    try:
        # urllib raises HTTPError for any non-2xx, so a plain 200 return means OK.
        with urllib.request.urlopen(req, timeout=10):
            pass
    except urllib.error.HTTPError as exc:
        if exc.code == 401:
            return {
                "ok": False,
                "message": _msg("credentials.invalid", provider="HF"),
            }
        return {"ok": False, "message": f"HF: HTTP {exc.code}"}
    except urllib.error.URLError:
        return {
            "ok": False,
            "message": _msg("credentials.connection", provider="HF"),
        }
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "message": f"HF: {type(exc).__name__}"}
    return {
        "ok": True,
        "message": _msg("credentials.valid", provider="HF"),
    }


def verify_openrouter(api_key: str) -> dict:
    """Check an OpenRouter key without sending transcript content."""
    if not api_key or not api_key.strip():
        return {"ok": True, "message": _msg("credentials.optionalNotProvided")}
    import urllib.error
    import urllib.request

    request = urllib.request.Request(
        "https://openrouter.ai/api/v1/key",
        headers={"Authorization": f"Bearer {api_key.strip()}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=10):
            pass
    except urllib.error.HTTPError as exc:
        if exc.code == 401:
            return {
                "ok": False,
                "message": _msg("credentials.invalid", provider="OpenRouter"),
            }
        if exc.code == 429:
            return {
                "ok": False,
                "message": _msg("credentials.rateLimit", provider="OpenRouter"),
            }
        return {"ok": False, "message": f"OpenRouter: HTTP {exc.code}"}
    except urllib.error.URLError:
        return {
            "ok": False,
            "message": _msg("credentials.connection", provider="OpenRouter"),
        }
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "message": f"OpenRouter: {type(exc).__name__}"}
    return {
        "ok": True,
        "message": _msg("credentials.connected", provider="OpenRouter"),
    }


def verify_cerebras(api_key: str) -> dict:
    """Check a Cerebras key against the models endpoint (no transcript sent)."""
    if not api_key or not api_key.strip():
        return {"ok": True, "message": _msg("credentials.optionalNotProvided")}
    import urllib.error
    import urllib.request

    from config import APP_VERSION

    request = urllib.request.Request(
        "https://api.cerebras.ai/v1/models",
        headers={
            "Authorization": f"Bearer {api_key.strip()}",
            # Cloudflare fronts the API and 403s (error 1010) the bare
            # python-urllib signature before the key is ever checked.
            "User-Agent": f"MeThemRecorder/{APP_VERSION}",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=10):
            pass
    except urllib.error.HTTPError as exc:
        if exc.code == 401:
            return {
                "ok": False,
                "message": _msg("credentials.invalid", provider="Cerebras"),
            }
        if exc.code == 429:
            return {
                "ok": False,
                "message": _msg("credentials.rateLimit", provider="Cerebras"),
            }
        if exc.code == 402:
            # No permanent free tier: without active billing the API answers
            # 402 on every request, including the key check.
            return {
                "ok": False,
                "message": _msg("credentials.billing", provider="Cerebras"),
            }
        return {"ok": False, "message": f"Cerebras: HTTP {exc.code}"}
    except urllib.error.URLError:
        return {
            "ok": False,
            "message": _msg("credentials.connection", provider="Cerebras"),
        }
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "message": f"Cerebras: {type(exc).__name__}"}
    return {
        "ok": True,
        "message": _msg("credentials.connected", provider="Cerebras"),
    }

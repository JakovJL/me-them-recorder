"""Analysis domain of the WebApi bridge: summary/Q&A providers, generation
jobs with cancellation and autosave, live questions, and estimates.

All methods were moved verbatim from ``gui/web_api.py``; the composition root
inherits ``AnalysisMixin`` so the public js_api contract is unchanged.
"""
from __future__ import annotations

import copy
import functools
import logging
import threading
import time
from typing import Callable, Optional

from config import (
    ANALYSIS_PROVIDERS,
    CEREBRAS_ANALYSIS_MODELS,
    CEREBRAS_REASONING_EFFORTS,
    DEFAULT_CEREBRAS_ANALYSIS_MODEL,
    DEFAULT_GROQ_ANALYSIS_MODEL,
    DEFAULT_OPENROUTER_MODEL,
    GROQ_ANALYSIS_MODELS,
    cerebras_analysis_model,
    groq_analysis_model,
    valid_openrouter_model_id,
)

from analysis.custom_api import normalize_base_url
from analysis.core import MAX_CHUNK_CHARS
from settings import (
    LEGACY_CUSTOM_KEY_ENV,
    MAX_CUSTOM_PROFILE_MODEL,
    MAX_CUSTOM_PROFILES,
    active_custom_profile,
    custom_profile_key_env,
    derive_custom_profile_id,
)

from gui.webapi.admission import Action
from gui.webapi._common import (
    _ANALYSIS_PHASE_EMIT_INTERVAL as analysis_phase_emit_interval,
    _ANALYSIS_REASONING_WINDOW_CHARS as analysis_reasoning_window_chars,
    MAX_MEETING_TITLE_CHARS as max_meeting_title_chars,
    msg,
)

# Streamed answer previews: at most four bridge events per second (the same
# budget as the Interview draft); the final ``question_done`` is never throttled.
_QUESTION_DELTA_MIN_INTERVAL = 0.25


def _root():
    """The root bridge module: home of the patchable seams this mixin reads.

    Tests monkeypatch names like ``gui.web_api.current_tokens`` or
    ``gui.web_api.APP_VERSION``; the mixin must read them at call time through
    the root module instead of binding stale imports at import time.
    """
    import gui.web_api as root

    return root


def _exception_msg(exc: Exception) -> dict:
    """Map known provider failures to stable keys, preserving unknown detail."""
    message_key = getattr(exc, "message_key", None)
    if isinstance(message_key, str) and message_key:
        return msg(message_key)
    message = str(exc) or type(exc).__name__
    if "Free model training" in message or "data policy" in message.lower():
        return msg("error.openrouterPrivacyPolicy")
    return msg("error.unexpected", message=message)

log = logging.getLogger(__name__)


class AnalysisMixin:
    """Summary and Q&A generation plus their provider/model configuration."""

    def set_openrouter_model(self, value: str) -> dict:
        # Model picks snapshot at admission: a running summary/Q&A keeps its
        # model, so the pick may land while they finish or a recording runs.
        if (not self._admit(Action.AI_SWITCH).ok):
            return {"ok": False, "error": msg("error.waitCurrentOp")}
        model = (value or DEFAULT_OPENROUTER_MODEL).strip()
        if not valid_openrouter_model_id(model):
            return {
                "ok": False,
                "error": msg("error.invalidOpenrouterModel"),
            }
        self.settings.openrouter_model = model
        self._persist_settings()
        return {"ok": True, "model": model}

    def set_groq_analysis_model(self, value: str) -> dict:
        """Pin the Groq analysis model (catalog ids only; no free-form ids)."""
        if (not self._admit(Action.AI_SWITCH).ok):
            return {"ok": False, "error": msg("error.waitCurrentOp")}
        model = (value or DEFAULT_GROQ_ANALYSIS_MODEL).strip()
        if groq_analysis_model(model) is None:
            return {"ok": False, "error": msg("error.invalidGroqModel")}
        self.settings.groq_analysis_model = model
        self._persist_settings()
        self._put("settings", {"groq_analysis_model": model})
        return {"ok": True, "model": model}

    def list_groq_analysis_models(self) -> dict:
        """The curated Groq analysis catalog for the settings dropdown.

        Static by design: Groq's /models endpoint mixes in transcription and
        enterprise models with no free/paid metadata, while this catalog is
        the honest, verified subset — each entry carries the selection-warning
        flag and the chunk ceiling the run will actually use.
        """
        models = [
            {
                "id": model["id"],
                "name": model["name"],
                "context_length": model["context_length"],
                "strict_tpm": model["strict_tpm"],
                "max_chunk_chars": model["max_chunk_chars"],
            }
            for model in GROQ_ANALYSIS_MODELS
        ]
        return {"ok": True, "models": models}

    def set_cerebras_analysis_model(self, value: str) -> dict:
        """Pin the Cerebras analysis model (catalog ids only)."""
        if (not self._admit(Action.AI_SWITCH).ok):
            return {"ok": False, "error": msg("error.waitCurrentOp")}
        model = (value or DEFAULT_CEREBRAS_ANALYSIS_MODEL).strip()
        if cerebras_analysis_model(model) is None:
            return {"ok": False, "error": msg("error.invalidCerebrasModel")}
        self.settings.cerebras_model = model
        self._persist_settings()
        self._put("settings", {"cerebras_model": model})
        return {"ok": True, "model": model}

    def list_cerebras_analysis_models(self) -> dict:
        """The curated Cerebras catalog with its reasoning semantics.

        ``reasoning_off`` is False for models that cannot disable reasoning
        (gpt-oss-120b); the Summary toggle then sends the "low" effort.
        """
        models = [
            {
                "id": model["id"],
                "name": model["name"],
                "context_length": model["context_length"],
                "strict_tpm": model["strict_tpm"],
                "max_chunk_chars": model["max_chunk_chars"],
                "reasoning_off": model["reasoning_off"],
            }
            for model in CEREBRAS_ANALYSIS_MODELS
        ]
        return {"ok": True, "models": models}

    def set_cerebras_reasoning_effort(self, value: str) -> dict:
        """Persist the effort used while the Summary reasoning toggle is on.

        Off stays owned by ``analysis_reasoning``: it sends "none" to models
        that accept it and "low" to gpt-oss-120b, which cannot disable
        reasoning at all.
        """
        if (not self._admit(Action.ANALYSIS_SETTINGS).ok):
            return {"ok": False, "error": msg("error.waitCurrentOp")}
        effort = str(value or "").strip().lower()
        if effort not in CEREBRAS_REASONING_EFFORTS:
            return {"ok": False, "error": msg("error.invalidCerebrasReasoning")}
        self.settings.cerebras_reasoning_effort = effort
        self._persist_settings()
        self._put("settings", {"cerebras_reasoning_effort": effort})
        return {"ok": True, "reasoning_effort": effort}

    def set_analysis_provider(self, value: str) -> dict:
        """Select the provider used by summaries, Q&A and interview answers.

        Every job reads the provider at admission, so the switch is allowed
        while a summary/Q&A finishes and during a recording (the sidebar's
        AI-helper picker): the next ask uses the new provider.
        """
        if (not self._admit(Action.AI_SWITCH).ok):
            return {"ok": False, "error": msg("error.waitCurrentOp")}
        provider = str(value or "").strip().lower()
        if provider not in ANALYSIS_PROVIDERS:
            return {
                "ok": False,
                "error": msg("error.unknownAnalysisProvider", value=provider),
            }
        if provider == "custom" and (
            not str(self.settings.custom_api_base_url or "").strip()
            or not str(self.settings.custom_api_model or "").strip()
        ):
            return {"ok": False, "error": msg("error.customApiNotConfigured")}
        self.settings.analysis_provider = provider
        self._persist_settings()
        self._put("settings", {"analysis_provider": provider})
        return {"ok": True, "provider": provider}

    def set_analysis_focus_default(self, sections=None, emphasis=None) -> dict:
        """Persist the default summary focus for future analyses.

        Only the section list and detail level are stored; the free-text
        instructions are ephemeral per-meeting input and never persisted.
        """
        from analysis.core import normalize_focus

        normalized = normalize_focus({
            "sections": sections if isinstance(sections, list) else [],
            "emphasis": emphasis if isinstance(emphasis, str) else "",
            "instructions": "",
        })
        self.settings.analysis_focus = {
            "sections": normalized["sections"],
            "emphasis": normalized["emphasis"],
        }
        self._persist_settings()
        self._put("settings", {"analysis_focus": self.settings.analysis_focus})
        return {"ok": True, "analysis_focus": self.settings.analysis_focus}

    def list_custom_models(
        self,
        base_url: str,
        api_key: str = "",
        force_refresh: bool = False,
    ) -> dict:
        """Fetch and cache one OpenAI-compatible ``GET /models`` catalogue."""
        try:
            from analysis.custom_api import list_models, normalize_base_url

            normalized_url = normalize_base_url(base_url)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": _exception_msg(exc), "models": []}
        key = str(api_key or "").strip() or self._custom_api_key
        identity = (normalized_url, key)
        cached = getattr(self, "_custom_models_cache", None)
        cached_at = getattr(self, "_custom_models_cache_at", 0.0)
        cache_ttl = getattr(self, "_custom_models_cache_ttl", 300.0)
        if (
            cached is not None
            and getattr(self, "_custom_models_cache_identity", None) == identity
            and not force_refresh
            and _root().time.monotonic() - cached_at < cache_ttl
        ):
            return {"ok": True, "base_url": normalized_url, "models": cached}
        try:
            models = list_models(normalized_url, key)
        except Exception as exc:  # noqa: BLE001
            log.warning("Custom API model list failed: %s", exc)
            return {"ok": False, "error": _exception_msg(exc), "models": []}
        self._custom_models_cache = models
        self._custom_models_cache_at = _root().time.monotonic()
        self._custom_models_cache_identity = identity
        return {"ok": True, "base_url": normalized_url, "models": models}

    # --------------------------------------------------- custom API profiles
    def _custom_profile_name(self) -> str:
        """Display name of the active Custom API profile, or "".

        Recorded with the result so the summary footer can name the profile
        that ran it: endpoint, model, and key all live per profile, so the
        provider label alone does not say which service spent the tokens.
        """
        profile = active_custom_profile(
            self.settings.custom_api_profiles, self.settings.custom_api_active_id
        )
        return str((profile or {}).get("name") or "").strip()

    def _custom_profiles_snapshot(self) -> list[dict]:
        """The profile list for the UI: no key values, only whether one exists."""
        from credentials import custom_profile_key

        active_id = self.settings.custom_api_active_id
        return [
            {
                "id": str(profile.get("id") or ""),
                "name": str(profile.get("name") or ""),
                "base_url": str(profile.get("base_url") or ""),
                "model": str(profile.get("model") or ""),
                "active": str(profile.get("id") or "") == active_id,
                "has_key": bool(custom_profile_key(profile)),
            }
            for profile in self.settings.custom_api_profiles
        ]

    def _custom_profiles_payload(self, **extra) -> dict:
        """The profile list plus the state a mutation may have changed.

        ``provider`` travels with every payload: saving a complete profile
        activates the provider, and the panel mirrors the answer instead of
        assuming it. ``active`` is the active profile's projection (base URL +
        model), which is what the panel reloads its fields from.
        """
        profiles = self._custom_profiles_snapshot()
        payload = {
            "ok": True,
            "profiles": profiles,
            "active_id": self.settings.custom_api_active_id,
            "active": next((item for item in profiles if item["active"]), None),
            "provider": self.settings.analysis_provider,
        }
        payload.update(extra)
        return payload

    def _store_custom_profiles(
        self, profiles: list, active_id: str, *, provider: Optional[str] = None
    ) -> None:
        """Persist the profile list and refresh the active-profile projection.

        The two legacy settings fields are derived here rather than written by
        the callers: the analysis transport, the glossary-readiness check, and
        the frontend store all read that single slot while the user edits the
        profile list.
        """
        self.settings.custom_api_profiles = [dict(profile) for profile in profiles]
        active = active_custom_profile(profiles, active_id)
        self.settings.custom_api_active_id = str(active["id"]) if active else ""
        self.settings.custom_api_base_url = (
            str(active["base_url"]) if active else ""
        )
        self.settings.custom_api_model = str(active["model"]) if active else ""
        if provider is not None:
            self.settings.analysis_provider = provider
        self._persist_settings()

    def _emit_custom_profiles(self) -> None:
        """Publish the profile list and the projection to the UI."""
        self._put("settings", {
            "custom_api_profiles": self._custom_profiles_snapshot(),
            "custom_api_active_id": self.settings.custom_api_active_id,
            "custom_api_base_url": self.settings.custom_api_base_url,
            "custom_api_model": self.settings.custom_api_model,
            "analysis_provider": self.settings.analysis_provider,
        })

    def _active_custom_profile(self) -> Optional[dict]:
        return active_custom_profile(
            self.settings.custom_api_profiles, self.settings.custom_api_active_id
        )

    def _active_custom_profile_key(self) -> str:
        """The API key of the active profile ('' = unauthenticated server).

        With no profile at all the pre-profile single key remains the source,
        so a hand-built Settings (tests, a legacy in-memory path) keeps its
        historical behavior.
        """
        from credentials import custom_profile_key

        profile = self._active_custom_profile()
        if profile is None:
            return str(getattr(self, "_custom_api_key", "") or "")
        return custom_profile_key(profile)

    def _write_profile_key(self, profile: dict, value: str) -> str:
        """Store one profile's key under its own variable; return the name.

        A key saved for a migrated profile moves it off the legacy single slot
        (the old variable is deleted, not copied), so a stale duplicate cannot
        resurface when the key is later changed or deleted.
        """
        from credentials import delete_token, write_token

        canonical = custom_profile_key_env(str(profile.get("id") or ""))
        write_token(canonical, value)
        if profile.get("key_env") == LEGACY_CUSTOM_KEY_ENV:
            delete_token(LEGACY_CUSTOM_KEY_ENV)
            self._custom_api_key = ""
        profile["key_env"] = canonical
        return canonical

    def _delete_profile_key(self, profile: dict) -> None:
        """Remove one profile's stored key (its own variable, legacy included)."""
        from credentials import delete_token

        name = str(profile.get("key_env") or "") or custom_profile_key_env(
            str(profile.get("id") or "")
        )
        delete_token(name)
        if name == LEGACY_CUSTOM_KEY_ENV:
            self._custom_api_key = ""

    def save_custom_profile(
        self,
        id: str = "",
        name: str = "",
        base_url: str = "",
        model: str = "",
        api_key: str = "",
    ) -> dict:
        """Create or update one profile WITHOUT touching the live server.

        This is the path that makes the owner's invariants true: the
        configuration saves whether or not the server answers, the key can be
        set ahead of time, and "save now, pick a model later" is a valid state
        — the provider is simply not activated until the active profile has
        both a base URL and a model. ``api_key`` empty keeps the stored key.

        Validation never blocks the click: the payload names the offending
        field (``field``) and the panel paints it with a danger border.
        """
        if (not self._admit(Action.ANALYSIS_SETTINGS).ok):
            return {"ok": False, "error": msg("error.waitCurrentOp")}
        profiles = [dict(profile) for profile in self.settings.custom_api_profiles]
        profile_id = str(id or "").strip().upper()
        entry = next(
            (profile for profile in profiles if profile.get("id") == profile_id),
            None,
        )
        if profile_id and entry is None:
            return {"ok": False, "field": "id", "error": msg("error.customProfileMissing")}
        if entry is None and len(profiles) >= MAX_CUSTOM_PROFILES:
            return {
                "ok": False,
                "field": "name",
                "error": msg("error.customProfileLimit", limit=MAX_CUSTOM_PROFILES),
            }
        clean_name = " ".join(str(name or "").split())
        if not clean_name:
            return {"ok": False, "field": "name", "error": msg("error.customProfileName")}
        clean_url = str(base_url or "").strip()
        normalized_url = ""
        if clean_url:
            try:
                normalized_url = normalize_base_url(clean_url)
            except Exception:  # noqa: BLE001 - surfaced as a field error, not a crash
                return {
                    "ok": False,
                    "field": "base_url",
                    "error": msg("error.customApiInvalidUrl"),
                }
        clean_model = " ".join(str(model or "").split())
        if len(clean_model) > MAX_CUSTOM_PROFILE_MODEL:
            return {
                "ok": False,
                "field": "model",
                "error": msg("error.customProfileModel"),
            }
        if entry is None:
            profile_id = derive_custom_profile_id(
                clean_name, [str(item.get("id") or "") for item in profiles]
            )
            entry = {
                "id": profile_id,
                "name": clean_name,
                "base_url": normalized_url,
                "model": clean_model,
                "key_env": custom_profile_key_env(profile_id),
            }
            profiles.append(entry)
        else:
            entry["name"] = clean_name
            entry["base_url"] = normalized_url
            entry["model"] = clean_model
        key_value = str(api_key or "").strip()
        if key_value:
            try:
                self._write_profile_key(entry, key_value)
            except Exception as exc:  # noqa: BLE001
                return {"ok": False, "error": msg("error.unexpected", message=str(exc))}
        # Saving a complete profile makes it the provider's target, exactly
        # like the panel's "Save and use" button promises. An incomplete one is
        # still saved and selected for editing, but the provider keeps running
        # on its current choice.
        activatable = bool(normalized_url and clean_model)
        self._store_custom_profiles(
            profiles, profile_id, provider="custom" if activatable else None
        )
        self._emit_custom_profiles()
        return self._custom_profiles_payload(
            activated=activatable,
            profile=next(
                (item for item in self._custom_profiles_snapshot() if item["id"] == profile_id),
                None,
            ),
        )

    def select_custom_profile(self, id: str) -> dict:
        """Make one profile the active (transport-facing) one.

        Selecting never activates the provider by itself: the panel's save
        button owns activation, and a profile whose base URL or model is still
        empty simply cannot serve a request yet.
        """
        if (not self._admit(Action.AI_SWITCH).ok):
            return {"ok": False, "error": msg("error.waitCurrentOp")}
        profile_id = str(id or "").strip().upper()
        profiles = [dict(profile) for profile in self.settings.custom_api_profiles]
        if not any(profile.get("id") == profile_id for profile in profiles):
            return {"ok": False, "error": msg("error.customProfileMissing")}
        self._store_custom_profiles(profiles, profile_id)
        self._emit_custom_profiles()
        return self._custom_profiles_payload()

    def delete_custom_profile(self, id: str) -> dict:
        """Delete one profile together with its stored key.

        The provider choice is deliberately left alone: deleting the active
        profile promotes the next one (the panel then shows it), and an
        incomplete successor reads as "not configured" through the ordinary
        readiness checks instead of silently switching the user to OpenRouter.
        """
        if (not self._admit(Action.ANALYSIS_SETTINGS).ok):
            return {"ok": False, "error": msg("error.waitCurrentOp")}
        profile_id = str(id or "").strip().upper()
        profiles = [dict(profile) for profile in self.settings.custom_api_profiles]
        entry = next(
            (profile for profile in profiles if profile.get("id") == profile_id),
            None,
        )
        if entry is None:
            return {"ok": False, "error": msg("error.customProfileMissing")}
        try:
            self._delete_profile_key(entry)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": msg("error.unexpected", message=str(exc))}
        remaining = [
            profile for profile in profiles if profile.get("id") != profile_id
        ]
        active_id = self.settings.custom_api_active_id
        if active_id == profile_id:
            active_id = str(remaining[0]["id"]) if remaining else ""
        self._store_custom_profiles(remaining, active_id)
        self._emit_custom_profiles()
        return self._custom_profiles_payload(deleted=profile_id)

    def delete_custom_profile_key(self, id: str) -> dict:
        """Forget one profile's stored key (for an unauthenticated server)."""
        if (not self._admit(Action.ANALYSIS_SETTINGS).ok):
            return {"ok": False, "error": msg("error.waitCurrentOp")}
        profile_id = str(id or "").strip().upper()
        entry = next(
            (
                profile
                for profile in self.settings.custom_api_profiles
                if profile.get("id") == profile_id
            ),
            None,
        )
        if entry is None:
            return {"ok": False, "error": msg("error.customProfileMissing")}
        try:
            self._delete_profile_key(entry)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": msg("error.unexpected", message=str(exc))}
        self._emit_custom_profiles()
        return self._custom_profiles_payload()

    def list_openrouter_models(self, force_refresh: bool = False) -> dict:
        """Return current compatible models plus the random free router."""
        random_model = {
            "id": DEFAULT_OPENROUTER_MODEL,
            "name": DEFAULT_OPENROUTER_MODEL,
            "context_length": None,
            "expiration_date": None,
            "is_free": True,
            "prompt_price": 0.0,
            "completion_price": 0.0,
            "supports_structured_output": True,
        }
        cached = getattr(self, "_openrouter_models_cache", None)
        cached_at = getattr(self, "_openrouter_models_cache_at", 0.0)
        cache_ttl = getattr(self, "_openrouter_models_cache_ttl", 300.0)
        cache_age = _root().time.monotonic() - cached_at
        cache_fresh = (
            cached is not None
            and not force_refresh
            and cache_age < cache_ttl
        )
        if cache_fresh:
            return {"ok": True, "models": [random_model, *cached]}
        try:
            from analysis import list_models

            models = list_models()
        except Exception as exc:  # noqa: BLE001
            log.warning("OpenRouter model list failed: %s", exc)
            return {"ok": False, "error": msg("error.unexpected", message=str(exc)), "models": [random_model]}
        self._openrouter_models_cache = models
        self._openrouter_models_cache_at = _root().time.monotonic()
        return {"ok": True, "models": [random_model, *models]}

    def _openrouter_supports_structured_output(self, model_id: str) -> bool:
        """Use relaxed JSON prompting for catalog models without schema support."""
        if model_id == DEFAULT_OPENROUTER_MODEL:
            return True
        cached = getattr(self, "_openrouter_models_cache", None)
        if cached is None:
            try:
                from analysis import list_models

                cached = list_models()
                self._openrouter_models_cache = cached
                self._openrouter_models_cache_at = _root().time.monotonic()
            except Exception as exc:  # noqa: BLE001
                log.warning("OpenRouter model capability lookup failed: %s", exc)
                return False
        for model in cached:
            if model.get("id") == model_id:
                return bool(model.get("supports_structured_output", True))
        return False

    def _resolve_chunk_cap(self, provider: str, model: str) -> int:
        """Transcript-chunk cap for the analysis model (24k floor, 128k ceiling).

        Only OpenRouter models with a known catalogue context window get a
        larger cap than the conservative 24k default; Custom APIs and the
        random free router keep it. Groq models carry their own catalog
        ceiling: the strict-TPM family must fit a request plus its answer
        inside 8K tokens/minute, so it is capped below 24k regardless of its
        context window. May fetch the model catalogue on a cold cache — call
        it from a worker thread, never the UI thread.
        """
        if provider == "groq":
            entry = groq_analysis_model(model)
            if entry:
                return int(entry["max_chunk_chars"])
            return MAX_CHUNK_CHARS
        if provider == "cerebras":
            entry = cerebras_analysis_model(model)
            if entry:
                return int(entry["max_chunk_chars"])
            return MAX_CHUNK_CHARS
        if provider != "openrouter" or model == DEFAULT_OPENROUTER_MODEL:
            return MAX_CHUNK_CHARS
        context_length = None
        for entry in self.list_openrouter_models().get("models", []):
            if entry.get("id") == model:
                context_length = entry.get("context_length")
                break
        from analysis.core import chunk_cap_for_context

        return chunk_cap_for_context(context_length)

    def _resolve_model_name(self, model_id: str) -> str:
        """Return a human-friendly model name if the catalogue is already loaded.

        Deliberately never triggers a network fetch: if the cache is empty we
        fall back to the raw id rather than block the worker thread on an HTTP
        call. The catalogue is normally warm by the time an analysis completes
        because the user picked the model from the settings dialog.
        """
        if not model_id:
            return ""
        if model_id == DEFAULT_OPENROUTER_MODEL:
            return DEFAULT_OPENROUTER_MODEL
        cached = getattr(self, "_openrouter_models_cache", None)
        if not cached:
            return model_id
        for model in cached:
            if model.get("id") == model_id:
                name = model.get("name")
                return str(name) if isinstance(name, str) and name.strip() else model_id
        return model_id

    def _analysis_output_language(self, segments: list) -> Optional[str]:
        """The language analysis results must be written in: the transcript's
        own language (forced by the user's recognition setting, else the
        language the recognizer detected). ``None`` falls back to the base
        prompt, which asks for the transcript's predominant language."""
        setting = (self.settings.language or "").strip().lower()
        if setting and setting != "auto":
            return setting
        for seg in segments:
            lang = getattr(seg, "language", None)
            if lang:
                return str(lang)
        return None

    def _resolve_analysis_model_name(self, provider: str, model_id: str) -> str:
        if provider == "openrouter":
            return self._resolve_model_name(model_id)
        if provider == "groq":
            entry = groq_analysis_model(model_id)
            if entry:
                return str(entry["name"])
            return model_id
        if provider == "cerebras":
            entry = cerebras_analysis_model(model_id)
            if entry:
                return str(entry["name"])
            return model_id
        cached = getattr(self, "_custom_models_cache", None) or []
        for model in cached:
            if model.get("id") == model_id:
                name = model.get("name")
                return str(name) if isinstance(name, str) and name.strip() else model_id
        return model_id

    def set_openrouter_data_collection(self, value: bool) -> dict:
        if (not self._admit(Action.ANALYSIS_SETTINGS).ok):
            return {"ok": False, "error": msg("error.waitCurrentOp")}
        enabled = bool(value)
        self.settings.openrouter_allow_data_collection = enabled
        self._persist_settings()
        return {"ok": True, "enabled": enabled}

    def _current_model_value(self) -> str:
        return self._current_model_for(self.settings.engine)

    def _current_model_for(self, engine_key: str) -> str:
        if engine_key == "groq":
            return self.settings.groq_model
        if engine_key == "nemotron":
            return self.settings.live_streaming_model
        if engine_key == "native":
            return self.settings.native_model
        return self.settings.whisper_model

    def _analysis_key_for(self, provider: str) -> str:
        if provider == "openrouter":
            return self._openrouter_key
        if provider == "groq":
            return self._groq_key
        if provider == "cerebras":
            return self._cerebras_key
        # Resolved from the active profile at call time, so switching profiles
        # takes effect without a restart.
        return self._active_custom_profile_key()

    def _analysis_model_for(self, provider: str) -> str:
        if provider == "openrouter":
            return self.settings.openrouter_model
        if provider == "groq":
            return self.settings.groq_analysis_model
        if provider == "cerebras":
            return self.settings.cerebras_model
        return self.settings.custom_api_model

    def _analysis_retry_handler(self, provider_label: str):
        """Surface transport backoff sleeps so a rate-limited run is visible."""

        def handler(info: dict) -> None:
            reason = str(info.get("reason") or "")
            key = (
                "status.analysisRateLimited"
                if reason == "rate_limit"
                else "status.analysisRetrying"
            )
            self._put(
                "status",
                msg(
                    key,
                    provider=provider_label,
                    seconds=round(float(info.get("delay") or 0.0), 1),
                    attempt=info.get("attempt"),
                    total=info.get("total"),
                ),
            )

        return handler

    # ---------------------------------------------------------- analysis
    def _clear_analysis(self) -> None:
        self._last_analysis = None
        self._analysis_state = "idle"
        self._analysis_error = ""
        self._analysis_saved = False
        self._put("analysis_done", None)
        self._put("analysis_saved", False)
        self._put("analysis_job", bool(getattr(self, "_analyzing", False)))
        self._put("analysis_state", "idle")
        self._put("analysis_error", "")

    def _clear_questions(self) -> None:
        self._question_state = "idle"
        self._question_error = ""
        self._question_history = []
        self._put("question_reset", None)
        self._put("question_state", "idle")
        self._put("question_error", "")

    def _results_on_previous_text_allowed(self) -> bool:
        """A summary or question may run on the previous text while Improve
        works (owner decision 0.4); caller holds ``_transcribe_state_lock``."""
        return bool(
            getattr(self, "_results_on_old_text", False)
            and getattr(self, "_transcription_kind", "") == "improve"
        )

    def _replace_results_locked(self, stem: str, put) -> bool:
        """The open meeting's text was replaced: drop what was made on the
        previous one.

        Caller holds ``_transcribe_state_lock`` (state -> output order). The
        summary and the question thread go from the workspace and from disk,
        a summary or question still running on that meeting is cancelled,
        and the old content generation is recorded so a late result can
        never be saved into the meeting (spec stage 5, decision 0.3).
        Returns whether anything was there to reset.
        """
        analysis_running = bool(
            getattr(self, "_analyzing", False) and self._analysis_job_stem == stem
        )
        question_running = bool(
            getattr(self, "_asking_question", False) and self._question_job_stem == stem
        )
        had = bool(
            getattr(self, "_last_analysis", None)
            or getattr(self, "_question_history", None)
            or analysis_running
            or question_running
        )
        replaced = self.__dict__.setdefault("_replaced_content", set())
        replaced.add((stem, self._content_gen))
        self._content_gen += 1
        if analysis_running:
            self._analyzing = False
            self._analysis_job_stem = None
            self._analysis_job_gen = getattr(self, "_analysis_job_gen", 0) + 1
            cancel = getattr(self, "_analysis_cancel", None)
            if cancel is not None:
                cancel.set()
        if question_running:
            self._asking_question = False
            self._question_job_active = False
            self._question_job_stem = None
            self._question_thread = None
            self._question_job_gen = getattr(self, "_question_job_gen", 0) + 1
            cancel = getattr(self, "_question_cancel", None)
            if cancel is not None:
                cancel.set()
        self._last_analysis = None
        self._analysis_state = "idle"
        self._analysis_error = ""
        self._analysis_saved = False
        self._question_state = "idle"
        self._question_error = ""
        self._question_history = []
        self._results_on_old_text = False
        from config import OUTPUT_DIR
        from output import delete_saved_analysis, delete_saved_questions

        if (OUTPUT_DIR / f"{stem}.json").is_file():
            try:
                with self._output_guard():
                    delete_saved_analysis(stem, out_dir=OUTPUT_DIR)
                    delete_saved_questions(stem, out_dir=OUTPUT_DIR)
            except OSError as exc:
                log.warning("could not delete the old summary/answers of %s: %s", stem, exc)
        put("analysis_done", None)
        put("analysis_saved", False)
        put("analysis_job", bool(getattr(self, "_analyzing", False)))
        put("analysis_state", "idle")
        put("analysis_error", "")
        put("analysis_phase", {"phase": "idle"})
        put("question_job", bool(getattr(self, "_question_job_active", False)))
        put("question_reset", None)
        put("question_state", "idle")
        put("question_error", "")
        put("results_on_old_text", False)
        return had

    def _content_replaced(self, stem: str, content_gen: int) -> bool:
        """Whether that meeting's text was replaced after a job snapshotted it."""
        return (stem, content_gen) in self.__dict__.get("_replaced_content", set())

    def _begin_analysis(self) -> Optional[tuple[int, int, str, list]]:
        """Atomically claim the analysis slot and snapshot the workspace.

        Returns ``(job_gen, content_gen, stem, segments)`` on success, ``None``
        when another summary/transcription job is running or the transcript
        disappeared. A question may run in parallel: the two jobs own separate
        slots, snapshots, cancel events, and event families (policy
        2026-09-30; provider rate limits are the user's call). ``job_gen``
        is the generation of this analysis slot; a worker whose result returns
        after the slot was freed or reused sees a mismatched gen
        and discards. ``content_gen``+``stem`` let the worker decide whether
        to publish live or persist for its meeting (``_autosave_stale_analysis``).
        """
        with self._transcribe_state_lock:
            if (
                getattr(self, "_transcribing", False)
                and not self._results_on_previous_text_allowed()
            ) or getattr(self, "_analyzing", False):
                return None
            if not self._last_segments or getattr(
                self, "_last_transcript_is_draft", False
            ):
                return None
            self._analyzing = True
            self._analysis_state = "running"
            self._analysis_error = ""
            # Keep the previous result until a replacement succeeds. Cancel
            # and provider failure must not discard an already usable summary.
            self._analysis_job_stem = self._last_stem
            self._analysis_job_gen += 1
            return (
                self._analysis_job_gen,
                self._content_gen,
                self._last_stem,
                copy.deepcopy(self._last_segments),
            )

    def _finish_analysis(
        self, state: str, error: str | dict = "", emit=None
    ) -> None:
        with self._transcribe_state_lock:
            self._analyzing = False
            self._analysis_job_stem = None
            self._analysis_state = state
            self._analysis_error = error
        send = emit or self._put
        # `analysis_job` tracks the job itself, independent of the workspace's
        # `analysis_state` (which load_meeting re-points at the opened
        # meeting): the sidebar chip must not lose a running background
        # summary just because another meeting came on screen.
        send("analysis_job", False)
        send("analysis_error", error)
        send("analysis_state", state)

    def _job_still_current(self, job_gen: int, job_stem: str) -> bool:
        """Whether the workspace still shows the transcript a job belongs to.

        Caller must hold ``_transcribe_state_lock``. Used both to decide where a
        completed job publishes its result and to suppress progress events for a
        meeting the user has already left (so a background summary cannot leak
        its progress bar into another meeting's panel).
        """
        return (
            self._last_stem == job_stem
            and self._content_gen == job_gen
            and self.session is None
            and (
                not self._transcribing
                or bool(getattr(self, "_results_on_old_text", False))
            )
            and not getattr(self, "_last_transcript_is_draft", False)
        )

    def _autosave_stale_analysis(self, result: dict, stem: str) -> None:
        """Persist a completed analysis whose meeting the user has left.

        The result is attached to the original meeting's saved transcript so it
        is not lost when a new recording was started or another meeting was
        opened while the request was in flight. When the transcript was never
        saved there is nothing to attach to and the result is dropped.
        """
        if not stem:
            return
        from config import OUTPUT_DIR
        from output import write_analysis

        with self._output_lock:
            if not (OUTPUT_DIR / f"{stem}.json").is_file():
                log.info("stale analysis for %s dropped (transcript not saved)", stem)
                return
            try:
                write_analysis(result, stem=stem, out_dir=OUTPUT_DIR)
            except Exception:  # noqa: BLE001
                log.exception("could not autosave analysis for %s", stem)
                return
        self._put("status", msg("status.analysisAutosaved", stem=stem))
        self._emit_meeting_history()

    def _persist_fresh_analysis(self, result: dict, stem: str) -> bool:
        """Auto-save a just-completed summary the user is looking at.

        Called on the live-publish path when ``auto_save_analysis`` is on.
        Same on-disk rules as ``_autosave_stale_analysis`` (attach only to a
        saved transcript, one output lock), but the status announces the
        auto-save itself. A failed write keeps the ``ready`` result so the
        manual Save still works — it must never fail the job.
        """
        if not stem:
            return False
        from config import OUTPUT_DIR
        from output import write_analysis

        summary_name = ""
        with self._output_lock:
            if not (OUTPUT_DIR / f"{stem}.json").is_file():
                log.info(
                    "fresh analysis for %s not autosaved (transcript not saved)", stem
                )
                return False
            try:
                paths = write_analysis(result, stem=stem, out_dir=OUTPUT_DIR)
                summary_name = paths["summary"].name
            except Exception:  # noqa: BLE001
                log.exception("could not autosave analysis for %s", stem)
                return False
        self._put("status", msg("status.analysisSaved", name=summary_name))
        self._emit_meeting_history()
        return True

    def _apply_summary_title(self, result: dict, stem: str, *, publish: bool) -> bool:
        """Adopt the summary's generated title when the meeting still has none.

        A manual title — pending or persisted — always wins. A fresh meeting
        keeps the title in the pending buffer until its transcript is saved;
        a saved meeting gets it in ``.meta.json`` straight away. Stale jobs
        only touch the saved meeting they were started for, and only when it
        is still unnamed.
        """
        title = str(result.get("title") or "").strip()
        if not title or not stem:
            return False
        title = title[:max_meeting_title_chars].strip()
        if not title:
            return False
        from config import OUTPUT_DIR
        from output import load_meeting_title, save_meeting_title

        saved_changed = False
        push_context = False
        try:
            with self._transcribe_state_lock:
                if publish and stem == getattr(self, "_last_stem", ""):
                    if getattr(self, "_meeting_title", ""):
                        return False
                    if (OUTPUT_DIR / f"{stem}.json").is_file():
                        if load_meeting_title(stem, out_dir=OUTPUT_DIR):
                            return False
                        save_meeting_title(stem, title, out_dir=OUTPUT_DIR)
                        saved_changed = True
                    else:
                        self._meeting_title = title
                    push_context = True
                else:
                    if not (OUTPUT_DIR / f"{stem}.json").is_file():
                        return False
                    if load_meeting_title(stem, out_dir=OUTPUT_DIR):
                        return False
                    save_meeting_title(stem, title, out_dir=OUTPUT_DIR)
                    saved_changed = True
                    push_context = (
                        getattr(self, "_loaded_stem", None) == stem
                        and self._loaded_meeting_active()
                    )
        except (OSError, ValueError) as exc:
            log.warning("summary title was not applied to %s: %s", stem, exc)
            return False
        if push_context:
            payload = self._loaded_meeting_context_payload()
            payload["meeting_title"] = title
            self._put("meeting_context", payload)
        if saved_changed:
            self._emit_meeting_history()
        return True

    def _analysis_provider_refusal(self, provider: str) -> Optional[dict]:
        """The refusal for a provider that lacks its key or model, else ``None``."""
        if provider == "openrouter" and not self._openrouter_key:
            return {"ok": False, "error": msg("error.noOpenrouterKey")}
        if provider == "groq" and not self._groq_key:
            return {"ok": False, "error": msg("error.noGroqAnalysisKey")}
        if provider == "cerebras" and not self._cerebras_key:
            return {"ok": False, "error": msg("error.noCerebrasKey")}
        if provider == "custom" and (
            not self.settings.custom_api_base_url
            or not self.settings.custom_api_model
        ):
            return {"ok": False, "error": msg("error.customApiNotConfigured")}
        return None

    # ---------------------------------------------------------- title only
    def _meeting_title_of(self, stem: str) -> str:
        """The title that meeting has now; caller holds ``_transcribe_state_lock``.

        The open meeting's unsaved title waits in the pending buffer, a saved
        one is in its meta file.
        """
        from config import OUTPUT_DIR
        from output import load_meeting_title

        if stem == self._last_stem and self.session is None and self._meeting_title:
            return self._meeting_title
        if stem and (OUTPUT_DIR / f"{stem}.json").is_file():
            return load_meeting_title(stem, out_dir=OUTPUT_DIR)
        return ""

    def _apply_requested_title(self, title: str, stem: str, title_before: str) -> bool:
        """Put an explicitly requested title on the meeting it was made for.

        Unlike ``_apply_summary_title`` it replaces an existing title, but only
        the one the meeting had when the request started: a title changed in the
        meantime wins. A meeting the user has left is updated only when saved.
        """
        from config import OUTPUT_DIR
        from output import save_meeting_title

        with self._transcribe_state_lock:
            on_screen = stem == self._last_stem and self.session is None
            saved = bool(stem) and (OUTPUT_DIR / f"{stem}.json").is_file()
            if not (saved or on_screen) or self._meeting_title_of(stem) != title_before:
                return False
            if saved:
                save_meeting_title(stem, title, out_dir=OUTPUT_DIR)
                if on_screen:
                    self._meeting_title = ""
            else:
                self._meeting_title = title
        if on_screen:
            payload = self._loaded_meeting_context_payload()
            payload["meeting_title"] = title
            self._put("meeting_context", payload)
        if saved:
            self._emit_meeting_history()
        return True

    def _analysis_transport(self, provider: str):
        """The provider's single-request transport and its model validator."""
        if provider == "groq":
            from analysis import groq as module
        elif provider == "cerebras":
            from analysis import cerebras as module
        elif provider == "custom":
            from analysis import custom_api as module
        else:
            from analysis import openrouter as module
        request_json = module._request_json
        if provider == "custom":
            request_json = functools.partial(
                request_json, base_url=self.settings.custom_api_base_url
            )
        return request_json, module._selected_model

    def generate_meeting_title(self) -> dict:
        """Name the open meeting without summarizing it.

        One small request to the analysis provider, answered synchronously.
        Returns ``{ok, applied, meeting_title}``; ``applied`` is false when the
        title or the meeting changed while the request ran.
        """
        # A running summary refuses too: it names the meeting itself.
        refusal = self._admission_refusal(Action.ANALYZE_TRANSCRIPT)
        if refusal is not None:
            return refusal
        if not self._last_segments:
            return {"ok": False, "error": msg("error.noTranscript")}
        if getattr(self, "_last_transcript_is_draft", False):
            return {"ok": False, "error": msg("error.draftNotFinal")}
        provider = self.settings.analysis_provider
        refusal = self._analysis_provider_refusal(provider)
        if refusal is not None:
            return refusal
        with self._transcribe_state_lock:
            if self.__dict__.get("_titling"):
                return {"ok": False, "error": msg("error.waitCurrentOp")}
            self._titling = True
        try:
            from analysis.core import generate_title

            with self._transcribe_state_lock:
                stem = self._last_stem
                segments = copy.deepcopy(self._last_segments)
                title_before = self._meeting_title_of(stem)
            model = self._analysis_model_for(provider)
            request_json, model_validator = self._analysis_transport(provider)
            title = generate_title(
                segments,
                self._analysis_key_for(provider),
                model,
                provider=provider,
                request_json=request_json,
                model_validator=model_validator,
                allow_data_collection=self.settings.openrouter_allow_data_collection,
                structured_output=(
                    provider != "openrouter"
                    or self._openrouter_supports_structured_output(model)
                ),
                output_language=self._analysis_output_language(segments),
            )[:max_meeting_title_chars].strip()
            applied = self._apply_requested_title(title, stem, title_before)
        except Exception as exc:  # noqa: BLE001
            log.exception("title generation failed: provider=%s", provider)
            return {"ok": False, "error": _exception_msg(exc)}
        finally:
            self._titling = False
        return {"ok": True, "applied": applied, "meeting_title": title}

    def analyze_transcript(self, focus=None) -> dict:
        """Generate the meeting summary for the current transcript.

        ``focus`` (optional) is the user's per-meeting summary customization:
        ``{sections, emphasis, instructions}``. It is normalized here and
        passed to the provider; see analysis.core.analyze_transcript.
        """
        # Capture refuses first; a pass or a running summary is refused by the
        # atomic ``_begin_analysis`` admission after the transcript checks.
        decision = self._admit(Action.ANALYZE_TRANSCRIPT)
        if not decision.ok and decision.resource == "capture":
            return {"ok": False, "error": msg(decision.reason)}
        if not self._last_segments:
            return {"ok": False, "error": msg("error.noTranscript")}
        if getattr(self, "_last_transcript_is_draft", False):
            return {"ok": False, "error": msg("error.draftNotFinal")}
        provider = self.settings.analysis_provider
        refusal = self._analysis_provider_refusal(provider)
        if refusal is not None:
            return refusal
        from analysis.core import normalize_focus

        focus = normalize_focus(focus)
        snapshot = self._begin_analysis()
        if snapshot is None:
            return {"ok": False, "error": msg("error.waitCurrentOp")}
        job_gen, content_gen, job_stem, segments = snapshot
        key = self._analysis_key_for(provider)
        model = self._analysis_model_for(provider)
        custom_base_url = self.settings.custom_api_base_url
        # Which Custom API profile serves this run, captured at admission like
        # the base URL above: the footer must name the profile that actually
        # ran, not whichever one is active by the time the result lands.
        profile_name = self._custom_profile_name()

        # Fresh cancel token per job so a stale set() from a previous run cannot
        # immediately abort this one (mirrors _local_setup_cancel / _download_cancel).
        self._analysis_cancel = threading.Event()
        cancel = self._analysis_cancel

        def worker():
            try:
                def progress(done, total):
                    if cancel.is_set():
                        raise _root()._AnalysisCancelled()
                    with self._transcribe_state_lock:
                        if self._job_still_current(content_gen, job_stem):
                            self._put("analysis_progress", (done, total))

                # Live summary-phase state for the `analysis_phase` event. The
                # transports invoke this callback synchronously on their caller
                # — this very worker thread — so the mutable closure state
                # below needs no lock.
                phase_state = {
                    "reasoning": "",
                    "written": 0,
                    # Characters accepted by completed passes (parts, merge);
                    # the live attempt adds on top so the UI counter is
                    # cumulative across the run.
                    "written_base": 0,
                    # A send/merge boundary was seen since the last reset: the
                    # next reset starts a NEW attempt (carry the counter), not
                    # a retry of the current one (discard it).
                    "boundary": False,
                    "last_emit": 0.0,
                    "part": 1,
                    "parts": 1,
                }

                def on_event(event):
                    # Must never raise into the transport: a callback
                    # exception is fatal there by design, and the UI must
                    # not be able to kill a paid generation.
                    try:
                        if cancel.is_set() or not isinstance(event, dict):
                            return
                        kind = event.get("type")
                        if kind == "reset":
                            if phase_state["boundary"]:
                                # New pass after completed ones: carry the
                                # counter into the base; the new attempt's
                                # characters add on top.
                                phase_state["written_base"] += phase_state[
                                    "written"
                                ]
                                phase_state["boundary"] = False
                            # A retry within the same pass keeps the base and
                            # restarts the attempt: its discarded partial
                            # characters never reach the result.
                            phase_state["reasoning"] = ""
                            phase_state["written"] = 0
                            return
                        if kind == "reasoning":
                            window = (
                                phase_state["reasoning"]
                                + str(event.get("text") or "")
                            )[-analysis_reasoning_window_chars:]
                            phase_state["reasoning"] = window
                            now = _root().time.monotonic()
                            if now - phase_state["last_emit"] < (
                                analysis_phase_emit_interval
                            ):
                                return
                            phase_state["last_emit"] = now
                            payload = {
                                "type": "reasoning",
                                "text": window,
                                "part": phase_state["part"],
                                "parts": phase_state["parts"],
                            }
                        elif kind == "content":
                            phase_state["written"] += len(
                                str(event.get("text") or "")
                            )
                            now = _root().time.monotonic()
                            if now - phase_state["last_emit"] < (
                                analysis_phase_emit_interval
                            ):
                                return
                            phase_state["last_emit"] = now
                            payload = {
                                "type": "content",
                                "written": phase_state["written_base"]
                                + phase_state["written"],
                                "part": phase_state["part"],
                                "parts": phase_state["parts"],
                            }
                        elif kind is not None:
                            # Unknown delta kinds are ignored silently
                            # (forward compatibility with newer runtimes).
                            return
                        else:
                            # Coarse core phases (`{"phase": "send"|"merge",
                            # ...}`) pass through immediately, unthrottled.
                            if event.get("phase") == "send":
                                phase_state["part"] = int(
                                    event.get("part") or 1
                                )
                                phase_state["parts"] = int(
                                    event.get("parts") or 1
                                )
                            if event.get("phase") in ("send", "merge"):
                                phase_state["boundary"] = True
                            payload = event
                        # Same gate as progress(): a summary for a meeting the
                        # user already left must not leak its live phases into
                        # another meeting's panel.
                        with self._transcribe_state_lock:
                            if self._job_still_current(content_gen, job_stem):
                                self._put("analysis_phase", payload)
                    except Exception:  # noqa: BLE001
                        log.exception("analysis_phase event handling failed")

                if provider == "custom":
                    from analysis.custom_api import analyze_transcript as run_analysis

                    result = run_analysis(
                        segments,
                        key,
                        base_url=custom_base_url,
                        model=model,
                        progress=progress,
                        cancel=cancel,
                        output_language=self._analysis_output_language(segments),
                        focus=focus,
                        disable_reasoning=not self.settings.analysis_reasoning,
                        on_event=on_event,
                    )
                elif provider == "groq":
                    from analysis.groq import analyze_transcript as run_analysis

                    result = run_analysis(
                        segments,
                        key,
                        model=model,
                        progress=progress,
                        cancel=cancel,
                        output_language=self._analysis_output_language(segments),
                        focus=focus,
                        disable_reasoning=not self.settings.analysis_reasoning,
                        max_chunk_chars=self._resolve_chunk_cap(provider, model),
                        on_event=on_event,
                    )
                elif provider == "cerebras":
                    from analysis.cerebras import analyze_transcript as run_analysis

                    result = run_analysis(
                        segments,
                        key,
                        model=model,
                        progress=progress,
                        cancel=cancel,
                        output_language=self._analysis_output_language(segments),
                        focus=focus,
                        disable_reasoning=not self.settings.analysis_reasoning,
                        max_chunk_chars=self._resolve_chunk_cap(provider, model),
                        reasoning_effort=self.settings.cerebras_reasoning_effort,
                        on_event=on_event,
                        on_retry=self._analysis_retry_handler("Cerebras"),
                    )
                else:
                    from analysis import analyze_transcript as run_analysis

                    result = run_analysis(
                        segments,
                        key,
                        model=model,
                        progress=progress,
                        allow_data_collection=(
                            self.settings.openrouter_allow_data_collection
                        ),
                        structured_output=(
                            self._openrouter_supports_structured_output(model)
                        ),
                        cancel=cancel,
                        output_language=self._analysis_output_language(segments),
                        focus=focus,
                        disable_reasoning=not self.settings.analysis_reasoning,
                        max_chunk_chars=self._resolve_chunk_cap(provider, model),
                        on_event=on_event,
                    )
                # Decorate with a human-friendly model name so the UI can show
                # "Cohere: North Mini Code (free)" instead of the raw id. The
                # catalogue is consulted without any network call (see helper).
                result["model_name"] = self._resolve_analysis_model_name(
                    provider,
                    str(result.get("model") or model)
                )
                if provider == "custom" and profile_name:
                    result["profile_name"] = profile_name
                # Honest usage line: what the run actually spent (missing
                # fields stay None — the provider simply did not report them).
                usage = result.get("usage") or {}
                log.info(
                    "analysis usage: provider=%s model=%s parts=%s requests=%s "
                    "prompt_tokens=%s completion_tokens=%s cost_usd=%s",
                    provider,
                    result.get("model") or model,
                    result.get("parts"),
                    usage.get("requests"),
                    usage.get("prompt_tokens"),
                    usage.get("completion_tokens"),
                    usage.get("cost_usd"),
                )
                with self._transcribe_state_lock:
                    # Still the slot's active worker? A cancel or a newer job
                    # bumps _analysis_job_gen past ours; if so, the slot is
                    # already idle/reused and we must not touch it (no publish,
                    # no autosave, no _finish_analysis).
                    active = (
                        self._analysis_job_gen == job_gen
                        and getattr(self, "_analyzing", False)
                    )
                    if not active:
                        return
                    # The final phase step only when the user still watches
                    # this meeting — never after a cancel's idle reset.
                    if self._job_still_current(content_gen, job_stem):
                        self._put("analysis_phase", {"phase": "finalize"})
                    # On shutdown the UI is going away, so persist to disk even
                    # when the user is still on this meeting (publishing would
                    # be lost with the window).
                    publish = (
                        not getattr(self, "_closing", False)
                        and self._job_still_current(content_gen, job_stem)
                    )
                    if not publish:
                        # Release the admission slot atomically with the
                        # decision. A concurrent ``load_meeting`` then either
                        # still sees ``_analyzing`` (and, having restored this
                        # stem, makes the check above publish) or already sees
                        # it released — never a stuck "running" workspace.
                        self._analyzing = False
                        self._analysis_job_stem = None
                        # The job leaves the live workspace without going
                        # through _finish_analysis; retire the chip signal.
                        self._put("analysis_job", False)
                # If the user cancelled while the last in-flight request was
                # finishing, drop the result rather than surprising them with a
                # freshly published summary (or a silent autosave) after they
                # pressed Cancel. This check precedes the close/stale autosave
                # branch so an explicit cancel never persists the result.
                if cancel.is_set():
                    self._finish_analysis("idle")
                    self._put("analysis_phase", {"phase": "idle"})
                    self._put("status", msg("status.analysisCancelled"))
                    return
                if not publish:
                    if self._content_replaced(job_stem, content_gen):
                        # Improve replaced the text it summarized (decision 0.3).
                        log.info("summary of the previous text of %s dropped", job_stem)
                        return
                    # The user left this transcript (new recording, another
                    # meeting, a fresh transcription/remap) or the app is
                    # closing. Persist for the original meeting instead of the
                    # current workspace. Merely browsing away and back keeps
                    # stem+content unchanged, so the result still publishes live.
                    self._apply_summary_title(result, job_stem, publish=False)
                    self._autosave_stale_analysis(result, job_stem)
                    return
                self._apply_summary_title(result, job_stem, publish=True)
                self._last_analysis = result
                self._put("analysis_done", result)
                # The auto-save status replaces "Резюме готово" — the summary
                # is already on disk. A skipped or failed write (setting off,
                # unsaved transcript, I/O error) falls back to the ordinary
                # ready status and the manual Save. The explicit saved event
                # (not a status-key guess) is what the frontend's disabled
                # Save button reads.
                autosaved = self.settings.auto_save_analysis and (
                    self._persist_fresh_analysis(result, job_stem)
                )
                self._analysis_saved = bool(autosaved)
                self._put("analysis_saved", self._analysis_saved)
                if not autosaved:
                    self._put("status", msg("status.analysisReady"))
                self._finish_analysis("ready")
            except _root()._AnalysisCancelled:
                # Explicit user cancel observed at a checkpoint: the cancel
                # handler may have already released the slot and bumped the gen
                # (cancel_analysis runs from the UI thread). If we are still the
                # active worker, finish as idle; otherwise the slot is already
                # handled and we just drop the result.
                log.info("analysis worker stopped after cancel: provider=%s", provider)
                with self._transcribe_state_lock:
                    if self._analysis_job_gen != job_gen or not getattr(
                        self, "_analyzing", False
                    ):
                        return
                self._finish_analysis("idle")
                self._put("analysis_phase", {"phase": "idle"})
                self._put("status", msg("status.analysisCancelled"))
            except Exception as exc:  # noqa: BLE001
                log.exception("meeting analysis failed")
                with self._transcribe_state_lock:
                    # Not the active worker anymore (cancel / newer job)? Drop
                    # silently — the slot is already idle/reused.
                    if self._analysis_job_gen != job_gen or not getattr(
                        self, "_analyzing", False
                    ):
                        return
                    publish = (
                        not getattr(self, "_closing", False)
                        and self._job_still_current(content_gen, job_stem)
                    )
                    if not publish:
                        self._analyzing = False
                        self._analysis_job_stem = None
                        # Same as the success path: the job leaves the live
                        # workspace without _finish_analysis.
                        self._put("analysis_job", False)
                if not publish:
                    return
                self._put("status", msg("status.analysisError"))
                self._put("analysis_phase", {"phase": "idle"})
                self._finish_analysis("error", _exception_msg(exc))

        self._put("analysis_job", True)
        self._put("analysis_error", "")
        self._put("analysis_progress", (0, 0))
        self._put("analysis_phase", {"phase": "idle"})
        self._put("analysis_state", "running")
        self._put("status", msg("status.analyzing"))
        thread = threading.Thread(target=worker, name="analysis", daemon=True)
        self._analysis_thread = thread
        thread.start()
        return {"ok": True}

    def save_analysis(self) -> dict:
        if (not self._admit(Action.SAVE_ANALYSIS).ok):
            return {"ok": False, "error": msg("error.waitCurrentOp")}
        if not self._last_analysis:
            return {"ok": False, "error": msg("error.noAnalysis")}
        if not getattr(self, "_last_stem", ""):
            # Same BUG-002 rule as save_outputs: never persist results under
            # a made-up stem.
            return {"ok": False, "error": msg("error.noDataToSave")}
        try:
            from output import write_analysis

            with self._output_guard():
                paths = write_analysis(
                    self._last_analysis,
                    stem=self._last_stem,
                )
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": msg("error.unexpected", message=str(exc))}
        self._analysis_saved = True
        self._put("analysis_saved", True)
        self._put("status", msg("status.savedFile", name=paths["summary"].name))
        self._emit_meeting_history()
        return {"ok": True, "paths": {k: str(v) for k, v in paths.items()}}

    def _begin_question(self) -> Optional[tuple[int, int, str, list, list]]:
        """Atomically claim the question slot and snapshot the workspace.

        Returns ``(job_gen, content_gen, stem, segments, history)`` on success,
        ``None`` when another question/transcription job is running or the
        transcript disappeared. A running summary does not block it; the two
        jobs run in parallel by policy (2026-09-30). ``job_gen`` is the
        generation of this question slot; a worker whose
        result returns after the slot was freed or reused sees a mismatched gen
        and discards. If the user browsed away and back to the same meeting
        the answer is published live; if another meeting or a recording owns
        the workspace it is appended to its own meeting's saved chat
        (``_save_background_question_locked``).
        """
        with self._transcribe_state_lock:
            if (
                getattr(self, "_transcribing", False)
                and not self._results_on_previous_text_allowed()
            ) or getattr(self, "_asking_question", False):
                return None
            if not self._last_segments or getattr(
                self, "_last_transcript_is_draft", False
            ):
                return None
            self._asking_question = True
            self._question_job_active = True
            self._question_state = "running"
            self._question_error = ""
            self._question_job_stem = self._last_stem
            self._question_job_gen += 1
            return (
                self._question_job_gen,
                self._content_gen,
                self._last_stem,
                copy.deepcopy(self._last_segments),
                copy.deepcopy(self._question_history[-6:]),
            )

    def _finish_question(self, state: str, error: str | dict = "") -> None:
        with self._transcribe_state_lock:
            self._finish_question_locked(state, error)

    def _finish_question_locked(self, state: str, error: str | dict = "") -> None:
        """Retire the slot and publish its state while holding the state lock."""
        self._asking_question = False
        self._question_job_active = False
        self._question_job_stem = None
        self._question_thread = None
        self._question_state = state
        self._question_error = error
        self._put("question_job", False)
        self._put("question_error", error)
        self._put("question_state", state)

    def _save_background_question_locked(self, entry: dict, stem: str) -> bool:
        """Append a finished answer to a meeting the workspace no longer shows.

        Caller holds ``_transcribe_state_lock`` (state -> output, like
        ``load_meeting``), and ``stem`` is not the current workspace, so no
        in-memory chat can later overwrite this write. An unsaved transcript
        has nothing to attach to; a failed write is logged, never raised.
        """
        from config import OUTPUT_DIR
        from output import load_qa_history, write_qa_history

        with self._output_guard():
            if not (OUTPUT_DIR / f"{stem}.json").is_file():
                log.info("background question for %s dropped (transcript not saved)", stem)
                return False
            try:
                history = load_qa_history(stem, out_dir=OUTPUT_DIR)
                write_qa_history((history + [entry])[-50:], stem, out_dir=OUTPUT_DIR)
            except Exception:  # noqa: BLE001
                log.exception("could not save background question for %s", stem)
                return False
        return True

    def _retire_background_question_locked(self) -> None:
        """Free a question slot whose meeting left the workspace (no publish)."""
        self._asking_question = False
        self._question_job_active = False
        self._question_job_stem = None
        self._question_thread = None
        self._put("question_job", False)

    def _adopt_live_questions(self) -> None:
        """Move questions asked during the just-ended recording into the workspace.

        Called from ``_start_transcription`` after ``_begin_transcription`` has
        reset the workspace history. Entries keep their ``draft: True`` mark so
        the UI can label them as answered against the live draft. A copy is also
        emitted as ``question_restore`` so the Questions tab shows the thread
        even before the final transcript finishes.
        """
        live_questions = list(getattr(self, "_live_question_history", []))
        if not live_questions:
            return
        with self._transcribe_state_lock:
            self._question_history = list(live_questions)
            self._put("question_restore", list(live_questions))
        self._live_question_history = []

    def _answer_delta_sink(
        self, event: str, still_current: Callable[[], bool]
    ) -> Callable[[str, bool], None]:
        """Throttled ``on_answer`` sink that publishes ``{text}`` as ``event``.

        At most one update per ``_QUESTION_DELTA_MIN_INTERVAL``; a restart
        (``""``) and the completed answer field are always sent, so the card
        never sits on a stale prefix while the model writes the evidence.
        ``still_current`` runs under ``_transcribe_state_lock`` (the same
        gate as the job's progress events): a cancelled, superseded or
        backgrounded job publishes nothing. ``question_done`` stays the
        source of truth; a dropped delta only delays the preview.
        """
        state = {"at": 0.0, "sent": ""}

        def on_answer(text: str, complete: bool) -> None:
            text = str(text or "")
            if text == state["sent"]:
                return
            now = time.monotonic()
            if (
                text
                and not complete
                and now - state["at"] < _QUESTION_DELTA_MIN_INTERVAL
            ):
                return
            with self._transcribe_state_lock:
                if not still_current():
                    return
                state["at"] = now
                state["sent"] = text
                self._put(event, {"text": text})

        return on_answer

    def ask_transcript(self, question: str) -> dict:
        # Same split as analyze_transcript: ``_begin_question`` admits the rest.
        decision = self._admit(Action.ASK_TRANSCRIPT)
        if not decision.ok and decision.resource == "capture":
            return {"ok": False, "error": msg(decision.reason)}
        if not self._last_segments:
            return {"ok": False, "error": msg("error.noTranscriptForQuestion")}
        if getattr(self, "_last_transcript_is_draft", False):
            return {"ok": False, "error": msg("error.draftNotFinal")}
        provider = self.settings.analysis_provider
        refusal = self._analysis_provider_refusal(provider)
        if refusal is not None:
            return refusal
        clean_question = str(question or "").strip()
        if not clean_question:
            return {"ok": False, "error": msg("error.emptyQuestion")}
        if len(clean_question) > 2_000:
            return {"ok": False, "error": msg("error.questionTooLong")}
        snapshot = self._begin_question()
        if snapshot is None:
            return {"ok": False, "error": msg("error.waitCurrentOp")}
        job_gen, content_gen, job_stem, segments, history = snapshot
        # Admitted == asked: the question joins the ring even if the provider
        # later fails or the user cancels. Through the root module so tests
        # can patch the seam; the ring sidecar is the single writer.
        recent_questions = _root().record_recent_question(clean_question)
        key = self._analysis_key_for(provider)
        model = self._analysis_model_for(provider)
        custom_base_url = self.settings.custom_api_base_url

        # Fresh cancel token per job (see analyze_transcript for rationale).
        self._question_cancel = threading.Event()
        cancel = self._question_cancel

        def worker():
            try:
                def progress(done, total):
                    if cancel.is_set():
                        raise _root()._AnalysisCancelled()
                    with self._transcribe_state_lock:
                        if self._job_still_current(content_gen, job_stem):
                            self._put("question_progress", (done, total))

                on_answer = self._answer_delta_sink(
                    "question_delta",
                    lambda: (
                        not cancel.is_set()
                        and self._question_job_gen == job_gen
                        and getattr(self, "_asking_question", False)
                        and self._job_still_current(content_gen, job_stem)
                    ),
                )
                if provider == "custom":
                    from analysis.custom_api import answer_question

                    answer = answer_question(
                        segments,
                        key,
                        clean_question,
                        base_url=custom_base_url,
                        model=model,
                        history=history,
                        progress=progress,
                        cancel=cancel,
                        on_answer=on_answer,
                    )
                elif provider == "groq":
                    from analysis.groq import answer_question

                    answer = answer_question(
                        segments,
                        key,
                        clean_question,
                        model=model,
                        history=history,
                        progress=progress,
                        cancel=cancel,
                        max_chunk_chars=self._resolve_chunk_cap(provider, model),
                        on_answer=on_answer,
                    )
                elif provider == "cerebras":
                    from analysis.cerebras import answer_question

                    answer = answer_question(
                        segments,
                        key,
                        clean_question,
                        model=model,
                        history=history,
                        progress=progress,
                        cancel=cancel,
                        max_chunk_chars=self._resolve_chunk_cap(provider, model),
                        reasoning_effort=self.settings.cerebras_reasoning_effort,
                        on_retry=self._analysis_retry_handler("Cerebras"),
                        on_answer=on_answer,
                    )
                else:
                    from analysis import answer_question

                    answer = answer_question(
                        segments,
                        key,
                        clean_question,
                        model=model,
                        history=history,
                        progress=progress,
                        allow_data_collection=(
                            self.settings.openrouter_allow_data_collection
                        ),
                        structured_output=(
                            self._openrouter_supports_structured_output(model)
                        ),
                        cancel=cancel,
                        max_chunk_chars=self._resolve_chunk_cap(provider, model),
                        on_answer=on_answer,
                    )
                answer["model_name"] = self._resolve_analysis_model_name(
                    provider,
                    str(answer.get("model") or model)
                )
                entry = {"question": clean_question, "answer": answer}
                with self._transcribe_state_lock:
                    # Still the slot's active worker? A cancel or a newer job
                    # bumps _question_job_gen past ours; if so, the slot is
                    # already idle/reused and we must not touch it.
                    active = (
                        self._question_job_gen == job_gen
                        and getattr(self, "_asking_question", False)
                    )
                    if not active:
                        return
                    publish = (
                        not getattr(self, "_closing", False)
                        and self._job_still_current(content_gen, job_stem)
                    )
                    if not publish:
                        self._retire_background_question_locked()
                        # Another meeting (or a recording) owns the workspace:
                        # attach the answer to its own meeting's chat, like a
                        # stale summary, so the background chip's promise
                        # holds. Same state -> output lock order as
                        # load_meeting, so reopening reads it.
                        if (
                            not getattr(self, "_closing", False)
                            and job_stem
                            and self._last_stem != job_stem
                            and not self._content_replaced(job_stem, content_gen)
                            and self._save_background_question_locked(entry, job_stem)
                        ):
                            self._put("status", msg("status.questionReady"))
                            self._emit_meeting_history()
                        return
                    # Keep cancellation, persistence and publication in one
                    # state-lock transaction. A concurrent load/cancel cannot
                    # replace the chat or retire this slot halfway through.
                    if cancel.is_set():
                        self._finish_question_locked("idle")
                        self._put("status", msg("status.questionCancelled"))
                        return
                    completed_history = (self._question_history + [entry])[-50:]
                    save_failed = False
                    saved = False
                    from config import OUTPUT_DIR
                    from output import write_qa_history

                    with self._output_guard():
                        # An unsaved transcript still uses the explicit Save
                        # flow. Never create an orphan chat for a missing file.
                        if job_stem and (OUTPUT_DIR / f"{job_stem}.json").is_file():
                            try:
                                write_qa_history(
                                    completed_history, job_stem, out_dir=OUTPUT_DIR
                                )
                                saved = True
                            except Exception:  # noqa: BLE001
                                log.exception("could not save Q&A for %s", job_stem)
                                save_failed = True
                    self._question_history = completed_history
                    self._put("question_done", entry)
                    self._put("status", msg("status.questionReady"))
                    self._finish_question_locked("ready")
                    if save_failed:
                        self._put("warn", msg("warn.questionSaveFailed"))
                if saved:
                    self._emit_meeting_history()
            except _root()._AnalysisCancelled:
                # Explicit user cancel observed at a checkpoint: the cancel
                # handler may have already released the slot and bumped the gen
                # (cancel_question runs from the UI thread). If we are still the
                # active worker, finish as idle; otherwise drop silently.
                log.info("question worker stopped after cancel: provider=%s", provider)
                with self._transcribe_state_lock:
                    if self._question_job_gen != job_gen or not getattr(
                        self, "_asking_question", False
                    ):
                        return
                self._finish_question("idle")
                self._put("status", msg("status.questionCancelled"))
            except Exception as exc:  # noqa: BLE001
                log.exception("transcript question failed")
                with self._transcribe_state_lock:
                    if self._question_job_gen != job_gen or not getattr(
                        self, "_asking_question", False
                    ):
                        return
                    publish = (
                        not getattr(self, "_closing", False)
                        and self._job_still_current(content_gen, job_stem)
                    )
                    if not publish:
                        self._retire_background_question_locked()
                if not publish:
                    return
                self._put("status", msg("status.questionError"))
                self._finish_question("error", _exception_msg(exc))

        self._put("question_job", True)
        self._put("question_error", "")
        self._put("question_progress", (0, 0))
        self._put("question_delta", {"text": ""})
        self._put("question_state", "running")
        self._put("status", msg("status.searchingAnswer"))
        thread = threading.Thread(target=worker, name="question", daemon=True)
        self._question_thread = thread
        thread.start()
        return {"ok": True, "recent_questions": recent_questions}

    def ask_live_question(self, question: str) -> dict:
        """Ask the configured provider a question about the live draft.

        The answer is grounded in a snapshot of ``_live_segments`` taken at
        ask time and published to the live drawer. The request shares the
        single question slot with the workspace Q&A (``_asking_question``).
        When the recording ends the answer is dropped: entries already
        answered before Stop survive via ``_adopt_live_questions``.
        """
        if self.session is None or not getattr(self, "_live_attempted", False):
            return {"ok": False, "error": msg("error.liveNotRecording")}
        provider = self.settings.analysis_provider
        refusal = self._analysis_provider_refusal(provider)
        if refusal is not None:
            return refusal
        clean_question = str(question or "").strip()
        if not clean_question:
            return {"ok": False, "error": msg("error.emptyQuestion")}
        if len(clean_question) > 2_000:
            return {"ok": False, "error": msg("error.questionTooLong")}
        with self._live_segments_lock:
            segments = copy.deepcopy(list(self._live_segments))
        if not segments:
            return {"ok": False, "error": msg("error.noTranscriptForQuestion")}
        with self._transcribe_state_lock:
            if (
                getattr(self, "_asking_question", False)
                or self._live_question_state == "running"
            ):
                return {"ok": False, "error": msg("error.waitCurrentOp")}
            self._asking_question = True
            self._live_question_state = "running"
            self._live_question_error = ""
            live_gen = self._live_gen
            history = copy.deepcopy(self._live_question_history[-6:])
        # Same ring as the workspace Q&A: a live question the user asked is
        # still a question the user asked, whatever surface produced it.
        recent_questions = _root().record_recent_question(clean_question)
        key = self._analysis_key_for(provider)
        model = self._analysis_model_for(provider)
        custom_base_url = self.settings.custom_api_base_url

        self._live_question_cancel = threading.Event()
        cancel = self._live_question_cancel

        def worker():
            try:
                def progress(done, total):
                    if cancel.is_set():
                        raise _root()._AnalysisCancelled()
                    with self._transcribe_state_lock:
                        if self.session is not None and self._live_gen == live_gen:
                            self._put("live_question_progress", (done, total))

                on_answer = self._answer_delta_sink(
                    "live_question_delta",
                    lambda: (
                        not cancel.is_set()
                        and self.session is not None
                        and self._live_gen == live_gen
                        and self._live_question_state == "running"
                    ),
                )
                if provider == "custom":
                    from analysis.custom_api import answer_question

                    answer = answer_question(
                        segments, key, clean_question,
                        base_url=custom_base_url, model=model, history=history,
                        progress=progress, cancel=cancel, on_answer=on_answer,
                    )
                elif provider == "groq":
                    from analysis.groq import answer_question

                    answer = answer_question(
                        segments, key, clean_question, model=model,
                        history=history, progress=progress, cancel=cancel,
                        max_chunk_chars=self._resolve_chunk_cap(provider, model),
                        on_answer=on_answer,
                    )
                elif provider == "cerebras":
                    from analysis.cerebras import answer_question

                    answer = answer_question(
                        segments, key, clean_question, model=model,
                        history=history, progress=progress, cancel=cancel,
                        max_chunk_chars=self._resolve_chunk_cap(provider, model),
                        reasoning_effort=self.settings.cerebras_reasoning_effort,
                        on_retry=self._analysis_retry_handler("Cerebras"),
                        on_answer=on_answer,
                    )
                else:
                    from analysis import answer_question

                    answer = answer_question(
                        segments, key, clean_question, model=model,
                        history=history, progress=progress,
                        allow_data_collection=(
                            self.settings.openrouter_allow_data_collection
                        ),
                        structured_output=(
                            self._openrouter_supports_structured_output(model)
                        ),
                        cancel=cancel,
                        max_chunk_chars=self._resolve_chunk_cap(provider, model),
                        on_answer=on_answer,
                    )
                answer["model_name"] = self._resolve_analysis_model_name(
                    provider, str(answer.get("model") or model)
                )
                entry = {"question": clean_question, "answer": answer, "draft": True}
                with self._transcribe_state_lock:
                    if self.session is None or self._live_gen != live_gen:
                        # The recording ended (or a new one started) while the
                        # request was in flight: drop the answer but free the slot.
                        self._asking_question = False
                        self._live_question_state = "idle"
                        return
                    if cancel.is_set():
                        self._asking_question = False
                        self._live_question_state = "idle"
                        return
                    self._live_question_history.append(entry)
                    self._live_question_history = self._live_question_history[-50:]
                    self._put("live_question_done", entry)
                    self._asking_question = False
                    self._live_question_state = "ready"
            except _root()._AnalysisCancelled:
                log.info("live question worker stopped after cancel: provider=%s", provider)
                with self._transcribe_state_lock:
                    self._asking_question = False
                    self._live_question_state = "idle"
            except Exception as exc:  # noqa: BLE001
                log.exception("live transcript question failed")
                with self._transcribe_state_lock:
                    self._asking_question = False
                    self._live_question_state = "error"
                    self._live_question_error = _exception_msg(exc)
                    self._put("live_question_state", "error")
                    self._put("live_question_error", self._live_question_error)
            finally:
                with self._transcribe_state_lock:
                    self._live_question_thread = None

        self._put("live_question_error", "")
        self._put("live_question_progress", (0, 0))
        self._put("live_question_delta", {"text": ""})
        self._put("live_question_state", "running")
        thread = threading.Thread(target=worker, name="live-question", daemon=True)
        self._live_question_thread = thread
        thread.start()
        return {"ok": True, "recent_questions": recent_questions}

    def cancel_live_question(self) -> dict:
        """Cancel an in-flight live-draft question; the drawer resets at once."""
        with self._transcribe_state_lock:
            active = self._live_question_state == "running"
            if active:
                self._asking_question = False
                self._live_question_state = "idle"
                self._live_question_error = ""
                self._live_question_thread = None
            self._live_question_cancel.set()
        if active:
            self._put("live_question_delta", {"text": ""})
            self._put("live_question_state", "idle")
            self._put("live_question_reset", None)
        return {"ok": True}

    def cancel_transcription(self) -> dict:
        """Stop the active transcription and restore the prior workspace.

        The inference call itself may be inside a model/runtime operation or a
        cloud request that cannot be interrupted safely. The generation bump
        makes its eventual result stale immediately; the per-operation event
        lets cooperative pipeline checkpoints leave early. The previous
        transcript is restored synchronously, so pressing Stop never leaves a
        saved meeting replaced by a partial re-transcription.
        """
        with self._transcribe_state_lock:
            if not getattr(self, "_transcribing", False):
                return {"ok": True, "cancelled": False}
            cancel_event = getattr(self, "_transcription_cancel", None)
            if cancel_event is not None:
                cancel_event.set()
            snapshot = getattr(self, "_transcription_cancel_snapshot", None)
            with self._gen_lock:
                self._gen += 1
            # Apply the pre-transcription snapshot under the SAME lock that
            # publishes _transcribing=False (BUG-002b): the old two-acquire
            # flow released the lock between publishing the flag and
            # restoring the fields, so a sidebar action landing in that
            # window could mix one pass's segments with another's stem/wavs.
            restored_segments = None
            if snapshot is not None:
                restored_segments = self._apply_transcription_snapshot(snapshot)
            has_transcript = bool(
                snapshot and snapshot.get("has_transcript", False)
            )
            self._transcription_state = "ready" if has_transcript else "idle"
            self._has_transcript = has_transcript
            self._transcription_cancel = None
            self._transcription_cancel_snapshot = None
            # Published last and still under the lock: a reader that observes
            # _transcribing=False also observes the fully restored workspace.
            self._transcribing = False

        # Discard already queued progress/stage/done events from the stale
        # worker. Control events unrelated to this transcription (recording
        # state, storage, devices, etc.) remain intact; the restored workspace
        # below republishes the state-bearing events in a deterministic order.
        stale_control = {
            "status",
            "error",
            "has_transcript",
            "transcription_state",
            "analysis_state",
            "analysis_error",
            "analysis_done",
            "question_state",
            "question_error",
            "question_done",
            "question_delta",
            "question_reset",
            "question_restore",
        }
        with self._events.mutex:
            kept = [
                event
                for event in self._events.queue
                if event[0] in _root().transcription_control_events
                and event[0] not in stale_control
            ]
            self._events.queue.clear()
            self._events.queue.extend(kept)
        if restored_segments is not None:
            self._publish_transcription_restore(restored_segments)
        else:
            self._put("has_transcript", has_transcript)
        self._put("transcription_state", self._transcription_state)
        self._put("status", msg("status.transcriptionCancelled"))
        self._update_tray_tooltip(f"Me/Them Recorder {_root().APP_VERSION}")
        return {"ok": True, "cancelled": True}

    def cancel_analysis(self) -> dict:
        """Cancel an in-flight summary (analysis) generation immediately.

        Releases the admission slot right away (so the user can start a new
        summary without waiting for the old worker) and emits ``analysis_state
        = idle`` so the UI returns to its input-ready state at once. The cancel
        ``Event`` aborts the provider socket (``core.open_url``), so the worker
        exits within a poll interval instead of finishing the request; the
        ``_analysis_job_gen`` bump still guarantees that even a worker that
        returns afterwards cannot clobber the now-idle/newer slot.

        The cancel event is set INSIDE the same lock that frees the slot and
        bumps the gen. A worker that already passed its own lock block (it saw
        ``active`` and computed ``publish``) but has not yet reached its
        ``cancel.is_set()`` checkpoint must observe the set event when it does,
        so it cannot slip through that window and publish a 'ready' result that
        clobbers the 'idle' state emitted here.
        """
        with self._transcribe_state_lock:
            active = getattr(self, "_analyzing", False)
            if active:
                self._analyzing = False
                self._analysis_job_stem = None
                self._analysis_state = "idle"
                self._analysis_job_gen += 1
            self._analysis_cancel.set()
        log.info("analysis cancel requested (active=%s)", active)
        if active:
            self._put("analysis_job", False)
            self._put("analysis_state", "idle")
            self._put("analysis_phase", {"phase": "idle"})
            self._put("status", msg("status.analysisCancelled"))
        return {"ok": True}

    def cancel_question(self) -> dict:
        """Cancel an in-flight transcript Q&A request immediately.

        See ``cancel_analysis`` for the semantics. The pending answer is
        discarded; no history entry is appended, and the slot frees at once.

        The cancel event is set inside the same lock that frees the slot and
        bumps the gen, so a worker that passed its own lock block but has not
        yet reached its ``cancel.is_set()`` checkpoint observes the set event
        and cannot publish a 'ready' answer that clobbers the emitted 'idle'.
        """
        with self._transcribe_state_lock:
            active = getattr(self, "_asking_question", False)
            if active:
                self._asking_question = False
                self._question_job_active = False
                self._question_job_stem = None
                self._question_thread = None
                self._question_state = "idle"
                self._question_job_gen += 1
            self._question_cancel.set()
        log.info("question cancel requested (active=%s)", active)
        if active:
            self._put("question_job", False)
            self._put("question_delta", {"text": ""})
            self._put("question_state", "idle")
            self._put("status", msg("status.questionCancelled"))
        return {"ok": True}

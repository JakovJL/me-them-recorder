"""Interview domain of the WebApi bridge: session lifecycle and persistence.

One Call recording is one interview session: the microphone is the candidate
(``me``) and the loopback is the interviewer (``them``). This mixin owns the
session snapshot, the dedicated generation slot (own lock, job epoch, cancel
event), the committed-speech archive fed by the live workers, and the atomic
``<stem>.interview.json`` sidecar. It imports the prompt/context/generation
core from ``analysis.interview`` and the sidecar helpers from ``output`` —
transports, the context builder, and persistence itself are never duplicated
here.

Ghost-mode dual tiers (spec 2026-10-15 §5) are implemented by
``InterviewTiersMixin`` (``gui/webapi/interview_tiers.py``), which this mixin
inherits: ``ask_interview_answer(question, tier="quick"|"full")`` and the
tier-aware retry/cancel run an independent two-slot engine while an empty
``tier`` keeps the legacy single slot below byte-for-byte behavior. Both
engines share ``_interview_lock`` and append to the same history; the session
snapshot gains the additive ``tiers`` property, and tier deltas carry
``tier`` + ``request_id``.

Lock order: ``_interview_lock`` is always outermost. It may nest
``_output_lock`` (sidecar writes) but never the reverse: no code path may
acquire ``_interview_lock`` while holding ``_output_lock`` or
``_transcribe_state_lock``. Live hooks never persist while holding the live
segments lock. The hook takes the interview lock, briefly copies the live
buffer under its lock, then releases the live lock before persisting.

All user-visible failures are locale-agnostic ``msg(key, **params)`` payloads.
Keys already translated in the frontend are reused; interview-only keys are
listed here for the frontend worker: ``error.interviewNotEnabled``,
``error.interviewNotRecording``, ``error.interviewNeedsCall``,
``error.interviewNeedsLive``, ``error.interviewNoQuestion``,
``error.interviewQuestionTooLong``, ``error.interviewContextTooLarge``,
``error.interviewSaveFailed``, ``error.interviewNothingToRetry``,
``error.interviewSessionChanged``, ``warn.interviewSidecarIgnored``. No API
key ever enters a snapshot or the saved sidecar.
"""
from __future__ import annotations

import copy
import logging
import math
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from analysis import core as _analysis_core
from analysis import interview as _interview_core
from analysis import knowledge as _knowledge_core
from analysis import interview_profiles as _profiles_core
from analysis.interview_prompts import (
    format_exists, normalize_user_formats, resolve_format_texts,
)
from gui.webapi._common import msg
from gui.webapi.admission import Action
from gui.webapi.interview_tiers import InterviewTiersMixin
from gui.webapi.interview_tiers import _default_tiers_snapshot
from gui.webapi.interview_knowledge import InterviewKnowledgeMixin
from gui.webapi.interview_check import InterviewCheckMixin
from gui.webapi.interview_profiles import InterviewProfilesMixin

log = logging.getLogger(__name__)

# Live suggestion deltas are throttled to the same 4-updates/s budget the
# native streaming drawer uses; a forced reset (admission/cancel) and the
# final completion always publish.
_INTERVIEW_DELTA_MIN_INTERVAL = 0.25
# The committed-speech archive autosaves at most once per second; ask,
# completion, and Stop always force a save.
_INTERVIEW_AUTOSAVE_MIN_INTERVAL = 1.0
# Fallback input guard when the model context is unknown (core INT-003 rule).
_INTERVIEW_MAX_PROMPT_CHARS = _interview_core.DEFAULT_MAX_PROMPT_CHARS


def _interview_streaming_engines() -> tuple[str, ...]:
    """Engines that can host the interview session (live streaming).

    ``config.STREAMING_ENGINE_KEYS`` is the forward-looking list (the spec
    keeps the contract abstract so future streaming engines need no ghost-mode
    change); releases without it keep the current Nemotron-only behavior.
    """
    try:
        from config import STREAMING_ENGINE_KEYS

        keys = tuple(str(key) for key in STREAMING_ENGINE_KEYS if str(key))
        return keys or ("nemotron",)
    except Exception:  # noqa: BLE001 - absent/unreadable config keeps the default
        return ("nemotron",)


def _interview_modes() -> tuple[str, ...]:
    """Recording modes that host the interview scenario.

    Parent view of the mode selector: Ghost introduces ``"interview"`` as its
    own mode while capture/pipeline stay Call-identical, so both are accepted.
    """
    return ("call", "interview")


def _default_profile() -> dict[str, str]:
    return _interview_core.default_profile()


def _interview_error_for(exc: Exception) -> dict:
    """Map a generation failure to a stable locale-agnostic payload."""
    message_key = getattr(exc, "message_key", None)
    if isinstance(message_key, str) and message_key:
        return msg(message_key, **getattr(exc, "message_params", {}))
    text = str(exc) or type(exc).__name__
    if "Free model training" in text or "data policy" in text.lower():
        return msg("error.openrouterPrivacyPolicy")
    if isinstance(exc, _interview_core.InterviewContextError):
        # Honest over-budget signal: the caller keeps the full archive and
        # history and must pick a larger-context model (never silent trim).
        return msg("error.interviewContextTooLarge", message=text)
    return msg("error.unexpected", message=text)


class InterviewMixin(
    InterviewKnowledgeMixin, InterviewCheckMixin, InterviewProfilesMixin, InterviewTiersMixin,
):
    """Interview session lifecycle, snapshots, and sidecar persistence."""

    # ---------------------------------------------------------- field safety
    def _interview_ensure(self) -> None:
        """Create interview fields when missing (``WebApi.__new__`` fixtures).

        Existing tests build the bridge without running ``__init__``; hooks
        called from the live/Stop paths must degrade to a no-op instead of
        raising ``AttributeError`` and breaking those fixtures.
        """
        if getattr(self, "_interview_lock", None) is None:
            self._interview_lock = threading.RLock()
        self.__dict__.setdefault("_interview_job_gen", 0)
        if getattr(self, "_interview_cancel", None) is None:
            self._interview_cancel = threading.Event()
        self.__dict__.setdefault("_interview_thread", None)
        self.__dict__.setdefault("_interview_session_id", "")
        self.__dict__.setdefault("_interview_stem", "")
        self.__dict__.setdefault("_interview_active", False)
        if not isinstance(getattr(self, "_interview_profile", None), dict):
            self._interview_profile = _default_profile()
        self.__dict__.setdefault("_interview_question", "")
        self.__dict__.setdefault("_interview_submitted_question", "")
        self.__dict__.setdefault("_interview_job_id", 0)
        if not isinstance(getattr(self, "_interview_draft", None), dict):
            self._interview_draft = {"answer": "", "details": ""}
        if not isinstance(getattr(self, "_interview_history", None), list):
            self._interview_history = []
        self.__dict__.setdefault("_interview_error", "")
        self.__dict__.setdefault("_interview_save_error", "")
        self.__dict__.setdefault("_interview_state", "idle")
        if not isinstance(getattr(self, "_interview_segments", None), list):
            self._interview_segments = []
        if not isinstance(getattr(self, "_interview_live_tails", None), dict):
            self._interview_live_tails = {"me": None, "them": None}
        self.__dict__.setdefault("_interview_live_tail_generation", None)
        if "_interview_retry" not in self.__dict__:
            self._interview_retry = None
        self.__dict__.setdefault("_interview_last_save_at", 0.0)
        self.__dict__.setdefault("_interview_last_delta_at", 0.0)
        self.__dict__.setdefault("_interview_entry_seq", 0)
        self.__dict__.setdefault("_interview_dirty", False)
        self.__dict__.setdefault("_interview_save_materials", True)
        self.__dict__.setdefault("_interview_kb_settings_lock", threading.Lock())
        self._interview_tiers_ensure()
        self._interview_kb_ensure()

    # ---------------------------------------------------------- snapshots
    def _interview_snapshot_locked(self) -> dict:
        """Public session snapshot; caller must hold ``_interview_lock``.

        While a session exists (live or completed) ``profile`` is the frozen
        session preparation; with no session it mirrors the settings being
        edited for the next recording.
        """
        settings = getattr(self, "settings", None)
        enabled = bool(getattr(settings, "interview_enabled", False))
        session_id = str(getattr(self, "_interview_session_id", "") or "")
        if session_id:
            profile = copy.deepcopy(getattr(self, "_interview_profile", None) or {})
        else:
            raw = getattr(settings, "interview_profile", None)
            profile = copy.deepcopy(raw) if isinstance(raw, dict) else _default_profile()
        profile.pop("format_texts", None)  # Long and only the request builder needs it.
        for key, fallback in _default_profile().items():
            profile.setdefault(key, fallback)
        return {
            "enabled": enabled,
            "session_id": session_id,
            "active": bool(getattr(self, "_interview_active", False)),
            "profile": profile,
            "state": str(getattr(self, "_interview_state", "idle") or "idle"),
            "question": str(getattr(self, "_interview_question", "") or ""),
            "submitted_question": str(
                getattr(self, "_interview_submitted_question", "") or ""
            ),
            "job_id": getattr(self, "_interview_job_id", 0) or 0,
            "draft": copy.deepcopy(
                getattr(self, "_interview_draft", None) or {"answer": "", "details": ""}
            ),
            "history": copy.deepcopy(getattr(self, "_interview_history", None) or []),
            "error": copy.deepcopy(getattr(self, "_interview_error", "") or ""),
            "save_error": copy.deepcopy(
                getattr(self, "_interview_save_error", "") or ""
            ),
            "tiers": self._interview_tiers_snapshot_locked(),
            "knowledge": self._interview_kb_snapshot_locked(),
        }

    def _interview_emit_session_locked(self) -> dict:
        snapshot = self._interview_snapshot_locked()
        self._put("interview_session", snapshot)
        return snapshot

    def _interview_emit_delta_locked(
        self, *, force: bool = False
    ) -> None:
        """Publish the lightweight streaming draft; throttled to <=4/s."""
        now = time.monotonic()
        if not force and (
            now - float(getattr(self, "_interview_last_delta_at", 0.0) or 0.0)
            < _INTERVIEW_DELTA_MIN_INTERVAL
        ):
            return
        self._interview_last_delta_at = now
        draft = copy.deepcopy(
            getattr(self, "_interview_draft", None) or {"answer": "", "details": ""}
        )
        self._put("interview_delta", {
            "session_id": str(getattr(self, "_interview_session_id", "") or ""),
            "job_id": getattr(self, "_interview_job_id", 0) or 0,
            "draft": draft,
        })

    def get_interview_session(self) -> dict:
        """Return the public interview snapshot for the settings/panel sync."""
        self._interview_ensure()
        with self._interview_lock:
            return {"ok": True, "session": self._interview_snapshot_locked()}

    def _interview_initial_snapshot(self) -> dict:
        """Snapshot for ``get_initial_state`` (never raises into startup)."""
        try:
            self._interview_ensure()
            with self._interview_lock:
                return self._interview_snapshot_locked()
        except Exception:  # noqa: BLE001
            log.debug("interview initial snapshot failed", exc_info=True)
            return {
                "enabled": False, "session_id": "", "active": False,
                "profile": _default_profile(), "state": "idle", "question": "",
                "submitted_question": "", "job_id": 0,
                "draft": {"answer": "", "details": ""}, "history": [],
                "error": "", "save_error": "",
                "tiers": _default_tiers_snapshot(),
                "knowledge": {"enabled": False, "status": "disabled", "summary": {"ok": 0, "problems": 0}, "problems": []},
            }

    # ---------------------------------------------------------- preparation
    def set_interview_profile(
        self, profile: object, enabled: object, formats: object = None,
        check_questions: object = None,
    ) -> dict:
        """Persist the interview preparation (additive settings, next session).

        ``formats``, when given, replaces the saved answer-format library in
        the same write, so the selection and its library never disagree.
        ``check_questions``, when given, replaces the Check questions of the
        active profile in the same write ("" means the sample questions).
        Everything is saved into the active preparation profile.

        Validation rejects over-limit text and unknown languages instead of
        clipping; a settings-save failure rolls the previous config back.
        The scenario switch (``enabled``) is refused while a recording, a
        save, a transcription, or a batch owns the workspace — profile text
        itself stays editable at any time and applies to the next recording.
        The live session keeps its frozen snapshot either way.
        """
        self._interview_ensure()
        try:
            normalized = _interview_core.normalize_profile(profile)
        except _interview_core.InterviewContextError as exc:
            with self._interview_lock:
                return {
                    "ok": False,
                    "error": _interview_error_for(exc),
                    "session": self._interview_snapshot_locked(),
                }
        except Exception as exc:  # noqa: BLE001 - untrusted input shape
            with self._interview_lock:
                return {
                    "ok": False,
                    "error": msg("error.unexpected", message=str(exc)),
                    "session": self._interview_snapshot_locked(),
                }
        want_enabled = bool(enabled) if isinstance(enabled, bool) else None
        if want_enabled is None:
            with self._interview_lock:
                return {
                    "ok": False,
                    "error": msg("error.unexpected", message="enabled must be bool"),
                    "session": self._interview_snapshot_locked(),
                }
        settings = getattr(self, "settings", None)
        if settings is None:
            with self._interview_lock:
                return {
                    "ok": False,
                    "error": msg("error.unexpected", message="no settings"),
                    "session": self._interview_snapshot_locked(),
                }
        if want_enabled != bool(settings.interview_enabled) and (
            not self._admit(Action.INTERVIEW_PROFILE).ok
        ):
            with self._interview_lock:
                return {
                    "ok": False,
                    "error": msg("warn.settingsLocked"),
                    "session": self._interview_snapshot_locked(),
                }
        if check_questions is not None and (
            not isinstance(check_questions, str)
            or len(check_questions) > _profiles_core.MAX_CHECK_QUESTIONS_CHARS
        ):
            with self._interview_lock:
                return {
                    "ok": False,
                    "error": msg("error.interviewProfileInvalid"),
                    "session": self._interview_snapshot_locked(),
                }
        self._interview_profiles_ensure()
        with self._interview_profiles_lock:
            return self._interview_profile_write(
                settings, normalized, want_enabled, formats, check_questions,
            )

    def _interview_profile_write(
        self, settings, normalized: dict, want_enabled: bool, formats: object,
        check_questions: str | None,
    ) -> dict:
        previous_formats = copy.deepcopy(getattr(settings, "interview_answer_formats", None) or [])
        try:
            next_formats = previous_formats if formats is None else normalize_user_formats(formats)
        except ValueError:
            next_formats = None
        normalized.pop("format_texts", None)
        if next_formats is None or not format_exists(normalized["answer_format"], next_formats):
            with self._interview_lock:
                return {
                    "ok": False,
                    "error": msg("error.interviewFormatInvalid"),
                    "session": self._interview_snapshot_locked(),
                }
        previous_enabled = bool(settings.interview_enabled)
        previous_profile = copy.deepcopy(settings.interview_profile)
        previous_questions = settings.interview_check_questions
        next_questions = previous_questions if check_questions is None else check_questions
        settings.interview_enabled = want_enabled
        settings.interview_profile = copy.deepcopy(normalized)
        settings.interview_answer_formats = copy.deepcopy(next_formats)
        settings.interview_check_questions = next_questions
        if not self._persist_settings():
            settings.interview_enabled = previous_enabled
            settings.interview_profile = previous_profile
            settings.interview_answer_formats = previous_formats
            settings.interview_check_questions = previous_questions
            with self._interview_lock:
                return {
                    "ok": False,
                    "error": msg("warn.settingsSaveFailed"),
                    "session": self._interview_snapshot_locked(),
                }
        with self._interview_lock:
            self._put("settings", {
                "interview_enabled": want_enabled,
                "interview_profile": copy.deepcopy(normalized),
                "interview_answer_formats": copy.deepcopy(next_formats),
                "interview_check_questions": next_questions,
            })
            snapshot = self._interview_emit_session_locked()
        return {
            "ok": True,
            "enabled": want_enabled,
            "profile": copy.deepcopy(normalized),
            "formats": copy.deepcopy(next_formats),
            "check_questions": next_questions,
            "session": snapshot,
        }

    def set_interview_style_templates(self, templates: object) -> dict:
        """Persist the user's answer-style templates (preparation dialog).

        Saved immediately, independent of the preparation draft, like the
        glossary templates. Validation rejects malformed entries instead of
        trimming them; a settings-save failure keeps the previous list.
        """
        try:
            normalized = _interview_core.normalize_style_templates(templates)
        except _interview_core.InterviewContextError as exc:
            return {"ok": False, "error": _interview_error_for(exc)}
        except Exception as exc:  # noqa: BLE001 - untrusted input shape
            return {"ok": False, "error": msg("error.unexpected", message=str(exc))}
        settings = getattr(self, "settings", None)
        if settings is None:
            return {"ok": False, "error": msg("error.unexpected", message="no settings")}
        previous = copy.deepcopy(getattr(settings, "interview_style_templates", []) or [])
        settings.interview_style_templates = copy.deepcopy(normalized)
        if not self._persist_settings():
            settings.interview_style_templates = previous
            return {"ok": False, "error": msg("warn.settingsSaveFailed"), "templates": previous}
        self._put("settings", {"interview_style_templates": copy.deepcopy(normalized)})
        return {"ok": True, "templates": copy.deepcopy(normalized)}

    @staticmethod
    def _interview_knowledge_report(folder: str) -> dict:
        """Check preparation separately from the frozen recording cache."""
        try:
            index = _knowledge_core.KnowledgeStore(folder).load_index()
        except Exception as exc:  # A removable/unreadable drive is report data.
            log.warning("interview knowledge check failed (%s)", type(exc).__name__)
            index = _knowledge_core.KnowledgeIndex(folder, "error", "", 0, [], "")
        return _knowledge_core.report(index)

    def set_interview_knowledge_dir(self, path: object) -> dict:
        """Save preparation for the next recording and return its live check."""
        if not isinstance(path, str):
            return {"ok": False, "error": msg("error.unexpected", message="path must be a string")}
        self._interview_ensure()
        # Serialize this setting's saves/rollbacks, never the recording lock.
        with self._interview_kb_settings_lock:
            settings = getattr(self, "settings", None)
            if settings is None:
                return {"ok": False, "error": msg("error.unexpected", message="no settings")}
            previous = settings.interview_knowledge_dir
            settings.interview_knowledge_dir = path
            if not self._persist_settings():
                settings.interview_knowledge_dir = previous
                return {"ok": False, "error": msg("warn.settingsSaveFailed")}
            self._put("settings", {"interview_knowledge_dir": path})
        return {"ok": True, "dir": path, "report": self._interview_knowledge_report(path)}

    def check_interview_knowledge(self) -> dict:
        """Check the saved folder without saving or replacing session state."""
        self._interview_ensure()
        with self._interview_kb_settings_lock:
            folder = getattr(getattr(self, "settings", None), "interview_knowledge_dir", "")
        return {"ok": True, "dir": folder, "report": self._interview_knowledge_report(folder)}

    def choose_interview_knowledge_dir(self) -> dict:
        """Choose a preparation folder; cancelling performs no filesystem check."""
        import webview

        self._interview_ensure()
        with self._interview_kb_settings_lock:
            folder = getattr(getattr(self, "settings", None), "interview_knowledge_dir", "")
        try:
            selected = webview.windows[0].create_file_dialog(webview.FOLDER_DIALOG, folder, False)
        except Exception as exc:
            return {"ok": False, "error": msg("error.unexpected", message=str(exc))}
        if isinstance(selected, (list, tuple)):
            selected = selected[0] if selected else None
        if not selected:
            with self._interview_kb_settings_lock:
                folder = getattr(getattr(self, "settings", None), "interview_knowledge_dir", "")
            return {"ok": True, "cancelled": True, "dir": folder, "report": None}
        return self.set_interview_knowledge_dir(selected)

    # ---------------------------------------------------------- provider config
    def _interview_openrouter_structured(self, model: str) -> bool:
        """Schema support from the already-cached catalogue; never fetches."""
        try:
            from config import DEFAULT_OPENROUTER_MODEL
        except Exception:  # noqa: BLE001 - config is always present in practice
            DEFAULT_OPENROUTER_MODEL = "openrouter/free"
        if model == DEFAULT_OPENROUTER_MODEL:
            return True
        for entry in getattr(self, "_openrouter_models_cache", None) or []:
            if isinstance(entry, dict) and entry.get("id") == model:
                return bool(entry.get("supports_structured_output", True))
        # Unknown model: plain-schema prompting instead of a failing
        # ``response_format`` request; no background catalogue lookup here.
        return False

    def _interview_context_length(self, provider: str, model: str) -> int | None:
        """Known context window from catalogues/caches only; None when unknown."""
        try:
            if provider == "groq":
                from config import groq_analysis_model

                entry = groq_analysis_model(model)
                if entry and entry.get("context_length"):
                    return int(entry["context_length"])
                return None
            if provider == "cerebras":
                from config import cerebras_analysis_model

                entry = cerebras_analysis_model(model)
                if entry and entry.get("context_length"):
                    return int(entry["context_length"])
                return None
            if provider == "openrouter":
                from config import DEFAULT_OPENROUTER_MODEL

                if model == DEFAULT_OPENROUTER_MODEL:
                    return None
                for entry in getattr(self, "_openrouter_models_cache", None) or []:
                    if isinstance(entry, dict) and entry.get("id") == model:
                        value = entry.get("context_length")
                        return int(value) if value else None
                return None
        except (TypeError, ValueError):
            return None
        # Custom endpoints (and anything unknown) rely on the 128k prompt guard.
        return None

    def _interview_provider_config(self, provider: str) -> tuple:
        """Capture (key, model, base_url, options, structured, context) at admission."""
        try:
            key = self._analysis_key_for(provider)
        except AttributeError:
            key = ""
        try:
            model = self._analysis_model_for(provider)
        except AttributeError:
            model = ""
        settings = getattr(self, "settings", None)
        base_url = str(getattr(settings, "custom_api_base_url", "") or "")
        options = None
        if provider == "openrouter":
            options = {
                "data_collection": (
                    "allow"
                    if getattr(settings, "openrouter_allow_data_collection", False)
                    else "deny"
                )
            }
        structured = True
        if provider == "openrouter":
            structured = self._interview_openrouter_structured(str(model or ""))
        context_length = self._interview_context_length(provider, str(model or ""))
        return key, model, base_url, options, structured, context_length

    @staticmethod
    def _interview_missing_key_error(provider: str, key: str, model: str, base_url: str) -> dict | None:
        if provider == "openrouter" and not str(key or "").strip():
            return msg("error.noOpenrouterKey")
        if provider == "groq" and not str(key or "").strip():
            return msg("error.noGroqAnalysisKey")
        if provider == "cerebras" and not str(key or "").strip():
            return msg("error.noCerebrasKey")
        if provider == "custom" and (
            not str(base_url or "").strip() or not str(model or "").strip()
        ):
            return msg("error.customApiNotConfigured")
        if provider not in ("openrouter", "groq", "cerebras", "custom"):
            return msg("error.unknownAnalysisProvider", value=provider)
        return None

    def _interview_model_name(self, provider: str, model: str) -> str:
        try:
            return str(self._resolve_analysis_model_name(provider, model))
        except AttributeError:
            return str(model or "")

    # ---------------------------------------------------------- persistence
    @staticmethod
    def _interview_out_dir() -> Path:
        """Explicit output directory read at call time (tests stay isolated)."""
        from config import OUTPUT_DIR

        return OUTPUT_DIR

    def _interview_payload_locked(self) -> dict:
        """Sidecar payload; caller must hold ``_interview_lock``. No secrets."""
        return {
            "version": 1,
            "profile": copy.deepcopy(
                getattr(self, "_interview_profile", None) or _default_profile()
            ),
            "segments": copy.deepcopy(getattr(self, "_interview_segments", None) or []),
            "history": copy.deepcopy(getattr(self, "_interview_history", None) or []),
            **(
                {"preparation_profile": copy.deepcopy(ref)}
                if (ref := getattr(self, "_interview_preparation_ref", None)) else {}
            ),
        }

    def _interview_saving_disabled(self) -> bool:
        """Whether Interview-mode persistence is deliberately switched off.

        ``interview_save_meeting=False`` in the ``"interview"`` mode suppresses
        every sidecar write of this session; the RAM session, completed
        history, and any existing files on disk stay untouched (nothing is
        ever deleted here). Other modes keep their historical always-save
        behavior.
        """
        if not getattr(self, "_interview_save_materials", True):
            return True
        settings = getattr(self, "settings", None)
        if bool(getattr(settings, "interview_save_meeting", True)):
            return False
        mode = str(getattr(settings, "mode", "call") or "call")
        return mode == "interview"

    def _interview_save_locked(self, *, force: bool = False) -> bool:
        """Write the sidecar; caller must hold ``_interview_lock``.

        Returns True on success (or when throttled and not forced, or when
        Interview-mode persistence is switched off). On failure the RAM
        session is untouched, ``save_error`` carries the retryable payload,
        and the session event republishes it.
        """
        session_id = str(getattr(self, "_interview_session_id", "") or "")
        stem = str(getattr(self, "_interview_stem", "") or "") or session_id
        if not stem:
            return True
        if self._interview_saving_disabled():
            # Deliberate no-persistence mode: never write, never report a
            # save error, and never retry a write the user disabled.
            self._interview_last_save_at = time.monotonic()
            self._interview_dirty = False
            if getattr(self, "_interview_save_error", ""):
                self._interview_save_error = ""
                self._interview_emit_session_locked()
            return True
        now = time.monotonic()
        if not force and (
            now - float(getattr(self, "_interview_last_save_at", 0.0) or 0.0)
            < _INTERVIEW_AUTOSAVE_MIN_INTERVAL
        ):
            return True
        payload = self._interview_payload_locked()
        try:
            from output import write_interview_session

            with self._output_guard():
                write_interview_session(
                    stem, payload, out_dir=self._interview_out_dir()
                )
        except Exception as exc:  # noqa: BLE001 - I/O + shape failures stay retryable
            log.warning("interview save failed for %s: %s", stem, exc)
            self._interview_save_error = msg(
                "error.interviewSaveFailed", message=str(exc)
            )
            self._interview_emit_session_locked()
            return False
        self._interview_last_save_at = now
        self._interview_dirty = False
        if getattr(self, "_interview_save_error", ""):
            self._interview_save_error = ""
            self._interview_emit_session_locked()
        return True

    def _interview_flush_for_switch_locked(self) -> dict | None:
        """Persist a previous RAM session before Start/load; error or None."""
        if not str(getattr(self, "_interview_session_id", "") or ""):
            return None
        if not getattr(self, "_interview_dirty", False) and not getattr(
            self, "_interview_save_error", ""
        ):
            return None
        if self._interview_save_locked(force=True):
            return None
        return copy.deepcopy(getattr(self, "_interview_save_error", "") or "")

    def save_interview_session(self) -> dict:
        """Force-save the current session sidecar; RAM survives any failure.

        The same Retry also appends any trace lines a failed write kept in
        RAM (INT-014); a trace failure alone is reported by its warning.
        """
        self._interview_ensure()
        # Trace I/O runs outside the interview lock (it has its own I/O lock).
        if not self._interview_saving_disabled():
            self._interview_trace_flush()
        with self._interview_lock:
            if not str(getattr(self, "_interview_session_id", "") or ""):
                return {"ok": True, "session": self._interview_snapshot_locked()}
            if self._interview_save_locked(force=True):
                return {"ok": True, "session": self._interview_snapshot_locked()}
            save_error = copy.deepcopy(
                getattr(self, "_interview_save_error", "") or ""
            )
            return {
                "ok": False,
                "error": save_error,
                "save_error": save_error,
                "session": self._interview_snapshot_locked(),
            }

    # ---------------------------------------------------------- live archive
    def _interview_archive_locked(
        self, segments: list, *, force_save: bool = False
    ) -> None:
        """Replace the committed archive, refresh the auto question, autosave."""
        ordered = sorted(
            list(segments or []),
            key=lambda seg: (
                float(getattr(seg, "start", 0.0) or 0.0),
                float(getattr(seg, "end", 0.0) or 0.0),
            ),
        )
        self._interview_segments = ordered
        try:
            question = _interview_core.select_question(ordered)
        except Exception:  # noqa: BLE001 - archive must never break the live path
            log.debug("interview question select failed", exc_info=True)
            question = str(getattr(self, "_interview_question", "") or "")
        if question != str(getattr(self, "_interview_question", "") or ""):
            self._interview_question = question
            self._put("interview_question", {
                "session_id": str(getattr(self, "_interview_session_id", "") or ""),
                "question": question,
            })
        self._interview_dirty = True
        self._interview_save_locked(force=force_save)

    def _interview_on_live_commit(self, stem: object, generation: object) -> None:
        """Archive newly committed live speech for the running session.

        Called by both live workers AFTER releasing ``_live_segments_lock``.
        Only committed segments are archived — unstable recognizer tails never
        enter ``_live_segments``. Stale workers (old stem/generation) are
        ignored. Never raises into the live path.
        """
        try:
            self._interview_ensure()
            live_lock = getattr(self, "_live_segments_lock", None)
            if live_lock is None:
                return
            with self._interview_lock:
                if not getattr(self, "_interview_active", False):
                    return
                if str(stem or "") != str(
                    getattr(self, "_interview_session_id", "") or ""
                ):
                    return
                try:
                    current_gen = int(getattr(self, "_live_gen", generation))
                    want_gen = int(generation)  # type: ignore[arg-type]
                except (TypeError, ValueError):
                    return
                if want_gen != current_gen:
                    return
                with live_lock:
                    live = list(getattr(self, "_live_segments", None) or [])
                if not live:
                    return
                # No full snapshot here: the lifecycle list is
                # start/admission/completion/error/config/stop/restore. Live
                # progress surfaces via ``interview_question`` on change; a
                # failed autosave republishes the session from the saver.
                self._interview_archive_locked(live)
        except Exception:  # noqa: BLE001 - the live worker must never die here
            log.debug("interview live commit hook failed", exc_info=True)

    def _interview_note_live_delta(self, event: object, generation: object) -> None:
        """Keep the current gray live tails for click-time request snapshots.

        The tails are ephemeral and protected by ``_live_segments_lock``. They
        never enter the committed interview archive or its sidecar. Stale
        generations and malformed events are ignored so a late stream cannot
        contaminate a newer session.
        """
        try:
            if not isinstance(event, dict):
                return
            stream = str(event.get("stream") or "")
            if stream not in ("me", "them"):
                return
            try:
                want_gen = int(generation)
                event_gen = int(event.get("generation"))
                current_gen = int(getattr(self, "_live_gen", -1))
            except (TypeError, ValueError):
                return
            if want_gen != event_gen or want_gen != current_gen:
                return
            live_lock = getattr(self, "_live_segments_lock", None)
            if live_lock is None:
                return
            raw = event.get("unstable")
            tail = None
            if isinstance(raw, dict):
                text = str(raw.get("text") or "").strip()
                if text:
                    try:
                        start = float(raw.get("start") or 0.0)
                    except (TypeError, ValueError):
                        start = 0.0
                    if not math.isfinite(start):
                        start = 0.0
                    tail = {"start": max(0.0, start), "text": text}
            self._interview_ensure()
            with live_lock:
                if int(getattr(self, "_live_gen", -1)) != want_gen:
                    return
                if getattr(self, "_interview_live_tail_generation", None) != want_gen:
                    self._interview_live_tails = {"me": None, "them": None}
                    self._interview_live_tail_generation = want_gen
                tails = dict(getattr(self, "_interview_live_tails", {}) or {})
                tails[stream] = tail
                self._interview_live_tails = tails
        except Exception:  # noqa: BLE001 - diagnostics cannot break live ASR
            log.debug("interview live draft update failed", exc_info=True)

    def _interview_request_snapshot_locked(self) -> tuple[list, str]:
        """Freeze committed speech plus the current interviewer gray tail.

        The provisional segment exists only in this request snapshot (and its
        in-memory retry copy). Persistent session segments stay committed-only.
        """
        segments = copy.deepcopy(getattr(self, "_interview_segments", None) or [])
        tails: dict = {}
        live_lock = getattr(self, "_live_segments_lock", None)
        if live_lock is not None:
            with live_lock:
                committed = copy.deepcopy(getattr(self, "_live_segments", None) or [])
                current_gen = getattr(self, "_live_gen", None)
                tail_gen = getattr(self, "_interview_live_tail_generation", None)
                if tail_gen == current_gen:
                    tails = copy.deepcopy(
                        getattr(self, "_interview_live_tails", None) or {}
                    )
            if committed:
                self._interview_archive_locked(committed)
                segments = committed

        # An in-progress interviewer sentence is the newest requestable turn,
        # even if the other channel has a more recent committed endpoint.
        # Append it after committed speech while preserving the visible text.
        raw_tail = tails.get("them") if isinstance(tails, dict) else None
        tail_text = str(raw_tail.get("text") or "").strip() if isinstance(raw_tail, dict) else ""
        if tail_text:
            latest_end = 0.0
            for segment in segments:
                try:
                    segment_end = float(getattr(segment, "end", 0.0) or 0.0)
                except (TypeError, ValueError):
                    continue
                if math.isfinite(segment_end):
                    latest_end = max(latest_end, segment_end)
            try:
                source_start = float(raw_tail.get("start") or 0.0)
            except (TypeError, ValueError):
                source_start = 0.0
            if not math.isfinite(source_start):
                source_start = 0.0
            start = max(latest_end, source_start)
            segments.append(SimpleNamespace(
                start=start,
                end=start,
                # The recognized start decides whether the tail continues
                # the interviewer's block (``select_focus``); ``start`` only
                # orders it after committed speech.
                source_start=source_start,
                text=tail_text,
                speaker="them",
                provisional=True,
            ))
            segments.sort(key=lambda segment: (
                float(getattr(segment, "start", 0.0) or 0.0),
                float(getattr(segment, "end", 0.0) or 0.0),
            ))

        try:
            question = _interview_core.select_question(segments)
        except Exception:  # noqa: BLE001 - fall back to committed session state
            log.debug("interview request question selection failed", exc_info=True)
            question = str(getattr(self, "_interview_question", "") or "")
        return segments, question

    # ---------------------------------------------------------- Start/Stop hooks
    def _interview_check_start(self) -> dict | None:
        """Preflight before capture/reset; never mutates recording config.

        Interview is a live-streaming-engine feature (``config``'s streaming
        engine keys, currently Nemotron): on every other engine the setup row
        is hidden, so Start must not block there — the session simply never
        opens and the enabled flag waits for the next streaming session.
        """
        self._interview_ensure()
        settings = getattr(self, "settings", None)
        with self._interview_lock:
            blocked = self._interview_flush_for_switch_locked()
            if blocked is not None:
                return blocked
        if not bool(getattr(settings, "interview_enabled", False)):
            return None
        if str(getattr(settings, "engine", "") or "") not in _interview_streaming_engines():
            return None
        if str(getattr(settings, "mode", "call") or "call") not in _interview_modes():
            return msg("error.interviewNeedsCall")
        if not bool(getattr(settings, "live_transcription", False)):
            return msg("error.interviewNeedsLive")
        try:
            _interview_core.normalize_profile(getattr(settings, "interview_profile", None))
        except _interview_core.InterviewContextError as exc:
            return _interview_error_for(exc)
        return None

    def _interview_handle_start_begin(self, stem: object) -> None:
        """Open a fresh session after capture started; invalidates old jobs."""
        try:
            self._interview_ensure()
            settings = getattr(self, "settings", None)
            with self._interview_lock:
                self._interview_cancel.set()
                self._interview_job_gen = int(
                    getattr(self, "_interview_job_gen", 0) or 0
                ) + 1
                self._interview_cancel = threading.Event()
                self._interview_thread = None
                # A new recording invalidates every in-flight tier job too;
                # the completed pairs are dropped with the reset below.
                self._interview_tiers_reset_locked()
                self._interview_kb_reset_locked()
                # Streaming-engine-only activation: on any other engine the
                # scenario row is hidden, so the session never opens (no
                # Start block).
                interview_ready = (
                    bool(getattr(settings, "interview_enabled", False))
                    and str(getattr(settings, "engine", "") or "")
                    in _interview_streaming_engines()
                )
                if not interview_ready:
                    self._interview_reset_viewing_locked()
                    self._interview_emit_session_locked()
                    return
                self._interview_session_id = str(stem or "")
                self._interview_stem = str(stem or "")
                self._interview_active = True
                try:
                    frozen = _interview_core.normalize_profile(
                        getattr(settings, "interview_profile", None)
                    )
                except Exception:  # noqa: BLE001 - Start stays honest, ask validates
                    log.warning("interview session froze a fallback profile")
                    frozen = _default_profile()
                # The session keeps these exact texts even if the library changes.
                frozen["format_texts"] = resolve_format_texts(
                    frozen.get("answer_format"),
                    getattr(settings, "interview_answer_formats", None) or [],
                )
                self._interview_profile = copy.deepcopy(frozen)
                # Which named preparation this session used, for the saved file.
                self._interview_preparation_ref = self._interview_active_profile_ref()
                self._interview_save_materials = bool(getattr(
                    self, "_recording_save_materials",
                    not (getattr(settings, "mode", "call") == "interview"
                         and not getattr(settings, "interview_save_meeting", True)),
                ))
                self._interview_question = ""
                self._interview_submitted_question = ""
                self._interview_job_id = 0
                self._interview_draft = {"answer": "", "details": ""}
                self._interview_history = []
                self._interview_error = ""
                self._interview_save_error = ""
                self._interview_state = "idle"
                self._interview_segments = []
                self._interview_retry = None
                self._interview_last_save_at = 0.0
                self._interview_last_delta_at = 0.0
                self._interview_entry_seq = 0
                self._interview_dirty = False
                # INT-014: the trace follows the materials choice (RAM-only
                # when this recording saves nothing).
                self._interview_trace_begin_locked()
                kb_session = self._interview_kb_begin_locked()
                self._interview_emit_session_locked()
            self._interview_kb_start_check(kb_session)
        except Exception:  # noqa: BLE001 - a hook must never break Start
            log.debug("interview start hook failed", exc_info=True)

    def _interview_handle_stop_begin(self, stem: object) -> None:
        """Cancel a pending suggestion at Stop admission; history survives."""
        try:
            self._interview_ensure()
            with self._interview_lock:
                if not str(getattr(self, "_interview_session_id", "") or ""):
                    return
                changed = False
                if self._interview_kb_session is not None:
                    self._interview_kb_cancel_press_locked(self._interview_kb_session.active_press, "stop")
                # Both tiers stop streaming with the recording; completed
                # history is never lost.
                if self._interview_tiers_cancel_all_locked("stop"):
                    changed = True
                if getattr(self, "_interview_state", "idle") == "running":
                    self._interview_job_gen = int(
                        getattr(self, "_interview_job_gen", 0) or 0
                    ) + 1
                    cancel = getattr(self, "_interview_cancel", None)
                    if cancel is not None:
                        cancel.set()
                    self._interview_state = (
                        "ready" if getattr(self, "_interview_history", None) else "idle"
                    )
                    self._interview_job_id = 0
                    self._interview_submitted_question = ""
                    self._interview_draft = {"answer": "", "details": ""}
                    self._interview_thread = None
                    changed = True
                if getattr(self, "_interview_active", False) and (
                    not str(stem or "")
                    or str(stem or "")
                    == str(getattr(self, "_interview_session_id", "") or "")
                ):
                    # Inactive from here: the final drain below still archives
                    # committed speech for the same stem.
                    if self._interview_kb_session is not None:
                        self._interview_kb_session.cancel.set()
                    self._interview_active = False
                    changed = True
                if changed:
                    self._interview_emit_session_locked()
        except Exception:  # noqa: BLE001 - a hook must never break Stop
            log.debug("interview stop-begin hook failed", exc_info=True)

    def _interview_handle_stop_archive(self, stem: object, live_draft: object) -> None:
        """Force-archive the final committed drain, even when audio failed."""
        try:
            self._interview_ensure()
            with self._interview_lock:
                if str(stem or "") != str(
                    getattr(self, "_interview_session_id", "") or ""
                ):
                    return
                draft = list(live_draft or []) if isinstance(live_draft, list) else []
                if draft:
                    self._interview_archive_locked(draft, force_save=True)
                else:
                    self._interview_save_locked(force=True)
                if getattr(self, "_interview_state", "idle") == "idle" and getattr(
                    self, "_interview_history", None
                ):
                    self._interview_state = "ready"
                self._interview_emit_session_locked()
        except Exception:  # noqa: BLE001 - the Stop result must still return
            log.debug("interview stop-archive hook failed", exc_info=True)

    def _interview_extend_archive(self, stem: str, segments: list) -> None:
        """Give a finished session the lines recognized after its Stop.

        The session still in memory is updated and saved like after Stop; for
        any other meeting only its sidecar changes. Best effort: the transcript
        already has the lines.
        """
        from output import load_interview_session, write_interview_session

        try:
            self._interview_ensure()
            with self._interview_lock:
                if stem == str(getattr(self, "_interview_session_id", "") or ""):
                    self._interview_archive_locked(list(segments), force_save=True)
                    self._interview_emit_session_locked()
                    return
                with self._output_guard():
                    out_dir = self._interview_out_dir()
                    session = load_interview_session(stem, out_dir=out_dir)
                    if session is None:
                        return
                    session["segments"] = self._segment_payload(list(segments))
                    write_interview_session(stem, session, out_dir=out_dir)
        except Exception as exc:  # noqa: BLE001
            log.warning("interview session of %s kept its shorter text: %s", stem, exc)

    def _interview_handle_prepare_close(self) -> bool:
        """Cancel generation and force-save; False keeps RAM and aborts exit."""
        try:
            self._interview_ensure()
        except Exception:  # noqa: BLE001
            return True
        with self._interview_lock:
            if getattr(self, "_interview_state", "idle") == "running":
                self._interview_job_gen = int(
                    getattr(self, "_interview_job_gen", 0) or 0
                ) + 1
                cancel = getattr(self, "_interview_cancel", None)
                if cancel is not None:
                    cancel.set()
                self._interview_state = (
                    "ready" if getattr(self, "_interview_history", None) else "idle"
                )
                self._interview_job_id = 0
                self._interview_submitted_question = ""
                self._interview_draft = {"answer": "", "details": ""}
                self._interview_thread = None
            # Exit cancels both tier jobs; a late result can never publish
            # after the save below or into the next launch.
            self._interview_tiers_cancel_all_locked("exit")
            if self._interview_kb_session is not None:
                self._interview_kb_cancel_press_locked(self._interview_kb_session.active_press, "exit")
            if not str(getattr(self, "_interview_session_id", "") or ""):
                return True
            if not getattr(self, "_interview_dirty", False) and not getattr(
                self, "_interview_save_error", ""
            ):
                saved = True
            else:
                saved = bool(self._interview_save_locked(force=True))
            trace_wanted = not self._interview_saving_disabled()
        # Best effort, outside the interview lock: the diagnostic trace never
        # blocks or decides exit; it still records the exit cancellations.
        if trace_wanted:
            self._interview_trace_flush()
        return saved

    # ---------------------------------------------------------- generation
    def _interview_begin_job_locked(
        self,
        *,
        segments: list,
        history: list,
        question: str,
        question_override: bool = True,
        profile: dict,
        provider: str,
        model: str,
        key: str,
        base_url: str,
        provider_options: dict | None,
        structured_output: bool,
        context_length: int | None,
    ) -> tuple[int, Any]:
        """Admit one generation; caller must hold ``_interview_lock``."""
        self._interview_job_gen = int(getattr(self, "_interview_job_gen", 0) or 0) + 1
        job_id = int(self._interview_job_gen)
        cancel = threading.Event()
        self._interview_cancel = cancel
        self._interview_job_id = job_id
        self._interview_submitted_question = question
        self._interview_state = "running"
        self._interview_error = ""
        self._interview_draft = {"answer": "", "details": ""}
        self._interview_retry = {
            "session_id": str(getattr(self, "_interview_session_id", "") or ""),
            "stem": str(getattr(self, "_interview_stem", "") or ""),
            "segments": copy.deepcopy(segments),
            "history": copy.deepcopy(history),
            "question": question,
            "question_override": bool(question_override),
            "profile": copy.deepcopy(profile),
            "provider": provider,
            "model": model,
            "base_url": base_url,
            "provider_options": copy.deepcopy(provider_options),
            "structured_output": bool(structured_output),
            "context_length": context_length,
        }
        # The ask-time snapshot is durable even if generation later fails.
        self._interview_save_locked(force=True)
        self._interview_emit_delta_locked(force=True)
        self._interview_emit_session_locked()
        return job_id, cancel

    def _interview_run_job(
        self,
        *,
        job_id: int,
        session_id: str,
        stem: str,
        segments: list,
        history: list,
        question: str,
        question_override: bool = True,
        profile: dict,
        provider: str,
        model: str,
        key: str,
        base_url: str,
        provider_options: dict | None,
        structured_output: bool,
        context_length: int | None,
        cancel: threading.Event,
        kb_group: dict,
    ) -> None:
        """Worker body: stream the draft, then append/save/publish exactly once.

        ``question`` stays the frozen display/history text (the selected
        interviewer block for automatic requests); only an explicit manual
        override travels to the provider, otherwise the model infers the
        latest request from the frozen conversation in the same one call.
        """
        from analysis.interview import generate_interview_answer

        job_gen = int(job_id)

        def on_delta(preview: dict) -> None:
            try:
                with self._interview_lock:
                    if (
                        int(getattr(self, "_interview_job_gen", 0) or 0) != job_gen
                        or int(getattr(self, "_interview_job_id", 0) or 0) != job_gen
                    ):
                        return
                    if str(getattr(self, "_interview_session_id", "") or "") != session_id:
                        return
                    if cancel.is_set():
                        return
                    draft = {
                        "answer": str((preview or {}).get("answer") or ""),
                        "details": str((preview or {}).get("details") or ""),
                    }
                    self._interview_draft = draft
                    self._interview_emit_delta_locked()
            except Exception:  # noqa: BLE001 - previews must never kill the run
                log.debug("interview preview failed", exc_info=True)

        try:
            knowledge = self._interview_kb_resolve(kb_group, cancel)
            provider_question = question if question_override else ""
            result = generate_interview_answer(
                segments,
                profile,
                history,
                provider_question,
                provider=provider,
                model=model,
                api_key=key,
                base_url=base_url,
                provider_options=provider_options,
                max_prompt_chars=_INTERVIEW_MAX_PROMPT_CHARS,
                context_length=context_length,
                on_delta=on_delta,
                cancel=cancel,
                structured_output=structured_output,
                on_event=self._interview_kb_answer_events(kb_group, "", f"l{job_id}"),
                **({"knowledge": knowledge} if kb_group["kb"]["enabled"] else {}),
            )
        except _analysis_core.AnalysisCancelled:
            with self._interview_lock:
                if int(getattr(self, "_interview_job_gen", 0) or 0) != job_gen:
                    return
                # The cancel path already freed the slot and bumped the epoch;
                # reaching here with a matching gen means the event fired
                # without the handoff — retire quietly without publishing.
                self._interview_state = (
                    "ready" if getattr(self, "_interview_history", None) else "idle"
                )
                self._interview_job_id = 0
                self._interview_submitted_question = ""
                self._interview_draft = {"answer": "", "details": ""}
                self._interview_emit_delta_locked(force=True)
                self._interview_emit_session_locked()
            return
        except Exception as exc:  # noqa: BLE001 - honest provider/context error
            log.warning("interview generation failed: %s", exc)
            with self._interview_lock:
                if int(getattr(self, "_interview_job_gen", 0) or 0) != job_gen:
                    return
                if str(getattr(self, "_interview_session_id", "") or "") != session_id:
                    return
                if cancel.is_set():
                    self._interview_state = (
                        "ready" if getattr(self, "_interview_history", None) else "idle"
                    )
                    self._interview_job_id = 0
                    self._interview_submitted_question = ""
                    self._interview_draft = {"answer": "", "details": ""}
                    self._interview_emit_delta_locked(force=True)
                    self._interview_emit_session_locked()
                    return
                self._interview_state = "error"
                self._interview_error = _interview_error_for(exc)
                self._interview_job_id = 0
                self._interview_emit_session_locked()
            return

        with self._interview_lock:
            if int(getattr(self, "_interview_job_gen", 0) or 0) != job_gen:
                return
            if str(getattr(self, "_interview_session_id", "") or "") != session_id:
                return
            if cancel.is_set():
                self._interview_state = (
                    "ready" if getattr(self, "_interview_history", None) else "idle"
                )
                self._interview_job_id = 0
                self._interview_submitted_question = ""
                self._interview_draft = {"answer": "", "details": ""}
                self._interview_emit_delta_locked(force=True)
                self._interview_emit_session_locked()
                return
            if getattr(self, "_interview_state", "idle") != "running":
                return
            answer = str(result.get("answer") or "").strip()
            details = str(result.get("details") or "").strip()
            actual_model = str(result.get("model") or model or "")
            usage = result.get("usage")
            snapshot_end = 0.0
            for seg in segments:
                try:
                    snapshot_end = max(snapshot_end, float(getattr(seg, "end", 0.0) or 0.0))
                except (TypeError, ValueError):
                    continue
            self._interview_entry_seq = int(
                getattr(self, "_interview_entry_seq", 0) or 0
            ) + 1
            entry = {
                "id": f"{session_id}#{int(self._interview_entry_seq)}",
                "created_at": time.time(),
                "question": question,
                "answer": answer,
                "details": details,
                "model": actual_model,
                "model_name": self._interview_model_name(provider, actual_model),
                "provider": provider,
                "usage": copy.deepcopy(usage) if isinstance(usage, dict) else usage,
                "segments_count": len(segments),
                "snapshot_end": snapshot_end,
                "kb_files": self._interview_kb_history_files(kb_group, result),
            }
            resolved = str(result.get("resolved_question") or "").strip()
            if resolved:
                # The question the model answered labels the entry (BUG-034).
                entry["resolved_question"] = resolved
                entry["resolved_question_source"] = str(
                    result.get("resolved_question_source") or "model"
                )
            history_now = list(getattr(self, "_interview_history", None) or [])
            history_now.append(entry)
            self._interview_history = history_now
            self._interview_draft = {"answer": answer, "details": details}
            self._interview_state = "ready"
            self._interview_error = ""
            self._interview_job_id = 0
            self._interview_dirty = True
            # Generation and persistence stay visibly separate: a failed
            # sidecar write keeps the ready suggestion in RAM with a
            # retryable ``save_error`` instead of failing the answer.
            self._interview_save_locked(force=True)
            self._interview_emit_delta_locked(force=True)
            self._interview_emit_session_locked()

    def _interview_admit(
        self,
        *,
        segments: list,
        history: list,
        question: str,
        question_override: bool = True,
        profile: dict,
        kb_group: dict | None = None,
    ) -> dict:
        """Shared ask/retry admission; returns the bridge reply."""
        settings = getattr(self, "settings", None)
        provider = str(getattr(settings, "analysis_provider", "openrouter") or "openrouter")
        key, model, base_url, options, structured, context_length = (
            self._interview_provider_config(provider)
        )
        missing = self._interview_missing_key_error(provider, key, model, base_url)
        if missing is not None:
            self._interview_state = "error"
            self._interview_error = missing
            self._interview_job_id = 0
            return {
                "ok": False,
                "error": missing,
                "session": self._interview_emit_session_locked(),
            }
        if kb_group is None:
            self._interview_tier_request_id += 1
            kb_group = {"request_id": self._interview_tier_request_id,
                        "session_id": self._interview_session_id, "stem": self._interview_stem,
                        "segments": copy.deepcopy(segments), "history": copy.deepcopy(history),
                        "question": question, "question_override": question_override,
                        "profile": copy.deepcopy(profile)}
            self._interview_kb_freeze_locked(kb_group)
        self._interview_kb_legacy_group = kb_group
        job_id, cancel = self._interview_begin_job_locked(
            segments=segments,
            history=history,
            question=question,
            question_override=question_override,
            profile=profile,
            provider=provider,
            model=str(model or ""),
            key=str(key or ""),
            base_url=str(base_url or ""),
            provider_options=options,
            structured_output=structured,
            context_length=context_length,
        )
        session_id = str(getattr(self, "_interview_session_id", "") or "")
        stem = str(getattr(self, "_interview_stem", "") or "")
        snapshot = self._interview_snapshot_locked()
        # The in-flight snapshot is immutable: the worker closes over deep
        # copies, so live speech keeps updating the archive for the next
        # request without touching this job. A zero-arg closure keeps the
        # suite's Immediate/Deferred thread doubles working (they drop
        # kwargs) exactly like the analysis workers.
        job_segments = copy.deepcopy(segments)
        job_history = copy.deepcopy(history)
        job_profile = copy.deepcopy(profile)
        job_options = copy.deepcopy(options)

        def run() -> None:
            self._interview_run_job(
                job_id=job_id,
                session_id=session_id,
                stem=stem,
                segments=job_segments,
                history=job_history,
                question=question,
                question_override=question_override,
                profile=job_profile,
                provider=provider,
                model=str(model or ""),
                key=str(key or ""),
                base_url=str(base_url or ""),
                provider_options=job_options,
                structured_output=structured,
                context_length=context_length,
                cancel=cancel,
                kb_group=kb_group,
            )

        thread = threading.Thread(target=run, name="interview", daemon=True)
        self._interview_thread = thread
        thread.start()
        return {"ok": True, "session": snapshot, "job_id": job_id}

    def ask_interview_answer(
        self, question: str = "", tier: str = "", context: object = None
    ) -> dict:
        """Capture the full dialogue + frozen request mode and suggest an answer.

        An empty ``question`` answers the latest interviewer request from the
        full frozen conversation, including the current gray tail when present,
        in one provider call; only an explicitly typed clarification overrides
        it (bounded to 4,000 chars — a long interviewer turn never blocks the
        ordinary request). The
        selected interviewer block is still retained as the submitted/history
        text. New speech keeps flowing into the archive and only reaches the
        *next* request. A second press while running admits nothing (one
        request per press pair).

        ``tier`` (``"quick"``/``"full"``) selects the Ghost dual-tier engine:
        quick interrupts the previous pair and launches both tiers on one
        frozen snapshot (when ``interview_full_autostart`` is on, the default),
        full focuses the existing full slot or launches it; an empty ``tier``
        is the exact legacy single-slot request. The optional ``context``
        (action id, source, UI handler time, visible gray text) only feeds
        the Interview trace (INT-014); it never changes the frozen input.
        """
        clean_tier = str(tier or "").strip().lower()
        if clean_tier not in ("", "quick", "full"):
            return {"ok": False, "error": msg("ghost.invalidSetting")}
        if clean_tier in ("quick", "full"):
            return self._interview_tier_ask(question, clean_tier, context)
        self._interview_ensure()
        with self._interview_lock:
            settings = getattr(self, "settings", None)
            if not bool(getattr(settings, "interview_enabled", False)):
                return {
                    "ok": False,
                    "error": msg("error.interviewNotEnabled"),
                    "session": self._interview_snapshot_locked(),
                }
            if not getattr(self, "_interview_active", False) or not str(
                getattr(self, "_interview_session_id", "") or ""
            ):
                return {
                    "ok": False,
                    "error": msg("error.interviewNotRecording"),
                    "session": self._interview_snapshot_locked(),
                }
            if getattr(self, "_interview_state", "idle") == "running":
                return {
                    "ok": False,
                    "error": msg("error.waitCurrentOp"),
                    "session": self._interview_snapshot_locked(),
                }
            # Freeze committed speech and the current gray interviewer tail at
            # the click. The provisional line belongs only to this request.
            segments, live_question = self._interview_request_snapshot_locked()
            clean = str(question or "").strip()
            if clean:
                if len(clean) > _interview_core.MAX_QUESTION_CHARS:
                    self._interview_state = "error"
                    self._interview_error = msg("error.interviewQuestionTooLong")
                    return {
                        "ok": False,
                        "error": msg("error.interviewQuestionTooLong"),
                        "session": self._interview_emit_session_locked(),
                    }
                frozen = clean
                question_override = True
            else:
                frozen = live_question or str(
                    getattr(self, "_interview_question", "") or ""
                )
                if not frozen:
                    self._interview_state = "error"
                    self._interview_error = msg("error.interviewNoQuestion")
                    return {
                        "ok": False,
                        "error": msg("error.interviewNoQuestion"),
                        "session": self._interview_emit_session_locked(),
                    }
                question_override = False
            history = copy.deepcopy(getattr(self, "_interview_history", None) or [])
            profile = copy.deepcopy(
                getattr(self, "_interview_profile", None) or _default_profile()
            )
            return self._interview_admit(
                segments=segments, history=history, question=frozen,
                question_override=question_override, profile=profile,
            )

    def retry_interview_answer(self, tier: str = "", context: object = None) -> dict:
        """Re-run the frozen snapshot of the failed request (same speech/mode).

        ``tier`` retries that tier's frozen config/context; an empty ``tier``
        keeps the legacy single-slot retry unchanged.
        """
        clean_tier = str(tier or "").strip().lower()
        if clean_tier not in ("", "quick", "full"):
            return {"ok": False, "error": msg("ghost.invalidSetting")}
        if clean_tier in ("quick", "full"):
            return self._interview_tier_retry(clean_tier, context)
        self._interview_ensure()
        with self._interview_lock:
            if getattr(self, "_interview_state", "idle") == "running":
                return {
                    "ok": False,
                    "error": msg("error.waitCurrentOp"),
                    "session": self._interview_snapshot_locked(),
                }
            retry = copy.deepcopy(getattr(self, "_interview_retry", None))
            if not isinstance(retry, dict):
                return {
                    "ok": False,
                    "error": msg("error.interviewNothingToRetry"),
                    "session": self._interview_snapshot_locked(),
                }
            if str(retry.get("session_id") or "") != str(
                getattr(self, "_interview_session_id", "") or ""
            ):
                return {
                    "ok": False,
                    "error": msg("error.interviewSessionChanged"),
                    "session": self._interview_snapshot_locked(),
                }
            if not getattr(self, "_interview_active", False):
                return {
                    "ok": False,
                    "error": msg("error.interviewNotRecording"),
                    "session": self._interview_snapshot_locked(),
                }
            return self._interview_admit(
                segments=list(retry.get("segments") or []),
                history=list(retry.get("history") or []),
                question=str(retry.get("question") or ""),
                question_override=bool(retry.get("question_override", True)),
                profile=(
                    retry.get("profile")
                    if isinstance(retry.get("profile"), dict)
                    else _default_profile()
                ),
                kb_group=self._interview_kb_legacy_group,
            )

    def cancel_interview_answer(self, tier: str = "", context: object = None) -> dict:
        """Free the generation slot at once; history and capture survive.

        With no ``tier`` the legacy cancel runs exactly as before AND cancels
        any active tier jobs too (Stop/exit parity); a named ``tier`` cancels
        only that tier's job. A displayed ready draft is preserved (Ghost
        draft rule); the frozen retry snapshot survives either way.
        """
        clean_tier = str(tier or "").strip().lower()
        if clean_tier not in ("", "quick", "full"):
            return {"ok": False, "error": msg("ghost.invalidSetting")}
        if clean_tier in ("quick", "full"):
            return self._interview_tier_cancel(clean_tier, context)
        self._interview_ensure()
        with self._interview_lock:
            running = getattr(self, "_interview_state", "idle") == "running"
            if running:
                self._interview_job_gen = int(
                    getattr(self, "_interview_job_gen", 0) or 0
                ) + 1
                self._interview_state = (
                    "ready" if getattr(self, "_interview_history", None) else "idle"
                )
                self._interview_job_id = 0
                self._interview_submitted_question = ""
                self._interview_error = ""
                self._interview_draft = {"answer": "", "details": ""}
                self._interview_thread = None
            cancel = getattr(self, "_interview_cancel", None)
            if cancel is not None:
                cancel.set()
            self._interview_kb_cancel_press_locked((self._interview_kb_legacy_group or {}).get("kb"))
            tiers_cancelled = self._interview_tiers_cancel_all_locked()
            if running:
                self._interview_emit_delta_locked(force=True)
            if running or tiers_cancelled:
                snapshot = self._interview_emit_session_locked()
            else:
                snapshot = self._interview_snapshot_locked()
            return {
                "ok": True,
                "session": snapshot,
                "cancelled": bool(running or tiers_cancelled),
            }

    # ---------------------------------------------------------- history hooks
    def _interview_check_switch_for_load(self) -> dict | None:
        """Flush-or-refuse guard for opening another meeting; error or None."""
        self._interview_ensure()
        with self._interview_lock:
            blocked = self._interview_flush_for_switch_locked()
            if blocked is not None:
                return blocked
            # Opening another meeting invalidates any in-flight interview job
            # so a late answer can never attach to the wrong meeting. Both
            # tiers are cancelled here too; completed history stays in RAM.
            self._interview_tiers_cancel_all_locked()
            if self._interview_kb_session is not None:
                self._interview_kb_cancel_press_locked(self._interview_kb_session.active_press, "load")
            if getattr(self, "_interview_state", "idle") == "running":
                self._interview_job_gen = int(
                    getattr(self, "_interview_job_gen", 0) or 0
                ) + 1
                cancel = getattr(self, "_interview_cancel", None)
                if cancel is not None:
                    cancel.set()
                self._interview_state = (
                    "ready" if getattr(self, "_interview_history", None) else "idle"
                )
                self._interview_job_id = 0
                self._interview_submitted_question = ""
                self._interview_draft = {"answer": "", "details": ""}
                self._interview_thread = None
            return None

    def _interview_reset_viewing_locked(self) -> None:
        """Clear the viewed session, keeping enabled/prep config untouched."""
        self._interview_kb_reset_locked()
        self._interview_tiers_reset_locked()
        self._interview_session_id = ""
        self._interview_save_materials = True
        self._interview_stem = ""
        self._interview_active = False
        self._interview_profile = _default_profile()
        self._interview_preparation_ref = None
        self._interview_question = ""
        self._interview_submitted_question = ""
        self._interview_job_id = 0
        self._interview_draft = {"answer": "", "details": ""}
        self._interview_history = []
        self._interview_error = ""
        self._interview_save_error = ""
        self._interview_state = "idle"
        self._interview_segments = []
        self._interview_retry = None
        self._interview_last_save_at = 0.0
        self._interview_last_delta_at = 0.0
        self._interview_entry_seq = 0
        self._interview_dirty = False

    def _interview_restore_for_stem(self, stem: str) -> None:
        """Restore the read-only session for an opened meeting (best effort).

        Caller must hold ``_interview_lock``. A missing sidecar resets the
        viewing state; a malformed one warns and still opens the transcript.
        """
        from output import load_interview_session

        try:
            saved = load_interview_session(
                stem, out_dir=self._interview_out_dir()
            )
        except ValueError as exc:
            log.warning("interview sidecar ignored for %s: %s", stem, exc)
            self._interview_reset_viewing_locked()
            self._put("warn", msg("warn.interviewSidecarIgnored", message=str(exc)))
            self._interview_emit_session_locked()
            return
        except Exception as exc:  # noqa: BLE001 - never break meeting open
            log.warning("interview restore failed for %s: %s", stem, exc)
            self._interview_reset_viewing_locked()
            self._put("warn", msg("warn.interviewSidecarIgnored", message=str(exc)))
            self._interview_emit_session_locked()
            return
        if saved is None:
            self._interview_reset_viewing_locked()
            self._interview_emit_session_locked()
            return
        try:
            from transcribe.types import Segment as _Segment

            segments: list = []
            for item in saved.get("segments") or []:
                if isinstance(item, dict):
                    segments.append(_Segment(
                        start=float(item.get("start", 0.0) or 0.0),
                        end=float(item.get("end", 0.0) or 0.0),
                        text=str(item.get("text") or ""),
                        speaker=str(item.get("speaker") or "unknown"),
                        confidence=item.get("confidence"),
                        speaker_name=item.get("speaker_name"),
                        speaker_id=item.get("speaker_id"),
                        language=item.get("language"),
                    ))
            profile = saved.get("profile")
            try:
                frozen = _interview_core.normalize_profile(profile)
            except Exception:  # noqa: BLE001 - keep raw preparation read-only
                frozen = dict(profile) if isinstance(profile, dict) else _default_profile()
            history = [
                entry for entry in (saved.get("history") or [])
                if isinstance(entry, dict)
            ]
            # The restored meeting is read-only: tier slots and the frozen
            # group from the previous session must not survive into it.
            self._interview_kb_reset_locked()
            self._interview_tiers_reset_locked()
            self._interview_session_id = str(stem)
            self._interview_stem = str(stem)
            self._interview_active = False
            self._interview_profile = copy.deepcopy(frozen)
            ref = saved.get("preparation_profile")
            self._interview_preparation_ref = copy.deepcopy(ref) if isinstance(ref, dict) else None
            self._interview_segments = sorted(
                segments,
                key=lambda seg: (
                    float(getattr(seg, "start", 0.0) or 0.0),
                    float(getattr(seg, "end", 0.0) or 0.0),
                ),
            )
            try:
                self._interview_question = _interview_core.select_question(
                    self._interview_segments
                )
            except Exception:  # noqa: BLE001
                self._interview_question = ""
            self._interview_submitted_question = ""
            self._interview_job_id = 0
            self._interview_draft = {"answer": "", "details": ""}
            self._interview_history = copy.deepcopy(history)
            self._interview_error = ""
            self._interview_save_error = ""
            self._interview_state = "ready" if history else "idle"
            self._interview_retry = None
            self._interview_last_save_at = 0.0
            self._interview_last_delta_at = 0.0
            self._interview_entry_seq = len(history)
            self._interview_dirty = False
        except Exception as exc:  # noqa: BLE001 - malformed content degrades kindly
            log.warning("interview restore ignored for %s: %s", stem, exc)
            self._interview_reset_viewing_locked()
            self._put("warn", msg("warn.interviewSidecarIgnored", message=str(exc)))
        self._interview_emit_session_locked()

    def _interview_discard_for_deleted(self, stem: str) -> None:
        """Drop the RAM session after its meeting was deleted (success only)."""
        try:
            self._interview_ensure()
        except Exception:  # noqa: BLE001
            return
        with self._interview_lock:
            if str(stem or "") != str(
                getattr(self, "_interview_session_id", "") or ""
            ):
                return
            self._interview_job_gen = int(
                getattr(self, "_interview_job_gen", 0) or 0
            ) + 1
            cancel = getattr(self, "_interview_cancel", None)
            if cancel is not None:
                cancel.set()
            self._interview_thread = None
            self._interview_reset_viewing_locked()
            self._interview_emit_session_locked()

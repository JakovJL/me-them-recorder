"""Dual-tier interview answers: independent quick/full generation slots.

Ghost-mode press semantics (spec 2026-10-15 §5): one explicit quick press
freezes the committed conversation, current gray interviewer tail, profile,
and successful suggestion history ONCE and launches the quick and full worker; each
tier owns its own slot (state / job epoch / cancel event), its own provider
pair (primary + one reserve), and its own frozen retry snapshot. Both workers
consume the exact same frozen input regardless of completion order, so the
quick lead-in never depends on the full answer's timing and vice versa.

This mixin is inherited by ``InterviewMixin`` and shares ``_interview_lock``
with the legacy single-slot engine: the lock order documented in
``interview.py`` applies unchanged (``_interview_lock`` outermost,
``_output_lock`` nested for sidecar writes, never the reverse). Slot drafts
stream through ``interview_delta`` events carrying ``tier`` + ``request_id``;
session snapshots gain the additive ``tiers`` property. Legacy callers that
omit ``tier`` keep the old single-slot behavior untouched.

Explicit requests never clear a displayed ready draft: it stays visible until
new NONEMPTY content replaces it (an empty stream reset is ignored), while the
slot's ``request_id``/``job_id``/``attempt_id`` carry the new identity and
``draft_owner`` keeps saying which attempt the visible text belongs to, so the
UI labels an older text as previous instead of presenting it as the new
answer (BUG-036). Cancellation, Stop, a
new recording, loading another meeting, and exit invalidate in-flight tier
jobs through the cancel event plus the per-slot job epoch, so a late result
can never publish into the wrong state — completed history always survives.

User-visible failures reuse the locale-agnostic payloads of the legacy
engine (``_interview_error_for``); no API key ever enters a snapshot or the
saved sidecar.
"""
from __future__ import annotations

import contextlib
import copy
import logging
import math
import threading
import time
from pathlib import Path

from analysis import core as _analysis_core
from analysis import interview as _interview_core
from analysis.interview_prompts import CONTINUATION_MODES, DEFAULT_FULL_MODE, FULL_MODES
from gui.webapi._common import msg
from gui.webapi.interview_trace import InterviewTraceWriter, text_delta

log = logging.getLogger(__name__)

# Ghost tiers the bridge accepts on ask/retry/cancel (empty = legacy slot).
_TIER_NAMES = ("quick", "full")
# Providers every tier pair may use (the existing analysis transports).
_TIER_PROVIDERS = ("openrouter", "groq", "cerebras", "custom")
# Defensive bound for the persisted tier configuration (settings write).
_TIER_MAX_MODEL_CHARS = 200
# Mirror of ``interview._INTERVIEW_DELTA_MIN_INTERVAL`` used when the legacy
# module is unavailable (it always is in practice; this is a safe default).
_TIER_DELTA_MIN_INTERVAL = 0.25


def _tier_slot_default() -> dict:
    """One tier slot in its empty state (stable public shape).

    ``attempt_id`` names the slot's latest generation attempt and survives its
    completion (``job_id`` drops to 0). ``draft_owner`` says which request and
    attempt produced the displayed ``draft``: a new attempt never takes over
    an older text until its own first nonempty content arrives (BUG-036).
    ``draft_complete`` is true only for a finished answer; an error or cancel
    leaves a partial draft marked incomplete. ``lead`` (Full only) is the
    Quick answer the displayed draft continues: then ``draft.answer`` holds
    only the continuation; it belongs to the same owner as the draft.
    """
    return {
        "state": "idle",
        "phase": "",
        "job_id": 0,
        "request_id": 0,
        "attempt_id": "",
        "submitted_question": "",
        "resolved_question": "",
        "draft": {"answer": "", "details": ""},
        "draft_owner": {"request_id": 0, "attempt_id": ""},
        "lead": "",
        "draft_complete": False,
        "draft_version": 0,
        "error": "",
        "provider": "",
        "model": "",
        "fallback_used": False,
        "full_basis": None,
        "revises_quick": False,
    }


def _default_tiers_snapshot() -> dict:
    """The additive ``tiers`` snapshot property before any session exists."""
    return {
        "request_id": 0,
        "quick": _tier_slot_default(),
        "full": _tier_slot_default(),
    }


def _runtime_default() -> dict:
    """Mutable per-tier runtime (never serialized; holds the frozen retry)."""
    return {"cancel": None, "thread": None, "job": None}


def _normalize_tier(tier: object) -> str:
    clean = str(tier or "").strip().lower()
    return clean if clean in _TIER_NAMES else ""


# Action sources the trace accepts from the bridge ``context`` argument.
_TRACE_SOURCES = ("button", "hotkey", "keyboard", "panel")
# UI-only events ``note_interview_ui_event`` records (never generation).
_TRACE_UI_EVENTS = ("view", "open_full", "copy", "draft_applied")


def _trace_context(context: object) -> dict:
    """Sanitize the optional bridge ``context`` (trace-only metadata)."""
    if not isinstance(context, dict):
        return {}
    clean: dict = {}
    action_id = str(context.get("action_id") or "").strip()[:64]
    if action_id:
        clean["action_id"] = action_id
    source = str(context.get("source") or "").strip().lower()
    if source in _TRACE_SOURCES:
        clean["source"] = source
    for key in ("ui_ts", "handler_ts"):
        try:
            value = float(context.get(key))
        except (TypeError, ValueError):
            continue
        if math.isfinite(value):
            clean[key] = value
    for key in ("visible_tail", "visible_block"):
        value = context.get(key)
        if isinstance(value, str) and value.strip():
            clean[key] = value.strip()[: _interview_core.MAX_QUESTION_CHARS]
    return clean


def _tier_has_draft(slot: dict) -> bool:
    draft = slot.get("draft") if isinstance(slot.get("draft"), dict) else {}
    return bool(
        str(draft.get("answer") or "").strip()
        or str(draft.get("details") or "").strip()
    )


class InterviewTiersMixin:
    """Quick/full generation engine; mixed into ``InterviewMixin``.

    The mixin shares the interview lock and the legacy persistence/event
    helpers (``_interview_save_locked``, ``_interview_emit_session_locked``,
    ``_put``). It never touches the legacy single-slot fields, so both engines
    can be live at once without interference.
    """

    # ---------------------------------------------------------- field safety
    def _interview_tiers_ensure(self) -> None:
        """Create tier fields when missing (``WebApi.__new__`` fixtures)."""
        self.__dict__.setdefault("_interview_tier_group", None)
        self.__dict__.setdefault("_interview_tier_request_id", 0)
        self.__dict__.setdefault("_interview_tier_job_seq", 0)
        slots = getattr(self, "_interview_tier_slots", None)
        if not isinstance(slots, dict):
            self._interview_tier_slots = {
                tier: _tier_slot_default() for tier in _TIER_NAMES
            }
        else:
            for tier in _TIER_NAMES:
                if not isinstance(slots.get(tier), dict):
                    slots[tier] = _tier_slot_default()
        runtime = getattr(self, "_interview_tier_runtime", None)
        if not isinstance(runtime, dict):
            self._interview_tier_runtime = {
                tier: _runtime_default() for tier in _TIER_NAMES
            }
        else:
            for tier in _TIER_NAMES:
                if not isinstance(runtime.get(tier), dict):
                    runtime[tier] = _runtime_default()
        if not isinstance(getattr(self, "_interview_tier_delta_at", None), dict):
            self._interview_tier_delta_at = {}

    # ---------------------------------------------------------- trace (INT-014)
    def _interview_trace_writer(self) -> InterviewTraceWriter:
        """The session trace store (created lazily; one writer thread)."""
        writer = getattr(self, "_interview_trace_store", None)
        if writer is None:
            def append(stem: str, lines: list[str]) -> None:
                import output

                output.append_interview_trace(
                    stem, lines, out_dir=self._interview_trace_dir(stem)
                )

            def failed(_stem: str, _message: str) -> None:
                self._put("warn", msg("warn.interviewTraceSaveFailed"))

            writer = InterviewTraceWriter(append, on_failure=failed)
            self._interview_trace_store = writer
        return writer

    def _interview_trace_begin_locked(self) -> None:
        """Start the trace of the session just opened (Start hook)."""
        stem = str(getattr(self, "_interview_stem", "") or "")
        if not stem:
            return
        from config import APP_VERSION

        # The writer thread appends up to a second later; the directory is
        # fixed now, so a later change of ``config.OUTPUT_DIR`` (a finished
        # test restoring the real history directory) cannot move the trace.
        dirs = getattr(self, "_interview_trace_dirs", None)
        if dirs is None:
            dirs = self._interview_trace_dirs = {}
        dirs[stem] = self._interview_out_dir()
        self._interview_trace_writer().begin(
            stem,
            session_id=str(getattr(self, "_interview_session_id", "") or ""),
            persist=not self._interview_saving_disabled(),
            app_version=APP_VERSION,
        )
        self._interview_trace_drafts = {}

    def _interview_trace_record(
        self, event: dict, *, urgent: bool = False, stem: str = ""
    ) -> None:
        """Queue one trace event for the current (or given) session."""
        try:
            target = stem or str(
                getattr(self, "_interview_stem", "")
                or getattr(self, "_interview_session_id", "")
                or ""
            )
            if target:
                self._interview_trace_writer().record(target, event, urgent=urgent)
        except Exception:  # noqa: BLE001 - tracing must never break Interview
            log.debug("interview trace event failed", exc_info=True)

    def _interview_trace_forget(self, stem: object) -> None:
        """Meeting deletion: drop the trace so its file never reappears."""
        writer = getattr(self, "_interview_trace_store", None)
        if writer is not None:
            writer.forget(str(stem or ""))
        (getattr(self, "_interview_trace_dirs", None) or {}).pop(str(stem or ""), None)

    def _interview_trace_dir(self, stem: str) -> Path:
        """Directory the trace of ``stem`` was started in (writer thread)."""
        dirs = getattr(self, "_interview_trace_dirs", None) or {}
        return dirs.get(stem) or self._interview_out_dir()

    def _interview_trace_flush(self) -> bool:
        """Retry-saving path: append pending trace lines now."""
        writer = getattr(self, "_interview_trace_store", None)
        stem = str(getattr(self, "_interview_stem", "") or "")
        if writer is None or not stem:
            return True
        return writer.flush(stem)

    def _interview_trace_action_locked(
        self, action: str, tier: str, ctx: dict, result: str, **extra
    ) -> None:
        event = {"type": "action", "action": action, "tier": tier, "result": result}
        event.update(ctx)
        event.update({key: value for key, value in extra.items() if value is not None})
        event.setdefault("source", "bridge")
        self._interview_trace_record(event, urgent=True)

    def _interview_trace_draft_locked(self, tier: str, slot: dict) -> None:
        """One displayed draft version (suffix-only when it extends the last)."""
        drafts = getattr(self, "_interview_trace_drafts", None)
        if not isinstance(drafts, dict):
            drafts = {}
            self._interview_trace_drafts = drafts
        owner = slot.get("draft_owner") or {}
        attempt = str(owner.get("attempt_id") or "")
        previous = drafts.get(tier) or {}
        if previous.get("attempt_id") != attempt:
            previous = {"attempt_id": attempt}
        draft = slot.get("draft") or {}
        answer = str(draft.get("answer") or "")
        details = str(draft.get("details") or "")
        resolved = str(slot.get("resolved_question") or "")
        event: dict = {
            "type": "draft",
            "tier": tier,
            "request_id": int(owner.get("request_id") or 0),
            "attempt_id": attempt,
            "slot_attempt_id": str(slot.get("attempt_id") or ""),
            "version": int(slot.get("draft_version") or 0),
            "complete": bool(slot.get("draft_complete", False)),
            "continues_quick": bool(slot.get("lead")),
        }
        changed = False
        if answer != previous.get("answer", ""):
            event["answer"] = text_delta(previous.get("answer", ""), answer)
            changed = True
        if details != previous.get("details", ""):
            event["details"] = text_delta(previous.get("details", ""), details)
            changed = True
        if resolved != previous.get("resolved", ""):
            event["resolved_question"] = resolved
            changed = True
        if not changed and event["complete"] == previous.get("complete"):
            return
        drafts[tier] = {
            "attempt_id": attempt, "answer": answer, "details": details,
            "resolved": resolved, "complete": event["complete"],
        }
        self._interview_trace_record(event)

    def note_interview_ui_event(self, event: object = None) -> dict:
        """Record a UI-only Interview event in the trace (INT-014).

        Accepts ``{"type": "view"|"open_full"|"copy"|"draft_applied", ...}``
        with optional ``tier``, ``card``, ``mode``, ``attempt_id``,
        ``request_id``, ``version``, ``chars``, ``copied``, ``owner`` and
        ``ui_ts``. It never starts, retries or cancels a generation.
        """
        if not isinstance(event, dict):
            return {"ok": False}
        kind = str(event.get("type") or "")
        if kind not in _TRACE_UI_EVENTS:
            return {"ok": False}
        clean: dict = {"type": f"ui_{kind}"}
        for key in ("tier", "card", "mode", "attempt_id", "request_id"):
            value = event.get(key)
            if value is not None and str(value).strip():
                clean[key] = str(value).strip()[:64]
        for key in ("version", "chars"):
            try:
                clean[key] = int(event.get(key))
            except (TypeError, ValueError):
                pass
        if isinstance(event.get("copied"), bool):
            clean["copied"] = event["copied"]
        owner = event.get("owner")
        if isinstance(owner, dict):
            clean["owner"] = {
                "request_id": str(owner.get("request_id") or "")[:64],
                "attempt_id": str(owner.get("attempt_id") or "")[:64],
            }
        try:
            ui_ts = float(event.get("ui_ts"))
            if math.isfinite(ui_ts):
                clean["ui_ts"] = ui_ts
        except (TypeError, ValueError):
            pass
        self._interview_trace_record(clean, urgent=kind == "copy")
        return {"ok": True}

    # ---------------------------------------------------------- snapshots
    def _interview_tiers_snapshot_locked(self) -> dict:
        """Public ``tiers`` property; caller must hold ``_interview_lock``."""
        slots = getattr(self, "_interview_tier_slots", None)
        if not isinstance(slots, dict):
            return _default_tiers_snapshot()
        group = getattr(self, "_interview_tier_group", None)
        request_id = (
            int(group.get("request_id") or 0) if isinstance(group, dict) else 0
        )
        return {
            "request_id": request_id,
            "quick": copy.deepcopy(slots.get("quick") or _tier_slot_default()),
            "full": copy.deepcopy(slots.get("full") or _tier_slot_default()),
        }

    def _interview_tier_emit_delta_locked(
        self, tier: str, *, force: bool = False
    ) -> None:
        """Publish one tier draft; throttled per tier to the drawer budget."""
        interval = _TIER_DELTA_MIN_INTERVAL
        try:
            from gui.webapi import interview as _legacy

            interval = float(_legacy._INTERVIEW_DELTA_MIN_INTERVAL)
        except Exception:  # noqa: BLE001 - throttle is best-effort
            pass
        now = time.monotonic()
        stamps = getattr(self, "_interview_tier_delta_at", None)
        if not isinstance(stamps, dict):
            stamps = {}
            self._interview_tier_delta_at = stamps
        if not force and (now - float(stamps.get(tier, 0.0) or 0.0) < interval):
            return
        stamps[tier] = now
        slots = getattr(self, "_interview_tier_slots", None)
        slot = slots.get(tier) if isinstance(slots, dict) else None
        if not isinstance(slot, dict):
            return
        self._put("interview_delta", {
            "session_id": str(getattr(self, "_interview_session_id", "") or ""),
            "job_id": int(slot.get("job_id") or 0),
            "request_id": int(slot.get("request_id") or 0),
            "attempt_id": str(slot.get("attempt_id") or ""),
            "draft_version": int(slot.get("draft_version") or 0),
            "draft_owner": copy.deepcopy(
                slot.get("draft_owner") or {"request_id": 0, "attempt_id": ""}
            ),
            "draft_complete": bool(slot.get("draft_complete", False)),
            "resolved_question": str(slot.get("resolved_question") or ""),
            "lead": str(slot.get("lead") or ""),
            "tier": tier,
            "draft": copy.deepcopy(
                slot.get("draft") or {"answer": "", "details": ""}
            ),
        })
        # The trace follows exactly what was published to the UI.
        self._interview_trace_draft_locked(tier, slot)

    # ---------------------------------------------------------- lifecycle
    def _interview_tiers_cancel_all_locked(self, reason: str = "cancel_all") -> bool:
        """Cancel every active tier job; completed history is untouched."""
        cancelled = False
        for tier in _TIER_NAMES:
            if self._interview_tier_cancel_locked(tier, reason):
                cancelled = True
        return cancelled

    def _interview_tier_cancel_locked(self, tier: str, reason: str = "user") -> bool:
        """Cancel one tier job; True when a running slot retired.

        The frozen retry snapshot survives (retry after cancel is a legacy
        guarantee), the displayed draft survives (Ghost draft rule), and the
        slot's job epoch drops to zero so the stale worker cannot publish.
        """
        slots = getattr(self, "_interview_tier_slots", None)
        runtime_map = getattr(self, "_interview_tier_runtime", None)
        slot = slots.get(tier) if isinstance(slots, dict) else None
        runtime = runtime_map.get(tier) if isinstance(runtime_map, dict) else None
        if not isinstance(slot, dict) or not isinstance(runtime, dict):
            return False
        cancel = runtime.get("cancel")
        job = runtime.get("job") or {}
        group = job.get("group") or {}
        continuation = group.get("full_mode") in CONTINUATION_MODES
        if continuation and tier == "full" and reason == "user":
            group["full_user_cancelled"] = True
        if cancel is not None:
            cancel.set()
        running = str(slot.get("state") or "idle") == "running"
        if running:
            self._interview_trace_record({
                "type": "cancelled", "tier": tier, "reason": reason,
                "phase": str(slot.get("phase") or ""),
                "request_id": int(slot.get("request_id") or 0),
                "attempt_id": str(slot.get("attempt_id") or ""),
            }, urgent=True)
            slot["state"] = "ready" if _tier_has_draft(slot) else "idle"
            slot["phase"] = ""
            slot["job_id"] = 0
            slot["submitted_question"] = ""
        runtime["thread"] = None
        job = runtime.get("job") or {}
        if running and tier == "quick" and continuation:
            group["latest_quick_basis"] = None
            self._interview_tier_cancel_locked("full", reason="quick_cancelled")
        if not (tier == "full" and continuation and reason == "user" and job.get("wait_for_quick")):
            self._interview_kb_cancel_press_locked((job.get("group") or {}).get("kb"), reason)
        return running

    def _interview_tiers_reset_locked(self) -> None:
        """Drop every tier slot and the frozen group (session ended)."""
        self._interview_tiers_ensure()
        for tier in _TIER_NAMES:
            runtime = self._interview_tier_runtime[tier]
            cancel = runtime.get("cancel")
            if cancel is not None:
                cancel.set()
            self._interview_tier_runtime[tier] = _runtime_default()
            self._interview_tier_slots[tier] = _tier_slot_default()
        self._interview_tier_group = None
        self._interview_tier_delta_at = {}

    # ---------------------------------------------------------- configuration
    def _interview_tier_config(self, provider: str, model: str) -> dict:
        """Freeze one provider pair entry at admission (no secrets in logs).

        ``_interview_provider_config`` resolves the key/base URL/options from
        the existing analysis configuration; an explicitly configured model
        wins over the global per-provider default, and the context window is
        re-read for whichever model will actually receive the request.
        """
        key, default_model, base_url, options, structured, _ignored = (
            self._interview_provider_config(provider)
        )
        resolved_model = str(model or "").strip() or str(default_model or "")
        context_length = self._interview_context_length(provider, resolved_model)
        if provider == "openrouter":
            structured = self._interview_openrouter_structured(resolved_model)
        return {
            "provider": provider,
            "model": resolved_model,
            "key": str(key or ""),
            "base_url": str(base_url or ""),
            "options": copy.deepcopy(options) if isinstance(options, dict) else options,
            "structured": bool(structured),
            "context_length": context_length,
        }

    def _interview_tier_resolve_locked(
        self, tier: str, draft: dict | None = None,
    ) -> tuple[dict, dict | None]:
        """Resolve the tier's primary + reserve pair from settings.

        An empty (or unknown) primary provider/model inherits the current
        analysis configuration AT ADMISSION without switching the global
        provider; an empty fallback provider means "no reserve". The primary
        entry carries the tier's reasoning level (it applies to the reserve
        attempt too), frozen here so Retry keeps it.

        ``draft`` (``provider``, ``model``, ``fallback_provider``,
        ``fallback_model``, ``reasoning``) stands in for the saved values:
        the preparation check answers with the providers on screen, saved or
        not. Keys and base URLs still come from the saved configuration.
        """
        settings = getattr(self, "settings", None)

        def value(name: str) -> object:
            if draft is not None:
                return draft.get(name, "")
            return getattr(settings, f"interview_{tier}_{name}", "")

        reasoning = _interview_core.normalize_reasoning_level(value("reasoning"), tier)
        primary_provider = str(value("provider") or "").strip().lower()
        primary_model = str(value("model") or "").strip()
        if primary_provider not in _TIER_PROVIDERS:
            primary_provider = str(
                getattr(settings, "analysis_provider", "") or ""
            ).strip().lower()
            primary_model = ""
            if primary_provider not in _TIER_PROVIDERS:
                primary_provider = "openrouter"
        primary = self._interview_tier_config(primary_provider, primary_model)
        primary["reasoning"] = reasoning

        fallback_provider = str(value("fallback_provider") or "").strip().lower()
        fallback_model = str(value("fallback_model") or "").strip()
        fallback = None
        if fallback_provider:
            if fallback_provider in _TIER_PROVIDERS:
                fallback = self._interview_tier_config(
                    fallback_provider, fallback_model
                )
            else:
                log.warning(
                    "interview %s reserve provider %r is unknown; ignored",
                    tier,
                    fallback_provider,
                )
        return primary, fallback

    def set_interview_tier(
        self,
        tier: object,
        provider: object,
        model: object,
        fallback_provider: object = "",
        fallback_model: object = "",
        reasoning: object = None,
    ) -> dict:
        """Persist one tier's provider pair (additive; future asks only).

        Empty ``provider`` means "inherit the current analysis configuration
        at admission"; empty fallback fields mean "no reserve". ``reasoning``
        (``off``/``low``/``medium``/``high``) sets the tier's hidden-reasoning
        level; ``None`` or blank leaves it unchanged. Validation rejects unknown
        tiers/providers/levels instead of writing garbage, and a failed
        settings write rolls every written field back. A generation that is
        already running keeps the config it froze at admission.
        """
        self._interview_ensure()
        clean_tier = _normalize_tier(tier)
        if not clean_tier:
            return {
                "ok": False,
                "error": msg(
                    "error.unexpected", message=f"unknown interview tier: {tier!r}"
                ),
            }
        clean_provider = str(provider or "").strip().lower()
        clean_model = str(model or "").strip()
        clean_fallback_provider = str(fallback_provider or "").strip().lower()
        clean_fallback_model = str(fallback_model or "").strip()
        if clean_provider and clean_provider not in _TIER_PROVIDERS:
            return {
                "ok": False,
                "error": msg("error.unknownAnalysisProvider", value=clean_provider),
            }
        if clean_fallback_provider and clean_fallback_provider not in _TIER_PROVIDERS:
            return {
                "ok": False,
                "error": msg(
                    "error.unknownAnalysisProvider", value=clean_fallback_provider
                ),
            }
        clean_reasoning = str(reasoning or "").strip().lower() or None
        if clean_reasoning is not None:
            if clean_reasoning not in _interview_core.REASONING_LEVELS:
                return {
                    "ok": False,
                    "error": msg(
                        "error.unexpected",
                        message=f"unknown reasoning level: {reasoning!r}",
                    ),
                }
        if (
            len(clean_model) > _TIER_MAX_MODEL_CHARS
            or len(clean_fallback_model) > _TIER_MAX_MODEL_CHARS
        ):
            return {
                "ok": False,
                "error": msg(
                    "error.unexpected",
                    message=f"model id exceeds {_TIER_MAX_MODEL_CHARS} characters",
                ),
            }
        settings = getattr(self, "settings", None)
        if settings is None:
            return {
                "ok": False,
                "error": msg("error.unexpected", message="no settings"),
            }
        keys = (
            f"interview_{clean_tier}_provider",
            f"interview_{clean_tier}_model",
            f"interview_{clean_tier}_fallback_provider",
            f"interview_{clean_tier}_fallback_model",
        )
        values = (
            clean_provider,
            clean_model,
            clean_fallback_provider,
            clean_fallback_model,
        )
        if clean_reasoning is not None:
            keys += (f"interview_{clean_tier}_reasoning",)
            values += (clean_reasoning,)
        # Admission reads this pair under the same lock: a provider edit may
        # not expose a new provider with the previous provider's model/key.
        with self._interview_lock:
            previous = {key: getattr(settings, key, None) for key in keys}
            previous_present = {
                key: key in getattr(settings, "__dict__", {}) for key in keys
            }
            for key, value in zip(keys, values):
                setattr(settings, key, value)
            if not self._persist_settings():
                for key in keys:
                    if previous_present[key]:
                        setattr(settings, key, previous[key])
                    else:
                        with contextlib.suppress(AttributeError):
                            delattr(settings, key)
                return {"ok": False, "error": msg("warn.settingsSaveFailed")}
            self._put("settings", dict(zip(keys, values)))
            return {
                "ok": True, "tier": clean_tier,
                "settings": dict(zip(keys, values)),
                "provider": clean_provider, "model": clean_model,
                "fallback_provider": clean_fallback_provider,
                "fallback_model": clean_fallback_model,
            }

    # ---------------------------------------------------------- admission
    def _interview_tier_ask(
        self, question: object, tier: str, context: object = None
    ) -> dict:
        """One explicit quick/full press (``tier`` is already normalized).

        ``context`` is trace-only (INT-014): the press source, UI handler time
        and the gray text the UI showed. The frozen input is always the
        backend snapshot taken here, at admission.
        """
        self._interview_ensure()
        ctx = _trace_context(context)
        with self._interview_lock:
            settings = getattr(self, "settings", None)
            if not bool(getattr(settings, "interview_enabled", False)):
                return {
                    "ok": False,
                    "tier": tier,
                    "error": msg("error.interviewNotEnabled"),
                    "session": self._interview_snapshot_locked(),
                }
            if not getattr(self, "_interview_active", False) or not str(
                getattr(self, "_interview_session_id", "") or ""
            ):
                return {
                    "ok": False,
                    "tier": tier,
                    "error": msg("error.interviewNotRecording"),
                    "session": self._interview_snapshot_locked(),
                }
            # Freeze committed speech plus the current gray interviewer tail,
            # exactly like legacy admission. Only the committed portion is
            # written to the persistent archive.
            request_segments, live_question = (
                self._interview_request_snapshot_locked()
            )
            mode = self._interview_full_mode_locked()
            continuation = mode in CONTINUATION_MODES
            current_session = str(
                getattr(self, "_interview_session_id", "") or ""
            )
            group = getattr(self, "_interview_tier_group", None)
            if not isinstance(group, dict) or str(
                group.get("session_id") or ""
            ) != current_session:
                group = None

            if tier == "full" and continuation:
                # Full adds to the Quick on screen. With no Quick to add to,
                # the press falls through and runs Quick first.
                reply = self._interview_tier_continue_locked(group, ctx)
                if reply is not None:
                    return reply

            clean = str(question or "").strip()
            if clean:
                if len(clean) > _interview_core.MAX_QUESTION_CHARS:
                    return self._interview_tier_reject_locked(
                        tier, msg("error.interviewQuestionTooLong"), ctx
                    )
                frozen_question = clean
                question_override = True
            else:
                frozen_question = live_question or str(
                    getattr(self, "_interview_question", "") or ""
                )
                if not frozen_question:
                    return self._interview_tier_reject_locked(
                        tier, msg("error.interviewNoQuestion"), ctx
                    )
                question_override = False

            if tier == "full" and not continuation:
                # A separate Full is its own request on the current conversation.
                group = self._interview_tier_freeze_locked(
                    frozen_question, question_override, request_segments, ctx
                )
                primary, fallback = self._interview_tier_resolve_locked("full")
                job, cancel = self._interview_tier_begin_locked(
                    "full", group, primary, fallback,
                    basis_record={"source": "standalone", "reason": "full_only"},
                )
                self._interview_tier_start("full", job, cancel)
                self._interview_trace_action_locked(
                    "full", "full", ctx, "new_request",
                    request_id=int(group.get("request_id") or 0),
                    attempt_id=str(job.get("attempt_id") or ""),
                    waits_for_quick=False,
                )
                return {
                    "ok": True,
                    "tier": "full",
                    "request_id": int(group.get("request_id") or 0),
                    "job_id": int(job["job_id"]),
                    "session": self._interview_snapshot_locked(),
                }

            # A Quick press, or a Full press with no Quick to continue: replace
            # the previous pair, freeze the input ONCE and run Quick. A Full
            # that follows stays queued on the same snapshot until Quick is done.
            self._interview_tiers_cancel_all_locked("new_request")
            group = self._interview_tier_freeze_locked(
                frozen_question, question_override, request_segments, ctx
            )
            wanted = ["quick"]
            if tier == "full" or mode == "auto_continue":
                wanted.append("full")
            elif continuation and self._interview_tier_slots["full"].get("state") == "error":
                # An error about the previous Quick says nothing about this one.
                self._interview_tier_slots["full"].update({"state": "idle", "phase": "", "error": ""})
            started: dict[str, int] = {}
            attempts: dict[str, str] = {}
            # Resolve both routes before either job is admitted.
            routes = {name: self._interview_tier_resolve_locked(name) for name in wanted}
            jobs = {}
            for name in wanted:
                primary, fallback = routes[name]
                job, cancel = self._interview_tier_begin_locked(
                    name, group, primary, fallback,
                    wait_for_quick=(name == "full"),
                    full_follows=(name == "quick" and continuation),
                )
                started[name] = int(job["job_id"])
                attempts[name] = str(job.get("attempt_id") or "")
                jobs[name] = (job, cancel)
            self._interview_tier_start("quick", *jobs["quick"])
            self._interview_trace_action_locked(
                tier, tier, ctx, "new_request",
                request_id=int(group.get("request_id") or 0),
                attempt_ids=attempts,
            )
            return {
                "ok": True,
                "tier": tier,
                "request_id": int(group.get("request_id") or 0),
                "jobs": {
                    "quick": int(started.get("quick") or 0),
                    "full": int(started.get("full") or 0),
                },
                "session": self._interview_snapshot_locked(),
            }

    def _interview_full_mode_locked(self) -> str:
        """How Full works for this session: the frozen preparation decides."""
        mode = (getattr(self, "_interview_profile", None) or {}).get("full_mode")
        return str(mode) if mode in FULL_MODES else DEFAULT_FULL_MODE

    def _interview_tier_continue_locked(self, group: dict | None, ctx: dict) -> dict | None:
        """One Full press that adds to the Quick on screen.

        Returns None when there is no Quick to add to (never run, failed or
        cancelled); the caller then runs Quick first with this Full queued.
        """
        if group is None:
            return None
        full_slot = self._interview_tier_slots["full"]
        quick_slot = self._interview_tier_slots["quick"]
        request_id = int(group.get("request_id") or 0)
        latest = group.get("latest_quick_basis")
        has_quick = isinstance(latest, dict) and bool(latest.get("answer"))
        quick_running = (
            str(quick_slot.get("state") or "idle") == "running"
            and int(quick_slot.get("request_id") or 0) == request_id
        )
        if not has_quick and not quick_running:
            return None
        if has_quick:
            state = str(full_slot.get("state") or "idle")
            # A cancelled Full keeps its partial text but is not an answer.
            finished = state == "ready" and bool(full_slot.get("draft_complete")) and (
                (full_slot.get("draft_owner") or {}).get("attempt_id") == full_slot.get("attempt_id")
            )
            already_there = (
                int(full_slot.get("request_id") or 0) == request_id
                and (full_slot.get("full_basis") or {}).get("quick_attempt_id") == latest.get("attempt_id")
                and (state in ("running", "error") or finished)
            )
        else:
            queued = self._interview_tier_runtime["full"].get("job") or {}
            already_there = (
                queued.get("group") is group and bool(queued.get("wait_for_quick"))
                and str(full_slot.get("state") or "idle") == "running"
            )
        if already_there:
            # Focus the Full that belongs to this Quick; never start a third job.
            self._interview_trace_action_locked(
                "full", "full", ctx, "focused", request_id=request_id,
                attempt_id=str(full_slot.get("attempt_id") or ""),
            )
            return {
                "ok": True,
                "tier": "full",
                "focused": True,
                "request_id": request_id,
                "job_id": int(full_slot.get("job_id") or 0),
                "session": self._interview_snapshot_locked(),
            }
        group["full_user_cancelled"] = False
        primary, fallback = self._interview_tier_resolve_locked("full")
        job, cancel = self._interview_tier_begin_locked(
            "full", group, primary, fallback,
            wait_for_quick=not has_quick,
            basis=(
                {key: str(latest.get(key) or "") for key in ("resolved_question", "answer", "details")}
                if has_quick else None
            ),
            basis_record=(
                {"source": "quick", "quick_attempt_id": latest["attempt_id"]} if has_quick else None
            ),
        )
        if has_quick:
            self._interview_tier_start("full", job, cancel)
        self._interview_trace_action_locked(
            "full", "full", ctx, "new_request", request_id=request_id,
            attempt_id=str(job.get("attempt_id") or ""), waits_for_quick=not has_quick,
        )
        return {
            "ok": True,
            "tier": "full",
            "request_id": request_id,
            "job_id": int(job["job_id"]),
            "session": self._interview_snapshot_locked(),
        }

    def _interview_tier_reject_locked(
        self, tier: str, payload: dict, ctx: dict | None = None
    ) -> dict:
        """Surface an admission refusal on the pressed tier's slot."""
        self._interview_trace_action_locked(
            tier, tier, ctx or {}, "rejected",
            error=payload.get("key") if isinstance(payload, dict) else str(payload),
        )
        slot = self._interview_tier_slots[tier]
        slot["state"] = "error"
        slot["phase"] = ""
        slot["error"] = payload
        slot["job_id"] = 0
        return {
            "ok": False,
            "tier": tier,
            "error": payload,
            "session": self._interview_emit_session_locked(),
        }

    def _interview_tier_freeze_locked(
        self,
        question: str,
        question_override: bool,
        segments: list | None = None,
        ctx: dict | None = None,
    ) -> dict:
        """Freeze the shared group input ONCE for one explicit request.

        Both workers deep-copy from this snapshot, so the quick answer and the
        full answer see identical committed speech, any provisional interviewer
        tail, history, and preparation no matter when each one starts or finishes.
        """
        self._interview_tier_request_id = int(
            getattr(self, "_interview_tier_request_id", 0) or 0
        ) + 1
        group = {
            "request_id": self._interview_tier_request_id,
            "session_id": str(getattr(self, "_interview_session_id", "") or ""),
            "stem": str(getattr(self, "_interview_stem", "") or ""),
            "segments": copy.deepcopy(
                segments if isinstance(segments, list)
                else (getattr(self, "_interview_segments", None) or [])
            ),
            "history": copy.deepcopy(
                getattr(self, "_interview_history", None) or []
            ),
            "question": str(question or ""),
            "question_override": bool(question_override),
            "profile": copy.deepcopy(
                getattr(self, "_interview_profile", None) or {}
            ),
            # How Full works for this press, and the Quick a Full may add to.
            "full_mode": self._interview_full_mode_locked(),
            "latest_quick_basis": None,
            "full_user_cancelled": False,
        }
        self._interview_tier_group = group
        self._interview_kb_freeze_locked(group)
        self._interview_trace_admission_locked(group, ctx or {})
        return group

    def _interview_trace_admission_locked(self, group: dict, ctx: dict) -> None:
        """What one press froze: focus, gray tail, clarification, archive edge."""
        segments = group.get("segments") or []
        focus = _interview_core.select_focus(list(segments))
        snapshot_end = 0.0
        committed = 0
        tail_start = None
        for seg in segments:
            if bool(getattr(seg, "provisional", False)):
                tail_start = getattr(seg, "source_start", getattr(seg, "start", None))
                continue
            committed += 1
            try:
                snapshot_end = max(snapshot_end, float(getattr(seg, "end", 0.0) or 0.0))
            except (TypeError, ValueError):
                continue
        event = {
            "type": "admission",
            "request_id": int(group.get("request_id") or 0),
            "focus": {
                "interviewer": focus.interviewer,
                "tail": focus.tail,
                "related": focus.related,
                "hint": focus.hint,
            },
            "clarification": (
                str(group.get("question") or "")
                if group.get("question_override") else ""
            ),
            "segments_count": committed,
            "snapshot_end": round(snapshot_end, 3),
            "tail_start": tail_start,
            "history_count": len(group.get("history") or []),
        }
        for key in ("visible_tail", "visible_block", "ui_ts", "handler_ts", "action_id", "source"):
            if key in ctx:
                event[key] = ctx[key]
        self._interview_trace_record(event, urgent=True)

    def _interview_tier_quick_completed_locked(self, job: dict, result: dict | None) -> None:
        """Record how Quick ended and start the Full queued behind it, without a timer."""
        if job.get("tier") != "quick":
            return
        group = job.get("group") or {}
        if group.get("full_mode") not in CONTINUATION_MODES:
            return
        answer = str((result or {}).get("answer") or "").strip()
        latest = None
        if answer:
            latest = {key: str((result or {}).get(key) or "") for key in ("resolved_question", "answer", "details")}
            latest["attempt_id"] = str(job.get("attempt_id") or "")
        group["latest_quick_basis"] = latest
        if group.get("full_user_cancelled"):
            return
        runtime = self._interview_tier_runtime["full"]
        full_job = runtime.get("job") or {}
        slot = self._interview_tier_slots["full"]
        if full_job.get("group") is not group or not full_job.get("wait_for_quick"):
            return
        if not latest:
            self._interview_tier_finish_error_locked(
                "full", int(full_job["job_id"]), int(full_job["request_id"]),
                str(full_job["session_id"]), runtime["cancel"],
                _interview_core.InterviewContextError(
                    "Quick must finish successfully before Full.", message_key="ghost.fullAfterQuickError",
                ),
            )
            return
        full_job["basis"] = {key: latest[key] for key in ("resolved_question", "answer", "details")}
        full_job["basis_record"] = {"source": "quick", "quick_attempt_id": latest["attempt_id"]}
        full_job["wait_for_quick"] = False
        slot["phase"] = "generating"
        slot["full_basis"] = copy.deepcopy(full_job["basis_record"])
        self._interview_trace_record({
            "type": "full_decision", "tier": "full", "request_id": full_job["request_id"],
            "attempt_id": full_job["attempt_id"], **full_job["basis_record"],
        }, urgent=True)
        self._interview_emit_session_locked()
        self._interview_tier_start("full", full_job, runtime["cancel"])

    def _interview_tier_begin_locked(
        self,
        tier: str,
        group: dict,
        primary: dict,
        fallback: dict | None,
        *,
        wait_for_quick: bool = False,
        basis: dict | None = None,
        basis_record: dict | None = None,
        full_follows: bool = False,
    ) -> tuple[dict, threading.Event]:
        """Admit one tier job; caller must hold ``_interview_lock``.

        A previous job of the same tier is invalidated first (its cancel is
        set; its epoch can no longer publish). The displayed draft is
        deliberately preserved — the new job replaces it on its first
        nonempty content. ``group`` is the frozen press (or, for Retry, the
        previous job, which carries the same frozen fields and a reference to
        its press). ``wait_for_quick`` admits a Full in ``phase=
        "waiting_quick"``; ``basis``/``basis_record`` replay a decided basis.
        ``full_follows`` marks a Quick that a Full will continue, so the prompt
        uses the format's text for the start of the answer.
        """
        runtime = self._interview_tier_runtime[tier]
        previous_cancel = runtime.get("cancel")
        if previous_cancel is not None:
            previous_cancel.set()
        self._interview_tier_job_seq = int(
            getattr(self, "_interview_tier_job_seq", 0) or 0
        ) + 1
        job_id = int(self._interview_tier_job_seq)
        cancel = threading.Event()
        job = {
            "tier": tier,
            "job_id": job_id,
            "request_id": int(group.get("request_id") or 0),
            "session_id": str(group.get("session_id") or ""),
            "stem": str(group.get("stem") or ""),
            "segments": copy.deepcopy(group.get("segments") or []),
            "history": copy.deepcopy(group.get("history") or []),
            "question": str(group.get("question") or ""),
            "question_override": bool(group.get("question_override", False)),
            "profile": copy.deepcopy(group.get("profile") or {}),
            "primary": copy.deepcopy(primary),
            "fallback": copy.deepcopy(fallback) if fallback else None,
            # The live press (Event + Quick outcome), shared by reference.
            "group": group.get("group") if isinstance(group.get("group"), dict) else group,
            "wait_for_quick": bool(wait_for_quick),
            "basis": copy.deepcopy(basis) if isinstance(basis, dict) else None,
            "basis_record": (
                copy.deepcopy(basis_record) if isinstance(basis_record, dict) else None
            ),
            "full_follows": bool(full_follows) and tier == "quick",
        }
        runtime["cancel"] = cancel
        runtime["thread"] = None
        runtime["job"] = job

        job["attempt_id"] = f"{tier[0]}{job_id}"
        slot = self._interview_tier_slots[tier]
        slot["state"] = "running"
        slot["phase"] = "waiting_quick" if wait_for_quick else "generating"
        slot["job_id"] = job_id
        slot["request_id"] = job["request_id"]
        slot["attempt_id"] = job["attempt_id"]
        slot["submitted_question"] = job["question"]
        slot["resolved_question"] = ""
        slot["error"] = ""
        slot["provider"] = str(primary.get("provider") or "")
        slot["model"] = str(primary.get("model") or "")
        slot["fallback_used"] = False
        slot["full_basis"] = copy.deepcopy(job["basis_record"])
        slot["revises_quick"] = False
        # ``draft``/``draft_owner`` stay with the previous attempt until this
        # one streams its first nonempty content.
        self._interview_emit_session_locked()
        return job, cancel

    def _interview_tier_start(
        self, tier: str, job: dict, cancel: threading.Event
    ) -> None:
        """Launch the worker; caller must hold ``_interview_lock``.

        A zero-arg closure keeps the suite's Immediate/Deferred thread
        doubles working (they drop kwargs), exactly like the legacy engine.
        """

        def run() -> None:
            self._interview_tier_run(job, cancel)

        thread = threading.Thread(
            target=run, name=f"interview-{tier}", daemon=True
        )
        runtime = self._interview_tier_runtime[tier]
        runtime["thread"] = thread
        thread.start()

    def _interview_tier_publishable_locked(
        self, tier: str, job_id: int, request_id: int, session_id: str
    ) -> bool:
        """Session/epoch guard shared by every tier publication path."""
        runtime_map = getattr(self, "_interview_tier_runtime", None)
        runtime = runtime_map.get(tier) if isinstance(runtime_map, dict) else None
        if not isinstance(runtime, dict):
            return False
        frozen = runtime.get("job")
        if not isinstance(frozen, dict):
            return False
        if int(frozen.get("job_id") or 0) != int(job_id):
            return False
        if int(frozen.get("request_id") or 0) != int(request_id):
            return False
        if str(frozen.get("session_id") or "") != str(session_id):
            return False
        if str(getattr(self, "_interview_session_id", "") or "") != str(session_id):
            return False
        slots = getattr(self, "_interview_tier_slots", None)
        slot = slots.get(tier) if isinstance(slots, dict) else None
        if not isinstance(slot, dict):
            return False
        if int(slot.get("job_id") or 0) != int(job_id):
            return False
        return True

    @staticmethod
    def _interview_tier_take_draft_locked(
        slot: dict, job: dict, draft: dict, *, complete: bool, lead: str = ""
    ) -> None:
        """Make ``job``'s text the displayed draft and record its owner.

        ``lead`` is the Quick answer this draft continues (empty otherwise).
        """
        slot["draft"] = {
            "answer": str(draft.get("answer") or ""),
            "details": str(draft.get("details") or ""),
        }
        slot["lead"] = str(lead or "")
        slot["draft_owner"] = {
            "request_id": int(job.get("request_id") or 0),
            "attempt_id": str(job.get("attempt_id") or ""),
        }
        slot["draft_complete"] = bool(complete)
        slot["draft_version"] = int(slot.get("draft_version") or 0) + 1

    # ---------------------------------------------------------- workers
    def _interview_tier_run(self, job: dict, cancel: threading.Event) -> None:
        """Worker body: stream the tier draft, append/save/publish once."""
        from analysis.interview import generate_interview_answer

        tier = str(job.get("tier") or "")
        job_id = int(job.get("job_id") or 0)
        request_id = int(job.get("request_id") or 0)
        session_id = str(job.get("session_id") or "")
        group = job["group"]
        try:
            knowledge = self._interview_kb_resolve(group, cancel)
        except _analysis_core.AnalysisCancelled:
            self._interview_tier_retire_cancelled_locked(tier, job_id, request_id, session_id)
            return
        # A Full with a Quick basis writes only a new story after it; the
        # Quick text is shown as its lead.
        basis = job.get("basis") if tier == "full" else None
        lead = str(basis.get("answer") or "").strip() if isinstance(basis, dict) else ""

        def on_delta(preview: object) -> None:
            try:
                payload = preview if isinstance(preview, dict) else {}
                answer = str(payload.get("answer") or "")
                details = str(payload.get("details") or "")
                resolved = " ".join(
                    str(payload.get("resolved_question") or "").split()
                )[:_interview_core.MAX_RESOLVED_QUESTION_CHARS]
                if not answer and not details and not resolved:
                    # An empty stream reset never wipes a displayed draft.
                    return
                with self._interview_lock:
                    if cancel.is_set():
                        return
                    if not self._interview_tier_publishable_locked(
                        tier, job_id, request_id, session_id
                    ):
                        return
                    slot = self._interview_tier_slots[tier]
                    changed = False
                    # The understood question streams first; it belongs to
                    # this attempt even while an older draft is still shown.
                    if resolved and slot.get("resolved_question") != resolved:
                        slot["resolved_question"] = resolved
                        changed = True
                    owner = slot.get("draft_owner") or {}
                    if (answer or details) and not (
                        owner.get("attempt_id") == job.get("attempt_id")
                        and slot["draft"] == {"answer": answer, "details": details}
                    ):
                        self._interview_tier_take_draft_locked(
                            slot, job, {"answer": answer, "details": details},
                            complete=False, lead=lead,
                        )
                        changed = True
                    if changed:
                        self._interview_tier_emit_delta_locked(tier)
            except Exception:  # noqa: BLE001 - previews must never kill the run
                log.debug("interview tier preview failed", exc_info=True)

        primary = job.get("primary") if isinstance(job.get("primary"), dict) else {}
        fallback = (
            job.get("fallback") if isinstance(job.get("fallback"), dict) else None
        )
        provider_question = (
            str(job.get("question") or "")
            if bool(job.get("question_override", False))
            else ""
        )
        attempt_id = str(job.get("attempt_id") or "")
        on_event = self._interview_kb_answer_events(group, tier, attempt_id, job=job)

        try:
            result = generate_interview_answer(
                job.get("segments") or [],
                job.get("profile") or {},
                job.get("history") or [],
                provider_question,
                provider=str(primary.get("provider") or ""),
                model=str(primary.get("model") or ""),
                api_key=str(primary.get("key") or ""),
                base_url=str(primary.get("base_url") or ""),
                provider_options=primary.get("options"),
                max_prompt_chars=_interview_core.DEFAULT_MAX_PROMPT_CHARS,
                context_length=primary.get("context_length"),
                on_delta=on_delta,
                cancel=cancel,
                structured_output=bool(primary.get("structured", True)),
                tier=tier,
                fallback_provider=str((fallback or {}).get("provider") or ""),
                fallback_model=str((fallback or {}).get("model") or ""),
                fallback_api_key=str((fallback or {}).get("key") or ""),
                fallback_base_url=str((fallback or {}).get("base_url") or ""),
                fallback_provider_options=(fallback or {}).get("options"),
                fallback_structured_output=bool(
                    (fallback or {}).get("structured", True)
                ),
                fallback_context_length=(fallback or {}).get("context_length"),
                basis=job.get("basis") if tier == "full" else None,
                on_event=on_event,
                full_follows=bool(job.get("full_follows")) if tier == "quick" else False,
                reasoning=str(primary.get("reasoning") or ""),
                **({"knowledge": knowledge} if group["kb"]["enabled"] else {}),
            )
        except _analysis_core.AnalysisCancelled:
            self._interview_tier_retire_cancelled_locked(
                tier, job_id, request_id, session_id
            )
            return
        except Exception as exc:  # noqa: BLE001 - honest provider/context error
            self._interview_tier_finish_error_locked(
                tier, job_id, request_id, session_id, cancel, exc
            )
            return
        self._interview_tier_finish_success_locked(tier, job, result)

    def _interview_tier_retire_cancelled_locked(
        self, tier: str, job_id: int, request_id: int, session_id: str
    ) -> None:
        """Retire a cancelled worker quietly (cancel already freed the slot)."""
        with self._interview_lock:
            if not self._interview_tier_publishable_locked(
                tier, job_id, request_id, session_id
            ):
                return
            slot = self._interview_tier_slots[tier]
            self._interview_trace_record({
                "type": "cancelled", "tier": tier, "reason": "worker",
                "request_id": request_id, "attempt_id": str(slot.get("attempt_id") or ""),
            }, urgent=True)
            slot["state"] = "ready" if _tier_has_draft(slot) else "idle"
            slot["phase"] = ""
            slot["job_id"] = 0
            slot["submitted_question"] = ""
            self._interview_tier_quick_completed_locked(self._interview_tier_runtime[tier].get("job") or {}, None)
            self._interview_emit_session_locked()

    def _interview_tier_finish_success_locked(
        self, tier: str, job: dict, result: dict
    ) -> None:
        """Append the finished tier suggestion to history and publish it."""
        job_id = int(job.get("job_id") or 0)
        request_id = int(job.get("request_id") or 0)
        session_id = str(job.get("session_id") or "")
        with self._interview_lock:
            if not self._interview_tier_publishable_locked(
                tier, job_id, request_id, session_id
            ):
                return
            runtime = self._interview_tier_runtime[tier]
            cancel = runtime.get("cancel")
            if cancel is not None and cancel.is_set():
                self._interview_tier_retire_cancelled_locked(
                    tier, job_id, request_id, session_id
                )
                return
            slot = self._interview_tier_slots[tier]
            if str(slot.get("state") or "idle") != "running":
                return
            answer = str(result.get("answer") or "").strip()
            details = str(result.get("details") or "").strip()
            basis = job.get("basis") if tier == "full" else None
            lead = (
                str(basis.get("answer") or "").strip()
                if isinstance(basis, dict) else ""
            )
            # The model wrote only a new story after Quick (empty when nothing
            # fits): the app joins them so history, export and copy carry the
            # whole spoken answer. A blank line keeps Quick's bullet list from
            # swallowing the story's first sentence.
            continuation = answer if lead else ""
            joined = f"{lead}\n\n{continuation}".strip() if lead else answer
            primary = (
                job.get("primary") if isinstance(job.get("primary"), dict) else {}
            )
            actual_provider = str(
                result.get("provider") or primary.get("provider") or ""
            )
            actual_model = str(result.get("model") or primary.get("model") or "")
            fallback_used = bool(result.get("fallback_used", False))
            usage = result.get("usage")
            segments = (
                job.get("segments") if isinstance(job.get("segments"), list) else []
            )
            snapshot_end = 0.0
            for seg in segments:
                try:
                    snapshot_end = max(
                        snapshot_end, float(getattr(seg, "end", 0.0) or 0.0)
                    )
                except (TypeError, ValueError):
                    continue
            self._interview_entry_seq = int(
                getattr(self, "_interview_entry_seq", 0) or 0
            ) + 1
            entry = {
                "id": f"{session_id}#{int(self._interview_entry_seq)}",
                "created_at": time.time(),
                "question": str(job.get("question") or ""),
                "answer": joined,
                "details": details,
                "model": actual_model,
                "model_name": self._interview_model_name(
                    actual_provider, actual_model
                ),
                "provider": actual_provider,
                "usage": copy.deepcopy(usage) if isinstance(usage, dict) else usage,
                "segments_count": len(segments),
                "snapshot_end": snapshot_end,
                "tier": tier,
                "request_id": request_id,
                "attempt_id": str(job.get("attempt_id") or ""),
                "fallback_used": fallback_used,
                "kb_files": self._interview_kb_history_files(job["group"], result),
            }
            resolved = str(result.get("resolved_question") or "").strip()
            if resolved:
                entry["resolved_question"] = resolved
                entry["resolved_question_source"] = str(
                    result.get("resolved_question_source") or "model"
                )
            basis = job.get("basis_record")
            if isinstance(basis, dict):
                entry["full_basis"] = copy.deepcopy(basis)
            if lead:
                entry["continuation"] = continuation
            history_now = list(getattr(self, "_interview_history", None) or [])
            history_now.append(entry)
            self._interview_history = history_now
            self._interview_tier_take_draft_locked(
                slot, job, {"answer": answer, "details": details}, complete=True,
                lead=lead,
            )
            slot["resolved_question"] = resolved
            self._interview_trace_record({
                "type": "finish", "tier": tier, "request_id": request_id,
                "attempt_id": str(job.get("attempt_id") or ""),
                "resolved_question": resolved,
                "resolved_question_source": entry.get("resolved_question_source", ""),
                "answer": joined, "details": details,
                "continuation": continuation,
                "continues_quick": bool(lead),
                "provider": actual_provider, "model": actual_model,
                "fallback_used": fallback_used, "usage": usage,
                "history_id": entry["id"],
            }, urgent=True, stem=str(job.get("stem") or session_id))
            slot["state"] = "ready"
            slot["phase"] = ""
            slot["error"] = ""
            slot["job_id"] = 0
            slot["provider"] = actual_provider
            slot["model"] = actual_model
            slot["fallback_used"] = fallback_used
            self._interview_dirty = True
            # Generation and persistence stay visibly separate: a failed
            # sidecar write keeps the ready suggestion in RAM with a
            # retryable ``save_error`` instead of failing the answer.
            self._interview_save_locked(force=True)
            self._interview_tier_emit_delta_locked(tier, force=True)
            self._interview_emit_session_locked()
            self._interview_tier_quick_completed_locked(job, result)

    def _interview_tier_finish_error_locked(
        self,
        tier: str,
        job_id: int,
        request_id: int,
        session_id: str,
        cancel: threading.Event,
        exc: Exception,
    ) -> None:
        """Surface an honest tier error; partial drafts and Retry survive."""
        from gui.webapi.interview import _interview_error_for

        log.warning("interview %s generation failed: %s", tier, exc)
        with self._interview_lock:
            if not self._interview_tier_publishable_locked(
                tier, job_id, request_id, session_id
            ):
                return
            if cancel.is_set():
                self._interview_tier_retire_cancelled_locked(
                    tier, job_id, request_id, session_id
                )
                return
            slot = self._interview_tier_slots[tier]
            slot["state"] = "error"
            slot["phase"] = ""
            slot["error"] = _interview_error_for(exc)
            slot["job_id"] = 0
            self._interview_trace_record({
                "type": "error", "tier": tier, "request_id": request_id,
                "attempt_id": str(slot.get("attempt_id") or ""),
                "error": copy.deepcopy(slot["error"]),
                "partial": _tier_has_draft(slot) and (
                    (slot.get("draft_owner") or {}).get("attempt_id")
                    == slot.get("attempt_id")
                ),
            }, urgent=True)
            self._interview_tier_quick_completed_locked(self._interview_tier_runtime[tier].get("job") or {}, None)
            self._interview_emit_session_locked()

    # ---------------------------------------------------------- retry/cancel
    def _interview_tier_retry(self, tier: str, context: object = None) -> dict:
        """Re-run the tier's frozen snapshot/context/config."""
        self._interview_ensure()
        ctx = _trace_context(context)
        with self._interview_lock:
            reply = self._interview_tier_retry_locked(tier)
            if reply.get("ok"):
                self._interview_trace_action_locked(
                    "retry", tier, ctx, "retried",
                    request_id=int(self._interview_tier_slots[tier].get("request_id") or 0),
                    attempt_id=str(self._interview_tier_slots[tier].get("attempt_id") or ""),
                )
            else:
                error = reply.get("error")
                self._interview_trace_action_locked(
                    "retry", tier, ctx, "rejected",
                    error=error.get("key") if isinstance(error, dict) else str(error or ""),
                )
            return reply

    def _interview_tier_retry_locked(self, tier: str, *, queue_full: bool = False) -> dict:
        """Retry admission; caller must hold ``_interview_lock``.

        ``queue_full`` puts a Full behind the repeated Quick even when Full
        normally waits for a press: the user asked for it through Full's Retry.
        """
        slot = self._interview_tier_slots[tier]
        if str(slot.get("state") or "idle") == "running":
            return {
                "ok": False,
                "tier": tier,
                "error": msg("error.waitCurrentOp"),
                "session": self._interview_snapshot_locked(),
            }
        runtime = self._interview_tier_runtime[tier]
        frozen = runtime.get("job")
        if not isinstance(frozen, dict):
            return {
                "ok": False,
                "tier": tier,
                "error": msg("error.interviewNothingToRetry"),
                "session": self._interview_snapshot_locked(),
            }
        if str(frozen.get("session_id") or "") != str(
            getattr(self, "_interview_session_id", "") or ""
        ):
            return {
                "ok": False,
                "tier": tier,
                "error": msg("error.interviewSessionChanged"),
                "session": self._interview_snapshot_locked(),
            }
        if not getattr(self, "_interview_active", False):
            return {
                "ok": False,
                "tier": tier,
                "error": msg("error.interviewNotRecording"),
                "session": self._interview_snapshot_locked(),
            }
        # The frozen job carries the group fields verbatim, so it serves
        # as the retry's input snapshot; request identity stays, the job
        # epoch is new. A Full replays its decided basis (Quick's answer
        # or none for a separate answer).
        primary = (
            frozen.get("primary")
            if isinstance(frozen.get("primary"), dict)
            else {}
        )
        fallback = (
            frozen.get("fallback")
            if isinstance(frozen.get("fallback"), dict)
            else None
        )
        group = frozen.get("group") or {}
        mode = group.get("full_mode")
        continuation = mode in CONTINUATION_MODES
        if continuation and tier == "full":
            latest = group.get("latest_quick_basis")
            if not latest:
                # Nothing to add to yet: repeat Quick with this Full behind it.
                return self._interview_tier_retry_locked("quick", queue_full=True)
            group["full_user_cancelled"] = False
            if (frozen.get("basis_record") or {}).get("quick_attempt_id") != latest.get("attempt_id"):
                frozen["basis"] = {key: latest[key] for key in ("resolved_question", "answer", "details")}
                frozen["basis_record"] = {"source": "quick", "quick_attempt_id": latest["attempt_id"]}
            frozen["wait_for_quick"] = False
        if continuation and tier == "quick":
            group["latest_quick_basis"] = None
            self._interview_tier_cancel_locked("full", reason="quick_retry")
            self._interview_tier_slots["full"]["state"] = "idle"
            if queue_full:
                group["full_user_cancelled"] = False
            if (mode == "auto_continue" or queue_full) and not group.get("full_user_cancelled"):
                previous = self._interview_tier_runtime["full"].get("job") or {}
                if previous.get("group") is group:
                    self._interview_tier_begin_locked(
                        "full", previous, previous.get("primary") or {}, previous.get("fallback"),
                        wait_for_quick=True,
                    )
        job, cancel = self._interview_tier_begin_locked(
            tier, frozen, primary, fallback,
            wait_for_quick=tier == "full" and bool(frozen.get("wait_for_quick")),
            basis=frozen.get("basis"),
            basis_record=frozen.get("basis_record"),
            full_follows=continuation and bool(frozen.get("full_follows")),
        )
        self._interview_tier_start(tier, job, cancel)
        return {
            "ok": True,
            "tier": tier,
            "job_id": int(job["job_id"]),
            "session": self._interview_snapshot_locked(),
        }

    def _interview_tier_cancel(self, tier: str, context: object = None) -> dict:
        """Cancel the named tier; completed history and drafts survive."""
        self._interview_ensure()
        ctx = _trace_context(context)
        with self._interview_lock:
            cancelled = self._interview_tier_cancel_locked(tier)
            self._interview_trace_action_locked(
                "cancel", tier, ctx, "cancelled" if cancelled else "noop",
                request_id=int(self._interview_tier_slots[tier].get("request_id") or 0),
            )
            if cancelled:
                snapshot = self._interview_emit_session_locked()
            else:
                snapshot = self._interview_snapshot_locked()
            return {
                "ok": True,
                "tier": tier,
                "session": snapshot,
                "cancelled": bool(cancelled),
            }

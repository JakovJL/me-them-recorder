"""Dual-tier interview answers: independent quick/full generation slots.

Ghost-mode press semantics (spec 2026-10-15 §5): one explicit quick press
freezes the committed conversation, the profile, and the successful suggestion
history ONCE and launches the quick and the full worker concurrently; each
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
slot's ``request_id``/``job_id`` carry the new identity. Cancellation, Stop, a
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
import threading
import time

from analysis import core as _analysis_core
from analysis import interview as _interview_core
from gui.webapi._common import msg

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
    """One tier slot in its empty state (stable public shape)."""
    return {
        "state": "idle",
        "job_id": 0,
        "request_id": 0,
        "submitted_question": "",
        "draft": {"answer": "", "details": ""},
        "error": "",
        "provider": "",
        "model": "",
        "fallback_used": False,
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
            "tier": tier,
            "draft": copy.deepcopy(
                slot.get("draft") or {"answer": "", "details": ""}
            ),
        })

    # ---------------------------------------------------------- lifecycle
    def _interview_tiers_cancel_all_locked(self) -> bool:
        """Cancel every active tier job; completed history is untouched."""
        cancelled = False
        for tier in _TIER_NAMES:
            if self._interview_tier_cancel_locked(tier):
                cancelled = True
        return cancelled

    def _interview_tier_cancel_locked(self, tier: str) -> bool:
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
        if cancel is not None:
            cancel.set()
        running = str(slot.get("state") or "idle") == "running"
        if running:
            slot["state"] = "ready" if _tier_has_draft(slot) else "idle"
            slot["job_id"] = 0
            slot["submitted_question"] = ""
        runtime["thread"] = None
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

    def _interview_tier_resolve_locked(self, tier: str) -> tuple[dict, dict | None]:
        """Resolve the tier's primary + reserve pair from settings.

        An empty (or unknown) primary provider/model inherits the current
        analysis configuration AT ADMISSION without switching the global
        provider; an empty fallback provider means "no reserve".
        """
        settings = getattr(self, "settings", None)
        primary_provider = str(
            getattr(settings, f"interview_{tier}_provider", "") or ""
        ).strip().lower()
        primary_model = str(
            getattr(settings, f"interview_{tier}_model", "") or ""
        ).strip()
        if primary_provider not in _TIER_PROVIDERS:
            primary_provider = str(
                getattr(settings, "analysis_provider", "") or ""
            ).strip().lower()
            primary_model = ""
            if primary_provider not in _TIER_PROVIDERS:
                primary_provider = "openrouter"
        primary = self._interview_tier_config(primary_provider, primary_model)

        fallback_provider = str(
            getattr(settings, f"interview_{tier}_fallback_provider", "") or ""
        ).strip().lower()
        fallback_model = str(
            getattr(settings, f"interview_{tier}_fallback_model", "") or ""
        ).strip()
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
    ) -> dict:
        """Persist one tier's provider pair (additive; future asks only).

        Empty ``provider`` means "inherit the current analysis configuration
        at admission"; empty fallback fields mean "no reserve". Validation
        rejects unknown tiers/providers instead of writing garbage, and a
        failed settings write rolls the four fields back. A generation that
        is already running keeps the config it froze at admission.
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
    def _interview_tier_ask(self, question: object, tier: str) -> dict:
        """One explicit quick/full press (``tier`` is already normalized)."""
        self._interview_ensure()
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
            # Freeze the committed live buffer at the click, exactly like the
            # legacy admission: the live lock is released before any save or
            # publication, and a pending archive callback cannot race this.
            live_lock = getattr(self, "_live_segments_lock", None)
            if live_lock is not None:
                with live_lock:
                    committed = copy.deepcopy(
                        getattr(self, "_live_segments", None) or []
                    )
                if committed:
                    self._interview_archive_locked(committed)
            clean = str(question or "").strip()
            if clean:
                if len(clean) > _interview_core.MAX_QUESTION_CHARS:
                    return self._interview_tier_reject_locked(
                        tier, msg("error.interviewQuestionTooLong")
                    )
                frozen_question = clean
                question_override = True
            else:
                frozen_question = str(getattr(self, "_interview_question", "") or "")
                if not frozen_question:
                    return self._interview_tier_reject_locked(
                        tier, msg("error.interviewNoQuestion")
                    )
                question_override = False

            current_session = str(
                getattr(self, "_interview_session_id", "") or ""
            )
            group = getattr(self, "_interview_tier_group", None)
            if not isinstance(group, dict) or str(
                group.get("session_id") or ""
            ) != current_session:
                group = None
            autostart = bool(getattr(settings, "interview_full_autostart", True))

            if tier == "full":
                full_slot = self._interview_tier_slots["full"]
                if (group is not None and autostart
                        and int(full_slot.get("request_id") or 0) == int(group.get("request_id") or 0)
                        and str(full_slot.get("state") or "idle") != "idle"):
                    # Autostart already ran the full tier for this press:
                    # focus/return its snapshot and never start a third job.
                    return {
                        "ok": True,
                        "tier": "full",
                        "focused": True,
                        "request_id": int(group.get("request_id") or 0),
                        "job_id": int(
                            self._interview_tier_slots["full"].get("job_id") or 0
                        ),
                        "session": self._interview_snapshot_locked(),
                    }
                # Without autostart, every Full press is an explicit request
                # on the current conversation, including repeated Full-only
                # use. Only the auto-started pair shares Quick's old snapshot.
                if group is None or not autostart:
                    group = self._interview_tier_freeze_locked(
                        frozen_question, question_override
                    )
                primary, fallback = self._interview_tier_resolve_locked("full")
                job, cancel = self._interview_tier_begin_locked(
                    "full", group, primary, fallback
                )
                self._interview_tier_start("full", job, cancel)
                return {
                    "ok": True,
                    "tier": "full",
                    "request_id": int(group.get("request_id") or 0),
                    "job_id": int(job["job_id"]),
                    "session": self._interview_snapshot_locked(),
                }

            # Quick press: interrupt the previous pair, freeze the input ONCE,
            # then launch the quick and (with autostart) the full worker on
            # the exact same frozen snapshot.
            self._interview_tiers_cancel_all_locked()
            group = self._interview_tier_freeze_locked(
                frozen_question, question_override
            )
            wanted = ["quick"] + (["full"] if autostart else [])
            started: dict[str, int] = {}
            for name in wanted:
                primary, fallback = self._interview_tier_resolve_locked(name)
                job, cancel = self._interview_tier_begin_locked(
                    name, group, primary, fallback
                )
                started[name] = int(job["job_id"])
                self._interview_tier_start(name, job, cancel)
            return {
                "ok": True,
                "tier": "quick",
                "request_id": int(group.get("request_id") or 0),
                "jobs": {
                    "quick": int(started.get("quick") or 0),
                    "full": int(started.get("full") or 0),
                },
                "session": self._interview_snapshot_locked(),
            }

    def _interview_tier_reject_locked(self, tier: str, payload: dict) -> dict:
        """Surface an admission refusal on the pressed tier's slot."""
        slot = self._interview_tier_slots[tier]
        slot["state"] = "error"
        slot["error"] = payload
        slot["job_id"] = 0
        return {
            "ok": False,
            "tier": tier,
            "error": payload,
            "session": self._interview_emit_session_locked(),
        }

    def _interview_tier_freeze_locked(
        self, question: str, question_override: bool
    ) -> dict:
        """Freeze the shared group input ONCE for one explicit request.

        Both workers deep-copy from this snapshot, so the quick answer and the
        full answer see identical speech, history, and preparation no matter
        when each one starts or finishes.
        """
        self._interview_tier_request_id = int(
            getattr(self, "_interview_tier_request_id", 0) or 0
        ) + 1
        group = {
            "request_id": self._interview_tier_request_id,
            "session_id": str(getattr(self, "_interview_session_id", "") or ""),
            "stem": str(getattr(self, "_interview_stem", "") or ""),
            "segments": copy.deepcopy(
                getattr(self, "_interview_segments", None) or []
            ),
            "history": copy.deepcopy(
                getattr(self, "_interview_history", None) or []
            ),
            "question": str(question or ""),
            "question_override": bool(question_override),
            "profile": copy.deepcopy(
                getattr(self, "_interview_profile", None) or {}
            ),
        }
        self._interview_tier_group = group
        return group

    def _interview_tier_begin_locked(
        self, tier: str, group: dict, primary: dict, fallback: dict | None
    ) -> tuple[dict, threading.Event]:
        """Admit one tier job; caller must hold ``_interview_lock``.

        A previous job of the same tier is invalidated first (its cancel is
        set; its epoch can no longer publish). The displayed draft is
        deliberately preserved — the new job replaces it on its first
        nonempty content.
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
        }
        runtime["cancel"] = cancel
        runtime["thread"] = None
        runtime["job"] = job

        slot = self._interview_tier_slots[tier]
        slot["state"] = "running"
        slot["job_id"] = job_id
        slot["request_id"] = job["request_id"]
        slot["submitted_question"] = job["question"]
        slot["error"] = ""
        slot["provider"] = str(primary.get("provider") or "")
        slot["model"] = str(primary.get("model") or "")
        slot["fallback_used"] = False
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

    # ---------------------------------------------------------- workers
    def _interview_tier_run(self, job: dict, cancel: threading.Event) -> None:
        """Worker body: stream the tier draft, append/save/publish once."""
        from analysis.interview import generate_interview_answer

        tier = str(job.get("tier") or "")
        job_id = int(job.get("job_id") or 0)
        request_id = int(job.get("request_id") or 0)
        session_id = str(job.get("session_id") or "")

        def on_delta(preview: object) -> None:
            try:
                payload = preview if isinstance(preview, dict) else {}
                answer = str(payload.get("answer") or "")
                details = str(payload.get("details") or "")
                if not answer and not details:
                    # An empty stream reset never wipes a displayed draft.
                    return
                with self._interview_lock:
                    if cancel.is_set():
                        return
                    if not self._interview_tier_publishable_locked(
                        tier, job_id, request_id, session_id
                    ):
                        return
                    self._interview_tier_slots[tier]["draft"] = {
                        "answer": answer,
                        "details": details,
                    }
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
            slot["state"] = "ready" if _tier_has_draft(slot) else "idle"
            slot["job_id"] = 0
            slot["submitted_question"] = ""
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
                "answer": answer,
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
                "fallback_used": fallback_used,
            }
            history_now = list(getattr(self, "_interview_history", None) or [])
            history_now.append(entry)
            self._interview_history = history_now
            slot["draft"] = {"answer": answer, "details": details}
            slot["state"] = "ready"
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
            slot["error"] = _interview_error_for(exc)
            slot["job_id"] = 0
            self._interview_emit_session_locked()

    # ---------------------------------------------------------- retry/cancel
    def _interview_tier_retry(self, tier: str) -> dict:
        """Re-run the tier's frozen snapshot/context/config."""
        self._interview_ensure()
        with self._interview_lock:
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
            # epoch is new.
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
            job, cancel = self._interview_tier_begin_locked(
                tier, frozen, primary, fallback
            )
            self._interview_tier_start(tier, job, cancel)
            return {
                "ok": True,
                "tier": tier,
                "job_id": int(job["job_id"]),
                "session": self._interview_snapshot_locked(),
            }

    def _interview_tier_cancel(self, tier: str) -> dict:
        """Cancel the named tier; completed history and drafts survive."""
        self._interview_ensure()
        with self._interview_lock:
            cancelled = self._interview_tier_cancel_locked(tier)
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

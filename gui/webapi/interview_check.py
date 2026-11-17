"""Trial answers for the preparation dialog.

One sample question goes through the same Quick and Full requests a live
press sends, with the preparation exactly as it is on screen (saved or not),
outside any recording session. The providers may come with the call too, so
an unsaved choice of provider or model is what answers. Nothing is stored: no
history entry, no sidecar, no trace. The call blocks its bridge thread until both answers are
ready, so the dialog asks one question at a time and shows each result as it
arrives.
"""
from __future__ import annotations

import logging
import threading
import time

from analysis import core as _analysis_core
from analysis import interview as _interview_core
from analysis import knowledge as _knowledge_core
from analysis.interview_prompts import (
    CONTINUATION_MODES, format_exists, normalize_user_formats, resolve_format_texts,
)
from gui.webapi._common import msg
from transcribe.types import Segment

log = logging.getLogger(__name__)

# The sample question is spoken by the interviewer at the start of an empty
# conversation: long enough to be a committed turn, no earlier context.
_QUESTION_SECONDS = 3.0


class InterviewCheckMixin:
    """``check_interview_preparation`` / ``cancel_interview_check``."""

    def _interview_check_ensure(self) -> None:
        self.__dict__.setdefault("_interview_check_lock", threading.Lock())
        self.__dict__.setdefault("_interview_check_cancel", None)

    def check_interview_preparation(
        self, profile: object, formats: object = None, question: object = "",
        routes: object = None,
    ) -> dict:
        """Answer one sample question with the given preparation.

        ``profile`` is the dialog draft; its ``format_texts``, when present,
        are the five format texts as edited on screen. ``formats`` is the
        draft library of own formats (``None`` keeps the saved one).
        ``routes`` is ``{"quick": {...}, "full": {...}}`` with the provider
        fields of ``set_interview_tier`` (``provider``, ``model``,
        ``fallback_provider``, ``fallback_model``, ``reasoning``) as they are
        on screen; ``None`` or a missing tier uses the saved one. Replies
        ``{ok, question, quick, full, kb_files}`` where ``quick``/``full`` are
        ``{answer, details, resolved_question, seconds, provider, model,
        fallback_used}`` or ``{error}``; ``full`` also says ``continues``
        (its answer is only what follows Quick) and may be ``None`` when Quick
        failed. ``kb_files`` lists the knowledge files only when a successful
        answer carried them. A stopped check replies
        ``{ok: True, cancelled: True}``.
        """
        self._interview_ensure()
        self._interview_check_ensure()
        if (
            getattr(self, "session", None) is not None
            or getattr(self, "_saving_recording", False)
        ):
            return {"ok": False, "error": msg("error.interviewCheckRecording")}
        if not self._interview_check_lock.acquire(blocking=False):
            return {"ok": False, "error": msg("error.interviewCheckBusy")}
        # Published before any other work, so a Stop pressed right after
        # Check finds the event of this run.
        cancel = threading.Event()
        self._interview_check_cancel = cancel
        try:
            return self._interview_check_run(profile, formats, question, cancel, routes)
        except _analysis_core.AnalysisCancelled:
            return {"ok": True, "cancelled": True}
        finally:
            self._interview_check_cancel = None
            self._interview_check_lock.release()

    def _interview_check_run(
        self, profile: object, formats: object, question: object, cancel: threading.Event,
        routes: object = None,
    ) -> dict:
        from gui.webapi.interview import _interview_error_for

        drafts = self._interview_check_routes(routes)
        if drafts is None:
            return {"ok": False, "error": msg("ghost.invalidSetting")}

        settings = getattr(self, "settings", None)
        try:
            library = (
                list(getattr(settings, "interview_answer_formats", None) or [])
                if formats is None else normalize_user_formats(formats)
            )
        except ValueError:
            return {"ok": False, "error": msg("error.interviewFormatInvalid")}
        try:
            normalized = _interview_core.normalize_profile(profile)
        except _interview_core.InterviewContextError as exc:
            return {"ok": False, "error": _interview_error_for(exc)}
        except Exception as exc:  # noqa: BLE001 - untrusted input shape
            return {"ok": False, "error": msg("error.unexpected", message=str(exc))}
        if "format_texts" not in normalized:
            if not format_exists(normalized["answer_format"], library):
                return {"ok": False, "error": msg("error.interviewFormatInvalid")}
            normalized["format_texts"] = resolve_format_texts(normalized["answer_format"], library)
        text = question.strip() if isinstance(question, str) else ""
        if not text:
            return {"ok": False, "error": msg("error.interviewNoQuestion")}
        if len(text) > _interview_core.MAX_QUESTION_CHARS:
            return {"ok": False, "error": msg("error.interviewQuestionTooLong")}

        with self._interview_lock:
            quick_route = self._interview_tier_resolve_locked("quick", drafts.get("quick"))
            full_route = self._interview_tier_resolve_locked("full", drafts.get("full"))
        for primary, fallback in (quick_route, full_route):
            missing = self._interview_check_missing(primary, fallback)
            if missing is not None:
                return {"ok": False, "error": missing}
        segments = [Segment(0.0, _QUESTION_SECONDS, text, speaker="them")]
        knowledge = self._interview_check_knowledge(segments, quick_route, cancel)
        continuing = normalized["full_mode"] in CONTINUATION_MODES
        quick = self._interview_check_tier(
            "quick", segments, normalized, quick_route, knowledge, cancel,
            full_follows=continuing,
        )
        full = None
        if "error" not in quick:
            basis = {
                "resolved_question": quick["resolved_question"],
                "answer": quick["answer"], "details": quick["details"],
            } if continuing else None
            full = self._interview_check_tier(
                "full", segments, normalized, full_route, knowledge, cancel, basis=basis,
            )
            full["continues"] = continuing
        # Only files a successful answer really carried: a failed request or
        # a prompt-budget drop used none.
        sent = any((part or {}).pop("knowledge_sent", False) for part in (quick, full))
        return {
            "ok": True, "question": text, "quick": quick, "full": full,
            "kb_files": [item["path"] for item in knowledge] if sent else [],
        }

    def cancel_interview_check(self) -> dict:
        """Stop the running check, if any; its call replies ``cancelled``."""
        self._interview_check_ensure()
        cancel = self._interview_check_cancel
        if cancel is not None:
            cancel.set()
        return {"ok": True}

    @staticmethod
    def _interview_check_routes(routes: object) -> dict | None:
        """The on-screen provider choice per tier; ``None`` when it is not valid.

        The same rules as ``set_interview_tier``: a known provider or blank,
        a bounded model id, a known reasoning level or blank.
        """
        from gui.webapi.interview_tiers import _TIER_MAX_MODEL_CHARS, _TIER_PROVIDERS

        if routes is None:
            return {}
        if not isinstance(routes, dict):
            return None
        drafts = {}
        for tier in ("quick", "full"):
            raw = routes.get(tier)
            if raw is None:
                continue
            if not isinstance(raw, dict):
                return None
            draft = {}
            for name in ("provider", "model", "fallback_provider", "fallback_model", "reasoning"):
                item = raw.get(name, "")
                if item is None:
                    item = ""
                if not isinstance(item, str):
                    return None
                draft[name] = item.strip()
            for name in ("provider", "fallback_provider", "reasoning"):
                draft[name] = draft[name].lower()
            if any(draft[name] and draft[name] not in _TIER_PROVIDERS
                   for name in ("provider", "fallback_provider")):
                return None
            if any(len(draft[name]) > _TIER_MAX_MODEL_CHARS for name in ("model", "fallback_model")):
                return None
            if draft["reasoning"] and draft["reasoning"] not in _interview_core.REASONING_LEVELS:
                return None
            drafts[tier] = draft
        return drafts

    def _interview_check_missing(self, primary: dict, fallback: dict | None) -> dict | None:
        """The key/config problem of a route with no usable provider."""
        problem = self._interview_missing_key_error(
            primary["provider"], primary["key"], primary["model"], primary["base_url"],
        )
        if problem is None or fallback is None:
            return problem
        reserve = self._interview_missing_key_error(
            fallback["provider"], fallback["key"], fallback["model"], fallback["base_url"],
        )
        return problem if reserve is not None else None

    def _interview_check_knowledge(
        self, segments: list, route: tuple, cancel: threading.Event,
    ) -> list[dict]:
        """Files the selector picks for the question; a broken base adds none."""
        folder = getattr(getattr(self, "settings", None), "interview_knowledge_dir", "")
        if not isinstance(folder, str) or not folder.strip():
            return []
        primary, fallback = route
        try:
            store = _knowledge_core.KnowledgeStore(folder)
            index = store.load_index()
            if index.status != "ok":
                return []
            selection = _knowledge_core.select_files(
                index, clarification="", focus=_interview_core.select_focus(segments),
                recent=[], primary=primary, fallback=fallback, cancel=cancel,
            )
            if cancel.is_set():
                raise _analysis_core.AnalysisCancelled()
            if selection.status != "ok":
                return []
            entries = {entry.id: entry for entry in index.entries if entry.id is not None}
            files = []
            for number in selection.selected:
                entry = entries.get(number)
                content = store.read(entry) if entry is not None else None
                if isinstance(content, _knowledge_core.FileContent):
                    files.append({"path": content.path, "title": entry.title, "content": content.content})
            return files
        except _analysis_core.AnalysisCancelled:
            raise
        except Exception:  # noqa: BLE001 - the check still answers without files
            log.debug("interview check: knowledge unavailable", exc_info=True)
            return []

    def _interview_check_tier(
        self, tier: str, segments: list, profile: dict, route: tuple, knowledge: list[dict],
        cancel: threading.Event, *, basis: dict | None = None, full_follows: bool = False,
    ) -> dict:
        from gui.webapi.interview import _interview_error_for

        primary, fallback = route
        started = time.monotonic()
        try:
            result = _interview_core.generate_interview_answer(
                segments, profile, [], "",
                provider=str(primary.get("provider") or ""),
                model=str(primary.get("model") or ""),
                api_key=str(primary.get("key") or ""),
                base_url=str(primary.get("base_url") or ""),
                provider_options=primary.get("options"),
                max_prompt_chars=_interview_core.DEFAULT_MAX_PROMPT_CHARS,
                context_length=primary.get("context_length"),
                cancel=cancel,
                structured_output=bool(primary.get("structured", True)),
                tier=tier,
                fallback_provider=str((fallback or {}).get("provider") or ""),
                fallback_model=str((fallback or {}).get("model") or ""),
                fallback_api_key=str((fallback or {}).get("key") or ""),
                fallback_base_url=str((fallback or {}).get("base_url") or ""),
                fallback_provider_options=(fallback or {}).get("options"),
                fallback_structured_output=bool((fallback or {}).get("structured", True)),
                fallback_context_length=(fallback or {}).get("context_length"),
                basis=basis,
                full_follows=full_follows,
                reasoning=str(primary.get("reasoning") or ""),
                **({"knowledge": knowledge} if knowledge else {}),
            )
        except _analysis_core.AnalysisCancelled:
            raise
        except Exception as exc:  # noqa: BLE001 - honest provider/context error
            if cancel.is_set():
                raise _analysis_core.AnalysisCancelled() from exc
            return {"error": _interview_error_for(exc)}
        provider = str(result.get("provider") or primary.get("provider") or "")
        model = str(result.get("model") or primary.get("model") or "")
        return {
            "answer": str(result.get("answer") or "").strip(),
            "details": str(result.get("details") or "").strip(),
            "resolved_question": str(result.get("resolved_question") or "").strip(),
            "seconds": round(time.monotonic() - started, 1),
            "provider": provider,
            "model": self._interview_model_name(provider, model),
            "fallback_used": bool(result.get("fallback_used", False)),
            "knowledge_sent": bool(knowledge) and not result.get("knowledge_dropped"),
        }

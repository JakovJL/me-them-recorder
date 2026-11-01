"""Session knowledge checks and one immutable selection per Interview press.

The interview lock only freezes references and publishes UI state. All store
access and selector I/O run on workers; a press lock elects a leader without
being held during that work. Retries retain the completed contents, not a
recipe that would read a newer file version.
"""
from __future__ import annotations

import copy
import json
import logging
import threading
from dataclasses import dataclass, field, replace

from analysis import core, interview, knowledge

log = logging.getLogger(__name__)
_Thread = threading.Thread


@dataclass
class _KnowledgeSession:
    dir: str
    stem: str
    ready: threading.Event = field(default_factory=threading.Event)
    cancel: threading.Event = field(default_factory=threading.Event)
    index_lock: threading.Lock = field(default_factory=threading.Lock)
    store: knowledge.KnowledgeStore | None = None
    index_signature: str = ""
    terminal_index: knowledge.KnowledgeIndex | None = None
    active_press: dict | None = None


def _unavailable(dir: str, status: str) -> knowledge.KnowledgeIndex:
    return knowledge.KnowledgeIndex(dir, status, "", 0, [], "")


class InterviewKnowledgeMixin:
    def _interview_kb_ensure(self) -> None:
        self.__dict__.setdefault("_interview_kb_session", None)
        self.__dict__.setdefault("_interview_kb_store", None)
        self.__dict__.setdefault("_interview_kb_report", None)
        self.__dict__.setdefault("_interview_kb_legacy_group", None)

    def _interview_kb_reset_locked(self) -> None:
        state = self._interview_kb_session
        if state is not None:
            state.cancel.set()
            if state.active_press is not None:
                state.active_press["cancel"].set()
        self._interview_kb_session = None
        self._interview_kb_store = None
        self._interview_kb_report = None
        self._interview_kb_legacy_group = None

    def _interview_kb_begin_locked(self) -> _KnowledgeSession:
        self._interview_kb_reset_locked()
        folder = getattr(getattr(self, "settings", None), "interview_knowledge_dir", "")
        state = _KnowledgeSession(folder if isinstance(folder, str) else "", self._interview_stem)
        self._interview_kb_session = state
        self._interview_kb_report = knowledge.report(_unavailable(state.dir, "disabled"))
        if state.dir:
            self._interview_kb_report["status"] = "checking"
        if not state.dir:
            self._interview_kb_record_index(state, _unavailable("", "disabled"))
            state.ready.set()
        return state

    def _interview_kb_start_check(self, state: _KnowledgeSession) -> None:
        if not state.dir:
            return

        def check() -> None:
            try:
                state.store = knowledge.KnowledgeStore(state.dir)
                index = state.store.load_index()
            except Exception:  # A broken base must never break capture.
                index = _unavailable(state.dir, "error")
            try:
                if not state.cancel.is_set():
                    self._interview_kb_record_index(state, index)
                report = knowledge.report(index)
                with self._interview_lock:
                    if self._interview_kb_session is state and not state.cancel.is_set():
                        self._interview_kb_store = state.store
                        self._interview_kb_report = report
                        self._interview_emit_session_locked()
            finally:
                state.ready.set()

        try:
            _Thread(target=check, name="interview-knowledge-check", daemon=True).start()
        except Exception:  # A failed worker launch is a base failure, not an answer failure.
            index = _unavailable(state.dir, "error")
            self._interview_kb_record_index(state, index)
            with self._interview_lock:
                if self._interview_kb_session is state and not state.cancel.is_set():
                    self._interview_kb_report = knowledge.report(index)
                    self._interview_emit_session_locked()
            state.ready.set()

    def _interview_kb_snapshot_locked(self) -> dict:
        report = self._interview_kb_report
        state = self._interview_kb_session
        if report is None:
            folder = getattr(getattr(self, "settings", None), "interview_knowledge_dir", "")
            enabled = bool(folder) and not bool(self._interview_session_id)
            return {"enabled": enabled, "status": "unchecked" if enabled else "disabled",
                    "summary": {"ok": 0, "problems": 0}, "problems": []}
        return {"enabled": bool(state and state.dir), "status": report["status"],
                "summary": copy.deepcopy(report["summary"]), "problems": copy.deepcopy(report["problems"])}

    def _interview_kb_record_index(self, state: _KnowledgeSession, index: knowledge.KnowledgeIndex, request_id: int = 0) -> None:
        report = knowledge.report(index)
        signature = json.dumps(report, ensure_ascii=False, sort_keys=True)
        with state.index_lock:
            if index.status == "index_too_large":
                state.terminal_index = index
            if signature != state.index_signature:
                state.index_signature = signature
                self._interview_trace_record({"type": "kb_index", **report,
                                              "request_id": request_id}, stem=state.stem)

    def _interview_kb_freeze_locked(self, group: dict) -> None:
        state = self._interview_kb_session
        enabled = bool(state and state.dir)
        primary, fallback = {}, None
        if enabled:
            primary, fallback = self._interview_tier_resolve_locked("quick")

            def usable(route: dict | None) -> bool:
                return bool(route) and self._interview_missing_key_error(
                    route["provider"], route["key"], route["model"], route["base_url"],
                ) is None

            if not usable(primary) and not usable(fallback):
                primary, fallback = self._interview_tier_resolve_locked("full")
        press = {"done": threading.Event(), "lock": threading.Lock(), "running": False,
                 "result": None, "cancel": threading.Event(), "session": state,
                 "enabled": enabled, "primary": primary, "fallback": fallback}
        group["kb"] = press
        if state is not None:
            self._interview_kb_cancel_press_locked(state.active_press, "new_press")
            state.active_press = press

    def _interview_kb_cancel_press_locked(self, press: dict | None, reason: str = "user") -> None:
        if not press or not press["enabled"]:
            return
        with press["lock"]:
            if press["done"].is_set() or press["cancel"].is_set():
                return
            press["cancel"].set()
        # While selection is shared, cancelling it retires all its consumers.
        # Once it is complete, named-tier cancel retains the old independence.
        for tier, runtime in self._interview_tier_runtime.items():
            job = runtime.get("job") or {}
            if (job.get("group") or {}).get("kb") is press:
                self._interview_tier_cancel_locked(tier, reason)
        if (self._interview_kb_legacy_group or {}).get("kb") is press:
            self._interview_cancel.set()

    def _interview_kb_resolve(self, group: dict, cancel: threading.Event) -> list[dict]:
        press = group["kb"]
        with press["lock"]:
            leader = not press["running"] and not press["done"].is_set()
            if leader:
                press["running"] = True
        if leader:
            result = {"knowledge": [], "files": [], "dropped": []}
            selection = knowledge.SelectionResult("disabled")
            index = _unavailable("", "disabled")
            try:
                if press["enabled"]:
                    state = press["session"]
                    while not state.ready.wait(0.05):
                        if cancel.is_set() or state.cancel.is_set() or press["cancel"].is_set():
                            break
                    if cancel.is_set() or state.cancel.is_set() or press["cancel"].is_set():
                        selection = knowledge.SelectionResult("cancelled")
                    else:
                        index = state.terminal_index or (
                            state.store.load_index() if state.store is not None else _unavailable(state.dir, "error")
                        )
                        self._interview_kb_record_index(state, index, int(group.get("request_id") or 0))
                        if index.status != "ok":
                            selection = knowledge.SelectionResult(index.status)
                        else:
                            focus, clarification, recent = self._interview_kb_inputs(group)
                            selection = knowledge.select_files(
                                index, clarification=clarification, focus=focus, recent=recent,
                                primary=press["primary"], fallback=press["fallback"], cancel=press["cancel"],
                            )
                            if press["cancel"].is_set() or state.cancel.is_set():
                                selection = replace(selection, status="cancelled", selected=[], error="cancelled")
                            elif selection.status == "ok":
                                entries = {entry.id: entry for entry in index.entries if entry.id is not None}
                                for number in selection.selected:
                                    entry = entries.get(number)
                                    if entry is None:
                                        continue
                                    try:
                                        file = state.store.read(entry)
                                    except Exception:
                                        file = knowledge.DropReason(entry.path, "unreadable")
                                    if isinstance(file, knowledge.DropReason):
                                        result["dropped"].append({"id": number, "path": entry.path, "reason": file.reason,
                                                                  "chars": file.chars, "mtime": file.mtime})
                                    else:
                                        result["knowledge"].append({"path": file.path, "title": entry.title, "content": file.content})
                                        result["files"].append({"id": number, "path": file.path, "chars": file.chars,
                                                                "sha256": file.sha256, "mtime": file.mtime})
            except Exception as exc:  # Unknown failures are fail-open and cannot leak credentials.
                selection = knowledge.SelectionResult("error", error=f"Knowledge unavailable ({type(exc).__name__})")
                result = {"knowledge": [], "files": [], "dropped": []}
            finally:
                if press["cancel"].is_set():
                    selection = replace(selection, status="cancelled", selected=[], error="cancelled")
                    result = {"knowledge": [], "files": [], "dropped": []}
                result["status"] = selection.status
                press["result"] = result
                try:
                    self._interview_kb_trace_selection(group, index, selection)
                    log.info("Interview knowledge: status=%s files=%d latency_s=%.3f",
                             selection.status, len(result["files"]), selection.latency_s)
                except Exception:
                    log.debug("interview knowledge trace failed", exc_info=True)
                finally:
                    press["done"].set()
        else:
            while not press["done"].wait(0.05):
                if cancel.is_set():
                    raise core.AnalysisCancelled()
        state = press["session"]
        if cancel.is_set() or (state is not None and state.cancel.is_set()):
            raise core.AnalysisCancelled()
        return copy.deepcopy(press["result"]["knowledge"])

    @staticmethod
    def _interview_kb_inputs(group: dict) -> tuple:
        return (interview.select_focus(list(group.get("segments") or [])),
                str(group.get("question") or "") if group.get("question_override") else "",
                [item for item in (group.get("history") or []) if isinstance(item, dict)][-2:])

    def _interview_kb_trace_selection(self, group: dict, index: knowledge.KnowledgeIndex, selection: knowledge.SelectionResult) -> None:
        focus, clarification, recent = self._interview_kb_inputs(group)
        previous = []
        for entry in recent:
            numbers = []
            for value in entry.get("kb_files") or []:
                number = knowledge._selection_id(value, index.entries)
                if number is not None and number not in numbers:
                    numbers.append(number)
            previous.append({"resolved_question": interview.history_question(entry), "files": numbers})
        stem = str(group.get("stem") or group.get("session_id") or "")
        ref = self._interview_trace_writer().prompt_ref(
            stem, json.dumps(selection.messages, ensure_ascii=False),
        ) if selection.messages else ""
        event = {"type": "kb_select", "request_id": int(group.get("request_id") or 0),
                 "status": selection.status, "index_sha256": index.sha256,
                 "input": {"source": "clarification" if clarification else "focus",
                           "question": clarification or interview._focus_block(focus), "recent": previous},
                 "provider": selection.provider, "model": selection.model,
                 "fallback_used": selection.fallback_used, "messages_ref": ref, "raw": selection.raw,
                 "selected": selection.selected, "rejected": selection.rejected,
                 "latency_s": selection.latency_s, "usage": selection.usage}
        if selection.status not in {"ok", "empty", "disabled", "no_entries"}:
            event.pop("selected")
            event["error"] = selection.error or selection.status
        self._interview_trace_record(event, stem=stem)

    def _interview_kb_answer_events(self, group: dict, tier: str, attempt_id: str, *, job: dict | None = None):
        stem = str(group.get("stem") or group.get("session_id") or "")
        request_id = int(group.get("request_id") or 0)
        attempts = 0

        def on_event(event: dict) -> None:
            nonlocal attempts
            kind = str(event.get("type") or "")
            base = {"tier": tier, "request_id": request_id, "attempt_id": attempt_id,
                    "provider": str(event.get("provider") or ""), "model": str(event.get("model") or "")}
            if kind == "request":
                attempts += 1
                cached = group["kb"]["result"]
                budget_dropped = event.get("knowledge_dropped") == "budget"
                self._interview_trace_record({"type": "kb_inject", **base, "provider_attempt": attempts,
                                              "files": [] if budget_dropped else cached["files"],
                                              "dropped": cached["dropped"], "budget_dropped": budget_dropped}, stem=stem)
                messages = event.get("messages") or []
                system = str(messages[0].get("content") or "") if messages else ""
                user = str(messages[1].get("content") or "") if len(messages) > 1 else ""
                sha = self._interview_trace_writer().prompt_ref(stem, system)
                self._interview_trace_record({"type": "request", **base, "provider_attempt": attempts,
                                              "structured": bool(event.get("structured", True)),
                                              "reasoning": str(event.get("reasoning") or ""), "system_sha": sha,
                                              "user": user, "basis": (job or {}).get("basis_record") if tier == "full" else None}, stem=stem)
            elif kind in {"first_delta", "kb_dropped"}:
                record = {"type": kind, **base}
                if kind == "kb_dropped":
                    record["reason"] = str(event.get("reason") or "")
                self._interview_trace_record(record, stem=stem)

        return on_event

    @staticmethod
    def _interview_kb_history_files(group: dict, result: dict) -> list[str]:
        cached = (group.get("kb") or {}).get("result") or {}
        return [] if result.get("knowledge_dropped") == "budget" else [file["path"] for file in cached.get("files", [])]

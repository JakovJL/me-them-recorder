"""Explicit ownership for the next capture's title and interlocutor."""
from __future__ import annotations

from dataclasses import asdict, dataclass
import threading
import uuid

from gui.webapi._common import MAX_MEETING_TITLE_CHARS, MAX_SPEAKER_NAME_CHARS, msg


@dataclass
class _RecordingContext:
    owner: str
    generation: int = 0
    revision: int = 0
    phase: str = "draft"
    meeting_title: str = ""
    them_name: str = ""


class RecordingContextMixin:
    def _recording_context_ensure(self) -> None:
        lock = self.__dict__.setdefault("_recording_context_lock", threading.RLock())
        with lock:
            if "_recording_context_state" not in self.__dict__:
                # Compatibility for callers of the original pending setters.
                # A loaded/finished workspace is never the next capture draft.
                pending = not (getattr(self, "_loaded_stem", None)
                               or getattr(self, "_last_stem", ""))
                self._recording_context_state = _RecordingContext(
                    owner=uuid.uuid4().hex,
                    meeting_title=str(getattr(self, "_meeting_title", "") or "") if pending else "",
                    them_name=str(getattr(self, "_them_name", "") or "") if pending else "",
                )
                self._recording_context_session = None

    def get_recording_context(self) -> dict:
        """Return the draft/active recording, independently of the workspace."""
        self._recording_context_ensure()
        with self._recording_context_lock:
            return asdict(self._recording_context_state)

    def set_recording_context(self, request: object) -> dict:
        """Accept a whole form revision only for its exact recording owner."""
        self._recording_context_ensure()
        if not isinstance(request, dict):
            return {"ok": False, "error": msg("error.noDataToSave")}
        revision = request.get("revision")
        title, name = request.get("meeting_title"), request.get("them_name")
        if type(revision) is not int or revision < 0 or not isinstance(title, str) or not isinstance(name, str):
            return {"ok": False, "error": msg("error.noDataToSave")}
        title, name = title.strip(), name.strip()
        if len(title) > MAX_MEETING_TITLE_CHARS:
            return {"ok": False, "error": msg("error.meetingTitleTooLong")}
        if len(name) > MAX_SPEAKER_NAME_CHARS:
            return {"ok": False, "error": msg("error.themNameTooLong")}
        with self._transcribe_state_lock:
            with self._recording_context_lock:
                state = self._recording_context_state
                stale = request.get("owner") != state.owner or revision < state.revision
                if revision == state.revision:
                    stale = stale or (title, name) != (state.meeting_title, state.them_name)
                if stale:
                    return {"ok": False, "stale": True, "recording_context": asdict(state)}
                if state.phase == "recording" and (
                    getattr(self, "session", None) is not self._recording_context_session
                    or getattr(self, "session", None) is None
                    or getattr(self, "_saving_recording", False)
                    or getattr(getattr(self.session, "state", None), "name", "") == "STOPPED"
                ):
                    return {"ok": False, "error": msg("error.waitSavePrevious"),
                            "recording_context": asdict(state)}
                state.meeting_title, state.them_name, state.revision = title, name, revision
                if state.phase == "recording":
                    self._meeting_title, self._them_name = title, name
                return {"ok": True, "recording_context": asdict(state)}

    def _activate_recording_context_locked(self, session) -> None:
        """Called under the state lock, after capture admission succeeds."""
        self._recording_context_ensure()
        with self._recording_context_lock:
            previous = self._recording_context_state
            title = previous.meeting_title if previous.phase == "draft" else ""
            name = previous.them_name if previous.phase == "draft" else ""
            self._recording_context_state = _RecordingContext(
                uuid.uuid4().hex, previous.generation + 1,
                phase="recording", meeting_title=title, them_name=name,
            )
            self._recording_context_session = session
            self._meeting_title, self._them_name = title, name
            payload = asdict(self._recording_context_state)
        self._put("recording_context", payload)

    def stop_recording_with_context(self, request: object) -> dict:
        """Commit the latest form in the Stop call, without an extra round trip."""
        self._recording_context_ensure()
        with self._recording_context_lock:
            state = self._recording_context_state
            if (not isinstance(request, dict) or request.get("owner") != state.owner
                    or state.phase != "recording" or self._recording_context_session is None):
                return {"ok": False, "stale": True, "recording_context": asdict(state)}
            session = self._recording_context_session
        result = self.set_recording_context(request)
        if not result.get("ok"):
            return result
        return self._stop_recording_for_session(session)

    def _finish_recording_context(self, session) -> None:
        """Detach only this stopped capture; keep its pipeline buffers frozen."""
        if "_recording_context_state" not in self.__dict__:
            return
        with self._recording_context_lock:
            state = self._recording_context_state
            if state.phase != "recording" or self._recording_context_session is not session:
                return
            self._recording_context_state = _RecordingContext(uuid.uuid4().hex, state.generation + 1)
            self._recording_context_session = None
            payload = asdict(self._recording_context_state)
        self._put("recording_context", payload)

    def _sync_legacy_recording_field(self, field: str, value: str) -> None:
        """Keep original API callers compatible without mixing workspace edits."""
        if "_recording_context_state" not in self.__dict__:
            return
        with self._recording_context_lock:
            state = self._recording_context_state
            active = state.phase == "recording" and getattr(self, "session", None) is self._recording_context_session
            pending = state.phase == "draft" and not getattr(self, "_last_stem", "")
            if not (active or pending) or getattr(state, field) == value:
                return
            setattr(state, field, value)
            state.revision += 1
            payload = asdict(state)
        self._put("recording_context", payload)

    def _stage_recording_draft(self) -> dict:
        """Single-file imports share pending metadata, not loaded metadata."""
        self._recording_context_ensure()
        with self._transcribe_state_lock:
            with self._recording_context_lock:
                state = self._recording_context_state
                staged = {"context": asdict(state),
                          "title": getattr(self, "_meeting_title", ""),
                          "name": getattr(self, "_them_name", "")}
                self._meeting_title, self._them_name = state.meeting_title, state.them_name
                return staged

    def _complete_recording_draft_import(self, staged: dict, accepted: bool) -> None:
        with self._transcribe_state_lock:
            with self._recording_context_lock:
                state = self._recording_context_state
                before = staged["context"]
                if state.owner != before["owner"]:
                    return
                if not accepted:
                    self._meeting_title, self._them_name = staged["title"], staged["name"]
                    return
                if state.revision != before["revision"]:
                    return
                self._recording_context_state = _RecordingContext(uuid.uuid4().hex, state.generation + 1)
                payload = asdict(self._recording_context_state)
        self._put("recording_context", payload)

    def set_workspace_context(self, stem: str, field: str, value: object) -> dict:
        """Edit only the specified workspace; never fall through to a draft."""
        if field not in {"meeting_title", "them_name"} or not isinstance(stem, str) or not stem:
            return {"ok": False, "error": msg("error.noDataToSave")}
        clean = str(value or "").strip()
        limit = MAX_MEETING_TITLE_CHARS if field == "meeting_title" else MAX_SPEAKER_NAME_CHARS
        if len(clean) > limit:
            return {"ok": False, "error": msg("error.meetingTitleTooLong" if field == "meeting_title" else "error.themNameTooLong")}
        if field == "them_name":
            return self._apply_loaded_them_name(stem, clean, expected_stem=stem)
        with self._transcribe_state_lock:
            if not self._workspace_context_matches(stem):
                return {"ok": False, "stale": True}
            if self._loaded_meeting_active():
                return self._save_loaded_meeting_title(stem, clean)
            # A visible but not-yet-saved result owns the legacy save buffer.
            self._meeting_title = clean
            return {"ok": True, "meeting_title": clean}

    def _workspace_context_matches(self, stem: str) -> bool:
        return bool(stem == getattr(self, "_last_stem", "")
                    and getattr(self, "session", None) is None
                    and not getattr(self, "_saving_recording", False)
                    and not getattr(self, "_transcribing", False))

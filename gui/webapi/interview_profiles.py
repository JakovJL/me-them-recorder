"""Switchable Interview preparation profiles (INT-001).

``select_interview_profile`` / ``create_interview_profile`` /
``rename_interview_profile`` / ``delete_interview_profile``. Each call is one
settings write: the profile list, the active id and the active preparation
(``interview_profile``, ``interview_knowledge_dir``,
``interview_check_questions``) change together or, when the write fails, not
at all. A recording keeps the preparation it froze at Start, so switching is
allowed at any time and applies to the next recording, like editing.
"""
from __future__ import annotations

import copy
import logging
import threading

from analysis import interview as _interview_core
from analysis import interview_profiles as _profiles
from analysis.interview_prompts import DEFAULT_FORMAT_ID, format_exists
from gui.webapi._common import msg

log = logging.getLogger(__name__)


class InterviewProfilesMixin:
    """Named preparations: list, switch, create, rename, delete."""

    def _interview_profiles_ensure(self) -> None:
        self.__dict__.setdefault("_interview_profiles_lock", threading.Lock())
        self.__dict__.setdefault("_interview_kb_settings_lock", threading.Lock())

    def _interview_active_profile_ref(self) -> dict | None:
        """``{"id", "name"}`` of the active profile for the saved session file."""
        settings = getattr(self, "settings", None)
        if settings is None:
            return None
        entry = _profiles.find(
            settings.interview_profiles if isinstance(settings.interview_profiles, list) else [],
            settings.interview_active_profile,
        )
        if entry is None:
            return None
        return {"id": str(entry.get("id", "")), "name": str(entry.get("name", ""))}

    def _interview_profiles_state(self) -> dict:
        """The keys the dialog mirrors, as one settings patch."""
        settings = self.settings
        profiles, active = _profiles.sync_active(
            settings.interview_profiles, settings.interview_active_profile,
            _profiles.current_entry(settings),
        )
        return {
            "interview_profiles": _profiles.public_list(profiles),
            "interview_active_profile": active,
            "interview_profile": copy.deepcopy(settings.interview_profile),
            "interview_knowledge_dir": settings.interview_knowledge_dir,
            "interview_check_questions": settings.interview_check_questions,
        }

    def _interview_profiles_write(self, profiles: list[dict], active: str) -> dict:
        """Make ``active`` current and persist; caller holds both locks."""
        settings = self.settings
        target = _profiles.find(profiles, active)
        try:
            profile = _interview_core.normalize_profile(target.get("profile"))
        except _interview_core.InterviewContextError as exc:
            from gui.webapi.interview import _interview_error_for

            return {"ok": False, "error": _interview_error_for(exc)}
        profile.pop("format_texts", None)
        # The format library is shared: a profile may name an own format that
        # was deleted while another profile was active.
        if not format_exists(profile.get("answer_format"), settings.interview_answer_formats or []):
            profile["answer_format"] = DEFAULT_FORMAT_ID
        target["profile"] = copy.deepcopy(profile)
        names = (
            "interview_profiles", "interview_active_profile", "interview_profile",
            "interview_knowledge_dir", "interview_check_questions",
        )
        previous = {name: copy.deepcopy(getattr(settings, name)) for name in names}
        settings.interview_profiles = profiles
        settings.interview_active_profile = active
        settings.interview_profile = profile
        settings.interview_knowledge_dir = str(target.get("knowledge_dir") or "")
        settings.interview_check_questions = str(target.get("check_questions") or "")
        if not self._persist_settings():
            for name, value in previous.items():
                setattr(settings, name, value)
            return {"ok": False, "error": msg("warn.settingsSaveFailed")}
        state = self._interview_profiles_state()
        self._put("settings", copy.deepcopy(state))
        self._interview_ensure()
        with self._interview_lock:
            # With no session the snapshot mirrors the preparation for the
            # next recording; a live or opened session keeps its own.
            self._interview_emit_session_locked()
        return {"ok": True, **state}

    def _interview_profiles_current(self) -> tuple[list[dict], str]:
        settings = self.settings
        return _profiles.sync_active(
            settings.interview_profiles, settings.interview_active_profile,
            _profiles.current_entry(settings),
        )

    def _interview_profiles_run(self, action) -> dict:
        self._interview_profiles_ensure()
        if getattr(self, "settings", None) is None:
            return {"ok": False, "error": msg("error.unexpected", message="no settings")}
        with self._interview_profiles_lock, self._interview_kb_settings_lock:
            try:
                return action(*self._interview_profiles_current())
            except Exception as exc:  # noqa: BLE001 - the bridge never raises
                log.exception("interview profile action failed")
                return {"ok": False, "error": msg("error.unexpected", message=str(exc))}

    def select_interview_profile(self, profile_id: object) -> dict:
        """Make a saved profile the preparation of the next recording."""
        def action(profiles: list[dict], active: str) -> dict:
            if _profiles.find(profiles, profile_id) is None:
                return {"ok": False, "error": msg("error.interviewProfileMissing")}
            if profile_id == active:
                return {"ok": True, **self._interview_profiles_state()}
            return self._interview_profiles_write(profiles, str(profile_id))

        return self._interview_profiles_run(action)

    def create_interview_profile(self, name: object, copy_current: object = False) -> dict:
        """Add a profile, empty or a copy of the saved active one, and switch to it."""
        def action(profiles: list[dict], active: str) -> dict:
            if len(profiles) >= _profiles.MAX_PROFILES:
                return {"ok": False, "error": msg("error.interviewProfileLimit", max=_profiles.MAX_PROFILES)}
            clean, problem = _profiles.clean_name(name, profiles)
            if problem:
                return {"ok": False, "error": msg(problem, max=_profiles.MAX_PROFILE_NAME_CHARS)}
            if copy_current is True:
                source = copy.deepcopy(_profiles.find(profiles, active))
                data = {key: source[key] for key in ("profile", "knowledge_dir", "check_questions")}
            else:
                data = {"profile": _interview_core.default_profile(), "knowledge_dir": "", "check_questions": ""}
            entry = {"id": _profiles.new_profile_id(profiles), "name": clean, **data}
            return self._interview_profiles_write([*profiles, entry], entry["id"])

        return self._interview_profiles_run(action)

    def rename_interview_profile(self, profile_id: object, name: object) -> dict:
        def action(profiles: list[dict], active: str) -> dict:
            entry = _profiles.find(profiles, profile_id)
            if entry is None:
                return {"ok": False, "error": msg("error.interviewProfileMissing")}
            clean, problem = _profiles.clean_name(name, profiles, except_id=str(profile_id))
            if problem:
                return {"ok": False, "error": msg(problem, max=_profiles.MAX_PROFILE_NAME_CHARS)}
            entry["name"] = clean
            return self._interview_profiles_write(profiles, active)

        return self._interview_profiles_run(action)

    def delete_interview_profile(self, profile_id: object) -> dict:
        """Remove a profile record; its knowledge folder is never touched."""
        def action(profiles: list[dict], active: str) -> dict:
            index = next((at for at, entry in enumerate(profiles) if entry.get("id") == profile_id), -1)
            if index < 0:
                return {"ok": False, "error": msg("error.interviewProfileMissing")}
            if len(profiles) == 1:
                return {"ok": False, "error": msg("error.interviewProfileLast")}
            rest = profiles[:index] + profiles[index + 1:]
            # Deleting the active profile opens its neighbour above it.
            next_active = active if profile_id != active else rest[max(0, index - 1)]["id"]
            return self._interview_profiles_write(rest, next_active)

        return self._interview_profiles_run(action)

"""Named Interview preparation profiles (INT-001).

A profile is one complete preparation: the profile fields of
``interview_profile``, the knowledge folder and the Check questions. The
settings keep the list in ``interview_profiles`` and the chosen one in
``interview_active_profile``; the long-standing top-level keys
(``interview_profile``, ``interview_knowledge_dir``,
``interview_check_questions``) always hold the active profile and stay the
only source Start, Check and the answer requests read. For the active
profile the top-level keys win over its list entry: :func:`sync_active`
copies them in on load, on every save and before each switch, so a build
that predates profiles (it keeps the list as an unknown key and edits only
the top-level keys) never loses an edit.

Pure helpers only; the bridge (``gui/webapi/interview_profiles.py``) owns the
locking, persistence and rollback.
"""
from __future__ import annotations

import copy
import re
import uuid
from typing import Any, Callable

MAX_PROFILES = 20
MAX_PROFILE_NAME_CHARS = 60
# Six questions of the question limit, one per line, with room to spare.
MAX_CHECK_QUESTIONS_CHARS = 25_000
# The profile that holds the preparation saved before profiles existed. Its
# empty name is shown as the localized default name.
MIGRATED_PROFILE_ID = "main"

_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,40}$")


def current_entry(settings: Any) -> dict:
    """The active preparation as the top-level settings hold it."""
    profile = getattr(settings, "interview_profile", None)
    folder = getattr(settings, "interview_knowledge_dir", "")
    questions = getattr(settings, "interview_check_questions", "")
    return {
        "profile": copy.deepcopy(profile) if isinstance(profile, dict) else {},
        "knowledge_dir": folder if isinstance(folder, str) else "",
        "check_questions": questions if isinstance(questions, str) else "",
    }


def new_profile_id(profiles: list[dict]) -> str:
    taken = {entry.get("id") for entry in profiles}
    while True:
        candidate = uuid.uuid4().hex[:12]
        if candidate not in taken:
            return candidate


def coerce_profiles(raw: object, coerce_profile: Callable[[dict], dict]) -> list[dict]:
    """Load-grade cleanup: garbage entries drop, damaged fields reset.

    ``coerce_profile`` is the same field coercion the top-level
    ``interview_profile`` gets, so a stored profile loads exactly like the
    active one. A missing or duplicate id gets a fresh one instead of losing
    the entry.
    """
    if not isinstance(raw, list):
        return []
    profiles: list[dict] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        name = item.get("name")
        profile = item.get("profile")
        folder = item.get("knowledge_dir")
        questions = item.get("check_questions")
        entry = {
            "id": item.get("id"),
            "name": name.strip() if isinstance(name, str) else "",
            "profile": coerce_profile(profile if isinstance(profile, dict) else {}),
            "knowledge_dir": folder if isinstance(folder, str) else "",
            "check_questions": questions if isinstance(questions, str) else "",
        }
        if (not isinstance(entry["id"], str) or not _ID_RE.match(entry["id"])
                or any(other["id"] == entry["id"] for other in profiles)):
            entry["id"] = new_profile_id(profiles)
        profiles.append(entry)
    return profiles


def sync_active(profiles: object, active: object, current: dict) -> tuple[list[dict], str]:
    """A copy of ``profiles`` whose active entry holds ``current``.

    With no list yet the current preparation becomes the migrated profile;
    an active id that names no entry (a hand-edited file) gets its own new
    entry, so no stored profile is overwritten by mistake.
    """
    items = [copy.deepcopy(entry) for entry in profiles if isinstance(entry, dict)] \
        if isinstance(profiles, list) else []
    active_id = active if isinstance(active, str) else ""
    data = {key: copy.deepcopy(value) for key, value in current.items()}
    for entry in items:
        if entry.get("id") == active_id:
            entry.update(data)
            return items, active_id
    active_id = MIGRATED_PROFILE_ID if not items else new_profile_id(items)
    items.append({"id": active_id, "name": "", **data})
    return items, active_id


def find(profiles: list[dict], profile_id: object) -> dict | None:
    for entry in profiles:
        if entry.get("id") == profile_id:
            return entry
    return None


def public_list(profiles: list[dict]) -> list[dict[str, str]]:
    """What the dialog needs to list profiles: never the preparation text."""
    return [{"id": str(entry.get("id", "")), "name": str(entry.get("name", ""))} for entry in profiles]


def clean_name(name: object, profiles: list[dict], except_id: str = "") -> tuple[str, str]:
    """``(name, "")`` for an acceptable name, else ``("", message_key)``."""
    if not isinstance(name, str) or not name.strip():
        return "", "error.interviewProfileNameEmpty"
    value = name.strip()
    if len(value) > MAX_PROFILE_NAME_CHARS:
        return "", "error.interviewProfileNameTooLong"
    folded = value.casefold()
    for entry in profiles:
        if entry.get("id") != except_id and str(entry.get("name", "")).casefold() == folded:
            return "", "error.interviewProfileNameTaken"
    return value, ""


def configured(value: object) -> bool:
    """Whether a stored list is user data: several profiles or a named one."""
    if not isinstance(value, list):
        return False
    entries = [entry for entry in value if isinstance(entry, dict)]
    return len(entries) > 1 or any(
        isinstance(entry.get("name"), str) and entry["name"].strip() for entry in entries
    )

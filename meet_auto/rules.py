"""Meet auto-record settings: defaults, normalization and per-meeting rules.

``meet_rules`` maps a Meet link code (``abc-defg-hij``) to the remembered
choice for that meeting. A recurring series keeps one link on all dates
(verified on the owner's calendar 2026-11-17), so a rule covers the series.
"""
from __future__ import annotations

import math
import re
from typing import Any, Optional

NEW_MEETING_CHOICES = ("ask", "record")
STOP_CHOICES = ("leave", "manual")
ENGINE_CHOICES = ("nemotron", "sidebar")
RECORD_CHOICES = ("always", "never")
MODE_CHOICES = ("call", "interview")
MAX_RULES = 500
MAX_TITLE_CHARS = 120
MAX_NAME_CHARS = 60
MAX_PROFILE_ID_CHARS = 80
CODE_RE = re.compile(r"^[a-z]{3}-[a-z]{4}-[a-z]{3}$")

DEFAULTS: dict[str, Any] = {
    "meet_auto_record": False,
    "meet_new_meeting": "ask",
    "meet_stop": "leave",
    "meet_engine": "nemotron",
    # Windows notification + short sound when an auto start happens while the
    # window is hidden or unfocused.
    "meet_notify": True,
}


def valid_code(code: object) -> Optional[str]:
    text = str(code or "").strip().lower()
    return text if CODE_RE.match(text) else None


def _text(value: object, limit: int) -> str:
    return value.strip()[:limit] if isinstance(value, str) else ""


def normalize_rule(raw: object) -> Optional[dict]:
    """A clean rule, or None when the record choice is missing or unknown."""
    if not isinstance(raw, dict) or raw.get("record") not in RECORD_CHOICES:
        return None
    last_seen = raw.get("last_seen")
    if (isinstance(last_seen, bool) or not isinstance(last_seen, (int, float))
            or not math.isfinite(last_seen) or last_seen < 0):
        last_seen = 0.0
    summary = raw.get("summary")
    return {
        "record": raw["record"],
        "title": _text(raw.get("title"), MAX_TITLE_CHARS),
        "them_name": _text(raw.get("them_name"), MAX_NAME_CHARS),
        "mode": raw.get("mode") if raw.get("mode") in MODE_CHOICES else "call",
        "interview_profile": _text(raw.get("interview_profile"), MAX_PROFILE_ID_CHARS),
        "summary": summary if isinstance(summary, bool) else False,
        "last_seen": float(last_seen),
    }


def cap_rules(rules: dict[str, dict]) -> dict[str, dict]:
    """Keep the ``MAX_RULES`` most recently seen meetings."""
    if len(rules) <= MAX_RULES:
        return rules
    newest = sorted(rules.items(), key=lambda item: item[1].get("last_seen", 0.0), reverse=True)
    return dict(newest[:MAX_RULES])


def normalize_rules(raw: object) -> dict[str, dict]:
    if not isinstance(raw, dict):
        return {}
    rules: dict[str, dict] = {}
    for key, value in raw.items():
        code = valid_code(key)
        rule = normalize_rule(value)
        if code and rule:
            rules[code] = rule
    return cap_rules(rules)


def normalize_meet_settings(merged: dict) -> None:
    """In-place load normalization; old files without the keys get defaults."""
    for key in ("meet_auto_record", "meet_notify"):
        if not isinstance(merged.get(key), bool):
            merged[key] = DEFAULTS[key]
    for key, choices in (
        ("meet_new_meeting", NEW_MEETING_CHOICES),
        ("meet_stop", STOP_CHOICES),
        ("meet_engine", ENGINE_CHOICES),
    ):
        if merged.get(key) not in choices:
            merged[key] = DEFAULTS[key]
    merged["meet_rules"] = normalize_rules(merged.get("meet_rules"))


def merge_rule(existing: Optional[dict], patch: dict) -> Optional[dict]:
    """Apply a user edit to a rule; None when the result is not a valid rule."""
    base = dict(existing or {})
    for key in ("record", "title", "them_name", "mode", "interview_profile", "summary"):
        if key in patch:
            base[key] = patch[key]
    if patch.get("record") not in (None, *RECORD_CHOICES):
        return None
    if "mode" in patch and patch["mode"] not in MODE_CHOICES:
        return None
    if "summary" in patch and not isinstance(patch["summary"], bool):
        return None
    for key in ("title", "them_name", "interview_profile"):
        if key in patch and not isinstance(patch[key], str):
            return None
    base.setdefault("last_seen", 0.0)
    return normalize_rule(base)

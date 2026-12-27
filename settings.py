"""User settings persistence (plan item 13).

Source runs keep settings.json in the project; frozen releases store it under
the current user's LocalAppData. Settings are written immediately after each
successful preference change. On load we merge stored values over defaults so
new keys added in later versions don't break old config files.
"""
from __future__ import annotations

from analysis.interview_prompts import (
    DEFAULT_FORMAT_ID, DEFAULT_FULL_MODE, FULL_MODES, coerce_user_formats, format_exists,
    full_mode_from_autostart, normalize_user_formats,
)

import hashlib
import json
import logging
import math
import os
import re
import shutil
import time
from dataclasses import asdict, dataclass, field, fields as dataclass_fields
from pathlib import Path
from typing import Any, Iterable

from config import (
    ANALYSIS_PROVIDERS,
    CEREBRAS_REASONING_EFFORTS,
    DEFAULT_CEREBRAS_ANALYSIS_MODEL,
    DEFAULT_CEREBRAS_REASONING_EFFORT,
    DEFAULT_GROQ_ANALYSIS_MODEL,
    DEFAULT_RECORDING_AUDIO_FORMAT,
    DEFAULT_OPENROUTER_MODEL,
    ENGINES,
    GROQ_MODELS,
    LIVE_CHUNK_SECONDS,
    LIVE_STREAMING_MODELS,
    LIVE_TRANSCRIPTION_METHODS,
    LOCAL_DEVICES,
    LOCAL_ENGINE_KEYS,
    MODES,
    POST_STOP_TRANSCRIPTION_ACTIONS,
    RECORDING_AUDIO_FORMATS,
    SETTINGS_FILE,
    STREAMING_ENGINE_KEYS,
    SUPPORTED_LANGUAGES,
    UI_LANGUAGES,
    cerebras_analysis_model,
    groq_analysis_model,
    WHISPER_MODELS,
    valid_openrouter_model_id,
)
from live_model_manager import DEFAULT_NATIVE_MODEL, find_live_model

log = logging.getLogger(__name__)


def _valid_glossary_entry(item: object) -> bool:
    """Whether ``item`` is a usable glossary entry (string or {term, variants}).

    Mirrors the template-entry shape (see ``templates.validate_store``): a
    plain non-empty string, or a dict with a non-empty ``term`` and an
    optional list of non-empty string ``variants``. Only the shape is
    checked here — normalization (trimming, dedup, bounds) happens when the
    value is saved through ``set_glossary``.
    """
    if isinstance(item, str):
        return bool(" ".join(item.split()))
    if not isinstance(item, dict):
        return False
    term = item.get("term")
    if not isinstance(term, str) or not " ".join(term.split()):
        return False
    variants = item.get("variants")
    if variants is None:
        return True
    return isinstance(variants, list) and all(
        isinstance(variant, str) and bool(" ".join(variant.split()))
        for variant in variants
    )


# ---- named Custom API profiles -------------------------------------------
# A profile is one OpenAI-compatible endpoint the user configured (its own
# base URL, model, and key), so several token-selling services can live side
# by side. ``settings.json`` stores the list plus the active id; each profile's
# key lives in ``.env`` under its own variable (``key_env``). The single legacy
# ``custom_api_base_url`` / ``custom_api_model`` pair remains the projection of
# the ACTIVE profile — the analysis transport, the glossary-readiness check,
# and the frontend store read that slot — and the first load of a file that
# still carries the legacy pair migrates it into a profile named "Custom",
# key variable included, so nothing has to be reconfigured.
CUSTOM_PROFILE_ID_RE = re.compile(r"^[A-Z0-9_]+$")
CUSTOM_PROFILE_KEY_PREFIX = "CUSTOM_API_KEY_"
# The .env variable the single pre-profile Custom key lived in. A migrated
# profile keeps pointing at it until its key is saved again under the
# canonical per-profile name.
LEGACY_CUSTOM_KEY_ENV = "CUSTOM_API_KEY"
# The profile row is a quick switcher, not a table: a sane ceiling keeps a
# hand-edited file (and the .env it addresses) bounded.
MAX_CUSTOM_PROFILES = 20
MAX_CUSTOM_PROFILE_ID = 32
MAX_CUSTOM_PROFILE_NAME = 60
MAX_CUSTOM_PROFILE_MODEL = 512


def custom_profile_key_env(profile_id: str) -> str:
    """The .env variable that holds one profile's API key."""
    return f"{CUSTOM_PROFILE_KEY_PREFIX}{profile_id}"


def derive_custom_profile_id(name: str, taken: Iterable[str] = ()) -> str:
    """A stable env-safe id for a profile name (``[A-Z0-9_]+``, unique).

    Non-ASCII names (the UI is Russian-friendly) carry no usable ASCII
    characters, so those fall back to ``CUSTOM`` plus a numeric suffix. The id
    is part of an .env variable name and never changes once created, so
    renaming a profile keeps its saved key.
    """
    base = re.sub(r"[^A-Z0-9]+", "_", str(name or "").upper()).strip("_")
    base = base[:MAX_CUSTOM_PROFILE_ID] or "CUSTOM"
    used = {str(item) for item in taken}
    if base not in used:
        return base
    index = 2
    while f"{base}_{index}" in used:
        index += 1
    return f"{base}_{index}"


def normalize_custom_profile(raw: object) -> dict | None:
    """One trustworthy profile entry, or None when it cannot be trusted.

    An id that fails the env-safe pattern drops the entry (it addresses an
    .env variable). A base URL that no longer parses loads as empty instead —
    the entry stays visible so the user can re-enter the URL, and an empty URL
    simply means "not activatable" (never a broken request).
    """
    if not isinstance(raw, dict):
        return None
    profile_id = str(raw.get("id") or "").strip().upper()
    if not CUSTOM_PROFILE_ID_RE.match(profile_id):
        return None
    name = " ".join(str(raw.get("name") or "").split())[:MAX_CUSTOM_PROFILE_NAME]
    base_url = str(raw.get("base_url") or "").strip().rstrip("/")
    if base_url:
        try:
            from analysis.custom_api import normalize_base_url

            base_url = normalize_base_url(base_url)
        except Exception:  # noqa: BLE001 - a bad stored URL must not drop the profile
            base_url = ""
    model = " ".join(str(raw.get("model") or "").split())[:MAX_CUSTOM_PROFILE_MODEL]
    key_env = str(raw.get("key_env") or "").strip()
    if not CUSTOM_PROFILE_ID_RE.match(key_env):
        key_env = custom_profile_key_env(profile_id)
    return {
        "id": profile_id,
        "name": name or profile_id,
        "base_url": base_url,
        "model": model,
        "key_env": key_env,
    }


def normalize_custom_profiles(raw: object) -> list[dict]:
    """Validate, dedupe, and cap a stored profile list (order preserved)."""
    if not isinstance(raw, list):
        return []
    profiles: list[dict] = []
    seen: set[str] = set()
    for item in raw:
        profile = normalize_custom_profile(item)
        if profile is None or profile["id"] in seen:
            continue
        seen.add(profile["id"])
        profiles.append(profile)
        if len(profiles) >= MAX_CUSTOM_PROFILES:
            break
    return profiles


def active_custom_profile(profiles: list, active_id: str) -> dict | None:
    """The active profile entry (None when the list is empty).

    An active id that matches no entry (a hand-edited file, a dropped entry)
    resolves to the first profile: the list is the source of truth and
    ``load`` rewrites the id on the next save.
    """
    entries = [item for item in (profiles or []) if isinstance(item, dict)]
    if not entries:
        return None
    for profile in entries:
        if profile.get("id") == active_id:
            return profile
    return entries[0]


# How many of the user's own asked questions the Questions tab remembers.
RECENT_QUESTIONS_LIMIT = 10

# The ring lives in its own sidecar, NOT in settings.json: every app boot
# saves settings (launch_count) from that process's in-memory snapshot, so a
# ring stored there would be wiped by the first boot of any instance that
# started before the questions were asked (or by any test run hitting the
# real file). The sidecar is re-read, merged, and atomically rewritten on
# each ask instead.
RECENT_QUESTIONS_FILE = SETTINGS_FILE.with_name("recent_questions.json")


@dataclass
class Settings:
    """Persisted user preferences.

    Field names are stable identifiers stored in JSON — do not rename them
    without a migration step. Add new fields with a default so old files
    still load.
    """

    # Recording mode: "call" | "interview" | "room" | "online" (see config.MODES)
    mode: str = "call"
    # Transcription engine: "local" | "groq" | "nemotron" | "native"
    # (see config.ENGINES)
    engine: str = "local"
    # Local Whisper model size.
    whisper_model: str = "large-v3-turbo"
    # Groq model id.
    groq_model: str = "whisper-large-v3-turbo"
    # OpenRouter random free router or an explicitly selected model.
    openrouter_model: str = DEFAULT_OPENROUTER_MODEL
    # Groq analysis model id (config.GROQ_ANALYSIS_MODELS). Distinct from the
    # transcription ``groq_model``; reuses the same GROQ_API_KEY credential.
    groq_analysis_model: str = DEFAULT_GROQ_ANALYSIS_MODEL
    # Cerebras analysis model id (config.CEREBRAS_ANALYSIS_MODELS).
    # Distinct key (CEREBRAS_API_KEY) and reasoning-effort level; the Summary
    # reasoning toggle still owns on/off.
    cerebras_model: str = DEFAULT_CEREBRAS_ANALYSIS_MODEL
    cerebras_reasoning_effort: str = DEFAULT_CEREBRAS_REASONING_EFFORT
    # Provider used for explicit summary and transcript Q&A actions.
    analysis_provider: str = "openrouter"
    # Default "summary focus": which sections a meeting analysis includes
    # ("decisions", "tasks", "questions", "chapters"; summary is always
    # produced) and the default detail level ("concise" | "standard" |
    # "detailed"). The per-meeting free-text instructions are ephemeral and
    # are never persisted here. Missing keys fill from this default.
    analysis_focus: dict = field(
        default_factory=lambda: {
            "sections": ["decisions", "tasks", "questions", "chapters"],
            "emphasis": "standard",
        }
    )
    # Named Custom API profiles: [{id, name, base_url, model, key_env}] plus
    # the active id. The list is authoritative; the two legacy fields below are
    # its projection for the active profile (see the module docstring note).
    custom_api_profiles: list = field(default_factory=list)
    custom_api_active_id: str = ""
    # OpenAI-compatible API root of the ACTIVE profile, for example
    # http://localhost:11434/v1. Kept in sync with custom_api_profiles by
    # settings.load() and by every bridge writer.
    custom_api_base_url: str = ""
    # Model of the ACTIVE profile (selected from its GET /models catalogue or
    # typed by hand).
    custom_api_model: str = ""
    # Explicit privacy opt-in. False restricts requests to providers that do
    # not collect data; some free models require True to have any endpoint.
    openrouter_allow_data_collection: bool = False
    # Language: one of config.SUPPORTED_LANGUAGES.
    language: str = "auto"
    # Interface (UI) language; allowed values live in config.UI_LANGUAGES.
    ui_language: str = "en"
    # sounddevice/pyaudio device indices/keys selected by the user. None
    # means "use the OS default" / "auto-pick".
    input_device: Any = None       # mic input (int index or name)
    loopback_device: Any = None    # system-audio loopback (int index or name)
    # Follow the current Windows default output before every Call recording.
    # A manually selected loopback sets this to False while keeping the saved
    # identity above, so users can still pin a non-default output endpoint.
    loopback_auto: bool = True
    # Source-audio format for new recordings: "opus" | "flac" | "wav".
    recording_audio_format: str = DEFAULT_RECORDING_AUDIO_FORMAT
    # Whether to delete intermediate source audio after a successful
    # transcription. The legacy key name stays stable for existing settings.
    delete_wav_after: bool = False
    # Readable copies for people (OUT-009): one folder per meeting. The place
    # is empty until the first folder is made, then a name inside the data
    # directory or the absolute path the user chose.
    meetings_folder: str = ""
    meetings_folder_auto: bool = True
    # Meetings saved before this moment (epoch seconds) get a folder only when
    # the user asks for the older ones too; -1 until the first start.
    meetings_folder_since: float = -1.0
    # Automatically save the transcript (TXT + JSON) after transcription
    # completes without requiring a manual Save click.
    auto_save_transcript: bool = True
    # Automatically write a generated summary (analysis sidecars) to the
    # meeting as soon as it completes, without a manual Save click.
    auto_save_analysis: bool = True
    # Deterministically rewrite glossary variants to their canonical spellings
    # on a committed transcript (Quick/final/improve). Off by default; the
    # one-level Undo snapshot still lets the user revert any pass.
    glossary_auto_apply: bool = False
    # Let the analysis model use its hidden-reasoning pass for the meeting
    # summary. On by default (reasoning improves factual grounding); the
    # Summary tab toggle turns it off for faster, cheaper generations.
    analysis_reasoning: bool = True
    # UI color theme: "dark" | "light".
    theme: str = "dark"
    # Visual style of the UI, independent of the dark/light theme:
    # "studio" (current amber console desk) | "indigo" (the former
    # indigo-accent look with system fonts).
    theme_style: str = "studio"
    # Whether decorative UI animations are enabled. False applies the app's
    # reduced-motion mode (an in-app override of prefers-reduced-motion,
    # default on). Essential feedback (spinners, meters, state colors) stays.
    animations: bool = True
    # Whether the frameless window opens full screen (title-bar toggle or
    # F11). Saved when the user toggles it; the host creates the next window
    # with this value. Tray hiding and minimizing never change it.
    window_fullscreen: bool = False
    # Completion sounds: the master switch plus one flag per finishing event
    # (see webapi/settings.py's sound-event allowlist). The signals are
    # synthesized in the frontend and played only while the window is
    # unfocused; ``sound_volume`` is the 0..1 level.
    sound_notifications: bool = True
    sound_summary: bool = True
    sound_transcription: bool = True
    sound_qa: bool = True
    sound_volume: float = 0.6
    # Per-event motif choice (1..3) among the frontend's audible variants.
    sound_summary_variant: int = 1
    sound_transcription_variant: int = 1
    sound_qa_variant: int = 1
    # Live (semi-streaming) transcription: transcribe Call/Online audio in
    # ~live chunks during the recording instead of only after stopping.
    live_transcription: bool = False
    # Live draft implementation. The existing bool above remains the stable
    # master switch; old settings without this field retain chunked behavior.
    live_transcription_method: str = "chunked"
    # Verified catalog model id used by the native streaming runtime.
    live_streaming_model: str = LIVE_STREAMING_MODELS[0]
    # Selected offline native model (Parakeet/GigaAM catalog id).
    native_model: str = DEFAULT_NATIVE_MODEL
    # Which local engine the sidebar Type selector restores when the user
    # comes back from Cloud: "local" | "nemotron" | "native".
    local_engine: str = "local"
    # Window length / cadence (seconds) for the live worker. Each pass
    # drains the audio captured since the previous pass.
    live_chunk_seconds: float = LIVE_CHUNK_SECONDS
    # What happens after Stop when a complete quick transcript exists.
    # "auto" is the fresh-install default: it resolves per live method (keep
    # the native streaming quick transcript; ask for the chunked method), so
    # the sentinel itself is never persisted back by the UI. Existing settings
    # migrate to auto_improve to preserve the historical full pass.
    post_stop_transcription: str = "auto"
    # Global Windows hotkeys for start/stop recording (empty = disabled).
    global_hotkey_start: str = "alt+r"
    global_hotkey_stop: str = "alt+s"
    # Installed builds check the public binary-only release repository at
    # most once per day. Manual checks remain available when this is disabled.
    automatic_update_checks: bool = True
    # Unix timestamp of the last successful release-catalogue check.
    last_update_check_at: float = 0.0
    # Legacy: whether the retired startup setup prompt was answered. A
    # finished local setup still records it; nothing reads it any more.
    local_runtime_prompt_seen: bool = False
    # Legacy: whether the retired first-run guide was completed. Still loaded
    # and saved so older builds keep reading their own value; nothing uses it.
    first_run_guide_done: bool = False
    # How many times the app has been launched. The settings writer refuses
    # to let a brand-new snapshot (1) overwrite a lived-in settings.json.
    launch_count: int = 0
    # Whether the one-time "keeps running in the tray" notice was shown (the
    # first time x hides the window). Upgrades from older builds start true.
    tray_hide_hint_seen: bool = False
    # Compute-device preference for local inference: "auto" | "cuda" | "cpu".
    # "auto" picks CUDA when an NVIDIA GPU is detected and CPU otherwise.
    local_device: str = "auto"
    # Glossary: names/terms to recognise exactly (e.g. people, products,
    # jargon). Applied to every recording on top of any per-meeting list.
    # Entries are plain strings or {term, variants} objects (same shape as
    # glossary templates); variant-free entries collapse to plain strings.
    glossary: list = field(default_factory=list)
    # Display name shown for the local user ("me") in transcripts and saved
    # files. Empty string means "show the role label 'me'".
    me_name: str = ""
    # Interview scenario (INT-001): explicit opt-in plus the persisted
    # preparation profile. Additive only — old files without these keys load
    # with interview disabled and the default empty profile.
    interview_enabled: bool = False
    interview_ghost_default: bool = True
    interview_full_autostart: bool = True
    interview_save_meeting: bool = True
    interview_quick_provider: str = ""
    interview_quick_model: str = ""
    interview_quick_fallback_provider: str = ""
    interview_quick_fallback_model: str = ""
    interview_full_provider: str = ""
    interview_full_model: str = ""
    interview_full_fallback_provider: str = ""
    interview_full_fallback_model: str = ""
    # Hidden-reasoning level per tier: off | low | medium | high.
    interview_quick_reasoning: str = "off"
    interview_full_reasoning: str = "medium"
    interview_ghost_opacity: int = 85
    interview_ghost_window: dict = field(default_factory=dict)
    interview_hotkey_quick_answer: str = "alt+1"
    interview_hotkey_full_answer: str = "alt+2"
    interview_hotkey_window: str = "alt+3"
    interview_hotkey_click_through: str = "alt+4"
    interview_hotkey_opacity_down: str = "alt+5"
    interview_hotkey_opacity_up: str = "alt+6"
    interview_hotkey_help: str = "alt+9"
    interview_profile: dict = field(
        default_factory=lambda: {
            "cv_text": "",
            "position": "",
            "style": "",
            "style_template": "",
            "instructions": "",
            "language": "auto",
            "english_level": "normal",
            "answer_format": DEFAULT_FORMAT_ID,
            "full_mode": DEFAULT_FULL_MODE,
            "experience_gap": "approach",
        }
    )
    # User answer-style templates for the preparation dialog (alpha.351):
    # [{"id", "name", "text"}], validated by analysis.interview.
    interview_style_templates: list = field(default_factory=list)
    # User answer formats (a coherent Quick + Full pair):
    # [{"id", "name", "shared", "quick", "quick_core", "full", "full_continue"}].
    interview_answer_formats: list = field(default_factory=list)
    # Root folder of the trusted Interview knowledge base; empty disables it.
    # Stored verbatim (no existence check, no clipping) so Unicode and
    # Windows separators round-trip exactly.
    interview_knowledge_dir: str = ""
    # Check questions of the preparation dialog, one per line; empty means
    # the built-in sample questions.
    interview_check_questions: str = ""
    # Named preparations (analysis.interview_profiles): [{"id", "name",
    # "profile", "knowledge_dir", "check_questions"}]. The three keys above
    # always hold the active one and win over its entry.
    interview_profiles: list = field(default_factory=list)
    interview_active_profile: str = ""
    # Meet auto-record (MEET-001…005): off by default; remembered choices are
    # keyed by the Meet link code (meet_auto.rules). Additive — old files load
    # with the feature off and no rules.
    meet_auto_record: bool = False
    meet_new_meeting: str = "ask"
    meet_stop: str = "leave"
    meet_engine: str = "nemotron"
    meet_notify: bool = True
    meet_rules: dict = field(default_factory=dict)

    # ---- validation -------------------------------------------------------
    def validate(self) -> list[str]:
        """Return a list of human-readable problems; empty list == OK."""
        problems: list[str] = []
        if not isinstance(self.analysis_focus, dict):
            problems.append("analysis_focus должно быть словарём")
        if not isinstance(self.glossary, list) or not all(
            _valid_glossary_entry(item) for item in self.glossary
        ):
            problems.append(
                "glossary должно быть списком строк или записей {term, variants}"
            )
        if not isinstance(self.me_name, str):
            problems.append("me_name должно быть строкой")
        if not isinstance(self.live_transcription, bool):
            problems.append("live_transcription должно быть true или false")
        if not isinstance(self.auto_save_analysis, bool):
            problems.append("auto_save_analysis должно быть true или false")
        if not isinstance(self.glossary_auto_apply, bool):
            problems.append("glossary_auto_apply должно быть true или false")
        if not isinstance(self.analysis_reasoning, bool):
            problems.append("analysis_reasoning должно быть true или false")
        if self.live_transcription_method not in LIVE_TRANSCRIPTION_METHODS:
            problems.append(
                "Неизвестный метод живой транскрипции: "
                f"{self.live_transcription_method!r}"
            )
        if self.live_streaming_model not in LIVE_STREAMING_MODELS:
            problems.append(
                "Неизвестная потоковая модель: "
                f"{self.live_streaming_model!r}"
            )
        native = find_live_model(self.native_model)
        if native is None or native.streaming:
            problems.append(f"Неизвестная офлайн-модель: {self.native_model!r}")
        if not isinstance(self.live_chunk_seconds, (int, float)) or self.live_chunk_seconds <= 0:
            problems.append("live_chunk_seconds должно быть положительным числом")
        if self.post_stop_transcription not in POST_STOP_TRANSCRIPTION_ACTIONS:
            problems.append(
                "Неизвестное действие после Stop: "
                f"{self.post_stop_transcription!r}"
            )
        if not isinstance(self.global_hotkey_start, str):
            problems.append("global_hotkey_start должно быть строкой")
        if not isinstance(self.global_hotkey_stop, str):
            problems.append("global_hotkey_stop должно быть строкой")
        if not isinstance(self.automatic_update_checks, bool):
            problems.append("automatic_update_checks должно быть true или false")
        if not isinstance(self.local_runtime_prompt_seen, bool):
            problems.append("local_runtime_prompt_seen должно быть true или false")
        if not isinstance(self.first_run_guide_done, bool):
            problems.append("first_run_guide_done должно быть true или false")
        if not isinstance(self.launch_count, int) or isinstance(self.launch_count, bool):
            problems.append("launch_count должно быть целым числом")
        if not isinstance(self.tray_hide_hint_seen, bool):
            problems.append("tray_hide_hint_seen должно быть true или false")
        if self.local_device not in LOCAL_DEVICES:
            problems.append(f"Неизвестное устройство локального инференса: {self.local_device!r}")
        if (
            not isinstance(self.last_update_check_at, (int, float))
            or not math.isfinite(self.last_update_check_at)
            or self.last_update_check_at < 0
        ):
            problems.append("last_update_check_at должно быть неотрицательным числом")
        if self.mode not in {m.key for m in MODES}:
            problems.append(f"Неизвестный режим: {self.mode!r}")
        if self.engine not in {e.key for e in ENGINES}:
            problems.append(f"Неизвестный движок: {self.engine!r}")
        if self.local_engine not in LOCAL_ENGINE_KEYS:
            problems.append(
                f"Неизвестный локальный движок: {self.local_engine!r}"
            )
        if self.language not in SUPPORTED_LANGUAGES:
            problems.append(f"Неизвестный язык: {self.language!r}")
        if self.whisper_model not in WHISPER_MODELS:
            problems.append(f"Неизвестная Whisper-модель: {self.whisper_model!r}")
        if self.recording_audio_format not in RECORDING_AUDIO_FORMATS:
            problems.append(
                f"Неизвестный формат записи: {self.recording_audio_format!r}"
            )
        if not isinstance(self.meetings_folder, str):
            problems.append("meetings_folder must be a string")
        if (
            isinstance(self.meetings_folder_since, bool)
            or not isinstance(self.meetings_folder_since, (int, float))
            or not math.isfinite(self.meetings_folder_since)
        ):
            problems.append("meetings_folder_since must be a finite number")
        if self.groq_model not in GROQ_MODELS:
            problems.append(f"Неизвестная Groq-модель: {self.groq_model!r}")
        if cerebras_analysis_model(self.cerebras_model) is None:
            problems.append(
                f"Неизвестная Cerebras-модель: {self.cerebras_model!r}"
            )
        if self.cerebras_reasoning_effort not in CEREBRAS_REASONING_EFFORTS:
            problems.append(
                "Неизвестный уровень reasoning Cerebras: "
                f"{self.cerebras_reasoning_effort!r}"
            )
        if not valid_openrouter_model_id(self.openrouter_model):
            problems.append("Некорректный идентификатор OpenRouter-модели")
        if self.analysis_provider not in ANALYSIS_PROVIDERS:
            problems.append(f"Неизвестный провайдер анализа: {self.analysis_provider!r}")
        if not isinstance(self.custom_api_base_url, str):
            problems.append("Custom API base URL должен быть строкой")
        if not isinstance(self.custom_api_model, str):
            problems.append("Custom API model должен быть строкой")
        if not isinstance(self.custom_api_profiles, list) or not all(
            isinstance(profile, dict)
            and isinstance(profile.get("id"), str)
            and CUSTOM_PROFILE_ID_RE.match(profile["id"])
            and isinstance(profile.get("name"), str)
            and isinstance(profile.get("base_url"), str)
            and isinstance(profile.get("model"), str)
            for profile in self.custom_api_profiles
        ):
            problems.append(
                "custom_api_profiles должно быть списком профилей Custom API"
            )
        if not isinstance(self.custom_api_active_id, str):
            problems.append("custom_api_active_id должен быть строкой")
        if self.analysis_provider == "custom":
            try:
                from analysis.custom_api import normalize_base_url

                normalize_base_url(self.custom_api_base_url)
            except Exception:
                problems.append("Некорректный Custom API base URL")
            if not self.custom_api_model.strip():
                problems.append("Не выбрана модель Custom API")
        if not isinstance(self.openrouter_allow_data_collection, bool):
            problems.append("OpenRouter data collection должна быть true или false")
        if self.theme not in {"dark", "light"}:
            problems.append(f"Неизвестная тема: {self.theme!r}")
        if self.theme_style not in {"studio", "indigo"}:
            problems.append(f"Неизвестный стиль темы: {self.theme_style!r}")
        if not isinstance(self.animations, bool):
            problems.append("animations должно быть true или false")
        if not isinstance(self.window_fullscreen, bool):
            problems.append("window_fullscreen должно быть true или false")
        for name in (
            "sound_notifications",
            "sound_summary",
            "sound_transcription",
            "sound_qa",
        ):
            if not isinstance(getattr(self, name), bool):
                problems.append(f"{name} должно быть true или false")
        if (
            isinstance(self.sound_volume, bool)
            or not isinstance(self.sound_volume, (int, float))
            or not math.isfinite(self.sound_volume)
            or not 0.0 <= self.sound_volume <= 1.0
        ):
            problems.append("sound_volume должно быть числом от 0 до 1")
        for name in (
            "sound_summary_variant",
            "sound_transcription_variant",
            "sound_qa_variant",
        ):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value not in (1, 2, 3):
                problems.append(f"{name} должно быть числом 1, 2 или 3")
        if self.ui_language not in UI_LANGUAGES:
            problems.append("Неизвестный язык интерфейса: %r" % (self.ui_language,))
        if not isinstance(self.interview_enabled, bool):
            problems.append("interview_enabled должно быть true или false")
        for key in ("interview_ghost_default", "interview_full_autostart", "interview_save_meeting"):
            if not isinstance(getattr(self, key), bool):
                problems.append(f"{key} must be a boolean")
        if (isinstance(self.interview_ghost_opacity, bool)
                or not isinstance(self.interview_ghost_opacity, (int, float))
                or not 20 <= self.interview_ghost_opacity <= 100):
            problems.append("interview_ghost_opacity must be between 20 and 100")
        for tier in ("quick", "full"):
            for suffix in ("provider", "fallback_provider"):
                key = f"interview_{tier}_{suffix}"
                if getattr(self, key) not in ("", "openrouter", "groq", "cerebras", "custom"):
                    problems.append(f"{key} is not a supported provider")
        from analysis.interview import REASONING_LEVELS

        for tier in ("quick", "full"):
            key = f"interview_{tier}_reasoning"
            if getattr(self, key) not in REASONING_LEVELS:
                problems.append(f"{key} is not a supported reasoning level")
        try:
            normalize_user_formats(self.interview_answer_formats)
        except ValueError:
            problems.append("interview_answer_formats contains invalid formats")
        if not isinstance(self.interview_profile, dict):
            problems.append("interview_profile должно быть словарём")
        else:
            try:
                from analysis.interview import normalize_profile

                normalize_profile(self.interview_profile)
            except Exception as exc:  # noqa: BLE001 - surface bounds/language as a problem
                problems.append(f"interview_profile: {exc}")
        try:
            from analysis.interview import normalize_style_templates

            normalize_style_templates(self.interview_style_templates)
        except Exception as exc:  # noqa: BLE001 - surface malformed templates as a problem
            problems.append(f"interview_style_templates: {exc}")
        if not isinstance(self.interview_knowledge_dir, str):
            problems.append("interview_knowledge_dir must be a string")
        from analysis.interview_profiles import MAX_CHECK_QUESTIONS_CHARS, find

        if (not isinstance(self.interview_check_questions, str)
                or len(self.interview_check_questions) > MAX_CHECK_QUESTIONS_CHARS):
            problems.append("interview_check_questions must be a string within its limit")
        if not isinstance(self.interview_profiles, list) or not all(
            isinstance(entry, dict) for entry in self.interview_profiles
        ):
            problems.append("interview_profiles must be a list of profiles")
        elif self.interview_profiles and find(
            self.interview_profiles, self.interview_active_profile
        ) is None:
            problems.append("interview_active_profile names no profile")
        from meet_auto import rules as _meet_rules

        for key in ("meet_auto_record", "meet_notify"):
            if not isinstance(getattr(self, key), bool):
                problems.append(f"{key} must be a boolean")
        for key, choices in (
            ("meet_new_meeting", _meet_rules.NEW_MEETING_CHOICES),
            ("meet_stop", _meet_rules.STOP_CHOICES),
            ("meet_engine", _meet_rules.ENGINE_CHOICES),
        ):
            if getattr(self, key) not in choices:
                problems.append(f"{key} is not a supported choice")
        if not isinstance(self.meet_rules, dict) or _meet_rules.normalize_rules(
            self.meet_rules
        ) != self.meet_rules:
            problems.append("meet_rules contains invalid meetings")
        return problems

    # ---- (de)serialization ------------------------------------------------
    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        if self.interview_profiles:
            # The active profile is written as the top-level keys hold it.
            from analysis.interview_profiles import current_entry, sync_active

            data["interview_profiles"], data["interview_active_profile"] = sync_active(
                self.interview_profiles, self.interview_active_profile, current_entry(self),
            )
        extra = getattr(self, "_extra", None)
        if extra:
            known = {f.name for f in dataclass_fields(self)}
            for key, value in extra.items():
                if key not in known:
                    data[key] = value
        return data


def load_recent_questions(
    path: Path = RECENT_QUESTIONS_FILE,
) -> list[str]:
    """Read the asked-questions ring; any damage degrades to an empty list."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    if not isinstance(raw, list):
        return []
    return [entry for entry in raw if isinstance(entry, str) and entry.strip()]


def record_recent_question(
    question: str,
    path: Path = RECENT_QUESTIONS_FILE,
) -> list[str]:
    """Put ``question`` at the head of the asked-questions ring.

    The sidecar is re-read on every call so concurrent app instances cannot
    overwrite each other's entries. Uniqueness is case-insensitive on
    trimmed text and the newest spelling wins; whitespace-only input is
    ignored; the ring never exceeds ``RECENT_QUESTIONS_LIMIT`` entries. The
    write is atomic and returns the fresh ring.
    """
    clean = str(question or "").strip()
    if not clean:
        return load_recent_questions(path)
    key = clean.casefold()
    rest = [
        entry
        for entry in load_recent_questions(path)
        if entry.strip().casefold() != key
    ]
    ring = [clean, *rest][:RECENT_QUESTIONS_LIMIT]
    tmp = path.with_suffix(path.suffix + ".tmp")
    try:
        tmp.write_text(
            json.dumps(ring, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        tmp.replace(path)
    except OSError as exc:
        log.warning("settings: failed to save %s: %s", path, exc)
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
    return ring


def _windows_ui_language() -> str:
    """Windows display language like "ru_RU"; raises anywhere else."""
    import ctypes
    import locale

    lcid = ctypes.windll.kernel32.GetUserDefaultUILanguage()
    return locale.windows_locale.get(int(lcid), "")


def detect_os_ui_language() -> str:
    """Best-effort OS UI language for fresh installs; falls back to "en"."""
    try:
        name = _windows_ui_language()
    except Exception:
        return "en"
    code = name.split("_")[0].lower()
    return code if code in UI_LANGUAGES else "en"


class SettingsClobberError(Exception):
    """A fresh first-launch snapshot was refused over a lived-in file.

    Raised by ``save`` (see ``_refuse_fresh_snapshot_clobber``); the bridge
    catches it and surfaces its generic save-failed warning, while the log
    and the ``settings.json.rescued-*`` copy carry the details.
    """


def _read_settings_object(path: Path) -> dict | None:
    """Parse one settings JSON file; ``None`` when missing or damaged."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        log.warning("settings: failed to read %s (%s)", path, exc)
        return None
    if not isinstance(raw, dict):
        log.warning("settings: top-level JSON is not an object in %s", path)
        return None
    return raw


def _recover_backup_raw(path: Path) -> dict | None:
    """The newest readable backup generation for ``path``, or ``None``.

    Order matters: ``.bak`` is the previous generation and ``.bak2`` the
    one before it, so both must be gone or damaged before a lost or
    clobbered settings file turns into unrecoverable data loss.
    """
    for candidate in (
        path.with_suffix(path.suffix + ".bak"),
        path.with_suffix(path.suffix + ".bak2"),
    ):
        if not candidate.exists():
            continue
        raw = _read_settings_object(candidate)
        if raw is not None:
            log.warning(
                "settings: %s is missing or damaged; recovered the last good "
                "copy from %s",
                path,
                candidate,
            )
            return raw
    return None


# A missing file has this fingerprint, so a snapshot loaded on a first launch
# descends from "no file yet".
_ABSENT_FILE = "absent"


def _file_fingerprint(path: Path) -> str | None:
    """SHA-256 of the file's bytes, ``_ABSENT_FILE`` without a file, ``None``
    when it cannot be read (then nothing can be shown to descend from it)."""
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except FileNotFoundError:
        return _ABSENT_FILE
    except OSError:
        return None


def _path_key(path: Path) -> str:
    return os.path.normcase(os.path.abspath(path))


def _mark_descent(settings: Settings, path: Path, fingerprint: str | None) -> None:
    """Record which state of ``path`` this in-memory snapshot descends from.

    Like ``_extra`` this rides on the instance, outside the dataclass fields,
    so it is never written to disk and a fresh ``Settings()`` carries none.
    """
    settings._descends_from = None if fingerprint is None else (_path_key(path), fingerprint)


def _descends_from_current_file(settings: Settings, path: Path) -> bool:
    """Whether ``settings`` was loaded from, or last saved as, the file that is
    on disk now: then a save is the user's own edit of it, however fresh the
    snapshot looks. A file another writer changed since no longer matches."""
    origin = getattr(settings, "_descends_from", None)
    if not origin or origin[0] != _path_key(path):
        return False
    current = _file_fingerprint(path)
    return current is not None and current == origin[1]


def _interview_preparation_configured(profile: object) -> bool:
    """Whether an interview profile carries user-configured preparation.

    Counts a non-empty textual ``cv_text``/``position``/``instructions`` value,
    or an explicit (non-``"auto"``) supported response language. Mangled shapes
    (a non-dict profile, non-string fields, an unknown language) read as
    garbage, never as irreplaceable user data — the same load-grade validation
    policy the glossary/me-name checks below use.
    """
    if not isinstance(profile, dict):
        return False
    for key in ("cv_text", "position", "style", "instructions"):
        value = profile.get(key)
        if isinstance(value, str) and value.strip():
            return True
    if profile.get("full_mode") in ("manual_continue", "standalone"):
        return True
    if profile.get("experience_gap") == "own":
        return True
    answer_format = profile.get("answer_format")
    if isinstance(answer_format, str) and answer_format.strip() not in ("", DEFAULT_FORMAT_ID):
        return True
    language = profile.get("language")
    if isinstance(language, str):
        clean = language.strip().lower()
        if clean and clean != "auto" and clean in SUPPORTED_LANGUAGES:
            return True
    return False


def _move_interview_style_into_rules(profile: dict) -> None:
    """Fold the former "Answer style" text into the personal rules.

    The preparation dialog no longer has a separate style section, so a saved
    style would otherwise keep shaping answers with no place to see or edit
    it. The text is appended as written; when the joined rules would exceed
    their limit both fields stay untouched and the style is still sent.
    """
    from analysis.interview import MAX_INSTRUCTIONS_CHARS

    style = profile.get("style")
    rules = profile.get("instructions")
    if not isinstance(style, str) or not style.strip() or not isinstance(rules, str):
        return
    joined = f"{rules.rstrip()}\n\n{style.strip()}" if rules.strip() else style.strip()
    if len(joined) > MAX_INSTRUCTIONS_CHARS:
        return
    profile["instructions"] = joined
    profile["style"] = ""
    profile["style_template"] = ""


def _interview_answer_formats_configured(value: object) -> bool:
    return bool(coerce_user_formats(value))


def _interview_knowledge_dir_configured(value: object) -> bool:
    """Whether a stored Interview knowledge folder is real user preparation.

    Only a non-blank string counts; a mangled JSON type reads as garbage,
    never as irreplaceable user data.
    """
    return isinstance(value, str) and bool(value.strip())


def _refuse_fresh_snapshot_clobber(settings: Settings, path: Path) -> None:
    """Never let a first-launch snapshot replace a lived-in file.

    Twice (2026-09-21 and 2026-09-22) an unguarded writer saved its
    in-memory snapshot — a fresh ``Settings()`` — straight over the live
    settings.json, silently deleting Custom API profiles, the display
    name, and the global glossary. The signature is unmistakable: the
    incoming state is brand new (``launch_count <= 1``, nothing user
    configured) while the on-disk file carries real data. When that
    happens, the on-disk file is copied to ``settings.json.rescued-<ts>``
    and the write is refused instead of silently replacing it.

    Content alone cannot tell such a stray snapshot from a real first launch:
    turning Interview on and off again leaves a fresh-looking snapshot over
    a file that says Interview (BUG-056). So a snapshot that descends from
    the file now on disk — loaded from it, or the last thing saved to it —
    is always the user's own edit and goes through.
    """
    if not path.exists():
        return
    if int(settings.launch_count or 0) > 1:
        return
    if settings.custom_api_profiles or settings.glossary or settings.me_name:
        return
    from analysis.interview_profiles import configured as _interview_profiles_configured

    if settings.interview_enabled is True or _interview_preparation_configured(
        settings.interview_profile
    ) or settings.interview_style_templates or _interview_answer_formats_configured(
        settings.interview_answer_formats
    ) or _interview_knowledge_dir_configured(
        settings.interview_knowledge_dir
    ) or _interview_profiles_configured(settings.interview_profiles):
        return
    if _descends_from_current_file(settings, path):
        return
    on_disk = _read_settings_object(path)
    if on_disk is None:
        return
    disk_count = on_disk.get("launch_count")
    if isinstance(disk_count, bool) or not isinstance(disk_count, int):
        disk_count = 0
    # Judge the on-disk file by load()-grade validation, not raw truthiness:
    # a hand-mangled value ("launch_count": "n/a", a glossary of numbers)
    # must read as garbage to overwrite, never as irreplaceable user data.
    disk_glossary = on_disk.get("glossary")
    disk_me = on_disk.get("me_name")
    lived_in = (
        disk_count > 1
        or bool(normalize_custom_profiles(on_disk.get("custom_api_profiles")))
        or (
            isinstance(disk_glossary, list)
            and bool(disk_glossary)
            and all(_valid_glossary_entry(item) for item in disk_glossary)
        )
        or (isinstance(disk_me, str) and bool(disk_me.strip()))
        or on_disk.get("interview_enabled") is True
        or _interview_preparation_configured(on_disk.get("interview_profile"))
        or (
            isinstance(on_disk.get("interview_style_templates"), list)
            and bool(on_disk.get("interview_style_templates"))
        )
        or _interview_answer_formats_configured(on_disk.get("interview_answer_formats"))
        or _interview_knowledge_dir_configured(
            on_disk.get("interview_knowledge_dir")
        )
        or _interview_profiles_configured(on_disk.get("interview_profiles"))
    )
    if not lived_in:
        return
    rescue = path.with_name(
        "{}.rescued-{}{}".format(
            path.stem, time.strftime("%Y%m%d-%H%M%S"), path.suffix
        )
    )
    kept = ""
    try:
        shutil.copy2(path, rescue)
        kept = f"; the previous file is kept at {rescue}"
    except OSError:
        log.warning("settings: could not write the rescue copy", exc_info=True)
    log.error(
        "settings: refused a fresh first-launch snapshot over the lived-in "
        "%s%s",
        path,
        kept,
    )
    raise SettingsClobberError(f"refusing to clobber {path}{kept}")


# Languages the Nemotron streaming model decodes (the live catalogue in
# live_model_manager; a test keeps the two in step). Where the spoken
# language is one of them, the first transcription path is Nemotron: about
# 550 MB, no GPU and no key, live text while people talk, and the Interview
# mode works. Every other language starts on Whisper small.
NEMOTRON_FIRST_LANGUAGES = ("en", "es", "de", "fr", "pt", "ru", "ja", "zh")
FIRST_WHISPER_MODEL = "small"


def first_engine_for_language(language: str) -> str:
    """'nemotron' or 'local': the engine a new user is offered first."""
    code = str(language or "en").lower().replace("_", "-").split("-")[0]
    return "nemotron" if code in NEMOTRON_FIRST_LANGUAGES else "local"


def fresh_install_settings(language: str) -> Settings:
    """Defaults of a brand-new install: the OS language and the engine it suits.

    Starting on the recommended engine keeps the sidebar and the readiness
    row under the record disc naming the same thing; nothing is downloaded
    until the user presses that row's button.
    """
    ui_language = language if language in UI_LANGUAGES else "en"
    if first_engine_for_language(ui_language) == "nemotron":
        return Settings(
            ui_language=ui_language,
            engine="nemotron",
            local_engine="nemotron",
            live_transcription=True,
            live_transcription_method="streaming",
        )
    return Settings(
        ui_language=ui_language,
        engine="local",
        local_engine="local",
        whisper_model=FIRST_WHISPER_MODEL,
    )


def load(path: Path = SETTINGS_FILE) -> Settings:
    """Load settings from disk, falling back to defaults on any error.

    The result remembers the file state it was read from (taken before the
    read, so a file changing meanwhile reads as changed), which lets ``save``
    tell the user's own edits from a stray fresh snapshot.
    """
    fingerprint = _file_fingerprint(path)
    settings = _load(path)
    _mark_descent(settings, path, fingerprint)
    return settings


def _load(path: Path) -> Settings:
    """Read and normalize ``path``; see ``load``.

    Missing keys are filled from defaults, so a partial or old settings.json
    still loads. A missing file seeds `ui_language` from the OS (fresh-install
    autodetect) and the first engine from it (``fresh_install_settings``); a
    corrupt file is an *existing* file and keeps the default `"en"`. When the file is missing or unreadable, the backup generations
    (``.bak``, then ``.bak2``) are tried first — a deleted or clobbered
    settings file recovers instead of degrading to defaults. We never raise
    from here; a GUI should be able to call this unconditionally on startup.
    """
    raw = _read_settings_object(path)
    if raw is None:
        raw = _recover_backup_raw(path)
    if raw is None:
        if not path.exists():
            log.info("settings: file missing, using defaults -> %s", path)
            # Defensive: detect_os_ui_language() normally validates, but never
            # let an unsupported code reach Settings on a fresh install.
            return fresh_install_settings(detect_os_ui_language())
        log.warning("settings: no readable copy of %s left; using defaults", path)
        return Settings()

    # Merge stored over defaults so unknown keys are ignored and missing
    # keys are filled in. Unknown keys are not dropped: they ride on the
    # instance (``_extra``) and ``save`` writes them back, so an older build
    # saving over a newer file round-trips fields it does not understand
    # instead of silently deleting them (the alpha lost a whole profiles
    # list this way).
    merged = Settings().to_dict()
    extra: dict[str, Any] = {}
    for key, value in raw.items():
        if key in merged:
            merged[key] = value
        else:
            extra[key] = value

    # Older builds stored an OpenRouter-style "groq/" prefix which the
    # official Groq transcription API does not accept.
    if isinstance(merged.get("groq_model"), str):
        merged["groq_model"] = merged["groq_model"].removeprefix("groq/")
    if not isinstance(merged.get("openrouter_allow_data_collection"), bool):
        merged["openrouter_allow_data_collection"] = False
    if merged.get("analysis_provider") not in ANALYSIS_PROVIDERS:
        merged["analysis_provider"] = "openrouter"
    # A stale or hand-edited Groq analysis model falls back to the catalog
    # default so the provider stays usable without a settings edit.
    if groq_analysis_model(merged.get("groq_analysis_model")) is None:
        merged["groq_analysis_model"] = DEFAULT_GROQ_ANALYSIS_MODEL
    if cerebras_analysis_model(merged.get("cerebras_model")) is None:
        merged["cerebras_model"] = DEFAULT_CEREBRAS_ANALYSIS_MODEL
    if merged.get("cerebras_reasoning_effort") not in CEREBRAS_REASONING_EFFORTS:
        merged["cerebras_reasoning_effort"] = DEFAULT_CEREBRAS_REASONING_EFFORT
    if not isinstance(merged.get("custom_api_base_url"), str):
        merged["custom_api_base_url"] = ""
    else:
        merged["custom_api_base_url"] = merged["custom_api_base_url"].strip().rstrip("/")
    if not isinstance(merged.get("custom_api_model"), str):
        merged["custom_api_model"] = ""
    else:
        merged["custom_api_model"] = merged["custom_api_model"].strip()

    # Named Custom API profiles. A file that predates them (single base
    # URL/model pair, one CUSTOM_API_KEY in .env) migrates into profile #1 on
    # first load, named "Custom" and pointing at the legacy key variable, so
    # an existing installation keeps working without reconfiguration. The
    # legacy pair then becomes a pure projection of the active profile: this
    # is what the analysis transport, the glossary readiness check, and the
    # frontend store read, while the user edits the list.
    profiles = normalize_custom_profiles(merged.get("custom_api_profiles"))
    active_id = str(merged.get("custom_api_active_id") or "").strip().upper()
    if not profiles:
        legacy_url = merged["custom_api_base_url"]
        legacy_model = merged["custom_api_model"]
        if legacy_url or legacy_model:
            profiles = [{
                "id": "CUSTOM",
                "name": "Custom",
                "base_url": legacy_url,
                "model": legacy_model,
                "key_env": LEGACY_CUSTOM_KEY_ENV,
            }]
            active_id = "CUSTOM"
            log.info("settings: migrated the single Custom API slot into a profile")
    active_profile = active_custom_profile(profiles, active_id)
    merged["custom_api_profiles"] = profiles
    merged["custom_api_active_id"] = (
        str(active_profile["id"]) if active_profile else ""
    )
    merged["custom_api_base_url"] = (
        str(active_profile["base_url"]) if active_profile else ""
    )
    merged["custom_api_model"] = (
        str(active_profile["model"]) if active_profile else ""
    )
    if merged["analysis_provider"] == "custom":
        try:
            from analysis.custom_api import normalize_base_url

            merged["custom_api_base_url"] = normalize_base_url(
                merged["custom_api_base_url"]
            )
        except Exception:
            merged["analysis_provider"] = "openrouter"
        if not merged["custom_api_model"]:
            merged["analysis_provider"] = "openrouter"
    if merged.get("theme") not in {"dark", "light"}:
        merged["theme"] = "dark"
    if merged.get("theme_style") not in {"studio", "indigo"}:
        merged["theme_style"] = "studio"
    if not isinstance(merged.get("animations"), bool):
        merged["animations"] = True
    if not isinstance(merged.get("window_fullscreen"), bool):
        merged["window_fullscreen"] = False
    for name in (
        "sound_notifications",
        "sound_summary",
        "sound_transcription",
        "sound_qa",
    ):
        if not isinstance(merged.get(name), bool):
            merged[name] = True
    volume = merged.get("sound_volume")
    if (
        isinstance(volume, bool)
        or not isinstance(volume, (int, float))
        or not math.isfinite(volume)
    ):
        merged["sound_volume"] = 0.6
    else:
        merged["sound_volume"] = min(1.0, max(0.0, float(volume)))
    for name in (
        "sound_summary_variant",
        "sound_transcription_variant",
        "sound_qa_variant",
    ):
        value = merged.get(name)
        if isinstance(value, bool) or not isinstance(value, int) or value not in (1, 2, 3):
            merged[name] = 1
    if not isinstance(merged.get("glossary_auto_apply"), bool):
        merged["glossary_auto_apply"] = False
    if not isinstance(merged.get("live_transcription"), bool):
        merged["live_transcription"] = False
    if merged.get("live_transcription_method") not in LIVE_TRANSCRIPTION_METHODS:
        merged["live_transcription_method"] = "chunked"
    if merged.get("live_streaming_model") not in LIVE_STREAMING_MODELS:
        merged["live_streaming_model"] = LIVE_STREAMING_MODELS[0]
    native = find_live_model(merged.get("native_model", ""))
    if native is None or native.streaming:
        merged["native_model"] = DEFAULT_NATIVE_MODEL
    if merged.get("local_engine") not in LOCAL_ENGINE_KEYS:
        merged["local_engine"] = "local"
    # Model-responsibility coupling: Whisper/Groq can only run chunked live,
    # the Nemotron model is inherently a streaming engine, and the native
    # offline engine has no live pass at all. Normalizing here means an old
    # ``local + streaming`` file loads as ``local + chunked`` and never
    # reaches the UI as a combination the backend refuses.
    if merged.get("engine") == "nemotron":
        merged["live_transcription"] = True
        merged["live_transcription_method"] = "streaming"
        merged["local_engine"] = "nemotron"
    elif merged.get("engine") == "native":
        merged["live_transcription"] = False
        merged["live_transcription_method"] = "chunked"
        merged["local_engine"] = "native"
    else:
        if merged.get("engine") == "local":
            merged["local_engine"] = "local"
        if merged.get("live_transcription_method") == "streaming":
            merged["live_transcription_method"] = "chunked"
    # Interview answers from the streaming transcript only. Older builds could
    # persist it beside another engine, which hid every Interview control; such
    # a file loads as Call, where choosing Interview switches the engine.
    if merged.get("mode") == "interview" and merged.get("engine") not in STREAMING_ENGINE_KEYS:
        merged["mode"] = "call"
    if "post_stop_transcription" not in raw:
        # Every file reaching this branch belongs to an existing installation;
        # preserve its historical automatic full pass. A missing file returned
        # Settings() above and therefore keeps the new-install "ask" default.
        merged["post_stop_transcription"] = "auto_improve"
    elif merged.get("post_stop_transcription") not in POST_STOP_TRANSCRIPTION_ACTIONS:
        merged["post_stop_transcription"] = "auto_improve"
    if not isinstance(merged.get("live_chunk_seconds"), (int, float)) or merged.get("live_chunk_seconds") <= 0:
        merged["live_chunk_seconds"] = 30.0
    elif not math.isfinite(merged["live_chunk_seconds"]):
        merged["live_chunk_seconds"] = 30.0
    elif merged["live_chunk_seconds"] < 1.0:
        merged["live_chunk_seconds"] = 1.0
    elif merged["live_chunk_seconds"] > 600.0:
        merged["live_chunk_seconds"] = 600.0
    if not isinstance(merged.get("global_hotkey_start"), str):
        merged["global_hotkey_start"] = "alt+r"
    if not isinstance(merged.get("global_hotkey_stop"), str):
        merged["global_hotkey_stop"] = "alt+s"
    if not isinstance(merged.get("automatic_update_checks"), bool):
        merged["automatic_update_checks"] = True
    if not isinstance(merged.get("local_runtime_prompt_seen"), bool):
        merged["local_runtime_prompt_seen"] = False
    if not isinstance(merged.get("first_run_guide_done"), bool):
        merged["first_run_guide_done"] = False
    if not isinstance(merged.get("launch_count"), int) or isinstance(merged.get("launch_count"), bool):
        merged["launch_count"] = 0
    if not isinstance(raw.get("tray_hide_hint_seen"), bool):
        # Someone who already used an older build knows x hides to the tray;
        # only a genuinely new user gets the one-time notice.
        merged["tray_hide_hint_seen"] = merged["launch_count"] > 1
    if merged.get("local_device") not in LOCAL_DEVICES:
        merged["local_device"] = "auto"
    if merged.get("recording_audio_format") not in RECORDING_AUDIO_FORMATS:
        merged["recording_audio_format"] = DEFAULT_RECORDING_AUDIO_FORMAT
    if not isinstance(merged.get("meetings_folder"), str):
        merged["meetings_folder"] = ""
    if not isinstance(merged.get("meetings_folder_auto"), bool):
        merged["meetings_folder_auto"] = True
    since = merged.get("meetings_folder_since")
    if isinstance(since, bool) or not isinstance(since, (int, float)) or not math.isfinite(since):
        merged["meetings_folder_since"] = -1.0
    if (
        not isinstance(merged.get("last_update_check_at"), (int, float))
        or not math.isfinite(merged["last_update_check_at"])
        or merged["last_update_check_at"] < 0
    ):
        merged["last_update_check_at"] = 0.0

    if "ui_language" not in raw:
        # An absent preference, including one migrated from an older release,
        # must never make Russian the implicit interface default.
        merged["ui_language"] = "en"

    raw_glossary = merged.get("glossary")
    if not isinstance(raw_glossary, list):
        merged["glossary"] = []
    else:
        merged["glossary"] = [
            item for item in raw_glossary if _valid_glossary_entry(item)
        ]

    if not isinstance(merged.get("me_name"), str):
        merged["me_name"] = ""
    else:
        merged["me_name"] = merged["me_name"].strip()

    # The interview scenario belongs to the Interview mode: the mode is the
    # only switch, so a stale stored flag must never arm the card or a session
    # in Call/Room/Online.
    merged["interview_enabled"] = merged.get("mode") == "interview"
    for key in ("interview_ghost_default", "interview_full_autostart", "interview_save_meeting"):
        if not isinstance(merged.get(key), bool):
            merged[key] = True
    opacity = merged.get("interview_ghost_opacity", 85)
    if (isinstance(opacity, bool) or not isinstance(opacity, (int, float))
            or not math.isfinite(opacity)):
        opacity = 85
    merged["interview_ghost_opacity"] = max(20, min(100, int(opacity)))
    geometry = merged.get("interview_ghost_window")
    if not isinstance(geometry, dict) or not all(
        isinstance(geometry.get(key), int) and not isinstance(geometry.get(key), bool)
        and abs(geometry[key]) <= 1000000 for key in ("x", "y", "w", "h")
    ) or geometry.get("w", 0) < 200 or geometry.get("h", 0) < 120:
        merged["interview_ghost_window"] = {}
    else:
        merged["interview_ghost_window"] = {key: geometry[key] for key in ("x", "y", "w", "h")}
    for tier in ("quick", "full"):
        for suffix in ("provider", "fallback_provider", "model", "fallback_model"):
            key = f"interview_{tier}_{suffix}"
            if not isinstance(merged.get(key), str):
                merged[key] = ""
            if suffix.endswith("provider") and merged[key] not in ("", "openrouter", "groq", "cerebras", "custom"):
                merged[key] = ""
    from analysis.interview import normalize_reasoning_level

    for tier in ("quick", "full"):
        key = f"interview_{tier}_reasoning"
        merged[key] = normalize_reasoning_level(merged.get(key), tier)
    for index, action in enumerate(("quick_answer", "full_answer", "window", "click_through", "opacity_down", "opacity_up"), 1):
        key = f"interview_hotkey_{action}"
        if not isinstance(merged.get(key), str):
            merged[key] = f"alt+{index}"
    if not isinstance(merged.get("interview_hotkey_help"), str):
        merged["interview_hotkey_help"] = "alt+9"
    merged["interview_answer_formats"] = coerce_user_formats(merged.get("interview_answer_formats"))
    # The older global autostart switch decides until preparation names a mode.
    inherited_full_mode = full_mode_from_autostart(merged.get("interview_full_autostart"))
    def coerce_interview_profile(raw_profile: dict) -> dict[str, Any]:
        # Missing fields default safely; provided values are kept as-is so
        # validate() (via normalize_profile) can flag over-limit text or an
        # unknown language instead of silently clipping user data here.
        profile: dict[str, Any] = {
            "cv_text": "",
            "position": "",
            "style": "",
            "style_template": "",
            "instructions": "",
            "language": "auto",
            "english_level": "normal",
            "answer_format": DEFAULT_FORMAT_ID,
            "full_mode": inherited_full_mode,
            "experience_gap": "approach",
        }
        for key in profile:
            if key in raw_profile and raw_profile[key] is not None:
                profile[key] = raw_profile[key]
        if not isinstance(profile.get("language"), str):
            profile["language"] = "auto"
        # UI-only fields: garbage resets to the default instead of failing
        # validation of an otherwise intact preparation.
        if profile.get("full_mode") not in FULL_MODES:
            profile["full_mode"] = inherited_full_mode
        if not format_exists(profile.get("answer_format"), merged["interview_answer_formats"]):
            profile["answer_format"] = DEFAULT_FORMAT_ID
        if profile.get("english_level") not in ("normal", "b2", "b1"):
            profile["english_level"] = "normal"
        if profile.get("experience_gap") not in ("approach", "own"):
            profile["experience_gap"] = "approach"
        _move_interview_style_into_rules(profile)
        if not isinstance(profile.get("style_template"), str) or len(profile["style_template"]) > 80:
            profile["style_template"] = ""
        return profile

    raw_profile = merged.get("interview_profile")
    merged["interview_profile"] = coerce_interview_profile(
        raw_profile if isinstance(raw_profile, dict) else {}
    )
    from analysis.interview import coerce_style_templates
    from analysis import interview_profiles as _profiles

    merged["interview_style_templates"] = coerce_style_templates(
        merged.get("interview_style_templates")
    )
    if not isinstance(merged.get("interview_knowledge_dir"), str):
        merged["interview_knowledge_dir"] = ""
    if not isinstance(merged.get("interview_check_questions"), str):
        merged["interview_check_questions"] = ""
    # A stored list ends with an active entry equal to the top-level
    # preparation. With no list (a file from before profiles, or nobody ever
    # touched profiles) it stays empty: the bridge shows the preparation as
    # the one migrated profile and the first profile action writes the list.
    profiles = _profiles.coerce_profiles(merged.get("interview_profiles"), coerce_interview_profile)
    if profiles:
        profiles, merged["interview_active_profile"] = _profiles.sync_active(
            profiles,
            merged.get("interview_active_profile"),
            {
                "profile": merged["interview_profile"],
                "knowledge_dir": merged["interview_knowledge_dir"],
                "check_questions": merged["interview_check_questions"],
            },
        )
    else:
        merged["interview_active_profile"] = ""
    merged["interview_profiles"] = profiles
    from meet_auto.rules import normalize_meet_settings

    normalize_meet_settings(merged)

    settings = Settings(**merged)
    # Round-trip stash for keys this build does not know (see the merge
    # loop above). ``to_dict`` re-emits them; a key that later becomes a
    # real field is dropped from the stash so the field always wins.
    settings._extra = extra
    for problem in settings.validate():
        log.warning("settings: %s", problem)
    return settings


def _backup_generations(path: Path) -> tuple[Path, Path]:
    """``(.bak, .bak2)`` — the previous generation and the one before it."""
    return (
        path.with_suffix(path.suffix + ".bak"),
        path.with_suffix(path.suffix + ".bak2"),
    )


def _rotate_backups(path: Path, incoming: Path) -> None:
    """Keep two generations of the previous file before the atomic swap.

    ``.bak`` holds the file as it was before this save and ``.bak2`` the
    generation before that. A no-op save (identical bytes) rotates nothing,
    so repeated preference churn cannot burn through the generations: after
    one bad write, both the previous and the pre-previous copy stay
    recoverable. Best-effort by design — a backup failure must never fail
    the save.
    """
    backup, backup2 = _backup_generations(path)
    if not path.exists():
        return
    try:
        current = path.read_bytes()
        if incoming.read_bytes() == current:
            return
        if backup.exists():
            if backup.read_bytes() == current:
                # .bak already holds exactly this generation; shifting the
                # ring would only duplicate it.
                return
            if backup2.exists():
                backup2.unlink()
            shutil.copy2(backup, backup2)
        backup.unlink(missing_ok=True)
        shutil.copy2(path, backup)
    except OSError:
        log.warning("settings: could not refresh the .bak backups", exc_info=True)


def save(settings: Settings, path: Path = SETTINGS_FILE) -> None:
    """Persist settings to disk and propagate failures to the UI boundary."""
    _refuse_fresh_snapshot_clobber(settings, path)
    tmp = path.with_suffix(path.suffix + ".tmp")
    try:
        tmp.write_text(
            json.dumps(settings.to_dict(), indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        # Fingerprint our own bytes, not the target after the swap, so a
        # writer racing in right after it never passes for our descent.
        written = _file_fingerprint(tmp)
        _rotate_backups(path, tmp)
        tmp.replace(path)
        _mark_descent(settings, path, written)
    except OSError as exc:
        log.error("settings: failed to save %s: %s", path, exc)
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
        raise

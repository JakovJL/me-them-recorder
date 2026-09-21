"""User settings persistence (plan item 13).

Source runs keep settings.json in the project; frozen releases store it under
the current user's LocalAppData. Settings are written immediately after each
successful preference change. On load we merge stored values over defaults so
new keys added in later versions don't break old config files.
"""
from __future__ import annotations

import json
import logging
import math
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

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

    # Recording mode: "call" | "room" | "online" (see config.MODES)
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
    # OpenAI-compatible API root (for example http://localhost:11434/v1).
    custom_api_base_url: str = ""
    # Model selected from the Custom API GET /models catalogue.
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
    # Output directory override; None = config.OUTPUT_DIR.
    output_dir: Any = None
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
    # Whether the installed-build local setup choice has been shown.  Source
    # runs do not use the separate runtime and ignore this flag.
    local_runtime_prompt_seen: bool = False
    # Whether the first-run guide has been completed. False keeps the guide
    # eligible to show on the next launch.
    first_run_guide_done: bool = False
    # How many times the app has been launched; paces the first-run guide.
    launch_count: int = 0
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
        if self.ui_language not in UI_LANGUAGES:
            problems.append("Неизвестный язык интерфейса: %r" % (self.ui_language,))
        return problems

    # ---- (de)serialization ------------------------------------------------
    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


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


def load(path: Path = SETTINGS_FILE) -> Settings:
    """Load settings from disk, falling back to defaults on any error.

    Missing keys are filled from defaults, so a partial or old settings.json
    still loads. A missing file seeds `ui_language` from the OS (fresh-install
    autodetect); a corrupt file is an *existing* file and keeps the default
    `"en"`. We never raise from here; a GUI should be able to call this
    unconditionally on startup.
    """
    file_existed = path.exists()
    if not file_existed:
        log.info("settings: file missing, using defaults -> %s", path)
        language = detect_os_ui_language()
        # Defensive: detect_os_ui_language() normally validates, but never
        # let an unsupported code reach Settings on a fresh install.
        return Settings(
            ui_language=language if language in UI_LANGUAGES else "en"
        )

    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        log.warning("settings: failed to read %s (%s), using defaults", path, exc)
        return Settings()

    if not isinstance(raw, dict):
        log.warning("settings: top-level JSON is not an object, using defaults")
        return Settings()

    # Merge stored over defaults so unknown keys are ignored and missing
    # keys are filled in.
    merged = Settings().to_dict()
    for key, value in raw.items():
        if key in merged:
            merged[key] = value
        else:
            log.debug("settings: ignoring unknown key %r", key)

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
    if merged.get("local_device") not in LOCAL_DEVICES:
        merged["local_device"] = "auto"
    if merged.get("recording_audio_format") not in RECORDING_AUDIO_FORMATS:
        merged["recording_audio_format"] = DEFAULT_RECORDING_AUDIO_FORMAT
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

    settings = Settings(**merged)
    for problem in settings.validate():
        log.warning("settings: %s", problem)
    return settings


def save(settings: Settings, path: Path = SETTINGS_FILE) -> None:
    """Persist settings to disk and propagate failures to the UI boundary."""
    tmp = path.with_suffix(path.suffix + ".tmp")
    try:
        tmp.write_text(
            json.dumps(settings.to_dict(), indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        tmp.replace(path)
    except OSError as exc:
        log.error("settings: failed to save %s: %s", path, exc)
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
        raise

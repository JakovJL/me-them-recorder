"""Central configuration: paths, device defaults, and constants.

No runtime logic lives here — only values and small derived helpers.
User-editable settings (last selected devices, mode, engine, language)
live in settings.json and are managed by settings.py.
"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

# --- Version ---------------------------------------------------------------
# Canonical application version (single source of truth). The value here is
# the only place the number is defined; AGENTS.md documents the strict SemVer
# policy for bumping it, and README.md/AGENTS.md text must stay in sync with
# this string. Format: MAJOR.MINOR.PATCH[-pre][.N] (see AGENTS.md "Versioning").
APP_VERSION = "0.1.0-alpha.93"

# Public binary-only repository used by the built-in updater. The private
# source repository is intentionally not queried by installed applications.
UPDATE_REPOSITORY = "JakovJL/me-them-recorder-releases"

# Public support contacts shown in the application and documentation.
CONTACT_NAME = "Naliahach Yakau"
CONTACT_TELEGRAM = "@Jkstons"
CONTACT_EMAIL = "mr.nalegach@gmail.com"

# --- Paths -----------------------------------------------------------------
# Bundled resources are immutable, while recordings/settings/models must
# survive application upgrades. Source runs intentionally keep the historical
# project-local layout; a frozen release uses the current user's LocalAppData.
RESOURCE_DIR = Path(__file__).resolve().parent
APP_DIR = RESOURCE_DIR  # Backward-compatible alias for internal imports.
IS_FROZEN = bool(getattr(sys, "frozen", False))


def resolve_data_dir(
    *,
    frozen: bool | None = None,
    environ: dict[str, str] | None = None,
    home: Path | None = None,
) -> Path:
    """Resolve the writable application root without touching the filesystem.

    ``ME_THEM_DATA_DIR`` is primarily for portable diagnostics and release
    smoke tests. Development remains project-local; installed builds default
    to ``%LOCALAPPDATA%/MeThemRecorder``.
    """
    values = os.environ if environ is None else environ
    override = str(values.get("ME_THEM_DATA_DIR") or "").strip()
    if override:
        return Path(override).expanduser().resolve()
    is_frozen = IS_FROZEN if frozen is None else frozen
    if not is_frozen:
        return RESOURCE_DIR
    local_app_data = str(values.get("LOCALAPPDATA") or "").strip()
    if local_app_data:
        return Path(local_app_data).expanduser().resolve() / "MeThemRecorder"
    user_home = Path.home() if home is None else home
    return user_home / "AppData" / "Local" / "MeThemRecorder"


DATA_DIR = resolve_data_dir()
RECORDINGS_DIR = DATA_DIR / "recordings"
OUTPUT_DIR = DATA_DIR / "output"
LOGS_DIR = DATA_DIR / "logs"
SETTINGS_FILE = DATA_DIR / "settings.json"
ENV_FILE = DATA_DIR / ".env"
MODELS_CACHE = DATA_DIR / "models"
UPDATES_DIR = DATA_DIR / "updates"
RUNTIME_DIR = DATA_DIR / "runtime"
RUNTIME_DOWNLOADS_DIR = DATA_DIR / "runtime-downloads"

# The optional local inference stack is shipped independently from the small
# application installer.  Keeping this identifier stable lets users reuse the
# same Torch/CUDA/WhisperX bundle across normal application updates.
LOCAL_RUNTIME_VERSION = "cu121-v1"
LOCAL_RUNTIME_RELEASE_TAG = "local-runtime-v1"
LOCAL_RUNTIME_ASSET = f"MeThemRecorder-LocalRuntime-{LOCAL_RUNTIME_VERSION}.tar.zst"
LOCAL_RUNTIME_INDEX_ASSET = (
    f"MeThemRecorder-LocalRuntime-{LOCAL_RUNTIME_VERSION}.index.json"
)
# Ordered newest-first. A future runtime can become preferred without making
# already-installed compatible versions disappear from the application.
LOCAL_RUNTIME_COMPATIBLE_VERSIONS = (LOCAL_RUNTIME_VERSION,)
# Keep every GitHub Release asset comfortably below the strict 2 GiB limit.
LOCAL_RUNTIME_PART_BYTES = 1_900_000_000
LOCAL_RUNTIME_ESTIMATED_DOWNLOAD_BYTES = 1_920_000_000
LOCAL_RUNTIME_ESTIMATED_DISK_BYTES = 4_900_000_000

# The recorder keeps source audio until the user saves with automatic source-
# audio deletion enabled or explicitly clears the recordings folder from the UI.
RECORDINGS_STORAGE_LIMIT_BYTES = 5 * 1024**3

for _p in (
    RECORDINGS_DIR,
    OUTPUT_DIR,
    LOGS_DIR,
    MODELS_CACHE,
):
    _p.mkdir(parents=True, exist_ok=True)

# --- Audio -----------------------------------------------------------------
# Common target sample rate for Whisper / pyannote input. Everything is
# resampled to this mono before inference (preprocess stage, plan item 3).
MODEL_SAMPLE_RATE = 16000

# Default capture sample rate. Devices often run at 44100 or 48000; the
# recording layer keeps both source tracks on a shared session timeline and
# resamples only when the selected codec requires another supported rate.
CAPTURE_SAMPLE_RATE = 48000

# Channels per stream. Both mic and loopback are captured as mono: for the
# "Call" mode the streams are already separated by device, so stereo brings
# no extra information and doubles the data.
CAPTURE_CHANNELS = 1

# Source-audio format used after Stop. Opus is the recommended compact speech
# format; FLAC and WAV remain available for lossless archival/compatibility.
RECORDING_AUDIO_FORMATS = ("opus", "flac", "wav")
DEFAULT_RECORDING_AUDIO_FORMAT = "opus"

# Live (semi-streaming) transcription: how often the worker drains newly
# captured audio and sends one window to the engine. Each window is
# transcribed independently and concatenated; the engine stays hot in the
# pool so the per-chunk cost is just inference, not model load.
LIVE_CHUNK_SECONDS = 30.0

# --- Whisper / diarization defaults ---------------------------------------
# Anti-hallucination thresholds are centralized in transcribe/params.py.
# Default local model size; "medium" is a good speed/accuracy tradeoff on a
# 4 GB GPU (RTX 3050 laptop) at int8_float16.
DEFAULT_WHISPER_MODEL = "large-v3-turbo"
WHISPER_MODELS = ("small", "medium", "large-v3-turbo", "large-v3")

# Default CTranslate2 compute type. int8_float16 fits comfortably in 4 GB
# VRAM while keeping good accuracy. See transcribe/whisperx_engine.py for
# the VRAM-aware fallback to int8 (CPU) when needed (plan item 7).
DEFAULT_COMPUTE_TYPE = "int8_float16"

# --- Groq ------------------------------------------------------------------
# Whisper-large-v3-turbo: fast, accurate, cheap. Other options surfaced in GUI.
GROQ_MODELS = ("whisper-large-v3-turbo", "whisper-large-v3")

# VAD-based chunking for Groq (plan item 6). The API caps single requests at
# ~25 MB / ~30 min; we stay well under that for reliability and to enable
# retry-per-chunk on 429s.
GROQ_CHUNK_SECONDS = 600  # 10 minutes
GROQ_CHUNK_OVERLAP_SECONDS = 2
GROQ_MAX_RETRIES = 5

# --- Optional meeting analysis --------------------------------------------
# The automatic free router is the safe default. A user may pin another
# OpenRouter defaults to its random free router; settings may pin any model.
DEFAULT_OPENROUTER_MODEL = "openrouter/free"
ANALYSIS_PROVIDERS = ("openrouter", "custom")


def valid_openrouter_model_id(value: object) -> bool:
    """Return whether value has OpenRouter's required provider/model shape."""
    if not isinstance(value, str) or any(char.isspace() for char in value):
        return False
    provider, separator, model = value.partition("/")
    return bool(provider and separator and model and "/" not in model)

# --- Output ----------------------------------------------------------------

# Supported transcript languages offered in the GUI. "auto" lets Whisper
# detect; "ru"/"en" force the language (plan item 5 — never hardcode "ru").
SUPPORTED_LANGUAGES = ("auto", "ru", "en")

# Interface (UI) languages offered in Settings. Distinct from the
# transcription `language` codes in SUPPORTED_LANGUAGES.
UI_LANGUAGES = (
    "en",
    "ru",
    "de",
    "es",
    "fr",
    "pt",
    "zh",
    "ja",
    "ko",
    "tr",
    "it",
    "pl",
    "uk",
    "id",
    "vi",
)

@dataclass(frozen=True)
class ChoiceMeta:
    """Key/label pair used by mode and engine selectors."""

    key: str
    label: str


ENGINES = (
    ChoiceMeta("local", "Локально (WhisperX)"),
    ChoiceMeta("groq", "Groq API"),
)


MODES = (
    ChoiceMeta("call", "Звонок (микрофон + системный звук)"),
    ChoiceMeta("room", "Комната (диаризация)"),
)

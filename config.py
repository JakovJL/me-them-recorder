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
APP_VERSION = "0.1.0-alpha.356"

# Single source for the HTTP User-Agent on every outbound request
# (analysis transports, updater, credential checks). Groq/Cerebras sit
# behind Cloudflare, which 403s (error 1010) the bare python-urllib
# signature, so all outbound HTTP must carry this header.
USER_AGENT = f"MeThemRecorder/{APP_VERSION}"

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
# Named glossary templates (see templates.py) — a separate store from
# settings.json so large, independently changing term sets never couple to
# the per-preference settings writes.
TEMPLATES_FILE = DATA_DIR / "templates.json"
# Starter templates are bundled with the immutable application resources.
# A frozen first run uses them only while the writable store is absent; once
# the user saves or deletes templates, their DATA_DIR file is authoritative.
BUNDLED_TEMPLATES_FILE = RESOURCE_DIR / "templates.json"
# Personal glossary templates merged over the shared store at startup. In
# source runs this file sits at the project root and is gitignored (it may
# hold private terms the team does not want in the repository); frozen builds
# keep it beside the shared file in the user's data directory. Saves never
# write these templates back into templates.json.
LOCAL_TEMPLATES_FILE = DATA_DIR / "templates.local.json"
ENV_FILE = DATA_DIR / ".env"
MODELS_CACHE = DATA_DIR / "models"
UPDATES_DIR = DATA_DIR / "updates"
RUNTIME_DIR = DATA_DIR / "runtime"
RUNTIME_DOWNLOADS_DIR = DATA_DIR / "runtime-downloads"
LIVE_MODELS_DIR = MODELS_CACHE / "live"
LIVE_RUNTIME_DIR = DATA_DIR / "live-runtimes"
LIVE_DOWNLOADS_DIR = DATA_DIR / "live-downloads"
LIVE_RUNTIME_VERSION = "transcribe-cpp-0.2.3-63a44d9-protocol-1-livefix4"

# The optional local inference stack is shipped independently from the small
# application installer.  Keeping these identifiers stable lets users reuse the
# same Torch/WhisperX bundle across normal application updates.  V4 ships two
# device variants from one release tag: a CUDA build for NVIDIA GPUs and a
# CPU-only build (same WhisperX stack, CPU torch wheels) for machines without
# an NVIDIA GPU.
# V4 is the pyannote-4 / community-1 GPU stack: torch 2.8.0+cu126 (bundled
# cuDNN 9), whisperx 3.8.6, ctranslate2 4.8.2.  The previous V3 worker
# (torch 2.3.1+cu121, pyannote 3.3.2) remains compatible for
# already-installed users and is still listed below; V2 and V1 predate the
# worker protocol and device split.
LOCAL_RUNTIME_VERSION = "cu126-v4"
LOCAL_RUNTIME_CPU_VERSION = "cpu-v4"
LOCAL_RUNTIME_LEGACY_VERSION = "cu121-v1"
LOCAL_RUNTIME_RELEASE_TAG = "local-runtime-v4"


def local_runtime_asset_name(version: str) -> str:
    return f"MeThemRecorder-LocalRuntime-{version}.tar.zst"


def local_runtime_index_name(version: str) -> str:
    return f"MeThemRecorder-LocalRuntime-{version}.index.json"


LOCAL_RUNTIME_ASSET = local_runtime_asset_name(LOCAL_RUNTIME_VERSION)
LOCAL_RUNTIME_INDEX_ASSET = local_runtime_index_name(LOCAL_RUNTIME_VERSION)
# Ordered newest-first per device variant.  The previous CUDA v3 line stays
# listed so already-installed builds keep working (it is downloaded from its
# own frozen release tag); the V2 and V1 workers predate the current protocol
# and are kept only as the legacy fallback.
LOCAL_RUNTIME_COMPATIBLE_VERSIONS = (
    LOCAL_RUNTIME_VERSION,
    LOCAL_RUNTIME_CPU_VERSION,
    "cu121-v3",
    "cpu-v3",
    LOCAL_RUNTIME_LEGACY_VERSION,
)
# Keep every GitHub Release asset comfortably below the strict 2 GiB limit.
LOCAL_RUNTIME_PART_BYTES = 1_900_000_000
# (download, disk) estimates per variant shown before the index is fetched.
# v4 measured against the built archives (2026-09-27): CUDA splits into two
# parts at 1.9 GB each (2.005 GB total, 4.34 GB installed); CPU stays a
# single 0.31 GB asset (0.92 GB installed).
LOCAL_RUNTIME_SIZE_ESTIMATES = {
    LOCAL_RUNTIME_VERSION: (2_100_000_000, 4_400_000_000),
    LOCAL_RUNTIME_CPU_VERSION: (350_000_000, 950_000_000),
    "cu121-v3": (1_920_000_000, 4_900_000_000),
    "cpu-v3": (950_000_000, 2_300_000_000),
    "cu121-v2": (1_920_000_000, 4_900_000_000),
    "cpu-v2": (950_000_000, 2_300_000_000),
    LOCAL_RUNTIME_LEGACY_VERSION: (1_920_000_000, 4_900_000_000),
}
LOCAL_RUNTIME_ESTIMATED_DOWNLOAD_BYTES = LOCAL_RUNTIME_SIZE_ESTIMATES[
    LOCAL_RUNTIME_VERSION
][0]
LOCAL_RUNTIME_ESTIMATED_DISK_BYTES = LOCAL_RUNTIME_SIZE_ESTIMATES[
    LOCAL_RUNTIME_VERSION
][1]

# Compute-device preference for local inference.  "auto" picks CUDA when an
# NVIDIA GPU is detected and CPU otherwise; explicit values override.
LOCAL_DEVICES = ("auto", "cuda", "cpu")

# The recorder keeps source audio until the user saves with automatic source-
# audio deletion enabled or explicitly clears the recordings folder from the UI.
RECORDINGS_STORAGE_LIMIT_BYTES = 5 * 1024**3

for _p in (
    RECORDINGS_DIR,
    OUTPUT_DIR,
    LOGS_DIR,
    MODELS_CACHE,
    LIVE_MODELS_DIR,
    LIVE_RUNTIME_DIR,
    LIVE_DOWNLOADS_DIR,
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
LIVE_TRANSCRIPTION_METHODS = ("chunked", "streaming")
POST_STOP_TRANSCRIPTION_ACTIONS = ("auto", "ask", "auto_improve", "keep_quick")
LIVE_STREAMING_MODELS = (
    "nemotron-3.5-asr-streaming-0.6b-Q4_K_M",
    "nemotron-3.5-asr-streaming-0.6b-Q5_K_M",
    "nemotron-3.5-asr-streaming-0.6b-Q8_0",
)
DEFAULT_LIVE_STREAMING_MODEL = LIVE_STREAMING_MODELS[0]


def resolve_post_stop_action(action: str, live_method: str, engine: str = "local") -> str:
    """Resolve the method/engine-aware post-Stop default to a concrete action.

    ``"auto"`` is the fresh-install default and is deliberately not a visible
    radio choice. Streaming keeps its quick transcript on other engines; the
    Nemotron engine instead runs its fast offline full-file decode, which is
    measurably better than the live draft. Explicit choices (including the
    ``auto_improve`` migration value) pass through unchanged.
    """
    if action != "auto":
        return action
    if engine == "nemotron":
        return "nemotron_final"
    if engine == "native":
        return "native_final"
    return "keep_quick" if live_method == "streaming" else "ask"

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
ANALYSIS_PROVIDERS = ("openrouter", "groq", "cerebras", "custom")

# Curated Groq analysis catalog (free/Developer-tier facts from Groq's docs;
# they float, the runtime truth lives in the X-RateLimit-* response headers,
# which the transport logs). ``max_chunk_chars`` bounds one transcript part so
# a request plus its answer fit the model's minute window: compound runs at
# 70K tokens/min and keeps the standard 24k split, the gpt-oss/qwen family is
# capped at 8K tokens/min where 24k characters of Russian text (~8-12K tokens)
# would 429 on the very first request — 12k keeps the round trip inside the
# window. ``strict_tpm`` drives the settings-UI selection warning.
GROQ_ANALYSIS_MODELS = (
    {
        "id": "groq/compound",
        "name": "Compound",
        "family": "compound",
        "context_length": 131072,
        "max_chunk_chars": 24000,
        "strict_tpm": False,
    },
    {
        "id": "groq/compound-mini",
        "name": "Compound Mini",
        "family": "compound",
        "context_length": 131072,
        "max_chunk_chars": 24000,
        "strict_tpm": False,
    },
    {
        "id": "openai/gpt-oss-120b",
        "name": "GPT-OSS 120B",
        "family": "gpt-oss",
        "context_length": 131072,
        "max_chunk_chars": 12000,
        "strict_tpm": True,
    },
    {
        "id": "openai/gpt-oss-20b",
        "name": "GPT-OSS 20B",
        "family": "gpt-oss",
        "context_length": 131072,
        "max_chunk_chars": 12000,
        "strict_tpm": True,
    },
    {
        "id": "qwen/qwen3.8-27b",
        "name": "Qwen3 8B×27B (preview)",
        "family": "qwen",
        "context_length": 131042,
        "max_chunk_chars": 12000,
        "strict_tpm": True,
    },
)
DEFAULT_GROQ_ANALYSIS_MODEL = "groq/compound"


def groq_analysis_model(model_id: object) -> dict | None:
    """Return the catalog entry for ``model_id`` or ``None`` when unknown."""
    if not isinstance(model_id, str):
        return None
    return next(
        (model for model in GROQ_ANALYSIS_MODELS if model["id"] == model_id.strip()),
        None,
    )


# Curated Cerebras analysis catalog (public model list + account-specific
# limits; the truth lives in the x-ratelimit-* response headers, which the
# transport logs). ``max_chunk_chars`` bounds one transcript part so the
# request plus its answer fits the account's tokens-per-minute window:
# gpt-oss-120b sits on the trial window (5 RPM / 30K uncached TPM) and keeps
# the 12k strict split, qwen-3.8-27b has the wider Developer-grade window and
# keeps the standard 24k split. ``strict_tpm`` drives the settings-UI
# selection warning; prices feed the preflight cost estimate as USD per one
# million tokens (the estimate's unit), while the result footer still shows
# only real token counts — Cerebras reports no cost).
CEREBRAS_ANALYSIS_MODELS = (
    {
        "id": "qwen-3.8-27b",
        "name": "Qwen 3.8 27B",
        "family": "qwen",
        "context_length": 131072,
        "max_chunk_chars": 24000,
        "strict_tpm": False,
        "reasoning_off": True,
        "prompt_price": 0.99,
        "completion_price": 1.49,
    },
    {
        "id": "gpt-oss-120b",
        "name": "GPT-OSS 120B",
        "family": "gpt-oss",
        "context_length": 131072,
        "max_chunk_chars": 12000,
        "strict_tpm": True,
        "reasoning_off": False,
        "prompt_price": 0.35,
        "completion_price": 0.75,
    },
)
DEFAULT_CEREBRAS_ANALYSIS_MODEL = "qwen-3.8-27b"
# Reasoning effort sent to Cerebras models when the Summary reasoning toggle
# is on. gpt-oss-120b accepts low/medium/high (medium is its default and it
# cannot disable reasoning at all); qwen-3.8-27b additionally accepts "none",
# which the reasoning-off toggle sends for it.
CEREBRAS_REASONING_EFFORTS = ("low", "medium", "high")
DEFAULT_CEREBRAS_REASONING_EFFORT = "medium"


def cerebras_analysis_model(model_id: object) -> dict | None:
    """Return the catalog entry for ``model_id`` or ``None`` when unknown."""
    if not isinstance(model_id, str):
        return None
    return next(
        (
            model
            for model in CEREBRAS_ANALYSIS_MODELS
            if model["id"] == model_id.strip()
        ),
        None,
    )


def valid_openrouter_model_id(value: object) -> bool:
    """Return whether value has OpenRouter's required provider/model shape."""
    if not isinstance(value, str) or any(char.isspace() for char in value):
        return False
    provider, separator, model = value.partition("/")
    return bool(provider and separator and model and "/" not in model)

# --- Output ----------------------------------------------------------------

# Supported transcript languages offered in the GUI. The first launch markets
# are English/Russian plus major European languages; Japanese and Chinese are
# available but explicitly labelled beta for the live Nemotron path until the
# product corpus gate has measured them.
SUPPORTED_LANGUAGES = ("auto", "en", "ru", "es", "de", "fr", "pt", "ja", "zh")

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
    ChoiceMeta("nemotron", "Nemotron (локально)"),
    ChoiceMeta("native", "Parakeet/GigaAM (офлайн-финал)"),
)

# Engines that run inference on this machine. Used by the sidebar Type
# selector and the live-method coupling rules: ``local``/``groq`` can only
# run chunked live (or stay off), ``nemotron`` is inherently a streaming
# engine, and ``native`` has no live pass at all.
LOCAL_ENGINE_KEYS = ("local", "nemotron", "native")
STREAMING_ENGINE_KEYS = ("nemotron",)


def capture_mode(mode: str) -> str:
    """Interview has its own UI identity and the same audio path as Call."""
    return "call" if mode == "interview" else mode


MODES = (
    ChoiceMeta("call", "Звонок (микрофон + системный звук)"),
    ChoiceMeta("interview", "Interview"),
    ChoiceMeta("room", "Комната (диаризация)"),
    ChoiceMeta("online", "Онлайн-комната (микрофон + системный звук, диаризация)"),
)

"""Central configuration: paths, device defaults, and constants.

No runtime logic lives here — only values and small derived helpers.
User-editable settings (last selected devices, mode, engine, language)
live in settings.json and are managed by settings.py.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

# --- Version ---------------------------------------------------------------
# Canonical application version (single source of truth). The value here is
# the only place the number is defined; AGENTS.md documents the strict SemVer
# policy for bumping it, and README.md/AGENTS.md text must stay in sync with
# this string. Format: MAJOR.MINOR.PATCH[-pre][.N] (see AGENTS.md "Versioning").
APP_VERSION = "0.1.0-alpha.3"

# --- Paths -----------------------------------------------------------------
APP_DIR = Path(__file__).resolve().parent
RECORDINGS_DIR = APP_DIR / "recordings"
OUTPUT_DIR = APP_DIR / "output"
LOGS_DIR = APP_DIR / "logs"
SETTINGS_FILE = APP_DIR / "settings.json"
ENV_FILE = APP_DIR / ".env"
MODELS_CACHE = APP_DIR / "models"

for _p in (RECORDINGS_DIR, OUTPUT_DIR, LOGS_DIR, MODELS_CACHE):
    _p.mkdir(parents=True, exist_ok=True)

# --- Audio -----------------------------------------------------------------
# Common target sample rate for Whisper / pyannote input. Everything is
# resampled to this mono before inference (preprocess stage, plan item 3).
MODEL_SAMPLE_RATE = 16000

# Default capture sample rate. Devices often run at 44100 or 48000; we
# resample both streams to this common rate before writing WAV so the two
# channel files share a clock domain (plan item 1 — clock-drift mitigation).
CAPTURE_SAMPLE_RATE = 48000

# Block size (frames) handed to the recorder callback. With a 0.1 s latency
# target at 48 kHz this is 4800 frames.
CAPTURE_BLOCKSIZE = 1024

# Channels per stream. Both mic and loopback are captured as mono: for the
# "Call" mode the streams are already separated by device, so stereo brings
# no extra information and doubles the data.
CAPTURE_CHANNELS = 1

# --- Whisper / diarization defaults ---------------------------------------
# Anti-hallucination thresholds are centralized in transcribe/params.py.
# Default local model size; "medium" is a good speed/accuracy tradeoff on a
# 4 GB GPU (RTX 3050 laptop) at int8_float16.
DEFAULT_WHISPER_MODEL = "medium"
WHISPER_MODELS = ("small", "medium", "large-v3")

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

# --- Output ----------------------------------------------------------------
TXT_TIME_FMT = "[%H:%M:%S]"  # wall-clock style is reserved; here we format offsets
# We actually format offsets like [00:00:03]; see output.py.

# Supported transcript languages offered in the GUI. "auto" lets Whisper
# detect; "ru"/"en" force the language (plan item 5 — never hardcode "ru").
SUPPORTED_LANGUAGES = ("auto", "ru", "en")


@dataclass(frozen=True)
class EngineMeta:
    """Static metadata about a transcription engine, used by the GUI."""

    key: str
    label: str
    needs_cloud: bool


ENGINES = (
    EngineMeta("local", "Локально (WhisperX)", needs_cloud=False),
    EngineMeta("groq", "Groq API", needs_cloud=True),
)


@dataclass(frozen=True)
class ModeMeta:
    """Static metadata about a recording mode, used by the GUI."""

    key: str
    label: str
    needs_diarization: bool


MODES = (
    ModeMeta("call", "Звонок (микрофон + системный звук)", needs_diarization=False),
    ModeMeta("room", "Комната (диаризация)", needs_diarization=True),
)

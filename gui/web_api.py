"""Web bridge: a pywebview js_api that ports the former App GUI logic.

No tkinter. State/events are pushed onto self._events (queue.Queue) and
drained by poll(), which the frontend calls on a timer. The transcription
worker and generation-token guard are preserved from the old App class.
"""
from __future__ import annotations

import copy
import ctypes
from ctypes import wintypes
from contextlib import nullcontext
import logging
import math
import os
import queue
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

import webview
import updater
import model_manager
import runtime_manager

from credentials import current_tokens, delete_token, TOKEN_NAMES
from mcp import registration as mcp_registration

from config import (
    ANALYSIS_PROVIDERS,
    APP_VERSION,
    BUNDLED_TEMPLATES_FILE,
    CONTACT_EMAIL,
    CONTACT_NAME,
    CONTACT_TELEGRAM,
    DEFAULT_GROQ_ANALYSIS_MODEL,
    DEFAULT_OPENROUTER_MODEL,
    ENGINES,
    GROQ_ANALYSIS_MODELS,
    GROQ_MODELS,
    LIVE_STREAMING_MODELS,
    LIVE_TRANSCRIPTION_METHODS,
    LOCAL_DEVICES,
    LOCAL_ENGINE_KEYS,
    LOCAL_TEMPLATES_FILE,
    MODELS_CACHE,
    MODES,
    OUTPUT_DIR,
    POST_STOP_TRANSCRIPTION_ACTIONS,
    RECORDING_AUDIO_FORMATS,
    resolve_post_stop_action,
    RECORDINGS_DIR,
    RECORDINGS_STORAGE_LIMIT_BYTES,
    SUPPORTED_LANGUAGES,
    TEMPLATES_FILE,
    UI_LANGUAGES,
    WHISPER_MODELS,
    groq_analysis_model,
    valid_openrouter_model_id,
)
from settings import Settings, load, save
from templates import (
    MAX_TEMPLATE_NAME_CHARS,
    STORE_VERSION,
    clean_template_name,
    delete_template,
    find_template,
    load_templates,
    load_templates_with_fallback,
    merge_local_templates,
    save_templates,
    upsert_template,
)

from analysis.core import MAX_CHUNK_CHARS
from analysis.core import AnalysisCancelled as _AnalysisCancelled
from audio.mic_test import MicTest

log = logging.getLogger(__name__)

POLL_MS = 200
MISSING_CALLBACK_GRACE_SECONDS = 3.0
QUIET_SIGNAL_GRACE_SECONDS = 15.0
QUIET_SIGNAL_DBFS = -50.0
# A channel whose captured timeline is this far shorter than the session
# stalled during recording (e.g. a WASAPI loopback that stopped feeding).
# Capture timestamps are compact, so a later recovery cannot locate the exact
# gap; the writer pads the missing duration with silence at the end. Surface
# the amount of lost audio instead of claiming a complete transcript.
CAPTURE_STALL_WARNING_SECONDS = 60.0
EMPTY_SIGNAL_DBFS = -80.0
MAX_SPEAKER_NAME_CHARS = 60
# Matches the frontend meeting-name input maxlength.
MAX_MEETING_TITLE_CHARS = 120
MIN_SPEAKER_LIMIT = 2
MAX_SPEAKER_LIMIT = 10
# Audio extensions accepted by the "transcribe a chosen audio file" importer.
# Decoding stays engine-owned: WhisperX/Groq load the path themselves, so the
# list is the dialog filter rather than a soundfile capability claim. A file
# that fails to decode surfaces through the normal transcription-error stage.
_IMPORT_AUDIO_EXTS = (
    ".wav", ".flac", ".ogg", ".opus", ".mp3", ".m4a", ".aac", ".wma", ".aiff",
)
_IMPORT_DIALOG_FILTER = (
    "Audio files (*.wav;*.flac;*.ogg;*.opus;*.mp3;*.m4a;*.aac;*.wma;*.aiff)",
    "All files (*.*)",
)
# Upper bound on files accepted by one batch-transcription job. Keeps the
# queue list usable and bounds the recordings/ copies created up front.
MAX_BATCH_FILES = 200
# How long "wait and save" on exit gives an in-flight analysis to finish and
# persist before the app exits anyway. Bounds the shutdown so a wedged request
# cannot hang the exit forever; one full provider request fits comfortably.
EXIT_ANALYSIS_WAIT_SECONDS = 120.0
# Live summary-phase emissions (`analysis_phase`) are throttled to at most
# four per second: enough for a breathing UI, few enough to never flood the
# bridge queue while a provider streams hundreds of deltas.
_ANALYSIS_PHASE_EMIT_INTERVAL = 0.25
# The reasoning tail shown while the model thinks keeps only the last N
# characters — a rolling window, not the full (unknowable) stream.
_ANALYSIS_REASONING_WINDOW_CHARS = 350

_TRANSCRIPTION_CONTROL_EVENTS = frozenset(
    {
        "state",
        "status",
        "has_wav",
        "has_transcript",
        "transcription_state",
        "error",
        "storage",
        "level",
        "timer",
        "channel_health",
        "capture_warning",
        "devices",
        "analysis_state",
        "analysis_progress",
        "analysis_phase",
        "analysis_error",
        "analysis_done",
        "question_state",
        "question_progress",
        "question_error",
        "question_done",
        "question_reset",
        "question_restore",
        "meeting_history",
        "meeting_loaded",
        "update",
    }
)

CF_UNICODETEXT = 13  # Standard clipboard format for UTF-16 text (Windows).
GMEM_MOVEABLE = 0x0002

_user32 = ctypes.windll.user32
_kernel32 = ctypes.windll.kernel32

_user32.OpenClipboard.argtypes = (wintypes.HWND,)
_user32.OpenClipboard.restype = wintypes.BOOL
_user32.EmptyClipboard.argtypes = ()
_user32.EmptyClipboard.restype = wintypes.BOOL
_user32.SetClipboardData.argtypes = (wintypes.UINT, wintypes.HANDLE)
_user32.SetClipboardData.restype = wintypes.HANDLE
_user32.CloseClipboard.argtypes = ()
_user32.CloseClipboard.restype = wintypes.BOOL
_kernel32.GlobalAlloc.argtypes = (wintypes.UINT, ctypes.c_size_t)
_kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
_kernel32.GlobalLock.argtypes = (wintypes.HGLOBAL,)
_kernel32.GlobalLock.restype = wintypes.LPVOID
_kernel32.GlobalUnlock.argtypes = (wintypes.HGLOBAL,)
_kernel32.GlobalUnlock.restype = wintypes.BOOL


def _set_clipboard(text: str) -> None:
    """Copy text to the Windows clipboard via Win32 API (no extra deps).

    Raises OSError/WindowsError if the clipboard is unavailable (e.g. held by
    another app). The clipboard takes ownership of the allocated HGLOBAL.
    """
    size = (len(text) + 1) * ctypes.sizeof(ctypes.c_wchar)
    hmem = _kernel32.GlobalAlloc(GMEM_MOVEABLE, size)
    if not hmem:
        raise ctypes.WinError()
    ptr = _kernel32.GlobalLock(hmem)
    try:
        ctypes.memmove(ptr, ctypes.c_wchar_p(text), size)
    finally:
        _kernel32.GlobalUnlock(hmem)
    if not _user32.OpenClipboard(0):
        raise ctypes.WinError()
    try:
        _user32.EmptyClipboard()
        if not _user32.SetClipboardData(CF_UNICODETEXT, hmem):
            raise ctypes.WinError()
    finally:
        _user32.CloseClipboard()


@dataclass
class DeviceChoice:
    label: str
    info: Optional[object]
    automatic: bool = False


def _key_for_label(metas, label: str) -> str:
    for m in metas:
        if m.label == label:
            return m.key
    return metas[0].key


def _label_for(metas, key: str) -> str:
    for m in metas:
        if m.key == key:
            return m.label
    return metas[0].label


def _msg(key: str, **params) -> dict:
    """Build a locale-agnostic message payload.

    The backend never translates: it emits an i18n key plus substitution
    parameters, and the frontend dictionaries (frontend/src/lib/i18n/) own
    every human-readable string.
    """
    return {"key": key, "params": params}


class _BatchFileError(Exception):
    """Carry a locale-agnostic message payload for one failed batch file."""

    def __init__(self, payload: dict) -> None:
        super().__init__(payload.get("key", "error.unexpected"))
        self.payload = payload


class _TranscriptionCancelled(Exception):
    """Internal cooperative stop signal for a transcription worker."""


# Windows device names that are invalid as any filename component even with
# an extension (CON, PRN, AUX, NUL, COM1-9, LPT1-9). Batch stems come from
# user filenames, so unlike ``meeting_<timestamp>`` stems they can collide.
_WINDOWS_RESERVED_STEMS = frozenset(
    {"con", "prn", "aux", "nul"}
    | {f"com{i}" for i in range(1, 10)}
    | {f"lpt{i}" for i in range(1, 10)}
)


def _sanitize_batch_stem(name: str) -> str:
    """Turn a source filename stem into a safe, readable output stem.

    Keeps letters/digits/dash/underscore (Unicode-aware, so Cyrillic names
    survive) and collapses everything else into dashes. The result must pass
    ``output._safe_stem``: no path separators, not empty, not ``.``/``..``, and
    must not be a Windows-reserved device name (``CON.wav`` would otherwise
    fail to write ``CON.json`` with a cryptic error).
    """
    value = "".join(
        ch if (ch.isalnum() or ch in "-_") else "-" for ch in str(name or "").strip()
    )
    value = "-".join(part for part in value.split("-") if part)
    if not value or value.lower() in _WINDOWS_RESERVED_STEMS:
        value = f"import_{int(time.time())}"
    return value[:80].strip("-")


_MODEL_ERROR_KEYS = {
    "not_found": "error.modelNotFound",
    "active": "error.modelDeleteActive",
    "no_token": "error.modelNoToken",
    "gated": "error.modelGated",
    "network": "error.modelNetwork",
    "disk_full": "error.modelDiskFull",
    "cancelled": "error.modelDownloadCancelled",
    "failed": "error.modelDownloadFailed",
}


def _models_error_msg(exc: "model_manager.ModelError") -> dict:
    key = _MODEL_ERROR_KEYS.get(exc.reason, "error.modelDownloadFailed")
    if key in ("error.modelDownloadFailed",):
        return _msg(key, message=exc.detail or str(exc))
    if key == "error.modelNotFound":
        return _msg(key, value=exc.detail or "")
    return _msg(key)


def _exception_msg(exc: Exception) -> dict:
    """Map known provider failures to stable keys, preserving unknown detail."""
    message_key = getattr(exc, "message_key", None)
    if isinstance(message_key, str) and message_key:
        return _msg(message_key)
    message = str(exc) or type(exc).__name__
    if "Free model training" in message or "data policy" in message.lower():
        return _msg("error.openrouterPrivacyPolicy")
    return _msg("error.unexpected", message=message)


def _model_values(engine_key: str) -> list[str]:
    if engine_key == "nemotron":
        import live_model_manager

        return [
            item.id for item in live_model_manager.LIVE_MODEL_CATALOG if item.streaming
        ]
    if engine_key == "native":
        from live_model_manager import native_model_ids

        return native_model_ids()
    return list(GROQ_MODELS if engine_key == "groq" else WHISPER_MODELS)


def _device_identity(device) -> Optional[dict]:
    if device is None:
        return None
    return {"name": device.name, "hostapi": device.hostapi}


def _dbfs(rms: float) -> float:
    """Convert linear RMS to dBFS while keeping JSON payloads finite."""
    if rms <= 0.0:
        return -120.0
    return max(-120.0, 20.0 * math.log10(rms))


def _level_from_rms(rms: float) -> float:
    """Map -60..-10 dBFS logarithmically onto the UI's 0..1 meter."""
    return min(1.0, max(0.0, (_dbfs(rms) + 60.0) / 50.0))


def _recordings_storage_state() -> dict:
    """Return storage usage for supported source audio in ``recordings/``."""
    total = 0
    count = 0
    try:
        from audio.io import source_audio_files

        paths = source_audio_files(RECORDINGS_DIR)
    except OSError as exc:
        log.warning("recordings scan failed: %s", exc)
        paths = []
    for path in paths:
        try:
            if path.is_file():
                total += path.stat().st_size
                count += 1
        except OSError as exc:
            log.warning("recording stat failed for %s: %s", path, exc)
    limit = RECORDINGS_STORAGE_LIMIT_BYTES
    return {
        "bytes": total,
        "limit_bytes": limit,
        "ratio": total / limit if limit else 0.0,
        "over_limit": total > limit,
        "count": count,
        "path": str(RECORDINGS_DIR.resolve()),
    }


def _draft_language_hint(draft: list) -> str | None:
    """Concrete language for the improve pass inferred from draft text.

    Returns ``"ru"`` when segment metadata already says Russian or the text
    is both Cyrillic-dominant and carries Russian-specific evidence, else None
    to keep auto-detect. Cyrillic alone is insufficient because Ukrainian,
    Belarusian, Serbian, Macedonian, and Bulgarian must not be forced through
    the Russian tokenizer. Whisper's own auto language detection samples only
    the first ~30 s and can pick the wrong language on code-mixed speech — a
    Russian lecture with English terms ("stream", "accumulator") gets
    detected as English with low confidence and is then forced through the
    English tokenizer, producing garbled text and repetition hallucinations
    while the draft (transcribed from the same audio) is clean. Script
    dominance is a cheap, reliable signal for that case; every populated
    speaker/channel must pass it so a bilingual call is not forced to Russian.
    Latin scripts are left to auto because script cannot tell English, German
    or French apart.
    """
    if not draft:
        return None
    text_segments = [
        segment for segment in draft
        if (getattr(segment, "text", None) or "").strip()
    ]
    languages = [
        str(getattr(segment, "language", "") or "").strip().lower()
        for segment in text_segments
    ]
    concrete_languages = [value for value in languages if value not in ("", "auto")]
    if concrete_languages and len(concrete_languages) == len(text_segments):
        return "ru" if set(concrete_languages) == {"ru"} else None
    if any(value != "ru" for value in concrete_languages):
        return None

    text_by_speaker: dict[str, list[str]] = {}
    for segment in text_segments:
        text = (getattr(segment, "text", None) or "").strip()
        speaker = str(getattr(segment, "speaker", None) or "__draft__")
        text_by_speaker.setdefault(speaker, []).append(text)
    text = " ".join(
        part for parts in text_by_speaker.values() for part in parts
    )
    letters = [ch for ch in text if ch.isalpha()]
    if not letters:
        return None
    cyrillic = sum(1 for ch in letters if "\u0400" <= ch <= "\u04ff")
    lowered = text.lower()
    other_cyrillic_markers = set("іїєґўјљњћџѓќѕ")
    if any(ch in other_cyrillic_markers for ch in lowered):
        return None
    for parts in text_by_speaker.values():
        speaker_letters = [
            ch for ch in " ".join(parts) if ch.isalpha()
        ]
        if not speaker_letters:
            continue
        speaker_cyrillic = sum(
            1 for ch in speaker_letters if "\u0400" <= ch <= "\u04ff"
        )
        if speaker_cyrillic / len(speaker_letters) < 0.6:
            return None
    russian_markers = set("ыэёъщ")
    return (
        "ru"
        if cyrillic / len(letters) >= 0.6
        and any(ch in russian_markers for ch in lowered)
        else None
    )


def _stream_health(stream, elapsed: float) -> dict:
    """Build a lightweight health snapshot from callback-time RMS metadata."""
    with stream.lock:
        chunks = stream.chunks
        count = len(chunks)
        latest_rms = float(chunks[-1].rms) if chunks else 0.0
        last_chunk_end = float(chunks[-1].t_end) if chunks else 0.0
        cutoff = max(0.0, elapsed - QUIET_SIGNAL_GRACE_SECONDS)
        recent_peak = 0.0
        for chunk in reversed(chunks):
            if chunk.t_end < cutoff:
                break
            recent_peak = max(recent_peak, float(chunk.rms))
        peak_rms = float(stream.peak_rms)
        duration = float(stream.duration or elapsed)

    if count == 0 and elapsed >= MISSING_CALLBACK_GRACE_SECONDS:
        state = "missing"
        message = _msg("recorder.noData")
    elif elapsed >= QUIET_SIGNAL_GRACE_SECONDS and _dbfs(recent_peak) < QUIET_SIGNAL_DBFS:
        state = "silent"
        message = _msg("recorder.weakSignal")
    else:
        state = "ok"
        message = (
            _msg("recorder.recording")
            if count
            else _msg("recorder.pressToRecord")
        )

    return {
        "level": _level_from_rms(latest_rms),
        "state": state,
        "message": message,
        "chunks": count,
        "rms_dbfs": round(_dbfs(latest_rms), 1),
        "peak_dbfs": round(_dbfs(peak_rms), 1),
        "duration": round(duration, 3),
        "last_chunk_end": round(last_chunk_end, 3),
        "device": stream.device.name,
    }


class WebApi:
    def __init__(self, settings: Optional[Settings] = None) -> None:
        self.settings = settings or load()
        # Seed the runtime device preference before any model prewarm so the
        # first engine load already targets the right runtime variant.
        runtime_manager.set_preferred_device(self.settings.local_device)
        self.session = None
        self._closing = False
        self._tray_controller = None
        self._hotkey_mgr = None
        self._events: queue.Queue = queue.Queue()
        self._recording_start_lock = threading.Lock()
        self._recording_stop_lock = threading.Lock()
        self._saving_recording = False
        self._openrouter_models_cache: Optional[list[dict]] = None
        # Catalogue is served from cache for this long before a refresh hits the
        # network. ``get_analysis_estimate`` runs on the bridge thread and would
        # otherwise block the UI for up to 15 s on every model/transcript change.
        self._openrouter_models_cache_at: float = 0.0
        self._openrouter_models_cache_ttl = 300.0  # seconds
        self._custom_models_cache: Optional[list[dict]] = None
        self._custom_models_cache_at: float = 0.0
        self._custom_models_cache_identity: tuple[str, str] | None = None
        self._custom_models_cache_ttl = 300.0
        self._settings_save_lock = threading.Lock()
        self._transcribe_state_lock = threading.Lock()
        # Serializes output-file mutations that a background analysis auto-save
        # and an explicit meeting delete could otherwise interleave (a deleted
        # transcript must not be re-created by a stale analysis landing a moment
        # later, and vice versa).
        self._output_lock = threading.Lock()
        # Batch transcription of multiple imported audio files. Runs as its own
        # background job that never touches the current workspace: every result
        # is auto-saved directly into ``output/`` under a stem derived from the
        # source filename and appears in meeting history. Exclusive with
        # recording and ordinary transcription (they share the engine pool).
        self._batch_lock = threading.Lock()
        self._batch_running = False
        self._batch_state = "idle"  # idle | running | ready | error
        self._batch_jobs: list[dict] = []
        self._batch_current: Optional[int] = None
        self._batch_cancel = threading.Event()
        self._transcribing = False
        self._transcription_state = "idle"
        self._transcription_cancel: threading.Event | None = None
        self._transcription_cancel_snapshot: dict | None = None
        self._analyzing = False
        self._analysis_state = "idle"
        self._analysis_error = ""
        self._last_analysis: Optional[dict] = None
        self._analysis_thread: Optional[threading.Thread] = None
        self._exit_finalizing = False
        self._exit_confirm_pending = False
        self._asking_question = False
        self._question_state = "idle"
        self._question_error = ""
        self._question_history: list[dict] = []
        self._question_thread: Optional[threading.Thread] = None
        self._live_question_state = "idle"
        self._live_question_error = ""
        self._live_question_history: list[dict] = []
        self._live_question_thread: Optional[threading.Thread] = None
        self._live_question_cancel = threading.Event()
        self._live_gen = 0
        self._has_transcript = False
        # Legacy internal/bridge naming is retained for settings and frontend
        # compatibility; values may point to WAV, FLAC, or Ogg Opus tracks.
        self._last_wavs: dict[str, str] = {}
        self._last_segments: list = []
        self._last_segments_raw: list = []
        # Per-meeting glossary: plain strings or {term, variants} entries, the
        # same shape as glossary templates (variant-free entries collapse to
        # plain strings). Flattened to a plain list only at the prompt
        # boundary (``_glossary_prompt``), so variants survive apply + edits.
        self._meeting_glossary: list = []
        # Named glossary templates (templates.json): an independent store from
        # settings.json, read-modify-written by the CRUD bridge methods under
        # its own lock.
        self._templates_lock = threading.RLock()
        self._shared_templates = load_templates_with_fallback(
            TEMPLATES_FILE,
            BUNDLED_TEMPLATES_FILE,
        )
        # Personal templates from the gitignored local file (templates.local.json)
        # are merged into the working store so they are visible and applicable,
        # but are never persisted to the shared templates.json — a UI save must
        # not leak private terms into the repository (see _save_template_store).
        self._local_templates = load_templates(LOCAL_TEMPLATES_FILE)
        self._rebuild_template_overlay()
        # Provenance of the template most recently applied to the per-meeting
        # glossary: ``{name, entries}``. Ephemeral like ``_meeting_glossary``:
        # consumed by the post-transcription pass and cleared together with the
        # meeting context once the meeting is saved or another is loaded.
        self._meeting_template: Optional[dict] = None
        # Pre-apply snapshot of the workspace segments for the one-level undo
        # of ``apply_template_to_transcript``. Cleared whenever the workspace
        # content is replaced (a fresh transcription or a loaded meeting).
        self._template_apply_undo: Optional[dict] = None
        # True only when the in-memory transcript content no longer matches
        # its saved analysis/summary/export sidecars. The next successful
        # transcript save removes those derived files before history refresh.
        self._transcript_content_dirty = False
        self._them_name: str = ""
        # Pending per-meeting title. Ephemeral like ``them_name``/glossary: it
        # survives into the next transcription, is persisted with the final
        # transcript (auto-save or manual save), and clears through the
        # ``meeting_context`` event once the meeting has actually been saved.
        self._meeting_title: str = ""
        # Stem of a saved meeting currently open in the workspace, or None.
        # ``load_meeting`` records it so the sidebar's Meeting details fields
        # persist straight into that meeting (rename + re-save); any new
        # capture, import, or deletion clears it so the fields go back to
        # editing the pending context for the next recording.
        self._loaded_stem: Optional[str] = None
        # Custom names for stable Room/import speaker ids are keyed by stem.
        # This keeps every diarized voice distinct across retry without
        # leaking names into the next recording.
        self._meeting_speaker_names: dict[str, dict[str, str]] = {}
        self._last_transcript_is_draft = False
        self._last_transcript_quality: str = ""
        self._last_transcription_engine: str = ""
        self._last_transcription_method: str = ""
        self._last_transcription_model_id: str = ""
        self._last_transcription_language: str = ""
        self._last_remote_speakers_combined: bool = False
        # Frozen per-meeting glossary for a Quick transcript. Pending meeting
        # context is cleared after Stop so a hotkey-started next meeting cannot
        # inherit it, while Improve can still reuse the terms from this meeting.
        self._last_meeting_glossary: list = []
        self._last_stem: str = ""
        self._last_mode: str = "call"
        # In-session flag for imported-audio transcription: ``False`` skips
        # pyannote diarization so a single source file transcribes as a plain
        # transcript on any engine/device, even without pyannote or a GPU.
        # Normal recordings and reloaded meetings set it back to ``True``; it is
        # not persisted to the transcript JSON (the schema stays untouched), so a
        # reloaded no-split import retries with diarization and surfaces the
        # usual missing-pyannote error if the model is absent.
        self._last_with_diarization: bool = True
        # Optional per-transcription hint selected before Room capture/import.
        # None means pyannote Auto; an integer caps the number of clusters.
        self._last_max_speakers: Optional[int] = None
        self._recording_max_speakers: Optional[int] = None
        # Mode chosen at Start; Call and Online share the mic+loopback stream
        # pair, so Stop cannot infer the mode from the captured channels.
        self._recording_mode: Optional[str] = None
        self._transcription_warning: str | dict = ""
        self._input_choices: list[DeviceChoice] = []
        self._loopback_choices: list[DeviceChoice] = []
        self._gen = 0
        self._gen_lock = threading.Lock()
        # Transcript-content generation: bumped only when the *content* of the
        # current meeting changes (new recording, fresh transcription, speaker
        # remap, deleting the current meeting) — NOT when merely opening another
        # saved meeting. Combined with the meeting stem it lets an in-flight
        # analysis/Q&A worker tell "the user left this transcript" (persist the
        # result for its meeting) from "the user browsed away and came back to
        # the same meeting" (publish the result live). Guarded by
        # ``_transcribe_state_lock``.
        self._content_gen = 0
        self._analysis_job_stem: Optional[str] = None
        self._question_job_stem: Optional[str] = None
        self._analysis_cancel = threading.Event()
        self._question_cancel = threading.Event()
        # Monotonic generation of the *analysis/question* slot. Bumped on every
        # _begin_* and on cancel_*, so a worker that returns after its slot was
        # freed (cancel) or re-used (a new job) can tell it is stale and discard
        # its result instead of clobbering the newer state. Distinct from
        # _content_gen (which tracks the transcript content, not the slot).
        self._analysis_job_gen = 0
        self._question_job_gen = 0
        self._capture_warning: str | list[dict] = ""
        # --- application updates ----------------------------------------
        self._update_state_lock = threading.Lock()
        self._update_job_lock = threading.Lock()
        self._update_job_running = False
        self._update_thread: Optional[threading.Thread] = None
        self._update_cancel = threading.Event()
        self._update_info: Optional[updater.ReleaseInfo] = None
        self._update_path: Optional[Path] = None
        self._update_state: dict = {
            "state": "idle" if updater.updates_supported() else "unsupported",
            "current_version": APP_VERSION,
            "available_version": "",
            "notes": "",
            "published_at": "",
            "release_url": "",
            "size": 0,
            "downloaded_bytes": 0,
            "total_bytes": 0,
            "error": None,
            "installing": False,
        }
        # --- local model management ------------------------------------
        self._models_lock = threading.Lock()
        self._download_thread: Optional[threading.Thread] = None
        self._download_cancel = threading.Event()
        self._download_state: Optional[dict] = None
        self._download_gen = 0
        # The native live runtime and its GGUF models are independent from
        # the Torch Local Runtime. They share one serialized download slot so
        # the UI never starts a runtime and model install concurrently.
        self._live_download_lock = threading.Lock()
        self._live_download_thread: Optional[threading.Thread] = None
        self._live_download_cancel = threading.Event()
        self._live_download_state: Optional[dict] = None
        self._local_setup_lock = threading.Lock()
        self._local_setup_thread: Optional[threading.Thread] = None
        self._local_setup_cancel = threading.Event()
        # Non-recording microphone probe for the first-run guide's mic-check
        # step. None while no probe is running.
        self._mic_test: MicTest | None = None
        self._local_setup_state: dict = {
            "state": "idle",
            "stage": "",
            "component": "",
            "done_bytes": 0,
            "total_bytes": 0,
            "error": None,
        }
        # Background thread that warms the WhisperX engine for the active
        # local model ahead of the first transcription call. None when no
        # prewarm is running.
        self._prewarm_thread: Optional[threading.Thread] = None
        # --- live (semi-streaming) transcription -------------------------
        # Drained/accumulated during an active Call/Online recording when
        # settings.live_transcription is on. The worker thread owns the
        # loop; the bridge harvests the buffer on stop.
        self._live_running: bool = False
        self._live_attempted: bool = False
        self._live_thread: Optional[threading.Thread] = None
        self._live_stop_event: Optional[threading.Event] = None
        self._live_segments: list = []
        self._live_segments_lock: threading.Lock = threading.Lock()
        self._live_failed: bool = False
        self._streaming_coordinator = None
        self._live_validated_model = None
        # Shared stem for one recording session so live events and the saved
        # Source tracks use the same filename prefix.
        self._recording_stem: str = ""
        tok = current_tokens()
        self._groq_key: str = tok.get("GROQ_API_KEY", "") or ""
        self._hf_key: str = tok.get("HF_TOKEN", "") or ""
        self._openrouter_key: str = tok.get("OPENROUTER_API_KEY", "") or ""
        self._custom_api_key: str = tok.get("CUSTOM_API_KEY", "") or ""
        self._populate_devices()
        self._restore_last_recording()
        self._prewarm_at_startup()
        if updater.updates_supported():
            updater.cleanup_old_downloads()
            if (
                self.settings.automatic_update_checks
                and updater.automatic_check_due(
                    self.settings.last_update_check_at, time.time()
                )
            ):
                self._start_update_check(manual=False)
        # Count this launch so the first-run guide can tell a fresh install
        # (launch 1) from a user who keeps launching without saving anything
        # (launch >= 3 while history stays empty).
        self.settings.launch_count = int(self.settings.launch_count or 0) + 1
        self._persist_settings()

    # ---------------------------------------------------------- events
    def poll(self) -> list[dict]:
        events = []
        while True:
            try:
                kind, payload = self._events.get_nowait()
            except queue.Empty:
                break
            events.append({"kind": kind, "payload": payload})
        return events

    def _put(self, kind: str, payload) -> None:
        self._events.put((kind, payload))

    # ---------------------------------------------------------- state
    def get_initial_state(self) -> dict:
        return {
            "version": APP_VERSION,
            "mode": self.settings.mode,
            "engine": self.settings.engine,
            "model": self._current_model_value(),
            "language": self.settings.language,
            "recording_audio_format": self.settings.recording_audio_format,
            "delete_wav_after": self.settings.delete_wav_after,
            "auto_save_transcript": self.settings.auto_save_transcript,
            "auto_save_analysis": self.settings.auto_save_analysis,
            "glossary_auto_apply": self.settings.glossary_auto_apply,
            "analysis_reasoning": self.settings.analysis_reasoning,
            "theme": self.settings.theme,
            "theme_style": self.settings.theme_style,
            "animations": self.settings.animations,
            "live_transcription": self.settings.live_transcription,
            "live_transcription_method": self.settings.live_transcription_method,
            "live_streaming_model": self.settings.live_streaming_model,
            "native_model": self.settings.native_model,
            "local_engine": self.settings.local_engine,
            "live_chunk_seconds": self.settings.live_chunk_seconds,
            "post_stop_transcription": self.settings.post_stop_transcription,
            "global_hotkey_start": self.settings.global_hotkey_start,
            "global_hotkey_stop": self.settings.global_hotkey_stop,
            "automatic_update_checks": self.settings.automatic_update_checks,
            "local_device": self.settings.local_device,
            "contact": {
                "name": CONTACT_NAME,
                "telegram": CONTACT_TELEGRAM,
                "email": CONTACT_EMAIL,
            },
            "mode_values": [m.key for m in MODES],
            "engine_values": [e.key for e in ENGINES],
            "model_values": _model_values(self.settings.engine),
            "groq_model_values": list(GROQ_MODELS),
            "ui_language": self.settings.ui_language,
            "language_values": list(SUPPORTED_LANGUAGES),
            **self._device_state(),
            "has_wav": bool(self._last_wavs),
            "has_transcript": self._has_transcript,
            "transcript_is_draft": getattr(
                self, "_last_transcript_is_draft", False
            ),
            "transcript_quality": getattr(self, "_last_transcript_quality", ""),
            "transcription_state": self._transcription_state,
            "transcription_warning": getattr(self, "_transcription_warning", ""),
            "batch": self._batch_snapshot(),
            "openrouter_model": self.settings.openrouter_model,
            "analysis_provider": self.settings.analysis_provider,
            "groq_analysis_model": self.settings.groq_analysis_model,
            "analysis_focus": self.settings.analysis_focus,
            "custom_api_base_url": self.settings.custom_api_base_url,
            "custom_api_model": self.settings.custom_api_model,
            "openrouter_allow_data_collection": (
                self.settings.openrouter_allow_data_collection
            ),
            "analysis_state": self._analysis_state,
            "analysis_error": self._analysis_error,
            "analysis": self._last_analysis,
            "question_state": self._question_state,
            "question_error": self._question_error,
            "question_history": self._question_history,
            "capture_warning": self._capture_warning,
            "storage": _recordings_storage_state(),
            "meeting_history": self._meeting_history(),
            "update": self._update_snapshot(),
            "models_state": self._models_snapshot(),
            "local_setup": self._initial_local_setup_plan(),
            "first_run_offer": self._first_run_offer(),
            "glossary": list(self.settings.glossary),
            "glossary_templates": self._templates_snapshot(),
            "meeting_glossary": list(getattr(self, "_meeting_glossary", [])),
            "me_name": self.settings.me_name,
        }

    # ---------------------------------------------------------- updates
    def _update_snapshot(self) -> dict:
        if not hasattr(self, "_update_state_lock"):
            return {
                "state": "unsupported",
                "current_version": APP_VERSION,
                "available_version": "",
                "notes": "",
                "published_at": "",
                "release_url": "",
                "size": 0,
                "downloaded_bytes": 0,
                "total_bytes": 0,
                "error": None,
                "installing": False,
            }
        with self._update_state_lock:
            return copy.deepcopy(self._update_state)

    # --------------------------------------------------- local models
    def _models_snapshot(self) -> dict:
        try:
            snapshot = model_manager.scan_models(MODELS_CACHE)
        except OSError as exc:
            log.warning("models scan failed: %s", exc)
            snapshot = {"models": [], "total_bytes": 0, "cache_path": str(MODELS_CACHE)}
        snapshot["active_whisper"] = self.settings.whisper_model
        snapshot["has_hf_token"] = bool(getattr(self, "_hf_key", ""))
        snapshot["runtime"] = runtime_manager.runtime_snapshot()
        lock = getattr(self, "_models_lock", None)
        if lock is not None:
            with lock:
                state = self._download_state
                snapshot["download"] = dict(state) if state else None
        else:
            snapshot["download"] = None
        try:
            import live_model_manager
            import live_runtime_manager

            live = live_model_manager.snapshot()
            live["runtime"] = live_runtime_manager.snapshot()
        except Exception as exc:  # noqa: BLE001
            log.warning("live model scan failed: %s", exc)
            live = {
                "models": [],
                "total_bytes": 0,
                "cache_path": "",
                "runtime": {"ready": False, "error": "scan_failed"},
            }
        live_lock = getattr(self, "_live_download_lock", None)
        if live_lock is not None:
            with live_lock:
                live["download"] = (
                    dict(self._live_download_state)
                    if self._live_download_state
                    else None
                )
        else:
            live["download"] = None
        live["active_model"] = self.settings.live_streaming_model
        snapshot["live_streaming"] = live
        snapshot["diarization_available"] = self._import_diarization_available()
        return snapshot

    def get_live_streaming_setup(self, validate: bool = True) -> dict:
        """Return the exact optional components required by streaming live.

        ``validate=False`` skips the SHA-256 model verification (and leaves
        the ``_live_validated_model`` cache untouched), giving callers on
        latency-sensitive paths — e.g. the startup prewarm decision — a cheap
        installed/not-installed answer. Recording start always runs the full
        validation.
        """
        import live_model_manager
        import live_runtime_manager

        runtime = live_runtime_manager.snapshot()
        models = live_model_manager.snapshot()
        selected = next(
            (
                item
                for item in models["models"]
                if item["id"] == self.settings.live_streaming_model
            ),
            None,
        )
        if selected is not None and selected.get("downloaded"):
            if validate:
                try:
                    validated = live_model_manager.validate_model(selected["id"])
                    self._live_validated_model = (selected["id"], validated)
                except live_model_manager.LiveModelError as exc:
                    self._live_validated_model = None
                    selected = dict(selected)
                    selected["downloaded"] = False
                    selected["error"] = exc.code
            # Cheap mode is purely read-only: it never touches the validated
            # cache, so a probe running beside a recording start cannot
            # clobber the entry that start just validated.
        elif validate:
            self._live_validated_model = None
        missing: list[str] = []
        if not runtime.get("ready"):
            missing.append("runtime")
        if selected is None or not selected.get("downloaded"):
            missing.append(self.settings.live_streaming_model)
        return {
            "ready": not missing,
            "missing": missing,
            "runtime": runtime,
            "model": selected,
            "language": self.settings.language,
        }

    def _start_live_download(self, component: str) -> dict:
        # The nemotron local-setup worker drives these downloads from the
        # setup thread itself; it is the configuration lock holder by
        # definition, so only callers outside that worker are refused.
        if self._configuration_locked() and threading.current_thread() is not getattr(
            self, "_local_setup_thread", None
        ):
            return {"ok": False, "error": _msg("error.modelsBusy")}
        import live_model_manager

        if component != "runtime" and live_model_manager.find_live_model(component) is None:
            return {
                "ok": False,
                "error": _msg("error.modelNotFound", value=repr(component)),
            }
        with self._live_download_lock:
            thread = self._live_download_thread
            if thread is not None and thread.is_alive():
                return {"ok": False, "error": _msg("error.modelDownloadRunning")}
            total = 0
            if component != "runtime":
                info = live_model_manager.find_live_model(component)
                total = info.download_bytes if info is not None else 0
            self._live_download_cancel = threading.Event()
            cancel = self._live_download_cancel
            self._live_download_state = {
                "component": component,
                "done_bytes": 0,
                "total_bytes": total,
                "state": "running",
                "error": None,
            }
            thread = threading.Thread(
                target=self._run_live_download,
                args=(component, cancel),
                name="live-runtime-download",
                daemon=True,
            )
            self._live_download_thread = thread
        self._put("models_state", self._models_snapshot())
        thread.start()
        return {"ok": True}

    def download_live_runtime(self) -> dict:
        return self._start_live_download("runtime")

    def download_live_model(self, model_id: str) -> dict:
        return self._start_live_download(str(model_id or ""))

    def _run_live_download(
        self, component: str, cancel: threading.Event
    ) -> None:
        import live_model_manager
        import live_runtime_manager

        last_emit = [0.0]

        def progress(done: int, total: int) -> None:
            now = time.monotonic()
            if now - last_emit[0] < 0.25 and not (total and done >= total):
                return
            last_emit[0] = now
            with self._live_download_lock:
                if not self._live_download_state:
                    return
                self._live_download_state.update(
                    done_bytes=done,
                    total_bytes=total or done,
                )
                payload = dict(self._live_download_state)
            # Avoid re-hashing an installed native runtime for every 250 ms
            # progress tick. The complete snapshot is emitted once at the end.
            self._put("live_download", payload)

        error = None
        cancelled = False
        try:
            if component == "runtime":
                live_runtime_manager.download_and_install(
                    progress=progress, cancel=cancel
                )
            else:
                live_model_manager.download_model(
                    component, progress=progress, cancel=cancel
                )
        except (live_model_manager.LiveModelError, live_runtime_manager.LiveRuntimeError) as exc:
            cancelled = getattr(exc, "code", "") == "cancelled"
            if not cancelled:
                error = _msg("error.liveDownloadFailed", message=str(exc))
        except Exception as exc:  # noqa: BLE001
            log.exception("live component download failed")
            error = _msg("error.liveDownloadFailed", message=str(exc))
        with self._live_download_lock:
            if error:
                self._live_download_state.update(state="error", error=error)
            else:
                self._live_download_state = None
            self._live_download_thread = None
        if cancelled:
            log.info("live component download cancelled: %s", component)
        self._put("models_state", self._models_snapshot())

    def cancel_live_download(self) -> dict:
        self._live_download_cancel.set()
        with self._live_download_lock:
            if self._live_download_state and self._live_download_state["state"] == "error":
                self._live_download_state = None
        self._put("models_state", self._models_snapshot())
        return {"ok": True}

    def delete_live_model(self, model_id: str) -> dict:
        if self._configuration_locked():
            return {"ok": False, "error": _msg("error.modelsBusy")}
        import live_model_manager

        with self._live_download_lock:
            thread = self._live_download_thread
            if thread is not None and thread.is_alive():
                return {"ok": False, "error": _msg("error.modelsBusy")}
            try:
                freed = live_model_manager.delete_model(model_id)
            except live_model_manager.LiveModelError as exc:
                return {
                    "ok": False,
                    "error": _msg("error.modelNotFound", value=str(exc)),
                }
        self._put("models_state", self._models_snapshot())
        return {"ok": True, "freed_bytes": freed}

    def get_models_state(self) -> dict:
        return self._models_snapshot()

    def get_local_setup_plan(
        self,
        engine: Optional[str] = None,
        mode: Optional[str] = None,
        whisper_model: Optional[str] = None,
    ) -> dict:
        """Describe only the missing downloads for a requested local flow.

        ``whisper_model`` prices a specific Whisper size without persisting
        it — the first-run guide's card promises whisper-small while the
        settings default is large-v3-turbo, and the disclosure must match
        what the consent will actually install.
        """
        engine_key = engine or self.settings.engine
        mode_key = mode or self.settings.mode
        requested_whisper = whisper_model or self.settings.whisper_model
        external = runtime_manager.use_external_runtime()
        components: list[dict] = []
        download_bytes = 0
        disk_bytes = 0

        # Nemotron engine: readiness is gated by its live components — the
        # native Live Runtime plus the selected GGUF quant — for BOTH Call
        # and Online (the online final is the replay itself: mic = me,
        # loopback = one combined them). Only Room mode additionally runs
        # the local Whisper-pipeline fallback final, so ONLY its plan also
        # carries the regular Torch local-runtime component (plus pyannote
        # and the active Whisper model, which that fallback transcribes on)
        # exactly as for any other engine — a "complete" Room plan without
        # the Whisper model would be deceptive: Stop would later refuse on
        # the missing model. Decision: this branch only PREPENDS the live
        # components and falls through to the shared external branches below
        # instead of returning early, so the Torch components reuse the
        # existing external logic verbatim.
        if engine_key == "nemotron":
            import live_model_manager

            setup = self.get_live_streaming_setup(validate=False)
            if not setup["runtime"].get("ready"):
                component = {
                    "id": "live-runtime",
                    "name_key": "localSetup.componentLiveRuntime",
                    # Approximate archive size; download_live_runtime
                    # reports the exact progress while installing.
                    "download_bytes": 81_000_000,
                    "disk_bytes": 81_000_000,
                }
                components.append(component)
                download_bytes += component["download_bytes"]
                disk_bytes += component["disk_bytes"]
            selected_model = setup.get("model")
            if selected_model is None or not selected_model.get("downloaded"):
                info = live_model_manager.find_live_model(
                    self.settings.live_streaming_model
                )
                component = {
                    "id": self.settings.live_streaming_model,
                    "name_key": "localSetup.componentNemotron",
                    "name": f"Nemotron 3.5 0.6B {info.quant}" if info else "",
                    "download_bytes": info.download_bytes if info else 0,
                    "disk_bytes": info.download_bytes if info else 0,
                }
                components.append(component)
                download_bytes += component["download_bytes"]
                disk_bytes += component["disk_bytes"]

        # Native offline engine: readiness is gated by the Live Runtime
        # (which must advertise the offline capability) plus the selected
        # GGUF quant. This branch only PREPENDS those components and falls
        # through to the shared branches below, exactly like nemotron.
        if engine_key == "native":
            import live_model_manager
            from live_runtime_manager import supports_offline

            setup = self.get_live_streaming_setup(validate=False)
            if not setup["runtime"].get("ready") or not supports_offline():
                component = {
                    "id": "live-runtime",
                    "name_key": "localSetup.componentLiveRuntime",
                    "download_bytes": 81_000_000,
                    "disk_bytes": 81_000_000,
                }
                components.append(component)
                download_bytes += component["download_bytes"]
                disk_bytes += component["disk_bytes"]
            if not live_model_manager.is_downloaded(self.settings.native_model):
                info = live_model_manager.find_live_model(self.settings.native_model)
                component = {
                    "id": self.settings.native_model,
                    "name_key": "localSetup.componentNativeModel",
                    "name": info.display_name if info else "",
                    "download_bytes": info.download_bytes if info else 0,
                    "disk_bytes": info.download_bytes if info else 0,
                }
                components.append(component)
                download_bytes += component["download_bytes"]
                disk_bytes += component["disk_bytes"]

        # Torch runtime requirement: Local always; Room/Online for every
        # OTHER engine (their diarizing pipelines run through it). Nemotron
        # scopes it to Room ONLY — its Call/Online final is the native
        # replay and never touches Torch (a later Improve validates its own
        # path). Native needs it for Room/Online too (pyannote still runs in
        # the Local Runtime) but never for Call (the sidecar decodes it).
        needs_torch_runtime = engine_key == "local" or mode_key in ("room", "online")
        if engine_key == "nemotron":
            needs_torch_runtime = mode_key == "room"
        if engine_key == "native":
            needs_torch_runtime = mode_key in ("room", "online")
        if external and needs_torch_runtime:
            runtime = runtime_manager.runtime_snapshot()
            if not runtime["installed"]:
                component = {
                    "id": "runtime",
                    "name_key": (
                        "localSetup.componentRuntimeCpu"
                        if runtime.get("device") == "cpu"
                        else "localSetup.componentRuntime"
                    ),
                    "download_bytes": runtime["download_bytes"],
                    "disk_bytes": runtime["disk_bytes"],
                }
                components.append(component)
                download_bytes += component["download_bytes"]
                disk_bytes += component["disk_bytes"]

        # Whisper model: required by the local engine everywhere, and by
        # nemotron in Room ONLY — its final falls back to this exact local
        # Whisper pipeline (engine_override="local"), which refuses at Stop
        # when the model is missing. Nemotron Call/Online never touch
        # Whisper (the native replay is the final).
        whisper_engine = engine_key == "local" or (
            engine_key == "nemotron" and mode_key == "room"
        )
        if external and whisper_engine:
            model_id = f"whisper-{requested_whisper}"
            info = model_manager.find_model(model_id)
            if (
                info is not None
                and not model_manager.is_whisper_downloaded(
                    requested_whisper, MODELS_CACHE
                )
            ):
                component = {
                    "id": model_id,
                    "name_key": "localSetup.componentWhisper",
                    "name": info.name,
                    "download_bytes": info.approx_bytes,
                    "disk_bytes": info.approx_bytes,
                }
                components.append(component)
                download_bytes += component["download_bytes"]
                disk_bytes += component["disk_bytes"]

        # pyannote requirement: Room/Online for every other engine, but
        # Room ONLY under nemotron (the online replay never diarizes).
        pyannote_modes = ("room",) if engine_key == "nemotron" else ("room", "online")
        if (
            external
            and mode_key in pyannote_modes
            and not model_manager.is_pyannote_downloaded(MODELS_CACHE)
        ):
            info = model_manager.find_model("pyannote-3.1")
            if info is not None:
                component = {
                    "id": info.id,
                    "name_key": "localSetup.componentPyannote",
                    "name": info.name,
                    "download_bytes": info.approx_bytes,
                    "disk_bytes": info.approx_bytes,
                    "needs_hf_token": not bool(getattr(self, "_hf_key", "")),
                }
                components.append(component)
                download_bytes += component["download_bytes"]
                disk_bytes += component["disk_bytes"]

        ready = not components
        # The nemotron and native engines bring their own native Live
        # Runtime, so their setup stays supported even where the Torch
        # runtime is not external (dev runs); every other engine still
        # follows the runtime packaging.
        supported = external or engine_key in ("nemotron", "native")
        with getattr(self, "_local_setup_lock", threading.Lock()):
            setup_state = copy.deepcopy(getattr(self, "_local_setup_state", {"state": "idle"}))
        return {
            "supported": supported,
            "ready": ready,
            "prompt_on_start": bool(
                external
                and not self.settings.local_runtime_prompt_seen
                and not ready
            ),
            "engine": engine_key,
            "mode": mode_key,
            "components": components,
            "download_bytes": download_bytes,
            "disk_bytes": disk_bytes,
            "has_groq_key": bool(getattr(self, "_groq_key", "")),
            "has_hf_token": bool(getattr(self, "_hf_key", "")),
            "job": setup_state,
        }

    def _initial_local_setup_plan(self) -> dict:
        """Make the first installed-build choice explicitly Local or Groq.

        While a first-run-guide offer is live the startup consent stays
        suppressed (``prompt_on_start`` falsy): the guide owns launch 1, and
        an X-dismissed guide resurfaces the consent on the NEXT launch instead
        of stacking a second modal on top of it.
        """
        plan = (
            self.get_local_setup_plan("local", self.settings.mode)
            if (
                runtime_manager.use_external_runtime()
                and not self.settings.local_runtime_prompt_seen
            )
            else self.get_local_setup_plan()
        )
        if plan["prompt_on_start"] and self._first_run_offer() is not None:
            plan["prompt_on_start"] = False
        return plan

    def _first_run_offer(self) -> str | None:
        """Fresh install -> "fresh"; repeated empty launches -> "stuck" card."""
        if self.settings.first_run_guide_done:
            return None
        from output import list_saved_meetings

        try:
            if list_saved_meetings():
                return None
        except OSError:
            pass
        if self.settings.launch_count <= 1:
            return "fresh"
        if self.settings.launch_count >= 3:
            return "stuck"
        return None

    def _emit_local_setup(self, engine: str, mode: str) -> None:
        self._put("local_setup", self.get_local_setup_plan(engine, mode))

    def defer_local_setup(self) -> dict:
        """Remember Later and explicitly choose the disclosed cloud flow."""
        if self._configuration_locked():
            return {"ok": False, "error": _msg("error.waitCurrentOp")}
        self.settings.local_runtime_prompt_seen = True
        self.settings.mode = "call"
        coupling = self._activate_engine_selection("groq")
        if self.settings.groq_model not in GROQ_MODELS:
            self.settings.groq_model = GROQ_MODELS[0]
        self._persist_settings()
        self._put("settings", {
            "mode": "call",
            "engine": "groq",
            "model_values": list(GROQ_MODELS),
            "model": self.settings.groq_model,
            "local_engine": self.settings.local_engine,
            "live_transcription": self.settings.live_transcription,
            "live_transcription_method": self.settings.live_transcription_method,
            **coupling,
        })
        self._put("warn", _msg("warn.cloudEngine"))
        return {
            "ok": True,
            "engine": "groq",
            "mode": "call",
            "needs_groq_key": not bool(self._groq_key),
        }

    def complete_first_run_guide(self) -> dict:
        """The guide (or its explicit dismissal) owns the cold-start prompts."""
        if self._configuration_locked():
            return {"ok": False, "error": _msg("error.waitCurrentOp")}
        self.settings.first_run_guide_done = True
        self.settings.local_runtime_prompt_seen = True
        self._persist_settings()
        return {"ok": True}

    def test_microphone_start(self, device=None) -> dict:
        """Open a non-recording mic probe and stream levels to the UI."""
        if self._configuration_locked():
            return {"ok": False, "error": _msg("error.waitCurrentOp")}
        if self._mic_test is not None:
            return {"ok": True}
        test = MicTest()

        def on_level(value: float) -> None:
            self._put("mic_test_level", round(float(value), 3))

        try:
            test.start(None if device in (None, "") else int(device), on_level)
        except Exception as exc:  # sounddevice raises OSError on missing/blocked devices
            return {"ok": False, "error": {"key": "error.micTestFailed", "params": {"message": str(exc)}}}
        self._mic_test = test
        return {"ok": True}

    def test_microphone_stop(self) -> dict:
        """Close the mic probe (idempotent: no probe means success)."""
        if self._mic_test is not None:
            self._mic_test.stop()
            self._mic_test = None
        return {"ok": True}

    def download_local_setup(self, engine: str = "local", mode: str = "call") -> dict:
        if engine not in {item.key for item in ENGINES} or mode not in {
            item.key for item in MODES
        }:
            return {"ok": False, "error": _msg("error.localSetupInvalidTarget")}
        if mode in ("room", "online") and self._room_blocked_by_device():
            return {"ok": False, "error": _msg("error.roomNeedsGpu")}
        plan = self.get_local_setup_plan(engine, mode)
        if any(item.get("needs_hf_token") for item in plan["components"]):
            return {
                "ok": False,
                "needs_hf_token": True,
                "error": _msg("error.modelNoToken"),
            }
        with self._models_lock:
            if (
                getattr(self, "_download_thread", None) is not None
                and self._download_thread.is_alive()
            ) or (
                getattr(self, "_prewarm_thread", None) is not None
                and self._prewarm_thread.is_alive()
            ):
                return {"ok": False, "error": _msg("error.modelsBusy")}
        with self._local_setup_lock:
            if self._local_setup_thread is not None and self._local_setup_thread.is_alive():
                return {"ok": False, "error": _msg("error.localSetupRunning")}
            if self._configuration_locked():
                return {"ok": False, "error": _msg("error.waitCurrentOp")}
            self._local_setup_cancel = threading.Event()
            cancel = self._local_setup_cancel
            self._local_setup_state = {
                "state": "running",
                "stage": "starting",
                "component": "",
                "done_bytes": 0,
                "total_bytes": plan["download_bytes"],
                "error": None,
            }
            # The nemotron and native engines install through the shared
            # live-download slot (native runtime + GGUF) instead of the Torch
            # runtime installer; they keep this exact job-state machine —
            # state dict, guards, and thread slot — via their own worker
            # below.
            worker = (
                self._run_nemotron_setup
                if engine in ("nemotron", "native")
                else self._run_local_setup
            )
            thread = threading.Thread(
                target=worker,
                args=(engine, mode, cancel),
                name="local-runtime-setup",
                daemon=True,
            )
            self._local_setup_thread = thread
        self._emit_local_setup(engine, mode)
        thread.start()
        return {"ok": True}

    def _run_local_setup(
        self, engine: str, mode: str, cancel: threading.Event
    ) -> None:
        def update(stage: str, component: str, done: int, total: int) -> None:
            with self._local_setup_lock:
                self._local_setup_state.update({
                    "state": "running",
                    "stage": stage,
                    "component": component,
                    "done_bytes": done,
                    "total_bytes": total,
                    "error": None,
                })
            self._emit_local_setup(engine, mode)

        error: Optional[dict] = None
        cancelled = False
        try:
            plan = self.get_local_setup_plan(engine, mode)
            for component in plan["components"]:
                if cancel.is_set():
                    cancelled = True
                    break
                component_id = component["id"]
                if component_id == "runtime":
                    runtime_manager.install_runtime(
                        cancel,
                        lambda stage, done, total: update(
                            f"runtime_{stage}", component_id, done, total
                        ),
                        device=self.settings.local_device,
                    )
                else:
                    model_manager.download_model(
                        component_id,
                        token=self._hf_key,
                        cache=MODELS_CACHE,
                        progress=lambda done, total, cid=component_id: update(
                            "model_download", cid, done, total
                        ),
                        cancel=cancel,
                    )
        except runtime_manager.RuntimeCancelled:
            cancelled = True
        except model_manager.ModelError as exc:
            cancelled = exc.reason == "cancelled"
            if not cancelled:
                error = _models_error_msg(exc)
        except Exception as exc:  # noqa: BLE001
            log.exception("local setup failed")
            key = getattr(exc, "message_key", "error.localRuntimeUnexpected")
            detail = getattr(exc, "detail", "") or str(exc)
            error = _msg(key, message=detail)

        coupling: dict = {}
        with self._local_setup_lock:
            if error:
                self._local_setup_state.update(state="error", error=error)
            elif cancelled:
                self._local_setup_state.update(state="cancelled", error=None)
            else:
                previous = (
                    self.settings.local_runtime_prompt_seen,
                    self.settings.engine,
                    self.settings.mode,
                    self.settings.live_transcription_method,
                    self.settings.local_engine,
                )
                self.settings.local_runtime_prompt_seen = True
                coupling = self._activate_engine_selection(engine)
                self.settings.mode = mode
                if self._persist_settings():
                    self._local_setup_state.update(
                        state="complete", stage="complete", component="", error=None
                    )
                else:
                    (
                        self.settings.local_runtime_prompt_seen,
                        self.settings.engine,
                        self.settings.mode,
                        self.settings.live_transcription_method,
                        self.settings.local_engine,
                    ) = previous
                    error = _msg(
                        "error.localRuntimeUnexpected",
                        message="settings could not be saved",
                    )
                    self._local_setup_state.update(state="error", error=error)
            self._local_setup_thread = None
        if not error and not cancelled:
            model = self.settings.groq_model if engine == "groq" else self.settings.whisper_model
            settings_payload = {
                "mode": mode,
                "engine": engine,
                "local_engine": self.settings.local_engine,
                "model_values": _model_values(engine),
                "model": model,
            }
            settings_payload.update(coupling)
            self._put("settings", settings_payload)
            self._put("models_state", self._models_snapshot())
            if engine == "local":
                self._prewarm_local_engine(self.settings.whisper_model)
        self._emit_local_setup(engine, mode)

    def _run_nemotron_setup(
        self, engine: str, mode: str, cancel: threading.Event
    ) -> None:
        """Install the nemotron engine's missing components sequentially.

        The live components (native Live Runtime and the selected GGUF quant)
        go through the shared live-download slot — the same serialized worker
        the Settings → Models page uses — joining it between components, with
        every start result checked so a malformed quant id surfaces
        ``error.modelNotFound`` instead of vanishing. A Room plan also carries
        the regular Torch runtime, pyannote, and the active Whisper model
        components (its fallback final); each installs exactly like the local
        branch does — runtime via ``install_runtime``, models via the shared
        ``model_manager.download_model`` call. Success
        persists the target engine — applying set_engine's chunked→streaming
        coercion, which the earlier ``needs_local_setup`` return had skipped —
        with the same rollback-on-save-failure contract.
        """

        def update(stage: str, component: str, done: int, total: int) -> None:
            with self._local_setup_lock:
                self._local_setup_state.update({
                    "state": "running",
                    "stage": stage,
                    "component": component,
                    "done_bytes": done,
                    "total_bytes": total,
                    "error": None,
                })
            self._emit_local_setup(engine, mode)

        error: Optional[dict] = None
        cancelled = False
        try:
            plan = self.get_local_setup_plan(engine, mode)
            for component in plan["components"]:
                if cancel.is_set():
                    cancelled = True
                    break
                component_id = component["id"]
                # Route by plan identity, not a catalog lookup: a corrupted
                # live_streaming_model value must go back through
                # _start_live_download so its modelNotFound error surfaces.
                is_live_component = (
                    component_id == "live-runtime"
                    or component_id == self.settings.live_streaming_model
                    or component_id == self.settings.native_model
                )
                if is_live_component:
                    live_id = (
                        "runtime" if component_id == "live-runtime" else component_id
                    )
                    started = self._start_live_download(live_id)
                    if not started.get("ok"):
                        error = started.get("error") or _msg(
                            "error.liveDownloadFailed", message=live_id
                        )
                        break
                    while True:
                        with self._live_download_lock:
                            live_thread = self._live_download_thread
                            live_state = (
                                dict(self._live_download_state)
                                if self._live_download_state
                                else None
                            )
                        if live_thread is None or not live_thread.is_alive():
                            break
                        if cancel.is_set():
                            # Propagate the setup cancel into the live slot
                            # so this join cannot wait out a whole download.
                            self._live_download_cancel.set()
                        if live_state is not None:
                            update(
                                "live_download",
                                component_id,
                                live_state.get("done_bytes", 0),
                                live_state.get("total_bytes", 0),
                            )
                        live_thread.join(timeout=0.2)
                    with self._live_download_lock:
                        failed = self._live_download_state or {}
                    if failed.get("state") == "error":
                        error = failed.get("error") or _msg(
                            "error.liveDownloadFailed", message=live_id
                        )
                        break
                    if cancel.is_set():
                        cancelled = True
                        break
                elif component_id == "runtime":
                    runtime_manager.install_runtime(
                        cancel,
                        lambda stage, done, total: update(
                            f"runtime_{stage}", component_id, done, total
                        ),
                        device=self.settings.local_device,
                    )
                else:
                    model_manager.download_model(
                        component_id,
                        token=self._hf_key,
                        cache=MODELS_CACHE,
                        progress=lambda done, total, cid=component_id: update(
                            "model_download", cid, done, total
                        ),
                        cancel=cancel,
                    )
        except runtime_manager.RuntimeCancelled:
            cancelled = True
        except model_manager.ModelError as exc:
            cancelled = exc.reason == "cancelled"
            if not cancelled:
                error = _models_error_msg(exc)
        except Exception as exc:  # noqa: BLE001
            log.exception("nemotron local setup failed")
            key = getattr(exc, "message_key", "error.localRuntimeUnexpected")
            detail = getattr(exc, "detail", "") or str(exc)
            error = _msg(key, message=detail)

        coupling: dict = {}
        with self._local_setup_lock:
            if error:
                self._local_setup_state.update(state="error", error=error)
            elif cancelled:
                self._local_setup_state.update(state="cancelled", error=None)
            else:
                previous = (
                    self.settings.local_runtime_prompt_seen,
                    self.settings.engine,
                    self.settings.mode,
                    self.settings.live_transcription,
                    self.settings.live_transcription_method,
                    self.settings.local_engine,
                )
                self.settings.local_runtime_prompt_seen = True
                coupling = self._activate_engine_selection(engine)
                self.settings.mode = mode
                if self._persist_settings():
                    self._local_setup_state.update(
                        state="complete", stage="complete", component="", error=None
                    )
                else:
                    (
                        self.settings.local_runtime_prompt_seen,
                        self.settings.engine,
                        self.settings.mode,
                        self.settings.live_transcription,
                        self.settings.live_transcription_method,
                        self.settings.local_engine,
                    ) = previous
                    error = _msg(
                        "error.localRuntimeUnexpected",
                        message="settings could not be saved",
                    )
                    self._local_setup_state.update(state="error", error=error)
            self._local_setup_thread = None
        if not error and not cancelled:
            settings_payload = {
                "mode": mode,
                "engine": engine,
                "local_engine": self.settings.local_engine,
                "model_values": _model_values(engine),
                "model": self._current_model_for(engine),
                "native_model": self.settings.native_model,
            }
            settings_payload.update(coupling)
            self._put("settings", settings_payload)
            self._put("models_state", self._models_snapshot())
        self._emit_local_setup(engine, mode)

    def cancel_local_setup(self) -> dict:
        self._local_setup_cancel.set()
        return {"ok": True}

    def download_model(self, model_id: str) -> dict:
        if self._configuration_locked():
            return {"ok": False, "error": _msg("error.modelsBusy")}
        info = model_manager.find_model(model_id)
        if info is None:
            return {"ok": False, "error": _msg("error.modelNotFound", value=repr(model_id))}
        if info.kind == "pyannote" and not self._hf_key:
            return {"ok": False, "error": _msg("error.modelNoToken")}
        with self._models_lock:
            if (
                self._download_thread is not None
                and self._download_thread.is_alive()
            ) or (
                getattr(self, "_prewarm_thread", None) is not None
            ):
                return {"ok": False, "error": _msg("error.modelDownloadRunning")}
            self._download_cancel = threading.Event()
            cancel = self._download_cancel
            self._download_gen += 1
            gen = self._download_gen
            self._download_state = {
                "model_id": model_id,
                "done_bytes": 0,
                "total_bytes": info.approx_bytes,
                "speed_bps": 0.0,
                "eta_seconds": 0.0,
                "state": "running",
                "error": None,
            }
            self._download_thread = threading.Thread(
                target=self._run_download,
                args=(model_id, cancel, gen),
                name="model-download",
                daemon=True,
            )
            self._download_thread.start()
        self._put("models_state", self._models_snapshot())
        return {"ok": True}

    def _run_download(self, model_id: str, cancel: threading.Event, gen: int) -> None:
        started = time.monotonic()
        last_emit = [0.0]

        def progress(done: int, total: int) -> None:
            now = time.monotonic()
            if now - last_emit[0] < 0.25 and not (total and done >= total):
                return
            last_emit[0] = now
            elapsed = max(now - started, 0.001)
            speed = done / elapsed
            eta = (total - done) / speed if speed > 0 and total else 0.0
            with self._models_lock:
                if (
                    not self._download_state
                    or self._download_state["model_id"] != model_id
                    or gen != self._download_gen
                ):
                    return
                self._download_state.update(
                    {
                        "done_bytes": done,
                        "total_bytes": total or done,
                        "speed_bps": speed,
                        "eta_seconds": eta,
                    }
                )
                payload = dict(self._download_state)
            self._put("model_download", payload)

        error_payload: Optional[dict] = None
        cancelled = False
        try:
            model_manager.download_model(
                model_id,
                token=self._hf_key,
                cache=MODELS_CACHE,
                progress=progress,
                cancel=cancel,
            )
        except model_manager.ModelError as exc:
            if exc.reason == "cancelled":
                cancelled = True
            else:
                error_payload = _models_error_msg(exc)
        except Exception as exc:  # noqa: BLE001
            log.exception("model download failed")
            error_payload = _msg(
                "error.modelDownloadFailed", message=f"{type(exc).__name__}: {exc}"
            )
        with self._models_lock:
            stale = gen != self._download_gen
            if not stale and self._download_state and self._download_state["model_id"] == model_id:
                if error_payload is not None:
                    self._download_state["state"] = "error"
                    self._download_state["error"] = error_payload
                else:
                    self._download_state = None
        if not stale:
            self._put("models_state", self._models_snapshot())
            info = model_manager.find_model(model_id)
            if (
                error_payload is None
                and not cancelled
                and info is not None
                and info.kind == "whisper"
                and self.settings.engine == "local"
                and self.settings.whisper_model == info.size_id
            ):
                self._prewarm_local_engine(info.size_id)
        if cancelled:
            log.info("model download cancelled: %s", model_id)

    def cancel_model_download(self) -> dict:
        self._download_cancel.set()
        with self._models_lock:
            if self._download_state and self._download_state["state"] == "error":
                self._download_state = None
        self._put("models_state", self._models_snapshot())
        return {"ok": True}

    def delete_model(self, model_id: str) -> dict:
        if self._configuration_locked():
            return {"ok": False, "error": _msg("error.modelsBusy")}
        with self._models_lock:
            if (
                self._download_thread is not None
                and self._download_thread.is_alive()
            ) or (
                getattr(self, "_prewarm_thread", None) is not None
            ):
                return {"ok": False, "error": _msg("error.modelsBusy")}
            try:
                freed = model_manager.delete_model(
                    model_id,
                    active_whisper=self.settings.whisper_model,
                    cache=MODELS_CACHE,
                )
            except model_manager.ModelError as exc:
                return {"ok": False, "error": _models_error_msg(exc)}
        self._put("models_state", self._models_snapshot())
        return {"ok": True, "freed_bytes": freed}

    def clear_all_models(self) -> dict:
        if self._configuration_locked():
            return {"ok": False, "error": _msg("error.modelsBusy")}
        with self._models_lock:
            if (
                self._download_thread is not None
                and self._download_thread.is_alive()
            ) or (
                getattr(self, "_prewarm_thread", None) is not None
            ):
                return {"ok": False, "error": _msg("error.modelsBusy")}
            try:
                freed = model_manager.clear_all_models(cache=MODELS_CACHE)
            except model_manager.ModelError as exc:
                return {"ok": False, "error": _models_error_msg(exc)}
        self._put("models_state", self._models_snapshot())
        return {"ok": True, "freed_bytes": freed}

    def activate_model(self, model_id: str) -> dict:
        if self._configuration_locked():
            return {"ok": False, "error": _msg("error.modelsBusy")}
        info = model_manager.find_model(model_id)
        if info is None or info.kind != "whisper":
            return {"ok": False, "error": _msg("error.modelNotFound", value=repr(model_id))}
        self.set_model(info.size_id)
        return {"ok": True, "model": info.size_id}

    def _local_engine_idle_at_startup(self) -> bool:
        """True when this configuration provably never uses the local engine.

        Call/Online + streaming live with a ready native setup and a
        post-Stop action that keeps the quick transcript runs entirely on the
        sidecar: no live chunks, no full-source pass. Loading gigabytes of
        WhisperX into VRAM at startup would only compete with the Vulkan
        sidecar for memory; a later explicit Improve loads the engine on
        demand through the same pool. Anything less certain (chunked live,
        ask/auto_improve, Room mode, missing streaming components) keeps the
        warm.
        """
        if self.settings.engine == "nemotron":
            # The Nemotron engine never runs WhisperX in this session; its
            # final is the native replay. Room mode falls back to Whisper,
            # but that path loads on demand exactly like a later Improve.
            return True
        if self.settings.mode not in ("call", "online"):
            return False
        if not self.settings.live_transcription:
            return False
        if self.settings.live_transcription_method != "streaming":
            return False
        if (
            resolve_post_stop_action(
                self.settings.post_stop_transcription,
                self.settings.live_transcription_method,
                engine=self.settings.engine,
            )
            != "keep_quick"
        ):
            return False
        try:
            # Cheap readiness probe: no SHA-256 model validation here — the
            # full validate_model hash runs at recording start instead.
            return bool(
                self.get_live_streaming_setup(validate=False).get("ready")
            )
        except Exception:  # noqa: BLE001
            log.debug("live setup probe failed during prewarm check", exc_info=True)
            return False

    def _prewarm_at_startup(self) -> None:
        """Warm the active local model at app start — unless the current
        configuration provably never uses it (see
        ``_local_engine_idle_at_startup``). Explicit user actions
        (``set_model`` / downloads) still warm unconditionally: picking a
        model size is intent to use it.
        """
        if self._local_engine_idle_at_startup():
            return
        self._prewarm_local_engine(self.settings.whisper_model)

    def _prewarm_if_engine_needed_again(self, idle_before: bool) -> None:
        """Re-warm after a settings change exits the idle-at-startup config.

        Startup skipped the warm because the engine was provably unused; a
        later change (Keep Quick -> improve, streaming -> chunked, live off,
        mode -> Room) makes it needed again, and nothing else would warm it.
        """
        if idle_before and not self._local_engine_idle_at_startup():
            self._prewarm_local_engine(self.settings.whisper_model)

    def _prewarm_local_engine(self, size: str) -> None:
        """Spawn a daemon thread that loads the WhisperX engine for
        ``(local, size)`` into VRAM ahead of the first transcription call,
        so the first recording is hot instead of paying a 3-4 minute
        ``whisperx.load_model`` inside the post-stop worker while the UI
        shows nothing but a spinner. Skips when the model is not on disk
        (the start_recording gate catches that case with a clear error).
        Emits a ``models_state`` with a ``prewarming`` download entry so
        the RightSidebar can show a "Loading model into memory..." stage.
        """
        from transcribe.engine_pool import get_engine
        from transcribe.params import default_params

        if (
            runtime_manager.use_external_runtime()
            and not runtime_manager.validate_runtime()
        ):
            return

        def _warm():
            next_size = None
            try:
                engine = get_engine("local", size)
                engine._ensure_model(default_params(self.settings.language or "en"))
            except Exception:  # noqa: BLE001
                log.exception("model prewarm failed (%s)", size)
            finally:
                with self._models_lock:
                    if (
                        self._download_state
                        and self._download_state.get("state") == "prewarming"
                        and self._download_state.get("model_id") == f"whisper-{size}"
                    ):
                        self._download_state = None
                    self._prewarm_thread = None
                    current_size = self.settings.whisper_model
                    if (
                        self.settings.engine == "local"
                        and current_size != size
                        and model_manager.is_whisper_downloaded(
                            current_size, MODELS_CACHE
                        )
                    ):
                        next_size = current_size
                self._put("models_state", self._models_snapshot())
                # A prewarm that ran through an engine switch lands in the pool
                # after the switch already released it; drop it here or the
                # memory the switch gave back comes straight back. Report the
                # drop like the switch does: the user was told the model was
                # unloaded, and the next local pass pays the cold load.
                if self.settings.engine != "local":
                    from transcribe.engine_pool import release_local_engines

                    if release_local_engines():
                        self._put("warn", _msg("warn.localEngineReleased"))
                if next_size is not None:
                    self._prewarm_local_engine(next_size)

        with self._models_lock:
            if self.settings.engine != "local":
                return
            if not model_manager.is_whisper_downloaded(size, MODELS_CACHE):
                return
            if getattr(self, "_prewarm_thread", None) is not None:
                return
            download_thread = self._download_thread
            if (
                download_thread is not None
                and download_thread.is_alive()
                and download_thread is not threading.current_thread()
            ):
                return
            self._download_state = {
                "model_id": f"whisper-{size}",
                "state": "prewarming",
                "done_bytes": 0,
                "total_bytes": 0,
                "speed_bps": 0.0,
                "eta_seconds": 0.0,
                "error": None,
            }
            thread = threading.Thread(
                target=_warm, name="model-prewarm", daemon=True,
            )
            self._prewarm_thread = thread
        self._put("models_state", self._models_snapshot())
        thread.start()

    def _check_required_models_ready(
        self,
        engine_key: Optional[str] = None,
        mode_key: Optional[str] = None,
        with_diarization: bool = True,
        engine_model: Optional[str] = None,
    ) -> Optional[dict]:
        """Return a localized error when the selected flow lacks a model.

        Replaces the old ``_ensure_local_model`` silent-auto-download
        contract. A missing model is surfaced as a clear error so the frontend
        can offer an explicit download confirmation; Room mode may instead
        guide the user to Local models when pyannote or credentials are needed.
        Downloads never hide behind recording or transcription progress.

        ``with_diarization=False`` (used by the imported-audio flow) relaxes the
        Room-only checks: a single imported file transcribes as plain text on
        any engine/device, so neither the GPU device nor a downloaded pyannote
        model is required for it. The Whisper model (Local engine) and the
        external runtime are still checked.

        ``engine_model`` is the pass's effective model when it differs from the
        persisted selection (the one-off Improve override), so a downloaded
        override is not refused because the remembered selection is not
        downloaded (the native ``native_model`` or the local Whisper size).
        """
        engine_key = engine_key or self.settings.engine
        mode_key = mode_key or self.settings.mode
        if (
            with_diarization
            and mode_key in ("room", "online")
            and self._room_blocked_by_device()
        ):
            return _msg("error.roomNeedsGpu")
        # Same scoping as get_local_setup_plan: nemotron needs the Torch
        # runtime only in Room (its Whisper-pipeline fallback). The
        # Call/Online final is the native replay, which never touches the
        # Torch runtime; a later Improve pass validates its own path.
        needs_torch_runtime = engine_key == "local" or mode_key in ("room", "online")
        if engine_key == "nemotron":
            needs_torch_runtime = mode_key == "room"
        if engine_key == "native":
            needs_torch_runtime = with_diarization and mode_key in ("room", "online")
        if (
            runtime_manager.use_external_runtime()
            and needs_torch_runtime
            and not runtime_manager.validate_runtime()
        ):
            return _msg("error.localRuntimeNotInstalled")
        if engine_key == "nemotron":
            if mode_key == "room":
                engine_key = "local"  # Room falls back to the Whisper pipeline
            else:
                setup = self.get_live_streaming_setup(validate=True)
                if not setup["ready"]:
                    return _msg("error.liveStreamingNotReady")
                return None
        if engine_key == "native":
            from live_model_manager import is_downloaded
            from live_runtime_manager import supports_offline

            selected_model = engine_model or self.settings.native_model
            if not supports_offline() or not is_downloaded(selected_model):
                return _msg("error.liveStreamingNotReady")
            if (
                with_diarization
                and mode_key in ("room", "online")
                and not model_manager.is_pyannote_downloaded(MODELS_CACHE)
            ):
                info = model_manager.find_model("pyannote-3.1")
                name = info.name if info is not None else "pyannote 3.1"
                return _msg("error.localModelNotDownloaded", name=name)
            return None
        if engine_key == "local":
            size = engine_model or self.settings.whisper_model
            if not model_manager.is_whisper_downloaded(size, MODELS_CACHE):
                info = model_manager.find_model(f"whisper-{size}")
                name = info.name if info is not None else size
                return _msg("error.localModelNotDownloaded", name=name)
        if (
            with_diarization
            and mode_key in ("room", "online")
            and not model_manager.is_pyannote_downloaded(MODELS_CACHE)
        ):
            info = model_manager.find_model("pyannote-3.1")
            name = info.name if info is not None else "pyannote 3.1"
            return _msg("error.localModelNotDownloaded", name=name)
        return None

    def _set_update_state(self, state: str, *, emit: bool = True, **changes) -> None:
        with self._update_state_lock:
            self._update_state.update(changes)
            self._update_state["state"] = state
            payload = copy.deepcopy(self._update_state)
        if emit:
            self._put("update", payload)

    def _update_error(self, exc: Exception) -> dict:
        key = getattr(exc, "message_key", "error.updateUnexpected")
        detail = getattr(exc, "detail", "") or str(exc)
        return _msg(key, message=detail)

    def _claim_update_job(self) -> bool:
        with self._update_job_lock:
            if self._update_job_running:
                return False
            self._update_job_running = True
            return True

    def _release_update_job(self) -> None:
        with self._update_job_lock:
            self._update_job_running = False

    def _start_update_check(self, *, manual: bool) -> bool:
        if not updater.updates_supported() or not self._claim_update_job():
            return False
        self._set_update_state(
            "checking",
            error=None,
            installing=False,
            downloaded_bytes=0,
        )

        def worker() -> None:
            try:
                release = updater.fetch_latest_release(APP_VERSION)
                self.settings.last_update_check_at = time.time()
                self._persist_settings()
                self._update_info = release
                self._update_path = None
                if release is None:
                    self._set_update_state(
                        "up_to_date",
                        available_version="",
                        notes="",
                        published_at="",
                        release_url="",
                        size=0,
                        downloaded_bytes=0,
                        total_bytes=0,
                        error=None,
                    )
                    return
                payload = release.public_payload()
                candidate = updater.UPDATES_DIR / release.filename
                if updater.verify_download(candidate, release):
                    self._update_path = candidate
                    self._set_update_state(
                        "ready",
                        **payload,
                        downloaded_bytes=release.size,
                        error=None,
                    )
                else:
                    self._set_update_state(
                        "available", **payload, downloaded_bytes=0, error=None
                    )
            except Exception as exc:  # noqa: BLE001
                if manual:
                    self._set_update_state("error", error=self._update_error(exc))
                else:
                    log.info("automatic update check failed: %s", exc)
                    # Return the UI to idle without surfacing an automatic
                    # network failure as an error/toast.
                    self._set_update_state("idle", error=None)
            finally:
                self._release_update_job()

        self._update_thread = threading.Thread(
            target=worker, name="update-check", daemon=True
        )
        self._update_thread.start()
        return True

    def check_for_updates(self) -> dict:
        if not updater.updates_supported():
            return {"ok": False, "error": _msg("error.updateUnsupported")}
        if not self._start_update_check(manual=True):
            return {"ok": False, "error": _msg("error.updateAlreadyRunning")}
        return {"ok": True}

    def set_automatic_update_checks(self, enabled: bool) -> dict:
        if not isinstance(enabled, bool):
            return {"ok": False, "error": _msg("error.updateInvalidSetting")}
        self.settings.automatic_update_checks = enabled
        self._persist_settings()
        self._put("settings", {"automatic_update_checks": enabled})
        return {"ok": True, "enabled": enabled}

    def download_update(self) -> dict:
        release = self._update_info
        if release is None:
            return {"ok": False, "error": _msg("error.updateNotAvailable")}
        if not self._claim_update_job():
            return {"ok": False, "error": _msg("error.updateAlreadyRunning")}
        self._update_cancel = threading.Event()
        payload = release.public_payload()
        self._set_update_state(
            "downloading", **payload, downloaded_bytes=0, error=None
        )

        def worker() -> None:
            last_emit = 0.0

            def progress(done: int, total: int) -> None:
                nonlocal last_emit
                now = time.monotonic()
                if done != total and now - last_emit < 0.25:
                    return
                last_emit = now
                self._set_update_state(
                    "downloading",
                    downloaded_bytes=done,
                    total_bytes=total,
                    error=None,
                )

            try:
                path = updater.download_release(
                    release, self._update_cancel, progress=progress
                )
                self._update_path = path
                self._set_update_state(
                    "ready",
                    **payload,
                    downloaded_bytes=release.size,
                    error=None,
                )
            except updater.DownloadCancelled:
                self._set_update_state(
                    "available", **payload, downloaded_bytes=0, error=None
                )
            except Exception as exc:  # noqa: BLE001
                log.warning("update download failed: %s", exc)
                self._set_update_state(
                    "error", **payload, error=self._update_error(exc)
                )
            finally:
                self._release_update_job()

        self._update_thread = threading.Thread(
            target=worker, name="update-download", daemon=True
        )
        self._update_thread.start()
        return {"ok": True}

    def cancel_update_download(self) -> dict:
        if self._update_snapshot()["state"] != "downloading":
            return {"ok": False, "error": _msg("error.updateNotDownloading")}
        self._update_cancel.set()
        return {"ok": True}

    def install_update(self) -> dict:
        release = self._update_info
        path = self._update_path
        if release is None or path is None:
            return {"ok": False, "error": _msg("error.updateNotDownloaded")}
        if self._configuration_locked():
            return {"ok": False, "error": _msg("error.updateBusy")}
        if not self._claim_update_job():
            return {"ok": False, "error": _msg("error.updateAlreadyRunning")}
        self._set_update_state("ready", installing=True, error=None)

        def worker() -> None:
            try:
                if not updater.verify_download(path, release):
                    raise updater.UpdateError("error.updateChecksumMismatch")
                # Hand the Setup launch to a detached waiter that first waits
                # for this process to exit, so Windows has released the lock
                # on MeThemRecorder.exe before Inno Setup tries to replace it.
                # The PID is captured here, before any shutdown begins, so the
                # waiter observes the real lifetime of the running app.
                app_pid = os.getpid()
                cmd = updater.build_update_launcher(path, app_pid)
                # DETACHED_PROCESS + CREATE_NEW_PROCESS_GROUP + CREATE_BREAKAWAY_FROM_JOB
                # keep the waiter alive after this process exits even when the
                # app was launched from a job/shortcut that would otherwise pull
                # children down with it.
                creationflags = 0x00000008 | 0x00000200 | 0x01000000
                subprocess.Popen(
                    cmd,
                    cwd=str(path.parent),
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    close_fds=True,
                    creationflags=creationflags,
                )
            except Exception as exc:  # noqa: BLE001
                log.exception("could not launch update installer")
                self._set_update_state(
                    "error", installing=False, error=self._update_error(exc)
                )
                self._release_update_job()
                return
            self._release_update_job()
            # Full shutdown: stop the tray + hotkeys, persist settings, destroy
            # the window, and exit the event loop so the process dies promptly
            # and the detached waiter can proceed to the Setup.
            try:
                self._finish_exit()
            except Exception:  # noqa: BLE001
                log.exception("exit after update launch failed")
                # Fall back to destroying the window so the process still dies
                # and the detached Setup can run.
                try:
                    webview.windows[0].destroy()
                except Exception:  # noqa: BLE001
                    log.exception("window destroy after update launch failed")

        self._update_thread = threading.Thread(
            target=worker, name="update-install", daemon=True
        )
        self._update_thread.start()
        return {"ok": True}

    @staticmethod
    def _meeting_history() -> list[dict]:
        from output import list_saved_meetings

        return list_saved_meetings()

    def _emit_meeting_history(self) -> None:
        self._put("meeting_history", self._meeting_history())

    def _current_device_label(self, which: str) -> str:
        choices = self._input_choices if which == "mic" else self._loopback_choices
        saved = (
            self.settings.input_device if which == "mic"
            else self.settings.loopback_device
        )
        if not choices:
            return "—"
        if which == "loopback" and self.settings.loopback_auto:
            for choice in choices:
                if choice.automatic:
                    return choice.label
        for c in choices:
            info = c.info
            if info is None:
                continue
            if isinstance(saved, dict):
                if saved.get("name") == info.name and saved.get("hostapi") == info.hostapi:
                    return c.label
            elif isinstance(saved, int) and saved == info.index:
                return c.label
            elif isinstance(saved, str) and saved in (c.label, info.name):
                return c.label
        return choices[0].label

    # ---------------------------------------------------------- settings
    def _configuration_locked(self) -> bool:
        local_setup_thread = getattr(self, "_local_setup_thread", None)
        return bool(getattr(self, "_saving_recording", False)) or getattr(
            self, "session", None
        ) is not None or bool(
            getattr(self, "_transcribing", False)
        ) or bool(
            getattr(self, "_batch_running", False)
        ) or bool(getattr(self, "_analyzing", False)) or bool(
            getattr(self, "_asking_question", False)
        ) or bool(local_setup_thread is not None and local_setup_thread.is_alive())

    def _effective_runtime_device(self) -> str:
        """Return the device used by the active runtime or its preference."""
        if not runtime_manager.use_external_runtime():
            return "cuda"
        return runtime_manager.active_runtime_device() or runtime_manager.resolve_device()

    def _room_blocked_by_device(self) -> bool:
        return (
            runtime_manager.use_external_runtime()
            and self._effective_runtime_device() == "cpu"
        )

    def _reject_locked_configuration(self) -> bool:
        if not self._configuration_locked():
            return False
        self._put(
            "warn",
            _msg("warn.settingsLocked"),
        )
        return True

    def _persist_settings(self) -> bool:
        """Write preferences without letting an I/O failure break the bridge."""
        lock = getattr(self, "_settings_save_lock", None)
        if lock is None:
            lock = threading.Lock()
            self._settings_save_lock = lock
        try:
            with lock:
                save(self.settings)
        except Exception:  # noqa: BLE001
            log.exception("settings save failed")
            if getattr(self, "_events", None) is not None:
                self._put(
                    "warn",
                    _msg("warn.settingsSaveFailed"),
                )
            return False
        return True

    def _output_guard(self):
        """Serialize transcript, analysis, export, and cleanup file access."""
        return getattr(self, "_output_lock", nullcontext())

    def set_mode(self, value: str) -> dict:
        if self._reject_locked_configuration():
            return {"ok": False, "error": _msg("warn.settingsLocked")}
        if value not in {m.key for m in MODES}:
            self._put("error", _msg("error.unknownMode", value=repr(value)))
            return {"ok": False, "error": _msg("error.unknownMode", value=repr(value))}
        if value in ("room", "online") and self._room_blocked_by_device():
            return {"ok": False, "error": _msg("error.roomNeedsGpu")}
        plan = self.get_local_setup_plan(self.settings.engine, value)
        if plan["supported"] and not plan["ready"]:
            return {"ok": False, "needs_local_setup": True, "local_setup": plan}
        idle_before = self._local_engine_idle_at_startup()
        self.settings.mode = value
        self._persist_settings()
        self._prewarm_if_engine_needed_again(idle_before)
        return {"ok": True, "mode": value}

    def set_local_device(self, value: str) -> dict:
        """Persist the Local Runtime device preference and refresh its state."""
        if self._reject_locked_configuration():
            return {"ok": False, "error": _msg("warn.settingsLocked")}
        if value not in LOCAL_DEVICES:
            return {
                "ok": False,
                "error": _msg("error.unknownDevice", value=repr(value)),
            }

        previous = self.settings.local_device
        previous_mode = self.settings.mode
        self.settings.local_device = value
        runtime_manager.set_preferred_device(value)
        mode = self.settings.mode
        if mode in ("room", "online") and self._room_blocked_by_device():
            mode = "call"
            self.settings.mode = mode
        if not self._persist_settings():
            self.settings.local_device = previous
            runtime_manager.set_preferred_device(previous)
            self.settings.mode = previous_mode
            return {"ok": False, "error": _msg("warn.settingsSaveFailed")}

        resolved = self._effective_runtime_device()
        if previous_mode in ("room", "online") and mode == "call":
            self._put("warn", _msg("warn.roomDisabledOnCpu"))
        self._put("settings", {
            "local_device": value,
            "mode": self.settings.mode,
        })
        self._put("models_state", self._models_snapshot())
        self._emit_local_setup(self.settings.engine, self.settings.mode)
        return {
            "ok": True,
            "local_device": value,
            "resolved_device": resolved,
            "mode": self.settings.mode,
        }

    def _activate_engine_selection(self, engine: str) -> dict:
        """Apply the engine's model-responsibility coupling to settings.

        Shared by ``set_engine`` and the local-setup completion paths so the
        ``local_engine`` memory and the Nemotron live coupling cannot drift when
        an engine becomes active outside the ordinary selector. Returns the
        changed live-coupling fields for the caller's settings event.
        """
        self.settings.engine = engine
        payload: dict = {}
        if engine in LOCAL_ENGINE_KEYS:
            self.settings.local_engine = engine
        if engine == "nemotron":
            if not self.settings.live_transcription:
                self.settings.live_transcription = True
                payload["live_transcription"] = True
            if self.settings.live_transcription_method != "streaming":
                self.settings.live_transcription_method = "streaming"
                payload["live_transcription_method"] = "streaming"
        elif engine == "native":
            if self.settings.live_transcription:
                self.settings.live_transcription = False
                payload["live_transcription"] = False
            if self.settings.live_transcription_method != "chunked":
                self.settings.live_transcription_method = "chunked"
                payload["live_transcription_method"] = "chunked"
        elif self.settings.live_transcription_method == "streaming":
            self.settings.live_transcription_method = "chunked"
            payload["live_transcription_method"] = "chunked"
        return payload

    def set_engine(self, value: str, model: Optional[str] = None) -> dict:
        if self._reject_locked_configuration():
            return {"ok": False, "error": _msg("warn.settingsLocked")}
        if value not in {e.key for e in ENGINES}:
            self._put("error", _msg("error.unknownEngine", value=repr(value)))
            return {"ok": False, "error": _msg("error.unknownEngine", value=repr(value))}
        key = value
        previous_engine = self.settings.engine
        # Optional explicit model for the target engine (the first-run
        # guide's Whisper card promises whisper-small). It must be selected
        # BEFORE the readiness plan is built, so the returned LocalSetupDialog
        # disclosure and its installer price and download the promised model
        # instead of the previous selection. The model is part of the engine
        # intent: a user who cancels the setup dialog keeps the promised
        # local size, which no other engine reads. Invalid values are
        # ignored and the historical selection logic applies unchanged.
        requested = model if (model is not None and model in _model_values(key)) else None
        if requested is not None:
            if key == "groq":
                self.settings.groq_model = requested
            elif key == "nemotron":
                self.settings.live_streaming_model = requested
            elif key == "native":
                self.settings.native_model = requested
            else:
                self.settings.whisper_model = requested
            self._persist_settings()
        plan = self.get_local_setup_plan(key, self.settings.mode)
        if plan["supported"] and not plan["ready"]:
            return {"ok": False, "needs_local_setup": True, "local_setup": plan}
        coupling = self._activate_engine_selection(key)
        if coupling:
            self._put("settings", coupling)
        if previous_engine == "local" and key != "local":
            # The pooled WhisperX engine holds device memory for the rest of the
            # session, and the engine we just switched to resolves its own
            # backend — the Nemotron live runtime can be pushed onto the CPU by
            # memory it never asked for. Leaving the local engine is the one
            # moment we know that residency is unwanted, so hand it back.
            from transcribe.engine_pool import release_local_engines

            released = release_local_engines()
            if released:
                log.info(
                    "engine_pool: released %d local engine(s) on switch %s -> %s",
                    released,
                    previous_engine,
                    key,
                )
                # Unloading a resident model is a real, user-visible consequence:
                # the next local transcription pays a cold load. Say so instead
                # of letting it look like the app got slower on its own.
                self._put("warn", _msg("warn.localEngineReleased"))
        # Pick a valid model for the new engine; the old model label does not
        # exist in the other engine's list (e.g. "medium" is not a Groq model).
        model_values = _model_values(key)
        new_model = self._current_model_for(key)
        if not new_model or new_model not in model_values:
            new_model = model_values[0]
            if key == "groq":
                self.settings.groq_model = new_model
            elif key == "nemotron":
                self.settings.live_streaming_model = new_model
            elif key == "native":
                self.settings.native_model = new_model
            else:
                self.settings.whisper_model = new_model
        self._persist_settings()
        self._put("settings", {
            "engine": key,
            "local_engine": self.settings.local_engine,
            "model_values": model_values,
            "model": new_model,
            "live_transcription": self.settings.live_transcription,
            "live_transcription_method": self.settings.live_transcription_method,
        })
        if key == "groq":
            self._put("warn", _msg("warn.cloudEngine"))
        if key != "local":
            # Leaving the local engine makes an in-flight Whisper prewarm
            # irrelevant to the UI. The daemon thread cannot be cancelled (the
            # CUDA load has no checkpoint) and still finishes into the pooled
            # cache, but we drop the "prewarming" state now so the frontend
            # stops showing "Loading …" and unlocks recording/model controls
            # for the engine that no longer needs that model.
            lock = getattr(self, "_models_lock", None)
            cleared = False
            if lock is not None:
                with lock:
                    if (
                        getattr(self, "_download_state", None)
                        and self._download_state.get("state") == "prewarming"
                    ):
                        self._download_state = None
                        cleared = True
            elif (
                getattr(self, "_download_state", None)
                and self._download_state.get("state") == "prewarming"
            ):
                self._download_state = None
                cleared = True
            if cleared:
                self._put("models_state", self._models_snapshot())
        return {
            "ok": True,
            "engine": key,
            "model": new_model,
            "local_engine": self.settings.local_engine,
            "live_transcription": self.settings.live_transcription,
            "live_transcription_method": self.settings.live_transcription_method,
        }

    def set_ui_language(self, value: str) -> dict | None:
        if value not in UI_LANGUAGES:
            return
        self.settings.ui_language = value
        self._persist_settings()
        return {"ok": True, "value": value}

    def set_model(self, value: str) -> None:
        if self._reject_locked_configuration():
            return
        if self.settings.engine == "groq":
            self.settings.groq_model = value
        else:
            self.settings.whisper_model = value
        self._persist_settings()
        self._put("models_state", self._models_snapshot())
        if self.settings.engine == "local":
            self._prewarm_local_engine(value)

    def _glossary_prompt(self) -> str:
        from transcribe.glossary import build_glossary_prompt

        return build_glossary_prompt(
            self.settings.glossary,
            getattr(self, "_meeting_glossary", []),
        )

    def set_glossary(self, value: object) -> dict:
        if self._reject_locked_configuration():
            return {"ok": False, "error": _msg("warn.settingsLocked")}
        from templates import serialize_entries
        from transcribe.glossary import normalize_entries

        # Structured storage: keep {term, variants} entries as-is (collapsed
        # to plain strings when there are no variants); flattening happens
        # only at the prompt boundary, so the panel never degrades the data.
        terms = serialize_entries(normalize_entries(value))
        self.settings.glossary = terms
        if not self._persist_settings():
            return {"ok": False, "error": _msg("warn.settingsSaveFailed")}
        self._put("settings", {"glossary": list(terms)})
        return {"ok": True, "glossary": list(terms)}

    # --------------------------------------------------- glossary templates
    def _templates_snapshot(self) -> list:
        """Deep-copied template list for events and initial state."""
        store = getattr(self, "_templates", None)
        if store is None:
            return []
        lock = getattr(self, "_templates_lock", None)
        if lock is None:
            return copy.deepcopy(store.get("templates", []))
        with lock:
            return copy.deepcopy(store.get("templates", []))

    def _ensure_template_backing_stores(self) -> None:
        """Recover separate shared/local stores for lightweight test objects.

        Production instances initialize both stores before the effective
        overlay. Tests that construct ``WebApi`` with ``__new__`` historically
        set only ``_templates``; deriving the backing stores keeps those tests
        and defensive partial instances compatible.
        """
        if hasattr(self, "_shared_templates") and hasattr(self, "_local_templates"):
            return
        effective = getattr(self, "_templates", {"version": STORE_VERSION, "templates": []})
        local_names = set(getattr(self, "_local_template_names", set()))
        templates = effective.get("templates", []) if isinstance(effective, dict) else []
        self._shared_templates = {
            "version": effective.get("version", STORE_VERSION),
            "templates": copy.deepcopy([
                template
                for template in templates
                if not (
                    isinstance(template, dict)
                    and template.get("name")
                    and template["name"].casefold() in local_names
                )
            ]),
        }
        self._local_templates = {
            "version": STORE_VERSION,
            "templates": copy.deepcopy([
                template
                for template in templates
                if (
                    isinstance(template, dict)
                    and template.get("name")
                    and template["name"].casefold() in local_names
                )
            ]),
        }

    def _rebuild_template_overlay(self) -> None:
        """Recreate the visible store with local templates over shared ones."""
        self._ensure_template_backing_stores()
        effective = copy.deepcopy(self._shared_templates)
        self._templates, self._local_template_names = merge_local_templates(
            effective,
            self._local_templates,
        )

    def _save_template_store(self) -> bool:
        """Persist the shared template store; local-only templates never reach disk.

        The shared and local stores remain separate in memory, so a local
        template that shadows the same shared name cannot delete that shared
        entry and can never leak into ``templates.json``. Callers hold
        ``_templates_lock``, so disk writes cannot interleave.
        """
        self._ensure_template_backing_stores()
        try:
            save_templates(self._shared_templates)
        except Exception:  # noqa: BLE001
            log.exception("template store save failed")
            self._put("warn", _msg("error.templateSaveFailed"))
            return False
        return True

    def _save_local_template_store(self) -> bool:
        """Persist personal templates only to the gitignored local store."""
        self._ensure_template_backing_stores()
        try:
            save_templates(self._local_templates, LOCAL_TEMPLATES_FILE)
        except Exception:  # noqa: BLE001
            log.exception("local template store save failed")
            self._put("warn", _msg("error.templateSaveFailed"))
            return False
        return True

    def list_glossary_templates(self) -> dict:
        """Return all stored templates for the manager UI."""
        return {"ok": True, "templates": self._templates_snapshot()}

    def save_glossary_template(self, name: object, terms: object) -> dict:
        """Create or replace a template by name (casefold-unique).

        Terms are normalized and serialized (plain strings collapse); an
        existing template with the same name keeps its position. Emits a
        ``glossary_templates`` event so the manager and the Recorder picker
        stay in sync.
        """
        if self._reject_locked_configuration():
            return {"ok": False, "error": _msg("warn.settingsLocked")}
        raw_name = str(name or "").strip()
        if not raw_name:
            return {"ok": False, "error": _msg("error.templateNameEmpty")}
        if len(" ".join(raw_name.split())) > MAX_TEMPLATE_NAME_CHARS:
            return {"ok": False, "error": _msg("error.templateNameTooLong")}
        with self._templates_lock:
            self._ensure_template_backing_stores()
            local = find_template(self._local_templates, raw_name) is not None
            target_store = self._local_templates if local else self._shared_templates
            try:
                template = upsert_template(target_store, raw_name, terms)
            except ValueError:
                return {"ok": False, "error": _msg("error.templateNameEmpty")}
            self._rebuild_template_overlay()
            saved = (
                self._save_local_template_store()
                if local
                else self._save_template_store()
            )
            if not saved:
                return {"ok": False, "error": _msg("error.templateSaveFailed")}
        self._put("glossary_templates", {"templates": self._templates_snapshot()})
        return {"ok": True, "template": template}

    def rename_glossary_template(self, old_name: object, new_name: object) -> dict:
        """Rename a template, rejecting collisions with an existing name.

        Renaming to a case-variant of the same name ("Acme" → "acme") is
        allowed and replaces the name in place.
        """
        if self._reject_locked_configuration():
            return {"ok": False, "error": _msg("warn.settingsLocked")}
        raw_new = str(new_name or "").strip()
        if not raw_new:
            return {"ok": False, "error": _msg("error.templateNameEmpty")}
        if len(" ".join(raw_new.split())) > MAX_TEMPLATE_NAME_CHARS:
            return {"ok": False, "error": _msg("error.templateNameTooLong")}
        with self._templates_lock:
            self._ensure_template_backing_stores()
            template = find_template(self._templates, str(old_name or ""))
            if template is None:
                return {"ok": False, "error": _msg("error.templateNotFound")}
            target = find_template(self._templates, raw_new)
            if target is not None and target is not template:
                return {"ok": False, "error": _msg("error.templateNameExists")}
            local = find_template(self._local_templates, str(old_name or "")) is not None
            target_store = self._local_templates if local else self._shared_templates
            backing = find_template(target_store, str(old_name or ""))
            if backing is None:
                return {"ok": False, "error": _msg("error.templateNotFound")}
            renamed = dict(backing)
            renamed["name"] = clean_template_name(raw_new)
            index = target_store["templates"].index(backing)
            target_store["templates"][index] = renamed
            self._rebuild_template_overlay()
            saved = (
                self._save_local_template_store()
                if local
                else self._save_template_store()
            )
            if not saved:
                return {"ok": False, "error": _msg("error.templateSaveFailed")}
        self._put("glossary_templates", {"templates": self._templates_snapshot()})
        return {"ok": True, "template": renamed}

    def delete_glossary_template(self, name: object) -> dict:
        """Delete a template by name; idempotent.

        Applied templates are copies in the per-meeting glossary, so deleting
        the template never breaks a meeting. Emits ``glossary_templates``.
        """
        if self._reject_locked_configuration():
            return {"ok": False, "error": _msg("warn.settingsLocked")}
        with self._templates_lock:
            self._ensure_template_backing_stores()
            local = find_template(self._local_templates, str(name or "")) is not None
            target_store = self._local_templates if local else self._shared_templates
            removed = delete_template(target_store, str(name or ""))
            if removed:
                self._rebuild_template_overlay()
            saved = True
            if removed:
                saved = (
                    self._save_local_template_store()
                    if local
                    else self._save_template_store()
                )
            if removed and not saved:
                return {"ok": False, "error": _msg("error.templateSaveFailed")}
        if removed:
            self._put("glossary_templates", {"templates": self._templates_snapshot()})
        return {"ok": True, "deleted": removed}

    def apply_glossary_template(self, name: object) -> dict:
        """Seed the per-meeting glossary from a stored template (apply before).

        Copies the template's terms (canonical + variants, collapsed to plain
        strings when an entry has no variants) into the ephemeral meeting
        glossary (the Recorder chips), so recording, import, batch, and live
        all pick them up through ``_glossary_prompt()`` with no pipeline
        change and the variants stay editable in the panel. Also records the
        applied template as ``_meeting_template`` provenance (name + entries)
        for the post-transcription pass. Accepted while recording, like
        ``set_meeting_glossary``; applied terms are copies, so deleting the
        template later never breaks a meeting.
        """
        from templates import serialize_entries
        from transcribe.glossary import normalize_entries

        template = find_template(self._templates, str(name or ""))
        if template is None:
            return {"ok": False, "error": _msg("error.templateNotFound")}
        terms = serialize_entries(normalize_entries(template.get("terms")))
        self._meeting_glossary = terms
        self._meeting_template = {
            "name": template["name"],
            "entries": list(template.get("terms", [])),
        }
        return {
            "ok": True,
            "meeting_glossary": list(terms),
            "template": dict(self._meeting_template),
        }

    def apply_template_to_transcript(
        self, name: object, preview_only: bool = False
    ) -> dict:
        """Apply a glossary template's post pass to the current workspace.

        Deterministic rewrite (design §6): every occurrence of a term's
        variants (and of the canonical spelling itself) is replaced with the
        canonical form — case-insensitive, whole-word, offline, engine-free.

        With ``preview_only=True`` nothing is mutated: per-segment changes
        (index, old, new, replacement count) are returned for the UI to show
        before committing. Otherwise copied workspace segments replace the
        current display/raw snapshots and a ``done`` event is emitted, which marks the transcript
        unsaved (the user re-saves explicitly — post-apply never auto-saves)
        and refreshes the transcript view.
        """
        if getattr(self, "session", None) is not None:
            return {"ok": False, "error": _msg("error.stopRecordingFirst")}
        if getattr(self, "_transcribing", False):
            return {"ok": False, "error": _msg("error.waitTranscription")}
        if getattr(self, "_saving_recording", False):
            return {"ok": False, "error": _msg("error.waitSavePrevious")}
        if getattr(self, "_batch_running", False):
            return {"ok": False, "error": _msg("error.batchRunning")}
        if getattr(self, "_analyzing", False) or getattr(
            self, "_asking_question", False
        ):
            return {"ok": False, "error": _msg("error.waitCurrentOp")}
        store = getattr(self, "_templates", None)
        template = find_template(store, str(name or "")) if store is not None else None
        if template is None:
            return {"ok": False, "error": _msg("error.templateNotFound")}
        segments = copy.deepcopy(list(getattr(self, "_last_segments", []) or []))
        if not segments:
            return {"ok": False, "error": _msg("error.noDataToSave")}
        from transcribe.glossary import apply_entries

        if preview_only:
            changes: list[dict] = []
            applied = 0
            for index, segment in enumerate(segments):
                old = (
                    segment.get("text")
                    if isinstance(segment, dict)
                    else getattr(segment, "text", "")
                )
                clone = copy.deepcopy([segment])
                _, seg_stats = apply_entries(clone, template.get("terms"))
                new = (
                    clone[0].get("text")
                    if isinstance(clone[0], dict)
                    else getattr(clone[0], "text", "")
                )
                count = sum(seg_stats.values())
                if new != old:
                    changes.append(
                        {"index": index, "old": old, "new": new, "count": count}
                    )
                    applied += count
            return {"ok": True, "applied": applied, "changes": changes, "preview": True}

        # Keep the pre-apply snapshot for the one-level undo; a re-apply
        # replaces the buffer so undo always restores the state before the
        # most recent application.
        undo = {
            "segments": copy.deepcopy(getattr(self, "_last_segments", []) or []),
            "raw_segments": copy.deepcopy(
                getattr(self, "_last_segments_raw", []) or []
            ),
            "analysis": copy.deepcopy(getattr(self, "_last_analysis", None)),
            "analysis_state": getattr(self, "_analysis_state", "idle"),
            "analysis_error": copy.deepcopy(getattr(self, "_analysis_error", "")),
            "content_dirty": bool(
                getattr(self, "_transcript_content_dirty", False)
            ),
            "saved_after_apply": False,
        }
        segments, stats = apply_entries(segments, template.get("terms"))
        if not stats:
            self._template_apply_undo = None
            return {"ok": True, "applied": 0, "changes": [], "preview": False}
        raw_segments = copy.deepcopy(undo["raw_segments"])
        if raw_segments:
            apply_entries(raw_segments, template.get("terms"))
        with self._transcribe_state_lock:
            self._template_apply_undo = undo
            self._last_segments = segments
            if raw_segments:
                self._last_segments_raw = raw_segments
            self._content_gen += 1
            self._transcript_content_dirty = True
        self._clear_analysis()
        self._clear_questions()
        self._put(
            "done",
            (
                self._last_stem,
                self._segment_payload(segments),
                self._last_mode,
                {"draft": False, "finalizing": False},
            ),
        )
        return {
            "ok": True,
            "applied": sum(stats.values()),
            "stats": stats,
            "changes": [],
            "preview": False,
        }

    def undo_template_apply(self) -> dict:
        """Revert the most recent ``apply_template_to_transcript`` (one level).

        Restores the pre-apply segment snapshot and emits a ``done`` event so
        the workspace and the save flow reflect the original text again. The
        buffer is cleared on any fresh transcription or loaded meeting, so a
        stale call returns ``undone: False`` instead of corrupting newer
        content.
        """
        if getattr(self, "session", None) is not None:
            return {"ok": False, "error": _msg("error.stopRecordingFirst")}
        if (
            getattr(self, "_transcribing", False)
            or getattr(self, "_saving_recording", False)
            or getattr(self, "_batch_running", False)
            or getattr(self, "_analyzing", False)
            or getattr(self, "_asking_question", False)
        ):
            return {"ok": False, "error": _msg("error.waitCurrentOp")}
        snapshot = getattr(self, "_template_apply_undo", None)
        if not snapshot:
            return {"ok": True, "undone": False}
        restored = copy.deepcopy(snapshot["segments"])
        with self._transcribe_state_lock:
            self._last_segments = restored
            self._last_segments_raw = copy.deepcopy(snapshot["raw_segments"])
            self._template_apply_undo = None
            self._content_gen += 1
            self._transcript_content_dirty = bool(
                snapshot["content_dirty"] or snapshot["saved_after_apply"]
            )
            self._last_analysis = copy.deepcopy(snapshot["analysis"])
            self._analysis_state = snapshot["analysis_state"]
            self._analysis_error = copy.deepcopy(snapshot["analysis_error"])
        self._put("analysis_done", self._last_analysis)
        self._put("analysis_state", self._analysis_state)
        self._put("analysis_error", self._analysis_error)
        self._clear_questions()
        self._put(
            "done",
            (
                self._last_stem,
                self._segment_payload(restored),
                self._last_mode,
                {"draft": False, "finalizing": False},
            ),
        )
        return {"ok": True, "undone": True}

    def re_transcribe_with_template(self, name: object) -> dict:
        """Re-transcribe the current/loaded meeting with a glossary template.

        Reuses the normal transcription pipeline on the existing source audio
        (the ``recordings/`` copies that ``load_meeting`` restores into
        ``_last_wavs``, or the current workspace's tracks): the template's
        terms seed the per-meeting glossary before the pass starts, and the
        meeting's own mode / diarization / speaker limit are restored, so a
        saved Call, Room, or Online meeting comes back the way it was.

        The engine/model come from the current settings (the same behavior as
        ``transcribe_last``). When the source audio is gone the API refuses
        with ``error.retranscribeNoAudio`` and the UI should fall back to the
        deterministic post pass (``apply_template_to_transcript``).
        """
        if getattr(self, "session", None) is not None:
            return {"ok": False, "error": _msg("error.stopRecordingFirst")}
        if getattr(self, "_transcribing", False):
            return {"ok": False, "error": _msg("error.waitTranscription")}
        if getattr(self, "_saving_recording", False):
            return {"ok": False, "error": _msg("error.waitSavePrevious")}
        if getattr(self, "_batch_running", False):
            return {"ok": False, "error": _msg("error.batchRunning")}
        if getattr(self, "_analyzing", False) or getattr(
            self, "_asking_question", False
        ):
            return {"ok": False, "error": _msg("error.waitCurrentOp")}
        store = getattr(self, "_templates", None)
        template = find_template(store, str(name or "")) if store is not None else None
        if template is None:
            return {"ok": False, "error": _msg("error.templateNotFound")}
        existing = {
            key: value
            for key, value in (getattr(self, "_last_wavs", {}) or {}).items()
            if value and Path(value).exists()
        }
        if not existing:
            return {"ok": False, "error": _msg("error.retranscribeNoAudio")}
        from templates import serialize_entries
        from transcribe.glossary import normalize_entries

        self._meeting_glossary = serialize_entries(
            normalize_entries(template.get("terms"))
        )
        self._meeting_template = {
            "name": template["name"],
            "entries": list(template.get("terms", [])),
        }
        started = self._start_transcription(
            existing,
            self._last_stem or Path(next(iter(existing.values()))).stem,
            mode_key=self._last_mode,
            with_diarization=getattr(self, "_last_with_diarization", True),
            max_speakers=getattr(self, "_last_max_speakers", None),
            invalidate_saved_analysis=True,
        )
        if not started:
            return {"ok": False, "error": _msg("error.transcriptionStartFailed")}
        return {"ok": True}

    def improve_transcript(
        self,
        glossary_mode: str = "meeting",
        template_name: str = "",
        with_diarization: bool = True,
        engine: object = None,
        model: object = None,
    ) -> dict:
        """Run the configured final ASR while preserving the visible transcript.

        The current quick/improved workspace is the cancellation snapshot and
        remains visible until the replacement commits. Source audio is never
        deleted on failure or cancellation.

        ``engine``/``model`` are one-off overrides for this pass only (the
        post-Stop "Improve with" choice): the settings are never rewritten.
        ``local``, ``groq``, ``nemotron``, and ``native`` may improve. A
        Nemotron pass runs the existing offline replay of the saved tracks
        and commits as ``quality="improved"``; with no explicit engine a
        nemotron *settings* engine replays its current quant
        (``live_streaming_model``). The replay cannot split one mixed track,
        so a diarized Nemotron pass is refused with
        ``error.nemotronNoDiarization`` before starting.
        """
        if getattr(self, "session", None) is not None:
            return {"ok": False, "error": _msg("error.stopRecordingFirst")}
        if getattr(self, "_transcribing", False):
            return {"ok": False, "error": _msg("error.waitTranscription")}
        if getattr(self, "_saving_recording", False):
            return {"ok": False, "error": _msg("error.waitSavePrevious")}
        if getattr(self, "_batch_running", False):
            return {"ok": False, "error": _msg("error.batchRunning")}
        if getattr(self, "_analyzing", False) or getattr(
            self, "_asking_question", False
        ):
            return {"ok": False, "error": _msg("error.waitCurrentOp")}

        engine_key_requested = (
            str(engine).strip() if engine is not None else ""
        )
        engine_override = engine_key_requested or None
        if engine_override is not None and engine_override not in (
            "local",
            "groq",
            "nemotron",
            "native",
        ):
            return {"ok": False, "error": _msg("error.invalidImproveEngine")}
        effective_engine = engine_override or self.settings.engine
        if effective_engine == "nemotron" and with_diarization:
            # The offline replay cannot split one mixed track: refuse before
            # starting instead of claiming a speaker-separated improvement.
            return {"ok": False, "error": _msg("error.nemotronNoDiarization")}
        model_override = (
            str(model).strip() if model is not None else ""
        ) or None
        if model_override is not None or engine_override is not None:
            chosen = engine_override or self.settings.engine
            values = _model_values(chosen)
            candidate = model_override or self._current_model_for(chosen)
            if candidate not in values:
                return {"ok": False, "error": _msg("error.unknownModel")}
            model_override = candidate
        if (engine_override or self.settings.engine) == "groq" and not getattr(
            self, "_groq_key", ""
        ):
            # No existing locale-agnostic missing-key payload fits (the Groq
            # engine path only fails asynchronously via probe_cloud with a
            # raw reason string), so this refuses synchronously with its own
            # key instead of starting a pass that is guaranteed to error.
            return {"ok": False, "error": _msg("error.groqKeyMissing")}

        mode = str(glossary_mode or "meeting")
        if mode not in {"none", "meeting", "template"}:
            return {"ok": False, "error": _msg("error.invalidGlossaryMode")}
        if mode == "none":
            glossary_prompt = ""
            # The explicit "no glossary" choice governs the deterministic
            # post pass too: no entries, no auto-apply, no card.
            glossary_entries: list = []
        elif mode == "meeting":
            from transcribe.glossary import build_glossary_prompt

            meeting_entries = list(
                getattr(
                    self,
                    "_last_meeting_glossary",
                    getattr(self, "_meeting_glossary", []),
                )
                or []
            )
            glossary_prompt = build_glossary_prompt(
                self.settings.glossary,
                meeting_entries,
            )
            glossary_entries = list(self.settings.glossary or []) + meeting_entries
        else:
            store = getattr(self, "_templates", None)
            template = (
                find_template(store, str(template_name or ""))
                if store is not None
                else None
            )
            if template is None:
                return {"ok": False, "error": _msg("error.templateNotFound")}
            from transcribe.glossary import build_glossary_prompt

            glossary_prompt = build_glossary_prompt(
                self.settings.glossary,
                template.get("terms", []),
            )
            glossary_entries = list(self.settings.glossary or []) + list(
                template.get("terms", []) or []
            )

        existing = {
            key: value
            for key, value in (getattr(self, "_last_wavs", {}) or {}).items()
            if value and Path(value).exists()
        }
        if not existing:
            return {"ok": False, "error": _msg("error.retranscribeNoAudio")}
        visible = list(getattr(self, "_last_segments", []) or [])
        quality = getattr(self, "_last_transcript_quality", "") or "improved"
        started = self._start_transcription(
            existing,
            self._last_stem or Path(next(iter(existing.values()))).stem,
            mode_key=self._last_mode,
            draft_segments=visible,
            preserved_quality=quality,
            with_diarization=bool(with_diarization),
            max_speakers=getattr(self, "_last_max_speakers", None),
            invalidate_saved_analysis=True,
            glossary_prompt_override=glossary_prompt,
            glossary_entries=glossary_entries,
            engine_override=engine_override,
            model_override=model_override,
            result_quality=(
                "improved" if effective_engine in ("nemotron", "native") else None
            ),
        )
        if not started:
            return {"ok": False, "error": _msg("error.transcriptionStartFailed")}
        return {"ok": True}

    def set_them_name(self, name: object) -> dict:
        """Store the per-meeting display name for the "them" speaker.

        Like ``set_meeting_glossary`` this is ephemeral meeting context, not
        configuration: it is intentionally accepted while recording so the
        name can be typed mid-call and applied by the final transcription
        pass. The frontend freezes the fields at Stop, so nothing after that
        changes the finished meeting.

        While a saved meeting is open in the workspace (``_loaded_stem``) the
        name is persisted into that meeting instead: every Call-mode "them"
        role segment is renamed and the .txt/.json pair is rewritten, so the
        change survives and shows up in meeting history.
        """
        clean_name = str(name or "").strip()
        if len(clean_name) > MAX_SPEAKER_NAME_CHARS:
            return {"ok": False, "error": _msg("error.themNameTooLong")}
        if self._loaded_meeting_active():
            return self._apply_loaded_them_name(self._loaded_stem, clean_name)
        self._them_name = clean_name
        return {"ok": True, "them_name": self._them_name}

    def set_meeting_title(self, value: object) -> dict:
        """Store the pending per-meeting title.

        Ephemeral meeting context, same lifecycle as ``them_name``: editable
        before and during recording, persisted with the final transcript
        (auto-save and manual save), and cleared once the meeting is saved.

        While a saved meeting is open in the workspace the title is persisted
        straight to that meeting's ``.meta.json`` (the same store
        ``rename_meeting`` writes), so the sidebar stays the single place to
        edit both title and speaker name for the open meeting.
        """
        title = str(value or "").strip()
        if len(title) > MAX_MEETING_TITLE_CHARS:
            return {"ok": False, "error": _msg("error.meetingTitleTooLong")}
        if self._loaded_meeting_active():
            return self._save_loaded_meeting_title(self._loaded_stem, title)
        self._meeting_title = title
        return {"ok": True, "meeting_title": self._meeting_title}

    def _loaded_meeting_active(self) -> bool:
        """True while a saved meeting is open and editable in the workspace.

        ``load_meeting`` records the open stem; any new capture, import, or
        deletion clears it, so the sidebar's title/them fields only persist
        into the open saved meeting while it is actually the workspace.
        """
        return bool(
            getattr(self, "_loaded_stem", None)
            and getattr(self, "_loaded_stem", None)
            == getattr(self, "_last_stem", None)
            and getattr(self, "session", None) is None
            and not getattr(self, "_transcribing", False)
        )

    @staticmethod
    def _call_them_name(segments: list) -> str:
        """Return the frozen display name of the Call-mode "them" speaker.

        Call meetings have no ``speaker_id``; the name lives on the role
        segments as ``speaker_name``. Room/Online/import transcripts carry
        stable speaker ids and have no single "them" identity, so they
        return empty and the sidebar hides the field.
        """
        for segment in segments:
            if (
                getattr(segment, "speaker", None) == "them"
                and not getattr(segment, "speaker_id", None)
            ):
                return str(getattr(segment, "speaker_name", "") or "")
        return ""

    def _apply_loaded_them_name(self, stem: str, name: str) -> dict:
        """Persist a renamed "them" speaker into the open saved Call meeting.

        Rewrites the .txt/.json pair under the meeting's own stem so the
        rename survives and is reflected in history. ``me`` role segments are
        left untouched (the local name is global settings, not per-meeting).
        """
        with self._transcribe_state_lock:
            segments = getattr(self, "_last_segments", None)
            if not segments:
                return {"ok": False, "error": _msg("error.noDataToSave")}
            them_segments = [
                segment for segment in segments
                if getattr(segment, "speaker", None) == "them"
                and not getattr(segment, "speaker_id", None)
            ]
            if not them_segments:
                # No "them" identity to rename (one-sided call, or Room/Online
                # speaker-id segments): a no-op success with the honest empty
                # value so the sidebar restores the field instead of erroring
                # on every keystroke.
                return {"ok": True, "them_name": ""}
            current = str(them_segments[0].speaker_name or "")
            if current == name:
                # Idempotent echo: the sidebar re-sends the value it just
                # received from ``meeting_context``; nothing changed.
                return {"ok": True, "them_name": name}
            for segment in them_segments:
                segment.speaker_name = name or None
            try:
                from config import OUTPUT_DIR
                from output import write_both

                with self._output_guard():
                    write_both(segments, stem=stem, out_dir=OUTPUT_DIR)
            except Exception as exc:  # noqa: BLE001
                for segment in them_segments:
                    segment.speaker_name = current or None
                return {
                    "ok": False,
                    "error": _msg("error.unexpected", message=str(exc)),
                    "them_name": current,
                }
            self._content_gen += 1
        self._emit_meeting_history()
        return {
            "ok": True,
            "them_name": name,
            "segments": self._segment_payload(segments),
        }

    def _save_loaded_meeting_title(self, stem: str, title: str) -> dict:
        """Persist a renamed title into the open saved meeting's meta file."""
        current = ""
        try:
            from output import load_meeting_title, save_meeting_title

            current = load_meeting_title(stem)
            if current == title:
                # Idempotent echo from the sidebar's meeting_context sync.
                return {"ok": True, "meeting_title": title}
            save_meeting_title(stem, title)
        except (OSError, ValueError) as exc:
            return {
                "ok": False,
                "error": _msg("error.unexpected", message=str(exc)),
                "meeting_title": current,
            }
        self._emit_meeting_history()
        return {"ok": True, "meeting_title": title}

    @staticmethod
    def _ensure_speaker_ids(segments: list) -> None:
        """Backfill stable ids for a Room/import transcript when necessary."""
        if any(getattr(segment, "speaker_id", None) for segment in segments):
            return
        named = [
            segment.speaker_name
            for segment in segments
            if getattr(segment, "speaker_name", None)
        ]
        if named:
            identities: dict[str, str] = {}
            for segment in segments:
                name = getattr(segment, "speaker_name", None)
                if name and name not in identities:
                    identities[name] = f"speaker_{len(identities) + 1}"
                segment.speaker_id = identities.get(name)
            return
        from diarize.assign import assign_speaker_ids

        assign_speaker_ids(segments)

    @staticmethod
    def _speaker_name_map(segments: list) -> dict[str, str]:
        names: dict[str, str] = {}
        for segment in segments:
            speaker_id = getattr(segment, "speaker_id", None)
            if speaker_id and speaker_id not in names:
                names[speaker_id] = str(segment.speaker_name or "")
        return names

    @staticmethod
    def _apply_speaker_name_map(segments: list, names: dict[str, str]) -> None:
        for segment in segments:
            speaker_id = getattr(segment, "speaker_id", None)
            if speaker_id:
                segment.speaker_name = names.get(speaker_id, "") or None

    def _apply_role_display_names(
        self,
        segments: list,
        *,
        preserve_existing: bool = False,
        them_name: str | None = None,
    ) -> None:
        """Apply Call-mode me/them names without touching Room speaker ids."""
        from diarize.assign import apply_display_names

        role_segments = [
            segment for segment in segments
            if not getattr(segment, "speaker_id", None)
        ]
        apply_display_names(
            role_segments,
            self.settings.me_name,
            (
                getattr(self, "_them_name", "")
                if them_name is None
                else str(them_name or "")
            ),
            preserve_existing=preserve_existing,
        )

    @staticmethod
    def _segment_payload(segments: list) -> list[dict]:
        return [
            {
                "start": segment.start,
                "end": segment.end,
                "speaker": segment.speaker,
                "speaker_name": segment.speaker_name,
                "speaker_id": getattr(segment, "speaker_id", None),
                "text": segment.text,
            }
            for segment in segments
        ]

    @staticmethod
    def _segments_duration(segments: list) -> float:
        """Return the end timestamp used for the workspace duration label."""
        return max(
            (float(getattr(segment, "end", 0.0) or 0.0) for segment in segments),
            default=0.0,
        )

    def set_speaker_names(self, names: object) -> dict:
        """Apply one custom name per detected Room/import speaker identity."""
        if self._configuration_locked():
            return {"ok": False, "error": _msg("warn.settingsLocked")}
        if getattr(self, "_last_transcript_is_draft", False):
            return {"ok": False, "error": _msg("error.draftNotFinal")}
        if not getattr(self, "_last_segments", None):
            return {"ok": False, "error": _msg("error.noDataToSave")}

        if not isinstance(names, dict):
            return {"ok": False, "error": _msg("error.invalidSpeakerNames")}

        # The transcription worker swaps ``_last_segments`` under this same
        # lock; hold it for the whole read-modify-write so a save landing on a
        # just-replaced list cannot drop the names (or persist a stale
        # transcript over the fresh one).
        with self._transcribe_state_lock:
            self._ensure_speaker_ids(self._last_segments)
            speaker_ids = list(self._speaker_name_map(self._last_segments))
            if not speaker_ids:
                return {"ok": False, "error": _msg("error.noSegmentsRemap")}
            clean_names = {
                speaker_id: str(names.get(speaker_id) or "").strip()
                for speaker_id in speaker_ids
            }
            if any(
                len(name) > MAX_SPEAKER_NAME_CHARS for name in clean_names.values()
            ):
                return {"ok": False, "error": _msg("error.speakerNameTooLong")}

            stem = self._last_stem or "meeting"
            previous_names = [segment.speaker_name for segment in self._last_segments]
            if not hasattr(self, "_meeting_speaker_names"):
                self._meeting_speaker_names = {}
            previous_override = self._meeting_speaker_names.get(stem)
            self._apply_speaker_name_map(self._last_segments, clean_names)
            self._meeting_speaker_names[stem] = clean_names
            try:
                from config import OUTPUT_DIR
                from output import write_both

                transcript_path = OUTPUT_DIR / f"{stem}.json"
                if transcript_path.is_file():
                    with self._output_guard():
                        write_both(self._last_segments, stem=stem, out_dir=OUTPUT_DIR)
            except Exception as exc:  # noqa: BLE001
                for segment, previous_name in zip(self._last_segments, previous_names):
                    segment.speaker_name = previous_name
                if previous_override is None:
                    self._meeting_speaker_names.pop(stem, None)
                else:
                    self._meeting_speaker_names[stem] = previous_override
                return {"ok": False, "error": _msg("error.unexpected", message=str(exc))}

            self._content_gen += 1
        self._emit_meeting_history()
        return {
            "ok": True,
            "names": clean_names,
            "segments": self._segment_payload(self._last_segments),
        }

    def set_me_name(self, value: object) -> dict:
        """Persist the global display name for the local user ("me")."""
        name = str(value or "").strip()
        self.settings.me_name = name
        if not self._persist_settings():
            return {"ok": False, "error": _msg("warn.settingsSaveFailed")}
        self._put("settings", {"me_name": name})
        return {"ok": True, "me_name": name}

    def set_meeting_glossary(self, value: object) -> dict:
        from templates import serialize_entries
        from transcribe.glossary import normalize_entries

        terms = serialize_entries(normalize_entries(value))
        self._meeting_glossary = terms
        return {"ok": True, "meeting_glossary": list(terms)}

    def set_openrouter_model(self, value: str) -> dict:
        if self._configuration_locked():
            return {"ok": False, "error": _msg("error.waitCurrentOp")}
        model = (value or DEFAULT_OPENROUTER_MODEL).strip()
        if not valid_openrouter_model_id(model):
            return {
                "ok": False,
                "error": _msg("error.invalidOpenrouterModel"),
            }
        self.settings.openrouter_model = model
        self._persist_settings()
        return {"ok": True, "model": model}

    def set_groq_analysis_model(self, value: str) -> dict:
        """Pin the Groq analysis model (catalog ids only; no free-form ids)."""
        if self._configuration_locked():
            return {"ok": False, "error": _msg("error.waitCurrentOp")}
        model = (value or DEFAULT_GROQ_ANALYSIS_MODEL).strip()
        if groq_analysis_model(model) is None:
            return {"ok": False, "error": _msg("error.invalidGroqModel")}
        self.settings.groq_analysis_model = model
        self._persist_settings()
        self._put("settings", {"groq_analysis_model": model})
        return {"ok": True, "model": model}

    def list_groq_analysis_models(self) -> dict:
        """The curated Groq analysis catalog for the settings dropdown.

        Static by design: Groq's /models endpoint mixes in transcription and
        enterprise models with no free/paid metadata, while this catalog is
        the honest, verified subset — each entry carries the selection-warning
        flag and the chunk ceiling the run will actually use.
        """
        models = [
            {
                "id": model["id"],
                "name": model["name"],
                "context_length": model["context_length"],
                "strict_tpm": model["strict_tpm"],
                "max_chunk_chars": model["max_chunk_chars"],
            }
            for model in GROQ_ANALYSIS_MODELS
        ]
        return {"ok": True, "models": models}

    def set_analysis_provider(self, value: str) -> dict:
        """Select the provider used by both summary generation and Q&A."""
        if self._configuration_locked():
            return {"ok": False, "error": _msg("error.waitCurrentOp")}
        provider = str(value or "").strip().lower()
        if provider not in ANALYSIS_PROVIDERS:
            return {
                "ok": False,
                "error": _msg("error.unknownAnalysisProvider", value=provider),
            }
        if provider == "custom" and (
            not self.settings.custom_api_base_url
            or not self.settings.custom_api_model
        ):
            return {"ok": False, "error": _msg("error.customApiNotConfigured")}
        self.settings.analysis_provider = provider
        self._persist_settings()
        self._put("settings", {"analysis_provider": provider})
        return {"ok": True, "provider": provider}

    def set_analysis_focus_default(self, sections=None, emphasis=None) -> dict:
        """Persist the default summary focus for future analyses.

        Only the section list and detail level are stored; the free-text
        instructions are ephemeral per-meeting input and never persisted.
        """
        from analysis.core import normalize_focus

        normalized = normalize_focus({
            "sections": sections if isinstance(sections, list) else [],
            "emphasis": emphasis if isinstance(emphasis, str) else "",
            "instructions": "",
        })
        self.settings.analysis_focus = {
            "sections": normalized["sections"],
            "emphasis": normalized["emphasis"],
        }
        self._persist_settings()
        self._put("settings", {"analysis_focus": self.settings.analysis_focus})
        return {"ok": True, "analysis_focus": self.settings.analysis_focus}

    def list_custom_models(
        self,
        base_url: str,
        api_key: str = "",
        force_refresh: bool = False,
    ) -> dict:
        """Fetch and cache one OpenAI-compatible ``GET /models`` catalogue."""
        try:
            from analysis.custom_api import list_models, normalize_base_url

            normalized_url = normalize_base_url(base_url)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": _exception_msg(exc), "models": []}
        key = str(api_key or "").strip() or self._custom_api_key
        identity = (normalized_url, key)
        cached = getattr(self, "_custom_models_cache", None)
        cached_at = getattr(self, "_custom_models_cache_at", 0.0)
        cache_ttl = getattr(self, "_custom_models_cache_ttl", 300.0)
        if (
            cached is not None
            and getattr(self, "_custom_models_cache_identity", None) == identity
            and not force_refresh
            and time.monotonic() - cached_at < cache_ttl
        ):
            return {"ok": True, "base_url": normalized_url, "models": cached}
        try:
            models = list_models(normalized_url, key)
        except Exception as exc:  # noqa: BLE001
            log.warning("Custom API model list failed: %s", exc)
            return {"ok": False, "error": _exception_msg(exc), "models": []}
        self._custom_models_cache = models
        self._custom_models_cache_at = time.monotonic()
        self._custom_models_cache_identity = identity
        return {"ok": True, "base_url": normalized_url, "models": models}

    def save_custom_api(self, base_url: str, model: str, api_key: str = "") -> dict:
        """Validate, persist, and activate the Custom API provider."""
        if self._configuration_locked():
            return {"ok": False, "error": _msg("error.waitCurrentOp")}
        existing = current_tokens()
        key = str(api_key or "").strip() or (existing.get("CUSTOM_API_KEY") or "")
        catalogue = self.list_custom_models(base_url, key)
        if not catalogue.get("ok"):
            return catalogue
        selected = str(model or "").strip()
        known_ids = {
            str(item.get("id") or "")
            for item in catalogue.get("models", [])
            if isinstance(item, dict)
        }
        if not selected or selected not in known_ids:
            return {"ok": False, "error": _msg("error.customApiModelUnavailable")}
        try:
            from credentials import save_tokens

            save_tokens(
                existing.get("GROQ_API_KEY") or "",
                existing.get("HF_TOKEN") or "",
                openrouter_api_key=existing.get("OPENROUTER_API_KEY") or "",
                custom_api_key=key,
            )
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": _msg("error.unexpected", message=str(exc))}
        self._custom_api_key = key
        self.settings.custom_api_base_url = str(catalogue["base_url"])
        self.settings.custom_api_model = selected
        self.settings.analysis_provider = "custom"
        self._persist_settings()
        self._put("settings", {
            "analysis_provider": "custom",
            "custom_api_base_url": self.settings.custom_api_base_url,
            "custom_api_model": selected,
        })
        return {
            "ok": True,
            "provider": "custom",
            "base_url": self.settings.custom_api_base_url,
            "model": selected,
            "credential_saved": bool(key),
        }

    def list_openrouter_models(self, force_refresh: bool = False) -> dict:
        """Return current compatible models plus the random free router."""
        random_model = {
            "id": DEFAULT_OPENROUTER_MODEL,
            "name": DEFAULT_OPENROUTER_MODEL,
            "context_length": None,
            "expiration_date": None,
            "is_free": True,
            "prompt_price": 0.0,
            "completion_price": 0.0,
            "supports_structured_output": True,
        }
        cached = getattr(self, "_openrouter_models_cache", None)
        cached_at = getattr(self, "_openrouter_models_cache_at", 0.0)
        cache_ttl = getattr(self, "_openrouter_models_cache_ttl", 300.0)
        cache_age = time.monotonic() - cached_at
        cache_fresh = (
            cached is not None
            and not force_refresh
            and cache_age < cache_ttl
        )
        if cache_fresh:
            return {"ok": True, "models": [random_model, *cached]}
        try:
            from analysis import list_models

            models = list_models()
        except Exception as exc:  # noqa: BLE001
            log.warning("OpenRouter model list failed: %s", exc)
            return {"ok": False, "error": _msg("error.unexpected", message=str(exc)), "models": [random_model]}
        self._openrouter_models_cache = models
        self._openrouter_models_cache_at = time.monotonic()
        return {"ok": True, "models": [random_model, *models]}

    def _openrouter_supports_structured_output(self, model_id: str) -> bool:
        """Use relaxed JSON prompting for catalog models without schema support."""
        if model_id == DEFAULT_OPENROUTER_MODEL:
            return True
        cached = getattr(self, "_openrouter_models_cache", None)
        if cached is None:
            try:
                from analysis import list_models

                cached = list_models()
                self._openrouter_models_cache = cached
                self._openrouter_models_cache_at = time.monotonic()
            except Exception as exc:  # noqa: BLE001
                log.warning("OpenRouter model capability lookup failed: %s", exc)
                return False
        for model in cached:
            if model.get("id") == model_id:
                return bool(model.get("supports_structured_output", True))
        return False

    def _resolve_chunk_cap(self, provider: str, model: str) -> int:
        """Transcript-chunk cap for the analysis model (24k floor, 128k ceiling).

        Only OpenRouter models with a known catalogue context window get a
        larger cap than the conservative 24k default; Custom APIs and the
        random free router keep it. Groq models carry their own catalog
        ceiling: the strict-TPM family must fit a request plus its answer
        inside 8K tokens/minute, so it is capped below 24k regardless of its
        context window. May fetch the model catalogue on a cold cache — call
        it from a worker thread, never the UI thread.
        """
        if provider == "groq":
            entry = groq_analysis_model(model)
            if entry:
                return int(entry["max_chunk_chars"])
            return MAX_CHUNK_CHARS
        if provider != "openrouter" or model == DEFAULT_OPENROUTER_MODEL:
            return MAX_CHUNK_CHARS
        context_length = None
        for entry in self.list_openrouter_models().get("models", []):
            if entry.get("id") == model:
                context_length = entry.get("context_length")
                break
        from analysis.core import chunk_cap_for_context

        return chunk_cap_for_context(context_length)

    def _resolve_model_name(self, model_id: str) -> str:
        """Return a human-friendly model name if the catalogue is already loaded.

        Deliberately never triggers a network fetch: if the cache is empty we
        fall back to the raw id rather than block the worker thread on an HTTP
        call. The catalogue is normally warm by the time an analysis completes
        because the user picked the model from the settings dialog.
        """
        if not model_id:
            return ""
        if model_id == DEFAULT_OPENROUTER_MODEL:
            return DEFAULT_OPENROUTER_MODEL
        cached = getattr(self, "_openrouter_models_cache", None)
        if not cached:
            return model_id
        for model in cached:
            if model.get("id") == model_id:
                name = model.get("name")
                return str(name) if isinstance(name, str) and name.strip() else model_id
        return model_id

    def _analysis_output_language(self, segments: list) -> Optional[str]:
        """The language analysis results must be written in: the transcript's
        own language (forced by the user's recognition setting, else the
        language the recognizer detected). ``None`` falls back to the base
        prompt, which asks for the transcript's predominant language."""
        setting = (self.settings.language or "").strip().lower()
        if setting and setting != "auto":
            return setting
        for seg in segments:
            lang = getattr(seg, "language", None)
            if lang:
                return str(lang)
        return None

    def _resolve_analysis_model_name(self, provider: str, model_id: str) -> str:
        if provider == "openrouter":
            return self._resolve_model_name(model_id)
        if provider == "groq":
            entry = groq_analysis_model(model_id)
            if entry:
                return str(entry["name"])
            return model_id
        cached = getattr(self, "_custom_models_cache", None) or []
        for model in cached:
            if model.get("id") == model_id:
                name = model.get("name")
                return str(name) if isinstance(name, str) and name.strip() else model_id
        return model_id

    def set_openrouter_data_collection(self, value: bool) -> dict:
        if self._configuration_locked():
            return {"ok": False, "error": _msg("error.waitCurrentOp")}
        enabled = bool(value)
        self.settings.openrouter_allow_data_collection = enabled
        self._persist_settings()
        return {"ok": True, "enabled": enabled}

    def _current_model_value(self) -> str:
        return self._current_model_for(self.settings.engine)

    def _current_model_for(self, engine_key: str) -> str:
        if engine_key == "groq":
            return self.settings.groq_model
        if engine_key == "nemotron":
            return self.settings.live_streaming_model
        if engine_key == "native":
            return self.settings.native_model
        return self.settings.whisper_model

    def set_language(self, value: str) -> None:
        if self._reject_locked_configuration():
            return
        self.settings.language = value
        self._persist_settings()

    def set_theme(self, theme: str) -> None:
        if theme not in {"dark", "light"}:
            theme = "dark"
        self.settings.theme = theme
        self._persist_settings()
        self._put("theme", theme)

    def set_theme_style(self, style: str) -> None:
        if style not in {"studio", "indigo"}:
            style = "studio"
        self.settings.theme_style = style
        self._persist_settings()
        self._put("theme_style", style)

    def set_animations(self, enabled: bool) -> None:
        self.settings.animations = bool(enabled)
        self._persist_settings()
        self._put("settings", {"animations": bool(enabled)})

    def set_delete_wav(self, value: bool) -> None:
        if self._reject_locked_configuration():
            return
        self.settings.delete_wav_after = bool(value)
        self._persist_settings()

    def set_recording_audio_format(self, value: str) -> dict:
        if self._configuration_locked():
            return {"ok": False, "error": _msg("error.waitCurrentOp")}
        if value not in RECORDING_AUDIO_FORMATS:
            return {
                "ok": False,
                "error": _msg("error.invalidAudioFormat", value=value),
            }
        self.settings.recording_audio_format = value
        self._persist_settings()
        self._put("settings", {"recording_audio_format": value})
        return {"ok": True, "value": value}

    def set_auto_save_transcript(self, value: bool) -> None:
        if self._reject_locked_configuration():
            return
        self.settings.auto_save_transcript = bool(value)
        self._persist_settings()
        self._put("settings", {"auto_save_transcript": self.settings.auto_save_transcript})

    def set_auto_save_analysis(self, value: bool) -> None:
        if self._reject_locked_configuration():
            return
        self.settings.auto_save_analysis = bool(value)
        self._persist_settings()
        self._put("settings", {"auto_save_analysis": self.settings.auto_save_analysis})

    def set_analysis_reasoning(self, value: object) -> dict:
        """Toggle the analysis model's hidden-reasoning pass for summaries.

        On by default (reasoning improves factual grounding of the summary);
        off makes hybrid-reasoning models answer in seconds. Persists
        immediately and mirrors the value through a ``settings`` event, like
        every sibling preference setter.
        """
        if self._reject_locked_configuration():
            return {"ok": False, "error": _msg("warn.settingsLocked")}
        self.settings.analysis_reasoning = bool(value)
        self._persist_settings()
        self._put(
            "settings",
            {"analysis_reasoning": self.settings.analysis_reasoning},
        )
        return {"ok": True, "value": self.settings.analysis_reasoning}

    def set_glossary_auto_apply(self, value: object) -> dict:
        """Toggle the deterministic post-transcript glossary rewrite.

        Persists immediately like every other preference setter and mirrors
        the value through a ``settings`` event, so a restarted frontend keeps
        the toggle in sync. Refused while the configuration is locked
        (recording/transcription/analysis in flight), like the sibling
        toggles.
        """
        if self._reject_locked_configuration():
            return {"ok": False, "error": _msg("warn.settingsLocked")}
        self.settings.glossary_auto_apply = bool(value)
        self._persist_settings()
        self._put(
            "settings",
            {"glossary_auto_apply": self.settings.glossary_auto_apply},
        )
        return {"ok": True, "value": self.settings.glossary_auto_apply}

    def _glossary_draft_readiness(self) -> tuple[str, bool]:
        """Which analysis provider can draft a template right now.

        OpenRouter is ready when its key is saved (the model has a default);
        Custom API is ready when a model is selected on a valid base URL —
        the key stays optional because localhost servers rarely need one;
        Groq is ready when the shared transcription key is saved (the model
        has a default).
        """
        provider = self.settings.analysis_provider
        if provider == "custom":
            base_url = str(self.settings.custom_api_base_url or "").strip()
            model = str(self.settings.custom_api_model or "").strip()
            return ("custom", bool(base_url and model))
        if provider == "groq":
            return ("groq", bool(getattr(self, "_groq_key", "")))
        return ("openrouter", bool(getattr(self, "_openrouter_key", "")))

    def get_glossary_draft_state(self) -> dict:
        """Readiness for the hub's AI "Generate" button (no caching)."""
        provider, ready = self._glossary_draft_readiness()
        return {"ok": True, "ready": ready, "provider": provider}

    def get_glossary_draft_prompt(self, description: object, target: object = None) -> dict:
        """The paste-ready prompt text for the manual external-AI draft flow.

        Purely local text assembly — no provider readiness required and
        nothing leaves the machine until the user pastes it somewhere.
        """
        from analysis.glossary_draft import (
            DraftDescriptionError,
            build_glossary_draft_prompt,
        )

        try:
            prompt = build_glossary_draft_prompt(
                description,
                target=target,
                output_language=self.settings.ui_language or None,
            )
        except DraftDescriptionError:
            return {"ok": False, "error": _msg("error.draftDescriptionRequired")}
        return {"ok": True, "prompt": prompt}

    def import_glossary_draft(self, text: object) -> dict:
        """Parse a manually pasted external-AI answer into draft entries.

        Local parsing only. On failure the payload carries ``detail`` — the
        raw parse error text the UI offers to copy back into the external AI
        together with its JSON, so the AI can fix its own answer.
        """
        from analysis.core import AnalysisError
        from analysis.glossary_draft import parse_glossary_draft_text

        try:
            entries = parse_glossary_draft_text(text)
        except AnalysisError as exc:
            return {
                "ok": False,
                "error": _msg("error.draftImportFailed"),
                "detail": str(exc),
            }
        return {"ok": True, "entries": entries}

    def generate_glossary_draft(self, description: object, target: object = None, existing: object = None) -> dict:
        """Draft glossary entries from a role/topic description.

        Calls the configured analysis provider with the description only —
        never a transcript, meeting, or glossary content — and returns the
        normalized entry list. ``target`` is the requested entry count (the
        core clamps it to 10..250; junk falls back to 100). Nothing is saved:
        the draft lands in the frontend editor and persists only through the
        existing manual save.
        """
        from analysis.core import AnalysisError
        from analysis.glossary_draft import (
            DraftDescriptionError,
            DraftProviderError,
            clean_description,
            generate_glossary_draft as _generate,
        )

        provider, ready = self._glossary_draft_readiness()
        if not ready:
            return {"ok": False, "error": _msg("error.draftProviderNotReady")}
        if not clean_description(description):
            return {"ok": False, "error": _msg("error.draftDescriptionRequired")}
        model = (
            self.settings.openrouter_model
            if provider == "openrouter"
            else (
                self.settings.groq_analysis_model
                if provider == "groq"
                else self.settings.custom_api_model
            )
        )
        try:
            if provider == "openrouter":
                from analysis import openrouter as transport_module

                request_json = transport_module._request_json
                # Inside the guarded block: a catalogue hiccup (or any
                # unexpected failure in the capability lookup) must surface
                # as a localized payload, not a rejected JS promise.
                structured = self._openrouter_supports_structured_output(model)
            elif provider == "groq":
                from analysis import groq as transport_module

                request_json = transport_module._request_json
                structured = True
            else:
                from analysis import custom_api as transport_module

                def request_json(
                    payload, api_key, _base=self.settings.custom_api_base_url
                ):
                    return transport_module._request_json(
                        payload, api_key, base_url=_base
                    )

                structured = True
            entries = _generate(
                description,
                provider=provider,
                transport=request_json,
                model=model,
                api_key=(
                    self._openrouter_key
                    if provider == "openrouter"
                    else (
                        self._groq_key
                        if provider == "groq"
                        else self._custom_api_key
                    )
                ),
                base_url=self.settings.custom_api_base_url or "",
                output_language=self.settings.ui_language or None,
                structured_output=structured,
                target=target,
                existing=existing,
                # Drafting a term list is a divergent task; hybrid-reasoning
                # models skip their hidden-reasoning pass so generation does
                # not stall for minutes before the JSON appears.
                disable_reasoning=(provider == "openrouter"),
                disable_thinking=(provider == "custom"),
                disable_reasoning_effort=(provider == "groq"),
                # The same privacy contract as summary/Q&A: the user's
                # data-collection choice travels with every OpenRouter
                # request ("deny" unless explicitly allowed).
                provider_options=(
                    {
                        "data_collection": (
                            "allow"
                            if self.settings.openrouter_allow_data_collection
                            else "deny"
                        )
                    }
                    if provider == "openrouter"
                    else None
                ),
            )
        except (DraftDescriptionError, DraftProviderError) as exc:
            return {"ok": False, "error": _exception_msg(exc)}
        except AnalysisError as exc:
            return {"ok": False, "error": _exception_msg(exc)}
        except Exception as exc:  # noqa: BLE001
            # A raw transport failure (dropped connection, timeout) must
            # still surface as a localized payload, not a rejected promise.
            return {"ok": False, "error": _exception_msg(exc)}
        return {"ok": True, "entries": entries}

    def set_live_transcription(self, value: bool) -> None:
        if self._reject_locked_configuration():
            return
        if self.settings.engine in ("nemotron", "native"):
            # Nemotron is a streaming engine: live is inherent, never
            # configurable. The native offline engine has no live path at
            # all. A stale caller cannot change either.
            return
        idle_before = self._local_engine_idle_at_startup()
        self.settings.live_transcription = bool(value)
        if (
            self.settings.live_transcription
            and self.settings.live_transcription_method == "streaming"
        ):
            self.settings.live_transcription_method = "chunked"
        self._persist_settings()
        self._put("settings", {
            "live_transcription": self.settings.live_transcription,
            "live_transcription_method": self.settings.live_transcription_method,
        })
        self._prewarm_if_engine_needed_again(idle_before)

    def set_live_transcription_method(self, value: str) -> dict:
        if self._configuration_locked():
            return {"ok": False, "error": _msg("error.waitCurrentOp")}
        if value not in LIVE_TRANSCRIPTION_METHODS:
            return {
                "ok": False,
                "error": _msg("error.invalidLiveSetting", value=value),
            }
        if self.settings.engine == "nemotron":
            # Always streaming on this engine; other methods are a no-op.
            return {"ok": True, "value": self.settings.live_transcription_method}
        if value == "streaming" and self.settings.engine in (
            "local",
            "groq",
            "native",
        ):
            # Streaming is the Nemotron model's responsibility: WhisperX,
            # Groq, and the native offline engine can only run chunked live.
            # The UI does not offer this call.
            return {"ok": False, "error": _msg("error.streamingNotSupported")}
        idle_before = self._local_engine_idle_at_startup()
        self.settings.live_transcription_method = value
        self._persist_settings()
        self._put("settings", {"live_transcription_method": value})
        self._prewarm_if_engine_needed_again(idle_before)
        return {"ok": True, "value": value}

    def set_live_streaming_model(self, value: str) -> dict:
        if self._configuration_locked():
            return {"ok": False, "error": _msg("error.waitCurrentOp")}
        if value not in LIVE_STREAMING_MODELS:
            return {
                "ok": False,
                "error": _msg("error.invalidLiveSetting", value=value),
            }
        self.settings.live_streaming_model = value
        self._persist_settings()
        self._put("settings", {"live_streaming_model": value})
        return {"ok": True, "value": value}

    def set_post_stop_transcription(self, value: str) -> dict:
        if self._configuration_locked():
            return {"ok": False, "error": _msg("error.waitCurrentOp")}
        if value not in POST_STOP_TRANSCRIPTION_ACTIONS:
            return {
                "ok": False,
                "error": _msg("error.invalidLiveSetting", value=value),
            }
        idle_before = self._local_engine_idle_at_startup()
        self.settings.post_stop_transcription = value
        self._persist_settings()
        self._put("settings", {"post_stop_transcription": value})
        self._prewarm_if_engine_needed_again(idle_before)
        return {"ok": True, "value": value}

    def set_live_chunk_seconds(self, value: float) -> None:
        if self._reject_locked_configuration():
            return
        try:
            seconds = float(value)
        except (TypeError, ValueError):
            self._put(
                "warn",
                _msg("warn.liveIntervalInvalid"),
            )
            return
        if not math.isfinite(seconds):
            self._put(
                "warn",
                _msg("warn.liveIntervalInvalid"),
            )
            return
        if seconds < 1.0:
            seconds = 1.0
        if seconds > 600.0:
            seconds = 600.0
        self.settings.live_chunk_seconds = seconds
        self._persist_settings()
        self._put("settings", {"live_chunk_seconds": self.settings.live_chunk_seconds})

    def _reregister_hotkeys(self) -> None:
        manager = getattr(self, "_hotkey_mgr", None)
        if manager is not None:
            manager.reregister({
                "start": self.settings.global_hotkey_start,
                "stop": self.settings.global_hotkey_stop,
            })

    def set_global_hotkey_start(self, value: str) -> dict:
        if self._reject_locked_configuration():
            return {"ok": False, "error": _msg("error.waitCurrentOp")}
        previous = self.settings.global_hotkey_start
        self.settings.global_hotkey_start = str(value or "").strip().lower()
        if not self._persist_settings():
            self.settings.global_hotkey_start = previous
            self._put("settings", {"global_hotkey_start": previous})
            return {"ok": False, "error": _msg("warn.settingsSaveFailed")}
        self._put("settings", {"global_hotkey_start": self.settings.global_hotkey_start})
        self._reregister_hotkeys()
        return {"ok": True, "value": self.settings.global_hotkey_start}

    def set_global_hotkey_stop(self, value: str) -> dict:
        if self._reject_locked_configuration():
            return {"ok": False, "error": _msg("error.waitCurrentOp")}
        previous = self.settings.global_hotkey_stop
        self.settings.global_hotkey_stop = str(value or "").strip().lower()
        if not self._persist_settings():
            self.settings.global_hotkey_stop = previous
            self._put("settings", {"global_hotkey_stop": previous})
            return {"ok": False, "error": _msg("warn.settingsSaveFailed")}
        self._put("settings", {"global_hotkey_stop": self.settings.global_hotkey_stop})
        self._reregister_hotkeys()
        return {"ok": True, "value": self.settings.global_hotkey_stop}

    # ---------------------------------------------------------- devices
    def _populate_devices(self) -> None:
        from audio import devices as devmod
        try:
            inputs = devmod.list_input_devices()
        except devmod.DeviceError:
            inputs = []
        try:
            loopbacks = devmod.list_loopback_devices()
        except devmod.DeviceError:
            loopbacks = []
        self._input_choices = [DeviceChoice(label=d.label, info=d) for d in inputs] or [
            DeviceChoice("—", None)
        ]
        if loopbacks:
            current = loopbacks[0]
            self._loopback_choices = [
                DeviceChoice(label=current.label, info=current, automatic=True),
                *[DeviceChoice(label=d.label, info=d) for d in loopbacks],
            ]
        else:
            self._loopback_choices = [DeviceChoice("—", None)]

    def _device_state(self) -> dict:
        return {
            "mic_values": [
                {"name": c.label, "automatic": c.automatic}
                for c in self._input_choices
            ],
            "loopback_values": [
                {"name": c.label, "automatic": c.automatic}
                for c in self._loopback_choices
            ],
            "mic": self._current_device_label("mic"),
            "loopback": self._current_device_label("loopback"),
            "loopback_auto": self.settings.loopback_auto,
        }

    def list_devices(self) -> dict:
        if self._configuration_locked():
            return self._device_state()
        self._populate_devices()
        return self._device_state()

    def set_devices(self, mic_label: str, lb_label: str) -> None:
        if self._reject_locked_configuration():
            return
        self.settings.input_device = _device_identity(self._choice_info("mic", mic_label))
        choice = self._choice("loopback", lb_label)
        self.settings.loopback_auto = bool(choice and choice.automatic)
        if choice is not None and not choice.automatic:
            self.settings.loopback_device = _device_identity(choice.info)
        self._persist_settings()

    def _choice(self, which: str, label: str) -> Optional[DeviceChoice]:
        choices = self._input_choices if which == "mic" else self._loopback_choices
        for choice in choices:
            if choice.label == label:
                return choice
        return None

    def _choice_info(self, which: str, label: str):
        choice = self._choice(which, label)
        return choice.info if choice is not None else None

    def _restore_last_recording(self) -> None:
        from audio.io import find_recording_audio, source_audio_files

        try:
            me_files = sorted(
                (
                    path for path in source_audio_files(RECORDINGS_DIR)
                    if path.stem.endswith("_me")
                ),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
        except OSError as exc:
            log.warning("could not restore source audio: %s", exc)
            return
        if not me_files:
            return
        me_path = me_files[0]
        stem = me_path.stem[:-3]
        them_path = find_recording_audio(
            RECORDINGS_DIR, stem, "them", me_path.suffix,
        )
        self._last_wavs = {"me": str(me_path)}
        if them_path is not None:
            self._last_wavs["them"] = str(them_path)
            self._last_mode = "call"
        else:
            self._last_mode = "room"
        self._last_stem = stem

    def get_meeting_audio(self) -> dict:
        """Playable source-audio URLs for the current workspace meeting.

        Read-only: reports only tracks that still exist on disk, so a deleted
        source file simply disappears from the player instead of breaking it.
        URLs point at the loopback media server because WebView2 refuses
        ``file://`` media on the page's HTTP origin.
        """
        from audio.media_server import url_for as media_url_for

        tracks = []
        for label, value in (getattr(self, "_last_wavs", {}) or {}).items():
            path = Path(value)
            if path.is_file():
                tracks.append({"label": label, "url": media_url_for(path)})
        tracks.sort(key=lambda track: (track["label"] != "me", track["label"]))
        return {"ok": True, "tracks": tracks}

    # ---------------------------------------------------------- credentials
    def save_credentials(self, groq: str, hf: str, openrouter: str = "") -> dict:
        from credentials import (
            current_tokens,
            save_tokens,
            verify_groq,
            verify_hf,
            verify_openrouter,
        )
        if self._configuration_locked():
            return {"ok": False, "error": _msg("error.waitCurrentOp")}
        existing = current_tokens()
        g = groq.strip() if groq and groq.strip() else (existing.get("GROQ_API_KEY") or "")
        h = hf.strip() if hf and hf.strip() else (existing.get("HF_TOKEN") or "")
        o = (
            openrouter.strip()
            if openrouter and openrouter.strip()
            else (existing.get("OPENROUTER_API_KEY") or "")
        )
        c = existing.get("CUSTOM_API_KEY") or ""
        try:
            save_tokens(g, h, openrouter_api_key=o, custom_api_key=c)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": _msg("error.unexpected", message=str(exc))}
        self._groq_key = g
        self._hf_key = h
        self._openrouter_key = o
        return {
            "ok": True,
            "groq": verify_groq(g),
            "hf": verify_hf(h),
            "openrouter": verify_openrouter(o),
        }

    def verify_credentials(self, groq: str, hf: str, openrouter: str = "") -> dict:
        from credentials import current_tokens, verify_groq, verify_hf, verify_openrouter
        # Mirror save_credentials: an empty field means "the stored key is kept",
        # so resolve it before verifying — otherwise the UI would always report a
        # saved key as "not provided" right after opening Settings.
        existing = current_tokens()
        g = groq.strip() if groq and groq.strip() else (existing.get("GROQ_API_KEY") or "")
        h = hf.strip() if hf and hf.strip() else (existing.get("HF_TOKEN") or "")
        o = (
            openrouter.strip()
            if openrouter and openrouter.strip()
            else (existing.get("OPENROUTER_API_KEY") or "")
        )
        return {
            "groq": verify_groq(g),
            "hf": verify_hf(h),
            "openrouter": verify_openrouter(o),
        }

    def get_credentials(self) -> dict:
        return current_tokens()

    def delete_credential(self, name: str) -> dict:
        if self._configuration_locked():
            return {"ok": False, "error": _msg("error.waitCurrentOp")}
        if name not in TOKEN_NAMES:
            return {
                "ok": False,
                "error": _msg("error.unknownToken", name=name),
            }
        try:
            delete_token(name)
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": _msg("error.unexpected", message=str(e))}
        if name == "GROQ_API_KEY":
            self._groq_key = ""
        elif name == "HF_TOKEN":
            self._hf_key = ""
        elif name == "OPENROUTER_API_KEY":
            self._openrouter_key = ""
        elif name == "CUSTOM_API_KEY":
            self._custom_api_key = ""
            self._custom_models_cache = None
            self._custom_models_cache_identity = None
        return {"ok": True}

    # ---------------------------------------------------------- recording
    @staticmethod
    def _normalize_max_speakers(value: object) -> Optional[int]:
        """Validate the optional pyannote cluster cap from the frontend."""
        if value is None or value == "" or value == "auto":
            return None
        if isinstance(value, bool):
            raise ValueError("boolean is not a speaker limit")
        if isinstance(value, float) and not value.is_integer():
            raise ValueError("speaker limit is not an integer")
        try:
            limit = int(value)
        except (TypeError, ValueError) as exc:
            raise ValueError("speaker limit is not an integer") from exc
        if not MIN_SPEAKER_LIMIT <= limit <= MAX_SPEAKER_LIMIT:
            raise ValueError("speaker limit is outside the supported range")
        return limit

    def start_recording(self, max_speakers: object = None) -> dict:
        start_lock = getattr(self, "_recording_start_lock", None)
        if start_lock is None:
            # Compatibility for focused tests that construct WebApi via
            # ``__new__`` instead of running the full initializer.
            start_lock = self._recording_start_lock = threading.Lock()
        if not start_lock.acquire(blocking=False):
            return {"ok": False, "error": _msg("error.recordingInProgress")}
        try:
            return self._start_recording(max_speakers)
        finally:
            start_lock.release()

    def _start_recording(self, max_speakers: object = None) -> dict:
        if getattr(self, "_saving_recording", False):
            return {"ok": False, "error": _msg("error.waitSavePrevious")}
        if self.session is not None:
            return {"ok": False, "error": _msg("error.recordingInProgress")}
        if getattr(self, "_transcribing", False):
            return {"ok": False, "error": _msg("error.waitTranscription")}
        if getattr(self, "_batch_running", False):
            return {"ok": False, "error": _msg("error.batchRunning")}
        mode_key = self.settings.mode
        # Analysis and Q&A no longer block a new recording: they continue in the
        # background and persist their result for the meeting they belong to
        # (see ``_autosave_stale_analysis``) instead of holding the UI hostage.
        # Refuse to start recording when the selected flow is not ready. The
        # frontend turns a missing Whisper error into an explicit download
        # confirmation; a missing Room dependency opens Local models. We never
        # silently auto-download GB-scale models mid-flow.
        setup_plan = self.get_local_setup_plan()
        if setup_plan["supported"] and not setup_plan["ready"]:
            return {
                "ok": False,
                "needs_local_setup": True,
                "local_setup": setup_plan,
                "error": _msg("error.localRuntimeNotInstalled"),
            }
        model_error = self._check_required_models_ready()
        if model_error is not None:
            return {"ok": False, "error": model_error}
        if (
            self.settings.live_transcription
            and self.settings.live_transcription_method == "streaming"
            and mode_key in ("call", "online")
        ):
            live_setup = self.get_live_streaming_setup()
            if not live_setup["ready"]:
                return {
                    "ok": False,
                    "needs_live_setup": True,
                    "live_setup": live_setup,
                    "error": _msg("error.liveSetupRequired"),
                }
        try:
            normalized_max_speakers = self._normalize_max_speakers(max_speakers)
        except ValueError:
            return {"ok": False, "error": _msg("error.invalidSpeakerLimit")}
        from audio.capture import CaptureError, RecordingSession

        if mode_key not in ("room", "online"):
            normalized_max_speakers = None
        # Auto mode follows the Windows output at recording time, not merely
        # the endpoint that was default when the app started.
        if mode_key in ("call", "online") and self.settings.loopback_auto:
            self._populate_devices()
            self._put("devices", self._device_state())

        mic = self._choice_info("mic", self._current_device_label("mic"))
        if mic is None:
            return {"ok": False, "error": _msg("error.selectMic")}
        loopback = None
        if mode_key in ("call", "online"):
            loopback = self._choice_info("loopback", self._current_device_label("loopback"))
            if loopback is None:
                return {"ok": False, "error": _msg("error.needLoopback")}
        # A live first-run mic probe holds the input device: close it before
        # capture opens so a global-hotkey start cannot contend with the probe.
        if getattr(self, "_mic_test", None) is not None:
            self.test_microphone_stop()
        try:
            self.session = RecordingSession(mic_device=mic, loopback_device=loopback)
            self.session.start()
        except CaptureError as exc:
            self.session = None
            return {"ok": False, "error": _msg("error.unexpected", message=str(exc))}
        with self._transcribe_state_lock:
            # Replace the workspace atomically so an in-flight analysis/Q&A
            # snapshot never mixes the old transcript with the new generation.
            self._content_gen += 1
            with self._gen_lock:
                self._gen += 1
            self._last_segments = []
            self._last_segments_raw = []
            self._last_transcript_is_draft = False
            self._transcript_content_dirty = False
            self._last_stem = ""
            self._loaded_stem = None
            self._meeting_speaker_names = {}
            self._last_meeting_glossary = []
        self._last_wavs = {}
        self._last_mode = mode_key
        self._last_with_diarization = True
        self._last_max_speakers = normalized_max_speakers
        self._recording_max_speakers = normalized_max_speakers
        # Call and Online both capture mic + loopback, so the stream pair alone
        # cannot tell them apart at Stop; remember the mode chosen at Start.
        self._recording_mode = mode_key
        self._transcription_warning = ""
        self._has_transcript = False
        self._transcription_state = "idle"
        self._clear_analysis()
        self._clear_questions()
        self._put("state", "recording")
        self._update_tray_tooltip("Me/Them Recorder — Recording...")
        self._put("timer", 0.0)
        self._put("has_wav", False)
        self._put("has_transcript", False)
        self._put("transcription_state", "idle")
        self._put(
            "meeting_context",
            {
                "meeting_glossary": list(getattr(self, "_meeting_glossary", [])),
                "them_name": getattr(self, "_them_name", ""),
                "meeting_title": getattr(self, "_meeting_title", ""),
                "loaded": False,
                "mode": mode_key,
            },
        )
        self._put("status", _msg("status.recording"))
        self._set_capture_warning("")
        self._put("channel_health", self._channel_health(self.session))
        self._recording_stem = time.strftime(
            "meeting_%Y-%m-%d_%H-%M-%S", time.localtime()
        )
        # Reset live-transcription state and, for opted-in Call/Online capture,
        # start the worker that drains/transcribes audio during recording.
        self._live_running = False
        self._live_attempted = False
        self._live_thread = None
        self._live_stop_event = None
        self._live_segments = []
        self._live_failed = False
        if self.settings.live_transcription and mode_key in ("call", "online") \
                and self.session.loopback is not None:
            self._start_live_worker(self._recording_stem)
        self._start_clock()
        return {"ok": True}

    def _start_clock(self) -> None:
        threading.Thread(target=self._run_clock, name="clock", daemon=True).start()

    def _run_clock(self) -> None:
        while not self._closing:
            session = self.session
            if session is None:
                break
            try:
                elapsed = session.elapsed()
            except Exception:  # noqa: BLE001
                elapsed = 0.0
            self._put("timer", elapsed)
            health = self._channel_health(session, elapsed)
            self._put("channel_health", health)
            self._put("level", health["me"]["level"])
            self._set_capture_warning(self._warning_from_health(health))
            if getattr(session, "state", None) is not None and session.state.name == "STOPPED":
                break
            time.sleep(POLL_MS / 1000.0)

    def _channel_health(self, session, elapsed: Optional[float] = None) -> dict:
        elapsed = session.elapsed() if elapsed is None else elapsed
        payload = {
            "mode": "call" if session.loopback is not None else "room",
            "me": _stream_health(session.mic.stream, elapsed),
            "them": None,
        }
        if session.loopback is not None:
            payload["them"] = _stream_health(session.loopback.stream, elapsed)
        return payload

    @staticmethod
    def _warning_from_health(health: dict, final: bool = False) -> list[dict]:
        warnings = []
        me = health.get("me")
        them = health.get("them")
        me_empty = bool(me) and (
            me["state"] == "missing" or (final and me["peak_dbfs"] <= EMPTY_SIGNAL_DBFS)
        )
        them_empty = bool(them) and (
            them["state"] == "missing" or (final and them["peak_dbfs"] <= EMPTY_SIGNAL_DBFS)
        )
        if me_empty:
            warnings.append(_msg("warn.micNotRecorded"))
        if them_empty:
            warnings.append(_msg("warn.themNotRecorded"))
        if final:
            # A channel whose compact captured timeline is shorter than the
            # session lost audio. The exact gap may be in the middle if the
            # device resumed, so report the amount without claiming that the
            # missing content was necessarily the final tail.
            for label, channel in (("me", me), ("them", them)):
                if channel is None or not channel.get("chunks"):
                    continue
                missing = float(channel.get("duration", 0.0)) - float(
                    channel.get("last_chunk_end", 0.0)
                )
                if missing > CAPTURE_STALL_WARNING_SECONDS:
                    warnings.append(
                        _msg(
                            "warn.micCaptureStopped"
                            if label == "me"
                            else "warn.themCaptureStopped",
                            minutes=max(1, int(round(missing / 60.0))),
                        )
                    )
        return warnings

    def _set_capture_warning(self, warning: str | list[dict]) -> None:
        # Empty warning lists become truthy after crossing into JavaScript.
        # Keep one absence sentinel so the frontend never mounts a blank red
        # banner when both capture channels are healthy.
        normalized = warning or ""
        if normalized == self._capture_warning:
            return
        self._capture_warning = normalized
        self._put("capture_warning", normalized)

    @staticmethod
    def _log_channel_health(health: dict) -> None:
        for label in ("me", "them"):
            channel = health.get(label)
            if channel is None:
                continue
            log.info(
                "capture health: %s device=%r chunks=%d peak_rms=%.1f dBFS duration=%.3fs state=%s",
                label,
                channel["device"],
                channel["chunks"],
                channel["peak_dbfs"],
                channel["duration"],
                channel["state"],
            )

    def pause_recording(self) -> None:
        if getattr(self, "_saving_recording", False):
            return
        if self.session is None:
            return
        from audio.capture import SessionState
        if self.session.state == SessionState.RECORDING:
            self.session.pause()
            self._put("state", "paused")
            self._put("status", _msg("status.paused"))
        elif self.session.state == SessionState.PAUSED:
            self.session.resume()
            self._put("state", "recording")
            self._put("status", _msg("status.recording"))
        # IDLE / STOPPED: emit nothing.

    def stop_recording(self) -> dict:
        stop_lock = getattr(self, "_recording_stop_lock", None)
        if stop_lock is None:
            stop_lock = self._recording_stop_lock = threading.Lock()
        with stop_lock:
            if getattr(self, "_saving_recording", False):
                return {"ok": True, "saving": True}
            if self.session is None:
                return {"ok": False, "error": _msg("error.noActiveRecording")}
            session = self.session
            stem = getattr(self, "_recording_stem", "") or time.strftime(
                "meeting_%Y-%m-%d_%H-%M-%S", time.localtime()
            )
            # Prefer the mode chosen at Start (Call and Online share the same
            # mic+loopback stream pair); fall back to stream inference only for
            # a session whose Start did not record one.
            mode_key = getattr(self, "_recording_mode", None) or (
                "call" if session.loopback is not None else "room"
            )
            max_speakers = (
                getattr(self, "_recording_max_speakers", None)
                if mode_key in ("room", "online")
                else None
            )
            session_was_stopped = (
                getattr(getattr(session, "state", None), "name", "") == "STOPPED"
            )
            self._saving_recording = True
            live_attempted = bool(getattr(self, "_live_attempted", False))
            # Publish the transition before any potentially slow device close,
            # live inference, or source-audio I/O. The frontend mirrors this state
            # optimistically so a serialized pywebview call also responds at
            # click time.
            self._put("state", "saving")
            self._update_tray_tooltip("Me/Them Recorder — Saving...")
            self._put("status", _msg("status.savingWav"))

        paths: dict[str, str] = {}
        save_error = ""
        completed_tracks: list[str] = []
        live_draft = []
        live_failed = False
        live_worker_stopped = not live_attempted
        try:
            # Freeze the authoritative timeline and reject new callback blocks
            # before waiting for the live worker. Captured chunks remain valid
            # after the device streams close, so its final drain can safely
            # consume the stable snapshot without extending the recording.
            session.stop()
            try:
                self._put("timer", session.elapsed())
            except Exception:  # noqa: BLE001
                log.debug("could not publish final recording timer", exc_info=True)
            if live_attempted:
                self._stop_live_worker()
                live_worker_stopped = True
                with self._live_segments_lock:
                    live_draft = list(self._live_segments)
                live_draft.sort(key=lambda segment: segment.start)
                live_failed = bool(getattr(self, "_live_failed", False))
            health = self._channel_health(session)
            self._put("channel_health", health)
            self._log_channel_health(health)
            self._set_capture_warning(self._warning_from_health(health, final=True))
            from audio.io import save_session
            saved = save_session(
                session.streams(),
                stem=stem,
                audio_format=self.settings.recording_audio_format,
            )
            paths = {k: str(v) for k, v in saved.items()}
        except Exception as exc:  # noqa: BLE001
            log.exception("save failed")
            save_error = str(exc)
            completed_tracks = sorted(
                str(label)
                for label in getattr(exc, "completed_paths", {}).keys()
            )
            self._put("error", _msg("error.saveFailed", message=save_error))
        finally:
            if not live_worker_stopped:
                self._stop_live_worker()
            self._last_stem = stem
            self._last_mode = mode_key
            save_failed = bool(save_error) or not paths
            if save_failed:
                # Stop has already frozen the capture buffers. Keep their
                # RecordingSession owner (and all live-finalization metadata)
                # so a later Stop call can retry persistence without resuming
                # devices or starting transcription from an incomplete source.
                with stop_lock:
                    self._saving_recording = False
                    if not session_was_stopped:
                        self._live_gen = getattr(self, "_live_gen", 0) + 1
                self._put("state", "save_error")
                self._put("status", _msg("status.saveError"))
                self._put("has_wav", False)
                self._update_tray_tooltip("Me/Them Recorder — Save error")
            else:
                self._last_wavs = dict(paths)
                with stop_lock:
                    if self.session is session:
                        self.session = None
                    self._saving_recording = False
                    if not session_was_stopped:
                        # Invalidate any in-flight live question: its answer
                        # belongs to a recording that no longer exists.
                        self._live_gen = getattr(self, "_live_gen", 0) + 1
                self._put("state", "idle")
                self._put("status", _msg("status.savedRecording"))
                self._put("has_wav", True)
                self._update_tray_tooltip(f"Me/Them Recorder {APP_VERSION}")
            self._put("storage", _recordings_storage_state())
        if save_error or not paths:
            error = (
                _msg("error.saveFailed", message=save_error)
                if save_error
                else _msg("error.audioNotSaved")
            )
            return {
                "ok": False,
                "error": error,
                "paths": {},
                "retryable": True,
                "completed_tracks": completed_tracks,
            }
        self._live_attempted = False
        # Room + Nemotron needs the Whisper pipeline for the final no matter
        # which post-Stop action resolved: the replay cannot split a single
        # mixed track into voices. Key the fallback on engine+mode rather
        # than the resolved action — the resolver passes explicit values
        # (e.g. legacy installs migrated to ``auto_improve``) through
        # unchanged, and those must follow the same Room rule.
        nemotron_room = (
            self.settings.engine == "nemotron"
            and mode_key == "room"
        )
        if paths and not getattr(self, "_closing", False):
            if live_attempted and not live_failed and live_draft:
                live_method = getattr(
                    self.settings, "live_transcription_method", "chunked"
                )
                live_model = (
                    self.settings.live_streaming_model
                    if live_method == "streaming"
                    else self._current_model_value()
                )
                self._commit_quick_transcript(
                    live_draft,
                    stem,
                    paths,
                    method=live_method,
                    model_id=live_model,
                    mode_key=mode_key,
                    # Provenance follows the producer, not the settings engine:
                    # a streaming draft is always a native-runtime product even
                    # when the user keeps ``local`` for post-Stop work.
                    engine=(
                        "nemotron"
                        if live_method == "streaming"
                        else self.settings.engine
                    ),
                    remote_speakers_combined=mode_key == "online",
                )
                action = resolve_post_stop_action(
                    self.settings.post_stop_transcription,
                    live_method,
                    self.settings.engine,
                )
                if action in ("auto_improve", "nemotron_final") and nemotron_room:
                    # Room has no channel identity: keep the Whisper pipeline
                    # for the final and say so.
                    from transcribe.glossary import build_glossary_prompt

                    started = self._start_transcription(
                        paths,
                        stem,
                        mode_key=mode_key,
                        draft_segments=live_draft,
                        preserved_quality="quick",
                        reuse_cached_engine=live_method == "chunked",
                        max_speakers=max_speakers,
                        glossary_prompt_override=build_glossary_prompt(
                            self.settings.glossary,
                            getattr(self, "_last_meeting_glossary", []),
                        ),
                        glossary_entries=(
                            list(self.settings.glossary or [])
                            + list(getattr(self, "_last_meeting_glossary", []) or [])
                        ),
                        engine_override="local",
                        persistent_warning=_msg("warn.nemotronRoomFallback"),
                    )
                    if started:
                        # After the call: ``_start_transcription`` resets the
                        # warning channel while starting the pass, and this
                        # banner must outlive that reset.
                        self._put(
                            "transcription_warning",
                            _msg("warn.nemotronRoomFallback"),
                        )
                elif action == "auto_improve":
                    from transcribe.glossary import build_glossary_prompt

                    self._start_transcription(
                        paths,
                        stem,
                        mode_key=mode_key,
                        draft_segments=live_draft,
                        preserved_quality="quick",
                        reuse_cached_engine=live_method == "chunked",
                        max_speakers=max_speakers,
                        glossary_prompt_override=build_glossary_prompt(
                            self.settings.glossary,
                            getattr(self, "_last_meeting_glossary", []),
                        ),
                        glossary_entries=(
                            list(self.settings.glossary or [])
                            + list(getattr(self, "_last_meeting_glossary", []) or [])
                        ),
                        # Decision 4: the migrated ``auto_improve`` value
                        # keeps meaning the full-source WhisperX/Groq pass.
                        # On a nemotron settings engine the worker would
                        # otherwise resolve the settings engine and replay
                        # the identical offline text without the glossary,
                        # so pin the LOCAL engine here too (its model comes
                        # from the independently persisted ``whisper_model``;
                        # a missing model surfaces the same honest
                        # localModelNotDownloaded refusal as the Room path).
                        engine_override=(
                            "local"
                            if self.settings.engine == "nemotron"
                            else None
                        ),
                    )
                elif action == "nemotron_final":
                    from transcribe.glossary import build_glossary_prompt

                    self._start_transcription(
                        paths,
                        stem,
                        mode_key=mode_key,
                        draft_segments=live_draft,
                        preserved_quality="quick",
                        engine_override="nemotron",
                        # The replay must honor the same frozen meeting
                        # glossary the neighbouring final passes do; the
                        # auto-apply then reuses exactly this list.
                        glossary_prompt_override=build_glossary_prompt(
                            self.settings.glossary,
                            getattr(self, "_last_meeting_glossary", []),
                        ),
                        glossary_entries=(
                            list(self.settings.glossary or [])
                            + list(getattr(self, "_last_meeting_glossary", []) or [])
                        ),
                    )
            else:
                # No quick draft to upgrade: the post-Stop action still does
                # not apply, but the Nemotron engine rule does — the replay
                # needs the saved channels, so Room keeps the Local pipeline.
                if nemotron_room:
                    started = self._start_transcription(
                        paths,
                        stem,
                        mode_key=mode_key,
                        draft_segments=live_draft or None,
                        max_speakers=max_speakers,
                        engine_override="local",
                        persistent_warning=_msg("warn.nemotronRoomFallback"),
                    )
                    if started:
                        self._put(
                            "transcription_warning",
                            _msg("warn.nemotronRoomFallback"),
                        )
                elif self.settings.engine == "nemotron":
                    self._start_transcription(
                        paths,
                        stem,
                        mode_key=mode_key,
                        draft_segments=live_draft or None,
                        engine_override="nemotron",
                    )
                elif self.settings.engine == "native":
                    self._start_transcription(
                        paths,
                        stem,
                        mode_key=mode_key,
                        draft_segments=live_draft or None,
                        max_speakers=max_speakers,
                    )
                else:
                    self._start_transcription(
                        paths,
                        stem,
                        mode_key=mode_key,
                        draft_segments=live_draft or None,
                        max_speakers=max_speakers,
                    )
        return {"ok": True, "paths": paths}

    def _auto_apply_glossary_result(
        self,
        segments: list,
        raw_segments: list,
        entries: object,
    ) -> dict:
        """Run the deterministic glossary post pass on workspace copies.

        Returns ``{applied, stats}`` when the setting is on, the combined
        glossary is non-empty, and at least one replacement was made — the
        caller then commits the rewritten segments and populates the one-level
        undo. Any other case returns ``{}`` and nothing changes: the pass is a
        no-op, not a state transition.
        """
        if not getattr(self.settings, "glossary_auto_apply", False):
            return {}
        from transcribe.glossary import apply_entries, normalize_entries

        if not normalize_entries(entries):
            return {}
        work = copy.deepcopy(list(segments or []))
        raw_work = copy.deepcopy(list(raw_segments or []))
        _, stats = apply_entries(work, entries)
        if raw_work:
            apply_entries(raw_work, entries)
        if not stats:
            return {}
        return {"applied": sum(stats.values()), "stats": stats,
                "segments": work, "raw_segments": raw_work}

    def _commit_auto_apply_undo(
        self, pre_segments: list, pre_raw: list, *, saved_after_apply: bool = True
    ) -> None:
        """Commit the workspace side effects of a successful auto-apply.

        Stores the one-level undo buffer from the pre-apply segments and bumps
        the content generation (the applied text is new content for any later
        analysis/Q&A snapshot).

        The transcript is NOT marked content-dirty here: both commit paths
        that call this write the applied text to disk in the same operation,
        so the saved files already match the workspace and a lingering flag
        would make the next save delete analysis sidecars generated for that
        same applied text. ``saved_after_apply`` records whether a save
        actually persisted the applied text in the same operation (the quick
        write always does; the final worker only when the auto-save ran and
        succeeded) — ``undo_template_apply`` uses it to re-dirty the
        transcript so the next save rewrites the restored pre-apply text and
        removes the stale sidecars.
        """
        with self._transcribe_state_lock:
            self._template_apply_undo = {
                "segments": copy.deepcopy(pre_segments),
                "raw_segments": copy.deepcopy(pre_raw),
                "analysis": copy.deepcopy(getattr(self, "_last_analysis", None)),
                "analysis_state": getattr(self, "_analysis_state", "idle"),
                "analysis_error": copy.deepcopy(getattr(self, "_analysis_error", "")),
                "content_dirty": bool(
                    getattr(self, "_transcript_content_dirty", False)
                ),
                "saved_after_apply": bool(saved_after_apply),
            }
            self._content_gen = getattr(self, "_content_gen", 0) + 1

    def _commit_quick_transcript(
        self,
        segments,
        stem: str,
        wavs: dict[str, str],
        *,
        method: str,
        model_id: str,
        mode_key: str,
        engine: str = "",
        remote_speakers_combined: bool = False,
    ) -> bool:
        """Make live text a complete, usable transcript and retain its source."""
        committed = list(segments or [])
        self._apply_role_display_names(committed, preserve_existing=True)
        # Questions asked in the live drawer belong to this quick meeting:
        # adopt them before the .qa.json write so Keep Quick / Ask keep them
        # too. The auto-improve path calls this again from
        # _start_transcription; adoption is single-shot (the live list is
        # cleared), so the second call is a no-op.
        self._adopt_live_questions()
        frozen_glossary = copy.deepcopy(
            getattr(self, "_meeting_glossary", []) or []
        )
        # F2 auto-apply: rewrite variants to canonical spellings BEFORE the
        # state commit and the disk write, so the saved meeting, meeting
        # history, and the workspace all carry the applied text. The entries
        # are exactly the combined list this pass's prompt used
        # (settings.glossary + the frozen meeting glossary).
        pre_apply_segments = copy.deepcopy(committed)
        pre_apply_raw: list = []
        auto_applied = self._auto_apply_glossary_result(
            committed,
            pre_apply_raw,
            list(self.settings.glossary) + frozen_glossary,
        )
        if auto_applied:
            committed = auto_applied["segments"]
        with self._transcribe_state_lock:
            self._last_segments = committed
            self._last_segments_raw = []
            self._last_transcript_is_draft = False
            self._last_transcript_quality = "quick"
            self._last_transcription_engine = str(engine or "")
            self._last_transcription_method = str(method or "")
            self._last_transcription_model_id = str(model_id or "")
            self._last_transcription_language = self.settings.language
            self._last_remote_speakers_combined = bool(
                remote_speakers_combined
            )
            self._last_meeting_glossary = frozen_glossary
            self._last_stem = stem
            self._last_mode = mode_key
            self._has_transcript = bool(committed)
            self._transcription_state = "ready" if committed else "idle"

        if auto_applied:
            self._commit_auto_apply_undo(pre_apply_segments, pre_apply_raw)
            self._put(
                "glossary_auto_applied",
                {
                    "applied": auto_applied["applied"],
                    "stats": auto_applied["stats"],
                    "stem": stem,
                },
            )

        saved = False
        title_saved = False
        if committed:
            try:
                from output import (
                    save_transcription_metadata,
                    write_both,
                    write_qa_history,
                )

                with self._output_guard():
                    write_both(
                        committed,
                        stem=stem,
                        wav_paths={key: Path(value) for key, value in wavs.items()},
                        delete_wav=False,
                    )
                    save_transcription_metadata(
                        stem,
                        "quick",
                        method,
                        model_id,
                        self.settings.language,
                        engine=engine,
                        remote_speakers_combined=remote_speakers_combined,
                        meeting_glossary=frozen_glossary,
                    )
                    write_qa_history(
                        list(getattr(self, "_question_history", [])), stem
                    )
                saved = True
                pending_title = getattr(self, "_meeting_title", "")
                if pending_title:
                    from output import save_meeting_title

                    save_meeting_title(stem, pending_title)
                title_saved = True
                self._emit_meeting_history()
            except Exception as exc:  # noqa: BLE001
                log.warning("quick transcript save failed: %s", exc)
                self._put(
                    "error",
                    _msg("error.unexpected", message=str(exc)),
                )

        if auto_applied:
            # The applied text is new content: drop analysis/Q&A derived from
            # the pre-apply wording (spec Ф2). The Q&A history file was already
            # written above from the pre-reset snapshot, so nothing is lost
            # from the saved meeting.
            self._clear_analysis()
            self._clear_questions()

        # Quick is a complete meeting boundary. Freeze its context above and
        # clear pending fields just like a successful final pass, otherwise a
        # global-hotkey recording could silently inherit names or glossary.
        with self._transcribe_state_lock:
            self._them_name = ""
            self._meeting_glossary = []
            self._meeting_template = None
            if title_saved:
                self._meeting_title = ""
        self._put(
            "meeting_context",
            {
                "meeting_glossary": [],
                "them_name": "",
                "meeting_title": getattr(self, "_meeting_title", ""),
                "loaded": False,
                "mode": mode_key,
            },
        )

        self._put(
            "done",
            (
                stem,
                self._segment_payload(committed),
                mode_key,
                {
                    "draft": False,
                    "finalizing": False,
                    "duration": self._segments_duration(committed),
                    "quality": "quick",
                    "remote_speakers_combined": bool(
                        remote_speakers_combined
                    ),
                },
            ),
        )
        self._put("transcript_quality", "quick")
        self._put("has_transcript", bool(committed))
        self._put("transcription_state", self._transcription_state)
        return saved or not committed

    # ---------------------------------------------------------- live transcription
    def _start_live_worker(self, stem: str) -> None:
        """Spawn the per-chunk live worker for an active Call/Online recording.

        The worker drains newly captured audio every ``live_chunk_seconds``,
        transcribes it through the hot engine from ``engine_pool``, and emits
        ``partial`` events. ``stop_recording`` harvests the accumulated buffer.
        """
        from audio.capture import SessionState

        self._live_running = True
        self._live_attempted = True
        self._live_stop_event = threading.Event()
        self._live_segments = []
        self._live_failed = False
        self._live_question_state = "idle"
        self._live_question_error = ""
        self._live_question_history = []
        self._live_question_cancel = threading.Event()
        self._live_gen = getattr(self, "_live_gen", 0) + 1
        # A fresh recording starts with an empty live-draft thread; the drawer
        # must not inherit questions asked during the previous recording.
        self._put("live_question_reset", None)
        self._put("transcription_state", "running")
        self._put("has_transcript", False)
        target = (
            self._run_streaming_live
            if self.settings.live_transcription_method == "streaming"
            else self._run_live
        )
        thread = threading.Thread(
            target=target, args=(stem,), name="live", daemon=True
        )
        self._live_thread = thread
        thread.start()
        # Reference SessionState so a failed import surfaces early, not mid-run.
        _ = SessionState

    def _run_streaming_live(self, stem: str) -> None:
        """Continuously feed two capture channels into one native model."""
        from audio.capture import SessionState
        from live_model_manager import validate_model
        from live_runtime_client import get_live_runtime_client
        from transcribe.streaming import StreamingCoordinator

        session = self.session
        if session is None or session.loopback is None:
            self._live_running = False
            return
        generation = self._live_gen
        coordinator_holder: dict[str, StreamingCoordinator] = {}

        def emit_delta(event: dict) -> None:
            coordinator = coordinator_holder.get("value")
            if coordinator is None:
                return
            if self._live_running and self._live_gen != generation:
                # A newer recording's worker owns the live state now; this
                # worker's late native events must not overwrite its draft.
                # (When no new worker is active — e.g. a save-error stop —
                # late finalization still enriches the retained draft.)
                return
            with self._live_segments_lock:
                self._live_segments = coordinator.segments
            if self._live_running and self._live_gen == generation:
                self._put("live_delta", event)

        coordinator = StreamingCoordinator(
            get_live_runtime_client(),
            emit_delta,
            generation=generation,
        )
        coordinator_holder["value"] = coordinator
        self._streaming_coordinator = coordinator
        me_start = 0
        them_start = 0
        # Peak/final lag live outside the try so the finally block can always
        # report them; ``lag_started`` keeps an early model-load failure from
        # logging a meaningless 0.0 as if the loop had measured something.
        peak_lag = 0.0
        last_lag = 0.0
        lag_started = False
        self._put("live_state", "streaming")
        try:
            validated = getattr(self, "_live_validated_model", None)
            if validated and validated[0] == self.settings.live_streaming_model:
                path = Path(validated[1])
            else:
                path = validate_model(self.settings.live_streaming_model)
            self._live_validated_model = None
            coordinator.start(
                path,
                backend="auto",
                language=self.settings.language,
            )
            self._log_live_start_conditions(coordinator)
            self._put("live_lag", 0.0)
            last_lag_at = 0.0
            lag_started = True
            while (
                self._live_running
                and self._live_gen == generation
                and self.session is session
            ):
                before = (me_start, them_start)
                if session.state == SessionState.RECORDING:
                    me_start, them_start = self._streaming_drain_once(
                        session,
                        coordinator,
                        me_start,
                        them_start,
                    )
                now = time.monotonic()
                if now - last_lag_at >= 1.0:
                    last_lag_at = now
                    last_lag = coordinator.lag_seconds()
                    peak_lag = max(peak_lag, last_lag)
                    self._put("live_lag", round(last_lag, 1))
                drained = (me_start, them_start) != before
                event = self._live_stop_event
                if event is None:
                    break
                # Do not add the old 100-ms polling sleep after every drained
                # audio batch. With Q8 the two sequential native feed calls
                # already consume most of a 320-ms audio window; sleeping here
                # makes an otherwise real-time worker fall behind a little on
                # every iteration. Keep a tiny yield to avoid a hot loop while
                # capture is continuously appending small chunks, and retain
                # the longer wait only when there was no audio to process.
                if event.wait(0.01 if drained else 0.10):
                    break
            # Stop freezes capture before signalling the worker, so the final
            # drain consumes a stable snapshot without adding late audio.
            if self._live_gen == generation and self.session is session:
                me_start, them_start = self._streaming_drain_once(
                    session,
                    coordinator,
                    me_start,
                    them_start,
                )
            segments = coordinator.finalize()
            if not (self._live_running and self._live_gen != generation):
                with self._live_segments_lock:
                    self._live_segments = segments
        except Exception:  # noqa: BLE001
            log.exception("live: streaming runtime failed")
            try:
                coordinator.abort()
            except Exception:  # noqa: BLE001
                log.debug("live: streaming abort failed", exc_info=True)
            if self._live_gen == generation:
                # A failure belongs to this worker's recording only; a timed
                # out worker unwinding after a newer Start must not flag the
                # new recording as failed.
                self._live_failed = True
                with self._live_segments_lock:
                    has_text = bool(self._live_segments)
                # A failure before the first committed token should use the normal
                # post-Stop pipeline. If useful text already exists, retain it only
                # as a recovery draft while the full-source pass replaces it.
                self._live_attempted = has_text
                self._put("warn", _msg("warn.liveStreamingError"))
        finally:
            if self._streaming_coordinator is coordinator:
                self._streaming_coordinator = None
            if self._live_gen == generation:
                # Drop our handles so a later stop_recording cannot join a
                # stale thread — but never clear a newer worker's handles
                # after a mid-flight restart replaced them.
                self._live_thread = None
                self._live_stop_event = None
                self._live_running = False
                # The drawer only exists while recording; a stale lag would
                # greet the next capture as if it were already behind. A worker
                # that failed before its first sample never published a reading
                # and must not publish 0.0 as one either.
                if lag_started:
                    self._put("live_lag", 0.0)
                    # One number per recording: the drawer's strip only shows a
                    # problem live, so this is how a session's actual lag can be
                    # checked against what the user saw.
                    log.info(
                        "live: streaming lag peak=%.1fs final=%.1fs",
                        peak_lag,
                        last_lag,
                    )

    @staticmethod
    def _stream_timeline_start(stream, start_index: int) -> float:
        with stream.lock:
            index = min(start_index, len(stream.chunks))
            if 0 <= index < len(stream.chunks):
                return float(stream.chunks[index].t_start)
        return 0.0

    @staticmethod
    def _power_plugged() -> Optional[bool]:
        """Whether the machine runs on AC power, or ``None`` when unknown.

        A laptop that drops to battery may power the discrete GPU down, which
        leaves the live runtime resolving ``auto`` to the CPU — and the CPU
        path is slower than real time. Recording it next to the backend turns
        that from a guess into a log line. The frozen app ships no psutil, so
        this asks the OS directly (Windows is the only supported platform).
        """
        class SystemPowerStatus(ctypes.Structure):
            _fields_ = [
                ("ACLineStatus", wintypes.BYTE),
                ("BatteryFlag", wintypes.BYTE),
                ("BatteryLifePercent", wintypes.BYTE),
                ("SystemStatusFlag", wintypes.BYTE),
                ("BatteryLifeTime", wintypes.DWORD),
                ("BatteryFullLifeTime", wintypes.DWORD),
            ]

        try:
            status = SystemPowerStatus()
            ok = ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status))
        except Exception:  # noqa: BLE001
            return None
        if not ok:
            return None
        if status.ACLineStatus == 1:
            return True
        if status.ACLineStatus == 0:
            return False
        return None

    def _log_live_start_conditions(self, coordinator) -> None:
        """Record what the live model was actually given to run on.

        ``load_model`` reports the backend the runtime resolved for ``auto``,
        and that is the difference between a live drawer that keeps up and one
        that falls permanently behind: on this hardware the GPU path runs far
        faster than real time while the CPU path is slower than it. Alongside
        it, note whether a local WhisperX engine is still resident in the pool
        (it competes for the same device memory) and whether the machine is on
        AC power. This stays a log line: the frontend has no consumer for the
        facts, and an unused bridge event is only dead payload.
        """
        from transcribe.engine_pool import has_cached

        info = getattr(coordinator, "backend_info", {}) or {}
        backend = str(getattr(coordinator, "model_backend", "") or "")
        architecture = str(info.get("architecture") or "")
        resident = has_cached("local")
        log.info(
            "live: streaming model loaded backend=%s arch=%s model=%s "
            "local_engine_resident=%s power_plugged=%s",
            backend or "<unknown>",
            architecture or "<unknown>",
            self.settings.live_streaming_model,
            resident,
            self._power_plugged(),
        )

    def _streaming_drain_once(
        self,
        session,
        coordinator,
        me_start: int,
        them_start: int,
    ) -> tuple[int, int]:
        from audio.io import collect_chunk_samples

        mic = session.mic.stream
        loopback = session.loopback.stream
        me_offset = self._stream_timeline_start(mic, me_start)
        them_offset = self._stream_timeline_start(loopback, them_start)
        me_samples, me_next = collect_chunk_samples(mic, me_start)
        them_samples, them_next = collect_chunk_samples(loopback, them_start)
        if me_samples.size:
            coordinator.feed(
                "me",
                me_samples,
                mic.sample_rate,
                timeline_start=me_offset,
            )
        if them_samples.size:
            coordinator.feed(
                "them",
                them_samples,
                loopback.sample_rate,
                timeline_start=them_offset,
            )
        return me_next, them_next

    def _run_live(self, stem: str) -> None:
        """Live worker body: drain → transcribe → emit until stopped."""
        from audio.capture import SessionState
        from transcribe.engine_pool import get_engine
        from transcribe.params import default_params

        engine_key = self.settings.engine
        params = default_params(self.settings.language, self._glossary_prompt())
        # Forward coarse pipeline phases to the drawer: a cold local engine
        # loads its model on the first chunk, so without this the LIVE panel
        # would sit on "Waiting for the first speech fragments…" for the
        # whole load.
        def stage(key: str) -> None:
            self._put("transcription_stage", key)

        # Worker-level phases for the LIVE drawer: 'streaming' while audio is
        # being collected between windows, 'processing' while a window's
        # inference is actually in flight. The frontend timestamps each
        # transition and shows a live elapsed counter, so a slow CPU that
        # takes longer than the cadence to transcribe a window does not look
        # like a hang.
        def live_phase(key: str) -> None:
            self._put("live_state", key)

        try:
            engine = get_engine(engine_key, self._current_model_value())
        except Exception:  # noqa: BLE001
            log.exception("live: engine warmup failed")
            self._live_failed = True
            self._put("warn", _msg("warn.liveEngineFailed"))
            # Fall back to the normal post-stop pipeline on stop.
            self._live_attempted = False
            self._live_running = False
            return

        session = self.session
        if session is None:
            self._live_running = False
            return

        cadence = max(1.0, min(600.0, float(self.settings.live_chunk_seconds)))
        if not math.isfinite(cadence):
            cadence = 30.0
        me_start = 0
        them_start = 0
        generation = self._live_gen
        deadline = time.monotonic() + cadence
        live_phase("streaming")

        try:
            while (
                self._live_running
                and self._live_gen == generation
                and self.session is not None
            ):
                session = self.session
                # While paused, no audio is captured — skip draining but stay
                # responsive to a stop request via the wake event.
                if session.state != SessionState.RECORDING:
                    if self._live_stop_event.wait(0.2):
                        break
                    continue
                remaining = deadline - time.monotonic()
                if remaining > 0 and not self._live_stop_event.wait(remaining):
                    continue
                if not self._live_running:
                    break
                try:
                    live_phase("processing")
                    me_start, them_start = self._live_drain_once(
                        session, engine, engine_key, params, stem,
                        me_start, them_start, stage=stage,
                        generation=generation,
                    )
                except Exception:  # noqa: BLE001
                    # Keep any completed draft chunks. Stop will still run the
                    # normal full-source pass even though live inference ended.
                    log.exception("live: chunk transcription failed")
                    if self._live_gen == generation:
                        # The failure belongs to this worker's recording; a
                        # timed-out worker unwinding after a newer Start must
                        # not fail or silence the new one.
                        self._live_failed = True
                        self._put(
                            "warn",
                            _msg("warn.liveError"),
                        )
                        self._live_running = False
                    return
                live_phase("streaming")
                deadline = time.monotonic() + cadence

            # Final drain to capture audio recorded after the last cadence tick.
            if self._live_gen == generation and self.session is not None:
                try:
                    live_phase("processing")
                    self._live_drain_once(
                        self.session, engine, engine_key, params, stem,
                        me_start, them_start, stage=stage,
                        generation=generation,
                    )
                except Exception:  # noqa: BLE001
                    log.exception("live: final drain failed")
                    self._live_failed = True
                else:
                    live_phase("streaming")
        finally:
            # The worker thread is exiting: drop our handles so a
            # later stop_recording cannot join a stale thread — but never
            # clear a newer worker's handles after a mid-flight restart.
            if self._live_gen == generation:
                self._live_thread = None
                self._live_stop_event = None
                self._live_running = False

    def _live_drain_once(
        self,
        session,
        engine,
        engine_key: str,
        params,
        stem: str,
        me_start: int,
        them_start: int,
        stage: Optional[Callable[[str], None]] = None,
        generation: Optional[int] = None,
    ) -> tuple[int, int]:
        """Transcribe one window and accumulate the resulting segments."""
        from audio.io import collect_chunk_samples
        from transcribe.glossary import build_context_snippet
        from transcribe.live import transcribe_live_chunk

        mic_stream = session.mic.stream
        lb_stream = session.loopback.stream

        # True timeline offset of the first undrained chunk per channel. The
        # two device clocks drift, so we take whichever channel actually has
        # new audio; within a window the inter-channel offset stays within the
        # documented drift budget (~50 ms/hour).
        with mic_stream.lock:
            me_chunks = mic_stream.chunks
            me_idx = min(me_start, len(me_chunks))
            me_offset = (
                me_chunks[me_idx].t_start
                if 0 <= me_idx < len(me_chunks) else 0.0
            )
        with lb_stream.lock:
            them_chunks = lb_stream.chunks
            them_idx = min(them_start, len(them_chunks))
            them_offset = (
                them_chunks[them_idx].t_start
                if 0 <= them_idx < len(them_chunks) else 0.0
            )
        # ``collect_chunk_samples`` is called below (outside these locks,
        # because it re-acquires the same non-reentrant lock). The offset
        # stays valid: captures only *append* to ``chunks``, and the
        # first chunk of the drained window is ``chunks[me_start]`` whose
        # ``t_start`` is never mutated, so the returned buffer's initial
        # timestamp always equals the offset computed here.

        me_samples, me_next = collect_chunk_samples(mic_stream, me_start)
        them_samples, them_next = collect_chunk_samples(lb_stream, them_start)

        if me_samples.size == 0 and them_samples.size == 0:
            return me_next, them_next

        with self._live_segments_lock:
            context_prompt = build_context_snippet(self._live_segments)
        segments = transcribe_live_chunk(
            me_samples=me_samples,
            them_samples=them_samples,
            me_offset=me_offset,
            them_offset=them_offset,
            me_sample_rate=mic_stream.sample_rate,
            them_sample_rate=lb_stream.sample_rate,
            engine_key=engine_key,
            params=params,
            engine=engine,
            context_prompt=context_prompt,
            stage=stage,
        )
        if segments:
            # Guard the shared buffer so the harvest (which may run
            # concurrently during a stop) reads a consistent snapshot.
            # A drain finishing under a superseded generation (its worker
            # timed out at Stop and a new recording started) must not leak
            # the old window into the new draft.
            superseded = (
                generation is not None
                and self._live_running
                and self._live_gen != generation
            )
            if not superseded:
                with self._live_segments_lock:
                    self._live_segments.extend(segments)
                    # Stop may short-grace-leave an in-flight window. Keep its
                    # segments for the draft, but never emit a late partial over
                    # the final transcript after capture has stopped. The
                    # payload carries only this window's new segments — the
                    # frontend appends — so a long call does not re-send the
                    # whole draft (O(n^2) bridge traffic) on every window.
                    if self._live_running:
                        self._put(
                            "partial",
                            (
                                stem,
                                [
                                    {"start": s.start, "speaker": s.speaker, "text": s.text}
                                    for s in segments
                                ],
                                "call",
                            ),
                        )
        return me_next, them_next

    def _stop_live_worker(self) -> None:
        """Signal the live worker to stop with a short grace period.

        The JS bridge that calls into ``stop_recording`` must not block on a
        cold model, local inference, or a slow cloud request. After the grace
        the daemon may finish in the background. ``engine_pool.engine_operation``
        serializes the whole live window against the post-stop full-source pass,
        and late partial events are suppressed once capture has stopped.

        The streaming worker runs its final drain and ``finalize()`` before it
        publishes the finished transcript, so it gets a longer grace than the
        chunked worker: cutting it off at 2 s loses the final sentences and
        degrades the quick transcript to fragment lines.
        """
        self._live_running = False
        event = self._live_stop_event
        if event is not None:
            event.set()
        thread = self._live_thread
        if thread is not None and thread.is_alive():
            streaming = getattr(
                getattr(self, "settings", None),
                "live_transcription_method",
                "chunked",
            ) == "streaming"
            thread.join(timeout=8.0 if streaming else 2.0)
            if thread.is_alive():
                self._live_failed = True
                if streaming:
                    try:
                        from live_runtime_client import get_live_runtime_client

                        get_live_runtime_client().close(force=True)
                    except Exception:  # noqa: BLE001
                        log.debug("live: forced runtime close failed", exc_info=True)
                log.warning("live: worker still busy; will finish in background")
                return
        self._live_thread = None
        self._live_stop_event = None

    # ---------------------------------------------------------- transcription
    def transcribe_last(self) -> dict:
        if getattr(self, "session", None) is not None:
            return {"ok": False, "error": _msg("error.stopRecordingFirst")}
        existing = {k: v for k, v in self._last_wavs.items() if Path(v).exists()}
        if not existing:
            return {"ok": False, "error": _msg("error.noDataToSave")}
        draft_segments = (
            list(self._last_segments)
            if getattr(self, "_last_transcript_is_draft", False)
            else None
        )
        # Decision 7 also governs the Retry path: a Room meeting under a
        # nemotron settings engine must re-run the Whisper pipeline (the
        # replay cannot split one mixed track), not silently succeed as a
        # mono "final" — worst case after a localModelNotDownloaded failure.
        resolved_mode = self._last_mode or self.settings.mode
        nemotron_room_retry = (
            self.settings.engine == "nemotron"
            and resolved_mode == "room"
        )
        started = self._start_transcription(
            existing, self._last_stem or Path(next(iter(existing.values()))).stem,
            mode_key=self._last_mode,
            draft_segments=draft_segments,
            reuse_cached_engine=draft_segments is not None,
            with_diarization=getattr(self, "_last_with_diarization", True),
            max_speakers=getattr(self, "_last_max_speakers", None),
            engine_override="local" if nemotron_room_retry else None,
            persistent_warning=(
                _msg("warn.nemotronRoomFallback") if nemotron_room_retry else None
            ),
        )
        if not started:
            return {
                "ok": False,
                "error": _msg("error.transcriptionStartFailed"),
            }
        if nemotron_room_retry:
            # Same placement as the stop-flow Room fallback: after the
            # start, so the banner outlives the warning-channel reset.
            self._put(
                "transcription_warning",
                _msg("warn.nemotronRoomFallback"),
            )
        return {"ok": True}

    def pick_audio_file(self) -> dict:
        """Open a native file picker and report whether diarization is available.

        Returns ``{ok, cancelled, path, name, diarization_available}``. When the
        user cancels, ``cancelled`` is ``True`` and ``path`` is empty. The
        ``diarization_available`` flag isolates the Room-speaker-split
        prerequisites (a downloaded pyannote model and a non-CPU runtime) so the
        frontend can show a "split speakers" toggle only when it can succeed; it
        deliberately does not gate on the Whisper model, which surfaces later as a
        normal transcription error.
        """
        if getattr(self, "session", None) is not None:
            return {"ok": False, "error": _msg("error.stopRecordingFirst")}
        if getattr(self, "_transcribing", False):
            return {"ok": False, "error": _msg("error.waitTranscription")}
        if getattr(self, "_saving_recording", False):
            return {"ok": False, "error": _msg("error.waitSavePrevious")}
        if getattr(self, "_batch_running", False):
            return {"ok": False, "error": _msg("error.batchRunning")}
        try:
            selected = webview.windows[0].create_file_dialog(
                webview.OPEN_DIALOG, "", False, "", _IMPORT_DIALOG_FILTER
            )
        except Exception as exc:  # noqa: BLE001
            log.warning("audio file picker failed: %s", exc)
            return {"ok": False, "error": _msg("error.unexpected", message=str(exc))}
        if not selected:
            return {"ok": True, "cancelled": True, "path": "", "name": ""}
        path_str = selected[0] if isinstance(selected, (list, tuple)) else selected
        path = Path(path_str)
        return {
            "ok": True,
            "cancelled": False,
            "path": str(path),
            "name": path.name,
            "diarization_available": self._import_diarization_available(),
        }

    def _import_diarization_available(self) -> bool:
        """Whether speaker splitting can run: pyannote + a non-CPU runtime.

        Deliberately does not gate on the Whisper model, which surfaces later
        as a normal transcription error, and deliberately does not consult the
        current mode: imported audio always runs through the Room pipeline.
        """
        return (
            not self._room_blocked_by_device()
            and model_manager.is_pyannote_downloaded(MODELS_CACHE)
            and not (
                runtime_manager.use_external_runtime()
                and not runtime_manager.validate_runtime()
            )
        )

    def pick_audio_files(self) -> dict:
        """Open a native multi-file picker for batch transcription.

        Returns ``{ok, cancelled, files, diarization_available}`` where
        ``files`` is a list of ``{path, name}``. Shares the guards and the
        diarization gate of ``pick_audio_file``; the single-file method stays
        for the one-file card flow.
        """
        if getattr(self, "session", None) is not None:
            return {"ok": False, "error": _msg("error.stopRecordingFirst")}
        if getattr(self, "_transcribing", False):
            return {"ok": False, "error": _msg("error.waitTranscription")}
        if getattr(self, "_saving_recording", False):
            return {"ok": False, "error": _msg("error.waitSavePrevious")}
        if getattr(self, "_batch_running", False):
            return {"ok": False, "error": _msg("error.batchRunning")}
        try:
            selected = webview.windows[0].create_file_dialog(
                webview.OPEN_DIALOG, "", True, "", _IMPORT_DIALOG_FILTER
            )
        except Exception as exc:  # noqa: BLE001
            log.warning("audio files picker failed: %s", exc)
            return {"ok": False, "error": _msg("error.unexpected", message=str(exc))}
        if not selected:
            return {"ok": True, "cancelled": True, "files": []}
        if isinstance(selected, str):
            selected = [selected]
        files = [
            {"path": str(Path(path_str)), "name": Path(path_str).name}
            for path_str in selected
        ]
        return {
            "ok": True,
            "cancelled": False,
            "files": files,
            "diarization_available": self._import_diarization_available(),
        }

    def transcribe_imported_file(
        self,
        path: str,
        with_diarization: bool,
        max_speakers: object = None,
    ) -> dict:
        """Transcribe a user-chosen audio file as a single-channel Room input.

        The source is copied into ``recordings/<stem>_me.<ext>`` so retry, save,
        and cleanup stay compatible with the normal recording flow. ``stem`` is
        ``import_<unix_ts>``. When ``with_diarization`` is ``False`` the Room
        pipeline runs without pyannote, producing a plain transcript with
        ``speaker=None`` segments (no ``me``/``them`` split) that works on any
        engine/device, including a Groq/Call setup without local models.
        """
        if getattr(self, "session", None) is not None:
            return {"ok": False, "error": _msg("error.stopRecordingFirst")}
        if getattr(self, "_transcribing", False):
            return {"ok": False, "error": _msg("error.waitTranscription")}
        if getattr(self, "_saving_recording", False):
            return {"ok": False, "error": _msg("error.waitSavePrevious")}
        if getattr(self, "_batch_running", False):
            return {"ok": False, "error": _msg("error.batchRunning")}
        if not path:
            return {"ok": False, "error": _msg("error.noDataToSave")}
        src = Path(path)
        if not src.exists() or not src.is_file():
            return {"ok": False, "error": _msg("error.importMissingFile")}
        if src.suffix.lower() not in _IMPORT_AUDIO_EXTS:
            return {"ok": False, "error": _msg("error.importUnsupportedFormat")}
        try:
            normalized_max_speakers = self._normalize_max_speakers(max_speakers)
        except ValueError:
            return {"ok": False, "error": _msg("error.invalidSpeakerLimit")}
        if self.settings.engine == "nemotron" and with_diarization:
            # The Nemotron replay never diarizes an imported file. Refuse
            # before any copy or workspace mutation (Task 6 review rule: a
            # Nemotron final is never routed into a diarizing pipeline), so
            # no orphaned import copy or clobbered retryable source remains.
            return {"ok": False, "error": _msg("error.nemotronNoDiarization")}
        if not with_diarization:
            normalized_max_speakers = None
        ext = src.suffix.lower()
        stem = f"import_{int(time.time())}"
        try:
            RECORDINGS_DIR.mkdir(parents=True, exist_ok=True)
            dest = RECORDINGS_DIR / f"{stem}_me{ext}"
            # Stream the copy so a multi-GB import never loads the whole file
            # into RAM (a full read_bytes/write_bytes can hang or OOM on a low
            # memory box or an oversized WAV).
            shutil.copyfile(src, dest)
        except OSError as exc:
            # Remove a partial destination so a same-second retry or a later
            # ``find_recording_audio`` scan never picks up a truncated file.
            try:
                if "dest" in locals() and Path(dest).exists():
                    Path(dest).unlink()
            except OSError:
                pass
            log.warning("audio import copy failed: %s", exc)
            return {"ok": False, "error": _msg("error.importCopyFailed", message=str(exc))}
        # Snapshot the prior retryable-source and meeting identity so a
        # synchronous ``_start_transcription`` refusal (e.g. a transcription
        # that started between the guard above and here) restores them instead
        # of leaving the import copy orphaned and the previous workspace lost.
        prev_wavs = dict(self._last_wavs)
        prev_stem = self._last_stem
        prev_mode = self._last_mode
        prev_diarization = getattr(self, "_last_with_diarization", True)
        prev_max_speakers = getattr(self, "_last_max_speakers", None)
        prev_speaker_names = dict(getattr(self, "_meeting_speaker_names", {}))
        # The idle Recorder owns the pending per-meeting context. Keep the name
        # and glossary the user entered for this import, while discarding any
        # stem-bound names from the previous completed transcript. A new import
        # also closes whatever saved meeting was open in the workspace.
        self._meeting_speaker_names = {}
        self._loaded_stem = None
        # No manual ``_gen``/``_content_gen`` bump here: ``_begin_transcription``
        # performs the atomic generation reset under ``_transcribe_state_lock``.
        # A redundant pre-bump would double-increment the worker's generation and
        # silently drop an in-flight live/retry transcription's final commit.
        self._last_wavs = {"me": str(dest)}
        self._last_stem = stem
        self._last_mode = "room"
        self._last_with_diarization = with_diarization
        self._last_max_speakers = normalized_max_speakers
        self._transcription_warning = ""
        self._put("has_wav", True)
        self._put("storage", _recordings_storage_state())
        self._put(
            "meeting_context",
            {
                "meeting_glossary": list(getattr(self, "_meeting_glossary", [])),
                "them_name": getattr(self, "_them_name", ""),
                "meeting_title": getattr(self, "_meeting_title", ""),
                "loaded": False,
                "mode": "room",
            },
        )
        if self.settings.engine == "nemotron":
            # Plain import on Nemotron: the Task 6 replay branch (keyed on
            # engine_key == "nemotron" before the mode dispatch) decodes the
            # copied file as one "me" stream and commits the final/offline
            # transcript. The Room fallback to the Local pipeline lives at
            # the Stop call sites only — it never applies to imports.
            started = self._start_transcription(
                {"me": str(dest)},
                stem,
                mode_key="room",
                engine_override="nemotron",
            )
        else:
            started = self._start_transcription(
                {"me": str(dest)},
                stem,
                mode_key="room",
                with_diarization=with_diarization,
                max_speakers=normalized_max_speakers,
            )
        if not started:
            self._last_wavs = prev_wavs
            self._last_stem = prev_stem
            self._last_mode = prev_mode
            self._last_with_diarization = prev_diarization
            self._last_max_speakers = prev_max_speakers
            self._meeting_speaker_names = prev_speaker_names
            self._put("has_wav", bool(prev_wavs))
            try:
                dest.unlink()
            except OSError:
                pass
            return {"ok": False, "error": _msg("error.transcriptionStartFailed")}
        return {"ok": True}

    # ---------------------------------------------------------- batch import
    def transcribe_imported_batch(
        self,
        paths: object,
        with_diarization: bool,
        max_speakers: object = None,
    ) -> dict:
        """Transcribe many user-chosen audio files as a background batch job.

        Every file goes through the same Room pipeline as
        ``transcribe_imported_file`` (engine readiness, glossary, pooled local
        engine, pyannote fallback), but the batch never touches the current
        workspace: each result is auto-saved directly into ``output/`` under a
        stem derived from the source filename (deduplicated against existing
        meetings) and appears in meeting history. A failing file is isolated
        and the batch continues. Progress is published as ``batch`` events
        drained by the same ``poll()`` loop.
        """
        if getattr(self, "session", None) is not None:
            return {"ok": False, "error": _msg("error.stopRecordingFirst")}
        if getattr(self, "_transcribing", False):
            return {"ok": False, "error": _msg("error.waitTranscription")}
        if getattr(self, "_saving_recording", False):
            return {"ok": False, "error": _msg("error.waitSavePrevious")}
        if getattr(self, "_batch_running", False):
            return {"ok": False, "error": _msg("error.batchRunning")}
        if not isinstance(paths, (list, tuple)) or not paths:
            return {"ok": False, "error": _msg("error.noDataToSave")}
        try:
            normalized_max_speakers = self._normalize_max_speakers(max_speakers)
        except ValueError:
            return {"ok": False, "error": _msg("error.invalidSpeakerLimit")}
        if not with_diarization:
            normalized_max_speakers = None
        jobs: list[dict] = []
        used_stems: set[str] = set()
        for raw in paths:
            src = Path(str(raw))
            if not src.exists() or not src.is_file():
                continue
            if src.suffix.lower() not in _IMPORT_AUDIO_EXTS:
                continue
            stem = self._next_batch_stem(src.stem, used_stems)
            used_stems.add(stem)
            jobs.append({
                "name": src.name,
                "source": str(src),
                "dest": str(RECORDINGS_DIR / f"{stem}_me{src.suffix.lower()}"),
                "stem": stem,
                "status": "pending",  # pending | running | done | failed | cancelled
                "error": None,
                "diarization_warning": None,
                "progress": None,
            })
        if not jobs:
            return {"ok": False, "error": _msg("error.importUnsupportedFormat")}
        if len(jobs) > MAX_BATCH_FILES:
            return {"ok": False, "error": _msg("error.batchTooLarge", count=MAX_BATCH_FILES)}
        # Preflight the whole batch like the single-file flow preflights its
        # one file: refuse before starting when the engine/model cannot run at
        # all, so the user gets one clear error instead of N per-file failures.
        if self.settings.engine == "nemotron":
            # Nemotron imports replay through the live runtime, never the
            # Room Whisper pipeline: no cloud probe is bound, and readiness
            # is the live streaming setup (the same check
            # ``_check_required_models_ready`` applies to non-Room Nemotron).
            # A with_diarization request is not part of this preflight — the
            # batch driver refuses it per file so the queue keeps draining.
            setup = self.get_live_streaming_setup(validate=True)
            model_error = (
                None if setup["ready"] else _msg("error.liveStreamingNotReady")
            )
        else:
            from transcribe.fallback import probe_cloud

            probe = probe_cloud(self.settings.engine)
            if not probe.ok:
                return {
                    "ok": False,
                    "error": _msg("error.unexpected", message=probe.reason),
                }
            model_error = self._check_required_models_ready(
                engine_key=self.settings.engine,
                mode_key="room",
                with_diarization=with_diarization,
            )
        if model_error is not None:
            return {"ok": False, "error": model_error}
        # Copy every source up front (streamed, like the single import) so a
        # mid-batch copy failure cannot orphan a half-built queue; the engine
        # decodes from the recordings/ copy, keeping retry/cleanup semantics
        # consistent with the normal recording flow.
        copied: list[Path] = []
        try:
            RECORDINGS_DIR.mkdir(parents=True, exist_ok=True)
            for job in jobs:
                dest = Path(job["dest"])
                shutil.copyfile(job["source"], dest)
                copied.append(dest)
        except OSError as exc:
            for dest in copied:
                try:
                    dest.unlink()
                except OSError:
                    pass
            log.warning("batch import copy failed: %s", exc)
            return {"ok": False, "error": _msg("error.importCopyFailed", message=str(exc))}
        with self._batch_lock:
            self._batch_jobs = jobs
            self._batch_current = None
            self._batch_state = "running"
            self._batch_running = True
            self._batch_cancel.clear()
        self._put("batch", self._batch_snapshot())
        threading.Thread(
            target=self._run_batch_jobs,
            kwargs={
                "with_diarization": with_diarization,
                "max_speakers": normalized_max_speakers,
            },
            name="import-batch",
            daemon=True,
        ).start()
        return {"ok": True}

    def cancel_batch(self) -> dict:
        """Request a stop for the running batch after the current file.

        Already-saved results stay in history; the remaining queue is marked
        ``cancelled``. Idempotent, so an extra call (or a late event) is safe.
        """
        self._batch_cancel.set()
        return {"ok": True}

    def _next_batch_stem(self, base_name: str, used: set[str]) -> str:
        """Pick a unique output stem for one batch file.

        Derives from the sanitized source filename and appends ``-2``, ``-3``…
        until it collides neither with an existing saved meeting (``output/*.json``
        is the history source of truth) nor with an earlier file in this batch.
        """
        sanitized = _sanitize_batch_stem(base_name)
        stem = sanitized
        suffix = 2
        while (OUTPUT_DIR / f"{stem}.json").exists() or stem in used:
            stem = f"{sanitized}-{suffix}"
            suffix += 1
        return stem

    def _batch_snapshot(self) -> dict:
        """Deep-copied batch state for a ``batch`` event or initial state."""
        lock = getattr(self, "_batch_lock", None)
        if lock is None:
            # A WebApi built without ``__init__`` (common in tests) has no
            # batch plumbing; report the idle default like ``_output_guard``
            # does with its missing lock.
            return {
                "state": getattr(self, "_batch_state", "idle"),
                "total": 0,
                "done": 0,
                "failed": 0,
                "cancelled": 0,
                "current": None,
                "current_name": "",
                "jobs": [],
            }
        with lock:
            state = self._batch_state
            current = self._batch_current
            jobs = copy.deepcopy(self._batch_jobs)
        current_name = ""
        if current is not None and 0 <= current < len(jobs):
            current_name = jobs[current].get("name", "")
        return {
            "state": state,
            "total": len(jobs),
            "done": sum(1 for job in jobs if job["status"] == "done"),
            "failed": sum(1 for job in jobs if job["status"] == "failed"),
            "cancelled": sum(1 for job in jobs if job["status"] == "cancelled"),
            "current": current,
            "current_name": current_name,
            "jobs": jobs,
        }

    def _run_batch_jobs(
        self,
        *,
        with_diarization: bool,
        max_speakers: Optional[int],
    ) -> None:
        """Drive one batch queue to completion (runs on the batch thread).

        Pure engine/output work with no workspace mutation: per-file failures
        are recorded on the job and never abort the queue. Kept as a plain
        method so tests can invoke it synchronously.
        """
        from output import write_both

        try:
            while True:
                if self._batch_cancel.is_set():
                    self._mark_remaining_cancelled()
                    break
                with self._batch_lock:
                    pending = next(
                        (
                            index
                            for index, job in enumerate(self._batch_jobs)
                            if job["status"] == "pending"
                        ),
                        None,
                    )
                if pending is None:
                    break
                with self._batch_lock:
                    self._batch_current = pending
                    self._batch_jobs[pending]["status"] = "running"
                    job = self._batch_jobs[pending]
                self._put("batch", self._batch_snapshot())
                try:
                    if self.settings.engine == "nemotron":
                        if with_diarization:
                            # The same refusal as the single-file import,
                            # isolated to this file: the replay never
                            # diarizes, but one bad request must not kill
                            # the queue.
                            raise _BatchFileError(
                                _msg("error.nemotronNoDiarization")
                            )
                        # Plain import on Nemotron: replay the copied file
                        # through the live runtime as one "me" stream. The
                        # status sink is a no-op — batch progress flows only
                        # through the per-file progress callback, and the
                        # fresh Event keeps the whole-file decode uncancellable
                        # (the batch stops between files, not mid-file).
                        segments = self._replay_offline(
                            {"me": job["dest"]},
                            self.settings.language,
                            lambda *args: None,
                            threading.Event(),
                            self._batch_progress_cb(pending),
                            self._current_model_for("nemotron"),
                        )
                        diarization_warning = None
                    else:
                        segments, diarization_warning = (
                            self._transcribe_imported_audio(
                                job["dest"],
                                with_diarization=with_diarization,
                                max_speakers=max_speakers,
                                progress_cb=self._batch_progress_cb(pending),
                            )
                        )
                except _BatchFileError as exc:
                    job["status"] = "failed"
                    job["error"] = exc.payload
                except Exception as exc:  # noqa: BLE001
                    log.exception("batch transcription failed for %s", job["name"])
                    job["status"] = "failed"
                    job["error"] = _msg(
                        "error.unexpected",
                        message=f"{type(exc).__name__}: {exc}",
                    )
                else:
                    if not segments:
                        job["status"] = "failed"
                        job["error"] = _msg("error.noDataToSave")
                    else:
                        try:
                            if with_diarization:
                                # Mirror the single-file worker's Room branch:
                                # raw pyannote SPEAKER_XX labels become stable
                                # numbered identities and the earliest voice
                                # maps to the internal "me" role, so a diarized
                                # batch result carries the same me/them split
                                # as a single imported file.
                                from diarize.assign import (
                                    assign_me_them,
                                    assign_speaker_ids,
                                )
                                assign_speaker_ids(segments)
                                assign_me_them(segments)
                            else:
                                # One unsplit stream gets a single identity.
                                from diarize.assign import assign_speaker_ids
                                assign_speaker_ids(segments)
                            self._apply_role_display_names(
                                segments, preserve_existing=True
                            )
                            with self._output_guard():
                                write_both(
                                    segments,
                                    stem=job["stem"],
                                    wav_paths={"me": Path(job["dest"])},
                                    delete_wav=self.settings.delete_wav_after,
                                )
                                if self.settings.engine == "native":
                                    from output import save_transcription_metadata

                                    save_transcription_metadata(
                                        job["stem"],
                                        "final",
                                        "offline",
                                        self._current_model_for("native"),
                                        self.settings.language,
                                        engine="native",
                                    )
                        except Exception as exc:  # noqa: BLE001
                            log.exception("batch save failed for %s", job["name"])
                            job["status"] = "failed"
                            job["error"] = _msg(
                                "error.unexpected",
                                message=f"{type(exc).__name__}: {exc}",
                            )
                        else:
                            job["status"] = "done"
                            if diarization_warning:
                                job["diarization_warning"] = diarization_warning
                            # Saved meetings are filesystem truth: each result
                            # lands in history immediately, like auto-save.
                            self._emit_meeting_history()
                            self._put("storage", _recordings_storage_state())
                with self._batch_lock:
                    self._batch_current = None
                self._put("batch", self._batch_snapshot())
            # Failed/cancelled files leave no orphaned recordings/ copies: the
            # batch queue has no per-file retry, so the copy is pure disk waste
            # (successful files keep theirs, per ``delete_wav_after``).
            for job in self._batch_jobs:
                if job["status"] in ("failed", "cancelled"):
                    try:
                        Path(job["dest"]).unlink(missing_ok=True)
                    except OSError as exc:
                        log.warning(
                            "batch cleanup failed for %s: %s", job["dest"], exc
                        )
            self._put("storage", _recordings_storage_state())
            with self._batch_lock:
                self._batch_state = "ready"
        except Exception as exc:  # noqa: BLE001
            log.exception("batch driver failed")
            with self._batch_lock:
                self._batch_state = "error"
                for job in self._batch_jobs:
                    if job["status"] == "running":
                        job["status"] = "failed"
                        job["error"] = _msg(
                            "error.unexpected",
                            message=f"{type(exc).__name__}: {exc}",
                        )
        finally:
            with self._batch_lock:
                self._batch_running = False
            self._put("batch", self._batch_snapshot())

    def _mark_remaining_cancelled(self) -> None:
        with self._batch_lock:
            for job in self._batch_jobs:
                if job["status"] == "pending":
                    job["status"] = "cancelled"

    def _batch_progress_cb(self, index: int) -> Callable[[int, int], None]:
        """Per-file transcription progress, published as a light event."""

        def progress(done: int, total: int) -> None:
            if not total:
                return
            self._put("batch_progress", (index, done, total))

        return progress

    def _transcribe_imported_audio(
        self,
        audio_path: str,
        *,
        with_diarization: bool,
        max_speakers: Optional[int],
        progress_cb: Optional[Callable[[int, int], None]] = None,
        stage_cb: Optional[Callable[[str], None]] = None,
    ) -> tuple[list, Optional[dict]]:
        """Transcribe one imported audio file as a Room input (batch path).

        Mirrors the room branch of the single-file ``_start_transcription``
        worker so the two flows cannot drift: credential activation, cloud
        probe, engine-readiness checks, glossary params, the pooled local
        engine, and the pyannote-failure fallback are identical. Returns
        ``(segments, diarization_warning)`` and raises ``_BatchFileError``
        (carrying a locale-agnostic payload) when the engine cannot be reached
        or a required model is missing, letting the batch driver isolate the
        failure to one file.
        """
        from credentials import activate_tokens
        from transcribe.fallback import probe_cloud
        from transcribe.params import default_params
        from transcribe import pipeline

        engine_key = self.settings.engine
        language = self.settings.language
        engine_model = self._current_model_value()
        try:
            activate_tokens(self._groq_key, self._hf_key, self._openrouter_key)
        except Exception as exc:  # noqa: BLE001
            log.exception("credential activation failed")
            raise _BatchFileError(_msg("error.keysFailed", message=str(exc))) from exc
        probe = probe_cloud(engine_key)
        if not probe.ok:
            raise _BatchFileError(_msg("error.unexpected", message=probe.reason))
        model_error = self._check_required_models_ready(
            engine_key=engine_key,
            mode_key="room",
            with_diarization=with_diarization,
        )
        if model_error is not None:
            raise _BatchFileError(model_error)
        params = default_params(language, self._glossary_prompt())
        cached_engine = None
        if engine_key == "local":
            from transcribe.engine_pool import get_engine

            cached_engine = get_engine(engine_key, engine_model)
        diarization_warning = None
        try:
            segments = pipeline.transcribe_room(
                audio_path,
                engine_key,
                params=params,
                progress=progress_cb,
                stage=stage_cb,
                engine_model=engine_model,
                engine=cached_engine,
                with_diarization=with_diarization,
                max_speakers=max_speakers,
            )
        except pipeline.DiarizationFailure as exc:
            segments = list(exc.segments)
            diarization_warning = _msg("warn.diarizationFailed", message=str(exc))
        return segments, diarization_warning

    def _begin_transcription(
        self,
        preserve_transcript: bool = False,
        *,
        cancel_event: threading.Event | None = None,
        cancel_snapshot: dict | None = None,
    ) -> bool:
        with self._transcribe_state_lock:
            # Transcription only conflicts with another transcription. A running
            # analysis/Q&A continues in the background: it snapshots its own
            # segments and persists its result for the meeting it belongs to, so
            # a fresh transcription never has to wait for an HTTP request.
            # A batch transcription is also exclusive: it drives the same
            # engine pool, so recording/live/retry must not interleave with it.
            if getattr(self, "_transcribing", False) or getattr(
                self, "_batch_running", False
            ):
                return False
            self._transcribing = True
            self._transcription_state = "running"
            self._transcription_cancel = cancel_event
            self._transcription_cancel_snapshot = cancel_snapshot
            self._transcription_warning = ""
            self._has_transcript = preserve_transcript
            # A fresh transcription replaces the workspace: the one-level
            # template-apply undo must not restore into newer content.
            self._template_apply_undo = None
            self._content_gen += 1
            self._analysis_state = "idle"
            self._analysis_error = ""
            self._last_analysis = None
            self._question_state = "idle"
            self._question_error = ""
            self._question_history = []
            with self._gen_lock:
                self._gen += 1
        self._put("transcription_state", "running")
        self._put("has_transcript", preserve_transcript)
        self._put("analysis_state", "idle")
        self._put("analysis_error", "")
        self._put("analysis_done", None)
        self._put("question_reset", None)
        self._put("question_state", "idle")
        self._put("question_error", "")
        return True

    def _transcription_snapshot(self) -> dict:
        """Capture the workspace so an explicit stop can restore it safely."""
        with self._transcribe_state_lock:
            return {
                "segments": copy.deepcopy(getattr(self, "_last_segments", []) or []),
                "raw_segments": copy.deepcopy(
                    getattr(self, "_last_segments_raw", []) or []
                ),
                "transcript_is_draft": bool(
                    getattr(self, "_last_transcript_is_draft", False)
                ),
                "transcript_quality": getattr(
                    self, "_last_transcript_quality", ""
                ),
                "transcription_engine": getattr(
                    self, "_last_transcription_engine", ""
                ),
                "transcription_method": getattr(
                    self, "_last_transcription_method", ""
                ),
                "transcription_model_id": getattr(
                    self, "_last_transcription_model_id", ""
                ),
                "transcription_language": getattr(
                    self, "_last_transcription_language", ""
                ),
                "remote_speakers_combined": bool(
                    getattr(self, "_last_remote_speakers_combined", False)
                ),
                "last_meeting_glossary": copy.deepcopy(
                    getattr(self, "_last_meeting_glossary", [])
                ),
                "wavs": copy.deepcopy(getattr(self, "_last_wavs", {}) or {}),
                "stem": getattr(self, "_last_stem", ""),
                "mode": getattr(self, "_last_mode", "call"),
                "with_diarization": bool(
                    getattr(self, "_last_with_diarization", True)
                ),
                "max_speakers": getattr(self, "_last_max_speakers", None),
                "loaded_stem": getattr(self, "_loaded_stem", None),
                "speaker_names": copy.deepcopy(
                    getattr(self, "_meeting_speaker_names", {})
                ),
                "meeting_glossary": copy.deepcopy(
                    getattr(self, "_meeting_glossary", [])
                ),
                "meeting_template": copy.deepcopy(
                    getattr(self, "_meeting_template", None)
                ),
                "template_apply_undo": copy.deepcopy(
                    getattr(self, "_template_apply_undo", None)
                ),
                "them_name": getattr(self, "_them_name", ""),
                "meeting_title": getattr(self, "_meeting_title", ""),
                "warning": copy.deepcopy(
                    getattr(self, "_transcription_warning", "")
                ),
                "has_transcript": bool(getattr(self, "_has_transcript", False)),
                "analysis": copy.deepcopy(getattr(self, "_last_analysis", None)),
                "analysis_state": getattr(self, "_analysis_state", "idle"),
                "analysis_error": copy.deepcopy(
                    getattr(self, "_analysis_error", "")
                ),
                "question_history": copy.deepcopy(
                    getattr(self, "_question_history", [])
                ),
                "question_state": getattr(self, "_question_state", "idle"),
                "question_error": copy.deepcopy(
                    getattr(self, "_question_error", "")
                ),
                "content_dirty": bool(
                    getattr(self, "_transcript_content_dirty", False)
                ),
            }

    def _restore_transcription_snapshot(self, snapshot: dict) -> None:
        """Restore the pre-transcription workspace and publish it to the UI."""
        segments = copy.deepcopy(snapshot.get("segments", []))
        with self._transcribe_state_lock:
            self._last_segments = segments
            self._last_segments_raw = copy.deepcopy(snapshot.get("raw_segments", []))
            self._last_transcript_is_draft = bool(
                snapshot.get("transcript_is_draft", False)
            )
            self._last_transcript_quality = snapshot.get(
                "transcript_quality", ""
            )
            self._last_transcription_engine = snapshot.get(
                "transcription_engine", ""
            )
            self._last_transcription_method = snapshot.get(
                "transcription_method", ""
            )
            self._last_transcription_model_id = snapshot.get(
                "transcription_model_id", ""
            )
            self._last_transcription_language = snapshot.get(
                "transcription_language", ""
            )
            self._last_remote_speakers_combined = bool(
                snapshot.get("remote_speakers_combined", False)
            )
            self._last_meeting_glossary = copy.deepcopy(
                snapshot.get("last_meeting_glossary", [])
            )
            self._last_wavs = copy.deepcopy(snapshot.get("wavs", {}))
            self._last_stem = snapshot.get("stem", "")
            self._last_mode = snapshot.get("mode", "call")
            self._last_with_diarization = bool(
                snapshot.get("with_diarization", True)
            )
            self._last_max_speakers = snapshot.get("max_speakers")
            self._loaded_stem = snapshot.get("loaded_stem")
            self._meeting_speaker_names = copy.deepcopy(
                snapshot.get("speaker_names", {})
            )
            self._meeting_glossary = copy.deepcopy(
                snapshot.get("meeting_glossary", [])
            )
            self._meeting_template = copy.deepcopy(
                snapshot.get("meeting_template")
            )
            self._template_apply_undo = copy.deepcopy(
                snapshot.get("template_apply_undo")
            )
            self._them_name = snapshot.get("them_name", "")
            self._meeting_title = snapshot.get("meeting_title", "")
            self._transcription_warning = copy.deepcopy(snapshot.get("warning", ""))
            self._has_transcript = bool(snapshot.get("has_transcript", bool(segments)))
            self._transcript_content_dirty = bool(snapshot.get("content_dirty", False))
            self._last_analysis = copy.deepcopy(snapshot.get("analysis"))
            self._analysis_state = snapshot.get("analysis_state", "idle")
            self._analysis_error = copy.deepcopy(snapshot.get("analysis_error", ""))
            self._question_history = copy.deepcopy(snapshot.get("question_history", []))
            self._question_state = snapshot.get("question_state", "idle")
            self._question_error = copy.deepcopy(snapshot.get("question_error", ""))

        self._put(
            "done",
            (
                self._last_stem,
                self._segment_payload(segments),
                self._last_mode,
                {
                    "draft": self._last_transcript_is_draft,
                    "finalizing": False,
                    "duration": self._segments_duration(segments),
                    "quality": self._last_transcript_quality or "improved",
                    "remote_speakers_combined": (
                        self._last_remote_speakers_combined
                    ),
                },
            ),
        )
        self._put("has_transcript", self._has_transcript)
        self._put("has_wav", bool(self._last_wavs))
        self._put(
            "transcript_quality", self._last_transcript_quality or "improved"
        )
        self._put("transcription_warning", self._transcription_warning)
        self._put("analysis_done", self._last_analysis)
        self._put("analysis_state", self._analysis_state)
        self._put("analysis_error", self._analysis_error)
        self._put("question_restore", self._question_history)
        self._put("question_state", self._question_state)
        self._put("question_error", self._question_error)
        self._put(
            "meeting_context",
            {
                "meeting_glossary": list(self._meeting_glossary),
                "them_name": self._them_name,
                "meeting_title": self._meeting_title,
                "loaded": self._loaded_stem is not None,
                "mode": self._last_mode,
            },
        )

    def _transcription_generation_current(self, generation: int | None) -> bool:
        if generation is None:
            return True
        with self._gen_lock:
            return generation == self._gen

    def _finish_transcription(
        self,
        state: str,
        has_transcript: bool,
        emit=None,
        *,
        generation: int | None = None,
        draft_segments=None,
        stem: str | None = None,
        wavs: dict[str, str] | None = None,
    ) -> None:
        send = emit or self._put
        with self._transcribe_state_lock:
            if not self._transcription_generation_current(generation):
                return
            if draft_segments is None:
                draft_segments = (
                    list(getattr(self, "_last_segments", []) or [])
                    if getattr(self, "_last_transcript_is_draft", False)
                    else []
                )
            save_draft = state == "error" and bool(draft_segments)
            if save_draft:
                # Keep the transcription lock until the recovery file exists.
                # Otherwise a new recording could start between clearing
                # ``_transcribing`` and this write and invalidate the draft
                # generation before it reaches disk.
                self._auto_save_draft(
                    send,
                    segments=draft_segments,
                    stem=stem,
                    wavs=wavs,
                    generation=generation,
                )
            self._transcribing = False
            self._transcription_state = state
            self._has_transcript = has_transcript
            self._transcription_cancel = None
            self._transcription_cancel_snapshot = None
        self._update_tray_tooltip(f"Me/Them Recorder {APP_VERSION}")
        send("transcription_state", state)
        send("has_transcript", has_transcript)

    def _replay_offline(
        self, wavs, language, put, cancel_event, progress, model_id
    ):
        """Decode the saved channels into the Nemotron offline final.

        Replaces the Whisper/Groq pipeline for the ``nemotron`` engine: the
        same live streaming model that drew the Quick draft replays over the
        full source files, so the final pass reuses one proven
        segmentation/timestamping implementation instead of a second engine.
        """
        from transcribe.offline import OfflineDecodeCancelled, decode_recording

        # Match the pipeline's entry contract: a call/online recording must
        # carry both channels. Dropping an empty path silently would commit
        # a "final" transcript missing half the meeting.
        missing = [
            key for key in ("me", "them") if key in wavs and not wavs[key]
        ]
        if missing:
            raise RuntimeError("missing channel for offline decode")
        paths = {key: Path(value) for key, value in wavs.items() if value}
        put("status", _msg("status.nemotronFinalizing"))
        try:
            return decode_recording(
                paths,
                model_id,
                language,
                progress=lambda fraction: progress(
                    int(fraction * 1000), 1000
                ),
                cancel=cancel_event,
            )
        except OfflineDecodeCancelled:
            raise _TranscriptionCancelled()
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(str(exc)) from exc

    def _start_transcription(
        self,
        wavs,
        stem,
        mode_key=None,
        draft_segments=None,
        reuse_cached_engine: bool = False,
        with_diarization: bool = True,
        max_speakers: Optional[int] = None,
        invalidate_saved_analysis: bool = False,
        preserved_quality: str | None = None,
        glossary_prompt_override: str | None = None,
        glossary_entries: list | None = None,
        engine_override: Optional[str] = None,
        model_override: Optional[str] = None,
        result_quality: Optional[str] = None,
        persistent_warning: str | dict | None = None,
    ) -> bool:
        if result_quality is not None and result_quality != "improved":
            raise ValueError(f"unsupported result_quality: {result_quality!r}")
        if getattr(self, "_batch_running", False):
            self._put("error", _msg("error.batchRunning"))
            return False
        from credentials import activate_tokens
        # The stop flow and the improve entry points can pin the engine of a
        # pass (the Nemotron final replays through the live runtime; Room
        # falls back to the Local pipeline because it has no channel split).
        # ``persistent_warning`` rides along into the worker commit so a
        # pass-level banner (the Room fallback notice) persists in
        # ``_transcription_warning`` exactly like a diarization warning,
        # instead of living only in the event stream.
        engine_key = engine_override or self.settings.engine
        language = self.settings.language
        engine_model = model_override or self._current_model_for(engine_key)
        mode_key = mode_key or self.settings.mode
        if mode_key in ("call", "online"):
            if "me" not in wavs or "them" not in wavs:
                self._put("error", _msg("error.noChannelsCall"))
                return False
            args = (wavs["me"], wavs["them"], engine_key)
        else:
            mono = wavs.get("me") or next(iter(wavs.values()))
            args = (mono, engine_key)

        has_draft = bool(draft_segments)
        preserved_quality = (
            preserved_quality
            if preserved_quality in {"quick", "improved", "final"}
            else ("draft" if has_draft else "")
        )
        recovery_is_draft = preserved_quality == "draft"
        draft_snapshot = list(draft_segments or [])
        # Whisper's auto language detection samples only the first ~30 s and
        # can pick the wrong language on code-mixed speech: a Russian lecture
        # with English technical terms gets detected as "en" at ~0.4
        # confidence and is then forced through the English tokenizer,
        # garbling the transcript and adding repetition hallucinations, while
        # the live draft (already transcribed from the same audio) is clean.
        # When the draft carries Russian-specific evidence, hand the improve
        # pass a concrete language instead of trusting that guess. Other
        # Cyrillic and Latin/mixed drafts keep auto.
        if language == "auto" and mode_key in ("call", "online"):
            draft_hint = _draft_language_hint(draft_snapshot)
            if draft_hint:
                language = draft_hint
                log.info(
                    "transcription: language auto -> %s (draft is %s-dominant)",
                    draft_hint, "cyrillic",
                )
        # A Quick transcript is a complete meeting boundary, so its pending
        # Recorder fields have already been cleared. Capture the frozen Call
        # speaker name from the visible transcript before replacing it; this
        # also preserves names when re-transcribing a saved Call meeting.
        role_them_name = (
            self._call_them_name(draft_snapshot)
            or self._call_them_name(
                list(getattr(self, "_last_segments", []) or [])
            )
            or str(getattr(self, "_them_name", "") or "")
        )
        wav_snapshot = dict(wavs)
        cancel_event = threading.Event()
        cancel_snapshot = self._transcription_snapshot()
        if has_draft and cancel_snapshot.get("stem") != stem:
            # A fresh recording whose live pass failed: the snapshot still
            # holds the *previous* meeting. Cancelling this recovery pass
            # must keep the new recording's live text and retry handles —
            # the same state the worker's own failure path would leave —
            # instead of resurrecting the old meeting (and its wavs/stem,
            # which would silently orphan this recording's source files).
            cancel_snapshot.update({
                "segments": copy.deepcopy(draft_snapshot),
                "raw_segments": [],
                "transcript_is_draft": True,
                "transcript_quality": "draft",
                "transcription_method": "",
                "transcription_model_id": "",
                "transcription_language": language,
                "wavs": copy.deepcopy(wav_snapshot),
                "stem": stem,
                "mode": mode_key,
                "with_diarization": with_diarization,
                "max_speakers": max_speakers,
                "loaded_stem": None,
                "speaker_names": {},
                "has_transcript": bool(draft_snapshot),
                "analysis": None,
                "analysis_state": "idle",
                "analysis_error": "",
                # Match the failure path: the live drawer's thread is the
                # workspace thread for this recording, not the previous
                # meeting's Q&A.
                "question_history": copy.deepcopy(
                    getattr(self, "_live_question_history", []) or []
                ),
                "question_state": "idle",
                "question_error": "",
                "content_dirty": False,
            })
        if not self._begin_transcription(
            preserve_transcript=has_draft,
            cancel_event=cancel_event,
            cancel_snapshot=cancel_snapshot,
        ):
            self._put("error", _msg("error.transcriptionRunning"))
            return False
        # Any fresh transcription replaces the workspace, so it also closes the
        # loaded-meeting edit mode (covers ``transcribe_last`` retries, where
        # ``start_recording``/import did not run to clear ``_loaded_stem``).
        self._loaded_stem = None
        # Questions asked during the recording (live drawer) become the
        # workspace thread: the auto-save below writes them into .qa.json.
        self._adopt_live_questions()
        with self._gen_lock:
            with self._events.mutex:
                # Drop stale streaming events (partial/progress/done) from a previous
                # transcription, but keep recording/control-state events
                # that stop_recording just pushed — otherwise the UI stays stuck "recording".
                kept = [
                    event
                    for event in self._events.queue
                    if event[0] in _TRANSCRIPTION_CONTROL_EVENTS
                ]
                self._events.queue.clear()
                self._events.queue.extend(kept)
            self._last_segments = list(draft_segments or [])
            self._last_segments_raw = []
            self._last_transcript_is_draft = recovery_is_draft
            if has_draft and preserved_quality != "draft":
                self._last_transcript_quality = preserved_quality
            self._last_stem = stem
            self._last_mode = mode_key
            self._last_max_speakers = (
                max_speakers if mode_key in ("room", "online") else None
            )
            gen = self._gen

        def put(kind, payload):
            with self._gen_lock:
                if gen != self._gen:
                    return
                self._events.put((kind, payload))

        if has_draft:
            done_meta = {
                "draft": recovery_is_draft,
                "finalizing": True,
            }
            if preserved_quality in {"quick", "improved", "final"}:
                done_meta["quality"] = preserved_quality
            put("done", (
                stem,
                [
                    {"start": s.start, "speaker": s.speaker, "text": s.text}
                    for s in self._last_segments
                ],
                mode_key,
                done_meta,
            ))

        if engine_key != "nemotron":
            # The offline replay binds no cloud credentials (no Groq/OpenRouter
            # call is ever made), so activation is a pipeline-only concern.
            try:
                activate_tokens(self._groq_key, self._hf_key, self._openrouter_key)
            except Exception as exc:  # noqa: BLE001
                log.exception("credential activation failed")
                put("error", _msg("error.keysFailed", message=str(exc)))
                put("status", _msg("status.transcriptionError"))
                self._finish_transcription(
                    "error", has_draft, put,
                    generation=gen,
                    draft_segments=(draft_snapshot if recovery_is_draft else []),
                    stem=stem,
                    wavs=wav_snapshot,
                )
                return False

        put(
            "status",
            _msg(
                "status.finalizingTranscript"
                if has_draft else "status.transcriptionStarted"
            ),
        )
        put("transcription_warning", "")

        def worker():
            try:
                diarization_warning = None

                if engine_key == "native":
                    from transcribe.native_engine import language_hint_for

                    requested = None if language == "auto" else language
                    _hint, fell_back = language_hint_for(
                        engine_model or self.settings.native_model, requested
                    )
                    if fell_back:
                        put("warn", _msg("warn.nativeLanguageFallback"))

                def progress(done, total):
                    if cancel_event.is_set():
                        raise _TranscriptionCancelled()
                    if total:
                        put("progress", (done, total))

                if engine_key == "nemotron":
                    # The Nemotron final is a replay of the saved channels
                    # through the live runtime: no cloud probe, no
                    # credential-bound Whisper pipeline, no cached engine.
                    segments = self._replay_offline(
                        wav_snapshot,
                        language,
                        put,
                        cancel_event,
                        progress,
                        engine_model,
                    )
                else:
                    from transcribe.fallback import probe_cloud
                    probe = probe_cloud(engine_key)
                    if not probe.ok:
                        put(
                            "error",
                            _msg("error.unexpected", message=probe.reason),
                        )
                        put("status", _msg("status.transcriptionError"))
                        self._finish_transcription(
                            "error", has_draft, put,
                            generation=gen,
                            draft_segments=(draft_snapshot if recovery_is_draft else []),
                            stem=stem,
                            wavs=wav_snapshot,
                        )
                        return
                    model_error = self._check_required_models_ready(
                        engine_key=engine_key,
                        mode_key=mode_key,
                        with_diarization=with_diarization,
                        engine_model=engine_model,
                    )
                    if model_error is not None:
                        put("error", model_error)
                        put("status", _msg("status.transcriptionError"))
                        self._finish_transcription(
                            "error", has_draft, put,
                            generation=gen,
                            draft_segments=(draft_snapshot if recovery_is_draft else []),
                            stem=stem,
                            wavs=wav_snapshot,
                        )
                        return
                    from transcribe.params import default_params
                    from transcribe import pipeline
                    params = default_params(
                        language,
                        self._glossary_prompt()
                        if glossary_prompt_override is None
                        else glossary_prompt_override,
                    )
                    if engine_key == "local":
                        put("status", _msg("status.transcribing"))

                    # The pipeline reports coarse stages (transcribing vs.
                    # speaker separation) that granular (done, total) progress
                    # cannot express — pyannote/runtime diarization emits no
                    # progress of its own, so the UI needs the stage to stay
                    # truthful.
                    def stage(key: str) -> None:
                        if cancel_event.is_set():
                            raise _TranscriptionCancelled()
                        put("transcription_stage", key)

                    if mode_key == "call":
                        cached_engine = None
                        if reuse_cached_engine or engine_key == "local":
                            from transcribe.engine_pool import get_engine
                            cached_engine = get_engine(engine_key, engine_model)
                        segments = pipeline.transcribe_call(
                            *args,
                            params=params,
                            progress=progress,
                            stage=stage,
                            engine_model=engine_model,
                            engine=cached_engine,
                        )
                    elif mode_key == "online":
                        cached_engine = None
                        if reuse_cached_engine or engine_key == "local":
                            from transcribe.engine_pool import get_engine
                            cached_engine = get_engine(engine_key, engine_model)
                        try:
                            segments = pipeline.transcribe_online(
                                *args,
                                params=params,
                                progress=progress,
                                stage=stage,
                                engine_model=engine_model,
                                engine=cached_engine,
                                max_speakers=max_speakers,
                            )
                        except pipeline.DiarizationFailure as exc:
                            segments = list(exc.segments)
                            diarization_warning = _msg(
                                "warn.diarizationFailed",
                                message=str(exc),
                            )
                    else:
                        cached_engine = None
                        if engine_key == "local":
                            from transcribe.engine_pool import get_engine
                            cached_engine = get_engine(engine_key, engine_model)
                        try:
                            segments = pipeline.transcribe_room(
                                *args,
                                params=params,
                                progress=progress,
                                stage=stage,
                                engine_model=engine_model,
                                engine=cached_engine,
                                with_diarization=with_diarization,
                                max_speakers=max_speakers,
                            )
                        except pipeline.DiarizationFailure as exc:
                            segments = list(exc.segments)
                            diarization_warning = _msg(
                                "warn.diarizationFailed",
                                message=str(exc),
                            )
                    if (
                        with_diarization
                        and mode_key in ("room", "online")
                        and segments
                        and not any(
                            segment.speaker
                            and (
                                segment.speaker not in {"unknown", "me", "them"}
                                if mode_key == "online"
                                else segment.speaker != "unknown"
                            )
                            for segment in segments
                        )
                        and diarization_warning is None
                    ):
                        diarization_warning = _msg("warn.diarizationNoSpeakers")
                if mode_key in ("room", "online"):
                    from diarize.assign import assign_speaker_ids

                    assign_speaker_ids(segments)
                # Committed inside the state lock below, before any ``done``
                # event, so the payload and the auto-save read the same
                # provenance. The Nemotron replay and the native offline
                # engine are the offline final on the post-Stop path; an
                # improve replay pins "improved" instead.
                quality = (
                    result_quality
                    or ("final" if engine_key in ("nemotron", "native") else "improved")
                )
                quality_method = (
                    "offline" if engine_key in ("nemotron", "native") else "final"
                )
                # The offline replay never diarizes: for Nemotron the online
                # loopback is inherently one combined remote voice, so the
                # pipeline's ``not with_diarization`` factor is implicitly
                # false and does not apply.
                remote_speakers_combined = bool(
                    mode_key == "online"
                    and (engine_key == "nemotron" or not with_diarization)
                )
                with self._transcribe_state_lock:
                    if not self._transcription_generation_current(gen):
                        return
                    if mode_key in ("room", "online"):
                        self._last_segments_raw = copy.deepcopy(segments)
                    else:
                        self._last_segments_raw = []
                    self._last_mode = mode_key
                    self._last_with_diarization = with_diarization
                    self._last_segments = segments
                    self._last_stem = stem
                    self._last_transcript_is_draft = False
                    self._last_transcript_quality = quality
                    self._last_transcription_engine = engine_key
                    self._last_transcription_method = quality_method
                    self._last_transcription_model_id = engine_model
                    self._last_transcription_language = language
                    self._last_remote_speakers_combined = remote_speakers_combined
                    if invalidate_saved_analysis:
                        self._transcript_content_dirty = True
                    # A diarization warning describes the pass itself, so it
                    # wins over the pass-level fallback banner.
                    self._transcription_warning = (
                        diarization_warning or persistent_warning or ""
                    )
                if mode_key == "room" and with_diarization:
                    from diarize.assign import assign_me_them
                    assign_me_them(segments)
                if mode_key == "online":
                    # Keep the compatible role key for styling/output while
                    # retaining the stable numbered identity for each remote
                    # voice. The mic segments already carry the "me" role.
                    for segment in segments:
                        if segment.speaker_id:
                            segment.speaker = "them"
                if mode_key in ("room", "online"):
                    speaker_names = dict(
                        getattr(self, "_meeting_speaker_names", {}).get(stem, {})
                    )
                    self._apply_speaker_name_map(segments, speaker_names)
                    if mode_key == "online":
                        self._apply_role_display_names(
                            segments, them_name=role_them_name
                        )
                else:
                    self._apply_role_display_names(
                        segments, them_name=role_them_name
                    )
                # F2 auto-apply: rewrite variants to canonical spellings
                # BEFORE the state commit and the auto-save below, so the
                # workspace, the done payload, and the saved files all carry
                # the applied text. Without an explicit list the entries are
                # exactly the combined list this pass's prompt used
                # (settings.glossary + the pending meeting glossary — the
                # same sources as ``_glossary_prompt``).
                if glossary_entries is None:
                    combined_entries = list(
                        getattr(self.settings, "glossary", []) or []
                    ) + list(getattr(self, "_meeting_glossary", []) or [])
                else:
                    combined_entries = list(glossary_entries)
                raw_for_apply = list(
                    getattr(self, "_last_segments_raw", []) or []
                )
                pre_apply_segments = copy.deepcopy(segments)
                pre_apply_raw = copy.deepcopy(raw_for_apply)
                auto_applied = self._auto_apply_glossary_result(
                    segments, raw_for_apply, combined_entries
                )
                if auto_applied:
                    segments = auto_applied["segments"]
                    raw_for_apply = auto_applied["raw_segments"]
                with self._transcribe_state_lock:
                    if not self._transcription_generation_current(gen):
                        return
                    if auto_applied:
                        self._last_segments = segments
                        self._last_segments_raw = raw_for_apply
                    self._meeting_speaker_names = {
                        stem: self._speaker_name_map(segments)
                    }
                    # The names are now frozen on this transcript. Clear the
                    # pending Recorder context so a hotkey-started next meeting
                    # cannot inherit the previous participant or glossary.
                    self._them_name = ""
                    self._meeting_glossary = []
                    self._meeting_template = None
                    self._last_meeting_glossary = []
                duration = self._segments_duration(segments)
                put("done", (
                    stem,
                    self._segment_payload(segments),
                    mode_key,
                    {
                        "draft": False,
                        "finalizing": False,
                        "duration": duration,
                        "quality": quality,
                        "remote_speakers_combined": remote_speakers_combined,
                    },
                ))
                put("transcript_quality", quality)
                if diarization_warning:
                    put("transcription_warning", diarization_warning)
                    put("warn", diarization_warning)
                # A persisted draft must be replaced by the final transcript
                # even when the user disabled ordinary automatic saves; leaving
                # the old draft on disk would make the next app launch reopen
                # stale content.
                title_saved = False
                if segments and (self.settings.auto_save_transcript or has_draft):
                    title_saved = bool(
                        self._auto_save_transcript(
                            put,
                            segments=segments,
                            stem=stem,
                            wavs=wav_snapshot,
                            generation=gen,
                            quality=quality,
                        )
                    )
                if auto_applied:
                    # When no save persisted the applied text, the workspace
                    # is the only copy — mark it dirty so the next save
                    # rewrites the files and drops stale analysis sidecars
                    # (undo relies on the same flag in reverse).
                    if not title_saved:
                        with self._transcribe_state_lock:
                            self._transcript_content_dirty = True
                    self._commit_auto_apply_undo(
                        pre_apply_segments,
                        pre_apply_raw,
                        saved_after_apply=bool(title_saved),
                    )
                    put(
                        "glossary_auto_applied",
                        {
                            "applied": auto_applied["applied"],
                            "stats": auto_applied["stats"],
                            "stem": stem,
                        },
                    )
                # The pending title is consumed only when a save actually
                # persisted it. With auto-save disabled it stays pending so a
                # later manual Save (``save_outputs``) still writes it; the
                # ``meeting_context`` payload mirrors whatever remains so the
                # frontend keeps the field in sync.
                with self._transcribe_state_lock:
                    if title_saved:
                        self._meeting_title = ""
                put(
                    "meeting_context",
                    {
                        "meeting_glossary": [],
                        "them_name": "",
                        "meeting_title": getattr(self, "_meeting_title", ""),
                        "loaded": False,
                        "mode": getattr(self, "_last_mode", "call"),
                    },
                )
                self._finish_transcription(
                    "ready", bool(segments), put,
                    generation=gen,
                    stem=stem,
                    wavs=wav_snapshot,
                )
            except _TranscriptionCancelled:
                return
            except Exception as exc:  # noqa: BLE001
                log.exception("transcription failed")
                put("error", _msg("error.unexpected", message=f"{type(exc).__name__}: {exc}"))
                put("status", _msg("status.transcriptionError"))
                keep_draft = bool(has_draft and draft_snapshot)
                self._finish_transcription(
                    "error", keep_draft, put,
                    generation=gen,
                    draft_segments=(draft_snapshot if recovery_is_draft else []),
                    stem=stem,
                    wavs=wav_snapshot,
                )

        threading.Thread(target=worker, name="transcribe", daemon=True).start()
        return True

    # ---------------------------------------------------------- output
    def _delete_stale_analysis_after_write(self, stem: str) -> None:
        """Remove derived files when a saved transcript's content changed."""
        if not getattr(self, "_transcript_content_dirty", False):
            return
        if stem != (getattr(self, "_last_stem", "") or "meeting"):
            return
        from output import delete_saved_analysis

        delete_saved_analysis(stem, out_dir=OUTPUT_DIR)
        self._transcript_content_dirty = False

    def save_outputs(self, delete_wav: bool, title: str = "") -> dict:
        from output import save_transcription_metadata, write_both
        if getattr(self, "session", None) is not None:
            return {"ok": False, "error": _msg("error.stopRecordingFirst")}
        if getattr(self, "_transcribing", False):
            return {"ok": False, "error": _msg("error.waitTranscription")}
        if getattr(self, "_last_transcript_is_draft", False):
            return {"ok": False, "error": _msg("error.draftNotFinal")}
        if not self._last_segments:
            return {"ok": False, "error": _msg("error.noDataToSave")}
        # Analysis and Q&A use deep-copied transcript snapshots, so persisting
        # the completed transcript is independent of either background worker.
        self._apply_role_display_names(
            self._last_segments,
            preserve_existing=True,
        )
        quality = getattr(self, "_last_transcript_quality", "") or "improved"
        delete_source = bool(delete_wav) and quality not in {"quick", "final"}
        try:
            with self._output_guard():
                paths = write_both(
                    self._last_segments, stem=self._last_stem or "meeting",
                    wav_paths={k: Path(v) for k, v in self._last_wavs.items()},
                    delete_wav=delete_source,
                )
                save_transcription_metadata(
                    self._last_stem or "meeting",
                    quality,
                    getattr(self, "_last_transcription_method", ""),
                    getattr(self, "_last_transcription_model_id", ""),
                    getattr(self, "_last_transcription_language", ""),
                    engine=getattr(self, "_last_transcription_engine", ""),
                    remote_speakers_combined=bool(
                        getattr(self, "_last_remote_speakers_combined", False)
                    ),
                    meeting_glossary=(
                        getattr(self, "_last_meeting_glossary", [])
                        if quality == "quick"
                        else []
                    ),
                )
                self._delete_stale_analysis_after_write(
                    self._last_stem or "meeting"
                )
                from output import write_qa_history
                write_qa_history(
                    list(getattr(self, "_question_history", [])),
                    self._last_stem or "meeting",
                )
                effective_title = (title or getattr(self, "_meeting_title", "")).strip()
                if effective_title:
                    try:
                        from output import save_meeting_title
                        save_meeting_title(self._last_stem or "meeting", effective_title)
                    except (OSError, ValueError):
                        pass
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": _msg("error.unexpected", message=str(exc))}
        # The pending title is consumed by this save (auto-save consumed it at
        # final completion otherwise); the next meeting starts fresh.
        self._meeting_title = ""
        undo = getattr(self, "_template_apply_undo", None)
        if isinstance(undo, dict):
            undo["saved_after_apply"] = True
        self._put("status", _msg("status.savedFile", name=paths["txt"].name))
        if delete_source:
            self._last_wavs = {
                key: value for key, value in self._last_wavs.items()
                if Path(value).exists()
            }
            self._put("has_wav", bool(self._last_wavs))
            self._put("storage", _recordings_storage_state())
        self._emit_meeting_history()
        return {"ok": True, "paths": {k: str(v) for k, v in paths.items()}}

    def _auto_save_transcript(
        self,
        put,
        *,
        segments=None,
        stem: str | None = None,
        wavs: dict[str, str] | None = None,
        generation: int | None = None,
        quality: str = "improved",
    ) -> None:
        from output import save_transcription_metadata, write_both
        if not self._transcription_generation_current(generation):
            return
        segments = list(
            segments if segments is not None else getattr(self, "_last_segments", [])
        )
        if not segments:
            return
        stem = stem or getattr(self, "_last_stem", None) or "meeting"
        source_wavs = wavs if wavs is not None else getattr(self, "_last_wavs", {})
        try:
            delete_wav = (
                self.settings.delete_wav_after
                and quality not in {"quick", "final"}
            )
            # Hold the transcription state lock through the final write. This
            # gives cancel_transcription an atomic boundary: it either bumps
            # the generation before this check, or waits for this short write
            # to finish and then restores the prior workspace without a late
            # worker write racing the cancel.
            with self._transcribe_state_lock:
                if not self._transcription_generation_current(generation):
                    return False
                self._apply_role_display_names(segments, preserve_existing=True)
                with self._output_guard():
                    paths = write_both(
                        segments, stem=stem,
                        wav_paths={k: Path(v) for k, v in source_wavs.items()},
                        delete_wav=delete_wav,
                    )
                    save_transcription_metadata(
                        stem,
                        quality,
                        getattr(self, "_last_transcription_method", ""),
                        getattr(self, "_last_transcription_model_id", ""),
                        getattr(self, "_last_transcription_language", ""),
                        engine=getattr(self, "_last_transcription_engine", ""),
                        remote_speakers_combined=bool(
                            getattr(
                                self,
                                "_last_remote_speakers_combined",
                                False,
                            )
                        ),
                        meeting_glossary=(
                            getattr(self, "_last_meeting_glossary", [])
                            if quality == "quick"
                            else []
                        ),
                    )
                    self._delete_stale_analysis_after_write(stem)
                    from output import write_qa_history
                    write_qa_history(
                        list(getattr(self, "_question_history", [])),
                        stem,
                    )
            put("status", _msg("status.savedFile", name=paths["txt"].name))
            if delete_wav:
                self._last_wavs = {
                    key: value for key, value in self._last_wavs.items()
                    if Path(value).exists()
                }
                put("has_wav", bool(self._last_wavs))
                put("storage", _recordings_storage_state())
            self._emit_meeting_history()
            # The pending title lands on the transcript together with the
            # auto-save, so a meeting named before/during recording keeps its
            # name in history without a separate manual save.
            pending_title = getattr(self, "_meeting_title", "")
            if pending_title:
                try:
                    from output import save_meeting_title
                    save_meeting_title(stem, pending_title)
                except (OSError, ValueError) as exc:
                    log.warning("auto-save meeting title failed: %s", exc)
        except Exception as exc:  # noqa: BLE001
            log.warning("auto-save transcript failed: %s", exc)
            return False
        return True

    def _auto_save_draft(
        self,
        put,
        *,
        segments=None,
        stem: str | None = None,
        wavs: dict[str, str] | None = None,
        generation: int | None = None,
    ) -> None:
        """Save the current live transcript as a draft after final failure."""
        if not self._transcription_generation_current(generation):
            return
        segments = list(
            segments if segments is not None else getattr(self, "_last_segments", [])
        )
        if not segments:
            return
        stem = stem or getattr(self, "_last_stem", None) or "meeting"
        source_wavs = wavs if wavs is not None else getattr(self, "_last_wavs", {})
        try:
            self._apply_role_display_names(segments, preserve_existing=True)
            from output import write_both

            # Keep source audio for the retry path.  Cleanup is only safe after
            # a completed final transcript, never after a draft save.
            with self._output_guard():
                paths = write_both(
                    segments,
                    stem=stem,
                    wav_paths={k: Path(v) for k, v in source_wavs.items()},
                    delete_wav=False,
                    draft=True,
                )
                from output import write_qa_history
                write_qa_history(
                    list(getattr(self, "_question_history", [])),
                    stem,
                )
            put("status", _msg("status.draftSaved", name=paths["txt"].name))
            put("draft_saved", True)
            self._emit_meeting_history()
        except Exception as exc:  # noqa: BLE001
            log.warning("auto-save draft failed: %s", exc)

    def list_meetings(self) -> dict:
        """Return saved transcripts that can be reopened in the workspace."""
        return {"ok": True, "meetings": self._meeting_history()}

    def load_meeting(self, stem: str) -> dict:
        """Replace the current workspace with one saved transcript.

        Browsing stays available while an analysis or question runs in the
        background: the in-flight job detects the workspace change on completion
        and persists its result for the meeting it belongs to. Recording, saving,
        and transcription still block loading (they mutate the workspace live).
        """
        if (
            getattr(self, "_saving_recording", False)
            or getattr(self, "session", None) is not None
            or getattr(self, "_transcribing", False)
        ):
            return {"ok": False, "error": _msg("error.waitCurrentOp")}
        try:
            from output import load_saved_meeting

            loaded = load_saved_meeting(stem)
        except (OSError, ValueError) as exc:
            return {"ok": False, "error": _msg("error.unexpected", message=str(exc))}

        segments = loaded["segments"]
        loaded_stem = str(loaded["stem"])
        transcription = dict(loaded.get("transcription", {}))
        # Resolve the saved analysis (and its display model name) before taking
        # the state lock so the lock is held only briefly.
        saved_analysis = loaded["analysis"]
        saved_qa = list(loaded.get("qa_history", []))
        if isinstance(saved_analysis, dict):
            # Analyses saved before provider selection were necessarily OpenRouter.
            saved_analysis.setdefault("provider", "openrouter")
            if saved_analysis.get("model") and not saved_analysis.get("model_name"):
                saved_analysis["model_name"] = self._resolve_analysis_model_name(
                    str(saved_analysis["provider"]),
                    str(saved_analysis["model"]),
                )
        with self._transcribe_state_lock:
            # Opening a meeting deliberately does NOT bump ``_content_gen``: a
            # background job that belongs to this very meeting stays live and
            # publishes its result here on completion, so returning to a meeting
            # whose summary is still generating shows it finish instead of an
            # idle "create summary" button.
            self._last_segments = segments
            self._last_segments_raw = []
            self._last_transcript_is_draft = bool(loaded.get("draft", False))
            self._last_transcript_quality = str(
                transcription.get("quality", "improved")
            )
            self._last_transcription_engine = str(
                transcription.get("engine", "")
            )
            self._last_transcription_method = str(
                transcription.get("method", "")
            )
            self._last_transcription_model_id = str(
                transcription.get("model_id", "")
            )
            self._last_transcription_language = str(
                transcription.get("language", "")
            )
            self._last_remote_speakers_combined = bool(
                transcription.get("remote_speakers_combined", False)
            )
            self._last_meeting_glossary = copy.deepcopy(
                transcription.get("meeting_glossary", [])
            )
            self._last_stem = loaded_stem
            self._loaded_stem = loaded_stem
            self._them_name = ""
            self._meeting_title = ""
            self._last_max_speakers = None
            self._transcription_warning = ""
            self._meeting_speaker_names = {
                loaded_stem: self._speaker_name_map(segments)
            }
            self._meeting_glossary = []
            self._meeting_template = None
            self._template_apply_undo = None
            self._transcript_content_dirty = False
            analysis_running_here = (
                self._analyzing and self._analysis_job_stem == loaded_stem
            )
            question_running_here = (
                self._asking_question and self._question_job_stem == loaded_stem
            )
            if analysis_running_here:
                self._last_analysis = None
                self._analysis_state = "running"
            else:
                self._last_analysis = saved_analysis
                self._analysis_state = "ready" if saved_analysis else "idle"
            self._analysis_error = ""
            self._question_state = "running" if question_running_here else "idle"
            self._question_error = ""
            self._question_history = list(saved_qa)
            # Publish the analysis/question state under the lock so it is queued
            # before any concurrent background job — which must read
            # ``_last_stem`` under this same lock to decide where its result
            # goes — can emit its completion. That ordering is what guarantees a
            # "running" workspace is always resolved by the job that owns it.
            self._put("analysis_done", self._last_analysis)
            self._put("analysis_state", self._analysis_state)
            self._put("analysis_error", "")
            self._put("question_restore", list(self._question_history))
            self._put("question_state", self._question_state)
        self._last_mode = "saved"
        self._has_transcript = bool(segments)
        self._transcription_state = "ready" if segments else "idle"
        self._capture_warning = ""

        from audio.io import find_recording_audio

        me_path = find_recording_audio(RECORDINGS_DIR, self._last_stem, "me")
        them_path = find_recording_audio(
            RECORDINGS_DIR,
            self._last_stem,
            "them",
            me_path.suffix if me_path is not None else "",
        )
        self._last_wavs = {}
        if me_path is not None:
            self._last_wavs["me"] = str(me_path)
        if them_path is not None:
            self._last_wavs["them"] = str(them_path)
        if "me" in self._last_wavs and "them" in self._last_wavs:
            # Online meetings have the same two source tracks as Call, but
            # their remote turns retain speaker_id values. Use that persisted
            # shape when reopening a meeting because mode itself is not stored
            # in the transcript JSON schema.
            self._last_mode = (
                "online"
                if any(getattr(segment, "speaker_id", None) for segment in segments)
                else "call"
            )
        elif "me" in self._last_wavs:
            self._last_mode = "room"
        if self._last_mode == "room" or any(
            getattr(segment, "speaker_id", None) for segment in segments
        ):
            self._ensure_speaker_ids(segments)
            self._meeting_speaker_names = {
                loaded_stem: self._speaker_name_map(segments)
            }        # Reloaded meetings default to diarization-on retry; the imported-audio
        # no-split choice is not persisted to the transcript schema.
        self._last_with_diarization = True
        # The sidebar's Meeting details fields now edit the *saved* meeting:
        # prefill them with the persisted title and (Call mode only) the frozen
        # "them" display name, and mark the context as loaded so the frontend
        # routes changes straight back into this meeting.
        from output import load_meeting_title

        self._put(
            "meeting_context",
            {
                "meeting_glossary": [],
                "them_name": self._call_them_name(segments),
                "meeting_title": load_meeting_title(loaded_stem),
                "loaded": True,
                "mode": self._last_mode,
            },
        )

        meeting = next(
            (
                item for item in self._meeting_history()
                if item.get("stem") == self._last_stem
            ),
            {
                "stem": self._last_stem,
                "saved_at": loaded["saved_at"],
                "segment_count": len(segments),
                "duration": max((segment.end for segment in segments), default=0),
                "excerpt": "",
                "has_analysis": self._last_analysis is not None,
            },
        )
        # Send the real capture mode (call/room/online), inferred just above
        # from the saved source tracks, so the right-sidebar meta never renders
        # a literal "mode.saved" i18n key.
        self._put("done", (
            self._last_stem,
            self._segment_payload(segments),
            self._last_mode,
            {
                "draft": bool(loaded.get("draft", False)),
                "finalizing": False,
                "quality": self._last_transcript_quality,
                "remote_speakers_combined": (
                    self._last_remote_speakers_combined
                ),
            },
        ))
        self._put("transcript_quality", self._last_transcript_quality)
        self._put("transcript_draft", bool(loaded.get("draft", False)))
        self._put("has_wav", bool(self._last_wavs))
        self._put("capture_warning", "")
        self._put("transcription_warning", "")
        self._put("meeting_loaded", meeting)
        self._put("status", _msg("status.openedMeeting", stem=self._last_stem))
        return {"ok": True, "meeting": meeting}

    def delete_meeting(self, stem: str) -> dict:
        """Delete all saved output files for a meeting."""
        if self._configuration_locked():
            return {"ok": False, "error": _msg("error.waitCurrentOp")}
        try:
            from output import delete_saved_meeting

            with self._transcribe_state_lock:
                with self._output_guard():
                    deleted = delete_saved_meeting(stem)
                current = self._last_stem == stem
                if current:
                    self._content_gen += 1
                    with self._gen_lock:
                        self._gen += 1
                    self._last_segments = []
                    self._last_segments_raw = []
                    self._meeting_speaker_names = {}
                    self._loaded_stem = None
                    self._last_transcript_is_draft = False
                    self._transcript_content_dirty = False
        except (OSError, ValueError) as exc:
            return {"ok": False, "error": _msg("error.unexpected", message=str(exc))}
        if current:
            self._has_transcript = False
            self._last_analysis = None
            self._analysis_state = "idle"
            self._analysis_error = ""
            self._question_state = "idle"
            self._question_error = ""
            self._question_history = []
            self._put("done", (stem, [], "saved"))
            self._put("has_transcript", False)
            self._put("analysis_done", None)
            self._put("analysis_state", "idle")
            self._put("question_reset", None)
        self._emit_meeting_history()
        return {"ok": True, "deleted": deleted}

    def rename_meeting(self, stem: str, title: str) -> dict:
        """Set or clear a user-friendly title for a saved meeting."""
        try:
            from output import save_meeting_title

            save_meeting_title(stem, title)
        except (OSError, ValueError) as exc:
            return {"ok": False, "error": _msg("error.unexpected", message=str(exc))}
        self._emit_meeting_history()
        return {"ok": True, "title": title.strip()}

    def export_meeting(self, stem: str) -> dict:
        """Export a saved meeting as a single Markdown file."""
        if self._configuration_locked():
            return {"ok": False, "error": _msg("error.waitCurrentOp")}
        try:
            from output import export_markdown

            analysis_override = (
                copy.deepcopy(self._last_analysis)
                if stem == getattr(self, "_last_stem", "")
                and isinstance(getattr(self, "_last_analysis", None), dict)
                else None
            )
            with self._output_guard():
                path = export_markdown(
                    stem,
                    analysis_override=analysis_override,
                )
        except (OSError, ValueError) as exc:
            return {"ok": False, "error": _msg("error.unexpected", message=str(exc))}
        return {"ok": True, "path": str(path)}

    # ---------------------------------------------------------- analysis
    def _clear_analysis(self) -> None:
        self._last_analysis = None
        self._analysis_state = "idle"
        self._analysis_error = ""
        self._put("analysis_done", None)
        self._put("analysis_state", "idle")
        self._put("analysis_error", "")

    def _clear_questions(self) -> None:
        self._question_state = "idle"
        self._question_error = ""
        self._question_history = []
        self._put("question_reset", None)
        self._put("question_state", "idle")
        self._put("question_error", "")

    def _begin_analysis(self) -> Optional[tuple[int, int, str, list]]:
        """Atomically claim the analysis slot and snapshot the workspace.

        Returns ``(job_gen, content_gen, stem, segments)`` on success, ``None``
        when another job is running or the transcript disappeared. ``job_gen``
        is the generation of this analysis slot; a worker whose result returns
        after the slot was freed or reused (cancel / newer job) sees a mismatched
        gen and discards. ``content_gen``+``stem`` let the worker decide whether
        to publish live or persist for its meeting (``_autosave_stale_analysis``).
        """
        with self._transcribe_state_lock:
            if (
                getattr(self, "_transcribing", False)
                or getattr(self, "_analyzing", False)
                or getattr(self, "_asking_question", False)
            ):
                return None
            if not self._last_segments or getattr(
                self, "_last_transcript_is_draft", False
            ):
                return None
            self._analyzing = True
            self._analysis_state = "running"
            self._analysis_error = ""
            self._last_analysis = None
            self._analysis_job_stem = self._last_stem
            self._analysis_job_gen += 1
            return (
                self._analysis_job_gen,
                self._content_gen,
                self._last_stem,
                copy.deepcopy(self._last_segments),
            )

    def _finish_analysis(
        self, state: str, error: str | dict = "", emit=None
    ) -> None:
        with self._transcribe_state_lock:
            self._analyzing = False
            self._analysis_job_stem = None
            self._analysis_state = state
            self._analysis_error = error
        send = emit or self._put
        send("analysis_error", error)
        send("analysis_state", state)

    def _job_still_current(self, job_gen: int, job_stem: str) -> bool:
        """Whether the workspace still shows the transcript a job belongs to.

        Caller must hold ``_transcribe_state_lock``. Used both to decide where a
        completed job publishes its result and to suppress progress events for a
        meeting the user has already left (so a background summary cannot leak
        its progress bar into another meeting's panel).
        """
        return (
            self._last_stem == job_stem
            and self._content_gen == job_gen
            and self.session is None
            and not self._transcribing
            and not getattr(self, "_last_transcript_is_draft", False)
        )

    def _autosave_stale_analysis(self, result: dict, stem: str) -> None:
        """Persist a completed analysis whose meeting the user has left.

        The result is attached to the original meeting's saved transcript so it
        is not lost when a new recording was started or another meeting was
        opened while the request was in flight. When the transcript was never
        saved there is nothing to attach to and the result is dropped.
        """
        if not stem:
            return
        from config import OUTPUT_DIR
        from output import write_analysis

        with self._output_lock:
            if not (OUTPUT_DIR / f"{stem}.json").is_file():
                log.info("stale analysis for %s dropped (transcript not saved)", stem)
                return
            try:
                write_analysis(result, stem=stem, out_dir=OUTPUT_DIR)
            except Exception:  # noqa: BLE001
                log.exception("could not autosave analysis for %s", stem)
                return
        self._put("status", _msg("status.analysisAutosaved", stem=stem))
        self._emit_meeting_history()

    def _persist_fresh_analysis(self, result: dict, stem: str) -> bool:
        """Auto-save a just-completed summary the user is looking at.

        Called on the live-publish path when ``auto_save_analysis`` is on.
        Same on-disk rules as ``_autosave_stale_analysis`` (attach only to a
        saved transcript, one output lock), but the status announces the
        auto-save itself. A failed write keeps the ``ready`` result so the
        manual Save still works — it must never fail the job.
        """
        if not stem:
            return False
        from config import OUTPUT_DIR
        from output import write_analysis

        summary_name = ""
        with self._output_lock:
            if not (OUTPUT_DIR / f"{stem}.json").is_file():
                log.info(
                    "fresh analysis for %s not autosaved (transcript not saved)", stem
                )
                return False
            try:
                paths = write_analysis(result, stem=stem, out_dir=OUTPUT_DIR)
                summary_name = paths["summary"].name
            except Exception:  # noqa: BLE001
                log.exception("could not autosave analysis for %s", stem)
                return False
        self._put("status", _msg("status.analysisSaved", name=summary_name))
        self._emit_meeting_history()
        return True

    def analyze_transcript(self, focus=None) -> dict:
        """Generate the meeting summary for the current transcript.

        ``focus`` (optional) is the user's per-meeting summary customization:
        ``{sections, emphasis, instructions}``. It is normalized here and
        passed to the provider; see analysis.core.analyze_transcript.
        """
        if getattr(self, "session", None) is not None:
            return {"ok": False, "error": _msg("error.stopRecordingFirst")}
        if not self._last_segments:
            return {"ok": False, "error": _msg("error.noTranscript")}
        if getattr(self, "_last_transcript_is_draft", False):
            return {"ok": False, "error": _msg("error.draftNotFinal")}
        provider = self.settings.analysis_provider
        if provider == "openrouter" and not self._openrouter_key:
            return {"ok": False, "error": _msg("error.noOpenrouterKey")}
        if provider == "groq" and not self._groq_key:
            return {"ok": False, "error": _msg("error.noGroqAnalysisKey")}
        if provider == "custom" and (
            not self.settings.custom_api_base_url
            or not self.settings.custom_api_model
        ):
            return {"ok": False, "error": _msg("error.customApiNotConfigured")}
        from analysis.core import normalize_focus

        focus = normalize_focus(focus)
        snapshot = self._begin_analysis()
        if snapshot is None:
            return {"ok": False, "error": _msg("error.waitCurrentOp")}
        job_gen, content_gen, job_stem, segments = snapshot
        key = (
            self._openrouter_key
            if provider == "openrouter"
            else (self._groq_key if provider == "groq" else self._custom_api_key)
        )
        model = (
            self.settings.openrouter_model
            if provider == "openrouter"
            else (
                self.settings.groq_analysis_model
                if provider == "groq"
                else self.settings.custom_api_model
            )
        )
        custom_base_url = self.settings.custom_api_base_url

        # Fresh cancel token per job so a stale set() from a previous run cannot
        # immediately abort this one (mirrors _local_setup_cancel / _download_cancel).
        self._analysis_cancel = threading.Event()
        cancel = self._analysis_cancel

        def worker():
            try:
                def progress(done, total):
                    if cancel.is_set():
                        raise _AnalysisCancelled()
                    with self._transcribe_state_lock:
                        if self._job_still_current(content_gen, job_stem):
                            self._put("analysis_progress", (done, total))

                # Live summary-phase state for the `analysis_phase` event. The
                # transports invoke this callback synchronously on their caller
                # — this very worker thread — so the mutable closure state
                # below needs no lock.
                phase_state = {
                    "reasoning": "",
                    "written": 0,
                    # Characters accepted by completed passes (parts, merge);
                    # the live attempt adds on top so the UI counter is
                    # cumulative across the run.
                    "written_base": 0,
                    # A send/merge boundary was seen since the last reset: the
                    # next reset starts a NEW attempt (carry the counter), not
                    # a retry of the current one (discard it).
                    "boundary": False,
                    "last_emit": 0.0,
                    "part": 1,
                    "parts": 1,
                }

                def on_event(event):
                    # Must never raise into the transport: a callback
                    # exception is fatal there by design, and the UI must
                    # not be able to kill a paid generation.
                    try:
                        if cancel.is_set() or not isinstance(event, dict):
                            return
                        kind = event.get("type")
                        if kind == "reset":
                            if phase_state["boundary"]:
                                # New pass after completed ones: carry the
                                # counter into the base; the new attempt's
                                # characters add on top.
                                phase_state["written_base"] += phase_state[
                                    "written"
                                ]
                                phase_state["boundary"] = False
                            # A retry within the same pass keeps the base and
                            # restarts the attempt: its discarded partial
                            # characters never reach the result.
                            phase_state["reasoning"] = ""
                            phase_state["written"] = 0
                            return
                        if kind == "reasoning":
                            window = (
                                phase_state["reasoning"]
                                + str(event.get("text") or "")
                            )[-_ANALYSIS_REASONING_WINDOW_CHARS:]
                            phase_state["reasoning"] = window
                            now = time.monotonic()
                            if now - phase_state["last_emit"] < (
                                _ANALYSIS_PHASE_EMIT_INTERVAL
                            ):
                                return
                            phase_state["last_emit"] = now
                            payload = {"type": "reasoning", "text": window}
                        elif kind == "content":
                            phase_state["written"] += len(
                                str(event.get("text") or "")
                            )
                            now = time.monotonic()
                            if now - phase_state["last_emit"] < (
                                _ANALYSIS_PHASE_EMIT_INTERVAL
                            ):
                                return
                            phase_state["last_emit"] = now
                            payload = {
                                "type": "content",
                                "written": phase_state["written_base"]
                                + phase_state["written"],
                                "part": phase_state["part"],
                                "parts": phase_state["parts"],
                            }
                        elif kind is not None:
                            # Unknown delta kinds are ignored silently
                            # (forward compatibility with newer runtimes).
                            return
                        else:
                            # Coarse core phases (`{"phase": "send"|"merge",
                            # ...}`) pass through immediately, unthrottled.
                            if event.get("phase") == "send":
                                phase_state["part"] = int(
                                    event.get("part") or 1
                                )
                                phase_state["parts"] = int(
                                    event.get("parts") or 1
                                )
                            if event.get("phase") in ("send", "merge"):
                                phase_state["boundary"] = True
                            payload = event
                        # Same gate as progress(): a summary for a meeting the
                        # user already left must not leak its live phases into
                        # another meeting's panel.
                        with self._transcribe_state_lock:
                            if self._job_still_current(content_gen, job_stem):
                                self._put("analysis_phase", payload)
                    except Exception:  # noqa: BLE001
                        log.exception("analysis_phase event handling failed")

                if provider == "custom":
                    from analysis.custom_api import analyze_transcript as run_analysis

                    result = run_analysis(
                        segments,
                        key,
                        base_url=custom_base_url,
                        model=model,
                        progress=progress,
                        cancel=cancel,
                        output_language=self._analysis_output_language(segments),
                        focus=focus,
                        disable_reasoning=not self.settings.analysis_reasoning,
                        on_event=on_event,
                    )
                elif provider == "groq":
                    from analysis.groq import analyze_transcript as run_analysis

                    result = run_analysis(
                        segments,
                        key,
                        model=model,
                        progress=progress,
                        cancel=cancel,
                        output_language=self._analysis_output_language(segments),
                        focus=focus,
                        disable_reasoning=not self.settings.analysis_reasoning,
                        max_chunk_chars=self._resolve_chunk_cap(provider, model),
                        on_event=on_event,
                    )
                else:
                    from analysis import analyze_transcript as run_analysis

                    result = run_analysis(
                        segments,
                        key,
                        model=model,
                        progress=progress,
                        allow_data_collection=(
                            self.settings.openrouter_allow_data_collection
                        ),
                        structured_output=(
                            self._openrouter_supports_structured_output(model)
                        ),
                        cancel=cancel,
                        output_language=self._analysis_output_language(segments),
                        focus=focus,
                        disable_reasoning=not self.settings.analysis_reasoning,
                        max_chunk_chars=self._resolve_chunk_cap(provider, model),
                        on_event=on_event,
                    )
                # Decorate with a human-friendly model name so the UI can show
                # "Cohere: North Mini Code (free)" instead of the raw id. The
                # catalogue is consulted without any network call (see helper).
                result["model_name"] = self._resolve_analysis_model_name(
                    provider,
                    str(result.get("model") or model)
                )
                # Honest usage line: what the run actually spent (missing
                # fields stay None — the provider simply did not report them).
                usage = result.get("usage") or {}
                log.info(
                    "analysis usage: provider=%s model=%s parts=%s requests=%s "
                    "prompt_tokens=%s completion_tokens=%s cost_usd=%s",
                    provider,
                    result.get("model") or model,
                    result.get("parts"),
                    usage.get("requests"),
                    usage.get("prompt_tokens"),
                    usage.get("completion_tokens"),
                    usage.get("cost_usd"),
                )
                with self._transcribe_state_lock:
                    # Still the slot's active worker? A cancel or a newer job
                    # bumps _analysis_job_gen past ours; if so, the slot is
                    # already idle/reused and we must not touch it (no publish,
                    # no autosave, no _finish_analysis).
                    active = (
                        self._analysis_job_gen == job_gen
                        and getattr(self, "_analyzing", False)
                    )
                    if not active:
                        return
                    # The final phase step only when the user still watches
                    # this meeting — never after a cancel's idle reset.
                    if self._job_still_current(content_gen, job_stem):
                        self._put("analysis_phase", {"phase": "finalize"})
                    # On shutdown the UI is going away, so persist to disk even
                    # when the user is still on this meeting (publishing would
                    # be lost with the window).
                    publish = (
                        not getattr(self, "_closing", False)
                        and self._job_still_current(content_gen, job_stem)
                    )
                    if not publish:
                        # Release the admission slot atomically with the
                        # decision. A concurrent ``load_meeting`` then either
                        # still sees ``_analyzing`` (and, having restored this
                        # stem, makes the check above publish) or already sees
                        # it released — never a stuck "running" workspace.
                        self._analyzing = False
                        self._analysis_job_stem = None
                # If the user cancelled while the last in-flight request was
                # finishing, drop the result rather than surprising them with a
                # freshly published summary (or a silent autosave) after they
                # pressed Cancel. This check precedes the close/stale autosave
                # branch so an explicit cancel never persists the result.
                if cancel.is_set():
                    self._finish_analysis("idle")
                    self._put("analysis_phase", {"phase": "idle"})
                    self._put("status", _msg("status.analysisCancelled"))
                    return
                if not publish:
                    # The user left this transcript (new recording, another
                    # meeting, a fresh transcription/remap) or the app is
                    # closing. Persist for the original meeting instead of the
                    # current workspace. Merely browsing away and back keeps
                    # stem+content unchanged, so the result still publishes live.
                    self._autosave_stale_analysis(result, job_stem)
                    return
                self._last_analysis = result
                self._put("analysis_done", result)
                # The auto-save status replaces "Резюме готово" — the summary
                # is already on disk. A skipped or failed write (setting off,
                # unsaved transcript, I/O error) falls back to the ordinary
                # ready status and the manual Save.
                if not (
                    self.settings.auto_save_analysis
                    and self._persist_fresh_analysis(result, job_stem)
                ):
                    self._put("status", _msg("status.analysisReady"))
                self._finish_analysis("ready")
            except _AnalysisCancelled:
                # Explicit user cancel observed at a checkpoint: the cancel
                # handler may have already released the slot and bumped the gen
                # (cancel_analysis runs from the UI thread). If we are still the
                # active worker, finish as idle; otherwise the slot is already
                # handled and we just drop the result.
                with self._transcribe_state_lock:
                    if self._analysis_job_gen != job_gen or not getattr(
                        self, "_analyzing", False
                    ):
                        return
                self._finish_analysis("idle")
                self._put("analysis_phase", {"phase": "idle"})
                self._put("status", _msg("status.analysisCancelled"))
            except Exception as exc:  # noqa: BLE001
                log.exception("meeting analysis failed")
                with self._transcribe_state_lock:
                    # Not the active worker anymore (cancel / newer job)? Drop
                    # silently — the slot is already idle/reused.
                    if self._analysis_job_gen != job_gen or not getattr(
                        self, "_analyzing", False
                    ):
                        return
                    publish = (
                        not getattr(self, "_closing", False)
                        and self._job_still_current(content_gen, job_stem)
                    )
                    if not publish:
                        self._analyzing = False
                        self._analysis_job_stem = None
                if not publish:
                    return
                self._put("status", _msg("status.analysisError"))
                self._put("analysis_phase", {"phase": "idle"})
                self._finish_analysis("error", _exception_msg(exc))

        self._put("analysis_done", None)
        self._put("analysis_error", "")
        self._put("analysis_progress", (0, 0))
        self._put("analysis_phase", {"phase": "idle"})
        self._put("analysis_state", "running")
        self._put("status", _msg("status.analyzing"))
        thread = threading.Thread(target=worker, name="analysis", daemon=True)
        self._analysis_thread = thread
        thread.start()
        return {"ok": True}

    def get_analysis_estimate(self) -> dict:
        """Return a deliberately broad preflight estimate for current analysis."""
        if not self._last_segments:
            return {"ok": False, "error": _msg("error.noTranscript")}
        if getattr(self, "_last_transcript_is_draft", False):
            return {"ok": False, "error": _msg("error.draftNotFinal")}
        provider = self.settings.analysis_provider
        model_id = (
            self.settings.openrouter_model
            if provider == "openrouter"
            else (
                self.settings.groq_analysis_model
                if provider == "groq"
                else self.settings.custom_api_model
            )
        )
        prompt_price = None
        completion_price = None
        catalogue = {"ok": True, "models": []}
        if provider == "custom":
            catalogue = {
                "ok": bool(getattr(self, "_custom_models_cache", None)),
                "models": getattr(self, "_custom_models_cache", None) or [],
            }
        elif provider == "groq":
            # Groq reports no per-token prices; the estimate stays honest
            # with token counts only.
            pass
        elif model_id == DEFAULT_OPENROUTER_MODEL:
            prompt_price = 0.0
            completion_price = 0.0
        else:
            catalogue = self.list_openrouter_models()
            for model in catalogue.get("models", []):
                if model.get("id") == model_id:
                    prompt_price = model.get("prompt_price")
                    completion_price = model.get("completion_price")
                    break
        from analysis import estimate_analysis

        estimate = estimate_analysis(
            self._last_segments,
            prompt_price=prompt_price,
            completion_price=completion_price,
        )
        estimate["model"] = model_id
        estimate["provider"] = provider
        estimate["catalogue_available"] = bool(catalogue.get("ok"))
        return {"ok": True, "estimate": estimate}

    def save_analysis(self) -> dict:
        if self._configuration_locked():
            return {"ok": False, "error": _msg("error.waitCurrentOp")}
        if not self._last_analysis:
            return {"ok": False, "error": _msg("error.noAnalysis")}
        try:
            from output import write_analysis

            with self._output_guard():
                paths = write_analysis(
                    self._last_analysis,
                    stem=self._last_stem or "meeting",
                )
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": _msg("error.unexpected", message=str(exc))}
        self._put("status", _msg("status.savedFile", name=paths["summary"].name))
        self._emit_meeting_history()
        return {"ok": True, "paths": {k: str(v) for k, v in paths.items()}}

    def _begin_question(self) -> Optional[tuple[int, int, str, list, list]]:
        """Atomically claim the question slot and snapshot the workspace.

        Returns ``(job_gen, content_gen, stem, segments, history)`` on success,
        ``None`` when another job is running or the transcript disappeared.
        ``job_gen`` is the generation of this question slot; a worker whose
        result returns after the slot was freed or reused sees a mismatched gen
        and discards. A question whose transcript the user has left is dropped
        on completion; if the user browsed away and back to the same meeting it
        is published live.
        """
        with self._transcribe_state_lock:
            if (
                getattr(self, "_transcribing", False)
                or getattr(self, "_analyzing", False)
                or getattr(self, "_asking_question", False)
            ):
                return None
            if not self._last_segments or getattr(
                self, "_last_transcript_is_draft", False
            ):
                return None
            self._asking_question = True
            self._question_state = "running"
            self._question_error = ""
            self._question_job_stem = self._last_stem
            self._question_job_gen += 1
            return (
                self._question_job_gen,
                self._content_gen,
                self._last_stem,
                copy.deepcopy(self._last_segments),
                copy.deepcopy(self._question_history[-6:]),
            )

    def _finish_question(self, state: str, error: str | dict = "") -> None:
        with self._transcribe_state_lock:
            self._asking_question = False
            self._question_job_stem = None
            self._question_thread = None
            self._question_state = state
            self._question_error = error
        self._put("question_error", error)
        self._put("question_state", state)

    def _adopt_live_questions(self) -> None:
        """Move questions asked during the just-ended recording into the workspace.

        Called from ``_start_transcription`` after ``_begin_transcription`` has
        reset the workspace history. Entries keep their ``draft: True`` mark so
        the UI can label them as answered against the live draft. A copy is also
        emitted as ``question_restore`` so the Questions tab shows the thread
        even before the final transcript finishes.
        """
        live_questions = list(getattr(self, "_live_question_history", []))
        if not live_questions:
            return
        with self._transcribe_state_lock:
            self._question_history = list(live_questions)
            self._put("question_restore", list(live_questions))
        self._live_question_history = []

    def ask_transcript(self, question: str) -> dict:
        if getattr(self, "session", None) is not None:
            return {"ok": False, "error": _msg("error.stopRecordingFirst")}
        if not self._last_segments:
            return {"ok": False, "error": _msg("error.noTranscriptForQuestion")}
        if getattr(self, "_last_transcript_is_draft", False):
            return {"ok": False, "error": _msg("error.draftNotFinal")}
        provider = self.settings.analysis_provider
        if provider == "openrouter" and not self._openrouter_key:
            return {"ok": False, "error": _msg("error.noOpenrouterKey")}
        if provider == "groq" and not self._groq_key:
            return {"ok": False, "error": _msg("error.noGroqAnalysisKey")}
        if provider == "custom" and (
            not self.settings.custom_api_base_url
            or not self.settings.custom_api_model
        ):
            return {"ok": False, "error": _msg("error.customApiNotConfigured")}
        clean_question = str(question or "").strip()
        if not clean_question:
            return {"ok": False, "error": _msg("error.emptyQuestion")}
        if len(clean_question) > 2_000:
            return {"ok": False, "error": _msg("error.questionTooLong")}
        snapshot = self._begin_question()
        if snapshot is None:
            return {"ok": False, "error": _msg("error.waitCurrentOp")}
        job_gen, content_gen, job_stem, segments, history = snapshot
        key = (
            self._openrouter_key
            if provider == "openrouter"
            else (self._groq_key if provider == "groq" else self._custom_api_key)
        )
        model = (
            self.settings.openrouter_model
            if provider == "openrouter"
            else (
                self.settings.groq_analysis_model
                if provider == "groq"
                else self.settings.custom_api_model
            )
        )
        custom_base_url = self.settings.custom_api_base_url

        # Fresh cancel token per job (see analyze_transcript for rationale).
        self._question_cancel = threading.Event()
        cancel = self._question_cancel

        def worker():
            try:
                def progress(done, total):
                    if cancel.is_set():
                        raise _AnalysisCancelled()
                    with self._transcribe_state_lock:
                        if self._job_still_current(content_gen, job_stem):
                            self._put("question_progress", (done, total))
                if provider == "custom":
                    from analysis.custom_api import answer_question

                    answer = answer_question(
                        segments,
                        key,
                        clean_question,
                        base_url=custom_base_url,
                        model=model,
                        history=history,
                        progress=progress,
                        cancel=cancel,
                    )
                elif provider == "groq":
                    from analysis.groq import answer_question

                    answer = answer_question(
                        segments,
                        key,
                        clean_question,
                        model=model,
                        history=history,
                        progress=progress,
                        cancel=cancel,
                        max_chunk_chars=self._resolve_chunk_cap(provider, model),
                    )
                else:
                    from analysis import answer_question

                    answer = answer_question(
                        segments,
                        key,
                        clean_question,
                        model=model,
                        history=history,
                        progress=progress,
                        allow_data_collection=(
                            self.settings.openrouter_allow_data_collection
                        ),
                        structured_output=(
                            self._openrouter_supports_structured_output(model)
                        ),
                        cancel=cancel,
                        max_chunk_chars=self._resolve_chunk_cap(provider, model),
                    )
                answer["model_name"] = self._resolve_analysis_model_name(
                    provider,
                    str(answer.get("model") or model)
                )
                entry = {"question": clean_question, "answer": answer}
                with self._transcribe_state_lock:
                    # Still the slot's active worker? A cancel or a newer job
                    # bumps _question_job_gen past ours; if so, the slot is
                    # already idle/reused and we must not touch it.
                    active = (
                        self._question_job_gen == job_gen
                        and getattr(self, "_asking_question", False)
                    )
                    if not active:
                        return
                    publish = (
                        not getattr(self, "_closing", False)
                        and self._job_still_current(content_gen, job_stem)
                    )
                    if not publish:
                        self._asking_question = False
                        self._question_job_stem = None
                        self._question_thread = None
                if not publish:
                    # The user left this transcript while the request was in
                    # flight; the answer belongs to a meeting that is no longer
                    # current (browsing back to the same meeting still publishes).
                    return
                # Drop the answer if the user cancelled while the last in-flight
                # request was finishing (no history append, no UI update).
                if cancel.is_set():
                    self._finish_question("idle")
                    self._put("status", _msg("status.questionCancelled"))
                    return
                self._question_history.append(entry)
                self._question_history = self._question_history[-50:]
                self._put("question_done", entry)
                self._put("status", _msg("status.questionReady"))
                self._finish_question("ready")
            except _AnalysisCancelled:
                # Explicit user cancel observed at a checkpoint: the cancel
                # handler may have already released the slot and bumped the gen
                # (cancel_question runs from the UI thread). If we are still the
                # active worker, finish as idle; otherwise drop silently.
                with self._transcribe_state_lock:
                    if self._question_job_gen != job_gen or not getattr(
                        self, "_asking_question", False
                    ):
                        return
                self._finish_question("idle")
                self._put("status", _msg("status.questionCancelled"))
            except Exception as exc:  # noqa: BLE001
                log.exception("transcript question failed")
                with self._transcribe_state_lock:
                    if self._question_job_gen != job_gen or not getattr(
                        self, "_asking_question", False
                    ):
                        return
                    publish = (
                        not getattr(self, "_closing", False)
                        and self._job_still_current(content_gen, job_stem)
                    )
                    if not publish:
                        self._asking_question = False
                        self._question_job_stem = None
                        self._question_thread = None
                if not publish:
                    return
                self._put("status", _msg("status.questionError"))
                self._finish_question("error", _exception_msg(exc))

        self._put("question_error", "")
        self._put("question_progress", (0, 0))
        self._put("question_state", "running")
        self._put("status", _msg("status.searchingAnswer"))
        thread = threading.Thread(target=worker, name="question", daemon=True)
        self._question_thread = thread
        thread.start()
        return {"ok": True}

    def ask_live_question(self, question: str) -> dict:
        """Ask the configured provider a question about the live draft.

        The answer is grounded in a snapshot of ``_live_segments`` taken at
        ask time and published to the live drawer. The request shares the
        single question slot with the workspace Q&A (``_asking_question``).
        When the recording ends the answer is dropped: entries already
        answered before Stop survive via ``_adopt_live_questions``.
        """
        if self.session is None or not getattr(self, "_live_attempted", False):
            return {"ok": False, "error": _msg("error.liveNotRecording")}
        provider = self.settings.analysis_provider
        if provider == "openrouter" and not self._openrouter_key:
            return {"ok": False, "error": _msg("error.noOpenrouterKey")}
        if provider == "groq" and not self._groq_key:
            return {"ok": False, "error": _msg("error.noGroqAnalysisKey")}
        if provider == "custom" and (
            not self.settings.custom_api_base_url
            or not self.settings.custom_api_model
        ):
            return {"ok": False, "error": _msg("error.customApiNotConfigured")}
        clean_question = str(question or "").strip()
        if not clean_question:
            return {"ok": False, "error": _msg("error.emptyQuestion")}
        if len(clean_question) > 2_000:
            return {"ok": False, "error": _msg("error.questionTooLong")}
        with self._live_segments_lock:
            segments = copy.deepcopy(list(self._live_segments))
        if not segments:
            return {"ok": False, "error": _msg("error.noTranscriptForQuestion")}
        with self._transcribe_state_lock:
            if (
                getattr(self, "_asking_question", False)
                or getattr(self, "_analyzing", False)
                or self._live_question_state == "running"
            ):
                return {"ok": False, "error": _msg("error.waitCurrentOp")}
            self._asking_question = True
            self._live_question_state = "running"
            self._live_question_error = ""
            live_gen = self._live_gen
            history = copy.deepcopy(self._live_question_history[-6:])
        key = (
            self._openrouter_key
            if provider == "openrouter"
            else (self._groq_key if provider == "groq" else self._custom_api_key)
        )
        model = (
            self.settings.openrouter_model
            if provider == "openrouter"
            else (
                self.settings.groq_analysis_model
                if provider == "groq"
                else self.settings.custom_api_model
            )
        )
        custom_base_url = self.settings.custom_api_base_url

        self._live_question_cancel = threading.Event()
        cancel = self._live_question_cancel

        def worker():
            try:
                def progress(done, total):
                    if cancel.is_set():
                        raise _AnalysisCancelled()
                    with self._transcribe_state_lock:
                        if self.session is not None and self._live_gen == live_gen:
                            self._put("live_question_progress", (done, total))
                if provider == "custom":
                    from analysis.custom_api import answer_question

                    answer = answer_question(
                        segments, key, clean_question,
                        base_url=custom_base_url, model=model, history=history,
                        progress=progress, cancel=cancel,
                    )
                elif provider == "groq":
                    from analysis.groq import answer_question

                    answer = answer_question(
                        segments, key, clean_question, model=model,
                        history=history, progress=progress, cancel=cancel,
                        max_chunk_chars=self._resolve_chunk_cap(provider, model),
                    )
                else:
                    from analysis import answer_question

                    answer = answer_question(
                        segments, key, clean_question, model=model,
                        history=history, progress=progress,
                        allow_data_collection=(
                            self.settings.openrouter_allow_data_collection
                        ),
                        structured_output=(
                            self._openrouter_supports_structured_output(model)
                        ),
                        cancel=cancel,
                        max_chunk_chars=self._resolve_chunk_cap(provider, model),
                    )
                answer["model_name"] = self._resolve_analysis_model_name(
                    provider, str(answer.get("model") or model)
                )
                entry = {"question": clean_question, "answer": answer, "draft": True}
                with self._transcribe_state_lock:
                    if self.session is None or self._live_gen != live_gen:
                        # The recording ended (or a new one started) while the
                        # request was in flight: drop the answer but free the slot.
                        self._asking_question = False
                        self._live_question_state = "idle"
                        return
                    if cancel.is_set():
                        self._asking_question = False
                        self._live_question_state = "idle"
                        return
                    self._live_question_history.append(entry)
                    self._live_question_history = self._live_question_history[-50:]
                    self._put("live_question_done", entry)
                    self._asking_question = False
                    self._live_question_state = "ready"
            except _AnalysisCancelled:
                with self._transcribe_state_lock:
                    self._asking_question = False
                    self._live_question_state = "idle"
            except Exception as exc:  # noqa: BLE001
                log.exception("live transcript question failed")
                with self._transcribe_state_lock:
                    self._asking_question = False
                    self._live_question_state = "error"
                    self._live_question_error = _exception_msg(exc)
                    self._put("live_question_state", "error")
                    self._put("live_question_error", self._live_question_error)
            finally:
                with self._transcribe_state_lock:
                    self._live_question_thread = None

        self._put("live_question_error", "")
        self._put("live_question_progress", (0, 0))
        self._put("live_question_state", "running")
        thread = threading.Thread(target=worker, name="live-question", daemon=True)
        self._live_question_thread = thread
        thread.start()
        return {"ok": True}

    def cancel_live_question(self) -> dict:
        """Cancel an in-flight live-draft question; the drawer resets at once."""
        with self._transcribe_state_lock:
            active = self._live_question_state == "running"
            if active:
                self._asking_question = False
                self._live_question_state = "idle"
                self._live_question_error = ""
                self._live_question_thread = None
            self._live_question_cancel.set()
        if active:
            self._put("live_question_state", "idle")
            self._put("live_question_reset", None)
        return {"ok": True}

    def cancel_transcription(self) -> dict:
        """Stop the active transcription and restore the prior workspace.

        The inference call itself may be inside a model/runtime operation or a
        cloud request that cannot be interrupted safely. The generation bump
        makes its eventual result stale immediately; the per-operation event
        lets cooperative pipeline checkpoints leave early. The previous
        transcript is restored synchronously, so pressing Stop never leaves a
        saved meeting replaced by a partial re-transcription.
        """
        with self._transcribe_state_lock:
            if not getattr(self, "_transcribing", False):
                return {"ok": True, "cancelled": False}
            cancel_event = getattr(self, "_transcription_cancel", None)
            if cancel_event is not None:
                cancel_event.set()
            snapshot = getattr(self, "_transcription_cancel_snapshot", None)
            with self._gen_lock:
                self._gen += 1
            self._transcribing = False
            has_transcript = bool(
                snapshot and snapshot.get("has_transcript", False)
            )
            self._transcription_state = "ready" if has_transcript else "idle"
            self._has_transcript = has_transcript
            self._transcription_cancel = None
            self._transcription_cancel_snapshot = None

        # Discard already queued progress/stage/done events from the stale
        # worker. Control events unrelated to this transcription (recording
        # state, storage, devices, etc.) remain intact; the restored workspace
        # below republishes the state-bearing events in a deterministic order.
        stale_control = {
            "status",
            "error",
            "has_transcript",
            "transcription_state",
            "analysis_state",
            "analysis_error",
            "analysis_done",
            "question_state",
            "question_error",
            "question_done",
            "question_reset",
            "question_restore",
        }
        with self._events.mutex:
            kept = [
                event
                for event in self._events.queue
                if event[0] in _TRANSCRIPTION_CONTROL_EVENTS
                and event[0] not in stale_control
            ]
            self._events.queue.clear()
            self._events.queue.extend(kept)
        if snapshot is not None:
            self._restore_transcription_snapshot(snapshot)
        else:
            self._put("has_transcript", has_transcript)
        self._put("transcription_state", self._transcription_state)
        self._put("status", _msg("status.transcriptionCancelled"))
        self._update_tray_tooltip(f"Me/Them Recorder {APP_VERSION}")
        return {"ok": True, "cancelled": True}

    def cancel_analysis(self) -> dict:
        """Cancel an in-flight summary (analysis) generation immediately.

        Releases the admission slot right away (so the user can start a new
        summary without waiting for the old worker) and emits ``analysis_state
        = idle`` so the UI returns to its input-ready state at once. The cancel
        ``Event`` and the ``_analysis_job_gen`` bump tell the still-running
        worker — which may be blocked inside a single ``urlopen`` (up to the
        transport's 120 s timeout) — to discard its result at the next
        checkpoint and, even if it returns afterwards, the gen guard prevents
        it from clobbering the now-idle/newer slot.

        The cancel event is set INSIDE the same lock that frees the slot and
        bumps the gen. A worker that already passed its own lock block (it saw
        ``active`` and computed ``publish``) but has not yet reached its
        ``cancel.is_set()`` checkpoint must observe the set event when it does,
        so it cannot slip through that window and publish a 'ready' result that
        clobbers the 'idle' state emitted here.
        """
        with self._transcribe_state_lock:
            active = getattr(self, "_analyzing", False)
            if active:
                self._analyzing = False
                self._analysis_job_stem = None
                self._analysis_state = "idle"
                self._analysis_job_gen += 1
            self._analysis_cancel.set()
        if active:
            self._put("analysis_state", "idle")
            self._put("analysis_phase", {"phase": "idle"})
            self._put("status", _msg("status.analysisCancelled"))
        return {"ok": True}

    def cancel_question(self) -> dict:
        """Cancel an in-flight transcript Q&A request immediately.

        See ``cancel_analysis`` for the semantics. The pending answer is
        discarded; no history entry is appended, and the slot frees at once.

        The cancel event is set inside the same lock that frees the slot and
        bumps the gen, so a worker that passed its own lock block but has not
        yet reached its ``cancel.is_set()`` checkpoint observes the set event
        and cannot publish a 'ready' answer that clobbers the emitted 'idle'.
        """
        with self._transcribe_state_lock:
            active = getattr(self, "_asking_question", False)
            if active:
                self._asking_question = False
                self._question_job_stem = None
                self._question_thread = None
                self._question_state = "idle"
                self._question_job_gen += 1
            self._question_cancel.set()
        if active:
            self._put("question_state", "idle")
            self._put("status", _msg("status.questionCancelled"))
        return {"ok": True}

    def clear_recordings(self, max_age_days: Optional[int] = None) -> dict:
        """Delete source audio only; completed transcript files are untouched.

        ``max_age_days`` narrows the sweep to files whose modification time
        (the moment the recording finished writing) is at least that many days
        old; ``None`` keeps the historic behavior of deleting every
        source-audio file. Invalid ages are rejected outright — falling back
        to "delete everything" on bad input would be dangerous.
        """
        if getattr(self, "_last_transcript_is_draft", False):
            return {"ok": False, "error": _msg("error.draftNotFinal")}
        if self._configuration_locked():
            return {
                "ok": False,
                "error": _msg("warn.clearUnavailable"),
            }
        cutoff: Optional[float] = None
        if max_age_days is not None:
            try:
                days = int(max_age_days)
            except (TypeError, ValueError):
                return {"ok": False, "error": _msg("error.invalidCleanupAge")}
            if days <= 0:
                return {"ok": False, "error": _msg("error.invalidCleanupAge")}
            cutoff = time.time() - days * 86400.0
        deleted = 0
        skipped = 0
        freed_bytes = 0
        errors = []
        try:
            from audio.io import source_audio_files

            paths = source_audio_files(RECORDINGS_DIR)
        except OSError as exc:
            log.warning("recordings cleanup scan failed: %s", exc)
            return {
                "ok": False,
                "error": _msg("error.folderReadFailed", message=str(exc)),
            }
        for path in paths:
            try:
                stat = path.stat()
                size = stat.st_size
                mtime = stat.st_mtime
            except OSError:
                if cutoff is not None:
                    # Unknown age: never guess with a scoped deletion.
                    skipped += 1
                    continue
                size = 0
                mtime = 0.0
            if cutoff is not None and mtime >= cutoff:
                skipped += 1
                continue
            try:
                path.unlink()
                deleted += 1
                freed_bytes += size
            except OSError as exc:
                log.warning("recording cleanup failed for %s: %s", path, exc)
                errors.append(path.name)
        self._last_wavs = {
            key: value for key, value in self._last_wavs.items()
            if Path(value).exists()
        }
        storage = _recordings_storage_state()
        self._put("has_wav", bool(self._last_wavs))
        self._put("storage", storage)
        result = {
            "ok": not errors,
            "deleted": deleted,
            "skipped": skipped,
            "freed_bytes": freed_bytes,
            "storage": storage,
        }
        if errors:
            result["error"] = _msg("error.deleteFailed", names=", ".join(errors))
        return result

    def open_folder(self) -> None:
        from config import OUTPUT_DIR
        import subprocess, sys
        try:
            if not OUTPUT_DIR.exists():
                OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
            if sys.platform.startswith("win"):
                subprocess.run(["explorer", str(OUTPUT_DIR)], check=False)
            elif sys.platform == "darwin":
                subprocess.run(["open", str(OUTPUT_DIR)], check=False)
            else:
                subprocess.run(["xdg-open", str(OUTPUT_DIR)], check=False)
        except Exception as exc:  # noqa: BLE001
            log.warning("open output dir failed: %s", exc)

    def open_openrouter_privacy(self) -> None:
        import webbrowser

        try:
            webbrowser.open("https://openrouter.ai/settings/privacy", new=2)
        except Exception as exc:  # noqa: BLE001
            log.warning("open OpenRouter privacy settings failed: %s", exc)

    def _copy_contact_value(self, value: str, label: str) -> dict:
        try:
            _set_clipboard(value)
        except Exception as exc:  # noqa: BLE001
            log.warning("copy %s contact failed: %s", label, exc)
            return {
                "ok": False,
                "error": _msg("error.copyFailed", message=str(exc)),
            }
        return {"ok": True}

    # ------------------------------------------------ MCP (AI assistants)
    def get_mcp_state(self) -> dict:
        """Registration status of known MCP clients plus the manual JSON."""
        return {
            "clients": mcp_registration.clients_state(),
            "manual_json": mcp_registration.manual_json(),
        }

    def connect_mcp_client(self, client: str) -> dict:
        try:
            mcp_registration.register_client(client)
        except mcp_registration.McpRegistrationError as exc:
            return {"ok": False, "error": _msg(exc.key, **exc.params)}
        return {"ok": True, "clients": mcp_registration.clients_state()}

    def disconnect_mcp_client(self, client: str) -> dict:
        try:
            mcp_registration.disconnect_client(client)
        except mcp_registration.McpRegistrationError as exc:
            return {"ok": False, "error": _msg(exc.key, **exc.params)}
        return {"ok": True, "clients": mcp_registration.clients_state()}

    def copy_telegram_contact(self) -> dict:
        return self._copy_contact_value(CONTACT_TELEGRAM, "Telegram")

    def open_telegram_contact(self) -> dict:
        """Backward-compatible alias: Telegram contact now copies to clipboard."""
        return self.copy_telegram_contact()

    def copy_email_contact(self) -> dict:
        return self._copy_contact_value(CONTACT_EMAIL, "email")

    def open_email_contact(self) -> dict:
        """Backward-compatible alias: email contact now copies to clipboard."""
        return self.copy_email_contact()

    def copy_transcript(self, text: str) -> dict:
        try:
            _set_clipboard(text)
        except Exception as exc:  # noqa: BLE001
            log.warning("copy to clipboard failed: %s", exc)
            return {"ok": False, "error": _msg("error.copyFailed", message=str(exc))}
        return {"ok": True}

    def copy_saved_meeting(self, stem: str) -> dict:
        """Copy a saved transcript without sending its full text over the bridge."""
        try:
            from output import load_saved_meeting
            from transcribe.types import segment_speaker_label

            segments = load_saved_meeting(stem)["segments"]
            lines = []
            for segment in segments:
                seconds = max(0, int(segment.start))
                hours, remainder = divmod(seconds, 3600)
                minutes, seconds = divmod(remainder, 60)
                label = segment_speaker_label(segment)
                lines.append(
                    f"[{hours:02d}:{minutes:02d}:{seconds:02d}] "
                    f"{label}: {segment.text}"
                )
            _set_clipboard("\n".join(lines))
        except Exception as exc:  # noqa: BLE001
            log.warning("copy saved meeting failed: %s", exc)
            return {"ok": False, "error": _msg("error.copyFailed", message=str(exc))}
        return {"ok": True}

    # ---------------------------------------------------------- remap
    def remap_speakers(self, mapping: dict) -> dict:
        if self._configuration_locked():
            return {"ok": False, "error": _msg("error.waitCurrentOp")}
        if not self._last_segments_raw:
            return {"ok": False, "error": _msg("error.noSegmentsRemap")}
        from diarize.assign import apply_mapping
        fresh = copy.deepcopy(self._last_segments_raw)
        apply_mapping(fresh, mapping)
        speaker_names = dict(
            getattr(self, "_meeting_speaker_names", {}).get(self._last_stem, {})
        )
        self._apply_speaker_name_map(fresh, speaker_names)
        with self._transcribe_state_lock:
            self._content_gen += 1
            self._last_segments = fresh
            self._last_transcript_is_draft = False
        self._clear_analysis()
        self._clear_questions()
        self._put("done", (
            self._last_stem,
            self._segment_payload(fresh),
            self._last_mode,
        ))
        self._put("status", _msg("status.remapDone"))
        return {"ok": True}

    # ---------------------------------------------------------- window control
    def set_tray_controller(self, controller) -> None:
        """Attach the host-owned tray controller (not exposed to JavaScript)."""
        self._tray_controller = controller

    def _update_tray_tooltip(self, text: str) -> None:
        controller = getattr(self, "_tray_controller", None)
        if controller is None:
            return
        try:
            controller.update_tooltip(text)
        except Exception:  # noqa: BLE001
            log.debug("could not update tray tooltip", exc_info=True)

    def configure_tray(self, open_label: str, exit_label: str) -> dict:
        """Start or localize the native tray menu after the frontend is ready."""
        controller = self._tray_controller
        if controller is None:
            return {"ok": False}
        return {"ok": controller.configure(open_label, exit_label)}

    def minimize_window(self) -> None:
        try:
            webview.windows[0].minimize()
        except Exception:  # noqa: BLE001
            log.exception("window minimize failed")

    def close_window(self) -> Optional[bool]:
        controller = self._tray_controller
        if controller is not None:
            controller.hide_to_tray()
            return
        if self.analysis_in_flight():
            self.notify_exit_confirm()
            return
        if self.prepare_close(force=True) is False:
            return False
        try:
            webview.windows[0].destroy()
        except Exception:  # noqa: BLE001
            log.exception("window destroy failed")
        return True

    # ---------------------------------------------------------- exit confirm
    def analysis_in_flight(self) -> bool:
        """True while a background analysis or question is still running."""
        analysis_thread = getattr(self, "_analysis_thread", None)
        question_thread = getattr(self, "_question_thread", None)
        return bool(
            (
                getattr(self, "_analyzing", False)
                and analysis_thread is not None
                and analysis_thread.is_alive()
            )
            or (
                getattr(self, "_asking_question", False)
                and question_thread is not None
                and question_thread.is_alive()
            )
        )

    def notify_exit_confirm(self) -> None:
        """Ask the frontend to confirm exit while an analysis is in flight."""
        if getattr(self, "_exit_confirm_pending", False):
            return
        self._exit_confirm_pending = True
        self._put("exit_confirm", {"analyzing": True})

    def cancel_exit_confirm(self) -> None:
        """Clear an exit prompt after the user chooses to keep working."""
        self._exit_confirm_pending = False

    def exit_wait_and_save(self) -> None:
        """Wait for the in-flight background job, then exit.

        Sets ``_closing`` before joining so an analysis worker takes its
        persistence path instead of publishing into a window that is about to
        be destroyed. Questions are joined too, but are never autosaved as
        analysis output.
        """
        self._exit_confirm_pending = False
        with self._transcribe_state_lock:
            self._closing = True
            threads = [
                thread
                for thread in (
                    getattr(self, "_analysis_thread", None),
                    getattr(self, "_question_thread", None),
                )
                if thread is not None and thread.is_alive()
            ]
        deadline = time.monotonic() + EXIT_ANALYSIS_WAIT_SECONDS
        for thread in threads:
            remaining = max(0.0, deadline - time.monotonic())
            thread.join(timeout=remaining)
        self._finish_exit()

    def exit_now(self) -> None:
        """User chose to exit immediately, abandoning the in-flight analysis."""
        self._exit_confirm_pending = False
        self._finish_exit()

    def _finish_exit(self) -> None:
        if getattr(self, "_exit_finalizing", False):
            return
        self._exit_finalizing = True
        controller = self._tray_controller
        if controller is not None:
            if controller.exit_application(force=True) is False:
                self._exit_finalizing = False
            return
        if self.prepare_close(force=True) is False:
            self._exit_finalizing = False
            return
        try:
            webview.windows[0].destroy()
        except Exception:  # noqa: BLE001
            log.exception("window destroy failed")

    # ---------------------------------------------------------- close
    def prepare_close(self, force: bool = False) -> bool:
        if self._closing and not force:
            return True
        self._closing = True
        if self.session is not None and self.session.state.name in (
            "RECORDING", "PAUSED", "STOPPED",
        ):
            result = self.stop_recording()
            if not result.get("ok") or result.get("saving"):
                # The only complete recording still lives in RAM. Do not let a
                # native close/tray exit destroy it; return to the visible
                # save_error state so the user can free space and retry.
                self._closing = False
                return False
        self._local_setup_cancel.set()
        # A batch finishes its current file, then stops; already-saved results
        # stay in history, so a close mid-batch never loses completed work.
        batch_cancel = getattr(self, "_batch_cancel", None)
        if batch_cancel is not None:
            batch_cancel.set()
        # Signal any in-flight analysis/question to take its cancel path. The
        # _closing flag already routes a returning result to autosave/discard,
        # but setting the cancel event makes the worker abort at the next
        # checkpoint instead of waiting out the full operation.
        self._analysis_cancel.set()
        self._question_cancel.set()
        try:
            from local_runtime_client import shutdown_runtime_client

            shutdown_runtime_client()
        except Exception:  # noqa: BLE001
            log.exception("local runtime shutdown failed")
        try:
            from live_runtime_client import shutdown_live_runtime_client

            shutdown_live_runtime_client()
        except Exception:  # noqa: BLE001
            log.exception("live runtime shutdown failed")
        self.settings.input_device = _device_identity(self._choice_info("mic", self._current_device_label("mic")))
        if not self.settings.loopback_auto:
            self.settings.loopback_device = _device_identity(
                self._choice_info("loopback", self._current_device_label("loopback"))
            )
        self._persist_settings()
        return True

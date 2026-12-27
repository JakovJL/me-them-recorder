"""Shared module-level helpers for the WebApi bridge.

Everything here is verbatim code moved out of ``gui/web_api.py``; the root
module re-exports the public names so existing imports and monkeypatches
keep working. Helpers that tests patch or import by name stay defined in the
root module — they are intentionally NOT moved here (see
``gui/web_api.py``'s re-export block).
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import logging
import math
import struct
import time
from dataclasses import dataclass
from typing import Optional

from audio.spectrum import meter_spectrum

log = logging.getLogger(__name__)

POLL_MS = 200
MISSING_CALLBACK_GRACE_SECONDS = 3.0
QUIET_SIGNAL_GRACE_SECONDS = 15.0
QUIET_SIGNAL_DBFS = -50.0
# A channel that lost this much audio during recording (a WASAPI loopback that
# stopped feeding, dropped input buffers) gets a warning after Stop. The
# capture restores lost spans as gaps in place and the writer pads any final
# tail with silence; surface the amount instead of claiming complete audio.
CAPTURE_STALL_WARNING_SECONDS = 60.0
# Cadence of the per-channel ``capture timeline`` diagnostic log line.
CAPTURE_TIMELINE_LOG_SECONDS = 60.0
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

CF_UNICODETEXT = 13  # Standard clipboard format for UTF-16 text (Windows).
CF_HDROP = 15  # Standard clipboard format for a list of files (Windows).
_DROPEFFECT_COPY = 1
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
_user32.RegisterClipboardFormatW.argtypes = (wintypes.LPCWSTR,)
_user32.RegisterClipboardFormatW.restype = wintypes.UINT
_kernel32.GlobalAlloc.argtypes = (wintypes.UINT, ctypes.c_size_t)
_kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
_kernel32.GlobalLock.argtypes = (wintypes.HGLOBAL,)
_kernel32.GlobalLock.restype = wintypes.LPVOID
_kernel32.GlobalUnlock.argtypes = (wintypes.HGLOBAL,)
_kernel32.GlobalUnlock.restype = wintypes.BOOL


@dataclass
class DeviceChoice:
    label: str
    info: Optional[object]
    automatic: bool = False


def set_clipboard_text(text: str) -> None:
    """Copy text to the Windows clipboard via Win32 API (no extra deps).

    Raises OSError/WindowsError if the clipboard is unavailable (e.g. held by
    another app). The clipboard takes ownership of the allocated HGLOBAL.

    Renamed from the root module's ``_set_clipboard`` so tests can keep
    patching the root name without colliding with the real implementation.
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


def dropped_files_block(paths) -> bytes:
    """``paths`` as Explorer puts copied files on the clipboard (DROPFILES)."""
    names = "\0".join(str(path) for path in paths) + "\0\0"
    # Offset of the names, a drop point, a client-area flag, wide characters.
    return struct.pack("<IiiII", 20, 0, 0, 0, 1) + names.encode("utf-16-le")


def _clipboard_memory(data: bytes) -> int:
    hmem = _kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
    if not hmem:
        raise ctypes.WinError()
    ptr = _kernel32.GlobalLock(hmem)
    try:
        ctypes.memmove(ptr, data, len(data))
    finally:
        _kernel32.GlobalUnlock(hmem)
    return hmem


def set_clipboard_files(paths) -> None:
    """Copy files to the Windows clipboard, as Ctrl+C in Explorer does.

    Chats and mail programs then paste all of them at once. Text cannot travel
    along: browsers drop it when the clipboard holds files. Another program
    may hold the clipboard for a moment, so opening it is retried briefly.
    """
    blocks = (
        (CF_HDROP, dropped_files_block(paths)),
        (_user32.RegisterClipboardFormatW("Preferred DropEffect"), struct.pack("<I", _DROPEFFECT_COPY)),
    )
    for attempt in range(10):
        if _user32.OpenClipboard(0):
            break
        if attempt == 9:
            raise ctypes.WinError()
        time.sleep(0.05)
    try:
        _user32.EmptyClipboard()
        for kind, data in blocks:
            if not _user32.SetClipboardData(kind, _clipboard_memory(data)):
                raise ctypes.WinError()
    finally:
        _user32.CloseClipboard()


def key_for_label(metas, label: str) -> str:
    for m in metas:
        if m.label == label:
            return m.key
    return metas[0].key


def label_for(metas, key: str) -> str:
    for m in metas:
        if m.key == key:
            return m.label
    return metas[0].label


def msg(key: str, **params) -> dict:
    """Build a locale-agnostic message payload.

    The backend never translates: it emits an i18n key plus substitution
    parameters, and the frontend dictionaries (frontend/src/lib/i18n/) own
    every human-readable string.
    """
    return {"key": key, "params": params}


class BatchFileError(Exception):
    """Carry a locale-agnostic message payload for one failed batch file."""

    def __init__(self, payload: dict) -> None:
        super().__init__(payload.get("key", "error.unexpected"))
        self.payload = payload


class TranscriptionCancelled(Exception):
    """Internal cooperative stop signal for a transcription worker."""


# Windows device names that are invalid as any filename component even with
# an extension (CON, PRN, AUX, NUL, COM1-9, LPT1-9). Batch stems come from
# user filenames, so unlike ``meeting_<timestamp>`` stems they can collide.
_WINDOWS_RESERVED_STEMS = frozenset(
    {"con", "prn", "aux", "nul"}
    | {f"com{i}" for i in range(1, 10)}
    | {f"lpt{i}" for i in range(1, 10)}
)


def sanitize_batch_stem(name: str) -> str:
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


def model_values(engine_key: str) -> list[str]:
    if engine_key == "nemotron":
        import live_model_manager

        return [
            item.id for item in live_model_manager.LIVE_MODEL_CATALOG if item.streaming
        ]
    if engine_key == "native":
        from live_model_manager import native_model_ids

        return native_model_ids()
    from config import GROQ_MODELS, WHISPER_MODELS

    return list(GROQ_MODELS if engine_key == "groq" else WHISPER_MODELS)


def device_identity(device) -> Optional[dict]:
    if device is None:
        return None
    return {"name": device.name, "hostapi": device.hostapi}


def dbfs(rms: float) -> float:
    """Convert linear RMS to dBFS while keeping JSON payloads finite."""
    if rms <= 0.0:
        return -120.0
    return max(-120.0, 20.0 * math.log10(rms))


def level_from_rms(rms: float) -> float:
    """Map -60..-10 dBFS logarithmically onto the UI's 0..1 meter."""
    return min(1.0, max(0.0, (dbfs(rms) + 60.0) / 50.0))


def recordings_storage_state(recordings_dir=None, storage_limit_bytes=None) -> dict:
    """Return storage usage for supported source audio in ``recordings/``.

    Defaults come from ``config`` at call time (not import time) so tests can
    keep patching ``RECORDINGS_DIR`` / ``RECORDINGS_STORAGE_LIMIT_BYTES`` on
    the root bridge module and still affect the computation.
    """
    if recordings_dir is None:
        from config import RECORDINGS_DIR as recordings_dir  # noqa: N806
    if storage_limit_bytes is None:
        from config import RECORDINGS_STORAGE_LIMIT_BYTES as storage_limit_bytes  # noqa: N806
    total = 0
    count = 0
    try:
        from audio.io import source_audio_files

        paths = source_audio_files(recordings_dir)
        # Experimental capture spools consume real disk space as well. They
        # remain outside source-audio cleanup until explicitly recovered.
        spool_root = recordings_dir / ".capture"
        if spool_root.is_dir():
            paths.extend(path for path in spool_root.glob("*/*") if path.is_file())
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
    limit = storage_limit_bytes
    return {
        "bytes": total,
        "limit_bytes": limit,
        "ratio": total / limit if limit else 0.0,
        "over_limit": total > limit,
        "count": count,
        "path": str(recordings_dir.resolve()),
    }


def draft_language_hint(draft: list) -> str | None:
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


def stream_health(stream, elapsed: float) -> dict:
    """Read RMS metadata and take a reference to the latest owned block."""
    with stream.lock:
        chunks = stream.chunks
        count = len(chunks)
        latest = chunks[-1] if count else None
        latest_rms = float(latest.rms) if count else 0.0
        latest_samples = None
        if count:
            try:
                latest_samples = getattr(latest, "samples", None)
            except OSError:
                # The Rust recorder reads its blocks back from disk. The meter
                # runs on the clock that also notices a failed capture, so an
                # unreadable block may cost a picture, never the clock.
                log.debug("level meter: latest block is unreadable", exc_info=True)
        last_chunk_end = float(latest.t_end) if count else 0.0
        cutoff = max(0.0, elapsed - QUIET_SIGNAL_GRACE_SECONDS)
        loudest_since = getattr(chunks, "loudest_since", None)
        if loudest_since is not None:
            # The Rust recorder's blocks are on disk: one read, not thousands.
            recent_peak = loudest_since(cutoff)
        else:
            recent_peak = 0.0
            for chunk in reversed(chunks):
                if chunk.t_end < cutoff:
                    break
                recent_peak = max(recent_peak, float(chunk.rms))
        peak_rms = float(stream.peak_rms)
        duration = float(stream.duration or elapsed)
        gap_seconds = float(getattr(stream, "gap_seconds", 0.0) or 0.0)
        gaps = int(getattr(stream, "gaps", 0) or 0)
        overflows = int(getattr(stream, "overflows", 0) or 0)

    if count == 0 and elapsed >= MISSING_CALLBACK_GRACE_SECONDS:
        state = "missing"
        message = msg("recorder.noData")
    elif elapsed >= QUIET_SIGNAL_GRACE_SECONDS and dbfs(recent_peak) < QUIET_SIGNAL_DBFS:
        state = "silent"
        message = msg("recorder.weakSignal")
    else:
        state = "ok"
        message = (
            msg("recorder.recording")
            if count
            else msg("recorder.pressToRecord")
        )

    # Do the FFT on the clock thread, outside the capture lock. An idle
    # loopback stops sending blocks: retire its last note independently of
    # the historical RMS and the missing-device warning thresholds.
    level = level_from_rms(latest_rms)
    spectrum = None
    if elapsed - last_chunk_end > 0.35:
        spectrum = []
    elif level and latest_samples is not None:
        spectrum = meter_spectrum(latest_samples, getattr(stream, "sample_rate", 0))

    return {
        "level": level,
        "spectrum": spectrum,
        "state": state,
        "message": message,
        "chunks": count,
        "rms_dbfs": round(dbfs(latest_rms), 1),
        "peak_dbfs": round(dbfs(peak_rms), 1),
        "duration": round(duration, 3),
        "last_chunk_end": round(last_chunk_end, 3),
        # Audio lost mid-recording and restored as gaps by the capture
        # resync; the tail after the last chunk is ``duration - last_chunk_end``.
        "gap_seconds": round(gap_seconds, 3),
        "gaps": gaps,
        "overflows": overflows,
        "device": stream.device.name,
    }

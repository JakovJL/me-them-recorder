"""Web bridge: a pywebview js_api that ports the former App GUI logic.

No tkinter. State/events are pushed onto self._events (queue.Queue) and
drained by poll(), which the frontend calls on a timer. The transcription
worker and generation-token guard are preserved from the old App class.
"""
from __future__ import annotations

from analysis.interview_prompts import format_catalog as _interview_format_catalog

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
    STREAMING_ENGINE_KEYS,
    capture_mode,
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
from settings import (
    Settings,
    load,
    load_recent_questions,
    record_recent_question,
    save,
)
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
from analysis.interview import default_profile as _interview_default_profile
from audio.sound_check import SoundCheck  # noqa: F401

log = logging.getLogger(__name__)

# --- shared helpers moved to gui/webapi/_common.py (re-exported verbatim) ----
# Helper aliases and constants stay reachable as module globals (patched names
# included) so tests can keep importing and patching them on the root module;
# method bodies read those globals at call time, so a patch takes effect.
from gui.webapi._common import (  # noqa: E402
    DeviceChoice,
    TranscriptionCancelled,
    BatchFileError,
    dbfs,
    device_identity,
    draft_language_hint,
    key_for_label,
    label_for,
    level_from_rms,
    model_values,
    sanitize_batch_stem,
    stream_health,
)
from gui.webapi._common import (  # noqa: E402,F401
    CAPTURE_STALL_WARNING_SECONDS as capture_stall_warning_seconds,
    CAPTURE_TIMELINE_LOG_SECONDS,
    CF_UNICODETEXT,
    EMPTY_SIGNAL_DBFS as empty_signal_dbfs,
    EXIT_ANALYSIS_WAIT_SECONDS as exit_analysis_wait_seconds,
    GMEM_MOVEABLE,
    MAX_BATCH_FILES as max_batch_files,
    MAX_MEETING_TITLE_CHARS as max_meeting_title_chars,
    MAX_SPEAKER_LIMIT as max_speaker_limit,
    MAX_SPEAKER_NAME_CHARS as max_speaker_name_chars,
    MIN_SPEAKER_LIMIT as min_speaker_limit,
    MISSING_CALLBACK_GRACE_SECONDS as missing_callback_grace_seconds,
    POLL_MS as poll_ms,
    QUIET_SIGNAL_DBFS as quiet_signal_dbfs,
    QUIET_SIGNAL_GRACE_SECONDS as quiet_signal_grace_seconds,
    _ANALYSIS_PHASE_EMIT_INTERVAL as analysis_phase_emit_interval,
    _ANALYSIS_REASONING_WINDOW_CHARS as analysis_reasoning_window_chars,
    _IMPORT_AUDIO_EXTS as import_audio_exts,
    _IMPORT_DIALOG_FILTER as import_dialog_filter,
)
from gui.webapi._common import msg as _msg  # noqa: E402,F401
from gui.webapi._common import msg as msg  # noqa: E402,F401
from gui.webapi._common import set_clipboard_text as set_clipboard  # noqa: E402,F401
from gui.webapi._common import set_clipboard_text as _set_clipboard  # noqa: E402,F401
from gui.webapi._common import draft_language_hint as _draft_language_hint  # noqa: E402,F401
from gui.webapi._common import recordings_storage_state as _recordings_storage_state_impl  # noqa: E402,F401


def _recordings_storage_state() -> dict:
    """Storage gauge over the root module's (patchable) config values."""
    return _recordings_storage_state_impl(
        recordings_dir=RECORDINGS_DIR,
        storage_limit_bytes=RECORDINGS_STORAGE_LIMIT_BYTES,
    )
from gui.webapi._common import stream_health as _stream_health  # noqa: E402,F401
from gui.webapi._common import label_for as _label_for  # noqa: E402,F401
from gui.webapi._common import key_for_label as _key_for_label  # noqa: E402,F401
from gui.webapi._common import device_identity as _device_identity  # noqa: E402,F401
from gui.webapi._common import model_values as _model_values  # noqa: E402,F401
from gui.webapi._common import sanitize_batch_stem as _sanitize_batch_stem  # noqa: E402,F401
from gui.webapi._common import TranscriptionCancelled as _TranscriptionCancelled  # noqa: E402,F401
from gui.webapi._common import BatchFileError as _BatchFileError  # noqa: E402,F401
from gui.webapi.admission import Action, AdmissionMixin  # noqa: E402,F401
from gui.webapi.deferred_passes import DeferredPassMixin, PassRefused  # noqa: E402,F401
from gui.webapi.history import HistoryMixin  # noqa: E402,F401
from gui.webapi.updates import UpdatesMixin  # noqa: E402,F401
from gui.webapi.models import ModelsMixin  # noqa: E402,F401
from gui.webapi.glossary import GlossaryMixin  # noqa: E402,F401
from gui.webapi.settings import SettingsMixin  # noqa: E402,F401
from gui.webapi.analysis import AnalysisMixin  # noqa: E402,F401
from gui.webapi.interview import InterviewMixin  # noqa: E402,F401
from gui.webapi.ghost import GhostMixin  # noqa: E402,F401
from gui.webapi.logs import LogsMixin  # noqa: E402,F401
from gui.webapi.recording_saves import RecordingSavesMixin  # noqa: E402,F401
from gui.webapi.recording_context import RecordingContextMixin  # noqa: E402,F401
from gui.webapi.audio_devices import AudioDevicesMixin  # noqa: E402,F401
from gui.webapi.sound_check import SoundCheckMixin  # noqa: E402,F401
from gui.webapi.meet_auto import MeetAutoMixin  # noqa: E402,F401
from gui.webapi.share import ShareMixin  # noqa: E402,F401

transcription_control_events = frozenset(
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
        "analysis_saved",
        "analysis_job",
        "question_job",
        "question_state",
        "question_progress",
        "question_error",
        "question_done",
        "question_delta",
        "question_reset",
        "question_restore",
        "meeting_history",
        "meeting_loaded",
        "update",
        "interview_session",
        "interview_delta",
        "interview_question",
        "ghost_state",
        "ghost_action",
        "recording_saves",
        "admission",
        "deferred_passes",
        "results_on_old_text",
        "notice",
        "transcription_stalled",
    }
)
_TRANSCRIPTION_CONTROL_EVENTS = transcription_control_events  # compat alias
# A pass that sends nothing (no progress, stage or result) for this long is
# reported as possibly stuck; the user may wait or cancel (admission stage 6,
# UNHANDLED_USE_CASES 1.4). Diarization and model loading emit no progress,
# so the report only informs: nothing is cancelled automatically.
_STALL_SECONDS = 300.0
_STALL_CHECK_SECONDS = 15.0
# The watchdog's own thread class, bound at import: tests swap
# ``threading.Thread`` to run pass workers by hand, and the watchdog must not
# take a worker's place there.
_WatchdogThread = threading.Thread

def _exception_msg(exc: Exception) -> dict:
    """Map known provider failures to stable keys, preserving unknown detail."""
    message_key = getattr(exc, "message_key", None)
    if isinstance(message_key, str) and message_key:
        return _msg(message_key)
    message = str(exc) or type(exc).__name__
    if "Free model training" in message or "data policy" in message.lower():
        return _msg("error.openrouterPrivacyPolicy")
    return _msg("error.unexpected", message=message)


# --- patch seams: tests patch these names on the ROOT module -----------------
# Method bodies call the module-level helper aliases (``msg``, ``poll_ms``,
# ``MODELS_CACHE``, ``save``, ...) directly, so a monkeypatch on
# ``gui.web_api.<name>`` is read at call time without touching the instance.


@dataclass(frozen=True)
class _BatchContext:
    """Admission-time snapshot of the settings one batch run keeps.

    A batch outlives the settings that admitted it: the user can switch
    engine/model/language, edit the glossary, or toggle auto-apply while
    files are still queued, so every file — decode, prompt, display names,
    canonical auto-apply, audio retention and provenance — must run with
    the values captured when the import started (BUG-012).
    ``glossary_entries`` is the deep-copied combined canonical list the
    frozen prompt was built from.
    """

    engine: str
    model: str
    language: str
    glossary_prompt: str
    glossary_entries: list
    glossary_auto_apply: bool
    me_name: str
    them_name: str
    delete_wav: bool


class WebApi(
    AdmissionMixin,
    DeferredPassMixin,
    HistoryMixin,
    UpdatesMixin,
    ModelsMixin,
    GlossaryMixin,
    SettingsMixin,
    AnalysisMixin,
    InterviewMixin,
    GhostMixin,
    LogsMixin,
    RecordingSavesMixin,
    RecordingContextMixin,
    SoundCheckMixin,
    AudioDevicesMixin,
    MeetAutoMixin,
    ShareMixin,
):
    def __init__(self, settings: Optional[Settings] = None) -> None:
        self.settings = settings or load()
        # Seed the runtime device preference before any model prewarm so the
        # first engine load already targets the right runtime variant.
        runtime_manager.set_preferred_device(self.settings.local_device)
        self.session = None
        self._closing = False
        self._tray_controller = None
        self._placement = None
        # Live window state: the window starts windowed; the host attaches the
        # work-area expander once shown and applies the persisted setting.
        self._fullscreen = False
        self._hotkey_mgr = None
        self._ghost_window = None
        self._ghost_lock = threading.RLock()
        self._events: queue.Queue = queue.Queue()
        self._recording_start_lock = threading.Lock()
        self._recording_stop_lock = threading.Lock()
        self._saving_recording = False
        self._recording_saves_lock = threading.Lock()
        self._recording_saves = {}
        self._openrouter_models_cache: Optional[list[dict]] = None
        # Catalogue is served from cache for this long before a refresh hits the
        # network. ``list_openrouter_models`` runs on the bridge thread and would
        # otherwise block the UI for up to 15 s on every settings reopen.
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
        # Whether the summary currently shown in the workspace is already on
        # disk (autosaved fresh result, manual save, or a loaded meeting).
        # Drives the frontend's disabled "nothing to save" state.
        self._analysis_saved = False
        self._analysis_thread: Optional[threading.Thread] = None
        self._exit_finalizing = False
        self._exit_confirm_pending = False
        self._asking_question = False
        # The transcript Q&A job itself (not a live-drawer question), tracked
        # apart from the workspace's question_state like ``_analyzing``.
        self._question_job_active = False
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
        # --- interview session (one Call recording = one session) ----
        # Dedicated slot: own lock/epoch/cancel so a suggestion never mixes
        # with workspace Q&A. The mixin keeps these usable even when a test
        # builds the bridge via ``__new__`` (see ``_interview_ensure``).
        self._interview_lock = threading.RLock()
        self._interview_job_gen = 0
        self._interview_cancel = threading.Event()
        self._interview_thread: Optional[threading.Thread] = None
        self._interview_session_id = ""
        self._interview_stem = ""
        self._interview_active = False
        self._interview_profile = _interview_default_profile()
        self._interview_question = ""
        self._interview_submitted_question = ""
        self._interview_job_id = 0
        self._interview_draft = {"answer": "", "details": ""}
        self._interview_history: list[dict] = []
        self._interview_error = ""
        self._interview_save_error = ""
        self._interview_state = "idle"
        self._interview_segments: list = []
        self._interview_retry = None
        self._interview_last_save_at = 0.0
        self._interview_last_delta_at = 0.0
        self._interview_entry_seq = 0
        self._interview_dirty = False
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
        # True when a re-transcription (Improve / Transcribe again) replaced
        # the text of an existing transcript. The next transcript save also
        # removes the saved Q&A thread, whose answers cite the old text
        # (owner decision 2026-11-27, BUG-094). Reset whenever the workspace
        # switches meetings.
        self._transcript_replaced = False
        self._them_name: str = ""
        # Pending per-meeting title. Ephemeral like ``them_name``/glossary: it
        # survives into the next transcription, is persisted with the final
        # transcript (auto-save or manual save), and clears through the
        # ``meeting_context`` event once the meeting has actually been saved.
        self._meeting_title: str = ""
        # Stem of a saved meeting currently open in the workspace, or None.
        # Workspace edits use this saved target; a new capture/import clears
        # it. The Recorder's next-capture form has independent ownership.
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
        self._sound_check: SoundCheck | None = None
        self._capture_envelope: dict | None = None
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
        self._cerebras_key: str = tok.get("CEREBRAS_API_KEY", "") or ""
        self._populate_devices()
        self._restore_last_recording()
        self._prewarm_at_startup()
        # Meet auto-record watches only while switched on (MEET-001).
        self._meet_startup()
        # Meeting folders wait for the page's labels (configure_share_labels).
        self._share_ensure()
        if updater.updates_supported():
            updater.cleanup_old_downloads()
            if (
                self.settings.automatic_update_checks
                and updater.automatic_check_due(
                    self.settings.last_update_check_at, time.time()
                )
            ):
                self._start_update_check(manual=False)
        # Count this launch: the settings writer refuses to let a brand-new
        # snapshot (launch 1) overwrite a lived-in settings.json.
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
            "meetings_folder": self.settings.meetings_folder,
            "meetings_folder_auto": self.settings.meetings_folder_auto,
            "auto_save_transcript": self.settings.auto_save_transcript,
            "auto_save_analysis": self.settings.auto_save_analysis,
            "glossary_auto_apply": self.settings.glossary_auto_apply,
            "analysis_reasoning": self.settings.analysis_reasoning,
            "theme": self.settings.theme,
            "theme_style": self.settings.theme_style,
            "animations": self.settings.animations,
            "window_fullscreen": self.settings.window_fullscreen,
            "sound_notifications": self.settings.sound_notifications,
            "sound_summary": self.settings.sound_summary,
            "sound_transcription": self.settings.sound_transcription,
            "sound_qa": self.settings.sound_qa,
            "sound_volume": self.settings.sound_volume,
            "sound_summary_variant": self.settings.sound_summary_variant,
            "sound_transcription_variant": self.settings.sound_transcription_variant,
            "sound_qa_variant": self.settings.sound_qa_variant,
            "live_transcription": self.settings.live_transcription,
            "live_transcription_method": self.settings.live_transcription_method,
            "live_streaming_model": self.settings.live_streaming_model,
            "native_model": self.settings.native_model,
            "local_engine": self.settings.local_engine,
            "live_chunk_seconds": self.settings.live_chunk_seconds,
            "post_stop_transcription": self.settings.post_stop_transcription,
            "global_hotkey_start": self.settings.global_hotkey_start,
            "global_hotkey_stop": self.settings.global_hotkey_stop,
            "recent_questions": load_recent_questions(),
            "automatic_update_checks": self.settings.automatic_update_checks,
            "local_device": self.settings.local_device,
            "contact": {
                "name": CONTACT_NAME,
                "telegram": CONTACT_TELEGRAM,
                "email": CONTACT_EMAIL,
            },
            "mode_values": [m.key for m in MODES],
            "engine_values": [e.key for e in ENGINES],
            "model_values": model_values(self.settings.engine),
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
            "cerebras_model": self.settings.cerebras_model,
            "cerebras_reasoning_effort": self.settings.cerebras_reasoning_effort,
            "analysis_focus": self.settings.analysis_focus,
            "custom_api_base_url": self.settings.custom_api_base_url,
            "custom_api_model": self.settings.custom_api_model,
            "custom_api_profiles": self._custom_profiles_snapshot(),
            "custom_api_active_id": self.settings.custom_api_active_id,
            "openrouter_allow_data_collection": (
                self.settings.openrouter_allow_data_collection
            ),
            "analysis_state": self._analysis_state,
            "analysis_error": self._analysis_error,
            "analysis": self._last_analysis,
            "analysis_saved": getattr(self, "_analysis_saved", False),
            "admission": self._admission_payload(),
            "deferred_passes": self._deferred_snapshot(),
            "results_on_old_text": bool(self._results_on_old_text),
            "transcription_stalled": self._stall_payload(),
            "analysis_job_running": bool(getattr(self, "_analyzing", False)),
            "question_job_running": bool(getattr(self, "_question_job_active", False)),
            "question_state": self._question_state,
            "question_error": self._question_error,
            "question_history": self._question_history,
            "capture_warning": self._capture_warning,
            "storage": _recordings_storage_state(),
            "meeting_history": self._meeting_history(),
            "update": self._update_snapshot(),
            "models_state": self._models_snapshot(),
            "local_setup": self.get_local_setup_plan(),
            "record_readiness": self.get_record_readiness(),
            "key_presence": self._key_presence(),
            "glossary": list(self.settings.glossary),
            "glossary_templates": self._templates_snapshot(),
            "meeting_glossary": list(getattr(self, "_meeting_glossary", [])),
            "me_name": self.settings.me_name,
            "interview_enabled": bool(self.settings.interview_enabled),
            "interview_profile": copy.deepcopy(self.settings.interview_profile)
            if isinstance(self.settings.interview_profile, dict)
            else _interview_default_profile(),
            "interview_style_templates": copy.deepcopy(
                getattr(self.settings, "interview_style_templates", []) or []
            ),
            "interview_answer_formats": copy.deepcopy(
                getattr(self.settings, "interview_answer_formats", []) or []
            ),
            "interview_answer_presets": _interview_format_catalog(),
            "interview_knowledge_dir": getattr(self.settings, "interview_knowledge_dir", ""),
            **{
                key: value for key, value in self._interview_profiles_state().items()
                if key in ("interview_profiles", "interview_active_profile", "interview_check_questions")
            },
            "interview_session": self._interview_initial_snapshot(),
            "interview_ghost_state": self.get_interview_ghost_state(),
            "recording_saves": self._recording_saves_snapshot(),
            "recording_context": self.get_recording_context(),
            "streaming_engine_values": list(STREAMING_ENGINE_KEYS),
            **self._ghost_settings_snapshot(),
        }

    # ---------------------------------------------------------- updates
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
        refusal = self._admission_refusal(Action.IMPROVE_TRANSCRIPT)
        if refusal is not None:
            return refusal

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
            return {"ok": False, "error": msg("error.invalidImproveEngine")}
        effective_engine = engine_override or self.settings.engine
        if effective_engine == "nemotron" and with_diarization:
            # The offline replay cannot split one mixed track: refuse before
            # starting instead of claiming a speaker-separated improvement.
            return {"ok": False, "error": msg("error.nemotronNoDiarization")}
        model_override = (
            str(model).strip() if model is not None else ""
        ) or None
        if model_override is not None or engine_override is not None:
            chosen = engine_override or self.settings.engine
            values = model_values(chosen)
            candidate = model_override or self._current_model_for(chosen)
            if candidate not in values:
                return {"ok": False, "error": msg("error.unknownModel")}
            model_override = candidate
        if (engine_override or self.settings.engine) == "groq" and not getattr(
            self, "_groq_key", ""
        ):
            # No existing locale-agnostic missing-key payload fits (the Groq
            # engine path only fails asynchronously via probe_cloud with a
            # raw reason string), so this refuses synchronously with its own
            # key instead of starting a pass that is guaranteed to error.
            return {"ok": False, "error": msg("error.groqKeyMissing")}

        mode = str(glossary_mode or "meeting")
        if mode not in {"none", "meeting", "template"}:
            return {"ok": False, "error": msg("error.invalidGlossaryMode")}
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
                return {"ok": False, "error": msg("error.templateNotFound")}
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
            return {"ok": False, "error": msg("error.retranscribeNoAudio")}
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
            kind="improve",
        )
        if not started:
            return {"ok": False, "error": msg("error.transcriptionStartFailed")}
        return {"ok": True}

    def set_them_name(self, name: object) -> dict:
        """Store the per-meeting display name for the "them" speaker.

        Compatibility setter for workspace/pipeline metadata, accepted during
        capture. The Recorder uses ``set_recording_context`` instead; the
        workspace header targets its stem with ``set_workspace_context``.

        While a saved meeting is open in the workspace (``_loaded_stem``) the
        name is persisted into that meeting instead: every Call-mode "them"
        role segment is renamed and the .txt/.json pair is rewritten, so the
        change survives and shows up in meeting history.
        """
        clean_name = str(name or "").strip()
        if len(clean_name) > max_speaker_name_chars:
            return {"ok": False, "error": msg("error.themNameTooLong")}
        if self._loaded_meeting_active():
            return self._apply_loaded_them_name(self._loaded_stem, clean_name)
        self._them_name = clean_name
        self._sync_legacy_recording_field("them_name", clean_name)
        return {"ok": True, "them_name": self._them_name}

    def set_meeting_title(self, value: object) -> dict:
        """Store the pending per-meeting title.

        Ephemeral meeting context, same lifecycle as ``them_name``: editable
        before and during recording, persisted with the final transcript
        (auto-save and manual save), and cleared once the meeting is saved.

        While a saved meeting is open in the workspace the title is persisted
        straight to that meeting's ``.meta.json`` (the same store
        ``rename_meeting`` writes). New UI callers use explicit recording or
        workspace ownership rather than relying on this compatibility route.
        """
        title = str(value or "").strip()
        if len(title) > max_meeting_title_chars:
            return {"ok": False, "error": msg("error.meetingTitleTooLong")}
        # The whole decision runs under the state lock so it cannot straddle
        # a commit boundary (F1, BUG-001b): checking "loaded" outside the
        # lock let a take running on another thread flip the workspace to
        # loaded between the check and the RAM write, stranding the
        # keystroke in the pending buffer for the NEXT recording; and an
        # unlocked write could land between the take's read and its clear,
        # getting silently wiped. Holding the same lock makes both windows
        # impossible: the setter either precedes the take (consumed by it)
        # or follows it (the workspace is already loaded; persisted to
        # meta straight away).
        with self._transcribe_state_lock:
            if self._loaded_meeting_active():
                return self._save_loaded_meeting_title(self._loaded_stem, title)
            self._meeting_title = title
            self._sync_legacy_recording_field("meeting_title", title)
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

    def _apply_loaded_them_name(self, stem: str, name: str, *, expected_stem: str | None = None) -> dict:
        """Persist a renamed "them" speaker into the open saved Call meeting.

        Rewrites the .txt/.json pair under the meeting's own stem so the
        rename survives and is reflected in history. ``me`` role segments are
        left untouched (the local name is global settings, not per-meeting).
        Refused while the loaded meeting is still a draft: the rewrite would
        strip the ``draft`` marker from disk and unlock destructive actions
        (source-audio cleanup, save) that drafts must keep blocked.
        """
        if getattr(self, "_last_transcript_is_draft", False):
            return {"ok": False, "error": msg("error.draftNotFinal")}
        with self._transcribe_state_lock:
            if expected_stem is not None:
                if not self._workspace_context_matches(expected_stem):
                    return {"ok": False, "stale": True}
                if not self._loaded_meeting_active():
                    self._them_name = name
                    return {"ok": True, "them_name": name}
            segments = getattr(self, "_last_segments", None)
            if not segments:
                return {"ok": False, "error": msg("error.noDataToSave")}
            them_segments = [
                segment for segment in segments
                if getattr(segment, "speaker", None) == "them"
                and not getattr(segment, "speaker_id", None)
            ]
            if not them_segments:
                if any(getattr(segment, "speaker_id", None) for segment in segments):
                    return {"ok": True, "them_name": ""}
                # A one-sided Call has no identity that can carry this name.
                # Refuse honestly instead of acknowledging a discarded edit.
                return {
                    "ok": False, "them_name": "",
                    "error": msg("error.noSegmentsRemap"),
                }
            current = str(them_segments[0].speaker_name or "")
            if current == name:
                # Idempotent echo: the sidebar re-sends the value it just
                # received from ``meeting_context``; nothing changed.
                return {"ok": True, "them_name": name}
            previous_names = [segment.speaker_name for segment in them_segments]
            for segment in them_segments:
                segment.speaker_name = name or None
            try:
                from config import OUTPUT_DIR
                from output import write_both

                with self._output_guard():
                    write_both(segments, stem=stem, out_dir=OUTPUT_DIR)
            except Exception as exc:  # noqa: BLE001
                for segment, previous_name in zip(them_segments, previous_names):
                    segment.speaker_name = previous_name
                return {
                    "ok": False,
                    "error": msg("error.unexpected", message=str(exc)),
                    "them_name": current,
                }
            self._sync_speaker_name_snapshots(them_name=name)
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
                "error": msg("error.unexpected", message=str(exc)),
                "meeting_title": current,
            }
        self._emit_meeting_history()
        return {"ok": True, "meeting_title": title}

    def _mark_saved_meeting_loaded(
        self, stem: str, generation: int | None = None
    ) -> bool:
        """Consume the pending title onto ``stem`` and open it as workspace.

        Called right after a stop-commit/manual save wrote the transcript:
        the finished meeting now *is* the workspace, so later title edits
        must persist into its ``.meta.json`` via
        ``_save_loaded_meeting_title`` instead of leaking into the pending
        buffer of the next recording (BUG-001). The take and the writer
        (``set_meeting_title``) coordinate on ``_transcribe_state_lock``,
        so a title keystroke from the bridge thread either precedes the
        take (persisted here) or lands after the workspace is already
        loaded (persisted straight to meta); the read-then-clear window
        that silently dropped keystrokes is gone (BUG-001b).
        """
        if not self._transcription_generation_current(generation):
            return False
        with self._transcribe_state_lock:
            return self._take_pending_title_locked(stem)

    def _take_pending_title_locked(self, stem: str) -> bool:
        """Persist and clear the pending title; ``_transcribe_state_lock``
        must already be held by the caller (F1/F5).

        Sharing the caller's critical section matters twice: the pending
        writer (``set_meeting_title``) blocks on the same lock, so the
        clear can never wipe a keystroke that landed mid-take; and the
        final auto-save takes the title inside the very lock section that
        wrote the transcript, so a cancel bumping the generation between
        the write and the take cannot strand the typed name anymore.
        """
        from output import save_meeting_title

        pending = getattr(self, "_meeting_title", "")
        saved = False
        if pending:
            try:
                save_meeting_title(stem, pending)
            except (OSError, ValueError) as exc:
                log.warning("commit meeting title failed: %s", exc)
            else:
                self._meeting_title = ""
                saved = True
        if stem:
            self._loaded_stem = stem
        return saved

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

    def _sync_speaker_name_snapshots(
        self, *, names: dict[str, str] | None = None, them_name: str | None = None
    ) -> None:
        """Carry an accepted name edit into raw text and glossary Undo copies.

        Only display names change: Undo can still restore the original words
        without restoring obsolete speaker names.
        """
        snapshots = [getattr(self, "_last_segments_raw", [])]
        undo = getattr(self, "_template_apply_undo", None)
        if isinstance(undo, dict):
            snapshots.extend([undo.get("segments", []), undo.get("raw_segments", [])])
        for segments in snapshots:
            if names is not None:
                self._apply_speaker_name_map(segments, names)
            else:
                for segment in segments:
                    if segment.speaker == "them" and not segment.speaker_id:
                        segment.speaker_name = them_name or None

    def _apply_role_display_names(
        self,
        segments: list,
        *,
        preserve_existing: bool = False,
        them_name: str | None = None,
        me_name: str | None = None,
    ) -> None:
        """Apply Call-mode me/them names without touching Room speaker ids.

        ``them_name``/``me_name`` override the live workspace/settings values
        so the batch driver can stamp the names frozen at its admission.
        """
        from diarize.assign import apply_display_names

        role_segments = [
            segment for segment in segments
            if not getattr(segment, "speaker_id", None)
        ]
        apply_display_names(
            role_segments,
            self.settings.me_name if me_name is None else str(me_name or ""),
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
        if not self._admit(Action.SPEAKER_NAMES).ok:
            return {"ok": False, "error": msg("warn.settingsLocked")}
        if getattr(self, "_last_transcript_is_draft", False):
            return {"ok": False, "error": msg("error.draftNotFinal")}
        if not getattr(self, "_last_segments", None):
            return {"ok": False, "error": msg("error.noDataToSave")}

        if not isinstance(names, dict):
            return {"ok": False, "error": msg("error.invalidSpeakerNames")}

        # The transcription worker swaps ``_last_segments`` under this same
        # lock; hold it for the whole read-modify-write so a save landing on a
        # just-replaced list cannot drop the names (or persist a stale
        # transcript over the fresh one).
        with self._transcribe_state_lock:
            self._ensure_speaker_ids(self._last_segments)
            speaker_ids = list(self._speaker_name_map(self._last_segments))
            if not speaker_ids:
                return {"ok": False, "error": msg("error.noSegmentsRemap")}
            clean_names = {
                speaker_id: str(names.get(speaker_id) or "").strip()
                for speaker_id in speaker_ids
            }
            if any(
                len(name) > max_speaker_name_chars for name in clean_names.values()
            ):
                return {"ok": False, "error": msg("error.speakerNameTooLong")}

            stem = self._last_stem
            if not stem:
                # Never rewrite transcript files under a made-up stem
                # (BUG-002: the "meeting" fallback wrote orphans).
                return {"ok": False, "error": msg("error.noDataToSave")}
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
                return {"ok": False, "error": msg("error.unexpected", message=str(exc))}

            self._sync_speaker_name_snapshots(names=clean_names)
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
        if len(name) > max_speaker_name_chars:
            return {"ok": False, "error": msg("error.speakerNameTooLong")}
        self.settings.me_name = name
        if not self._persist_settings():
            return {"ok": False, "error": msg("warn.settingsSaveFailed")}
        self._put("settings", {"me_name": name})
        return {"ok": True, "me_name": name}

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
        # Only a recording with a saved transcript (final or recovery draft)
        # may come back as the workspace audio (BUG-002c): the previous
        # newest-wav rule attached throwaway recordings - with no transcript
        # at all - to the sidebar as "foreign audio" after every launch.
        # An un-transcribed recording becomes reachable from the sidebar
        # once its transcript exists.
        me_files = [
            path for path in me_files
            if (OUTPUT_DIR / f"{path.stem[:-3]}.json").exists()
            or (OUTPUT_DIR / f"{path.stem[:-3]}.txt").exists()
        ]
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
        # The persisted mode (when the meeting has one) is the fact; the
        # wav-layout guess above stays the legacy fallback.
        from output import load_recording_mode

        persisted_mode = load_recording_mode(stem, out_dir=OUTPUT_DIR)
        if persisted_mode:
            self._last_mode = persisted_mode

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
        if not min_speaker_limit <= limit <= max_speaker_limit:
            raise ValueError("speaker limit is outside the supported range")
        return limit

    def _keep_interrupted_meeting(self, stem: str) -> None:
        """Leave an interrupted meeting in history as at least a draft.

        The quick text was saved before the pass started; when there was none
        (no live text), the audio-only meeting becomes an empty draft, as an
        Interview Stop does, so it stays listed and can be transcribed later.
        """
        if not stem or stem in getattr(self, "_ephemeral_stems", set()):
            return
        from output import save_transcription_metadata, write_both

        try:
            with self._transcribe_state_lock, self._output_guard():
                if (OUTPUT_DIR / f"{stem}.json").exists():
                    return
                write_both(list(self._last_segments or []), stem, out_dir=OUTPUT_DIR, draft=True)
                save_transcription_metadata(
                    stem, "unknown", "", "", self.settings.language, OUTPUT_DIR,
                    engine=str(getattr(self, "_last_transcription_engine", "") or ""),
                    mode=str(getattr(self, "_last_mode", "") or ""),
                    stamp_saved_at=True,
                )
        except Exception:  # noqa: BLE001 - the audio stays on disk for a manual Transcribe
            log.exception("could not keep the interrupted meeting %s as a draft", stem)
            return
        self._emit_meeting_history()

    def start_recording(self, max_speakers: object = None) -> dict:
        start_lock = getattr(self, "_recording_start_lock", None)
        if start_lock is None:
            # Compatibility for focused tests that construct WebApi via
            # ``__new__`` instead of running the full initializer.
            start_lock = self._recording_start_lock = threading.Lock()
        if not start_lock.acquire(blocking=False):
            return {"ok": False, "error": msg("error.recordingInProgress")}
        try:
            # REC-006: a Start never waits for the previous meeting's final
            # pass or a deferred pass; they finish after this recording.
            if self._admit(Action.START_RECORDING).defers:
                refusal = self._defer_running_passes()
                if refusal is not None:
                    return refusal
            return self._start_recording(max_speakers)
        finally:
            start_lock.release()

    def _recording_preflight(self, *, validate: bool = True) -> Optional[tuple[str, dict]]:
        """Why the selected flow cannot record and transcribe, or None.

        Start refuses with the returned response; the record disc shows the
        same answer before anyone presses it (``get_record_readiness``), so
        the two never disagree. The reason is one of ``interview``,
        ``blocked``, ``key``, ``setup``, ``model`` or ``live``. We never
        silently auto-download GB-scale models mid-flow: a missing piece is
        named and the frontend offers its explicit download.
        ``validate=False`` skips the SHA-256 check of the live model (the
        cheap probe); Start always validates.
        """
        mode_key = capture_mode(self.settings.mode)
        if self.settings.mode == "interview":
            if self.settings.engine not in STREAMING_ENGINE_KEYS or not self.settings.live_transcription:
                return "interview", {"ok": False, "error": msg("error.interviewNeedsLive")}
        # Before the setup plan: offering a download the installer then
        # refuses (Room on a processor-only runtime) would be a dead end.
        if mode_key in ("room", "online") and self._room_blocked_by_device():
            return "blocked", {"ok": False, "error": msg("error.roomNeedsGpu")}
        # A cloud capture without a key would record the whole meeting and
        # only fail at the final pass after Stop.
        if self.settings.engine == "groq" and not getattr(self, "_groq_key", ""):
            return "key", {
                "ok": False,
                "needs_key": "groq",
                "error": msg("error.groqKeyMissing"),
            }
        setup_plan = self.get_local_setup_plan()
        if setup_plan["supported"] and not setup_plan["ready"]:
            return "setup", {
                "ok": False,
                "needs_local_setup": True,
                "local_setup": setup_plan,
                "error": msg("error.localRuntimeNotInstalled"),
            }
        model_error = (
            self._check_required_models_ready()
            if validate
            else self._check_required_models_ready(validate_live=False)
        )
        if model_error is not None:
            return "model", {"ok": False, "error": model_error}
        if (
            self.settings.live_transcription
            and self.settings.live_transcription_method == "streaming"
            and mode_key in ("call", "online")
        ):
            live_setup = (
                self._live_setup_snapshot()
                if validate
                else self._live_setup_snapshot(validate=False)
            )
            if not live_setup["ready"]:
                return "live", {
                    "ok": False,
                    "needs_live_setup": True,
                    "live_setup": live_setup,
                    "error": msg("error.liveSetupRequired"),
                }
        return None

    def _start_recording(self, max_speakers: object = None) -> dict:
        refusal = self._admission_refusal(Action.START_RECORDING)
        if refusal is not None:
            return refusal
        mode_key = capture_mode(self.settings.mode)
        # Analysis and Q&A no longer block a new recording: they continue in the
        # background and persist their result for the meeting they belong to
        # (see ``_autosave_stale_analysis``) instead of holding the UI hostage.
        refusal = self._recording_preflight()
        if refusal is not None:
            return refusal[1]
        self._recording_save_materials = not (
            self.settings.mode == "interview" and not self.settings.interview_save_meeting
        )
        self._recording_fast_stop = self.settings.mode == "interview"
        try:
            normalized_max_speakers = self._normalize_max_speakers(max_speakers)
        except ValueError:
            return {"ok": False, "error": msg("error.invalidSpeakerLimit")}
        # Interview preflight runs before any capture or workspace reset: an
        # incompatible Call/live/engine choice or an unsaved previous session
        # refuses Start without touching recording config, models, or RAM.
        interview_block = self._interview_check_start()
        if interview_block is not None:
            return {
                "ok": False,
                "error": interview_block,
                "interview_session": self._interview_initial_snapshot(),
            }
        from audio.capture import CaptureError, RecordingSession

        self._recording_context_ensure()

        if mode_key not in ("room", "online"):
            normalized_max_speakers = None
        # The recorder's sound check holds both devices. The system sound
        # closes before the list is read, because PortAudio renews it only when
        # no stream is left: a headset plugged in with the window open would
        # stay invisible (BUG-116). Start also waits here for a check that is
        # still opening the devices.
        sound_check = self._sound_check_detach()
        if sound_check is not None:
            sound_check.stop(keep="me")
        # Auto mode starts on the Windows output at recording time, not merely
        # the endpoint that was default when the app started, and the session
        # then follows the output the call actually plays on (BUG-100).
        if mode_key in ("call", "online") and self.settings.loopback_auto:
            self._populate_devices()
            self._put("devices", self._device_state())

        mic = self._choice_info("mic", self._current_device_label("mic"))
        loopback = None
        if mode_key in ("call", "online"):
            loopback = self._choice_info("loopback", self._current_device_label("loopback"))
        if mic is None or (mode_key in ("call", "online") and loopback is None):
            self._sound_check_attach(sound_check)
            return {"ok": False, "error": msg("error.selectMic" if mic is None else "error.needLoopback")}
        # The microphone of the check goes on until the recording reads it: one
        # that starts anew is digitally silent for half a second (BUG-115).
        # Only kernel streaming cannot be shared.
        if sound_check is not None and mic.hostapi == "Windows WDM-KS":
            sound_check.stop()
        try:
            from audio.rust_capture import selected_session_class

            RecordingSession = selected_session_class(save_materials=self._recording_save_materials)
            self.session = RecordingSession(mic_device=mic, loopback_device=loopback)
            self.session.follow_output = bool(self.settings.loopback_auto)
            self.session.start()
        except CaptureError as exc:
            self.session = None
            return {"ok": False, "error": msg("error.unexpected", message=str(exc))}
        finally:
            if sound_check is not None:
                sound_check.stop()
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
            self._transcript_replaced = False
            self._last_stem = ""
            self._loaded_stem = None
            self._activate_recording_context_locked(self.session)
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
        self._put("status", msg("status.recording"))
        self._set_capture_warning("")
        self._put("channel_health", self._channel_health(self.session))
        self._recording_stem = time.strftime(
            "meeting_%Y-%m-%d_%H-%M-%S", time.localtime()
        )
        # Rapid Start/Stop can share the same wall-clock second. Keep each
        # session's persistence choice and output identity distinct.
        used_stems = self.__dict__.setdefault("_session_stems", set())
        stem_base = self._recording_stem
        suffix = 2
        while self._recording_stem in used_stems:
            self._recording_stem = f"{stem_base}_{suffix}"
            suffix += 1
        used_stems.add(self._recording_stem)
        if not self._recording_save_materials:
            if not hasattr(self, "_ephemeral_stems"):
                self._ephemeral_stems = set()
            self._ephemeral_stems.add(self._recording_stem)
        # One Call recording is one interview session: open it only after
        # capture has started and the stem exists, before the live worker
        # starts. The preparation snapshot freezes here; later edits target
        # the next recording.
        self._interview_handle_start_begin(self._recording_stem)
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
        self._audio_devices_watch()
        return {"ok": True}

    def _start_clock(self) -> None:
        session = self.session
        threading.Thread(target=lambda: self._run_clock(session), name="clock", daemon=True).start()

    def _run_clock(self, session=None) -> None:
        session = self.session if session is None else session
        next_timeline_log = CAPTURE_TIMELINE_LOG_SECONDS
        while not self._closing and session is not None and self.session is session:
            try:
                elapsed = session.elapsed()
            except Exception:  # noqa: BLE001
                elapsed = 0.0
            if self.session is not session:
                break
            if elapsed >= next_timeline_log:
                next_timeline_log = elapsed + CAPTURE_TIMELINE_LOG_SECONDS
                try:
                    self._log_capture_timeline(session, elapsed)
                except Exception:  # noqa: BLE001 - diagnostics must never stop the clock
                    log.debug("capture timeline log failed", exc_info=True)
            health = self._channel_health(session, elapsed)
            if self.session is not session:
                break
            try:
                self._note_capture_envelope(session, elapsed, health)
            except Exception:  # noqa: BLE001 - a picture must never stop the clock
                log.debug("capture envelope update failed", exc_info=True)
            self._put("timer", elapsed)
            self._put("channel_health", health)
            self._put("level", health["me"]["level"])
            self._set_capture_warning(self._warning_from_health(health))
            if getattr(session, "capture_error", "") or getattr(session, "_save_error", ""):
                self._stop_recording_for_session(expected_session=session)
                break
            if getattr(session, "state", None) is not None and session.state.name == "STOPPED":
                break
            time.sleep(poll_ms / 1000.0)

    def _channel_health(self, session, elapsed: Optional[float] = None) -> dict:
        elapsed = session.elapsed() if elapsed is None else elapsed
        payload = {
            "mode": "call" if session.loopback is not None else "room",
            "me": stream_health(session.mic.stream, elapsed),
            "them": None,
        }
        capture_error = getattr(session, "capture_error", "")
        if isinstance(capture_error, str) and capture_error:
            payload["capture_error"] = capture_error
        # A device that failed while the other stream keeps recording: a
        # persistent warning, not a stop (the Rust capture backend only).
        stream_errors = getattr(session, "stream_errors", None)
        if isinstance(stream_errors, dict) and stream_errors:
            payload["stream_errors"] = {str(label): str(error) for label, error in stream_errors.items()}
        if session.loopback is not None:
            payload["them"] = stream_health(session.loopback.stream, elapsed)
        return payload

    @staticmethod
    def _warning_from_health(health: dict, final: bool = False) -> list[dict]:
        warnings = []
        if health.get("capture_error"):
            warnings.append(msg("error.unexpected", message=health["capture_error"]))
        for label, error in (health.get("stream_errors") or {}).items():
            warnings.append(msg("error.unexpected", message=f"{label}: {error}"))
        me = health.get("me")
        them = health.get("them")
        me_empty = bool(me) and (
            me["state"] == "missing" or (final and me["peak_dbfs"] <= empty_signal_dbfs)
        )
        them_empty = bool(them) and (
            them["state"] == "missing" or (final and them["peak_dbfs"] <= empty_signal_dbfs)
        )
        if me_empty:
            warnings.append(msg("warn.micNotRecorded"))
        if them_empty:
            warnings.append(msg("warn.themNotRecorded"))
        if final:
            # Lost audio is the gaps the capture restored mid-recording plus
            # any tail after the last chunk (a device that stopped for good).
            # Report the amount without claiming where it was missing.
            for label, channel in (("me", me), ("them", them)):
                if channel is None or not channel.get("chunks"):
                    continue
                missing = (
                    float(channel.get("duration", 0.0))
                    - float(channel.get("last_chunk_end", 0.0))
                    + float(channel.get("gap_seconds", 0.0))
                )
                if missing > capture_stall_warning_seconds:
                    warnings.append(
                        msg(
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
                "capture health: %s device=%r chunks=%d peak_rms=%.1f dBFS duration=%.3fs "
                "state=%s gaps=%d gap_seconds=%.2f overflows=%d",
                label,
                channel["device"],
                channel["chunks"],
                channel["peak_dbfs"],
                channel["duration"],
                channel["state"],
                int(channel.get("gaps", 0) or 0),
                float(channel.get("gap_seconds", 0.0) or 0.0),
                int(channel.get("overflows", 0) or 0),
            )

    @staticmethod
    def _log_capture_timeline(session, elapsed: float) -> None:
        """Periodic per-channel timeline line for diagnosing lost audio.

        One line per channel: how far the newest chunk trails the session
        clock, the gaps restored so far, input-overflow callbacks and the
        longest pause between callbacks since the previous line. A future
        recording that loses audio then shows *when* it happened (BUG-098).
        """
        for stream in session.streams():
            report = stream.timeline_report(elapsed)
            log.info(
                "capture timeline: %s t=%.0fs chunks=%d behind=%.2fs gaps=%d "
                "gap_seconds=%.2f overflows=%d max_callback_interval=%.3fs",
                stream.label,
                elapsed,
                report["chunks"],
                report["behind"],
                report["gaps"],
                report["gap_seconds"],
                report["overflows"],
                report["max_callback_interval"],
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
            self._put("status", msg("status.paused"))
        elif self.session.state == SessionState.PAUSED:
            self.session.resume()
            self._put("state", "recording")
            self._put("status", msg("status.recording"))
        # IDLE / STOPPED: emit nothing.

    def stop_recording(self) -> dict:
        return self._stop_recording_for_session()

    def _stop_recording_for_session(self, expected_session=None) -> dict:
        # From Stop until its own pass has started, the deferred queue must
        # not take the engine (its settle timer could fire in between).
        self._stop_in_flight = True
        try:
            return self._stop_recording_for_session_impl(expected_session)
        finally:
            self._stop_in_flight = False

    def _stop_recording_for_session_impl(self, expected_session=None) -> dict:
        stop_lock = getattr(self, "_recording_stop_lock", None)
        if stop_lock is None:
            stop_lock = self._recording_stop_lock = threading.Lock()
        with stop_lock:
            if expected_session is not None and self.session is not expected_session:
                return {"ok": False, "stale": True}
            if getattr(self, "_saving_recording", False):
                return {"ok": True, "saving": True}
            if self.session is None:
                return {"ok": False, "error": msg("error.noActiveRecording")}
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
            # Cancel a pending interview suggestion at Stop admission; the
            # completed history stays readable and the final drain below still
            # archives committed speech for this stem.
            self._interview_handle_stop_begin(stem)
            live_attempted = bool(getattr(self, "_live_attempted", False))
            # Publish the transition before any potentially slow device close,
            # live inference, or source-audio I/O. The frontend mirrors this state
            # optimistically so a serialized pywebview call also responds at
            # click time.
            self._put("state", "saving")
            self._update_tray_tooltip("Me/Them Recorder — Saving...")
            self._put("status", msg("status.savingWav"))

        if (getattr(self, "_recording_fast_stop", False)
                or bool(getattr(getattr(self, "_ghost_window", None), "enabled", False))):
            return self._stop_interview_recording(session, stem, mode_key, stop_lock)

        if not getattr(self, "_recording_save_materials", True):
            return self._stop_ephemeral_recording(session, stem, mode_key, stop_lock)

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
            self._put("error", msg("error.saveFailed", message=save_error))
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
                self._put("status", msg("status.saveError"))
                self._put("has_wav", False)
                self._update_tray_tooltip("Me/Them Recorder — Save error")
            else:
                self._last_wavs = dict(paths)
                with stop_lock:
                    if self.session is session:
                        self.session = None
                    self._finish_recording_context(session)
                    self._saving_recording = False
                    if not session_was_stopped:
                        # Invalidate any in-flight live question: its answer
                        # belongs to a recording that no longer exists.
                        self._live_gen = getattr(self, "_live_gen", 0) + 1
                self._put("state", "idle")
                self._put("status", msg("status.savedRecording"))
                self._put("has_wav", True)
                self._update_tray_tooltip(f"Me/Them Recorder {APP_VERSION}")
            self._put("storage", _recordings_storage_state())
        # Force-archive the final committed drain even when the source-audio
        # write failed; a retryable audio Stop never resets interview history.
        self._interview_handle_stop_archive(stem, live_draft)
        if save_error or not paths:
            error = (
                msg("error.saveFailed", message=save_error)
                if save_error
                else msg("error.audioNotSaved")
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
                        persistent_warning=msg("warn.nemotronRoomFallback"),
                        kind="post_stop",
                    )
                    if started:
                        # After the call: ``_start_transcription`` resets the
                        # warning channel while starting the pass, and this
                        # banner must outlive that reset.
                        self._put(
                            "transcription_warning",
                            msg("warn.nemotronRoomFallback"),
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
                        kind="post_stop",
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
                        kind="post_stop",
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
                        persistent_warning=msg("warn.nemotronRoomFallback"),
                        kind="post_stop",
                    )
                    if started:
                        self._put(
                            "transcription_warning",
                            msg("warn.nemotronRoomFallback"),
                        )
                elif self.settings.engine == "nemotron":
                    self._start_transcription(
                        paths,
                        stem,
                        mode_key=mode_key,
                        draft_segments=live_draft or None,
                        engine_override="nemotron",
                        kind="post_stop",
                    )
                elif self.settings.engine == "native":
                    self._start_transcription(
                        paths,
                        stem,
                        mode_key=mode_key,
                        draft_segments=live_draft or None,
                        max_speakers=max_speakers,
                        kind="post_stop",
                    )
                else:
                    self._start_transcription(
                        paths,
                        stem,
                        mode_key=mode_key,
                        draft_segments=live_draft or None,
                        max_speakers=max_speakers,
                        kind="post_stop",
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
        actually persisted the applied text in the same operation.
        ``undo_template_apply`` uses it to persist restored text before
        publishing success; a failed write keeps its retry buffer.
        """
        with self._transcribe_state_lock:
            self._template_apply_undo = {
                "segments": copy.deepcopy(pre_segments),
                "raw_segments": copy.deepcopy(pre_raw),
                "analysis": copy.deepcopy(getattr(self, "_last_analysis", None)),
                "analysis_saved": bool(getattr(self, "_analysis_saved", False)),
                "analysis_state": getattr(self, "_analysis_state", "idle"),
                "analysis_error": copy.deepcopy(getattr(self, "_analysis_error", "")),
                "content_dirty": bool(
                    getattr(self, "_transcript_content_dirty", False)
                ),
                "saved_after_apply": bool(saved_after_apply),
            }
            self._content_gen = getattr(self, "_content_gen", 0) + 1

    def _stop_ephemeral_recording(self, session, stem: str, mode_key: str, stop_lock) -> dict:
        """Stop an explicitly unsaved interview without ever creating source files."""
        try:
            session.stop()
            self._put("timer", session.elapsed())
            self._stop_live_worker()
            with self._live_segments_lock:
                committed = sorted(list(self._live_segments), key=lambda segment: segment.start)
            self._interview_handle_stop_archive(stem, committed)
            self._last_wavs = {}
            self._commit_quick_transcript(
                committed, stem, {}, method="streaming",
                model_id=self.settings.live_streaming_model,
                mode_key=mode_key, engine=self.settings.engine,
            )
            with stop_lock:
                if self.session is session:
                    self.session = None
                self._live_gen = getattr(self, "_live_gen", 0) + 1
            self._live_attempted = False
            self._finish_recording_context(session)
            self._put("state", "idle")
            self._put("has_wav", False)
            self._put("status", msg("ghost.saveMeetingOff"))
            self._update_tray_tooltip(f"Me/Them Recorder {APP_VERSION}")
            return {"ok": True, "paths": {}, "ephemeral": True}
        except Exception as exc:
            log.exception("Could not stop unsaved interview")
            self._put("state", "save_error")
            return {"ok": False, "error": msg("error.unexpected", message=str(exc)), "retryable": True}
        finally:
            with stop_lock:
                self._saving_recording = False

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
        draft: bool = False,
        incomplete: bool = False,
    ) -> bool:
        """Make live text a complete, usable transcript and retain its source.

        ``incomplete`` marks a text whose end a deferred pass still adds.
        """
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
            self._last_transcript_is_draft = draft
            self._last_transcript_quality = "unknown" if draft else "quick"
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
            self._commit_auto_apply_undo(
                pre_apply_segments, pre_apply_raw, saved_after_apply=False
            )
            self._put(
                "glossary_auto_applied",
                {
                    "applied": auto_applied["applied"],
                    "stats": auto_applied["stats"],
                    "stem": stem,
                },
            )

        saved = False
        if committed and stem not in getattr(self, "_ephemeral_stems", set()):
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
                        draft=draft,
                    )
                    save_transcription_metadata(
                        stem,
                        "unknown" if draft else "quick",
                        method,
                        model_id,
                        self.settings.language,
                        engine=engine,
                        remote_speakers_combined=remote_speakers_combined,
                        meeting_glossary=frozen_glossary,
                        mode=mode_key,
                        stamp_saved_at=True,
                        incomplete=incomplete,
                    )
                    write_qa_history(
                        list(getattr(self, "_question_history", [])), stem
                    )
                saved = True
                # Atomic pending-title take + workspace-loaded transition
                # (BUG-001/001b): title edits after the commit persist into
                # this meeting's meta instead of leaking into the pending
                # buffer for the next recording.
                self._mark_saved_meeting_loaded(stem)
                self._emit_meeting_history()
            except Exception as exc:  # noqa: BLE001
                log.warning("quick transcript save failed: %s", exc)
                self._put(
                    "error",
                    msg("error.unexpected", message=str(exc)),
                )

        if auto_applied:
            # Adopted live answers still describe the same conversation.
            # Undo needs the actual write result, including failed saves.
            self._template_apply_undo["saved_after_apply"] = saved
            self._transcript_content_dirty = not saved

        # Quick is a complete meeting boundary. Freeze its context above and
        # clear pending fields just like a successful final pass, otherwise a
        # global-hotkey recording could silently inherit names or glossary.
        with self._transcribe_state_lock:
            self._them_name = ""
            self._meeting_glossary = []
            self._meeting_template = None
        self._put(
            "meeting_context",
            {
                "meeting_glossary": [],
                "them_name": "",
                "meeting_title": getattr(self, "_meeting_title", ""),
                "loaded": bool(getattr(self, "_loaded_stem", None)),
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
                    "draft": draft,
                    "finalizing": False,
                    "duration": self._segments_duration(committed),
                    "quality": "unknown" if draft else "quick",
                    "remote_speakers_combined": bool(
                        remote_speakers_combined
                    ),
                },
            ),
        )
        self._put("transcript_quality", "unknown" if draft else "quick")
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
        # Live transcription has its own state (`live_state` / `live_delta`).
        # It must NOT impersonate the final transcription pass: emitting
        # `transcription_state=running` here hid the meeting-meta fields and
        # locked view navigation for the whole live recording (the final pass
        # emits its own running state when it actually starts after Stop).
        self._put("has_transcript", False)
        target = (
            self._run_streaming_live
            if self.settings.live_transcription_method == "streaming"
            else self._run_live
        )
        arguments = {}
        if self.settings.live_transcription_method == "streaming":
            from live_runtime_client import get_live_runtime_client

            self._recording_live_client = get_live_runtime_client()
            arguments = {
                "session": self.session, "generation": self._live_gen,
                "stop_event": self._live_stop_event, "client": self._recording_live_client,
            }
        thread = threading.Thread(
            target=lambda: target(stem, **arguments), name="live", daemon=True
        )
        self._live_thread = thread
        thread.start()
        # Reference SessionState so a failed import surfaces early, not mid-run.
        _ = SessionState

    def _run_streaming_live(
        self, stem: str, *, session=None, generation=None, stop_event=None, client=None,
    ) -> None:
        """Continuously feed two capture channels into one native model."""
        from audio.capture import SessionState
        from live_model_manager import validate_model
        from live_runtime_client import get_live_runtime_client
        from live_runtime_manager import supports_offline_context
        from transcribe.streaming import LIVE_CONTEXT_RIGHT, StreamingCoordinator

        session = self.session if session is None else session
        generation = self._live_gen if generation is None else generation
        if generation < getattr(self, "_live_discard_before", 0):
            return
        if session is None or session.loopback is None:
            self._live_running = False
            return
        coordinator_holder: dict[str, StreamingCoordinator] = {}

        def emit_delta(event: dict) -> None:
            coordinator = coordinator_holder.get("value")
            if coordinator is None:
                return
            if (generation < getattr(self, "_live_discard_before", 0)
                    or self._live_running and self._live_gen != generation):
                # A newer recording's worker owns the live state now; this
                # worker's late native events must not overwrite its draft.
                # (When no new worker is active — e.g. a save-error stop —
                # late finalization still enriches the retained draft.)
                return
            with self._live_segments_lock:
                if (generation < getattr(self, "_live_discard_before", 0)
                        or self._live_running and self._live_gen != generation):
                    return
                self._live_segments = coordinator.segments
            self._interview_note_live_delta(event, generation)
            if self._live_running and self._live_gen == generation:
                self._put("live_delta", event)
            # Interview archives committed speech only, after the live lock is
            # released; the hook drops stale stems/generations and never raises.
            self._interview_on_live_commit(stem, generation)

        coordinator = StreamingCoordinator(
            client if client is not None else get_live_runtime_client(),
            emit_delta,
            generation=generation,
            enable_live_gate=True,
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
        lag_sampled = False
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
                # The manifest capability covers the begin field in both live
                # and offline sessions. Preserved older runtimes keep R=0.
                context_right=LIVE_CONTEXT_RIGHT if supports_offline_context() else 0,
            )
            self._log_live_start_conditions(coordinator)
            self._put("live_lag", 0.0)
            last_lag_at = 0.0
            while (
                self._live_running
                and self._live_gen == generation
                and self.session is session
            ):
                before = (me_start, them_start)
                sample_lag = time.monotonic() - last_lag_at >= 1.0
                if sample_lag:
                    # WASAPI may deliver no chunks while output is idle. Each
                    # stream's newest capture edge exposes real unfed audio
                    # without treating an idle loopback as growing backlog.
                    # Read the edges before this pass drains: a block that
                    # resumes after a capture gap and lands between the drain
                    # and the reading would otherwise count the whole gap as
                    # backlog for one sample.
                    capture_ends = {
                        "me": self._stream_capture_end(session.mic.stream),
                        "them": self._stream_capture_end(session.loopback.stream),
                    }
                    lag_elapsed = session.elapsed()
                if session.state == SessionState.RECORDING:
                    me_start, them_start = self._streaming_drain_once(
                        session,
                        coordinator,
                        me_start,
                        them_start,
                    )
                if sample_lag:
                    last_lag_at = time.monotonic()
                    last_lag = coordinator.lag_seconds(
                        elapsed=lag_elapsed,
                        capture_ends=capture_ends,
                    )
                    lag_sampled = True
                    lag_started = lag_started or any(end > 0 for end in capture_ends.values())
                    peak_lag = max(peak_lag, last_lag)
                    self._put("live_lag", round(last_lag, 1))
                drained = (me_start, them_start) != before
                event = stop_event or self._live_stop_event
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
            # Bounded slices need repeated drains to reach exhaustion: one
            # pass only moves ~320 ms per channel, so loop until neither
            # index advances. The generation/session guards are re-checked
            # every pass so a stale worker never drains a newer recording.
            if self._live_gen == generation and self.session is session:
                while True:
                    if (
                        self._live_gen != generation
                        or self.session is not session
                    ):
                        break
                    new_me, new_them = self._streaming_drain_once(
                        session,
                        coordinator,
                        me_start,
                        them_start,
                    )
                    if (new_me, new_them) == (me_start, them_start):
                        break
                    me_start, them_start = new_me, new_them
            if generation < getattr(self, "_live_discard_before", 0):
                return
            segments = coordinator.finalize()
            archived = False
            with self._live_segments_lock:
                if (generation >= getattr(self, "_live_discard_before", 0)
                        and not (self._live_running and self._live_gen != generation)):
                    self._live_segments = segments
                    archived = True
            if archived:
                # Final drain lands here after Stop signalled the worker; the
                # same-stem archive still accepts it (see the Stop hooks).
                self._interview_on_live_commit(stem, generation)
        except Exception:  # noqa: BLE001
            if generation < getattr(self, "_live_discard_before", 0):
                log.debug("live: retired streaming worker stopped", exc_info=True)
            else:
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
                self._put("warn", msg("warn.liveStreamingError"))
        finally:
            if self._streaming_coordinator is coordinator:
                self._streaming_coordinator = None
            # Interview Stop retires the generation before this worker can
            # unwind. Its local samples still belong to this recording; log
            # them without publishing any event or mutating the new session.
            # A worker stopped before its first sample has no measurement.
            if lag_started:
                log.info(
                    "live: streaming lag peak=%.1fs final=%.1fs "
                    "wordless_peak=%.1fs generation=%d",
                    peak_lag,
                    last_lag,
                    getattr(coordinator, "wordless_peak_seconds", 0.0),
                    generation,
                )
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
                if lag_sampled:
                    self._put("live_lag", 0.0)

    @staticmethod
    def _stream_capture_end(stream) -> float:
        with stream.lock:
            return float(stream.chunks[-1].t_end) if stream.chunks else 0.0

    @staticmethod
    def _stream_timeline_start(stream, start_index: int) -> float:
        with stream.lock:
            index = min(start_index, len(stream.chunks))
            if 0 <= index < len(stream.chunks):
                return float(stream.chunks[index].t_start)
        return 0.0

    @staticmethod
    def _stream_gap_before(stream, start_index: int) -> float:
        """Capture gap between the last drained chunk and ``start_index``."""
        from audio.io import chunk_gap_seconds

        with stream.lock:
            if 0 < start_index < len(stream.chunks):
                return chunk_gap_seconds(
                    stream.chunks[start_index - 1], stream.chunks[start_index],
                )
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
        # A verified app-set mask is known. Otherwise the process inherits a
        # mask or its exact state is unknown; neither implies all CPUs.
        applied = getattr(
            getattr(coordinator, "client", None), "applied_cpu_affinity", None,
        )
        cpu_affinity = (
            f"{applied:#x}"
            if isinstance(applied, int) and not isinstance(applied, bool)
            else "inherited-or-unknown"
        )
        log.info(
            "live: streaming model loaded backend=%s arch=%s model=%s "
            "local_engine_resident=%s power_plugged=%s context_right=%s "
            "cpu_affinity=%s",
            backend or "<unknown>",
            architecture or "<unknown>",
            self.settings.live_streaming_model,
            resident,
            self._power_plugged(),
            getattr(coordinator, "_context_right", 0),
            cpu_affinity,
        )

    def _streaming_drain_once(
        self,
        session,
        coordinator,
        me_start: int,
        them_start: int,
    ) -> tuple[int, int]:
        from audio.io import collect_chunk_samples
        from transcribe.streaming import BATCH_MS

        mic = session.mic.stream
        loopback = session.loopback.stream
        me_offset = self._stream_timeline_start(mic, me_start)
        them_offset = self._stream_timeline_start(loopback, them_start)
        # Audio the device never delivered sits between chunks as a gap
        # (capture resync). The coordinator counts positions from consumed
        # audio, so it must step over the gap before the next samples, or
        # every later line on that channel would land too early (BUG-098).
        me_gap = self._stream_gap_before(mic, me_start)
        them_gap = self._stream_gap_before(loopback, them_start)
        # Bounded alternating slices: ~320 ms of whole capture chunks per
        # channel per pass, never sliced or discarded. One channel's backlog
        # can no longer monopolize the loop while the other starves; the
        # outer worker (and the Stop exhaustion loop) revisits until caught
        # up. Index continuity is preserved by collect_chunk_samples, and a
        # slice never spans a gap.
        bound_s = BATCH_MS / 1000.0
        me_samples, me_next = collect_chunk_samples(
            mic, me_start, max_duration_s=bound_s,
        )
        them_samples, them_next = collect_chunk_samples(
            loopback, them_start, max_duration_s=bound_s,
        )
        if me_samples.size and me_gap > 0.0:
            coordinator.feed_gap("me", me_gap)
        if them_samples.size and them_gap > 0.0:
            coordinator.feed_gap("them", them_gap)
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
            self._put("warn", msg("warn.liveEngineFailed"))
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
                            msg("warn.liveError"),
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
                # Interview archives the committed extension after the live lock
                # is released; stale stems/generations are dropped inside.
                self._interview_on_live_commit(stem, generation)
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
        refusal = self._admission_refusal(Action.TRANSCRIBE_LAST)
        if refusal is not None:
            return refusal
        existing = {k: v for k, v in self._last_wavs.items() if Path(v).exists()}
        if not existing:
            return {"ok": False, "error": msg("error.noDataToSave")}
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
        # "Transcribe again" over a final transcript replaces its text, so the
        # saved summary and Q&A about the old text go with it, as after
        # Improve. A retry over a draft (failed final pass) or over audio
        # without a transcript keeps them: the live questions describe the
        # same conversation.
        replaces_final_text = bool(self._last_segments) and draft_segments is None
        started = self._start_transcription(
            existing, self._last_stem or Path(next(iter(existing.values()))).stem,
            mode_key=self._last_mode,
            draft_segments=draft_segments,
            reuse_cached_engine=draft_segments is not None,
            with_diarization=getattr(self, "_last_with_diarization", True),
            max_speakers=getattr(self, "_last_max_speakers", None),
            invalidate_saved_analysis=replaces_final_text,
            engine_override="local" if nemotron_room_retry else None,
            persistent_warning=(
                msg("warn.nemotronRoomFallback") if nemotron_room_retry else None
            ),
        )
        if not started:
            return {
                "ok": False,
                "error": msg("error.transcriptionStartFailed"),
            }
        if nemotron_room_retry:
            # Same placement as the stop-flow Room fallback: after the
            # start, so the banner outlives the warning-channel reset.
            self._put(
                "transcription_warning",
                msg("warn.nemotronRoomFallback"),
            )
        return {"ok": True}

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
        """Open a native multi-file picker for import and batch transcription.

        Returns ``{ok, cancelled, files, diarization_available}`` where
        ``files`` is a list of ``{path, name}``; a single picked file is the
        one-file import flow, several files run the batch.
        """
        refusal = self._admission_refusal(Action.IMPORT_AUDIO)
        if refusal is not None:
            return refusal
        try:
            selected = webview.windows[0].create_file_dialog(
                webview.OPEN_DIALOG, "", True, "", import_dialog_filter
            )
        except Exception as exc:  # noqa: BLE001
            log.warning("audio files picker failed: %s", exc)
            return {"ok": False, "error": msg("error.unexpected", message=str(exc))}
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
        refusal = self._admission_refusal(Action.IMPORT_AUDIO)
        if refusal is not None:
            return refusal
        if not path:
            return {"ok": False, "error": msg("error.noDataToSave")}
        src = Path(path)
        if not src.exists() or not src.is_file():
            return {"ok": False, "error": msg("error.importMissingFile")}
        if src.suffix.lower() not in import_audio_exts:
            return {"ok": False, "error": msg("error.importUnsupportedFormat")}
        try:
            normalized_max_speakers = self._normalize_max_speakers(max_speakers)
        except ValueError:
            return {"ok": False, "error": msg("error.invalidSpeakerLimit")}
        if self.settings.engine == "nemotron" and with_diarization:
            # The Nemotron replay never diarizes an imported file. Refuse
            # before any copy or workspace mutation (Task 6 review rule: a
            # Nemotron final is never routed into a diarizing pipeline), so
            # no orphaned import copy or clobbered retryable source remains.
            return {"ok": False, "error": msg("error.nemotronNoDiarization")}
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
            return {"ok": False, "error": msg("error.importCopyFailed", message=str(exc))}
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
        prev_loaded_stem = getattr(self, "_loaded_stem", None)
        staged_context = self._stage_recording_draft()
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
                kind="import",
            )
        else:
            started = self._start_transcription(
                {"me": str(dest)},
                stem,
                mode_key="room",
                with_diarization=with_diarization,
                max_speakers=normalized_max_speakers,
                kind="import",
            )
        if not started:
            self._complete_recording_draft_import(staged_context, False)
            self._last_wavs = prev_wavs
            self._last_stem = prev_stem
            self._last_mode = prev_mode
            self._last_with_diarization = prev_diarization
            self._last_max_speakers = prev_max_speakers
            self._meeting_speaker_names = prev_speaker_names
            self._loaded_stem = prev_loaded_stem
            self._put("has_wav", bool(prev_wavs))
            try:
                dest.unlink()
            except OSError:
                pass
            return {"ok": False, "error": msg("error.transcriptionStartFailed")}
        self._complete_recording_draft_import(staged_context, True)
        return {"ok": True}

    # ---------------------------------------------------------- batch import
    def _snapshot_batch_context(self) -> _BatchContext:
        """Freeze the settings one batch run keeps for its whole queue.

        Captured once at admission, before the worker starts: engine, model,
        language, the combined canonical glossary entries and the prompt they
        were built into, the auto-apply flag, the me/them display names, and
        the source-audio retention policy (BUG-012).
        """
        engine = self.settings.engine
        combined_entries = list(
            getattr(self.settings, "glossary", []) or []
        ) + list(getattr(self, "_meeting_glossary", []) or [])
        return _BatchContext(
            engine=engine,
            model=self._current_model_for(engine),
            language=self.settings.language,
            glossary_prompt=self._glossary_prompt(),
            glossary_entries=copy.deepcopy(combined_entries),
            glossary_auto_apply=bool(
                getattr(self.settings, "glossary_auto_apply", False)
            ),
            me_name=str(getattr(self.settings, "me_name", "") or ""),
            them_name=str(getattr(self, "_them_name", "") or ""),
            delete_wav=bool(getattr(self.settings, "delete_wav_after", False)),
        )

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
        refusal = self._admission_refusal(Action.IMPORT_AUDIO)
        if refusal is not None:
            return refusal
        if not isinstance(paths, (list, tuple)) or not paths:
            return {"ok": False, "error": msg("error.noDataToSave")}
        try:
            normalized_max_speakers = self._normalize_max_speakers(max_speakers)
        except ValueError:
            return {"ok": False, "error": msg("error.invalidSpeakerLimit")}
        if not with_diarization:
            normalized_max_speakers = None
        jobs: list[dict] = []
        used_stems: set[str] = set()
        for raw in paths:
            src = Path(str(raw))
            if not src.exists() or not src.is_file():
                continue
            if src.suffix.lower() not in import_audio_exts:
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
            return {"ok": False, "error": msg("error.importUnsupportedFormat")}
        if len(jobs) > max_batch_files:
            return {"ok": False, "error": msg("error.batchTooLarge", count=max_batch_files)}
        # Freeze the admission settings for the whole queue: every file must
        # run with the engine/model/language/glossary/names/audio policy
        # chosen when the import started, even if the user changes settings
        # while files are still pending (BUG-012).
        context = self._snapshot_batch_context()
        # Preflight the whole batch like the single-file flow preflights its
        # one file: refuse before starting when the engine/model cannot run at
        # all, so the user gets one clear error instead of N per-file failures.
        if context.engine == "nemotron":
            # Nemotron imports replay through the live runtime, never the
            # Room Whisper pipeline: no cloud probe is bound, and readiness
            # is the live streaming setup (the same check
            # ``_check_required_models_ready`` applies to non-Room Nemotron).
            # A with_diarization request is not part of this preflight — the
            # batch driver refuses it per file so the queue keeps draining.
            setup = self._live_setup_snapshot(validate=True)
            model_error = (
                None if setup["ready"] else msg("error.liveStreamingNotReady")
            )
        else:
            from transcribe.fallback import probe_cloud

            probe = probe_cloud(context.engine)
            if not probe.ok:
                return {
                    "ok": False,
                    "error": probe.message,
                }
            model_error = self._check_required_models_ready(
                engine_key=context.engine,
                mode_key="room",
                with_diarization=with_diarization,
                engine_model=context.model,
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
            return {"ok": False, "error": msg("error.importCopyFailed", message=str(exc))}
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
                "context": context,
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
        sanitized = sanitize_batch_stem(base_name)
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
        context: Optional[_BatchContext] = None,
    ) -> None:
        """Drive one batch queue to completion (runs on the batch thread).

        Pure engine/output work with no workspace mutation: per-file failures
        are recorded on the job and never abort the queue. Kept as a plain
        method so tests can invoke it synchronously; a direct call without a
        ``context`` snapshots the admission settings at entry, exactly like
        ``transcribe_imported_batch`` does before starting the worker.
        """
        if context is None:
            context = self._snapshot_batch_context()
        from output import save_transcription_metadata, write_both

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
                    if context.engine == "nemotron":
                        if with_diarization:
                            # The same refusal as the single-file import,
                            # isolated to this file: the replay never
                            # diarizes, but one bad request must not kill
                            # the queue.
                            raise BatchFileError(
                                msg("error.nemotronNoDiarization")
                            )
                        # Plain import on Nemotron: replay the copied file
                        # through the live runtime as one "me" stream. The
                        # status sink is a no-op — batch progress flows only
                        # through the per-file progress callback, and the
                        # fresh Event keeps the whole-file decode uncancellable
                        # (the batch stops between files, not mid-file).
                        segments = self._replay_offline(
                            {"me": job["dest"]},
                            context.language,
                            lambda *args: None,
                            threading.Event(),
                            self._batch_progress_cb(pending),
                            context.model,
                        )
                        diarization_warning = None
                    else:
                        segments, diarization_warning = (
                            self._transcribe_imported_audio(
                                job["dest"],
                                with_diarization=with_diarization,
                                max_speakers=max_speakers,
                                progress_cb=self._batch_progress_cb(pending),
                                context=context,
                            )
                        )
                except BatchFileError as exc:
                    job["status"] = "failed"
                    job["error"] = exc.payload
                except Exception as exc:  # noqa: BLE001
                    log.exception("batch transcription failed for %s", job["name"])
                    job["status"] = "failed"
                    job["error"] = msg(
                        "error.unexpected",
                        message=f"{type(exc).__name__}: {exc}",
                    )
                else:
                    if not segments:
                        job["status"] = "failed"
                        job["error"] = msg("error.noDataToSave")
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
                                segments,
                                preserve_existing=True,
                                them_name=context.them_name,
                                me_name=context.me_name,
                            )
                            if (
                                context.glossary_auto_apply
                                and context.glossary_entries
                            ):
                                # Deterministic canonical-spelling pass with
                                # the frozen admission entries, on the
                                # batch-local segments only: no workspace
                                # Undo, no workspace state (BUG-012).
                                from transcribe.glossary import apply_entries

                                apply_entries(segments, context.glossary_entries)
                            with self._output_guard():
                                write_both(
                                    segments,
                                    stem=job["stem"],
                                    wav_paths={"me": Path(job["dest"])},
                                    delete_wav=context.delete_wav,
                                )
                                # Every engine gets its provenance sidecar
                                # next to the transcripts, carrying the
                                # frozen engine/model/language (BUG-012):
                                # the two offline finals are "final"/
                                # "offline", the others "improved"/"final".
                                quality, method = (
                                    ("final", "offline")
                                    if context.engine in ("native", "nemotron")
                                    else ("improved", "final")
                                )
                                save_transcription_metadata(
                                    job["stem"],
                                    quality,
                                    method,
                                    context.model,
                                    context.language,
                                    engine=context.engine,
                                    mode="room",
                                    stamp_saved_at=True,
                                )
                        except Exception as exc:  # noqa: BLE001
                            log.exception("batch save failed for %s", job["name"])
                            job["status"] = "failed"
                            job["error"] = msg(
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
                        job["error"] = msg(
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
        context: Optional[_BatchContext] = None,
    ) -> tuple[list, Optional[dict]]:
        """Transcribe one imported audio file as a Room input (batch path).

        Mirrors the room branch of the single-file ``_start_transcription``
        worker so the two flows cannot drift: credential activation, cloud
        probe, engine-readiness checks, glossary params, the pooled local
        engine, and the pyannote-failure fallback are identical. The optional
        ``context`` carries the batch-admission snapshot (engine/model/
        language/prompt); a direct call without one snapshots at entry.
        Returns ``(segments, diarization_warning)`` and raises
        ``BatchFileError`` (carrying a locale-agnostic payload) when the
        engine cannot be reached or a required model is missing, letting the
        batch driver isolate the failure to one file.
        """
        from credentials import activate_tokens
        from transcribe.fallback import probe_cloud
        from transcribe.params import default_params
        from transcribe import pipeline

        if context is None:
            context = self._snapshot_batch_context()
        engine_key = context.engine
        language = context.language
        engine_model = context.model
        try:
            activate_tokens(
                self._groq_key,
                self._hf_key,
                self._openrouter_key,
                getattr(self, "_custom_api_key", "") or "",
                getattr(self, "_cerebras_key", "") or "",
            )
        except Exception as exc:  # noqa: BLE001
            log.exception("credential activation failed")
            raise BatchFileError(msg("error.keysFailed", message=str(exc))) from exc
        probe = probe_cloud(engine_key)
        if not probe.ok:
            raise BatchFileError(probe.message)
        model_error = self._check_required_models_ready(
            engine_key=engine_key,
            mode_key="room",
            with_diarization=with_diarization,
            engine_model=engine_model,
        )
        if model_error is not None:
            raise BatchFileError(model_error)
        params = default_params(language, context.glossary_prompt)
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
            diarization_warning = msg("warn.diarizationFailed", message=str(exc))
        return segments, diarization_warning

    def _begin_transcription(
        self,
        preserve_transcript: bool = False,
        *,
        cancel_event: threading.Event | None = None,
        cancel_snapshot: dict | None = None,
        keep_results: bool = False,
    ) -> bool:
        """Claim the transcription slot.

        ``keep_results``: the pass replaces the open meeting's text (Improve,
        Transcribe again). Its summary and answers stay on screen, and the
        content generation stays, until the new text is committed
        (``_replace_results_locked``); otherwise they reset here.
        """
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
            self._results_on_old_text = keep_results
            self._transcription_last_signal = time.monotonic()
            self._transcription_stalled = False
            if not keep_results:
                self._content_gen += 1
                self._analysis_state = "idle"
                self._analysis_error = ""
                self._last_analysis = None
                self._analysis_saved = False
                self._question_state = "idle"
                self._question_error = ""
                self._question_history = []
            with self._gen_lock:
                self._gen += 1
        self._put("transcription_state", "running")
        self._put("has_transcript", preserve_transcript)
        self._put("results_on_old_text", keep_results)
        if not keep_results:
            self._put("analysis_state", "idle")
            self._put("analysis_error", "")
            self._put("analysis_done", None)
            self._put("analysis_saved", False)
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
                "analysis_saved": bool(
                    getattr(self, "_analysis_saved", False)
                ),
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
                "transcript_replaced": bool(
                    getattr(self, "_transcript_replaced", False)
                ),
            }

    def _apply_transcription_snapshot(self, snapshot: dict) -> list:
        """Restore the snapshot's workspace fields; ``_transcribe_state_lock``
        must already be held by the caller.

        Split from the event publication (``_restore_transcription_snapshot``)
        so ``cancel_transcription`` can apply the fields inside the same
        ``_transcribe_state_lock`` acquisition that publishes
        ``_transcribing = False`` (BUG-002b): bridge actions that read the
        ``_last_*`` fields from their own threads then see either the full
        pre- or the full post-cancel state, never segments of one pass mixed
        with the stem/wavs of another. Returns the deep-copied segments for
        the event payloads.
        """
        segments = copy.deepcopy(snapshot.get("segments", []))
        # Capture the LIVE pending title before the snapshot overwrites the
        # buffer: a name typed while the cancelled pass was running went to
        # RAM (the workspace was transcribing, so edits could not reach
        # meta), and the snapshot's own value is the pre-pass one (F2).
        ram_pending_title = getattr(self, "_meeting_title", "")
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
        self._transcript_replaced = bool(snapshot.get("transcript_replaced", False))
        # A pass that kept the summary and answers on screen (Improve) never
        # reset them, and results made during it stay as ordinary ones.
        if not snapshot.get("keep_results"):
            self._last_analysis = copy.deepcopy(snapshot.get("analysis"))
            self._analysis_saved = bool(snapshot.get("analysis_saved", False))
            self._analysis_state = snapshot.get("analysis_state", "idle")
            self._analysis_error = copy.deepcopy(snapshot.get("analysis_error", ""))
            self._question_history = copy.deepcopy(snapshot.get("question_history", []))
            self._question_state = snapshot.get("question_state", "idle")
            self._question_error = copy.deepcopy(snapshot.get("question_error", ""))
        self._results_on_old_text = False
        # A pending title typed while the re-transcription ran belongs to
        # the open saved meeting, not to whatever recording comes next:
        # persist it at the cancel boundary so it cannot end up orphaned
        # in RAM or leak into the next meeting (BUG-001). Prefer the LIVE
        # RAM value (typed during the pass, F2); the snapshot's own value
        # covers a name that was pending before the pass even started.
        flush_title = ram_pending_title or self._meeting_title
        if self._loaded_stem and flush_title:
            try:
                from output import save_meeting_title

                save_meeting_title(self._loaded_stem, flush_title)
                self._meeting_title = ""
            except (OSError, ValueError) as exc:
                log.warning("restore meeting title flush failed: %s", exc)
        return segments

    def _restore_transcription_snapshot(self, snapshot: dict) -> None:
        """Restore the pre-transcription workspace and publish it to the UI."""
        with self._transcribe_state_lock:
            segments = self._apply_transcription_snapshot(snapshot)
        self._publish_transcription_restore(segments)

    def _publish_transcription_restore(self, segments: list) -> None:
        """Emit the workspace-repopulation events for a restored snapshot."""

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
        self._put("analysis_done", getattr(self, "_last_analysis", None))
        self._put("analysis_saved", getattr(self, "_analysis_saved", False))
        self._put("analysis_job", bool(getattr(self, "_analyzing", False)))
        self._put("analysis_state", getattr(self, "_analysis_state", "idle"))
        self._put("analysis_error", getattr(self, "_analysis_error", ""))
        self._put("question_job", bool(getattr(self, "_question_job_active", False)))
        self._put("question_restore", list(getattr(self, "_question_history", []) or []))
        self._put("question_state", getattr(self, "_question_state", "idle"))
        self._put("question_error", getattr(self, "_question_error", ""))
        self._put("results_on_old_text", False)
        self._transcription_stalled = False
        self._put("transcription_stalled", self._stall_payload())
        self._put("meeting_context", self._loaded_meeting_context_payload())

    def _stall_payload(self) -> dict:
        """``{stalled, seconds}`` for the ``transcription_stalled`` event."""
        stalled = bool(getattr(self, "_transcription_stalled", False))
        seconds = 0
        if stalled:
            last = getattr(self, "_transcription_last_signal", None)
            seconds = int(time.monotonic() - last) if last is not None else 0
        return {"stalled": stalled, "seconds": seconds}

    def _check_transcription_stall(self, generation: int, now: float | None = None):
        """Report a pass that has sent nothing for ``_STALL_SECONDS``.

        Returns ``None`` once that pass is over (the watchdog stops), else
        whether it is reported as stalled. A new signal clears the report.
        """
        with self._gen_lock:
            if generation != self._gen:
                return None
        if not getattr(self, "_transcribing", False):
            return None
        now = time.monotonic() if now is None else now
        last = getattr(self, "_transcription_last_signal", now)
        silent = max(0.0, now - last)
        stalled = silent >= _STALL_SECONDS
        if stalled != bool(getattr(self, "_transcription_stalled", False)):
            self._transcription_stalled = stalled
            if stalled:
                log.warning("transcription pass sent nothing for %d s", int(silent))
            self._put("transcription_stalled", {"stalled": stalled, "seconds": int(silent)})
        return stalled

    def _watch_transcription(self, generation: int) -> None:
        """Watchdog of one pass; the thread ends with the pass."""
        wake = threading.Event()
        while True:
            wake.wait(_STALL_CHECK_SECONDS)
            if self._check_transcription_stall(generation) is None:
                return

    def _loaded_meeting_context_payload(self) -> dict:
        """``meeting_context`` payload from persisted truth, not RAM buffers.

        For the open saved meeting the sidebar fields must show the values
        on disk / in the segments — the RAM buffers are empty by design
        (``load_meeting`` clears them, and commits consume them). An empty
        RAM title pushed with ``loaded: true`` blanked the field (F3) and,
        before the echo guard, erased the stored title outright
        (BUG-001a). The "them" name comes from the workspace segments, the
        same source ``load_meeting`` prefills from.
        """
        context_them_name = getattr(self, "_them_name", "")
        context_title = getattr(self, "_meeting_title", "")
        if getattr(self, "_loaded_stem", None):
            context_them_name = self._call_them_name(
                getattr(self, "_last_segments", [])
            )
            try:
                from output import load_meeting_title

                context_title = load_meeting_title(self._loaded_stem)
            except (OSError, ValueError) as exc:
                log.warning("meeting context title read failed: %s", exc)
        return {
            "meeting_glossary": list(getattr(self, "_meeting_glossary", [])),
            "them_name": context_them_name,
            "meeting_title": context_title,
            "loaded": getattr(self, "_loaded_stem", None) is not None,
            "mode": getattr(self, "_last_mode", "call"),
        }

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
            self._results_on_old_text = False
            self._transcription_stalled = False
        self._update_tray_tooltip(f"Me/Them Recorder {APP_VERSION}")
        send("transcription_state", state)
        send("has_transcript", has_transcript)
        send("results_on_old_text", False)
        send("transcription_stalled", self._stall_payload())

    def _replay_offline(
        self, wavs, language, put, cancel_event, progress, model_id,
        start_at: dict | None = None,
    ):
        """Decode the saved channels into the Nemotron offline final.

        Replaces the Whisper/Groq pipeline for the ``nemotron`` engine: the
        same live streaming model that drew the Quick draft replays over the
        full source files, so the final pass reuses one proven
        segmentation/timestamping implementation instead of a second engine.
        ``start_at`` leaves out the first seconds of a channel (BUG-122).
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
        try:
            return decode_recording(
                paths,
                model_id,
                language,
                progress=lambda fraction: progress(
                    int(fraction * 1000), 1000
                ),
                cancel=cancel_event,
                **({"start_at": start_at} if start_at else {}),
            )
        except OfflineDecodeCancelled:
            raise TranscriptionCancelled()
        except Exception as exc:  # noqa: BLE001
            if cancel_event.is_set():
                # The progress callback raised inside the decoder, or a Start
                # took the runtime away: a stopped pass, not a failed one.
                raise TranscriptionCancelled() from exc
            raise RuntimeError(str(exc)) from exc

    def _run_pass_engine(
        self,
        *,
        engine_key: str,
        engine_model,
        language: str,
        mode_key: str,
        wavs: dict,
        with_diarization: bool,
        max_speakers: Optional[int],
        glossary_prompt: str,
        reuse_cached_engine: bool,
        cancel_event: threading.Event,
        put,
        start_at: dict | None = None,
    ) -> tuple[list, dict | None]:
        """Run one pass's engine over saved channels.

        Shared by the workspace pass and the deferred queue (REC-006). Returns
        ``(segments, diarization_warning)`` with stable speaker ids for
        Room/Online; raises ``PassRefused`` when the pass cannot start and
        ``TranscriptionCancelled`` once ``cancel_event`` is set.
        """
        diarization_warning = None
        if engine_key == "native":
            from transcribe.native_engine import language_hint_for

            requested = None if language == "auto" else language
            _hint, fell_back = language_hint_for(
                engine_model or self.settings.native_model, requested
            )
            if fell_back:
                put("warn", msg("warn.nativeLanguageFallback"))

        def progress(done, total):
            if cancel_event.is_set():
                raise TranscriptionCancelled()
            if total:
                put("progress", (done, total))

        if engine_key == "nemotron":
            # The Nemotron final is a replay of the saved channels through
            # the live runtime: no cloud probe, no credential-bound Whisper
            # pipeline, no cached engine.
            segments = self._replay_offline(
                dict(wavs), language, put, cancel_event, progress, engine_model,
                **({"start_at": start_at} if start_at else {}),
            )
        else:
            from transcribe.fallback import probe_cloud

            probe = probe_cloud(engine_key)
            if not probe.ok:
                raise PassRefused(probe.message)
            model_error = self._check_required_models_ready(
                engine_key=engine_key,
                mode_key=mode_key,
                with_diarization=with_diarization,
                engine_model=engine_model,
            )
            if model_error is not None:
                raise PassRefused(model_error)
            from transcribe.params import default_params
            from transcribe import pipeline

            params = default_params(language, glossary_prompt)
            if mode_key in ("call", "online"):
                args = (wavs["me"], wavs["them"], engine_key)
            else:
                args = (wavs.get("me") or next(iter(wavs.values())), engine_key)

            # The pipeline reports coarse stages (transcribing vs. speaker
            # separation) that granular (done, total) progress cannot
            # express — pyannote/runtime diarization emits no progress of its
            # own, so the UI needs the stage to stay truthful.
            def stage(key: str) -> None:
                if cancel_event.is_set():
                    raise TranscriptionCancelled()
                put("transcription_stage", key)

            cached_engine = None
            if engine_key == "local" or (reuse_cached_engine and mode_key != "room"):
                from transcribe.engine_pool import get_engine

                cached_engine = get_engine(engine_key, engine_model)
            if mode_key == "call":
                segments = pipeline.transcribe_call(
                    *args,
                    params=params,
                    progress=progress,
                    stage=stage,
                    engine_model=engine_model,
                    engine=cached_engine,
                )
            elif mode_key == "online":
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
                    diarization_warning = msg(
                        "warn.diarizationFailed", message=str(exc),
                    )
            else:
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
                    diarization_warning = msg(
                        "warn.diarizationFailed", message=str(exc),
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
                diarization_warning = msg("warn.diarizationNoSpeakers")
        if mode_key in ("room", "online"):
            from diarize.assign import assign_speaker_ids

            assign_speaker_ids(segments)
        return segments, diarization_warning

    @staticmethod
    def _pass_result_provenance(
        engine_key: str,
        mode_key: str,
        with_diarization: bool,
        result_quality: Optional[str],
    ) -> tuple[str, str, bool]:
        """``(quality, method, remote_speakers_combined)`` of a pass result.

        The Nemotron replay and the native offline engine are the offline
        final on the post-Stop path; an improve replay pins "improved"
        instead. The offline replay never diarizes: for Nemotron the online
        loopback is inherently one combined remote voice.
        """
        offline = engine_key in ("nemotron", "native")
        quality = result_quality or ("final" if offline else "improved")
        method = "offline" if offline else "final"
        combined = bool(
            mode_key == "online"
            and (engine_key == "nemotron" or not with_diarization)
        )
        return quality, method, combined

    def _name_pass_segments(
        self,
        segments: list,
        *,
        mode_key: str,
        with_diarization: bool,
        speaker_names: dict,
        them_name: str,
    ) -> None:
        """Give a pass result its roles and display names, in place."""
        if mode_key == "room" and with_diarization:
            from diarize.assign import assign_me_them

            assign_me_them(segments)
        if mode_key == "online":
            # Keep the compatible role key for styling/output while retaining
            # the stable numbered identity for each remote voice. The mic
            # segments already carry the "me" role.
            for segment in segments:
                if segment.speaker_id:
                    segment.speaker = "them"
        if mode_key in ("room", "online"):
            self._apply_speaker_name_map(segments, dict(speaker_names or {}))
            if mode_key == "online":
                self._apply_role_display_names(segments, them_name=them_name)
        else:
            self._apply_role_display_names(segments, them_name=them_name)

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
        kind: str = "retranscribe",
    ) -> bool:
        """Start one transcription pass on a worker thread.

        ``kind`` says what the pass is for: ``post_stop`` (the final pass a
        Stop schedules; a new Start may interrupt it, REC-006), ``improve``,
        ``retranscribe`` (Transcribe again / Retry) or ``import``.
        """
        if result_quality is not None and result_quality != "improved":
            raise ValueError(f"unsupported result_quality: {result_quality!r}")
        if getattr(self, "_batch_running", False):
            self._put("error", msg("error.batchRunning"))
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
        mode_key = capture_mode(mode_key or self.settings.mode)
        if mode_key in ("call", "online") and ("me" not in wavs or "them" not in wavs):
            self._put("error", msg("error.noChannelsCall"))
            return False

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
            draft_hint = draft_language_hint(draft_snapshot)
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
        # Improve and Transcribe again over the open meeting's final text keep
        # its summary and answers until the new text lands (TRN-007).
        keep_results = bool(
            invalidate_saved_analysis
            and kind in ("improve", "retranscribe")
            and stem == getattr(self, "_last_stem", "")
        )
        cancel_event = threading.Event()
        cancel_snapshot = self._transcription_snapshot()
        cancel_snapshot["keep_results"] = keep_results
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
        # Published with ``_transcribing`` below, so admission knows whether
        # a new Start may defer this pass. The job is what the deferred
        # queue needs to run the same pass later (REC-006).
        self._transcription_kind = kind
        self._transcription_engine_key = engine_key
        self._transcription_job = {
            "stem": stem,
            "wavs": dict(wav_snapshot),
            "mode": mode_key,
            "engine": engine_key,
            "model": engine_model,
            "language": language,
            "with_diarization": with_diarization,
            "max_speakers": max_speakers,
            "glossary_prompt": (
                self._glossary_prompt()
                if glossary_prompt_override is None
                else glossary_prompt_override
            ),
            "glossary_entries": (
                list(getattr(self.settings, "glossary", []) or [])
                + list(getattr(self, "_meeting_glossary", []) or [])
                if glossary_entries is None
                else list(glossary_entries)
            ),
            "reuse_cached_engine": reuse_cached_engine,
            "result_quality": result_quality,
            "them_name": role_them_name,
            "speaker_names": dict(
                getattr(self, "_meeting_speaker_names", {}).get(stem, {})
            ),
        }
        if not self._begin_transcription(
            preserve_transcript=has_draft,
            cancel_event=cancel_event,
            cancel_snapshot=cancel_snapshot,
            keep_results=keep_results,
        ):
            self._put("error", msg("error.transcriptionRunning"))
            return False
        # Any fresh transcription replaces the workspace, so it also closes the
        # loaded-meeting edit mode (covers ``transcribe_last`` retries, where
        # ``start_recording``/import did not run to clear ``_loaded_stem``).
        self._loaded_stem = None
        # Questions asked during the recording (live drawer) become the
        # workspace thread: the auto-save below writes them into .qa.json.
        if not keep_results:
            self._adopt_live_questions()
        with self._gen_lock:
            with self._events.mutex:
                # Drop stale streaming events (partial/progress/done) from a previous
                # transcription, but keep recording/control-state events
                # that stop_recording just pushed — otherwise the UI stays stuck "recording".
                kept = [
                    event
                    for event in self._events.queue
                    if event[0] in transcription_control_events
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
                # Any event of this pass is a sign of life for the watchdog;
                # a stall report it made is withdrawn by the next one.
                self._transcription_last_signal = time.monotonic()
                self._events.put((kind, payload))
            if getattr(self, "_transcription_stalled", False):
                self._check_transcription_stall(gen)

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
                activate_tokens(
                    self._groq_key,
                    self._hf_key,
                    self._openrouter_key,
                    getattr(self, "_custom_api_key", "") or "",
                    getattr(self, "_cerebras_key", "") or "",
                )
            except Exception as exc:  # noqa: BLE001
                log.exception("credential activation failed")
                put("error", msg("error.keysFailed", message=str(exc)))
                put("status", msg("status.transcriptionError"))
                self._finish_transcription(
                    "error", has_draft, put,
                    generation=gen,
                    draft_segments=(draft_snapshot if recovery_is_draft else []),
                    stem=stem,
                    wavs=wav_snapshot,
                )
                return False

        # No titlebar status for transcription: the right sidebar stage card
        # owns that progress end to end (the frontend drops these legacy
        # keys anyway).
        put("transcription_warning", "")

        def worker():
            results_reset = False
            try:
                try:
                    segments, diarization_warning = self._run_pass_engine(
                        engine_key=engine_key,
                        engine_model=engine_model,
                        language=language,
                        mode_key=mode_key,
                        wavs=wav_snapshot,
                        with_diarization=with_diarization,
                        max_speakers=max_speakers,
                        glossary_prompt=(
                            self._glossary_prompt()
                            if glossary_prompt_override is None
                            else glossary_prompt_override
                        ),
                        reuse_cached_engine=reuse_cached_engine,
                        cancel_event=cancel_event,
                        put=put,
                    )
                except PassRefused as refused:
                    put("error", refused.message)
                    put("status", msg("status.transcriptionError"))
                    self._finish_transcription(
                        "error", has_draft, put,
                        generation=gen,
                        draft_segments=(draft_snapshot if recovery_is_draft else []),
                        stem=stem,
                        wavs=wav_snapshot,
                    )
                    return
                quality, quality_method, remote_speakers_combined = (
                    self._pass_result_provenance(
                        engine_key, mode_key, with_diarization, result_quality
                    )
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
                        self._transcript_replaced = True
                    # A diarization warning describes the pass itself, so it
                    # wins over the pass-level fallback banner.
                    self._transcription_warning = (
                        diarization_warning or persistent_warning or ""
                    )
                    if keep_results:
                        # The improved text lands: summary and answers about
                        # the previous text go (owner decision 0.3).
                        results_reset = self._replace_results_locked(stem, put)
                self._name_pass_segments(
                    segments,
                    mode_key=mode_key,
                    with_diarization=with_diarization,
                    speaker_names=dict(
                        getattr(self, "_meeting_speaker_names", {}).get(stem, {})
                    ),
                    them_name=role_them_name,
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
                # The pending title was consumed inside the auto-save (or
                # stays pending when auto-save is disabled, waiting for a
                # manual ``save_outputs``); the ``meeting_context`` payload
                # mirrors whatever remains. ``loaded`` now reflects the
                # saved workspace: after a successful auto-save the sidebar
                # fields edit this meeting's persisted values (BUG-001).
                put(
                    "meeting_context",
                    {
                        "meeting_glossary": [],
                        "them_name": "",
                        "meeting_title": getattr(self, "_meeting_title", ""),
                        "loaded": bool(getattr(self, "_loaded_stem", None)),
                        "mode": getattr(self, "_last_mode", "call"),
                    },
                )
                if results_reset:
                    put("notice", msg("notice.resultsReset"))
                self._finish_transcription(
                    "ready", bool(segments), put,
                    generation=gen,
                    stem=stem,
                    wavs=wav_snapshot,
                )
            except TranscriptionCancelled:
                return
            except BaseException as exc:  # noqa: BLE001
                # SystemExit/KeyboardInterrupt in a worker thread too: the
                # pass must never leave ``_transcribing`` set behind it
                # (UNHANDLED_USE_CASES 2.12).
                log.exception("transcription failed")
                put("error", msg("error.unexpected", message=f"{type(exc).__name__}: {exc}"))
                put("status", msg("status.transcriptionError"))
                keep_draft = bool(has_draft and draft_snapshot)
                self._finish_transcription(
                    "error", keep_draft, put,
                    generation=gen,
                    draft_segments=(draft_snapshot if recovery_is_draft else []),
                    stem=stem,
                    wavs=wav_snapshot,
                )
                if not isinstance(exc, Exception):
                    raise

        thread = threading.Thread(target=worker, name="transcribe", daemon=True)
        self._transcription_thread = thread
        thread.start()
        _WatchdogThread(
            target=self._watch_transcription,
            args=(gen,),
            name="transcribe-watchdog",
            daemon=True,
        ).start()
        return True

    # ---------------------------------------------------------- output
    def _delete_stale_analysis_after_write(self, stem: str) -> None:
        """Remove derived files when a saved transcript's content changed."""
        if not getattr(self, "_transcript_content_dirty", False):
            return
        if stem != getattr(self, "_last_stem", ""):
            return
        from output import delete_saved_analysis, delete_saved_questions

        delete_saved_analysis(stem, out_dir=OUTPUT_DIR)
        if getattr(self, "_transcript_replaced", False):
            # Callers rewrite the current RAM thread right after this, so a
            # question asked on the new text survives the cleanup.
            delete_saved_questions(stem, out_dir=OUTPUT_DIR)
        self._transcript_content_dirty = False
        self._transcript_replaced = False

    def save_outputs(self, delete_wav: bool, title: str = "") -> dict:
        from output import save_transcription_metadata, write_both
        if getattr(self, "_last_stem", "") in getattr(self, "_ephemeral_stems", set()):
            return {"ok": False, "error": msg("ghost.saveMeetingOff")}
        refusal = self._admission_refusal(Action.SAVE_OUTPUTS)
        if refusal is not None:
            return refusal
        if getattr(self, "_last_transcript_is_draft", False):
            return {"ok": False, "error": msg("error.draftNotFinal")}
        if not self._last_segments:
            return {"ok": False, "error": msg("error.noDataToSave")}
        if not self._last_stem:
            # Never persist workspace results under a made-up stem (BUG-002):
            # the "meeting" fallback once wrote orphan files into output/.
            return {"ok": False, "error": msg("error.noDataToSave")}
        # Analysis and Q&A use deep-copied transcript snapshots, so persisting
        # the completed transcript is independent of either background worker.
        self._apply_role_display_names(
            self._last_segments,
            preserve_existing=True,
        )
        quality = getattr(self, "_last_transcript_quality", "") or "unknown"
        # Only a fully improved transcript may take the source audio with it:
        # quick still owes an Improve pass, final keeps the audio for a
        # re-transcribe, and unknown (legacy sidecar) must never silently
        # delete the only retry input.
        delete_source = bool(delete_wav) and quality == "improved"
        try:
            with self._output_guard():
                paths = write_both(
                    self._last_segments, stem=self._last_stem,
                    wav_paths={k: Path(v) for k, v in self._last_wavs.items()},
                    delete_wav=delete_source,
                )
                save_transcription_metadata(
                    self._last_stem,
                    quality,
                    getattr(self, "_last_transcription_method", ""),
                    getattr(self, "_last_transcription_model_id", ""),
                    getattr(self, "_last_transcription_language", ""),
                    engine=getattr(self, "_last_transcription_engine", ""),
                    remote_speakers_combined=bool(
                        getattr(self, "_last_remote_speakers_combined", False)
                    ),
                    mode=getattr(self, "_last_mode", ""),
                    meeting_glossary=(
                        getattr(self, "_last_meeting_glossary", [])
                        if quality == "quick"
                        else []
                    ),
                )
                self._delete_stale_analysis_after_write(self._last_stem)
                from output import write_qa_history
                write_qa_history(
                    list(getattr(self, "_question_history", [])),
                    self._last_stem,
                )
                effective_title = (title or getattr(self, "_meeting_title", "")).strip()
                if effective_title:
                    try:
                        from output import save_meeting_title
                        save_meeting_title(self._last_stem, effective_title)
                    except (OSError, ValueError):
                        pass
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": msg("error.unexpected", message=str(exc))}
        # The pending title is consumed by this save (auto-save consumed it
        # at final completion otherwise); the take is atomic and marks the
        # saved meeting as the open workspace, so later title edits persist
        # into its meta instead of pending for the next recording
        # (BUG-001/001b).
        self._mark_saved_meeting_loaded(self._last_stem)
        undo = getattr(self, "_template_apply_undo", None)
        if isinstance(undo, dict):
            undo["saved_after_apply"] = True
        self._put("status", msg("status.savedFile", name=paths["txt"].name))
        if delete_source:
            self._last_wavs = {
                key: value for key, value in self._last_wavs.items()
                if Path(value).exists()
            }
            self._put("has_wav", bool(self._last_wavs))
            self._put("storage", _recordings_storage_state())
        self._emit_meeting_history()
        self._put("meeting_context", self._loaded_meeting_context_payload())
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
        stem = stem or getattr(self, "_last_stem", None)
        if not stem:
            # Same BUG-002 rule as save_outputs: never write results under a
            # made-up stem; a final pass without one is a bug, not a target.
            log.warning("auto-save transcript skipped: no meeting stem")
            return False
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
                        mode=getattr(self, "_last_mode", ""),
                        stamp_saved_at=True,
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
                # The pending title is taken inside the SAME lock section
                # that wrote the transcript (F5): a separately generation-
                # gated take could observe a cancel's generation bump that
                # happened after the files were written, skip itself, and
                # leave the typed name stranded in RAM — the next recording
                # would have inherited it. This also marks the saved stem
                # as the open workspace (BUG-001) atomically with the save.
                self._take_pending_title_locked(stem)
            put("status", msg("status.savedFile", name=paths["txt"].name))
            if delete_wav:
                self._last_wavs = {
                    key: value for key, value in self._last_wavs.items()
                    if Path(value).exists()
                }
                put("has_wav", bool(self._last_wavs))
                put("storage", _recordings_storage_state())
            # The pending title already landed on the transcript inside the
            # lock section above (same acquisition that wrote the files, so
            # a cancel bumping the generation mid-save cannot strand the
            # typed name anymore — F5); the history emit afterwards carries
            # it into the snapshot the workspace header falls back to.
            self._emit_meeting_history()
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
        stem = stem or getattr(self, "_last_stem", None)
        if not stem:
            # A draft without a stem has nowhere honest to live (BUG-002):
            # the old "meeting" fallback wrote unrelated recordings into one
            # shared orphan stem (the output/meeting.meta.json artifact,
            # 2026-10-12).
            log.warning("auto-save draft skipped: no meeting stem")
            return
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
                from output import stamp_recording_metadata

                stamp_recording_metadata(
                    stem, mode=str(getattr(self, "_last_mode", ""))
                )
                # The draft must also carry the pending title: if the final
                # pass never completes, the RAM buffer dies with the process
                # and the typed name is unrecoverable (BUG-001c). Peek
                # without consuming — a later successful final pass still
                # owns the authoritative write.
                pending_title = getattr(self, "_meeting_title", "")
                if pending_title:
                    from output import save_meeting_title

                    save_meeting_title(stem, pending_title)
            put("status", msg("status.draftSaved", name=paths["txt"].name))
            put("draft_saved", True)
            self._emit_meeting_history()
        except Exception as exc:  # noqa: BLE001
            log.warning("auto-save draft failed: %s", exc)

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
                "error": msg("error.copyFailed", message=str(exc)),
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
            return {"ok": False, "error": msg(exc.key, **exc.params)}
        return {"ok": True, "clients": mcp_registration.clients_state()}

    def disconnect_mcp_client(self, client: str) -> dict:
        try:
            mcp_registration.disconnect_client(client)
        except mcp_registration.McpRegistrationError as exc:
            return {"ok": False, "error": msg(exc.key, **exc.params)}
        return {"ok": True, "clients": mcp_registration.clients_state()}

    def copy_telegram_contact(self) -> dict:
        return self._copy_contact_value(CONTACT_TELEGRAM, "Telegram")

    def copy_email_contact(self) -> dict:
        return self._copy_contact_value(CONTACT_EMAIL, "email")

    def copy_transcript(self, text: str) -> dict:
        try:
            _set_clipboard(text)
        except Exception as exc:  # noqa: BLE001
            log.warning("copy to clipboard failed: %s", exc)
            return {"ok": False, "error": msg("error.copyFailed", message=str(exc))}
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

    def set_window_placement(self, controller) -> None:
        """Attach the host-owned work-area expander (not exposed to JavaScript)."""
        self._placement = controller

    def set_fullscreen(self, enabled: bool) -> dict:
        """Expand the frameless window over the monitor work area, or return.

        The Windows taskbar stays visible — this is a work-area expansion, not
        a monitor-covering full screen. The host owns the window handle and
        attaches the expander once the window is shown; until then (or on a
        lightweight host) the request is refused instead of pretending. The
        new state is persisted immediately and published as a ``settings``
        event.
        """
        target = bool(enabled)
        current = bool(getattr(self, "_fullscreen", self.settings.window_fullscreen))
        placement = getattr(self, "_placement", None)
        if target != current:
            if placement is None or not placement.set(target):
                return {"ok": False, "fullscreen": current}
            self._fullscreen = target
            self.settings.window_fullscreen = target
            self._persist_settings()
            self._put("settings", {"window_fullscreen": target})
        return {"ok": True, "fullscreen": target}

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
        deadline = time.monotonic() + exit_analysis_wait_seconds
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
        # The Meet auto-record watcher skips its ticks while ``_closing`` is
        # set, so no auto start races this shutdown; a refused close resumes it.
        # Level probes hold the devices: release them before the window goes.
        try:
            self.sound_check_stop()
        except Exception:  # noqa: BLE001 - a probe must never block the exit
            log.debug("sound check close failed", exc_info=True)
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
        if self._recording_save_pending():
            self._closing = False
            self._put("warn", msg("error.waitSavePrevious"))
            return False
        # Exit cancels interview generation and force-saves after the last
        # capture drain. A failed save keeps the RAM session: reset _closing
        # and refuse the close, like the audio save-error path above. Hiding
        # to tray is unchanged (the tray only hides the window).
        if not self._interview_handle_prepare_close():
            self._closing = False
            return False
        # A still-pending meeting title must not die with the process: with
        # no recording in flight the workspace holds the last saved meeting,
        # so flush the typed name into its meta (BUG-001). The commit paths
        # normally consume the pending title already; this covers the
        # edge flows that end without one (disabled auto-save, drafts).
        pending_title = getattr(self, "_meeting_title", "")
        if pending_title and getattr(self, "session", None) is None:
            flush_stem = getattr(self, "_last_stem", "") or getattr(
                self, "_loaded_stem", ""
            )
            if flush_stem and flush_stem not in getattr(self, "_ephemeral_stems", set()):
                try:
                    from output import save_meeting_title

                    save_meeting_title(flush_stem, pending_title)
                    self._meeting_title = ""
                except (OSError, ValueError) as exc:
                    log.warning("close-time title flush failed: %s", exc)
        self._local_setup_cancel.set()
        # A batch finishes its current file, then stops; already-saved results
        # stay in history, so a close mid-batch never loses completed work.
        batch_cancel = getattr(self, "_batch_cancel", None)
        if batch_cancel is not None:
            batch_cancel.set()
        # The deferred queue lives in memory only: its meetings keep their
        # quick text and the normal Improve after the restart (REC-006).
        running_deferred = getattr(self, "_deferred_running", None)
        if isinstance(running_deferred, dict):
            running_deferred["_cancel"].set()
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
        self.settings.input_device = device_identity(self._choice_info("mic", self._current_device_label("mic")))
        if not self.settings.loopback_auto:
            self.settings.loopback_device = device_identity(
                self._choice_info("loopback", self._current_device_label("loopback"))
            )
        self._ghost_shutdown()
        self._persist_settings()
        return True

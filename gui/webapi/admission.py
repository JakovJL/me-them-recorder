"""One admission table for every gated user action.

Each bridge method that may refuse because other work is running asks
``admit(action, state)`` instead of reading the work flags itself, and the
frontend receives the same decisions through the ``admission`` event, so the
two sides can never disagree about what is allowed.

Every refusal names the resource it protects (see
``docs/superpowers/specs/2026-11-27-ui-admission-design.md`` section 3.1); a
lock without a resource is a bug. The table below encodes the behavior of the
gates it replaced, cell for cell (stage 1); later stages change cells here and
in ``tests/test_admission_table.py`` together.

Work flags (``session``, ``_saving_recording``, ``_transcribing``,
``_batch_running``, ``_analyzing``, ``_asking_question``,
``_local_setup_thread``) are ``WorkFlag`` descriptors: every assignment
anywhere publishes a fresh ``admission`` event when a decision changed.
"""
from __future__ import annotations

import enum
import itertools
import threading
from dataclasses import dataclass

from gui.webapi._common import msg


class Action(str, enum.Enum):
    START_RECORDING = "start_recording"
    IMPROVE_TRANSCRIPT = "improve_transcript"
    TRANSCRIBE_LAST = "transcribe_last"
    IMPORT_AUDIO = "import_audio"
    SAVE_OUTPUTS = "save_outputs"
    APPLY_GLOSSARY = "apply_glossary"
    UNDO_GLOSSARY = "undo_glossary"
    ANALYZE_TRANSCRIPT = "analyze_transcript"
    ASK_TRANSCRIPT = "ask_transcript"
    SAVE_ANALYSIS = "save_analysis"
    LOAD_MEETING = "load_meeting"
    RENAME_MEETING = "rename_meeting"
    DELETE_MEETING = "delete_meeting"
    EXPORT_MEETING = "export_meeting"
    CLEAR_RECORDINGS = "clear_recordings"
    SPEAKER_NAMES = "speaker_names"
    CAPTURE_CONFIG = "capture_config"
    ENGINE_CONFIG = "engine_config"
    POST_STOP_CONFIG = "post_stop_config"
    ANALYSIS_SETTINGS = "analysis_settings"
    AI_SWITCH = "ai_switch"
    CREDENTIALS_SAVE = "credentials_save"
    CREDENTIALS_DELETE = "credentials_delete"
    HOTKEYS = "hotkeys"
    GLOSSARY_GLOBAL = "glossary_global"
    GLOSSARY_TEMPLATES = "glossary_templates"
    GHOST_SAVE_MEETING = "ghost_save_meeting"
    INTERVIEW_PROFILE = "interview_profile"
    INTERVIEW_CHECK = "interview_check"
    SOUND_CHECK = "sound_check"
    MODEL_DOWNLOAD = "model_download"
    MODEL_DELETE = "model_delete"
    MODEL_SETUP = "model_setup"
    INSTALL_UPDATE = "install_update"


@dataclass(frozen=True)
class AdmissionState:
    """Work running right now; the only input of ``admit``."""

    capturing: bool = False  # a RecordingSession exists (also a save error)
    saving: bool = False  # source audio is being written after Stop
    transcribing: bool = False
    batch: bool = False
    setup: bool = False  # the local runtime/model setup thread is alive
    analyzing: bool = False
    asking: bool = False
    pending_save_stems: frozenset = frozenset()


@dataclass(frozen=True)
class Admission:
    ok: bool
    reason: str = ""
    resource: str = ""

    def payload(self) -> dict:
        if self.ok:
            return {"ok": True}
        return {"ok": False, "reason": self.reason, "resource": self.resource}


ALLOWED = Admission(True)

# What each busy flag protects (spec 3.1).
RESOURCE = {
    "capturing": "capture",
    "saving": "unsaved_audio",
    "transcribing": "engine",
    "batch": "engine",
    "setup": "runtime_setup",
    "analyzing": "slot:summary",
    "asking": "slot:question",
}


def _lock(reason: str, *, capture: bool = True, analysis: bool = True) -> tuple:
    """The configuration lock: saving, capture, a pass, a batch, local setup
    and (unless ignored) a running summary or question."""
    flags = ["saving"]
    if capture:
        flags.append("capturing")
    flags += ["transcribing", "batch", "setup"]
    if analysis:
        flags += ["analyzing", "asking"]
    return tuple((flag, reason) for flag in flags)


SETTINGS_LOCKED = "warn.settingsLocked"
WAIT_OP = "error.waitCurrentOp"

# Ordered rules: the first matching busy flag refuses with its reason.
RULES: dict[Action, tuple] = {
    Action.START_RECORDING: (
        ("saving", "error.waitSavePrevious"),
        ("capturing", "error.recordingInProgress"),
        ("transcribing", "error.waitTranscription"),
        ("batch", "error.batchRunning"),
    ),
    Action.IMPROVE_TRANSCRIPT: (
        ("capturing", "error.stopRecordingFirst"),
        ("transcribing", "error.waitTranscription"),
        ("saving", "error.waitSavePrevious"),
        ("batch", "error.batchRunning"),
        ("analyzing", WAIT_OP),
        ("asking", WAIT_OP),
    ),
    Action.TRANSCRIBE_LAST: (
        ("capturing", "error.stopRecordingFirst"),
        ("transcribing", "error.waitTranscription"),
        ("batch", "error.batchRunning"),
    ),
    Action.IMPORT_AUDIO: (
        ("capturing", "error.stopRecordingFirst"),
        ("transcribing", "error.waitTranscription"),
        ("saving", "error.waitSavePrevious"),
        ("batch", "error.batchRunning"),
    ),
    Action.SAVE_OUTPUTS: (
        ("capturing", "error.stopRecordingFirst"),
        ("transcribing", "error.waitTranscription"),
        # The page always disabled Save while a batch drives the workspace;
        # the bridge now refuses it too.
        ("batch", "error.batchRunning"),
    ),
    Action.APPLY_GLOSSARY: (
        ("capturing", "error.stopRecordingFirst"),
        ("transcribing", "error.waitTranscription"),
        ("saving", "error.waitSavePrevious"),
        ("batch", "error.batchRunning"),
        ("analyzing", WAIT_OP),
        ("asking", WAIT_OP),
    ),
    Action.UNDO_GLOSSARY: (
        ("capturing", "error.stopRecordingFirst"),
        ("transcribing", WAIT_OP),
        ("saving", WAIT_OP),
        ("batch", WAIT_OP),
        ("analyzing", WAIT_OP),
        ("asking", WAIT_OP),
    ),
    Action.ANALYZE_TRANSCRIPT: (
        ("capturing", "error.stopRecordingFirst"),
        ("transcribing", WAIT_OP),
        ("analyzing", WAIT_OP),
    ),
    Action.ASK_TRANSCRIPT: (
        ("capturing", "error.stopRecordingFirst"),
        ("transcribing", WAIT_OP),
        ("asking", WAIT_OP),
    ),
    Action.SAVE_ANALYSIS: _lock(WAIT_OP),
    Action.LOAD_MEETING: (
        ("saving", WAIT_OP),
        ("capturing", WAIT_OP),
        ("transcribing", WAIT_OP),
    ),
    Action.RENAME_MEETING: (),
    Action.DELETE_MEETING: _lock(WAIT_OP),
    Action.EXPORT_MEETING: _lock(WAIT_OP),
    Action.CLEAR_RECORDINGS: _lock("warn.clearUnavailable"),
    Action.SPEAKER_NAMES: _lock(SETTINGS_LOCKED),
    Action.CAPTURE_CONFIG: _lock(SETTINGS_LOCKED),
    Action.ENGINE_CONFIG: _lock(SETTINGS_LOCKED, analysis=False),
    Action.POST_STOP_CONFIG: _lock(SETTINGS_LOCKED),
    Action.ANALYSIS_SETTINGS: _lock(SETTINGS_LOCKED),
    Action.AI_SWITCH: _lock(WAIT_OP, capture=False, analysis=False),
    Action.CREDENTIALS_SAVE: _lock(WAIT_OP, capture=False),
    Action.CREDENTIALS_DELETE: _lock(WAIT_OP),
    Action.HOTKEYS: _lock(SETTINGS_LOCKED),
    Action.GLOSSARY_GLOBAL: _lock(SETTINGS_LOCKED),
    Action.GLOSSARY_TEMPLATES: _lock(SETTINGS_LOCKED),
    Action.GHOST_SAVE_MEETING: _lock(SETTINGS_LOCKED, analysis=False),
    Action.INTERVIEW_PROFILE: (
        ("capturing", SETTINGS_LOCKED),
        ("saving", SETTINGS_LOCKED),
        ("transcribing", SETTINGS_LOCKED),
        ("batch", SETTINGS_LOCKED),
    ),
    Action.INTERVIEW_CHECK: (
        ("capturing", "error.interviewCheckRecording"),
        ("saving", "error.interviewCheckRecording"),
    ),
    Action.SOUND_CHECK: _lock(WAIT_OP, analysis=False),
    Action.MODEL_DOWNLOAD: _lock("error.modelsBusy", analysis=False),
    Action.MODEL_DELETE: _lock("error.modelsBusy"),
    Action.MODEL_SETUP: _lock(WAIT_OP),
    Action.INSTALL_UPDATE: _lock("error.updateBusy"),
}


def admit(action: Action, state: AdmissionState, *, stem: str | None = None) -> Admission:
    """Decide one action. ``stem`` narrows per-meeting actions."""
    if (
        action is Action.DELETE_MEETING
        and stem is not None
        and stem in state.pending_save_stems
    ):
        return Admission(False, "error.waitSavePrevious", "stem")
    for flag, reason in RULES[action]:
        if getattr(state, flag):
            return Admission(False, reason, RESOURCE[flag])
    return ALLOWED


class WorkFlag:
    """A work-state attribute that republishes admission when it changes."""

    def __init__(self, default=False) -> None:
        self.default = default

    def __set_name__(self, owner, name: str) -> None:
        self.slot = "_workflag_" + name.lstrip("_")

    def __get__(self, obj, objtype=None):
        if obj is None:
            return self
        return obj.__dict__.get(self.slot, self.default)

    def __set__(self, obj, value) -> None:
        old = obj.__dict__.get(self.slot, self.default)
        obj.__dict__[self.slot] = value
        if old is not value:
            publish = getattr(obj, "_publish_admission", None)
            if publish is not None:
                publish()


_revisions = itertools.count(1)


class AdmissionMixin:
    session = WorkFlag(None)
    _saving_recording = WorkFlag(False)
    _transcribing = WorkFlag(False)
    _batch_running = WorkFlag(False)
    _analyzing = WorkFlag(False)
    _asking_question = WorkFlag(False)
    _local_setup_thread = WorkFlag(None)

    def _pending_save_stems(self) -> frozenset:
        # Lock-free on purpose: flag setters may run while the saves lock is
        # held. A key snapshot can race a resize; retry instead of locking.
        saves = self.__dict__.get("_recording_saves") or {}
        for _ in range(5):
            try:
                return frozenset(saves)
            except RuntimeError:
                continue
        return frozenset()

    def _admission_state(self) -> AdmissionState:
        setup_thread = self._local_setup_thread
        return AdmissionState(
            capturing=self.session is not None,
            saving=bool(self._saving_recording),
            transcribing=bool(self._transcribing),
            batch=bool(self._batch_running),
            setup=bool(setup_thread is not None and setup_thread.is_alive()),
            analyzing=bool(self._analyzing),
            asking=bool(self._asking_question),
            pending_save_stems=self._pending_save_stems(),
        )

    def _admit(self, action: Action, stem: str | None = None) -> Admission:
        return admit(action, self._admission_state(), stem=stem)

    def _admission_refusal(self, action: Action, stem: str | None = None) -> dict | None:
        """The bridge refusal dict for ``action``, or ``None`` when allowed."""
        decision = self._admit(action, stem)
        if decision.ok:
            return None
        return {"ok": False, "error": msg(decision.reason)}

    def _reject_unadmitted(self, action: Action) -> bool:
        """Refuse a settings change with the ``warn.settingsLocked`` toast."""
        if self._admit(action).ok:
            return False
        self._put("warn", msg("warn.settingsLocked"))
        return True

    def _admission_payload(self) -> dict:
        state = self._admission_state()
        return {
            "actions": {
                action.value: admit(action, state).payload() for action in Action
            },
            "pending_save_stems": sorted(state.pending_save_stems),
        }

    def _publish_admission(self) -> None:
        """Send the ``admission`` event when any decision changed."""
        if getattr(self, "_events", None) is None:
            return
        lock = self.__dict__.setdefault("_admission_lock", threading.Lock())
        with lock:
            body = self._admission_payload()
            if body == self.__dict__.get("_admission_last"):
                return
            self.__dict__["_admission_last"] = body
            self._put("admission", {"rev": next(_revisions), **body})

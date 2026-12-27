"""One admission table for every gated user action.

Each bridge method that may refuse because other work is running asks
``admit(action, state)`` instead of reading the work flags itself, and the
frontend receives the same decisions through the ``admission`` event, so the
two sides can never disagree about what is allowed.

Every refusal names the resource it protects (see
``docs/superpowers/specs/2026-11-27-ui-admission-design.md`` section 3.1); a
lock without a resource is a bug. The table below encodes the behavior of the
gates it replaced, cell for cell (stage 1); later stages change cells here and
in ``tests/test_admission_table.py`` together. Stage 2 (owner decisions
2026-11-27) removed the locks that protected nothing: rename, delete and
export only wait for work on the same meeting (``busy_stems``), and
settings that no running work reads stay editable.

Stages 3 and 4 (REC-006): Start during the previous meeting's post-Stop pass,
or during a deferred pass, is allowed and marked ``defers``: the Start puts
that pass into the deferred queue, which runs once capture and the new
meeting's own pass are done (``gui/webapi/deferred_passes.py``). Opening
another meeting during that post-Stop pass is allowed and marked ``defers``
the same way (REC-007): the pass finishes in the background.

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
    SHARE_MEETING = "share_meeting"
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
    # Meetings whose files running work writes right now (a pass, a summary,
    # a question, a batch job, an audio save).
    busy_stems: frozenset = frozenset()
    # What the running pass is for: post_stop / improve / retranscribe / import.
    transcription_kind: str = ""
    # A deferred pass (an interrupted post-Stop pass finishing later) runs.
    deferring: bool = False
    # Meetings queued or running in the deferred queue.
    deferred_stems: frozenset = frozenset()
    # The workspace shows a meeting from the deferred queue: its files are
    # about to be replaced, so actions that write them wait.
    workspace_deferred: bool = False
    # The running pass replaces the open meeting's text and keeps its summary
    # and answers on screen until then (TRN-007, stage 5).
    results_on_old_text: bool = False


@dataclass(frozen=True)
class Admission:
    ok: bool
    reason: str = ""
    resource: str = ""
    # An allowed Start or meeting open that puts a running pass into the
    # deferred queue (the previous meeting's post-Stop pass or, for a Start,
    # a deferred pass; REC-006, REC-007).
    defers: bool = False

    def payload(self) -> dict:
        if self.ok:
            return {"ok": True, "defers": True} if self.defers else {"ok": True}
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
    "deferring": "engine",
    "workspace_deferred": "stem",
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
DEFERRED = "error.deferredPassRunning"
FINISHING = "error.meetingFinishing"
# The deferred pass uses the engine and reads the source audio.
_ENGINE_DEFERRED = (("deferring", DEFERRED),)
# The open meeting's files are about to be replaced by its deferred pass.
_FILES_DEFERRED = (("workspace_deferred", FINISHING),)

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
    ) + _FILES_DEFERRED + _ENGINE_DEFERRED,
    Action.TRANSCRIBE_LAST: (
        ("capturing", "error.stopRecordingFirst"),
        ("transcribing", "error.waitTranscription"),
        ("batch", "error.batchRunning"),
    ) + _FILES_DEFERRED + _ENGINE_DEFERRED,
    Action.IMPORT_AUDIO: (
        ("capturing", "error.stopRecordingFirst"),
        ("transcribing", "error.waitTranscription"),
        ("saving", "error.waitSavePrevious"),
        ("batch", "error.batchRunning"),
    ) + _ENGINE_DEFERRED,
    Action.SAVE_OUTPUTS: (
        ("capturing", "error.stopRecordingFirst"),
        ("transcribing", "error.waitTranscription"),
        # The page always disabled Save while a batch drives the workspace;
        # the bridge now refuses it too.
        ("batch", "error.batchRunning"),
    ) + _FILES_DEFERRED,
    Action.APPLY_GLOSSARY: (
        ("capturing", "error.stopRecordingFirst"),
        ("transcribing", "error.waitTranscription"),
        ("saving", "error.waitSavePrevious"),
        ("batch", "error.batchRunning"),
        ("analyzing", WAIT_OP),
        ("asking", WAIT_OP),
    ) + _FILES_DEFERRED,
    Action.UNDO_GLOSSARY: (
        ("capturing", "error.stopRecordingFirst"),
        ("transcribing", WAIT_OP),
        ("saving", WAIT_OP),
        ("batch", WAIT_OP),
        ("analyzing", WAIT_OP),
        ("asking", WAIT_OP),
    ) + _FILES_DEFERRED,
    # A summary or answer on the quick text would be stale the moment the
    # deferred pass lands, so they wait for it.
    Action.ANALYZE_TRANSCRIPT: (
        ("capturing", "error.stopRecordingFirst"),
        ("transcribing", WAIT_OP),
        ("analyzing", WAIT_OP),
    ) + _FILES_DEFERRED,
    Action.ASK_TRANSCRIPT: (
        ("capturing", "error.stopRecordingFirst"),
        ("transcribing", WAIT_OP),
        ("asking", WAIT_OP),
    ) + _FILES_DEFERRED,
    Action.SAVE_ANALYSIS: _lock(WAIT_OP) + _FILES_DEFERRED,
    # The workspace shows the capture, the audio being saved or the text a
    # pass replaces. A post-Stop pass is the exception: it moves to the
    # deferred queue (``admit``, REC-007).
    Action.LOAD_MEETING: (
        ("saving", "error.waitSavePrevious"),
        ("capturing", "error.stopRecordingFirst"),
        ("transcribing", "error.waitTranscription"),
    ),
    # Per-meeting actions: only work on the same meeting refuses them
    # (``admit`` checks ``busy_stems``); export and share only read it.
    Action.RENAME_MEETING: (),
    Action.DELETE_MEETING: (),
    Action.EXPORT_MEETING: (),
    Action.SHARE_MEETING: (),
    # The deferred pass reads the source audio this would delete.
    Action.CLEAR_RECORDINGS: _lock("warn.clearUnavailable") + (
        ("deferring", "warn.clearUnavailable"),
    ),
    Action.SPEAKER_NAMES: _lock(SETTINGS_LOCKED) + _FILES_DEFERRED,
    # A summary or question never reads the capture settings.
    Action.CAPTURE_CONFIG: _lock(SETTINGS_LOCKED, analysis=False),
    # Switching the engine prewarms or retires the runtime a deferred pass uses.
    Action.ENGINE_CONFIG: _lock(SETTINGS_LOCKED, analysis=False) + (
        ("deferring", SETTINGS_LOCKED),
    ),
    # Read at Stop and when a pass result is written: editable while
    # recording, not while that Stop or pass runs.
    Action.POST_STOP_CONFIG: (
        ("saving", SETTINGS_LOCKED),
        ("transcribing", SETTINGS_LOCKED),
        ("batch", SETTINGS_LOCKED),
    ),
    # Every analysis job snapshots its provider, model and key at admission.
    Action.ANALYSIS_SETTINGS: (),
    Action.AI_SWITCH: (),
    # A pass activates the Groq/HF tokens when it starts and may read them
    # again mid-run; analysis keys are snapshotted per job.
    Action.CREDENTIALS_SAVE: (
        ("transcribing", WAIT_OP),
        ("batch", WAIT_OP),
        ("setup", WAIT_OP),
        ("deferring", WAIT_OP),
    ),
    Action.CREDENTIALS_DELETE: (
        ("transcribing", WAIT_OP),
        ("batch", WAIT_OP),
        ("setup", WAIT_OP),
        ("deferring", WAIT_OP),
    ),
    # Re-registering would briefly drop the Stop hotkey of a recording.
    Action.HOTKEYS: (
        ("capturing", SETTINGS_LOCKED),
        ("saving", SETTINGS_LOCKED),
    ),
    # Owner decision 2026-11-27: the final pass reads it at Stop, so it stays
    # locked during a recording.
    Action.GLOSSARY_GLOBAL: _lock(SETTINGS_LOCKED),
    # Applied terms are copies; no running work reads the template store.
    Action.GLOSSARY_TEMPLATES: (),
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
    Action.SOUND_CHECK: _lock(WAIT_OP, analysis=False) + (("deferring", WAIT_OP),),
    Action.MODEL_DOWNLOAD: _lock("error.modelsBusy", analysis=False) + (
        ("deferring", "error.modelsBusy"),
    ),
    Action.MODEL_DELETE: _lock("error.modelsBusy") + (("deferring", "error.modelsBusy"),),
    Action.MODEL_SETUP: _lock(WAIT_OP) + (("deferring", WAIT_OP),),
    Action.INSTALL_UPDATE: _lock("error.updateBusy") + (("deferring", "error.updateBusy"),),
}


PER_MEETING = frozenset({Action.RENAME_MEETING, Action.DELETE_MEETING})


def admit(action: Action, state: AdmissionState, *, stem: str | None = None) -> Admission:
    """Decide one action. ``stem`` narrows per-meeting actions."""
    if action in PER_MEETING and stem is not None:
        if stem in state.pending_save_stems:
            return Admission(False, "error.waitSavePrevious", "stem")
        if stem in state.deferred_stems:
            return Admission(False, FINISHING, "stem")
        if stem in state.busy_stems:
            return Admission(False, WAIT_OP, "stem")
    # Start never waits for the previous meeting's post-Stop pass: the pass
    # goes to the deferred queue and finishes after this recording (REC-006).
    # Opening another meeting does not wait for it either: the pass finishes
    # in the background while that meeting is open (REC-007).
    defers_pass = (
        action in (Action.START_RECORDING, Action.LOAD_MEETING)
        and state.transcribing
        and state.transcription_kind == "post_stop"
        and not state.batch
    )
    # Owner decision 2026-11-27 (0.4): a summary or a question may run on the
    # previous text while Improve works; the page warns that the result is
    # reset once the improved text lands.
    on_previous_text = (
        action in (Action.ANALYZE_TRANSCRIPT, Action.ASK_TRANSCRIPT)
        and state.transcribing
        and state.transcription_kind == "improve"
        and state.results_on_old_text
    )
    for flag, reason in RULES[action]:
        if flag == "transcribing" and (defers_pass or on_previous_text):
            continue
        if getattr(state, flag):
            return Admission(False, reason, RESOURCE[flag])
    if action is Action.START_RECORDING and (defers_pass or state.deferring):
        return Admission(True, defers=True)
    if action is Action.LOAD_MEETING and defers_pass:
        return Admission(True, defers=True)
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
_IDLE_BODY: dict | None = None


def _idle_body() -> dict:
    global _IDLE_BODY
    if _IDLE_BODY is None:
        state = AdmissionState()
        _IDLE_BODY = {
            "actions": {a.value: admit(a, state).payload() for a in Action},
            "pending_save_stems": [],
            "busy_stems": [],
            "deferred_stems": [],
        }
    return _IDLE_BODY


class AdmissionMixin:
    session = WorkFlag(None)
    _saving_recording = WorkFlag(False)
    _transcribing = WorkFlag(False)
    _batch_running = WorkFlag(False)
    _analyzing = WorkFlag(False)
    _asking_question = WorkFlag(False)
    _local_setup_thread = WorkFlag(None)
    # Meetings written by running work, for ``busy_stems``.
    _analysis_job_stem = WorkFlag(None)
    _question_job_stem = WorkFlag(None)
    _last_stem = WorkFlag("")
    _transcription_kind = WorkFlag("")
    # The deferred pass running now (its queue item), and a Stop that is
    # still between saving the audio and starting its own pass.
    _deferred_running = WorkFlag(None)
    _stop_in_flight = WorkFlag(False)
    _results_on_old_text = WorkFlag(False)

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

    def _busy_stems(self, pending: frozenset) -> frozenset:
        stems = set(pending)
        if self._transcribing and self._last_stem:
            stems.add(self._last_stem)
        if self._analyzing and self._analysis_job_stem:
            stems.add(self._analysis_job_stem)
        if self._asking_question and self._question_job_stem:
            stems.add(self._question_job_stem)
        if self._batch_running:
            for job in list(self.__dict__.get("_batch_jobs") or []):
                if isinstance(job, dict) and job.get("status") in ("pending", "running"):
                    if job.get("stem"):
                        stems.add(job["stem"])
        return frozenset(stems)

    def _deferred_stems(self) -> frozenset:
        stems = {
            str(item.get("stem") or "")
            for item in list(self.__dict__.get("_deferred_queue") or [])
            if isinstance(item, dict)
        }
        running = self._deferred_running
        if isinstance(running, dict):
            stems.add(str(running.get("stem") or ""))
        stems.discard("")
        return frozenset(stems)

    def _admission_state(self) -> AdmissionState:
        setup_thread = self._local_setup_thread
        pending = self._pending_save_stems()
        deferred = self._deferred_stems()
        return AdmissionState(
            capturing=self.session is not None,
            saving=bool(self._saving_recording),
            transcribing=bool(self._transcribing),
            batch=bool(self._batch_running),
            setup=bool(setup_thread is not None and setup_thread.is_alive()),
            analyzing=bool(self._analyzing),
            asking=bool(self._asking_question),
            pending_save_stems=pending,
            busy_stems=self._busy_stems(pending),
            transcription_kind=str(self._transcription_kind or ""),
            deferring=self._deferred_running is not None,
            deferred_stems=deferred,
            workspace_deferred=bool(self._last_stem) and self._last_stem in deferred,
            results_on_old_text=bool(self._results_on_old_text),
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
            "busy_stems": sorted(state.busy_stems),
            "deferred_stems": sorted(state.deferred_stems),
        }

    def _publish_admission(self) -> None:
        """Send the ``admission`` event when any decision changed."""
        if getattr(self, "_events", None) is None:
            return
        # Any change of work state may free the engine for the deferred queue.
        kick = getattr(self, "_deferred_kick", None)
        if kick is not None:
            kick()
        lock = self.__dict__.setdefault("_admission_lock", threading.Lock())
        with lock:
            body = self._admission_payload()
            # The page starts from the initial state; until something is
            # published, compare against the idle decisions so an assignment
            # that changes nothing sends nothing.
            last = self.__dict__.get("_admission_last") or _idle_body()
            if body == last:
                return
            self.__dict__["_admission_last"] = body
            self._put("admission", {"rev": next(_revisions), **body})

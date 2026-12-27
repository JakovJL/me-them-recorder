"""The admission table, cell by cell (spec 2026-11-27, stages 1-2).

``EXPECTED`` is a literal copy of the table: one entry per action, listing the
busy flags that refuse it and the reason each returns. Every flag not listed
must allow the action. Changing a decision means changing ``RULES`` in
``gui/webapi/admission.py`` and this literal together.
"""

from __future__ import annotations

import pytest

from gui.webapi.admission import Action, AdmissionState, admit

FLAGS = ("capturing", "saving", "transcribing", "batch", "setup", "analyzing", "asking")

W = "error.waitCurrentOp"
S = "warn.settingsLocked"


def _every(reason, *, but=()):
    return {flag: reason for flag in FLAGS if flag not in but}


EXPECTED: dict[Action, dict[str, str]] = {
    Action.START_RECORDING: {
        "saving": "error.waitSavePrevious",
        "capturing": "error.recordingInProgress",
        "transcribing": "error.waitTranscription",
        "batch": "error.batchRunning",
    },
    Action.IMPROVE_TRANSCRIPT: {
        "capturing": "error.stopRecordingFirst",
        "transcribing": "error.waitTranscription",
        "saving": "error.waitSavePrevious",
        "batch": "error.batchRunning",
        "analyzing": W,
        "asking": W,
    },
    Action.TRANSCRIBE_LAST: {
        "capturing": "error.stopRecordingFirst",
        "transcribing": "error.waitTranscription",
        "batch": "error.batchRunning",
    },
    Action.IMPORT_AUDIO: {
        "capturing": "error.stopRecordingFirst",
        "transcribing": "error.waitTranscription",
        "saving": "error.waitSavePrevious",
        "batch": "error.batchRunning",
    },
    Action.SAVE_OUTPUTS: {
        "capturing": "error.stopRecordingFirst",
        "transcribing": "error.waitTranscription",
        "batch": "error.batchRunning",
    },
    Action.APPLY_GLOSSARY: {
        "capturing": "error.stopRecordingFirst",
        "transcribing": "error.waitTranscription",
        "saving": "error.waitSavePrevious",
        "batch": "error.batchRunning",
        "analyzing": W,
        "asking": W,
    },
    Action.UNDO_GLOSSARY: {
        "capturing": "error.stopRecordingFirst",
        "transcribing": W,
        "saving": W,
        "batch": W,
        "analyzing": W,
        "asking": W,
    },
    Action.ANALYZE_TRANSCRIPT: {
        "capturing": "error.stopRecordingFirst",
        "transcribing": W,
        "analyzing": W,
    },
    Action.ASK_TRANSCRIPT: {
        "capturing": "error.stopRecordingFirst",
        "transcribing": W,
        "asking": W,
    },
    Action.SAVE_ANALYSIS: _every(W),
    Action.LOAD_MEETING: {
        "saving": "error.waitSavePrevious",
        "capturing": "error.stopRecordingFirst",
        "transcribing": "error.waitTranscription",
    },
    # Stage 2: per-meeting actions wait only for work on the same meeting.
    Action.RENAME_MEETING: {},
    Action.DELETE_MEETING: {},
    Action.EXPORT_MEETING: {},
    Action.SHARE_MEETING: {},
    Action.CLEAR_RECORDINGS: _every("warn.clearUnavailable"),
    Action.SPEAKER_NAMES: _every(S),
    Action.CAPTURE_CONFIG: _every(S, but=("analyzing", "asking")),
    Action.ENGINE_CONFIG: _every(S, but=("analyzing", "asking")),
    Action.POST_STOP_CONFIG: {"saving": S, "transcribing": S, "batch": S},
    Action.ANALYSIS_SETTINGS: {},
    Action.AI_SWITCH: {},
    Action.CREDENTIALS_SAVE: {"transcribing": W, "batch": W, "setup": W},
    Action.CREDENTIALS_DELETE: {"transcribing": W, "batch": W, "setup": W},
    Action.HOTKEYS: {"capturing": S, "saving": S},
    Action.GLOSSARY_GLOBAL: _every(S),
    Action.GLOSSARY_TEMPLATES: {},
    Action.GHOST_SAVE_MEETING: _every(S, but=("analyzing", "asking")),
    Action.INTERVIEW_PROFILE: {"capturing": S, "saving": S, "transcribing": S, "batch": S},
    Action.INTERVIEW_CHECK: {
        "capturing": "error.interviewCheckRecording",
        "saving": "error.interviewCheckRecording",
    },
    Action.SOUND_CHECK: _every(W, but=("analyzing", "asking")),
    Action.MODEL_DOWNLOAD: _every("error.modelsBusy", but=("analyzing", "asking")),
    Action.MODEL_DELETE: _every("error.modelsBusy"),
    Action.MODEL_SETUP: _every(W),
    Action.INSTALL_UPDATE: _every("error.updateBusy"),
}


def test_every_action_has_an_expected_row():
    assert set(EXPECTED) == set(Action)


def test_idle_allows_everything():
    for action in Action:
        assert admit(action, AdmissionState()).ok, action


@pytest.mark.parametrize("action", list(Action), ids=lambda a: a.value)
@pytest.mark.parametrize("flag", FLAGS)
def test_cell(action, flag):
    decision = admit(action, AdmissionState(**{flag: True}))
    expected = EXPECTED[action].get(flag)
    if expected is None:
        assert decision.ok, (action, flag)
    else:
        assert not decision.ok, (action, flag)
        assert decision.reason == expected
        assert decision.resource, "every refusal names a resource"


def test_first_matching_rule_wins():
    state = AdmissionState(saving=True, capturing=True, transcribing=True)
    assert admit(Action.START_RECORDING, state).reason == "error.waitSavePrevious"
    state = AdmissionState(capturing=True, transcribing=True)
    assert admit(Action.IMPROVE_TRANSCRIPT, state).reason == "error.stopRecordingFirst"


@pytest.mark.parametrize("action", [Action.DELETE_MEETING, Action.RENAME_MEETING])
def test_a_meeting_whose_audio_is_still_saving_waits(action):
    state = AdmissionState(pending_save_stems=frozenset({"a"}))
    refused = admit(action, state, stem="a")
    assert (refused.ok, refused.reason, refused.resource) == (
        False, "error.waitSavePrevious", "stem",
    )
    assert admit(action, state, stem="b").ok


@pytest.mark.parametrize("action", [Action.DELETE_MEETING, Action.RENAME_MEETING])
def test_a_meeting_written_by_running_work_waits_others_do_not(action):
    state = AdmissionState(analyzing=True, busy_stems=frozenset({"a"}))
    refused = admit(action, state, stem="a")
    assert (refused.ok, refused.reason, refused.resource) == (
        False, "error.waitCurrentOp", "stem",
    )
    assert admit(action, state, stem="b").ok

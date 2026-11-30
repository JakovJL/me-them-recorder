"""TRN-007, admission stage 5: Improve keeps the summary and answers until the
improved text lands, then resets them (owner decisions 0.3 and 0.4)."""
from __future__ import annotations

import threading

import gui.web_api as web_api
import output
from gui.web_api import WebApi
from gui.webapi.admission import Action
from test_history_after_cancelled_transcription import _DeferredThread, _real_passes
from test_nemotron_stop import _make_stop_api
from transcribe.types import Segment

STEM = "meeting_nemotron"
OLD_SUMMARY = {"summary": "about the old text", "decisions": [], "tasks": [], "questions": []}
OLD_ANSWER = {"question": "who?", "answer": {"answer": "Ann", "evidence": []}}


def _events(api) -> list:
    out = []
    while not api._events.empty():
        out.append(api._events.get_nowait())
    return out


def _saved_meeting_with_results(monkeypatch, tmp_path):
    """A Call meeting with its final text, a saved summary and one answer."""
    api, _paths = _make_stop_api(monkeypatch, tmp_path)
    api._commit_quick_transcript = WebApi._commit_quick_transcript.__get__(api)
    api._auto_save_transcript = WebApi._auto_save_transcript.__get__(api)
    _real_passes(api, monkeypatch)
    texts = iter(["final text", "improved text"])
    api._run_pass_engine = lambda **_kw: ([Segment(0.0, 1.0, next(texts), speaker="me")], None)
    api._openrouter_key = "key"
    api._analysis_job_gen = 0
    api._question_job_gen = 0
    api._analysis_cancel = threading.Event()
    api._question_cancel = threading.Event()
    api._output_lock = threading.Lock()
    assert api.stop_recording()["ok"]
    _DeferredThread.instances[-1].target()  # the post-Stop final pass
    assert [s.text for s in api._last_segments] == ["final text"]
    out = web_api.OUTPUT_DIR
    output.write_analysis(OLD_SUMMARY, stem=STEM, out_dir=out)
    output.write_qa_history([OLD_ANSWER], STEM, out_dir=out)
    api._last_analysis = dict(OLD_SUMMARY)
    api._analysis_state = "ready"
    api._analysis_saved = True
    api._question_history = [dict(OLD_ANSWER)]
    _events(api)
    return api


def _files(stem=STEM) -> dict:
    out = web_api.OUTPUT_DIR
    return {
        "analysis": (out / f"{stem}.analysis.json").is_file(),
        "qa": (out / f"{stem}.qa.json").is_file(),
    }


def _improve(api):
    assert api.improve_transcript(glossary_mode="none", with_diarization=False) == {"ok": True}
    return _DeferredThread.instances[-1]


def test_summary_and_answers_stay_while_improve_runs(monkeypatch, tmp_path):
    api = _saved_meeting_with_results(monkeypatch, tmp_path)
    _improve(api)
    assert api._last_analysis == OLD_SUMMARY
    assert api._question_history == [OLD_ANSWER]
    assert _files() == {"analysis": True, "qa": True}
    assert api._results_on_old_text is True
    assert ("results_on_old_text", True) in _events(api)


def test_a_successful_improve_resets_them_on_screen_and_disk(monkeypatch, tmp_path):
    api = _saved_meeting_with_results(monkeypatch, tmp_path)
    gen = api._content_gen
    worker = _improve(api)
    assert api._content_gen == gen, "the text is not replaced yet"

    worker.target()

    assert [s.text for s in api._last_segments] == ["improved text"]
    assert api._last_analysis is None and api._question_history == []
    assert _files() == {"analysis": False, "qa": False}
    assert api._content_gen == gen + 1
    events = _events(api)
    assert ("notice", {"key": "notice.resultsReset", "params": {}}) in events
    assert ("question_reset", None) in events
    assert api._results_on_old_text is False
    reopened = output.load_saved_meeting(STEM, web_api.OUTPUT_DIR)
    assert reopened["analysis"] is None
    assert output.load_qa_history(STEM, out_dir=web_api.OUTPUT_DIR) == []


def test_a_cancelled_improve_keeps_them(monkeypatch, tmp_path):
    api = _saved_meeting_with_results(monkeypatch, tmp_path)
    _improve(api)
    assert api.cancel_transcription()["cancelled"] is True
    assert api._last_analysis == OLD_SUMMARY
    assert api._question_history == [OLD_ANSWER]
    assert _files() == {"analysis": True, "qa": True}
    assert api._results_on_old_text is False


def test_a_failed_improve_keeps_them(monkeypatch, tmp_path):
    api = _saved_meeting_with_results(monkeypatch, tmp_path)
    worker = _improve(api)

    def broken(**_kw):
        raise RuntimeError("engine crashed")

    api._run_pass_engine = broken
    worker.target()
    assert api._last_analysis == OLD_SUMMARY
    assert api._question_history == [OLD_ANSWER]
    assert _files() == {"analysis": True, "qa": True}
    assert api._results_on_old_text is False


def test_summary_and_question_may_start_during_improve(monkeypatch, tmp_path):
    api = _saved_meeting_with_results(monkeypatch, tmp_path)
    _improve(api)
    assert api._admit(Action.ANALYZE_TRANSCRIPT).ok is True
    assert api._admit(Action.ASK_TRANSCRIPT).ok is True
    assert api._admit(Action.SAVE_OUTPUTS).ok is False, "the rest still waits for the pass"
    assert api._begin_analysis() is not None
    assert api._begin_question() is not None


def test_a_summary_of_the_old_text_is_dropped_when_improve_lands(monkeypatch, tmp_path):
    api = _saved_meeting_with_results(monkeypatch, tmp_path)
    old_gen = api._content_gen
    worker = _improve(api)
    import analysis

    monkeypatch.setattr(
        analysis, "analyze_transcript",
        lambda *a, **k: {"summary": "late summary of the old text", "model": "m"},
    )
    assert api.analyze_transcript() == {"ok": True}
    late_summary = _DeferredThread.instances[-1]
    assert api._analysis_job_stem == STEM

    worker.target()  # the improved text lands first
    assert api._analyzing is False, "the summary of the old text was cancelled"
    late_summary.target()

    assert api._last_analysis is None
    assert _files()["analysis"] is False
    assert api._content_replaced(STEM, old_gen), "a late result can never be saved into it"


def test_an_answer_finished_during_improve_publishes_then_resets(monkeypatch, tmp_path):
    api = _saved_meeting_with_results(monkeypatch, tmp_path)
    worker = _improve(api)
    import analysis

    monkeypatch.setattr(
        analysis, "answer_question",
        lambda *a, **k: {"answer": "Bob", "evidence": [], "model": "m"},
    )
    monkeypatch.setattr(web_api, "record_recent_question", lambda q: [q])
    assert api.ask_transcript("who else?")["ok"]
    _DeferredThread.instances[-1].target()
    assert [e["question"] for e in api._question_history] == ["who?", "who else?"]

    worker.target()
    assert api._question_history == []
    assert _files()["qa"] is False


def test_transcribe_again_resets_only_on_success_too(monkeypatch, tmp_path):
    api = _saved_meeting_with_results(monkeypatch, tmp_path)
    api.settings.engine = "local"
    assert api.transcribe_last()["ok"]
    assert api._last_analysis == OLD_SUMMARY
    assert api._admit(Action.ANALYZE_TRANSCRIPT).ok is False, "only Improve keeps its text on screen"
    _DeferredThread.instances[-1].target()
    assert api._last_analysis is None
    assert _files() == {"analysis": False, "qa": False}


def test_a_fresh_recordings_pass_still_resets_at_start():
    api = WebApi.__new__(WebApi)
    api._transcribe_state_lock = threading.Lock()
    api._gen_lock = threading.Lock()
    api._gen = 0
    api._content_gen = 4
    api._events = __import__("queue").Queue()
    api._last_analysis = dict(OLD_SUMMARY)
    api._question_history = [dict(OLD_ANSWER)]
    assert api._begin_transcription(preserve_transcript=True) is True
    assert api._last_analysis is None and api._question_history == []
    assert api._content_gen == 5

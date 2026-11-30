"""Tests for asking questions about the live draft transcript."""
from __future__ import annotations

import queue
import threading
from types import SimpleNamespace

import gui.web_api as web_api
from conftest import ImmediateThread
from settings import Settings
from transcribe.types import Segment


def _make_api(monkeypatch, *, provider="custom", session_attr="session"):
    api = web_api.WebApi.__new__(web_api.WebApi)
    api.settings = Settings(
        analysis_provider=provider,
        custom_api_base_url="http://localhost:1234/v1",
        custom_api_model="local-model",
    )
    api.session = SimpleNamespace() if session_attr == "session" else None
    api._live_attempted = session_attr == "session"
    api._events = queue.Queue()
    api._transcribe_state_lock = threading.Lock()
    api._content_gen = 0
    api._transcribing = False
    api._analyzing = False
    api._asking_question = False
    api._question_state = "idle"
    api._question_error = ""
    api._question_history = []
    api._question_job_gen = 0
    api._live_question_state = "idle"
    api._live_question_error = ""
    api._live_question_history = []
    api._live_question_thread = None
    api._live_question_cancel = threading.Event()
    api._live_gen = 1
    api._live_segments = [Segment(1.0, 3.0, "Обсуждаем сроки", speaker="them")]
    api._live_segments_lock = threading.Lock()
    api._last_segments = []
    api._last_stem = ""
    api._custom_api_key = "optional-secret"
    api._openrouter_key = ""
    api._custom_models_cache = [{"id": "local-model", "name": "Local Model"}]
    api._resolve_analysis_model_name = lambda provider, model: model
    monkeypatch.setattr(web_api, "save", lambda settings: None)
    monkeypatch.setattr(web_api, "record_recent_question", lambda q: [q])
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)
    return api


def test_ask_live_question_rejects_when_not_recording(monkeypatch):
    api = _make_api(monkeypatch, session_attr="none")

    result = api.ask_live_question("Сроки?")

    assert result["ok"] is False
    assert result["error"]["key"] == "error.liveNotRecording"


def test_ask_live_question_answers_against_live_segments(monkeypatch):
    api = _make_api(monkeypatch)
    seen = {}

    def fake_answer(segments, key, question, base_url=None, model="",
                    history=None, progress=None, cancel=None, on_answer=None):
        seen.update({
            "segments": segments, "key": key, "question": question,
            "base_url": base_url, "model": model, "history": history,
        })
        return {"answer": "В пятницу", "not_found": False, "evidence": [],
                "model": "local-model", "provider": "custom", "parts": 1}

    monkeypatch.setattr(
        "analysis.custom_api.answer_question", fake_answer
    )

    result = api.ask_live_question("Когда релиз?")
    events = api.poll()

    assert result == {"ok": True, "recent_questions": ["Когда релиз?"]}
    assert seen["question"] == "Когда релиз?"
    assert seen["segments"][0].text == "Обсуждаем сроки"
    assert seen["history"] == []
    assert api._asking_question is False
    assert api._live_question_state == "ready"
    assert api._live_question_history == [{
        "question": "Когда релиз?",
        "answer": {
            "answer": "В пятницу", "not_found": False, "evidence": [],
            "model": "local-model", "provider": "custom", "parts": 1,
            "model_name": "local-model",
        },
        "draft": True,
    }]
    assert any(e["kind"] == "live_question_done" for e in events)


def test_ask_live_question_rejects_while_question_running(monkeypatch):
    api = _make_api(monkeypatch)
    api._asking_question = True

    result = api.ask_live_question("Сроки?")

    assert result["ok"] is False
    assert result["error"]["key"] == "error.waitCurrentOp"


def test_ask_live_question_runs_alongside_background_analysis(monkeypatch):
    """A background summary no longer blocks a live-drawer question."""
    api = _make_api(monkeypatch)
    api._analyzing = True

    def fake_answer(segments, key, question, base_url=None, model="",
                    history=None, progress=None, cancel=None, on_answer=None):
        return {"answer": "В пятницу", "not_found": False, "evidence": [],
                "model": "local-model", "provider": "custom", "parts": 1}

    monkeypatch.setattr("analysis.custom_api.answer_question", fake_answer)

    result = api.ask_live_question("Сроки?")

    assert result["ok"] is True
    assert api._asking_question is False
    assert api._live_question_state == "ready"


def test_ask_live_question_requires_segments(monkeypatch):
    api = _make_api(monkeypatch)
    api._live_segments = []

    result = api.ask_live_question("Сроки?")

    assert result["ok"] is False
    assert result["error"]["key"] == "error.noTranscriptForQuestion"


def test_live_question_stale_after_stop_is_dropped(monkeypatch):
    """A response that lands after the recording ended must not be kept."""
    import analysis.custom_api as custom_api

    api = _make_api(monkeypatch)

    def fake_answer(segments, key, question, base_url=None, model="",
                    history=None, progress=None, cancel=None, on_answer=None):
        # Simulate Stop mid-request: session goes away and gen bumps.
        api.session = None
        api._live_gen += 1
        return {"answer": "В пятницу", "not_found": False, "evidence": [],
                "model": "local-model", "provider": "custom", "parts": 1}

    monkeypatch.setattr(custom_api, "answer_question", fake_answer)

    result = api.ask_live_question("Когда релиз?")

    assert result == {"ok": True, "recent_questions": ["Когда релиз?"]}
    assert api._live_question_history == []
    assert api._asking_question is False
    assert api._live_question_state == "idle"
    assert not any(
        e[0] == "live_question_done"
        for e in list(api._events.queue)
    )


def test_cancel_live_question_releases_slot(monkeypatch):
    api = _make_api(monkeypatch)
    api._asking_question = True
    api._live_question_state = "running"

    result = api.cancel_live_question()
    events = api.poll()

    assert result == {"ok": True}
    assert api._asking_question is False
    assert api._live_question_state == "idle"
    assert any(e["kind"] == "live_question_reset" for e in events)


def test_adopt_live_questions_moves_thread_into_workspace(monkeypatch):
    api = _make_api(monkeypatch)
    live_entry = {"question": "Сроки?", "answer": {"answer": "Пятница"},
                  "draft": True}
    api._live_question_history = [live_entry]
    api._question_history = []

    api._adopt_live_questions()
    events = api.poll()

    assert api._question_history == [live_entry]
    assert api._live_question_history == []
    restore = next(e for e in events if e["kind"] == "question_restore")
    assert restore["payload"] == [live_entry]


def test_adopt_live_questions_noop_without_live_history(monkeypatch):
    api = _make_api(monkeypatch)
    api._live_question_history = []

    api._adopt_live_questions()

    assert api._question_history == []
    assert not any(
        e[0] == "question_restore" for e in list(api._events.queue)
    )

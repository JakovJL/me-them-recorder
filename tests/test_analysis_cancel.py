"""Cooperative cancellation for analysis and Q&A (backlog item 1.2).

The cancel ``threading.Event`` is observed at cooperative checkpoints: between
chunk parts, between adaptive retries, and inside the progress callback. A
single in-flight ``urlopen`` cannot be interrupted — these tests pin the
checkpoints that the worker CAN observe. The transport is faked via the
dependency-injected ``request_json`` so no network mocking is needed.
"""
from __future__ import annotations

import threading

import pytest

from analysis import core
from analysis.core import AnalysisCancelled, AnalysisError
from transcribe.types import Segment


def _ok_response(value: dict, model: str = "provider/model") -> dict:
    return {"model": model, "choices": [{"message": {"content": __import__("json").dumps(value)}}]}


def _identity_model(model: str) -> str:
    return model or "provider/model"


def _analysis_value() -> dict:
    return {"summary": "s", "decisions": [], "tasks": [], "questions": [], "chapters": []}


def _question_value() -> dict:
    return {"answer": "a", "not_found": False, "evidence": []}


def test_analyze_transcript_raises_on_cancel_between_chunks():
    """A cancel set after the first part aborts before the second request."""
    import json

    calls = []
    two_chunks = [
        Segment(0, 1, "x" * (core.MAX_CHUNK_CHARS + 1), speaker="me"),
        Segment(2, 3, "y" * (core.MAX_CHUNK_CHARS + 1), speaker="them"),
    ]
    cancel = threading.Event()

    def request_json(payload, api_key):
        calls.append(payload)
        # After the first part returns, flag cancel; the next checkpoint must abort.
        if len(calls) == 1:
            cancel.set()
        return _ok_response(_analysis_value())

    def parser(response):
        # The merge step uses _content_from_response semantics; parse the inner JSON.
        content = response["choices"][0]["message"]["content"]
        return json.loads(content), response.get("model", "")

    with pytest.raises(AnalysisCancelled):
        core.analyze_transcript(
            two_chunks,
            "key",
            model="provider/model",
            request_json=request_json,
            model_validator=_identity_model,
            provider_name="Test",
            cancel=cancel,
        )
    # Only the first part ran; the second was never started.
    assert len(calls) == 1


def test_answer_question_raises_on_cancel_between_chunks():
    import json

    calls = []
    two_chunks = [
        Segment(0, 1, "x" * (core.MAX_CHUNK_CHARS + 1), speaker="me"),
        Segment(2, 3, "y" * (core.MAX_CHUNK_CHARS + 1), speaker="them"),
    ]
    cancel = threading.Event()

    def request_json(payload, api_key):
        calls.append(payload)
        if len(calls) == 1:
            cancel.set()
        return _ok_response(_question_value())

    with pytest.raises(AnalysisCancelled):
        core.answer_question(
            two_chunks,
            "key",
            "Что обсудили?",
            model="provider/model",
            request_json=request_json,
            model_validator=_identity_model,
            provider_name="Test",
            cancel=cancel,
        )
    assert len(calls) == 1


def test_request_validated_aborts_on_cancel_before_retry(monkeypatch):
    """_request_validated observes cancel at the top of the retry loop.

    The first attempt fails validation, scheduling a backoff+retry; the cancel
    event is set during the failing attempt, so the NEXT loop iteration's
    _raise_if_cancelled aborts before a second request is ever made.
    """
    cancel = threading.Event()
    attempts = []

    def request_json(payload, api_key):
        attempts.append(1)
        if len(attempts) == 1:
            cancel.set()  # cancel arrives during the first in-flight request
        return {"model": "m", "choices": [{"message": {"content": "not-json"}}]}

    def parser(response):
        raise AnalysisError("malformed")

    with pytest.raises(AnalysisCancelled):
        core._request_validated(
            {"model": "m"},
            "key",
            parser,
            request_json=request_json,
            provider_name="Test",
            cancel=cancel,
        )
    assert len(attempts) == 1  # never retried after cancel


def test_interruptible_sleep_returns_immediately_when_cancel_set():
    """_interruptible_sleep waits on the event, not a fixed sleep.

    With cancel already set, a 10-second backoff must return (raising
    AnalysisCancelled) essentially instantly instead of blocking — proving the
    backoff path is interruptible by cancel, unlike a bare time.sleep.
    """
    import time as time_module

    cancel = threading.Event()
    cancel.set()
    start = time_module.monotonic()
    with pytest.raises(AnalysisCancelled):
        core._interruptible_sleep(10.0, cancel)
    elapsed = time_module.monotonic() - start
    assert elapsed < 1.0  # did not actually wait 10 seconds


def test_interruptible_sleep_wakes_when_cancel_set_during_wait():
    """A cancel set from another thread mid-wait aborts the sleep promptly.

    Pins the Event.wait semantics: a long backoff (60 s) is started on a
    background thread; the main thread sets the event shortly after. The sleep
    must wake and raise AnalysisCancelled well under the 60 s, instead of
    blocking for the full duration as a bare time.sleep would.
    """
    import threading
    import time as time_module

    cancel = threading.Event()
    outcome: dict = {}

    def sleeper():
        start = time_module.monotonic()
        try:
            core._interruptible_sleep(60.0, cancel)
            outcome["raised"] = False
        except AnalysisCancelled:
            outcome["raised"] = True
        outcome["elapsed"] = time_module.monotonic() - start

    thread = threading.Thread(target=sleeper)
    thread.start()
    # Let the sleeper enter Event.wait, then signal cancel from "another thread".
    time_module.sleep(0.1)
    cancel.set()
    thread.join(timeout=5.0)

    assert outcome.get("raised") is True
    assert outcome.get("elapsed", 999) < 2.0  # did not wait anywhere near 60 s


def test_interruptible_sleep_sleeps_when_no_cancel():
    """Without cancel, _interruptible_sleep falls back to a plain time.sleep."""
    import time as time_module

    start = time_module.monotonic()
    core._interruptible_sleep(0.05, None)
    assert time_module.monotonic() - start >= 0.04


def test_cancel_none_does_not_change_behavior():
    """A None cancel event must leave the normal (non-cancel) path intact."""
    import json

    def request_json(payload, api_key):
        return _ok_response(_analysis_value())

    result = core.analyze_transcript(
        [Segment(0, 1, "Текст", speaker="me")],
        "key",
        model="provider/model",
        request_json=request_json,
        model_validator=_identity_model,
        provider_name="Test",
        cancel=None,
    )
    assert result["summary"] == "s"

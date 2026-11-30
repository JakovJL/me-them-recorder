"""Streamed Q&A answers: partial extraction, provider deltas, bridge events.

The model writes a structured ``{answer, not_found, evidence}`` object; the
``answer`` field of the final request is previewed while it is generated and
published as a throttled ``question_delta`` / ``live_question_delta`` event.
``question_done`` stays the source of truth.
"""
from __future__ import annotations

import json
import queue
import threading
from types import SimpleNamespace

import pytest

import gui.web_api as web_api
from analysis import cerebras, core, custom_api, groq, openrouter
from conftest import FakeStreamResponse, ImmediateThread, install_urlopen
from settings import Settings
from transcribe.types import Segment

SEGMENTS = [Segment(0, 2, "We ship on Friday", speaker="me")]
FINAL = {
    "answer": "We ship on \"Friday\".",
    "not_found": False,
    "evidence": [{"timestamp": "00:00:00", "speaker": "me", "excerpt": "ship on Friday"}],
}


def _pieces(value: dict, size: int = 7) -> list[str]:
    raw = json.dumps(value, ensure_ascii=False)
    return [raw[i:i + size] for i in range(0, len(raw), size)]


def _response(value: dict) -> dict:
    return {
        "model": "m",
        "choices": [{"message": {"content": json.dumps(value)}, "finish_reason": "stop"}],
    }


# ---------------------------------------------------------------------------
# Partial JSON extraction (shared with Interview)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("", ("", False)),
        ('{"not_found": false', ("", False)),
        ('{"answer": "', ("", False)),
        ('{"answer": "Fri', ("Fri", False)),
        ('{"answer":"a \\"quoted\\" word', ('a "quoted" word', False)),
        ('{"answer": "cut escape \\', ("cut escape ", False)),
        ('{"answer": "line\\nbreak', ("line\nbreak", False)),
        ('{"answer": "done", "not_found": false', ("done", True)),
        ('```json\n{"answer": "fenced", ', ("fenced", True)),
    ],
)
def test_partial_string_state_previews_the_field_and_its_closure(raw, expected):
    assert core.partial_string_state(raw, "answer") == expected
    assert core.extract_partial_string(raw, "answer") == expected[0]


def test_an_escaped_key_inside_another_value_is_not_mistaken_for_the_field():
    raw = '{"evidence": [{"excerpt": "he said \\"answer\\": \\"no"}], "answer": "Yes'
    assert core.extract_partial_string(raw, "answer") == "Yes"


def test_interview_reuses_the_shared_extractor():
    from analysis import interview

    assert interview._extract_partial_string is core.extract_partial_string


# ---------------------------------------------------------------------------
# core.answer_question: which request streams, restarts, final authority
# ---------------------------------------------------------------------------


def _streaming_request_json(results: list[dict], calls: list[bool]):
    """Fake provider ``request_json`` that streams each queued result."""

    def request_json(payload, key, on_event=None):
        calls.append(on_event is not None)
        value = results.pop(0)
        if on_event is not None:
            on_event({"type": "reset", "text": ""})
            on_event({"type": "reasoning", "text": "thinking"})
            for piece in _pieces(value):
                on_event({"type": "content", "text": piece})
        return _response(value)

    return request_json


def _answer(request_json, **kwargs):
    return core.answer_question(
        kwargs.pop("segments", SEGMENTS),
        "key",
        "When do we ship?",
        request_json=request_json,
        model_validator=lambda model: model or "m",
        **kwargs,
    )


def test_single_part_answer_grows_then_completes_once():
    calls: list[bool] = []
    updates: list[tuple[str, bool]] = []

    result = _answer(_streaming_request_json([FINAL], calls), on_answer=lambda *a: updates.append(a))

    assert calls == [True]
    texts = [text for text, _ in updates]
    assert texts == sorted(texts, key=len), "the preview only grows"
    assert all(FINAL["answer"].startswith(text) for text in texts)
    assert updates[-1] == (FINAL["answer"], True)
    assert [complete for _, complete in updates].count(True) == 1
    assert result["answer"] == FINAL["answer"]
    assert result["evidence"] == FINAL["evidence"]


def test_long_meeting_streams_only_the_merge_request():
    segments = [Segment(i * 10, i * 10 + 5, f"Part {i} " + "x" * 400, speaker="me") for i in range(6)]
    partial = {"answer": "partial", "not_found": True, "evidence": []}
    merged = {"answer": "Merged answer", "not_found": True, "evidence": []}
    calls: list[bool] = []
    updates: list[tuple[str, bool]] = []
    progress: list[tuple[int, int]] = []

    parts = len(core._chunk_transcript(segments, max_chars=1_000))
    assert parts > 1
    queued = [partial] * parts + [merged]
    result = _answer(
        _streaming_request_json(queued, calls),
        segments=segments,
        max_chunk_chars=1_000,
        progress=lambda done, total: progress.append((done, total)),
        on_answer=lambda *a: updates.append(a),
    )

    assert calls == [False] * parts + [True]
    assert updates[-1] == ("Merged answer", True)
    assert all("partial" not in text for text, _ in updates)
    assert progress[-1] == (parts + 1, parts + 1)
    assert result["answer"] == "Merged answer"


def test_an_adaptive_retry_restarts_the_preview():
    calls: list[bool] = []
    updates: list[tuple[str, bool]] = []
    attempts = {"n": 0}

    def request_json(payload, key, on_event=None):
        calls.append(on_event is not None)
        attempts["n"] += 1
        on_event({"type": "reset", "text": ""})
        if attempts["n"] == 1:
            on_event({"type": "content", "text": '{"answer": "Broken half'})
            return {"model": "m", "choices": [{"message": {"content": '{"answer": "Broken half'},
                                               "finish_reason": "stop"}]}
        for piece in _pieces(FINAL):
            on_event({"type": "content", "text": piece})
        return _response(FINAL)

    result = _answer(request_json, on_answer=lambda *a: updates.append(a))

    assert calls == [True, True]
    assert ("Broken half", False) in updates
    restart = updates.index(("", False))
    assert updates.index(("Broken half", False)) < restart
    assert updates[-1] == (FINAL["answer"], True)
    assert result["answer"] == FINAL["answer"]


def test_failed_evidence_check_replaces_the_streamed_answer_in_the_result():
    claimed = {**FINAL, "evidence": [{"timestamp": "00:00:00", "speaker": "me", "excerpt": "invented"}]}
    updates: list[tuple[str, bool]] = []

    result = _answer(_streaming_request_json([claimed], []), on_answer=lambda *a: updates.append(a))

    assert updates[-1] == (FINAL["answer"], True)
    assert result["not_found"] is True
    assert result["answer"] == core._unverified_answer("When do we ship?")


def test_without_on_answer_the_provider_call_shape_is_unchanged():
    def request_json(payload, key):  # no on_event keyword at all
        return _response(FINAL)

    assert _answer(request_json)["answer"] == FINAL["answer"]


# ---------------------------------------------------------------------------
# Every provider forwards the answer deltas of a mocked SSE stream
# ---------------------------------------------------------------------------


def _sse_lines(value: dict) -> list[bytes]:
    lines = [b": keep-alive\n"]
    for piece in _pieces(value):
        event = {"model": "m", "choices": [{"delta": {"content": piece}}]}
        lines.append(("data: " + json.dumps(event) + "\n").encode("utf-8"))
    lines.append(b"data: [DONE]\n")
    return lines


@pytest.mark.parametrize("provider", ["openrouter", "groq", "cerebras", "custom"])
def test_provider_streams_answer_deltas_from_sse(monkeypatch, provider):
    module = {"openrouter": openrouter, "groq": groq, "cerebras": cerebras, "custom": custom_api}[provider]
    calls = install_urlopen(
        monkeypatch,
        [FakeStreamResponse(_sse_lines(FINAL))],
        module=custom_api if provider == "custom" else None,
    )
    updates: list[tuple[str, bool]] = []
    cancel = threading.Event()
    kwargs = (
        {"base_url": "http://127.0.0.1:9/v1", "model": "m"}
        if provider == "custom" else {"model": ""}
    )

    result = module.answer_question(
        SEGMENTS, "key", "When do we ship?",
        cancel=cancel, on_answer=lambda *a: updates.append(a), **kwargs,
    )

    assert len(calls) == 1
    assert calls[0]["payload"]["stream"] is True
    assert len(updates) > 2, "the answer arrives in several steps"
    assert updates[-1] == (FINAL["answer"], True)
    assert result["answer"] == FINAL["answer"]


# ---------------------------------------------------------------------------
# Bridge: throttle, gate, cancel, reset
# ---------------------------------------------------------------------------


class _Clock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


def _sink_host():
    events: list[tuple[str, object]] = []
    host = SimpleNamespace(
        _transcribe_state_lock=threading.Lock(),
        _put=lambda kind, payload: events.append((kind, payload)),
    )
    return host, events


def test_delta_sink_throttles_but_always_sends_restart_and_completion(monkeypatch):
    from gui.webapi import analysis as bridge

    clock = _Clock()
    monkeypatch.setattr(bridge.time, "monotonic", clock)
    host, events = _sink_host()
    sink = web_api.WebApi._answer_delta_sink(host, "question_delta", lambda: True)

    sink("W", False)
    clock.now += 0.05
    sink("We", False)  # inside the window: dropped
    sink("We", False)
    clock.now += 0.3
    sink("We ship", False)
    clock.now += 0.01
    sink("We ship on", True)  # completed field: never throttled
    sink("", False)  # restart: never throttled
    sink("", False)  # nothing new

    assert events == [
        ("question_delta", {"text": "W"}),
        ("question_delta", {"text": "We ship"}),
        ("question_delta", {"text": "We ship on"}),
        ("question_delta", {"text": ""}),
    ]


def test_delta_sink_publishes_nothing_for_a_job_that_is_no_longer_current():
    host, events = _sink_host()
    current = {"value": True}
    sink = web_api.WebApi._answer_delta_sink(host, "question_delta", lambda: current["value"])

    sink("Fri", False)
    current["value"] = False
    sink("Friday", True)

    assert events == [("question_delta", {"text": "Fri"})]


def _question_api(monkeypatch):
    monkeypatch.setattr(web_api.threading, "Thread", ImmediateThread)
    monkeypatch.setattr(web_api, "save", lambda settings: None)
    monkeypatch.setattr(web_api, "record_recent_question", lambda q: [q])
    api = web_api.WebApi.__new__(web_api.WebApi)
    api.settings = Settings()
    api.session = None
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
    api._last_segments = list(SEGMENTS)
    api._last_stem = "meeting"
    api._openrouter_key = "sk-or-key"
    api._resolve_analysis_model_name = lambda provider, model: model
    return api


def test_ask_transcript_publishes_deltas_before_the_final_answer(monkeypatch):
    import analysis as analysis_module

    def fake_answer(segments, key, question, **kwargs):
        on_answer = kwargs["on_answer"]
        on_answer("We", False)
        on_answer("We ship", True)
        return {**FINAL, "model": "m"}

    monkeypatch.setattr(analysis_module, "answer_question", fake_answer)
    api = _question_api(monkeypatch)

    assert api.ask_transcript("When do we ship?")["ok"]
    kinds = [(e["kind"], e["payload"]) for e in api.poll()]

    deltas = [payload for kind, payload in kinds if kind == "question_delta"]
    assert deltas == [{"text": ""}, {"text": "We"}, {"text": "We ship"}]
    names = [kind for kind, _ in kinds]
    assert names.index("question_delta") < names.index("question_done")
    assert max(i for i, n in enumerate(names) if n == "question_delta") < names.index("question_done")
    assert api._question_history[-1]["answer"]["answer"] == FINAL["answer"]


def test_cancelled_question_streams_nothing_more_and_clears_the_preview(monkeypatch):
    import analysis as analysis_module

    api = _question_api(monkeypatch)

    def fake_answer(segments, key, question, **kwargs):
        kwargs["on_answer"]("We", False)
        api.cancel_question()
        kwargs["on_answer"]("We ship", True)
        raise web_api._AnalysisCancelled()

    monkeypatch.setattr(analysis_module, "answer_question", fake_answer)

    assert api.ask_transcript("When do we ship?")["ok"]
    deltas = [e["payload"] for e in api.poll() if e["kind"] == "question_delta"]

    assert deltas == [{"text": ""}, {"text": "We"}, {"text": ""}]
    assert api._question_history == []


def test_a_backgrounded_question_does_not_stream_into_another_meeting(monkeypatch):
    import analysis as analysis_module

    api = _question_api(monkeypatch)

    def fake_answer(segments, key, question, **kwargs):
        api._last_stem = "another-meeting"  # the user opened another meeting
        kwargs["on_answer"]("We ship", True)
        return {**FINAL, "model": "m"}

    monkeypatch.setattr(analysis_module, "answer_question", fake_answer)
    monkeypatch.setattr(api, "_save_background_question_locked", lambda entry, stem: False, raising=False)

    assert api.ask_transcript("When do we ship?")["ok"]
    deltas = [e["payload"] for e in api.poll() if e["kind"] == "question_delta"]

    assert deltas == [{"text": ""}]


def test_question_delta_survives_a_transcription_queue_purge():
    assert "question_delta" in web_api.transcription_control_events


def _live_api(monkeypatch):
    api = _question_api(monkeypatch)
    api.settings = Settings(
        analysis_provider="custom",
        custom_api_base_url="http://localhost:1234/v1",
        custom_api_model="local-model",
    )
    api.session = SimpleNamespace()
    api._live_attempted = True
    api._live_question_state = "idle"
    api._live_question_error = ""
    api._live_question_history = []
    api._live_question_thread = None
    api._live_question_cancel = threading.Event()
    api._live_gen = 1
    api._live_segments = list(SEGMENTS)
    api._live_segments_lock = threading.Lock()
    api._custom_api_key = ""
    return api


def test_live_question_streams_into_the_drawer_until_done(monkeypatch):
    api = _live_api(monkeypatch)

    def fake_answer(segments, key, question, **kwargs):
        kwargs["on_answer"]("Fri", False)
        kwargs["on_answer"]("Friday", True)
        return {"answer": "Friday", "not_found": False, "evidence": [], "model": "m"}

    monkeypatch.setattr(custom_api, "answer_question", fake_answer)

    assert api.ask_live_question("When?")["ok"]
    kinds = [(e["kind"], e["payload"]) for e in api.poll()]

    deltas = [payload for kind, payload in kinds if kind == "live_question_delta"]
    assert deltas == [{"text": ""}, {"text": "Fri"}, {"text": "Friday"}]
    names = [kind for kind, _ in kinds]
    assert max(i for i, n in enumerate(names) if n == "live_question_delta") < names.index("live_question_done")


def test_live_question_stops_streaming_when_the_recording_ends(monkeypatch):
    api = _live_api(monkeypatch)

    def fake_answer(segments, key, question, **kwargs):
        kwargs["on_answer"]("Fri", False)
        api.session = None  # Stop pressed mid-answer
        kwargs["on_answer"]("Friday", True)
        return {"answer": "Friday", "not_found": False, "evidence": [], "model": "m"}

    monkeypatch.setattr(custom_api, "answer_question", fake_answer)

    assert api.ask_live_question("When?")["ok"]
    deltas = [e["payload"] for e in api.poll() if e["kind"] == "live_question_delta"]

    assert deltas == [{"text": ""}, {"text": "Fri"}]


def test_cancel_live_question_clears_the_drawer_preview(monkeypatch):
    api = _live_api(monkeypatch)
    api._live_question_state = "running"
    api._asking_question = True

    api.cancel_live_question()
    kinds = [e["kind"] for e in api.poll() if e["kind"].startswith("live_question")]

    assert kinds == ["live_question_delta", "live_question_state", "live_question_reset"]

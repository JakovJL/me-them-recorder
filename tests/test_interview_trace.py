"""Interview trace (INT-014): ``<stem>.interview.trace.jsonl``.

The writer is append-only and asynchronous; tests force ``flush`` instead of
waiting for the one-second batch. Saving off keeps the trace in RAM, a write
failure keeps lines for the next flush, and deleting a meeting removes the
trace for good.
"""
from __future__ import annotations

import json

import pytest

from analysis import interview
from gui.webapi.interview_trace import InterviewTraceWriter, read_trace, text_delta
from test_interview_bridge import _begin_session, _commit, _fake_result, _make_api
from transcribe.types import Segment

STEM = "meeting_2026-10-07_12-00-00"


def _trace_path(out_dir, stem=STEM):
    return out_dir / f"{stem}.interview.trace.jsonl"


# -- writer --------------------------------------------------------------------


def test_writer_appends_lines_stores_prompts_once_and_skips_torn_lines(tmp_path):
    def append(stem, lines):
        with open(tmp_path / f"{stem}.jsonl", "a", encoding="utf-8") as handle:
            handle.write("".join(f"{line}\n" for line in lines))

    writer = InterviewTraceWriter(append)
    writer.begin("s", session_id="s", persist=True)
    first = writer.prompt_ref("s", "SYSTEM CV")
    assert writer.prompt_ref("s", "SYSTEM CV") == first
    writer.record("s", {"type": "action", "action": "quick"})
    assert writer.flush("s") is True
    path = tmp_path / "s.jsonl"
    with open(path, "a", encoding="utf-8") as handle:
        handle.write('{"type": "torn')  # a crash mid-line
    events = read_trace(path)
    assert [event["type"] for event in events] == ["trace_begin", "prompt", "action"]
    assert sum(1 for event in events if event["type"] == "prompt") == 1
    assert all("t" in event and "utc" in event for event in events)


def test_text_delta_stores_only_the_appended_suffix():
    assert text_delta("I ran", "I ran tests") == {"append": " tests"}
    assert text_delta("I ran", "We ran") == {"text": "We ran"}
    assert text_delta("", "First") == {"text": "First"}


def test_ram_only_trace_never_touches_the_disk():
    calls = []
    writer = InterviewTraceWriter(lambda stem, lines: calls.append(lines))
    writer.begin("s", session_id="s", persist=False)
    writer.record("s", {"type": "action"})
    writer.flush("s")
    assert calls == []
    assert [event["type"] for event in writer.events("s")] == ["trace_begin", "action"]


def test_failed_write_keeps_lines_reports_once_and_retries_in_order():
    written, failures = [], []
    state = {"fail": True}

    def append(stem, lines):
        if state["fail"]:
            raise OSError("disk full")
        written.extend(lines)

    writer = InterviewTraceWriter(append, on_failure=lambda stem, message: failures.append(message))
    writer.begin("s", session_id="s", persist=True)
    assert writer.flush("s") is False
    writer.record("s", {"type": "action", "n": 1})
    assert writer.flush("s") is False
    assert failures == ["disk full"], "the warning is shown once per episode"
    assert writer.failure("s") == "disk full"
    state["fail"] = False
    assert writer.flush("s") is True
    assert [json.loads(line)["type"] for line in written] == ["trace_begin", "action"]
    assert writer.failure("s") == ""


def test_forget_drops_pending_lines_and_later_events():
    written = []
    writer = InterviewTraceWriter(lambda stem, lines: written.extend(lines))
    writer.begin("s", session_id="s", persist=True)
    writer.forget("s")
    writer.record("s", {"type": "late"})
    writer.flush()
    assert written == []
    assert writer.events("s") == []


# -- bridge integration ------------------------------------------------------------


def _defer(monkeypatch):
    pending = []

    class Deferred:
        def __init__(self, target, **kwargs):
            self.target = target
            self.name = kwargs.get("name", "")
            pending.append(self)

        def start(self):
            pass

    monkeypatch.setattr("gui.webapi.interview_tiers.threading.Thread", Deferred)
    return pending


def _streaming_generate(monkeypatch):
    def generate(segments, profile, history, question, **kwargs):
        tier = kwargs["tier"]
        on_event = kwargs.get("on_event")
        if on_event:
            on_event({"type": "request", "provider": "custom", "model": "m", "structured": True,
                      "messages": [{"role": "system", "content": "SYSTEM"},
                                   {"role": "user", "content": f"USER {tier}"}]})
            on_event({"type": "first_delta", "provider": "custom", "model": "m"})
        kwargs["on_delta"]({"resolved_question": "Which metrics?", "answer": "Lead", "details": ""})
        kwargs["on_delta"]({"resolved_question": "Which metrics?", "answer": "Lead time", "details": ""})
        return {**_fake_result(answer=f"Lead time ({tier})", details=""),
                "resolved_question": "Which metrics?", "resolved_question_source": "model"}

    monkeypatch.setattr(interview, "generate_interview_answer", generate)


def test_a_press_is_reconstructible_from_action_to_displayed_answer(monkeypatch, isolated_output_dir):
    monkeypatch.setattr("gui.webapi.interview._INTERVIEW_DELTA_MIN_INTERVAL", 0.0)
    api = _make_api(monkeypatch)
    pending = _defer(monkeypatch)
    stem = _begin_session(api)
    _commit(api, stem, [Segment(0, 2, "Which metrics do you track on your current", speaker="them")])
    api._interview_note_live_delta(
        {"generation": 1, "stream": "them", "unstable": {"start": 2.1, "text": "project?"}}, 1)
    _streaming_generate(monkeypatch)
    reply = api.ask_interview_answer("", "quick", {
        "action_id": "a1", "source": "button", "ui_ts": 1_700_000_000_000,
        "visible_tail": "project?", "secret": "ignored",
    })
    for thread in list(pending):
        thread.target()
    api.note_interview_ui_event({"type": "copy", "tier": "quick", "card": "current",
                                 "owner": {"request_id": "1", "attempt_id": "q1"}, "chars": 9, "copied": True})
    api.note_interview_ui_event({"type": "draft_applied", "tier": "quick", "attempt_id": "q1", "version": 2})
    api._interview_trace_writer().flush(stem)

    events = read_trace(_trace_path(isolated_output_dir, stem))
    kinds = [event["type"] for event in events]
    assert kinds[0] == "trace_begin"
    admission = next(event for event in events if event["type"] == "admission")
    assert admission["request_id"] == reply["request_id"]
    assert admission["focus"]["interviewer"] == "Which metrics do you track on your current"
    assert admission["focus"]["tail"] == "project?" and admission["focus"]["related"] is True
    assert admission["visible_tail"] == "project?" and admission["source"] == "button"
    assert "secret" not in json.dumps(events)
    action = next(event for event in events if event["type"] == "action")
    assert action["result"] == "new_request" and action["action_id"] == "a1"
    requests = [event for event in events if event["type"] == "request"]
    assert {event["tier"] for event in requests} == {"quick", "full"}
    assert all(event["system_sha"] for event in requests)
    assert sum(1 for event in events if event["type"] == "prompt") == 1, "preparation stored once"
    assert any(event["type"] == "first_delta" for event in events)
    drafts = [event for event in events if event["type"] == "draft" and event["tier"] == "quick"]
    assert drafts[0]["resolved_question"] == "Which metrics?"
    assert any(event.get("answer") == {"append": " time"} for event in drafts)
    decision = next(event for event in events if event["type"] == "full_decision")
    assert decision["source"] == "quick"
    finishes = [event for event in events if event["type"] == "finish"]
    assert {event["tier"] for event in finishes} == {"quick", "full"}
    assert all(event["resolved_question"] == "Which metrics?" for event in finishes)
    copy_event = next(event for event in events if event["type"] == "ui_copy")
    assert copy_event["owner"] == {"request_id": "1", "attempt_id": "q1"}
    assert any(event["type"] == "ui_draft_applied" for event in events)
    assert all(event["t"] >= 0 for event in events)


def test_ui_events_never_start_generation_and_reject_unknown_types(monkeypatch):
    api = _make_api(monkeypatch)
    pending = _defer(monkeypatch)
    _begin_session(api)
    assert api.note_interview_ui_event({"type": "open_full", "tier": "full"}) == {"ok": True}
    assert api.note_interview_ui_event({"type": "ask"}) == {"ok": False}
    assert api.note_interview_ui_event("copy") == {"ok": False}
    assert pending == []


def test_saving_off_keeps_the_trace_in_ram_only(monkeypatch, isolated_output_dir):
    api = _make_api(monkeypatch, settings_over={"mode": "interview", "interview_save_meeting": False})
    pending = _defer(monkeypatch)
    stem = _begin_session(api)
    _commit(api, stem, [Segment(0, 2, "Question?", speaker="them")])
    _streaming_generate(monkeypatch)
    api.ask_interview_answer("", "quick")
    for thread in list(pending):
        thread.target()
    api._interview_trace_writer().flush()
    assert not _trace_path(isolated_output_dir, stem).exists()
    assert any(event["type"] == "finish" for event in api._interview_trace_writer().events(stem))


def test_deleting_the_meeting_removes_the_trace_for_good(monkeypatch, isolated_output_dir):
    api = _make_api(monkeypatch)
    _defer(monkeypatch)
    stem = _begin_session(api)
    api._interview_trace_writer().flush(stem)
    (isolated_output_dir / f"{stem}.json").write_text("[]", encoding="utf-8")
    assert _trace_path(isolated_output_dir, stem).exists()
    api._recording_save_pending = lambda _stem: False
    api._configuration_locked = lambda: False
    api._interview_discard_for_deleted = lambda _stem: None
    api._emit_meeting_history = lambda: None
    api._last_stem = ""
    reply = api.delete_meeting(stem)
    assert reply.get("ok") is not False, reply
    api._interview_trace_record({"type": "late"}, urgent=True, stem=stem)
    api._interview_trace_writer().flush()
    assert not _trace_path(isolated_output_dir, stem).exists()


def test_trace_file_is_not_a_meeting_and_survives_corruption(isolated_output_dir):
    import output

    _trace_path(isolated_output_dir).write_text("{broken\n", encoding="utf-8")
    assert output.list_saved_meetings() == []
    assert read_trace(_trace_path(isolated_output_dir)) == []


@pytest.mark.parametrize("bad", [None, "x", {"source": "evil", "ui_ts": "nan?", "visible_tail": 5}])
def test_bridge_context_is_sanitized(bad):
    from gui.webapi.interview_tiers import _trace_context

    assert _trace_context(bad) == {}

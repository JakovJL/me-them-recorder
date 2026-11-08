"""Interview knowledge lifecycle through real bridge paths; providers are mocked."""
from __future__ import annotations

import copy
import hashlib
import json
import threading
import time

import pytest

from analysis import interview, knowledge
from gui.webapi.interview_trace import InterviewTraceWriter
from test_interview_bridge import _begin_session, _commit, _fake_result, _make_api
from transcribe.types import Segment

_RealThread = threading.Thread


def _write_base(folder):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "index.md").write_text("# Interview\n- [CV](cv.md)\n- [Project](project.md)\n", encoding="utf-8")
    (folder / "cv.md").write_text("CV body\n", encoding="utf-8")
    (folder / "project.md").write_text("Project body\n", encoding="utf-8")


def _defer(monkeypatch):
    pending = []

    class Deferred:
        def __init__(self, target, **kwargs):
            self.target = target
            self.name = kwargs.get("name", "")

        def start(self):
            pending.append(self)

    monkeypatch.setattr(threading, "Thread", Deferred)
    return pending


def _checked(api):
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline:
        state = api.get_interview_session()["session"]["knowledge"]
        if state["status"] != "checking":
            return state
        threading.Event().wait(0.005)
    pytest.fail("The asynchronous Start check did not finish")


@pytest.fixture()
def setup_api(monkeypatch, tmp_path):
    made = []

    def make(*, enabled=True, settings_over=None, folder=None):
        folder = folder or tmp_path / f"kb-{len(made)}"
        if enabled:
            _write_base(folder)
        options = {"interview_knowledge_dir": str(folder) if enabled else ""}
        options.update(settings_over or {})
        api = _make_api(monkeypatch, settings_over=options)
        written = []
        api._interview_trace_store = InterviewTraceWriter(lambda stem, lines: written.extend(lines))
        api._kb_test_written = written
        pending = _defer(monkeypatch)
        made.append(api)
        stem = _begin_session(api)
        _checked(api)
        _commit(api, stem, [Segment(0, 1, "Question?", speaker="them")])
        return api, pending, stem, folder

    yield make
    for api in made:
        api.cancel_interview_answer()
        api._interview_trace_store.close()


def _selector(monkeypatch, api, *, selected=None, status="ok", before=None):
    calls = []

    def select(index, **kwargs):
        assert not api._interview_lock._is_owned(), "Selector I/O ran under the interview lock"
        calls.append({"index": index, **kwargs})
        if before:
            before(index, kwargs)
        return knowledge.SelectionResult(
            status, selected=list(selected if selected is not None else [1]) if status == "ok" else [],
            raw=json.dumps({"files": selected if selected is not None else [1]}),
            provider=kwargs["primary"]["provider"], model=kwargs["primary"]["model"],
            latency_s=0.01, usage={"prompt_tokens": 10, "completion_tokens": 1},
            messages=knowledge.build_selector_messages(
                index, clarification=kwargs["clarification"], focus=kwargs["focus"], recent=kwargs["recent"],
            ), error="selector unavailable" if status in {"error", "timeout", "unparsed"} else "",
        )

    monkeypatch.setattr(knowledge, "select_files", select)
    return calls


def _answers(monkeypatch, api, *, drop=False):
    calls = []

    def generate(segments, profile, history, question, **kwargs):
        assert not api._interview_lock._is_owned(), "Answer I/O ran under the interview lock"
        files = copy.deepcopy(kwargs.get("knowledge") or [])
        calls.append({**kwargs, "knowledge": files, "question": question, "history": copy.deepcopy(history)})
        messages = interview.build_messages(
            segments, profile, history, question, tier=kwargs.get("tier", ""),
            basis=kwargs.get("basis"), full_follows=kwargs.get("full_follows", False),
            knowledge=None if drop else files,
        )
        on_event = kwargs.get("on_event")
        if on_event:
            if drop:
                on_event({"type": "kb_dropped", "reason": "budget"})
            event = {"type": "request", "messages": messages, "provider": "custom", "model": "answer-model", "structured": True}
            if drop:
                event["knowledge_dropped"] = "budget"
            on_event(event)
        result = {**_fake_result(answer=f"Answer {kwargs.get('tier', 'legacy')}"), "resolved_question": "Question?"}
        if drop:
            result["knowledge_dropped"] = "budget"
        return result

    monkeypatch.setattr(interview, "generate_interview_answer", generate)
    return calls


def _events(api, stem, kind):
    return [event for event in api._interview_trace_writer().events(stem) if event["type"] == kind]


def test_disabled_base_keeps_preparation_and_never_calls_selector(monkeypatch, setup_api):
    api, pending, stem, _folder = setup_api(enabled=False)
    selector_calls = _selector(monkeypatch, api)
    answers = _answers(monkeypatch, api)
    reply = api.ask_interview_answer("", "quick")
    for thread in list(pending):
        thread.target()
    state = reply["session"]["knowledge"]
    assert state["enabled"] is False and state["status"] == "disabled"
    assert selector_calls == []
    assert len(answers) == 2 and all(not item["knowledge"] for item in answers)
    assert len(_events(api, stem, "kb_index")) == 1
    assert [e["status"] for e in _events(api, stem, "kb_select")] == ["disabled"]
    assert len(_events(api, stem, "kb_inject")) == 2
    assert reply["session"]["profile"]["cv_text"]


def test_quick_full_share_one_selection_and_exact_contents_after_an_edit(monkeypatch, setup_api):
    api, pending, stem, folder = setup_api()
    selector_calls = _selector(monkeypatch, api, selected=[2, 1])
    answers = _answers(monkeypatch, api)
    api.ask_interview_answer("", "quick")
    pending[0].target()
    (folder / "project.md").write_text("Edited after Quick", encoding="utf-8")
    pending[1].target()
    assert len(selector_calls) == 1
    assert len(answers) == 2
    assert answers[0]["knowledge"] == answers[1]["knowledge"]
    assert [item["path"] for item in answers[0]["knowledge"]] == ["project.md", "cv.md"]
    assert answers[1]["knowledge"][0]["content"] == "Project body\n"
    assert len(_events(api, stem, "kb_select")) == 1


def test_full_only_requests_select_once_per_new_press_using_quick_route(monkeypatch, setup_api):
    api, pending, stem, _folder = setup_api(settings_over={
        "interview_full_autostart": False, "interview_quick_provider": "custom",
        "interview_quick_model": "quick-selector", "interview_full_provider": "custom",
        "interview_full_model": "full-answer",
    })
    selector_calls = _selector(monkeypatch, api)
    answers = _answers(monkeypatch, api)
    for _number in range(2):
        api.ask_interview_answer("", "full")
        pending[-1].target()
    assert len(selector_calls) == len(answers) == 2
    assert all(call["primary"]["model"] == "quick-selector" for call in selector_calls)
    assert all(call["model"] == "full-answer" for call in answers)
    assert len({event["request_id"] for event in _events(api, stem, "kb_select")}) == 2


def test_selector_uses_full_route_if_quick_has_no_usable_configuration(monkeypatch, setup_api):
    api, pending, _stem, _folder = setup_api(settings_over={
        "interview_full_autostart": False, "interview_quick_provider": "openrouter",
        "interview_quick_model": "provider/model", "interview_full_provider": "custom",
        "interview_full_model": "full-selector",
    })
    selector_calls = _selector(monkeypatch, api)
    _answers(monkeypatch, api)
    api.ask_interview_answer("", "full")
    pending[-1].target()
    assert selector_calls[0]["primary"]["provider"] == "custom"
    assert selector_calls[0]["primary"]["model"] == "full-selector"


@pytest.mark.parametrize("tier", ["quick", "full"])
def test_retry_uses_the_cached_selection_and_file_version(monkeypatch, setup_api, tier):
    api, pending, stem, folder = setup_api(settings_over={"interview_full_autostart": False})
    selector_calls = _selector(monkeypatch, api)
    answers = _answers(monkeypatch, api)
    api.ask_interview_answer("", tier)
    pending[-1].target()
    original = copy.deepcopy(answers[-1]["knowledge"])
    (folder / "cv.md").write_text("A newer version", encoding="utf-8")
    assert api.retry_interview_answer(tier)["ok"]
    pending[-1].target()
    assert len(selector_calls) == 1
    assert answers[-1]["knowledge"] == original
    inject = _events(api, stem, "kb_inject")
    assert len(inject) == 2 and inject[0]["files"] == inject[1]["files"]
    assert inject[0]["attempt_id"] != inject[1]["attempt_id"]


@pytest.mark.parametrize("status", ["error", "timeout", "unparsed", "empty", "no_entries"])
def test_selector_failure_keeps_the_answer_without_knowledge(monkeypatch, setup_api, status):
    api, pending, stem, _folder = setup_api(settings_over={"interview_full_autostart": False})
    _selector(monkeypatch, api, status=status)
    answers = _answers(monkeypatch, api)
    api.ask_interview_answer("", "quick")
    pending[-1].target()
    assert len(answers) == 1 and not answers[0]["knowledge"]
    assert api.get_interview_session()["session"]["tiers"]["quick"]["state"] == "ready"
    assert _events(api, stem, "kb_select")[0]["status"] == status


def test_file_deleted_after_selection_is_dropped_and_other_files_are_kept(monkeypatch, setup_api):
    api, pending, stem, folder = setup_api(settings_over={"interview_full_autostart": False})
    _selector(monkeypatch, api, selected=[1, 2], before=lambda *_args: (folder / "cv.md").unlink())
    answers = _answers(monkeypatch, api)
    api.ask_interview_answer("", "quick")
    pending[-1].target()
    assert [item["path"] for item in answers[0]["knowledge"]] == ["project.md"]
    inject = _events(api, stem, "kb_inject")[0]
    assert inject["dropped"][0]["path"] == "cv.md"
    assert inject["dropped"][0]["reason"] == "missing"
    assert api._interview_history[-1]["kb_files"] == ["project.md"]


def test_trace_links_selection_injection_prompts_and_history_without_credentials(monkeypatch, setup_api):
    api, pending, stem, _folder = setup_api(settings_over={"interview_full_autostart": False})
    _selector(monkeypatch, api)
    _answers(monkeypatch, api)
    reply = api.ask_interview_answer("Manual question", "quick")
    pending[-1].target()
    select = _events(api, stem, "kb_select")[0]
    inject = _events(api, stem, "kb_inject")[0]
    request = _events(api, stem, "request")[0]
    prompts = _events(api, stem, "prompt")
    assert select["request_id"] == inject["request_id"] == request["request_id"] == reply["request_id"]
    assert inject["attempt_id"] == request["attempt_id"]
    assert select["input"]["source"] == "clarification"
    assert select["input"]["question"] == "Manual question"
    assert select["messages_ref"] in {prompt["sha"] for prompt in prompts}
    assert select["raw"] == '{"files": [1]}'
    assert select["selected"] == [1]
    file = inject["files"][0]
    assert (file["id"], file["path"], file["chars"]) == (1, "cv.md", 8)
    assert file["sha256"] == hashlib.sha256(b"CV body\n").hexdigest()
    assert file["mtime"].endswith("Z")
    assert inject["budget_dropped"] is False
    assert api._interview_history[-1]["kb_files"] == ["cv.md"]
    assert "sk-secret-xyz" not in json.dumps(api._interview_trace_writer().events(stem))
    assert "sk-secret-xyz" not in json.dumps(api.get_interview_session())


def test_budget_drop_is_traced_and_history_only_lists_actually_injected_files(monkeypatch, setup_api):
    api, pending, stem, _folder = setup_api(settings_over={"interview_full_autostart": False})
    _selector(monkeypatch, api)
    _answers(monkeypatch, api, drop=True)
    api.ask_interview_answer("", "quick")
    pending[-1].target()
    inject = _events(api, stem, "kb_inject")[0]
    assert inject["files"] == [] and inject["budget_dropped"] is True
    assert _events(api, stem, "kb_dropped")[0]["reason"] == "budget"
    assert api._interview_history[-1]["kb_files"] == []


def test_latest_two_questions_keep_their_file_provenance(monkeypatch, setup_api):
    api, pending, _stem, _folder = setup_api(settings_over={"interview_full_autostart": False})
    calls = _selector(monkeypatch, api)
    _answers(monkeypatch, api)
    for number in range(4):
        api.ask_interview_answer(f"Question {number}", "quick")
        pending[-1].target()
    assert len(calls[-1]["recent"]) == 2
    assert all(entry["kb_files"] == ["cv.md"] for entry in calls[-1]["recent"])


def test_legacy_retry_shares_selection_without_putting_locks_into_its_snapshot(monkeypatch, setup_api):
    api, pending, stem, folder = setup_api()
    selector_calls = _selector(monkeypatch, api)
    answers = _answers(monkeypatch, api)
    api.ask_interview_answer("Legacy question")
    pending[-1].target()
    original = copy.deepcopy(answers[-1]["knowledge"])
    (folder / "cv.md").write_text("Edited", encoding="utf-8")
    assert api.retry_interview_answer()["ok"]
    pending[-1].target()
    assert len(selector_calls) == 1 and answers[-1]["knowledge"] == original
    assert len(_events(api, stem, "kb_select")) == 1
    assert len(_events(api, stem, "kb_inject")) == 2
    assert api._interview_history[-1]["kb_files"] == ["cv.md"]


def test_no_save_keeps_knowledge_trace_and_history_in_ram_only(monkeypatch, setup_api, isolated_output_dir):
    api, pending, stem, _folder = setup_api(settings_over={"mode": "interview", "interview_save_meeting": False})
    _selector(monkeypatch, api)
    _answers(monkeypatch, api)
    api.ask_interview_answer("", "quick")
    for thread in list(pending):
        thread.target()
    assert api._interview_history[-1]["kb_files"] == ["cv.md"]
    assert _events(api, stem, "kb_select")
    api._interview_trace_writer().flush(stem)
    assert api._kb_test_written == []
    assert not (isolated_output_dir / f"{stem}.interview.json").exists()


def test_start_checks_files_on_a_worker_without_blocking_capture(monkeypatch, tmp_path):
    folder = tmp_path / "async"
    _write_base(folder)
    api = _make_api(monkeypatch, settings_over={"interview_knowledge_dir": str(folder)})
    api._interview_trace_store = InterviewTraceWriter(lambda *_args: None)
    entered, release = threading.Event(), threading.Event()
    caller = threading.get_ident()
    original = knowledge.KnowledgeStore.load_index

    def blocked(store):
        assert threading.get_ident() != caller
        assert not api._interview_lock._is_owned()
        entered.set()
        assert release.wait(2)
        return original(store)

    monkeypatch.setattr(knowledge.KnowledgeStore, "load_index", blocked)
    try:
        _begin_session(api)
        assert entered.wait(1)
        assert api.get_interview_session()["session"]["knowledge"]["status"] == "checking"
        release.set()
        assert _checked(api)["status"] == "ok"
    finally:
        release.set()
        api.cancel_interview_answer()
        api._interview_trace_store.close()


def test_dir_and_start_report_stay_frozen_until_the_next_session(monkeypatch, setup_api, tmp_path):
    api, pending, stem, folder = setup_api(settings_over={"interview_full_autostart": False})
    next_folder = tmp_path / "next-base"
    _write_base(next_folder)
    (next_folder / "cv.md").write_text("Next session CV", encoding="utf-8")
    api.settings.interview_knowledge_dir = str(next_folder)
    calls = _selector(monkeypatch, api)
    answers = _answers(monkeypatch, api)
    api.ask_interview_answer("", "quick")
    pending[-1].target()
    assert calls[0]["index"].dir == str(folder)
    assert answers[0]["knowledge"][0]["content"] == "CV body\n"
    before = api.get_interview_session()["session"]["knowledge"]
    (folder / "cv.md").unlink()
    api.ask_interview_answer("", "quick")
    pending[-1].target()
    assert api.get_interview_session()["session"]["knowledge"] == before
    assert len(_events(api, stem, "kb_index")) == 2
    stem = _begin_session(api, "next-session")
    _checked(api)
    _commit(api, stem, [Segment(0, 1, "Next?", speaker="them")])
    api.ask_interview_answer("", "quick")
    pending[-1].target()
    assert calls[-1]["index"].dir == str(next_folder)
    assert answers[-1]["knowledge"][0]["content"] == "Next session CV"


def test_stale_start_check_cannot_publish_into_a_new_session(monkeypatch, setup_api):
    api, _pending, _stem, _folder = setup_api()
    entered, release, finished = threading.Event(), threading.Event(), threading.Event()
    original = knowledge.KnowledgeStore.load_index
    count = {"n": 0}

    def blocked(store):
        count["n"] += 1
        if count["n"] == 1:
            entered.set()
            assert release.wait(2)
            finished.set()
        return original(store)

    monkeypatch.setattr(knowledge.KnowledgeStore, "load_index", blocked)
    try:
        _begin_session(api, "stale")
        assert entered.wait(1)
        api.settings.interview_knowledge_dir = ""
        _begin_session(api, "current")
        release.set()
        assert finished.wait(1)
        assert _checked(api)["status"] == "disabled"
        assert len(_events(api, "current", "kb_index")) == 1
    finally:
        release.set()


def test_first_arriving_full_selects_once_while_quick_waits(monkeypatch, setup_api):
    api, pending, stem, _folder = setup_api()
    entered, release = threading.Event(), threading.Event()

    def block(*_args):
        entered.set()
        assert release.wait(2)

    selected = _selector(monkeypatch, api, before=block)
    answers = _answers(monkeypatch, api)
    api.ask_interview_answer("", "quick")
    full = _RealThread(target=pending[1].target)
    quick = _RealThread(target=pending[0].target)
    full.start()
    try:
        assert entered.wait(1), "Full must select before waiting for Quick"
        quick.start()
        assert len(selected) == 1 and not answers
    finally:
        release.set()
        full.join(3)
        if quick.ident is not None:
            quick.join(3)
    assert not full.is_alive() and not quick.is_alive()
    assert len(selected) == 1 and len(answers) == 2
    assert answers[0]["knowledge"] == answers[1]["knowledge"]
    assert len(_events(api, stem, "kb_select")) == 1


@pytest.mark.parametrize("action", ["new_press", "cancel", "stop"])
def test_pending_selector_is_cancelled_and_cannot_publish_an_answer(monkeypatch, setup_api, action):
    api, pending, stem, _folder = setup_api()
    entered, cancelled = threading.Event(), threading.Event()

    def block(_index, kwargs):
        entered.set()
        assert kwargs["cancel"].wait(2)
        cancelled.set()

    calls = _selector(monkeypatch, api, before=block)
    answers = _answers(monkeypatch, api)
    api.ask_interview_answer("", "quick")
    old_full = pending[1]
    worker = _RealThread(target=pending[0].target)
    worker.start()
    try:
        assert entered.wait(1)
        if action == "new_press":
            api.ask_interview_answer("New question", "quick")
        elif action == "cancel":
            api.cancel_interview_answer("quick")
        else:
            api._interview_handle_stop_begin(stem)
        assert cancelled.wait(1)
    finally:
        api.cancel_interview_answer()
        worker.join(3)
    old_full.target()
    assert not worker.is_alive() and not answers
    assert len(calls) == 1
    assert _events(api, stem, "kb_select")[0]["status"] == "cancelled"


def test_retry_after_selector_cancel_reuses_the_empty_result(monkeypatch, setup_api):
    api, pending, stem, _folder = setup_api(settings_over={"interview_full_autostart": False})
    entered = threading.Event()

    def block(_index, kwargs):
        entered.set()
        assert kwargs["cancel"].wait(2)

    calls = _selector(monkeypatch, api, before=block)
    answers = _answers(monkeypatch, api)
    api.ask_interview_answer("", "quick")
    worker = _RealThread(target=pending[0].target)
    worker.start()
    assert entered.wait(1)
    api.cancel_interview_answer("quick")
    worker.join(3)
    assert api.retry_interview_answer("quick")["ok"]
    pending[-1].target()
    assert len(calls) == 1 and len(answers) == 1 and not answers[0]["knowledge"]
    assert len(_events(api, stem, "kb_select")) == 1


@pytest.mark.parametrize("problem", ["no_entries", "missing_index", "index_too_large"])
def test_unavailable_index_skips_the_selector(monkeypatch, setup_api, problem):
    api, pending, stem, folder = setup_api(settings_over={"interview_full_autostart": False})
    if problem == "missing_index":
        (folder / "index.md").unlink()
    else:
        (folder / "index.md").write_text("# empty" if problem == "no_entries" else "x" * 32001, encoding="utf-8")
    calls = _selector(monkeypatch, api)
    answers = _answers(monkeypatch, api)
    api.ask_interview_answer("", "quick")
    pending[-1].target()
    assert not calls and not answers[0]["knowledge"]
    assert _events(api, stem, "kb_select")[0]["status"] == problem


def test_file_reads_and_unexpected_failures_stay_outside_the_lock(monkeypatch, setup_api):
    api, pending, stem, _folder = setup_api()
    _selector(monkeypatch, api, selected=[1, 2])
    answers = _answers(monkeypatch, api)
    original = knowledge.KnowledgeStore.read

    def read(store, entry):
        assert not api._interview_lock._is_owned()
        if entry.path == "cv.md":
            raise RuntimeError("untrusted secret error text")
        return original(store, entry)

    monkeypatch.setattr(knowledge.KnowledgeStore, "read", read)
    api.ask_interview_answer("", "quick")
    for thread in pending:
        thread.target()
    assert len(answers) == 2
    assert len(_events(api, stem, "kb_select")) == 1
    assert "untrusted secret error text" not in json.dumps(api._interview_trace_writer().events(stem))


def test_actual_mocked_transports_use_one_selector_and_trace_every_answer_attempt(monkeypatch, setup_api):
    from analysis import custom_api

    api, pending, stem, _folder = setup_api()
    requests = []

    def request(payload, _key, **kwargs):
        assert not api._interview_lock._is_owned()
        assert kwargs.get("on_delta") is not None and kwargs.get("cancel") is not None
        assert kwargs["base_url"] == "http://localhost:1234/v1"
        requests.append(copy.deepcopy(payload))
        selector = "<index>" in payload["messages"][1]["content"]
        response = {"files": [1]} if selector else {
            "resolved_question": "Question?", "answer": "A useful answer", "details": "Details",
        }
        properties = payload.get("response_format", {}).get("json_schema", {}).get("schema", {}).get("properties", {})
        if not selector and "story" in properties:
            response = {"story": "For example, I checked a release."}
        content = json.dumps(response)
        kwargs["on_delta"]("content", content)
        return {"model": payload["model"], "choices": [{"message": {"content": content}}]}

    monkeypatch.setattr(custom_api, "_request_json", request)
    api.ask_interview_answer("", "quick")
    # Timer internally constructs a Thread; use the real implementation after
    # collecting the jobs with the fixture's deferred thread double.
    monkeypatch.setattr(threading, "Thread", _RealThread)
    for thread in list(pending):
        thread.target()
    retry = api.retry_interview_answer("quick")
    assert retry["ok"]
    worker = api._interview_tier_runtime["quick"]["thread"]
    worker.join(3)
    assert not worker.is_alive()
    assert len(requests) == 4
    assert sum("<index>" in request["messages"][1]["content"] for request in requests) == 1
    answer_requests = [request for request in requests if "<index>" not in request["messages"][1]["content"]]
    assert all("CV body\n" in request["messages"][0]["content"] for request in answer_requests)
    events = api._interview_trace_writer().events(stem)
    assert len(_events(api, stem, "kb_select")) == 1
    assert len(_events(api, stem, "kb_inject")) == 3
    assert next(i for i, event in enumerate(events) if event["type"] == "kb_select") < next(i for i, event in enumerate(events) if event["type"] == "kb_inject")
    assert len(api._interview_history) == 3


def test_oversized_index_disables_the_base_until_the_next_session(monkeypatch, setup_api):
    api, pending, _stem, folder = setup_api(settings_over={"interview_full_autostart": False})
    (folder / "index.md").write_text("x" * 32001, encoding="utf-8")
    stem = _begin_session(api, "oversized")
    assert _checked(api)["status"] == "index_too_large"
    (folder / "index.md").write_text("- [CV](cv.md)", encoding="utf-8")
    _commit(api, stem, [Segment(0, 1, "Question?", speaker="them")])
    calls = _selector(monkeypatch, api)
    answers = _answers(monkeypatch, api)
    api.ask_interview_answer("", "quick")
    pending[-1].target()
    assert not calls and not answers[0]["knowledge"]
    assert _events(api, stem, "kb_select")[0]["status"] == "index_too_large"


@pytest.mark.parametrize("failure", [RuntimeError, OSError])
def test_check_worker_start_failure_is_fail_open(monkeypatch, setup_api, failure):
    import gui.webapi.interview_knowledge as wiring

    api, pending, _stem, _folder = setup_api(settings_over={"interview_full_autostart": False})

    class CannotStart:
        def __init__(self, **_kwargs):
            pass

        def start(self):
            raise failure("Cannot start check")

    monkeypatch.setattr(wiring, "_Thread", CannotStart)
    stem = _begin_session(api, "cannot-check")
    assert _checked(api)["status"] == "error"
    _commit(api, stem, [Segment(0, 1, "Question?", speaker="them")])
    answers = _answers(monkeypatch, api)
    calls = _selector(monkeypatch, api)
    api.ask_interview_answer("", "quick")
    pending[-1].target()
    assert not calls and not answers[0]["knowledge"]


def test_one_info_line_per_press_and_no_new_line_for_retry(monkeypatch, setup_api, caplog):
    api, pending, _stem, _folder = setup_api()
    _selector(monkeypatch, api)
    _answers(monkeypatch, api)
    with caplog.at_level("INFO", logger="gui.webapi.interview_knowledge"):
        api.ask_interview_answer("", "quick")
        for thread in list(pending):
            thread.target()
        api.retry_interview_answer("quick")
        pending[-1].target()
    records = [record.message for record in caplog.records if record.name == "gui.webapi.interview_knowledge"]
    assert records == ["Interview knowledge: status=ok files=1 latency_s=0.010"]


def test_unreadable_selected_file_does_not_hide_the_other_file(monkeypatch, setup_api):
    api, pending, stem, _folder = setup_api(settings_over={"interview_full_autostart": False})
    original = knowledge.KnowledgeStore.read

    def read(store, entry):
        assert not api._interview_lock._is_owned()
        if entry.path == "cv.md":
            raise PermissionError("private failure details")
        return original(store, entry)

    _selector(monkeypatch, api, selected=[1, 2], before=lambda *_args: monkeypatch.setattr(knowledge.KnowledgeStore, "read", read))
    answers = _answers(monkeypatch, api)
    api.ask_interview_answer("", "quick")
    pending[-1].target()
    assert [file["path"] for file in answers[0]["knowledge"]] == ["project.md"]
    inject = _events(api, stem, "kb_inject")[0]
    assert inject["dropped"][0]["reason"] == "unreadable"
    assert "private failure details" not in json.dumps(api._interview_trace_writer().events(stem))


def test_reserve_answer_records_a_second_injection_from_the_same_selection(monkeypatch, setup_api):
    from analysis import core, custom_api, groq

    api, pending, stem, _folder = setup_api(settings_over={
        "interview_full_autostart": False, "interview_quick_fallback_provider": "groq",
        "interview_quick_fallback_model": groq.DEFAULT_GROQ_ANALYSIS_MODEL,
    })
    api._groq_key = "fake-reserve-key"
    calls = _selector(monkeypatch, api)

    def primary(*_args, **_kwargs):
        raise core.AnalysisError("HTTP 503")

    def reserve(payload, _key, **kwargs):
        assert "CV body\n" in payload["messages"][0]["content"]
        text = json.dumps({"resolved_question": "Question?", "answer": "Reserve answer", "details": ""})
        kwargs["on_delta"]("content", text)
        return {"model": payload["model"], "choices": [{"message": {"content": text}}]}

    monkeypatch.setattr(custom_api, "_request_json", primary)
    monkeypatch.setattr(groq, "_request_json", reserve)
    api.ask_interview_answer("", "quick")
    pending[-1].target()
    assert len(calls) == 1
    injections = _events(api, stem, "kb_inject")
    assert [event["provider"] for event in injections] == ["custom", "groq"]
    assert injections[0]["files"] == injections[1]["files"]
    assert [event["provider_attempt"] for event in injections] == [1, 2]
    assert api._interview_history[-1]["fallback_used"] is True
    assert api._interview_history[-1]["kb_files"] == ["cv.md"]


@pytest.mark.parametrize("enabled", [True, False])
def test_refused_exit_keeps_the_live_session_usable(monkeypatch, setup_api, enabled):
    api, pending, _stem, _folder = setup_api(enabled=enabled, settings_over={"interview_full_autostart": False})
    api._interview_dirty = True
    monkeypatch.setattr(api, "_interview_save_locked", lambda **_kwargs: False)
    assert api._interview_handle_prepare_close() is False
    calls = _answers(monkeypatch, api)
    _selector(monkeypatch, api)
    assert api.ask_interview_answer("", "quick")["ok"]
    pending[-1].target()
    assert len(calls) == 1
    assert bool(calls[0]["knowledge"]) is enabled
    assert api.get_interview_session()["session"]["tiers"]["quick"]["state"] == "ready"


def test_late_stop_for_another_stem_does_not_end_the_current_knowledge_session(monkeypatch, setup_api):
    api, pending, _stem, _folder = setup_api(settings_over={"interview_full_autostart": False})
    api._interview_handle_stop_begin("old-meeting")
    assert api.get_interview_session()["session"]["active"] is True
    calls = _answers(monkeypatch, api)
    _selector(monkeypatch, api)
    assert api.ask_interview_answer("", "quick")["ok"]
    pending[-1].target()
    assert len(calls) == 1 and calls[0]["knowledge"]

"""Synthetic regressions for ``tools/interview_trace_replay.py``.

Every fixture here is generated in ``tmp_path``. No test reads the owner's
private case package, credentials, output history or meeting recordings, and
no test opens a real provider connection.
"""
from __future__ import annotations

import copy
import hashlib
import json
import sys
import urllib.error
from pathlib import Path

import pytest

from analysis import core, custom_api, interview

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import interview_trace_replay as replay  # noqa: E402


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _profile() -> dict[str, str]:
    return {
        "cv_text": "SYNTHETIC CV TEXT",
        "position": "Synthetic QA role",
        "style": "",
        "style_template": "",
        "instructions": "",
        "language": "en",
        "english_level": "normal",
    }


def _focus(
    interviewer: str = "What is synthetic testing?",
    tail: str = "",
    related: bool = False,
) -> dict[str, object]:
    if tail and related and interviewer:
        hint = f"{interviewer} {tail}".strip()
    else:
        hint = (tail or interviewer).strip()
    return {
        "interviewer": interviewer,
        "tail": tail,
        "related": related,
        "hint": hint,
    }


def _knowledge() -> list[dict[str, str]]:
    content = "Synthetic knowledge content."
    return [{
        "path": "notes/synthetic.md",
        "title": "Synthetic note",
        "content": content,
        "sha256": _sha(content),
    }]


def _conversation(request_id: object) -> str:
    return (
        f"[00:00:01] Interviewer: CASE{request_id} What is synthetic testing?\n"
        f"[00:00:05] Candidate: CASE{request_id} I test synthetic fixtures."
    )


def _full_basis(answer: str = "OLD QUICK") -> dict[str, str]:
    return {
        "resolved_question": "OLD QUESTION",
        "answer": answer,
        "details": "",
    }


def _old_history(request_id: object) -> dict[str, object]:
    return {
        "question": f"OLD{request_id}",
        "answer": f"OLD{request_id}A",
        "details": "",
        "tier": "quick",
        "request_id": request_id,
        "resolved_question": f"OLD{request_id}",
    }


def _request(
    *,
    tier: str,
    attempt_id: str,
    provider: str,
    model: str,
    reasoning: str,
    structured: bool,
    stage: str,
    conversation: str,
    history: list[dict[str, object]],
    knowledge: list[dict[str, str]],
    basis: dict[str, str] | None,
    base_url: str,
) -> dict[str, object]:
    builder_system = f"SYNTHETIC BASELINE {tier.upper()} SYSTEM"
    builder_user = (
        f"SYNTHETIC BASELINE {tier.upper()} INSTRUCTIONS for {conversation}"
    )
    if basis is not None:
        builder_user += "\n" + interview._basis_block(basis)
        builder_user += (
            "\n<quick_draft> answers this same question and the candidate is "
            "saying it now; it is not an earlier suggestion."
        )
    builder = [
        {"role": "system", "content": builder_system},
        {"role": "user", "content": builder_user},
    ]
    payload = core._payload(
        model,
        builder_user,
        system_prompt=builder_system,
        schema=interview._interview_schema(
            tier, tier == "full" and basis is not None
        ),
        schema_name="interview_answer",
        structured_output=structured,
    )["messages"]
    recorded = builder if stage == "before_payload" else payload
    return {
        "tier": tier,
        "attempt_id": attempt_id,
        "provider": provider,
        "model": model,
        "reasoning": reasoning,
        "structured": structured,
        "original_messages": recorded,
        "original_builder_messages": builder,
        "original_payload_messages": payload,
        "original_system_sha": _sha(recorded[0]["content"])[:16],
        "original_user_sha256": _sha(recorded[1]["content"]),
        "trace_stage": stage,
        "frozen_conversation": conversation,
        "frozen_history": history,
        "frozen_knowledge": knowledge,
        "original_basis": basis,
        "base_url": base_url,
    }


def _case(
    request_id: object,
    *,
    conversation: str | None = None,
    focus: dict[str, object] | None = None,
    clarification: str = "",
    history: list[dict[str, object]] | None = None,
    knowledge: list[dict[str, str]] | None = None,
    quick_stage: str = "request",
    full_stage: str = "before_payload",
    full_basis: dict[str, str] | None = None,
    saved_results: list[dict[str, object]] | None = None,
    cancellations: list[dict[str, object]] | None = None,
    provider: str = "custom",
    model: str = "synthetic-model",
    reasoning: str = "off",
    structured: bool = True,
    base_url: str = "http://127.0.0.1:9/v1",
) -> dict[str, object]:
    history = list(history or [])
    knowledge = list(knowledge or [])
    conversation = conversation or _conversation(request_id)
    focus = focus or _focus()
    admission = {
        "focus": focus,
        "clarification": clarification,
        "history_count": len(history),
    }
    requests = [
        _request(
            tier="quick",
            attempt_id=f"{request_id}-quick",
            provider=provider,
            model=model,
            reasoning=reasoning,
            structured=structured,
            stage=quick_stage,
            conversation=conversation,
            history=history,
            knowledge=knowledge,
            basis=None,
            base_url=base_url,
        ),
        _request(
            tier="full",
            attempt_id=f"{request_id}-full",
            provider=provider,
            model=model,
            reasoning=reasoning,
            structured=structured,
            stage=full_stage,
            conversation=conversation,
            history=history,
            knowledge=knowledge,
            basis=full_basis,
            base_url=base_url,
        ),
    ]
    return {
        "schema_version": 2,
        "request_id": request_id,
        "admission": admission,
        "frozen_profile": _profile(),
        "saved_results": list(saved_results or []),
        "original_cancellations": list(cancellations or []),
        "original_requests": requests,
    }


def _case_bytes(case: dict[str, object]) -> bytes:
    return json.dumps(case, ensure_ascii=False).encode("utf-8")


def _write_cases(
    root: Path,
    cases: list[dict[str, object]],
    *,
    targeted: list[object] | None = None,
) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    targeted = list(targeted or [])
    entries = []
    for case in cases:
        filename = f"case-{case['request_id']}.json"
        data = _case_bytes(case)
        (root / filename).write_bytes(data)
        entries.append({
            "request_id": case["request_id"],
            "filename": filename,
            "sha256": hashlib.sha256(data).hexdigest(),
            "targeted": case["request_id"] in targeted,
        })
    manifest = {
        "cases": entries,
        "targeted_request_ids": targeted,
    }
    (root / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False),
        encoding="utf-8",
    )
    return root


def _mutate_case(
    root: Path,
    request_id: object,
    mutator,
    *,
    update_manifest: bool = True,
) -> None:
    filename = f"case-{request_id}.json"
    path = root / filename
    case = json.loads(path.read_text(encoding="utf-8"))
    mutator(case)
    data = _case_bytes(case)
    path.write_bytes(data)
    if not update_manifest:
        return
    manifest_path = root / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for entry in manifest["cases"]:
        if entry["request_id"] == request_id:
            entry["sha256"] = hashlib.sha256(data).hexdigest()
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")


def _rewrite_manifest(root: Path, mutator) -> None:
    path = root / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    mutator(manifest)
    path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")


def _response(
    payload: dict[str, object],
    *,
    quick_answer: str = "Synthetic answer",
    story: str = "Synthetic story",
) -> dict[str, object]:
    user = str(payload["messages"][1]["content"])  # type: ignore[index]
    continuing = "<quick_draft" in user
    if continuing:
        value = {"resolved_question": "Synthetic question", "story": story}
    else:
        value = {
            "resolved_question": "Synthetic question",
            "answer": quick_answer,
            "details": "",
        }
    return {
        "choices": [{
            "message": {"content": json.dumps(value)},
            "finish_reason": "stop",
        }],
        "model": payload.get("model", ""),
        "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
    }


def _install_fake_transport(monkeypatch, responder):
    calls: list[dict[str, object]] = []

    def fake(payload, api_key, **kwargs):
        calls.append({"payload": payload, "api_key": api_key, **kwargs})
        outcome = responder(payload)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    monkeypatch.setattr(custom_api, "_request_json", fake)
    return calls, fake


def _read_jsonl(path: Path) -> list[dict[str, object]]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _read_summary(path: Path) -> dict[str, object]:
    return json.loads(path.read_text(encoding="utf-8"))


def _send(root: Path, out: Path, *extra: str) -> int:
    return replay.main([
        "--cases-dir", str(root),
        "--send",
        "--out-dir", str(out),
        *extra,
    ])


# -- loading and validation ---------------------------------------------------


@pytest.mark.parametrize("field,value,match", [
    ("model", "", "model must be nonempty"),
    ("model", "   ", "model must be nonempty"),
    ("trace_stage", "unknown", "trace_stage must identify"),
])
def test_load_cases_rejects_silent_model_defaults_and_unknown_trace_stages(tmp_path, field, value, match):
    root = _write_cases(tmp_path / "cases", [_case(101)])
    _mutate_case(root, 101, lambda case: case["original_requests"][0].__setitem__(field, value))
    with pytest.raises(replay.ReplayCaseError, match=match):
        replay.load_cases(root)


def test_replay_enforces_production_question_bounds(tmp_path):
    for number, change, message in (
        (101, lambda case: case["admission"].__setitem__("clarification", "x" * 4001),
         "clarification exceeds"),
        (102, lambda case: case["admission"].__setitem__(
            "focus", {"interviewer": "", "tail": "", "related": False, "hint": ""}),
         "question or interviewer focus"),
    ):
        root = _write_cases(tmp_path / str(number), [_case(number)])
        _mutate_case(root, number, change)
        with pytest.raises(replay.ReplayCaseError, match=message):
            replay.load_cases(root)


def test_session_dry_hash_is_explicitly_a_frozen_reference(tmp_path, capsys):
    root = _write_cases(tmp_path / "cases", [_case(101)])
    assert replay.main(["--cases-dir", str(root), "--mode", "session"]) == 0
    summary = json.loads(capsys.readouterr().out)
    for request in summary["case_hashes"][0]["requests"]:
        assert request["candidate_messages_sha256"] is None
        assert request["candidate_reference_messages_sha256"]
        assert request["candidate_hash_scope"] == "frozen_reference"


def test_recorded_context_bound_is_used_by_shared_generation(tmp_path, monkeypatch):
    root = _write_cases(tmp_path / "cases", [_case(101)])
    for tier in ("quick", "full"):
        _mutate_case(root, 101, lambda case, tier=tier: next(
            request for request in case["original_requests"] if request["tier"] == tier
        ).__setitem__("context_length", 1))
    monkeypatch.setattr("credentials.load_tokens", lambda: None)

    def forbidden(*args, **kwargs):
        pytest.fail("Context cannot fit; transport must not run")

    monkeypatch.setattr(custom_api, "_request_json", forbidden)
    out = tmp_path / "results"
    assert _send(root, out) == 1
    rows = _read_jsonl(out / "results.jsonl")
    assert all(row["status"] == "failed" for row in rows)
    assert all(row["error_type"] == "InterviewContextError" for row in rows)
    assert all(row["context_budget_source"] == "recorded" for row in rows)
    assert all(not row["payload_requests"] for row in rows)


def test_frozen_index_hash_is_checked_when_present(tmp_path):
    root = _write_cases(tmp_path / "cases", [_case(101)])
    index = {"content": "Synthetic index", "sha256": _sha("Synthetic index")}
    _rewrite_manifest(root, lambda manifest: manifest.__setitem__("frozen_index", index))
    assert replay.load_manifest(root).has_frozen_index
    _rewrite_manifest(root, lambda manifest: manifest["frozen_index"].__setitem__("content", "Changed"))
    with pytest.raises(replay.ReplayCaseError, match="frozen_index content hash"):
        replay.load_cases(root)


def test_load_cases_accepts_both_trace_stages(tmp_path):
    root = _write_cases(
        tmp_path / "cases",
        [
            _case(
                101,
                quick_stage="request",
                full_stage="before_payload",
                full_basis=_full_basis(),
            ),
            _case(
                102,
                quick_stage="before_payload",
                full_stage="request",
                full_basis=_full_basis(),
            ),
        ],
        targeted=[101],
    )
    cases = replay.load_cases(root)
    assert [case["request_id"] for case in cases] == [101, 102]
    first = cases[0]
    assert first["original_requests"][0]["trace_stage"] == "request"
    assert (
        first["original_requests"][0]["original_messages"]
        == first["original_requests"][0]["original_payload_messages"]
    )
    assert first["original_requests"][1]["trace_stage"] == "before_payload"
    assert (
        first["original_requests"][1]["original_messages"]
        == first["original_requests"][1]["original_builder_messages"]
    )
    second = cases[1]
    assert (
        second["original_requests"][0]["original_messages"]
        == second["original_requests"][0]["original_builder_messages"]
    )
    assert (
        second["original_requests"][1]["original_messages"]
        == second["original_requests"][1]["original_payload_messages"]
    )


def test_load_cases_rejects_a_stage_message_mismatch(tmp_path):
    root = _write_cases(
        tmp_path / "cases",
        [_case(101, structured=False, quick_stage="before_payload")],
        targeted=[101],
    )

    def mutate(case):
        quick = case["original_requests"][0]
        quick["original_messages"] = quick["original_payload_messages"]

    _mutate_case(root, 101, mutate)
    with pytest.raises(replay.ReplayCaseError, match="before_payload"):
        replay.load_cases(root)


def test_load_cases_rejects_case_file_tampering(tmp_path):
    root = _write_cases(tmp_path / "cases", [_case(101)], targeted=[101])
    path = root / "case-101.json"
    path.write_text(path.read_text(encoding="utf-8") + " ", encoding="utf-8")
    with pytest.raises(replay.ReplayCaseError, match="sha256"):
        replay.load_cases(root)


def test_load_cases_rejects_recorded_system_hash_tampering(tmp_path):
    root = _write_cases(tmp_path / "cases", [_case(101)], targeted=[101])

    def mutate(case):
        for key in (
            "original_messages",
            "original_builder_messages",
            "original_payload_messages",
        ):
            case["original_requests"][0][key][0]["content"] += " tampered"

    _mutate_case(root, 101, mutate)
    with pytest.raises(replay.ReplayCaseError, match="system hash"):
        replay.load_cases(root)


def test_load_cases_rejects_recorded_user_hash_tampering(tmp_path):
    root = _write_cases(tmp_path / "cases", [_case(101)], targeted=[101])

    def mutate(case):
        for key in (
            "original_messages",
            "original_builder_messages",
            "original_payload_messages",
        ):
            case["original_requests"][0][key][1]["content"] += " tampered"

    _mutate_case(root, 101, mutate)
    with pytest.raises(replay.ReplayCaseError, match="user hash"):
        replay.load_cases(root)


def test_load_cases_rejects_knowledge_hash_tampering(tmp_path):
    root = _write_cases(
        tmp_path / "cases",
        [_case(101, knowledge=_knowledge())],
        targeted=[101],
    )

    def mutate(case):
        case["original_requests"][0]["frozen_knowledge"][0]["content"] += " tampered"

    _mutate_case(root, 101, mutate)
    with pytest.raises(replay.ReplayCaseError, match="content hash"):
        replay.load_cases(root)


@pytest.mark.parametrize(
    ("mutator", "match"),
    [
        (lambda case: case.pop("saved_results"), "saved_results"),
        (lambda case: case["original_requests"].pop(), "exactly quick and full"),
        (
            lambda case: case["original_requests"].__setitem__(
                1, copy.deepcopy(case["original_requests"][0])
            ),
            "exactly one quick and one full",
        ),
        (lambda case: case.__setitem__("schema_version", 1), "schema_version"),
        (
            lambda case: case["original_requests"][0].__setitem__("tier", "full"),
            "exactly one quick and one full",
        ),
        (
            lambda case: case["admission"].__setitem__("history_count", 99),
            "history_count",
        ),
        (
            lambda case: case["admission"]["focus"].__setitem__("hint", "wrong"),
            "hint",
        ),
        (
            lambda case: case["original_requests"][0][
                "original_builder_messages"
            ][0].__setitem__("role", "assistant"),
            "system then user",
        ),
        (
            lambda case: case["original_requests"][0].__setitem__(
                "original_basis", _full_basis()
            ),
            "must not carry a basis",
        ),
        (
            lambda case: case["original_requests"][1].__setitem__(
                "original_basis", None
            ),
            "quick_draft block",
        ),
        (
            lambda case: case["original_requests"][0].__setitem__("reasoning", "ultra"),
            "reasoning",
        ),
        (
            lambda case: case["original_requests"][0].__setitem__("provider", "unknown"),
            "provider",
        ),
        (
            lambda case: case["original_requests"][0].__setitem__("structured", "yes"),
            "structured",
        ),
    ],
)
def test_load_cases_rejects_incomplete_data(tmp_path, mutator, match):
    case = _case(101, full_basis=_full_basis())
    mutator(case)
    root = _write_cases(tmp_path / "cases", [case], targeted=[101])
    with pytest.raises(replay.ReplayCaseError, match=match):
        replay.load_cases(root)


def test_load_cases_rejects_a_full_without_its_basis_block(tmp_path):
    case = _case(101, full_basis=_full_basis())
    block = interview._basis_block(_full_basis())
    request = case["original_requests"][1]
    for key in (
        "original_messages",
        "original_builder_messages",
        "original_payload_messages",
    ):
        request[key][1]["content"] = request[key][1]["content"].replace(block, "")
    request["original_user_sha256"] = _sha(request["original_messages"][1]["content"])
    root = _write_cases(tmp_path / "cases", [case], targeted=[101])
    with pytest.raises(replay.ReplayCaseError, match="quick_draft block"):
        replay.load_cases(root)


def test_load_cases_rejects_missing_manifest(tmp_path):
    with pytest.raises(replay.ReplayCaseError, match="does not exist"):
        replay.load_cases(tmp_path / "missing")


def test_load_cases_rejects_malformed_manifest(tmp_path):
    root = tmp_path / "bad"
    root.mkdir()
    (root / "manifest.json").write_text("{", encoding="utf-8")
    with pytest.raises(replay.ReplayCaseError, match="not valid JSON"):
        replay.load_cases(root)


def test_load_cases_rejects_duplicate_request_ids(tmp_path):
    root = _write_cases(
        tmp_path / "cases",
        [_case(101), _case(102)],
        targeted=[101],
    )
    _rewrite_manifest(
        root,
        lambda manifest: manifest["cases"][1].__setitem__("request_id", 101),
    )
    with pytest.raises(replay.ReplayCaseError, match="duplicate request_id"):
        replay.load_cases(root)


def test_load_cases_rejects_duplicate_filenames(tmp_path):
    root = _write_cases(
        tmp_path / "cases",
        [_case(101), _case(102)],
        targeted=[101],
    )
    _rewrite_manifest(
        root,
        lambda manifest: manifest["cases"][1].__setitem__(
            "filename", manifest["cases"][0]["filename"]
        ),
    )
    with pytest.raises(replay.ReplayCaseError, match="duplicate filename"):
        replay.load_cases(root)


@pytest.mark.parametrize("filename", ["../outside.json", "C:\\outside.json"])
def test_load_cases_rejects_escaping_case_paths(tmp_path, filename):
    root = _write_cases(tmp_path / "cases", [_case(101)], targeted=[101])
    _rewrite_manifest(
        root,
        lambda manifest: manifest["cases"][0].__setitem__("filename", filename),
    )
    with pytest.raises(replay.ReplayCaseError):
        replay.load_cases(root)


def test_load_cases_rejects_missing_case_file(tmp_path):
    root = _write_cases(tmp_path / "cases", [_case(101)], targeted=[101])
    (root / "case-101.json").unlink()
    with pytest.raises(replay.ReplayCaseError, match="missing"):
        replay.load_cases(root)


def test_load_cases_rejects_symlink_outside_the_fixture_tree(tmp_path):
    root = _write_cases(tmp_path / "cases", [_case(101)], targeted=[101])
    outside = tmp_path / "outside.json"
    outside.write_text(json.dumps(_case(101)), encoding="utf-8")
    link = root / "link.json"
    try:
        link.symlink_to(outside)
    except OSError:
        pytest.skip("symlinks are unavailable on this Windows session")
    _rewrite_manifest(
        root,
        lambda manifest: manifest["cases"][0].update({
            "filename": "link.json",
            "sha256": hashlib.sha256(outside.read_bytes()).hexdigest(),
        }),
    )
    with pytest.raises(replay.ReplayCaseError, match="outside"):
        replay.load_cases(root)


def test_manifest_targeted_flags_must_match_the_id_list(tmp_path):
    root = _write_cases(tmp_path / "cases", [_case(101)], targeted=[101])
    _rewrite_manifest(
        root,
        lambda manifest: manifest.__setitem__("targeted_request_ids", []),
    )
    with pytest.raises(replay.ReplayCaseError, match="targeted flag"):
        replay.load_cases(root)


# -- message construction -----------------------------------------------------


def test_baseline_and_candidate_messages_are_distinct(tmp_path):
    case = _case(
        101,
        clarification="Answer in one sentence.",
        knowledge=_knowledge(),
        full_basis=_full_basis("OLD QUICK"),
    )
    root = _write_cases(tmp_path / "cases", [case], targeted=[101])
    loaded = replay.load_cases(root)[0]

    baseline = replay.build_baseline_messages(loaded, tier="quick")
    candidate = replay.build_candidate_messages(loaded, tier="quick", basis=None)
    assert baseline == loaded["original_requests"][0]["original_builder_messages"]
    assert candidate != baseline
    assert "SYNTHETIC BASELINE" not in candidate[0]["content"]
    assert "SYNTHETIC CV TEXT" in candidate[0]["content"]
    assert "Synthetic knowledge content." in candidate[0]["content"]
    assert "Answer in one sentence." in candidate[1]["content"]
    assert "What is synthetic testing?" in candidate[1]["content"]

    new_basis = {
        "resolved_question": "NEW QUESTION",
        "answer": "NEW QUICK",
        "details": "",
    }
    baseline_full = replay.build_baseline_messages(
        loaded, tier="full", basis=new_basis
    )
    candidate_full = replay.build_candidate_messages(
        loaded, tier="full", basis=new_basis
    )
    assert baseline_full[1]["content"].count("<quick_draft note=") == 1
    assert baseline_full[1]["content"].count("</quick_draft>") == 1
    assert "NEW QUICK" in baseline_full[1]["content"]
    assert "OLD QUICK" not in baseline_full[1]["content"]
    assert "SYNTHETIC BASELINE FULL INSTRUCTIONS" in baseline_full[1]["content"]
    assert "SYNTHETIC BASELINE" not in candidate_full[0]["content"]
    assert "NEW QUICK" in candidate_full[1]["content"]
    assert "story" in candidate_full[0]["content"]


def test_baseline_replacement_handles_the_production_instruction_reference():
    case = _case(101, full_basis=_full_basis("OLD QUICK"))
    production_messages = interview._build_interview_messages_from_snapshot(
        _conversation(101),
        _profile(),
        [],
        interview.InterviewFocus(
            interviewer="What is synthetic testing?",
            tail="",
            related=False,
        ),
        "",
        tier="full",
        basis=_full_basis("OLD QUICK"),
        full_follows=False,
        knowledge=[],
    )
    case["original_requests"][1]["original_builder_messages"] = production_messages
    new_basis = {
        "resolved_question": "NEW QUESTION",
        "answer": "NEW QUICK",
        "details": "",
    }
    replaced = replay.build_baseline_messages(case, tier="full", basis=new_basis)
    user = replaced[1]["content"]
    assert user.count("<quick_draft note=") == 1
    assert user.count("</quick_draft>") == 1
    assert "NEW QUICK" in user
    assert "OLD QUICK" not in user
    assert "<quick_draft> answers this same question" in user


def test_build_messages_rejects_an_empty_full_basis():
    case = _case(101, full_basis=_full_basis())
    with pytest.raises(replay.ReplayCaseError, match="non-empty"):
        replay.build_baseline_messages(
            case, tier="full", basis={"answer": ""}
        )
    with pytest.raises(replay.ReplayCaseError, match="non-empty"):
        replay.build_candidate_messages(
            case, tier="full", basis={"answer": ""}
        )


def test_baseline_basis_replacement_rejects_ambiguous_delimiters(tmp_path):
    case = _case(101, full_basis=_full_basis("OLD QUICK"))
    root = _write_cases(tmp_path / "cases", [case], targeted=[101])
    loaded = replay.load_cases(root)[0]
    new_basis = {
        "resolved_question": "NEW QUESTION",
        "answer": "NEW QUICK",
        "details": "",
    }
    unchanged = replay.build_baseline_messages(
        loaded, tier="full", basis=_full_basis("OLD QUICK")
    )
    assert unchanged == loaded["original_requests"][1]["original_builder_messages"]

    duplicated = copy.deepcopy(loaded)
    user = duplicated["original_requests"][1]["original_builder_messages"][1]["content"]
    duplicated["original_requests"][1]["original_builder_messages"][1]["content"] = (
        user + "\n" + interview._basis_block(_full_basis("OLD QUICK"))
    )
    with pytest.raises(replay.ReplayCaseError, match="ambiguous"):
        replay.build_baseline_messages(duplicated, tier="full", basis=new_basis)

    missing = copy.deepcopy(loaded)
    missing["original_requests"][1]["original_builder_messages"][1]["content"] = (
        "no block here"
    )
    with pytest.raises(replay.ReplayCaseError, match="ambiguous"):
        replay.build_baseline_messages(missing, tier="full", basis=new_basis)


# -- offline dry run ----------------------------------------------------------


def test_dry_run_is_offline_and_prints_only_metadata(tmp_path, monkeypatch, capsys):
    root = _write_cases(
        tmp_path / "cases",
        [_case(101, knowledge=_knowledge()), _case(102)],
        targeted=[101],
    )

    def forbidden(*args, **kwargs):
        raise AssertionError("the dry run must not use the network or credentials")

    monkeypatch.setattr("urllib.request.urlopen", forbidden)
    monkeypatch.setattr(core, "open_url", forbidden)
    monkeypatch.setattr("credentials.load_tokens", forbidden)
    monkeypatch.setattr(custom_api, "_request_json", forbidden)
    out = tmp_path / "never"
    code = replay.main([
        "--cases-dir", str(root),
        "--out-dir", str(out),
        "--repeat", "3",
    ])
    assert code == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["mode"] == "candidate"
    assert summary["network_calls"] == 0
    assert summary["credentials_loaded"] is False
    assert summary["wrote_results"] is False
    assert summary["cases"] == 1
    assert summary["requests"] == 2
    assert summary["planned"] == 6
    assert summary["selected_request_ids"] == [101]
    assert not out.exists()
    rendered = json.dumps(summary)
    assert "SYNTHETIC CV TEXT" not in rendered
    assert "Synthetic knowledge content" not in rendered
    assert "SYNTHETIC BASELINE" not in rendered
    assert "sk-" not in rendered
    for entry in summary["case_hashes"]:
        for request in entry["requests"]:
            assert request["original_user_sha256"]
            assert request["candidate_messages_sha256"] != request["baseline_messages_sha256"]


def test_dry_run_selection_and_repeat_counts(tmp_path, capsys):
    root = _write_cases(
        tmp_path / "cases",
        [_case(101), _case(102)],
        targeted=[101],
    )

    def run(*extra: str) -> dict[str, object]:
        assert replay.main(["--cases-dir", str(root), *extra]) == 0
        return json.loads(capsys.readouterr().out)

    default = run("--repeat", "3")
    assert default["selected_request_ids"] == [101]
    assert default["planned"] == 6
    every = run("--all")
    assert every["selected_request_ids"] == [101, 102]
    assert every["planned"] == 4
    selected = run("--request-id", "102")
    assert selected["selected_request_ids"] == [102]
    session = run("--mode", "session", "--request-id", "102")
    assert session["mode"] == "session"
    assert session["session"]["history_mode"] == "new_successes"
    assert session["partial"] is True
    assert replay.main(["--cases-dir", str(root), "--request-id", "999"]) == 2
    assert replay.main([
        "--cases-dir", str(root), "--all", "--request-id", "101",
    ]) == 2


def test_dry_run_accepts_a_cancelled_full_without_a_saved_result(tmp_path, capsys):
    root = _write_cases(
        tmp_path / "cases",
        [_case(
            101,
            full_basis=_full_basis(),
            saved_results=[{
                "tier": "quick",
                "question": "Synthetic question",
                "answer": "Synthetic answer",
                "details": "",
            }],
            cancellations=[{"tier": "full", "attempt_id": "101-full"}],
        )],
        targeted=[101],
    )
    assert replay.main(["--cases-dir", str(root)]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["planned"] == 2


# -- shared builder and generator use ----------------------------------------


def test_send_uses_shared_builder_and_generator_and_keeps_raw_separate(
    tmp_path, monkeypatch, capsys
):
    root = _write_cases(
        tmp_path / "cases",
        [_case(
            101,
            full_basis=_full_basis(),
            knowledge=_knowledge(),
            clarification="Answer briefly.",
        )],
        targeted=[101],
    )
    calls, fake = _install_fake_transport(
        monkeypatch,
        lambda payload: _response(
            payload, quick_answer="NEW QUICK", story="NEW STORY"
        ),
    )
    monkeypatch.delenv("CUSTOM_API_KEY", raising=False)
    monkeypatch.setattr("credentials.load_tokens", lambda: None)

    builder_calls = []
    real_builder = interview._build_interview_messages_from_snapshot

    def builder(*args, **kwargs):
        builder_calls.append((args, kwargs))
        return real_builder(*args, **kwargs)

    monkeypatch.setattr(interview, "_build_interview_messages_from_snapshot", builder)

    generator_calls = []
    real_generator = interview._generate_prepared_interview_answer

    def generator(prepared, **kwargs):
        generator_calls.append((prepared, kwargs))
        return real_generator(prepared, **kwargs)

    monkeypatch.setattr(interview, "_generate_prepared_interview_answer", generator)

    out = tmp_path / "results"
    assert _send(root, out) == 0
    assert len(builder_calls) == 2
    assert len(generator_calls) == 2
    assert custom_api._request_json is fake, "the transport function is restored"

    rows = _read_jsonl(out / "results.jsonl")
    assert [row["tier"] for row in rows] == ["quick", "full"]
    assert all(row["status"] == "finished" for row in rows)
    assert rows[0]["result"]["answer"] == "NEW QUICK"
    assert rows[1]["result"]["answer"] == "NEW STORY"
    assert rows[1]["continuation"] == "NEW STORY"
    assert rows[1]["joined_answer"] == "NEW QUICK\n\nNEW STORY"
    assert rows[0]["raw_responses"]
    assert rows[0]["raw_responses"][0] != rows[0]["result"]
    assert rows[0]["result"]["usage"]["total_tokens"] == 15
    for row, call in zip(rows, calls):
        assert row["payload_requests"][-1]["messages"] == call["payload"]["messages"]
        assert row["messages_sha256"] == replay._json_sha256(call["payload"]["messages"])
        assert row["context_budget_source"] == "not_recorded"

    summary = _read_summary(out / "summary.json")
    assert summary["planned"] == 2
    assert summary["finished"] == 2
    assert summary["actual_http_attempts"] == 0
    assert summary["integration_level"] == "generator"
    assert summary["selector_mode"] == "frozen"

    quick_payload = calls[0]["payload"]
    assert quick_payload["model"] == "synthetic-model"
    assert quick_payload["response_format"]["type"] == "json_schema"
    assert quick_payload["thinking"] == {"type": "disabled"}
    assert calls[0]["api_key"] == ""
    assert calls[0]["base_url"] == "http://127.0.0.1:9/v1"
    full_payload = calls[1]["payload"]
    assert "story" in full_payload["response_format"]["json_schema"]["schema"]["properties"]
    assert "NEW QUICK" in full_payload["messages"][1]["content"]

    stdout = capsys.readouterr().out
    assert "NEW QUICK" not in stdout
    assert "NEW STORY" not in stdout
    assert "sk-" not in stdout


def test_send_respects_structured_and_reasoning_flags(tmp_path, monkeypatch):
    root = _write_cases(
        tmp_path / "cases",
        [_case(
            101,
            structured=False,
            reasoning="medium",
            full_basis=_full_basis(),
        )],
        targeted=[101],
    )
    calls, _fake = _install_fake_transport(
        monkeypatch, lambda payload: _response(payload)
    )
    monkeypatch.setattr("credentials.load_tokens", lambda: None)
    out = tmp_path / "results"
    assert _send(root, out) == 0
    payload = calls[0]["payload"]
    assert "response_format" not in payload
    assert "Return one JSON object matching this schema exactly:" in payload["messages"][0]["content"]
    assert payload["thinking"] == {"type": "enabled"}
    assert payload["model"] == "synthetic-model"


# -- generation failures and the request budget ------------------------------


def test_send_quick_failure_keeps_dependent_full_unrun(tmp_path, monkeypatch):
    root = _write_cases(
        tmp_path / "cases",
        [_case(101, full_basis=_full_basis())],
        targeted=[101],
    )

    def responder(payload):
        if "QUICK" in payload["messages"][0]["content"]:
            raise custom_api.CustomApiConnectionError(
                "synthetic failure sk-secret-123456"
            )
        return _response(payload)

    calls, _fake = _install_fake_transport(monkeypatch, responder)
    monkeypatch.setattr("credentials.load_tokens", lambda: None)
    out = tmp_path / "results"
    assert _send(root, out, "--mode", "baseline") == 1
    rows = _read_jsonl(out / "results.jsonl")
    assert rows[0]["status"] == "failed"
    assert "sk-secret-123456" not in rows[0]["error"]
    assert rows[1]["status"] == "unrun"
    assert rows[1]["error"] == "quick_failed"
    assert len(calls) == 1
    summary = _read_summary(out / "summary.json")
    assert summary["failed"] == 1
    assert summary["unrun"] == 1
    assert summary["finished"] == 0


def test_send_retains_a_timeout_and_elapsed_time(tmp_path, monkeypatch):
    root = _write_cases(
        tmp_path / "cases",
        [_case(101, full_basis=_full_basis())],
        targeted=[101],
    )

    def responder(payload):
        raise TimeoutError("synthetic timeout")

    _install_fake_transport(monkeypatch, responder)
    monkeypatch.setattr("credentials.load_tokens", lambda: None)
    out = tmp_path / "results"
    assert _send(root, out) == 1
    rows = _read_jsonl(out / "results.jsonl")
    assert rows[0]["status"] == "failed"
    assert "TimeoutError" in rows[0]["error"]
    assert rows[0]["elapsed_s"] >= 0
    assert rows[0]["raw_responses"] == []
    assert rows[0]["result"] is None
    assert rows[1]["status"] == "unrun"


def test_http_budget_counts_transport_retries_and_aborts_before_send(
    tmp_path, monkeypatch
):
    root = _write_cases(
        tmp_path / "cases",
        [_case(101, full_basis=_full_basis())],
        targeted=[101],
    )
    opened = []

    def fake_open(request, timeout, **kwargs):
        opened.append((request, timeout, kwargs))
        raise urllib.error.URLError("synthetic connection failure")

    monkeypatch.setattr(core, "open_url", fake_open)
    monkeypatch.setattr(core, "_interruptible_sleep", lambda *args: None)
    monkeypatch.setattr("credentials.load_tokens", lambda: None)
    out = tmp_path / "results"
    assert _send(root, out, "--max-requests", "2") == 1
    assert len(opened) == 2
    rows = _read_jsonl(out / "results.jsonl")
    assert rows[0]["status"] == "failed"
    assert rows[0]["error_type"] == "ReplayBudgetExceeded"
    assert rows[0]["http_attempts"] == 2
    assert rows[1]["status"] == "unrun"
    summary = _read_summary(out / "summary.json")
    assert summary["actual_http_attempts"] == 2
    assert summary["budget_exhausted"] is True
    assert summary["finished"] == 0
    assert core.open_url is fake_open


def test_http_budget_records_failed_transport_attempts(tmp_path, monkeypatch):
    root = _write_cases(
        tmp_path / "cases",
        [_case(101, full_basis=_full_basis())],
        targeted=[101],
    )
    opened = []

    def fake_open(request, timeout, **kwargs):
        opened.append(request)
        raise urllib.error.URLError("synthetic connection failure")

    monkeypatch.setattr(core, "open_url", fake_open)
    monkeypatch.setattr(core, "_interruptible_sleep", lambda *args: None)
    monkeypatch.setattr("credentials.load_tokens", lambda: None)
    out = tmp_path / "results"
    assert _send(root, out, "--max-requests", "3") == 1
    assert len(opened) == 3
    rows = _read_jsonl(out / "results.jsonl")
    assert rows[0]["status"] == "failed"
    assert rows[0]["error_type"] == "CustomApiConnectionError"
    assert rows[0]["http_attempts"] == 3
    assert rows[1]["status"] == "unrun"
    assert rows[1]["error"] == "budget"
    summary = _read_summary(out / "summary.json")
    assert summary["actual_http_attempts"] == 3
    assert summary["budget_exhausted"] is True


class _FakeBody:
    def __init__(self, body: bytes):
        self._lines = [body]
        self._index = 0
        self.headers: dict[str, str] = {}

    def __iter__(self):
        return self

    def __next__(self):
        if self._index >= len(self._lines):
            raise StopIteration
        line = self._lines[self._index]
        self._index += 1
        return line

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def _body_for(request) -> bytes:
    payload = json.loads(request.data.decode("utf-8"))
    schema = (
        payload.get("response_format", {})
        .get("json_schema", {})
        .get("schema", {})
    )
    if "story" in schema.get("properties", {}):
        value = {"resolved_question": "Synthetic question", "story": "Synthetic story"}
    else:
        value = {
            "resolved_question": "Synthetic question",
            "answer": "Synthetic answer",
            "details": "",
        }
    return json.dumps({
        "choices": [{
            "message": {"content": json.dumps(value)},
            "finish_reason": "stop",
        }],
        "model": payload.get("model", ""),
    }).encode("utf-8")


def test_http_budget_counts_adaptive_retry_before_send(tmp_path, monkeypatch):
    root = _write_cases(
        tmp_path / "cases",
        [_case(101, full_basis=_full_basis())],
        targeted=[101],
    )
    opened = []

    def fake_open(request, timeout, **kwargs):
        opened.append(request)
        if len(opened) == 1:
            body = json.dumps({
                "choices": [{
                    "message": {"content": "not json"},
                    "finish_reason": "stop",
                }],
                "model": "synthetic-model",
            }).encode("utf-8")
        else:
            body = _body_for(request)
        return _FakeBody(body)

    monkeypatch.setattr(core, "open_url", fake_open)
    monkeypatch.setattr(core, "_interruptible_sleep", lambda *args: None)
    monkeypatch.setattr("credentials.load_tokens", lambda: None)
    out = tmp_path / "results"
    assert _send(root, out, "--max-requests", "3") == 0
    assert len(opened) == 3
    rows = _read_jsonl(out / "results.jsonl")
    assert all(row["status"] == "finished" for row in rows)
    assert rows[0]["http_attempts"] == 2
    summary = _read_summary(out / "summary.json")
    assert summary["actual_http_attempts"] == 3
    assert summary["budget_exhausted"] is False


def test_http_budget_blocks_the_adaptive_retry_itself(tmp_path, monkeypatch):
    root = _write_cases(
        tmp_path / "cases",
        [_case(101, full_basis=_full_basis())],
        targeted=[101],
    )
    opened = []

    def fake_open(request, timeout, **kwargs):
        opened.append(request)
        body = json.dumps({
            "choices": [{
                "message": {"content": "not json"},
                "finish_reason": "stop",
            }],
            "model": "synthetic-model",
        }).encode("utf-8")
        return _FakeBody(body)

    monkeypatch.setattr(core, "open_url", fake_open)
    monkeypatch.setattr(core, "_interruptible_sleep", lambda *args: None)
    monkeypatch.setattr("credentials.load_tokens", lambda: None)
    out = tmp_path / "results"
    assert _send(root, out, "--max-requests", "1") == 1
    assert len(opened) == 1
    rows = _read_jsonl(out / "results.jsonl")
    assert rows[0]["status"] == "failed"
    assert rows[0]["error_type"] == "ReplayBudgetExceeded"
    assert rows[1]["status"] == "unrun"
    summary = _read_summary(out / "summary.json")
    assert summary["actual_http_attempts"] == 1
    assert summary["budget_exhausted"] is True


# -- credentials and destination safety --------------------------------------


def test_missing_provider_key_fails_without_network(tmp_path, monkeypatch):
    root = _write_cases(
        tmp_path / "cases",
        [_case(101, provider="openrouter", full_basis=_full_basis())],
        targeted=[101],
    )
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setattr("credentials.load_tokens", lambda: None)

    def forbidden(*args, **kwargs):
        raise AssertionError("no network without a key")

    monkeypatch.setattr(core, "open_url", forbidden)
    out = tmp_path / "results"
    assert _send(root, out) == 1
    rows = _read_jsonl(out / "results.jsonl")
    assert rows[0]["status"] == "failed"
    assert "OpenRouter" in rows[0]["error"]
    assert rows[0]["http_attempts"] == 0
    assert rows[1]["status"] == "unrun"
    summary = _read_summary(out / "summary.json")
    assert summary["actual_http_attempts"] == 0


def test_custom_missing_base_url_fails_honestly(tmp_path, monkeypatch):
    root = _write_cases(
        tmp_path / "cases",
        [_case(101, base_url="", full_basis=_full_basis())],
        targeted=[101],
    )
    calls, _fake = _install_fake_transport(
        monkeypatch, lambda payload: _response(payload)
    )
    monkeypatch.setattr("credentials.load_tokens", lambda: None)
    out = tmp_path / "results"
    assert _send(root, out) == 1
    rows = _read_jsonl(out / "results.jsonl")
    assert rows[0]["status"] == "failed"
    assert "Custom API" in rows[0]["error"]
    assert calls == []
    assert rows[0]["http_attempts"] == 0


def test_api_key_is_loaded_from_the_environment_but_never_logged(
    tmp_path, monkeypatch, capsys
):
    root = _write_cases(
        tmp_path / "cases",
        [_case(101, full_basis=_full_basis())],
        targeted=[101],
    )
    calls, _fake = _install_fake_transport(
        monkeypatch, lambda payload: _response(payload)
    )
    monkeypatch.setenv("CUSTOM_API_KEY", "sk-synthetic-secret-123456")
    monkeypatch.setattr("credentials.load_tokens", lambda: None)
    out = tmp_path / "results"
    assert _send(root, out) == 0
    assert calls[0]["api_key"] == "sk-synthetic-secret-123456"
    stdout = capsys.readouterr().out
    assert "sk-synthetic-secret-123456" not in stdout
    assert "sk-synthetic-secret-123456" not in (
        out / "results.jsonl"
    ).read_text(encoding="utf-8")
    assert "sk-synthetic-secret-123456" not in (
        out / "summary.json"
    ).read_text(encoding="utf-8")


def test_custom_empty_key_is_allowed(tmp_path, monkeypatch):
    root = _write_cases(
        tmp_path / "cases",
        [_case(101, full_basis=_full_basis())],
        targeted=[101],
    )
    calls, _fake = _install_fake_transport(
        monkeypatch, lambda payload: _response(payload)
    )
    monkeypatch.delenv("CUSTOM_API_KEY", raising=False)
    monkeypatch.setattr("credentials.load_tokens", lambda: None)
    out = tmp_path / "results"
    assert _send(root, out) == 0
    assert calls[0]["api_key"] == ""


def test_result_destination_inside_the_fixture_tree_is_refused(
    tmp_path, monkeypatch
):
    root = _write_cases(tmp_path / "cases", [_case(101)], targeted=[101])
    calls, _fake = _install_fake_transport(
        monkeypatch, lambda payload: _response(payload)
    )
    monkeypatch.setattr("credentials.load_tokens", lambda: None)
    assert _send(root, root / "results") == 2
    assert not (root / "results").exists()
    assert _send(root, root) == 2
    assert calls == []


def test_existing_results_are_never_overwritten(tmp_path, monkeypatch):
    root = _write_cases(tmp_path / "cases", [_case(101)], targeted=[101])
    out = tmp_path / "results"
    out.mkdir()
    (out / "results.jsonl").write_text("old results\n", encoding="utf-8")
    monkeypatch.setattr("credentials.load_tokens", lambda: None)
    assert _send(root, out) == 2
    assert (out / "results.jsonl").read_text(encoding="utf-8") == "old results\n"


# -- session history and repeats ---------------------------------------------


def test_session_mode_carries_new_successes_and_labels_partial(
    tmp_path, monkeypatch
):
    old101 = _old_history(101)
    old102 = _old_history(102)
    root = _write_cases(
        tmp_path / "cases",
        [
            _case(101),
            _case(102, history=[old101], full_basis=_full_basis()),
            _case(103, history=[old101, old102], full_basis=_full_basis()),
        ],
        targeted=[102, 103],
    )

    def responder(payload):
        user = payload["messages"][1]["content"]
        case_id = "102" if "CASE102" in user else "103" if "CASE103" in user else "101"
        continuing = "<quick_draft" in user
        if continuing:
            value = {"resolved_question": "q", "story": f"NEW{case_id}F"}
        else:
            value = {"resolved_question": "q", "answer": f"NEW{case_id}Q", "details": ""}
        return {
            "choices": [{
                "message": {"content": json.dumps(value)},
                "finish_reason": "stop",
            }],
            "model": payload.get("model", ""),
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
        }

    calls, _fake = _install_fake_transport(monkeypatch, responder)
    monkeypatch.setattr("credentials.load_tokens", lambda: None)
    prepared_inputs = []
    real_generator = interview._generate_prepared_interview_answer

    def generator(prepared, **kwargs):
        prepared_inputs.append(prepared)
        return real_generator(prepared, **kwargs)

    monkeypatch.setattr(interview, "_generate_prepared_interview_answer", generator)

    out = tmp_path / "results"
    assert _send(
        root,
        out,
        "--mode", "session",
        "--request-id", "102",
        "--request-id", "103",
    ) == 0
    rows = _read_jsonl(out / "results.jsonl")
    assert [row["tier"] for row in rows] == ["quick", "full", "quick", "full"]
    assert all(row["status"] == "finished" for row in rows)
    assert len(calls) == 4

    summary = _read_summary(out / "summary.json")
    assert summary["mode"] == "session"
    assert summary["integration_level"] == "generator"
    assert summary["selector_mode"] == "frozen"
    assert summary["conversation_mode"] == "frozen_original"
    assert summary["session"]["history_mode"] == "new_successes"
    assert summary["session"]["partial"] is True
    assert summary["partial"] is True

    def user_for(marker: str, tier: str) -> str:
        for prepared in prepared_inputs:
            user = prepared.messages[1]["content"]
            system = prepared.messages[0]["content"]
            if marker in user and f"{tier.upper()} tier" in system:
                return user
        raise AssertionError(f"no prepared {tier} messages for {marker}")

    # Earlier suggestions are not sent to the model, whichever run made them.
    first_quick = user_for("CASE102", "quick")
    assert "OLD101" not in first_quick
    assert "OLD102" not in first_quick
    later_quick = user_for("CASE103", "quick")
    assert "OLD101" not in later_quick
    assert "NEW102Q" not in later_quick
    assert "NEW102F" not in later_quick
    assert "OLD102" not in later_quick
    assert "<previous_suggestions>" not in later_quick
    first_full = user_for("CASE102", "full")
    assert "NEW102Q" in first_full
    assert first_full.count("NEW102Q") == 1
    assert "OLD QUICK" not in first_full


def test_repeat_runs_independent_quick_full_pairs(tmp_path, monkeypatch):
    root = _write_cases(
        tmp_path / "cases",
        [_case(101, full_basis=_full_basis())],
        targeted=[101],
    )
    calls, _fake = _install_fake_transport(
        monkeypatch, lambda payload: _response(payload)
    )
    monkeypatch.setattr("credentials.load_tokens", lambda: None)
    out = tmp_path / "results"
    assert _send(root, out, "--repeat", "2") == 0
    rows = _read_jsonl(out / "results.jsonl")
    assert len(rows) == 4
    assert [row["repeat_index"] for row in rows] == [1, 1, 2, 2]
    assert len(calls) == 4
    summary = _read_summary(out / "summary.json")
    assert summary["planned"] == 4
    assert summary["finished"] == 4

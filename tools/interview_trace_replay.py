"""Replay frozen Interview trace cases through the shared production path.

Usage:
    python tools/interview_trace_replay.py --cases-dir DIR
    python tools/interview_trace_replay.py --cases-dir DIR --mode candidate \\
        --repeat 3 --max-requests 180 --send
    python tools/interview_trace_replay.py --cases-dir DIR --mode session \\
        --request-id 4 --request-id 8 --send

The default is an offline dry run: it verifies the manifest and case hashes,
validates every frozen message and knowledge hash, exercises the shared
message builder and prints counts, IDs and hashes only. It never loads
credentials, opens a provider connection or writes results.

The case format represents an initial builder snapshot. It intentionally
rejects a separately frozen budget-drop/adaptive-attempt payload whose
builder cannot be reconstructed, rather than silently rebasing it. Retries
performed during a new replay still use the shared production path.
Recorded context bounds are honored when present; absent historical bounds
are explicitly labelled not_recorded, never guessed from today's model list.

``--send`` is explicit and required for any model call. It uses the shared
production generator and the provider/model/reasoning/structured choices
captured in each request. Keys come from ``.env`` and the existing provider
environment variables; there is no ``--api-key`` option and no key is logged.
Every HTTP open is counted at ``core.open_url``, including transport and
adaptive retries, and ``--max-requests`` aborts before the next send.

Result files are private: raw model responses and postprocessed results are
recorded separately in a JSONL file plus a summary, under a unique
``build/interview-trace-replay-*`` directory by default. A destination inside
the fixture tree is refused.
"""
from __future__ import annotations

import argparse
import contextlib
import copy
import hashlib
import json
import os
import re
import sys
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from types import ModuleType
from typing import Any, Iterator

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from analysis import core, interview  # noqa: E402
from analysis.interview import InterviewFocus  # noqa: E402

PROVIDERS = ("openrouter", "groq", "cerebras", "custom")
_KEY_ENV = {
    "openrouter": "OPENROUTER_API_KEY",
    "groq": "GROQ_API_KEY",
    "cerebras": "CEREBRAS_API_KEY",
    "custom": "CUSTOM_API_KEY",
}
_MISSING = object()


class ReplayCaseError(RuntimeError):
    """The frozen case package is incomplete, inconsistent or unsafe."""


class ReplayBudgetExceeded(RuntimeError):
    """The replay request cap was reached before another HTTP open."""


class RequestBudget:
    """Count every provider HTTP open, including transport retries."""

    def __init__(self, limit: int, real_open: Any):
        if limit <= 0:
            raise ValueError("request budget must be positive")
        self.limit = int(limit)
        self.real_open = real_open
        self.attempts = 0

    @contextlib.contextmanager
    def open_url(self, *args: Any, **kwargs: Any) -> Iterator[Any]:
        if self.attempts >= self.limit:
            raise ReplayBudgetExceeded(
                f"request budget of {self.limit} is exhausted"
            )
        self.attempts += 1
        with self.real_open(*args, **kwargs) as response:
            yield response


@dataclass(frozen=True)
class Manifest:
    cases: list[dict[str, Any]]
    targeted_request_ids: list[Any]
    has_frozen_index: bool
    case_files: dict[str, dict[str, Any]]


@dataclass(frozen=True)
class PlannedItem:
    repeat_index: int
    case: dict[str, Any]
    tier: str


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _sha256_text(value: str) -> str:
    return hashlib.sha256(str(value or "").encode("utf-8")).hexdigest()


def _json_sha256(value: Any) -> str:
    encoded = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _id_key(value: Any) -> str:
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise ReplayCaseError("request_id must be an integer or a string")
    text = str(value).strip()
    if not text:
        raise ReplayCaseError("request_id must not be empty")
    return text


def _require(condition: Any, message: str) -> None:
    if not condition:
        raise ReplayCaseError(message)


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ReplayCaseError(
            f"cannot read {path.name}: {exc.strerror or exc}"
        ) from exc
    except json.JSONDecodeError as exc:
        raise ReplayCaseError(f"{path.name} is not valid JSON") from exc


def _sha256_hex(value: Any, label: str) -> str:
    _require(isinstance(value, str), f"{label} must be a SHA-256 string")
    text = value.strip().lower()
    _require(
        len(text) == 64 and all(char in "0123456789abcdef" for char in text),
        f"{label} must be a 64-character SHA-256 hex string",
    )
    return text


def _relative_parts(value: Any, label: str) -> tuple[str, ...]:
    _require(isinstance(value, str) and value.strip(), f"{label} must be a path")
    path = Path(value)
    _require(
        not path.is_absolute() and not path.drive and not path.root,
        f"{label} must be a relative path",
    )
    parts = tuple(part for part in path.parts if part not in ("", "."))
    _require(".." not in parts, f"{label} must not escape its root")
    _require(bool(parts), f"{label} must not be empty")
    return parts


def _case_path(cases_dir: Path, filename: Any, label: str) -> Path:
    parts = _relative_parts(filename, label)
    root = cases_dir.resolve()
    path = (root.joinpath(*parts)).resolve()
    _require(
        path == root or path.is_relative_to(root),
        f"{label} resolves outside the fixture tree",
    )
    return path


def _message_list(value: Any, label: str) -> list[dict[str, str]]:
    _require(isinstance(value, list), f"{label} must be a list of messages")
    _require(len(value) == 2, f"{label} must contain exactly system and user messages")
    roles = [
        message.get("role") if isinstance(message, dict) else None
        for message in value
    ]
    _require(roles == ["system", "user"], f"{label} must be a system then user message")
    _require(
        all(isinstance(message.get("content"), str) for message in value),
        f"{label} message content must be text",
    )
    return value


def _validate_message_relation(
    builder: list[dict[str, str]],
    payload: list[dict[str, str]],
    structured: bool,
    label: str,
) -> None:
    _require(
        builder[1]["content"] == payload[1]["content"],
        f"{label}: builder and payload user messages differ",
    )
    if structured:
        _require(
            builder[0]["content"] == payload[0]["content"],
            f"{label}: structured builder and payload system messages differ; "
            "this format supports initial snapshots, not frozen budget-drop/adaptive attempts",
        )
    else:
        _require(
            payload[0]["content"].startswith(builder[0]["content"]),
            f"{label}: payload system must extend the builder system; "
            "this format supports initial snapshots, not frozen budget-drop/adaptive attempts",
        )


def _validate_hashes(
    request: dict[str, Any],
    messages: list[dict[str, str]],
    label: str,
) -> None:
    system_sha = request.get("original_system_sha")
    _require(isinstance(system_sha, str), f"{label}: original_system_sha is missing")
    prefix = system_sha.strip().lower()
    _require(
        8 <= len(prefix) <= 64
        and all(char in "0123456789abcdef" for char in prefix),
        f"{label}: original_system_sha must be a SHA-256 prefix",
    )
    _require(
        _sha256_text(messages[0]["content"]).startswith(prefix),
        f"{label}: original system hash does not match",
    )
    user_sha = _sha256_hex(request.get("original_user_sha256"), f"{label}: original_user_sha256")
    _require(
        _sha256_text(messages[1]["content"]) == user_sha,
        f"{label}: original user hash does not match",
    )


def _validate_knowledge(value: Any, label: str) -> None:
    _require(isinstance(value, list), f"{label}: frozen_knowledge must be a list")
    seen: set[str] = set()
    for index, item in enumerate(value):
        item_label = f"{label}: frozen_knowledge[{index}]"
        _require(isinstance(item, dict), f"{item_label} must be an object")
        path = item.get("path")
        _relative_parts(path, f"{item_label}.path")
        _require(isinstance(item.get("title"), str), f"{item_label}.title must be text")
        _require(
            isinstance(item.get("content"), str),
            f"{item_label}.content must be text",
        )
        digest = _sha256_hex(item.get("sha256"), f"{item_label}.sha256")
        _require(
            _sha256_text(item["content"]) == digest,
            f"{item_label}: content hash does not match",
        )
        _require(path not in seen, f"{item_label}: duplicate knowledge path")
        seen.add(path)


def _validate_basis(value: Any, tier: str, label: str) -> None:
    if tier == "quick":
        _require(value is None, f"{label}: quick request must not carry a basis")
        return
    if value is None:
        return
    _require(isinstance(value, dict), f"{label}: original_basis must be an object or null")
    for key in ("resolved_question", "answer", "details"):
        _require(
            isinstance(value.get(key, ""), str),
            f"{label}: original_basis.{key} must be text",
        )
    _require(
        str(value.get("answer") or "").strip(),
        f"{label}: a continuing full basis needs a non-empty answer",
    )


def _validate_request(
    request: Any,
    history_count: int,
    label: str,
) -> None:
    _require(isinstance(request, dict), f"{label} must be an object")
    tier = request.get("tier")
    _require(tier in {"quick", "full"}, f"{label}: tier must be quick or full")
    attempt_id = request.get("attempt_id")
    _require(
        isinstance(attempt_id, (str, int)) and not isinstance(attempt_id, bool),
        f"{label}: attempt_id is missing",
    )
    provider = request.get("provider")
    _require(
        isinstance(provider, str) and provider in PROVIDERS,
        f"{label}: unknown provider",
    )
    model = request.get("model")
    _require(isinstance(model, str) and bool(model.strip()), f"{label}: model must be nonempty text")
    reasoning = request.get("reasoning", "")
    if reasoning is None:
        reasoning = ""
    _require(
        isinstance(reasoning, str)
        and (not reasoning or reasoning in interview.REASONING_LEVELS),
        f"{label}: unknown reasoning level",
    )
    structured = request.get("structured", request.get("structured_output", _MISSING))
    _require(isinstance(structured, bool), f"{label}: structured must be a boolean")
    stage = request.get("trace_stage")
    _require(
        stage in ("payload", "request", "before_payload"),
        f"{label}: trace_stage must identify payload or before_payload messages",
    )
    recorded = _message_list(request.get("original_messages"), f"{label}: original_messages")
    builder = _message_list(
        request.get("original_builder_messages"),
        f"{label}: original_builder_messages",
    )
    payload = _message_list(
        request.get("original_payload_messages"),
        f"{label}: original_payload_messages",
    )
    _validate_message_relation(builder, payload, structured, label)
    if stage == "before_payload":
        _require(
            recorded == builder,
            f"{label}: before_payload original_messages must be the builder messages",
        )
    else:
        _require(
            recorded == payload,
            f"{label}: recorded original_messages must be the payload messages",
        )
    _validate_hashes(request, recorded, label)
    _require(
        isinstance(request.get("frozen_conversation"), str),
        f"{label}: frozen_conversation must be text",
    )
    history = request.get("frozen_history")
    _require(
        isinstance(history, list)
        and all(isinstance(entry, dict) for entry in history),
        f"{label}: frozen_history must be a list of objects",
    )
    _require(
        len(history) == history_count,
        f"{label}: frozen_history does not match admission.history_count",
    )
    _validate_knowledge(request.get("frozen_knowledge"), label)
    for field in ("context_length", "max_prompt_chars"):
        bound = request.get(field)
        _require(
            bound is None or (isinstance(bound, int) and not isinstance(bound, bool) and bound > 0),
            f"{label}: {field} must be a positive integer when recorded",
        )
    _require("original_basis" in request, f"{label}: original_basis is missing")
    _validate_basis(request.get("original_basis"), tier, label)
    if tier == "full":
        basis_present = request.get("original_basis") is not None
        user = builder[1]["content"]
        has_any = "<quick_draft" in user
        has_block = bool(re.search(r"<quick_draft\b[^>]*note=", user))
        _require(
            basis_present == has_block and (basis_present or not has_any),
            f"{label}: original_basis and the quick_draft block disagree",
        )
    base_url = request.get("base_url", request.get("original_base_url"))
    if base_url is not None:
        _require(isinstance(base_url, str), f"{label}: base_url must be text")


def _validate_saved_results(value: Any, label: str) -> None:
    _require(
        isinstance(value, (list, dict)),
        f"{label}: saved_results must be a list or an object",
    )
    if isinstance(value, list):
        _require(
            all(isinstance(entry, dict) for entry in value),
            f"{label}: saved_results entries must be objects",
        )


def _validate_cancellations(value: Any, label: str) -> None:
    _require(
        isinstance(value, (list, dict)),
        f"{label}: original_cancellations must be a list or an object",
    )


def _validate_case(
    case: Any,
    expected_id: str,
    label: str,
) -> dict[str, Any]:
    _require(isinstance(case, dict), f"{label} must be an object")
    _require(case.get("schema_version") == 2, f"{label}: schema_version must be 2")
    _require(
        _id_key(case.get("request_id")) == expected_id,
        f"{label}: request_id does not match the manifest",
    )
    admission = case.get("admission")
    _require(isinstance(admission, dict), f"{label}: admission is missing")
    focus = admission.get("focus")
    _require(isinstance(focus, dict), f"{label}: admission.focus is missing")
    for key in ("interviewer", "tail", "hint"):
        _require(
            isinstance(focus.get(key), str),
            f"{label}: admission.focus.{key} must be text",
        )
    _require(
        isinstance(focus.get("related"), bool),
        f"{label}: admission.focus.related must be a boolean",
    )
    clarification = admission.get("clarification")
    _require(
        clarification is None or isinstance(clarification, str),
        f"{label}: admission.clarification must be text or null",
    )
    _require(
        len(str(clarification or "").strip()) <= interview.MAX_QUESTION_CHARS,
        f"{label}: clarification exceeds the production input bound",
    )
    for source, source_label in ((case, "case"), (admission, "admission")):
        base_url = source.get("base_url", source.get("original_base_url"))
        if base_url is not None:
            _require(
                isinstance(base_url, str),
                f"{label}: {source_label}.base_url must be text",
            )
    history_count = admission.get("history_count")
    _require(
        isinstance(history_count, int)
        and not isinstance(history_count, bool)
        and history_count >= 0,
        f"{label}: admission.history_count must be a non-negative integer",
    )
    expected_focus = InterviewFocus(
        interviewer=focus["interviewer"],
        tail=focus["tail"],
        related=focus["related"],
    )
    _require(
        bool(str(clarification or "").strip() or expected_focus.hint),
        f"{label}: a question or interviewer focus is required",
    )
    _require(
        focus["hint"] == expected_focus.hint,
        f"{label}: admission.focus.hint does not match the frozen focus",
    )
    profile = case.get("frozen_profile")
    _require(isinstance(profile, dict), f"{label}: frozen_profile is missing")
    try:
        interview.normalize_profile(profile)
    except interview.InterviewContextError as exc:
        raise ReplayCaseError(f"{label}: frozen_profile is invalid") from exc
    _require("saved_results" in case, f"{label}: saved_results is missing")
    _validate_saved_results(case.get("saved_results"), label)
    _require(
        "original_cancellations" in case,
        f"{label}: original_cancellations is missing",
    )
    _validate_cancellations(case.get("original_cancellations"), label)
    requests = case.get("original_requests")
    _require(
        isinstance(requests, list) and len(requests) == 2,
        f"{label}: original_requests must contain exactly quick and full",
    )
    tiers = [
        request.get("tier") if isinstance(request, dict) else None
        for request in requests
    ]
    _require(
        sorted(tier for tier in tiers if isinstance(tier, str)) == ["full", "quick"],
        f"{label}: original_requests must contain exactly one quick and one full",
    )
    attempt_ids: set[str] = set()
    for request in requests:
        tier = request.get("tier")
        request_label = f"{label}: {tier} request"
        _validate_request(request, history_count, request_label)
        attempt_key = str(request.get("attempt_id"))
        _require(
            attempt_key not in attempt_ids,
            f"{request_label}: duplicate attempt_id",
        )
        attempt_ids.add(attempt_key)
    return case


def load_manifest(cases_dir: Path | str) -> Manifest:
    """Read and fully verify one frozen case package."""
    root = Path(cases_dir).expanduser().resolve()
    _require(root.is_dir(), "cases directory does not exist")
    manifest_path = root / "manifest.json"
    _require(manifest_path.is_file(), "manifest.json is missing")
    resolved_manifest = manifest_path.resolve()
    _require(
        resolved_manifest.is_relative_to(root),
        "manifest.json resolves outside the fixture tree",
    )
    payload = _read_json(manifest_path)
    _require(isinstance(payload, dict), "manifest.json must contain an object")
    if "frozen_index" in payload:
        index = payload["frozen_index"]
        _require(isinstance(index, dict), "frozen_index must be an object")
        content = index.get("content")
        _require(isinstance(content, str), "frozen_index content must be text")
        digest = _sha256_hex(index.get("sha256"), "frozen_index.sha256")
        _require(_sha256_text(content) == digest, "frozen_index content hash does not match")
    entries = payload.get("cases")
    _require(
        isinstance(entries, list) and bool(entries),
        "manifest.json needs a non-empty cases list",
    )
    targeted = payload.get("targeted_request_ids")
    _require(
        isinstance(targeted, list),
        "manifest.json needs targeted_request_ids",
    )
    targeted_keys = [_id_key(value) for value in targeted]
    _require(
        len(targeted_keys) == len(set(targeted_keys)),
        "manifest.json has duplicate targeted_request_ids",
    )
    case_files: dict[str, dict[str, Any]] = {}
    cases: list[dict[str, Any]] = []
    filenames: set[str] = set()
    resolved_paths: set[Path] = set()
    for index, entry in enumerate(entries):
        label = f"manifest case {index}"
        _require(isinstance(entry, dict), f"{label} must be an object")
        request_key = _id_key(entry.get("request_id"))
        _require(request_key not in case_files, f"{label}: duplicate request_id")
        filename = entry.get("filename")
        _require(
            isinstance(filename, str) and filename.strip(),
            f"{label}: filename is missing",
        )
        _require(filename not in filenames, f"{label}: duplicate filename")
        path = _case_path(root, filename, f"{label}.filename")
        _require(path not in resolved_paths, f"{label}: duplicate case path")
        _require(path.is_file(), f"{label}: case file is missing")
        expected_sha = _sha256_hex(entry.get("sha256"), f"{label}.sha256")
        try:
            actual_sha = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError as exc:
            raise ReplayCaseError(
                f"{label}: cannot read case file: {exc.strerror or exc}"
            ) from exc
        _require(
            actual_sha == expected_sha,
            f"{label}: case file sha256 does not match the manifest",
        )
        targeted_flag = entry.get("targeted")
        _require(
            isinstance(targeted_flag, bool),
            f"{label}: targeted must be a boolean",
        )
        case = _read_json(path)
        _validate_case(case, request_key, label)
        filenames.add(filename)
        resolved_paths.add(path)
        case_files[request_key] = {
            "filename": filename,
            "sha256": expected_sha,
            "targeted": targeted_flag,
        }
        cases.append(case)
    known = set(case_files)
    for key in targeted_keys:
        _require(key in known, f"targeted request_id {key} has no case")
    for key, info in case_files.items():
        _require(
            info["targeted"] == (key in set(targeted_keys)),
            f"case {key}: targeted flag does not match targeted_request_ids",
        )
    return Manifest(
        cases=cases,
        targeted_request_ids=targeted,
        has_frozen_index="frozen_index" in payload,
        case_files=case_files,
    )


def load_cases(cases_dir: Path | str) -> list[dict[str, Any]]:
    """Load verified cases in manifest order."""
    return load_manifest(cases_dir).cases


def _request_for(case: dict[str, Any], tier: str) -> dict[str, Any]:
    for request in case["original_requests"]:
        if request.get("tier") == tier:
            return request
    raise ReplayCaseError(
        f"case {case.get('request_id')}: missing {tier} request"
    )


def _case_focus(case: dict[str, Any]) -> InterviewFocus:
    focus = case["admission"]["focus"]
    return InterviewFocus(
        interviewer=focus["interviewer"],
        tail=focus["tail"],
        related=focus["related"],
    )


def _clarification(case: dict[str, Any]) -> str:
    value = case["admission"].get("clarification")
    return "" if value is None else str(value)


def _base_url_for(case: dict[str, Any], request: dict[str, Any]) -> str:
    for source in (request, case, case.get("admission") or {}):
        if not isinstance(source, dict):
            continue
        for key in ("base_url", "original_base_url"):
            value = source.get(key)
            if isinstance(value, str) and value.strip():
                return value
    return ""


def _has_full_request(case: dict[str, Any]) -> bool:
    return any(
        isinstance(request, dict) and request.get("tier") == "full"
        for request in case["original_requests"]
    )


def _basis_dict(value: Any) -> dict[str, str] | None:
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ReplayCaseError("a quick basis must be an object or null")
    return {
        "resolved_question": str(value.get("resolved_question") or ""),
        "answer": str(value.get("answer") or ""),
        "details": str(value.get("details") or ""),
    }


def build_candidate_messages(
    case: dict[str, Any],
    *,
    tier: str,
    basis: dict[str, Any] | None,
    history: list[dict[str, Any]] | None = None,
) -> list[dict[str, str]]:
    """Build the current shared-builder messages for one frozen request."""
    _require(tier in {"quick", "full"}, "tier must be quick or full")
    if tier == "full" and basis is not None:
        basis = _basis_dict(basis)
        _require(
            bool(basis and basis["answer"]),
            "a full basis needs a non-empty answer",
        )
    request = _request_for(case, tier)
    if history is None:
        history = request["frozen_history"]
    return interview._build_interview_messages_from_snapshot(
        request["frozen_conversation"],
        case["frozen_profile"],
        history,
        _case_focus(case),
        _clarification(case),
        tier=tier,
        basis=basis if tier == "full" else None,
        full_follows=tier == "quick" and _has_full_request(case),
        knowledge=request["frozen_knowledge"],
    )


def _replace_quick_draft(
    messages: list[dict[str, str]],
    basis: dict[str, Any],
    request_id: Any,
) -> list[dict[str, str]]:
    block = interview._basis_block(basis)
    end_token = "</quick_draft>"
    hits: list[tuple[int, list[re.Match[str]], list[re.Match[str]]]] = []
    for index, message in enumerate(messages):
        content = message["content"]
        # The production user message also contains a second, bare
        # ``<quick_draft>`` instruction reference. Only the noted opening tag
        # is the actual answer block.
        opens = [
            match
            for match in re.finditer(r"<quick_draft\b[^>]*>", content)
            if "note=" in match.group(0)
        ]
        ends = list(re.finditer(re.escape(end_token), content))
        if opens or ends:
            hits.append((index, opens, ends))
    _require(
        len(hits) == 1,
        f"case {request_id}: ambiguous quick_draft block in the baseline full request",
    )
    index, opens, ends = hits[0]
    _require(
        len(opens) == 1 and len(ends) == 1,
        f"case {request_id}: ambiguous quick_draft delimiters in the baseline full request",
    )
    _require(
        messages[index]["role"] == "user",
        f"case {request_id}: quick_draft block must be in the user message",
    )
    start = opens[0].start()
    end = ends[0].start()
    _require(
        end > start,
        f"case {request_id}: malformed quick_draft block in the baseline full request",
    )
    content = messages[index]["content"]
    messages[index]["content"] = content[:start] + block + content[end + len(end_token) :]
    return messages


def build_baseline_messages(
    case: dict[str, Any],
    *,
    tier: str,
    basis: dict[str, Any] | None = None,
) -> list[dict[str, str]]:
    """The recorded pre-schema messages, with a changed full basis replaced."""
    _require(tier in {"quick", "full"}, "tier must be quick or full")
    request = _request_for(case, tier)
    messages = copy.deepcopy(request["original_builder_messages"])
    if tier != "full":
        return messages
    original = _basis_dict(request.get("original_basis"))
    new_basis = _basis_dict(basis)
    if original is None or new_basis is None or new_basis == original:
        return messages
    _require(
        bool(new_basis["answer"]),
        "a full basis needs a non-empty answer",
    )
    return _replace_quick_draft(messages, new_basis, case.get("request_id"))


def _transport_module(provider: str) -> ModuleType:
    if provider == "openrouter":
        from analysis import openrouter

        return openrouter
    if provider == "groq":
        from analysis import groq

        return groq
    if provider == "cerebras":
        from analysis import cerebras

        return cerebras
    if provider == "custom":
        from analysis import custom_api

        return custom_api
    raise ReplayCaseError(f"unknown provider: {provider}")


@contextlib.contextmanager
def _capture_transport(
    provider: str,
    sink: list[dict[str, Any]],
) -> Iterator[None]:
    """Record raw transport responses and restore the selected function."""
    module = _transport_module(provider)
    original = getattr(module, "_request_json", None)
    if not callable(original):
        raise ReplayCaseError(f"{provider} transport has no _request_json")

    def recorder(payload: dict[str, Any], api_key: str, **kwargs: Any) -> dict[str, Any]:
        response = original(payload, api_key, **kwargs)
        try:
            sink.append(copy.deepcopy(response))
        except Exception:  # noqa: BLE001 - recording must not break a request
            sink.append(response)
        return response

    setattr(module, "_request_json", recorder)
    try:
        yield
    finally:
        setattr(module, "_request_json", original)


def _api_key(provider: str) -> str:
    return os.environ.get(_KEY_ENV.get(provider, ""), "")


def _base_row(item: PlannedItem, mode: str) -> dict[str, Any]:
    request = _request_for(item.case, item.tier)
    return {
        "mode": mode,
        "repeat_index": item.repeat_index,
        "request_id": item.case["request_id"],
        "tier": item.tier,
        "attempt_id": request["attempt_id"],
        "provider": request["provider"],
        "model": request["model"],
        "reasoning": str(request.get("reasoning") or ""),
        "structured": bool(request.get("structured", request.get("structured_output", True))),
        "trace_stage": request["trace_stage"],
    }


def _unrun_row(item: PlannedItem, mode: str, reason: str) -> dict[str, Any]:
    row = _base_row(item, mode)
    row.update({
        "status": "unrun",
        "elapsed_s": 0.0,
        "http_attempts": 0,
        "raw_responses": [],
        "result": None,
        "error": reason,
        "error_type": "unrun",
        "basis_source": "none",
        "messages_sha256": None,
    })
    return row


def _run_one(
    item: PlannedItem,
    mode: str,
    budget: RequestBudget,
    *,
    history: list[dict[str, Any]] | None,
    basis: dict[str, Any] | None,
) -> dict[str, Any]:
    case = item.case
    request = _request_for(case, item.tier)
    provider = request["provider"]
    model = request["model"]
    reasoning = str(request.get("reasoning") or "")
    structured = bool(request.get("structured", request.get("structured_output", True)))
    base_url = _base_url_for(case, request) if provider == "custom" else ""
    row = _base_row(item, mode)
    row.update({
        "status": "failed",
        "elapsed_s": 0.0,
        "http_attempts": 0,
        "raw_responses": [],
        "result": None,
        "error": "",
        "error_type": "",
        "basis_source": (
            "new_quick"
            if item.tier == "full" and basis is not None
            else "none"
        ),
        "messages_sha256": None,
    })
    started = time.monotonic()
    before = budget.attempts
    raw: list[dict[str, Any]] = []
    requests: list[dict[str, Any]] = []

    def record_event(event: dict[str, Any]) -> None:
        if event.get("type") == "request":
            requests.append(copy.deepcopy(event))

    messages: list[dict[str, str]] | None = None
    try:
        if mode == "baseline":
            messages = build_baseline_messages(
                case, tier=item.tier, basis=basis if item.tier == "full" else None
            )
        else:
            messages = build_candidate_messages(
                case,
                tier=item.tier,
                basis=basis if item.tier == "full" else None,
                history=history,
            )
        prepared = interview._PreparedInterviewInput(
            messages=[dict(message) for message in messages],
            profile=interview.normalize_profile(case["frozen_profile"]),
            focus=_case_focus(case),
            question=_clarification(case),
            tier=item.tier,
            basis=(
                basis
                if item.tier == "full"
                and interview._continues_quick(item.tier, basis)
                else None
            ),
            full_follows=item.tier == "quick" and _has_full_request(case),
            knowledge=request["frozen_knowledge"],
        )
        with _capture_transport(provider, raw):
            result = interview._generate_prepared_interview_answer(
                prepared,
                provider=provider,
                model=model,
                api_key=_api_key(provider),
                base_url=base_url,
                provider_options=None,
                max_prompt_chars=request.get("max_prompt_chars") or interview.DEFAULT_MAX_PROMPT_CHARS,
                context_length=request.get("context_length"),
                on_delta=None,
                cancel=threading.Event(),
                structured_output=structured,
                fallback_provider="",
                fallback_model="",
                fallback_api_key="",
                fallback_base_url="",
                fallback_provider_options=None,
                fallback_structured_output=True,
                fallback_context_length=None,
                on_event=record_event,
                reasoning=reasoning,
            )
    except ReplayCaseError:
        raise
    except ReplayBudgetExceeded as exc:
        row.update({
            "status": "failed",
            "error": interview._failure_summary(exc),
            "error_type": type(exc).__name__,
            "budget_exhausted": True,
        })
    except Exception as exc:  # noqa: BLE001 - recorded honestly per request
        row.update({
            "status": "failed",
            "error": interview._failure_summary(exc),
            "error_type": type(exc).__name__,
        })
    else:
        row.update({
            "status": "finished",
            "result": result,
            "error": "",
            "error_type": "",
        })
        if item.tier == "full" and basis is not None:
            row["continuation"] = str(result.get("answer") or "").strip()
            row["joined_answer"] = _joined_full_answer(basis, result)
    row["elapsed_s"] = round(time.monotonic() - started, 3)
    row["http_attempts"] = budget.attempts - before
    row["raw_responses"] = raw
    row["payload_requests"] = requests
    row["context_budget_source"] = "recorded" if request.get("context_length") else "not_recorded"
    row["payload_messages_sha256"] = _json_sha256(requests[-1]["messages"]) if requests else None
    row["messages_sha256"] = row["payload_messages_sha256"]
    if messages is not None:
        row["builder_messages_sha256"] = _json_sha256(messages)
    return row


def _basis_from_result(result: dict[str, Any] | None) -> dict[str, str] | None:
    basis = _basis_dict(result)
    if basis is None or not basis["answer"].strip():
        return None
    return basis


def _joined_full_answer(
    basis: dict[str, Any] | None,
    result: dict[str, Any] | None,
) -> str:
    lead = str((basis or {}).get("answer") or "").strip()
    answer = str((result or {}).get("answer") or "").strip()
    return f"{lead}\n\n{answer}".strip() if lead else answer


def _initial_session_history(selected: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not selected:
        return []
    request = _request_for(selected[0], "quick")
    return copy.deepcopy(request["frozen_history"])


def _history_entry(
    case: dict[str, Any],
    request: dict[str, Any],
    result: dict[str, Any],
    basis: dict[str, Any] | None,
) -> dict[str, Any]:
    answer = str(result.get("answer") or "").strip()
    details = str(result.get("details") or "").strip()
    lead = (
        str((basis or {}).get("answer") or "").strip()
        if request.get("tier") == "full"
        else ""
    )
    joined = _joined_full_answer(
        basis if request.get("tier") == "full" else None, result
    )
    entry: dict[str, Any] = {
        "id": f"replay#{case.get('request_id')}#{request.get('tier')}",
        "created_at": time.time(),
        "question": _clarification(case),
        "answer": joined,
        "details": details,
        "tier": request.get("tier"),
        "request_id": case.get("request_id"),
        "attempt_id": request.get("attempt_id"),
        "provider": result.get("provider") or request.get("provider"),
        "model": result.get("model") or request.get("model"),
    }
    resolved = str(result.get("resolved_question") or "").strip()
    if resolved:
        entry["resolved_question"] = resolved
    if lead:
        entry["continuation"] = answer
    if isinstance(result.get("usage"), dict):
        entry["usage"] = result["usage"]
    entry["kb_files"] = (
        []
        if result.get("knowledge_dropped")
        else [item["path"] for item in request["frozen_knowledge"]]
    )
    return entry


def _planned_items(
    selected: list[dict[str, Any]],
    repeat: int,
) -> list[PlannedItem]:
    return [
        PlannedItem(repeat_index=repeat_index, case=case, tier=tier)
        for repeat_index in range(1, repeat + 1)
        for case in selected
        for tier in ("quick", "full")
    ]


def _select_cases(
    manifest: Manifest,
    request_ids: list[str] | None,
    select_all: bool,
) -> list[dict[str, Any]]:
    if select_all and request_ids:
        raise ReplayCaseError("--all and --request-id cannot be combined")
    by_id = {
        _id_key(case.get("request_id")): case for case in manifest.cases
    }
    if select_all:
        return list(manifest.cases)
    if request_ids:
        wanted = {str(value).strip() for value in request_ids}
        for key in wanted:
            _require(key in by_id, f"unknown request_id: {key}")
        return [case for case in manifest.cases if _id_key(case.get("request_id")) in wanted]
    targeted = {_id_key(value) for value in manifest.targeted_request_ids}
    if targeted:
        return [case for case in manifest.cases if _id_key(case.get("request_id")) in targeted]
    return list(manifest.cases)


def _dry_run_summary(
    manifest: Manifest,
    selected: list[dict[str, Any]],
    repeat: int,
    mode: str,
) -> dict[str, Any]:
    case_hashes: list[dict[str, Any]] = []
    for case in selected:
        case_id = _id_key(case.get("request_id"))
        info = manifest.case_files[case_id]
        requests = []
        for tier in ("quick", "full"):
            request = _request_for(case, tier)
            basis = _basis_dict(request.get("original_basis"))
            candidate = build_candidate_messages(case, tier=tier, basis=basis)
            baseline = build_baseline_messages(case, tier=tier, basis=basis)
            requests.append({
                "tier": tier,
                "attempt_id": request["attempt_id"],
                "provider": request["provider"],
                "model": request["model"],
                "reasoning": str(request.get("reasoning") or ""),
                "structured": bool(request.get("structured", request.get("structured_output", True))),
                "trace_stage": request["trace_stage"],
                "original_system_sha": request["original_system_sha"],
                "original_user_sha256": request["original_user_sha256"],
                "original_messages_sha256": _json_sha256(request["original_messages"]),
                "builder_messages_sha256": _json_sha256(request["original_builder_messages"]),
                "payload_messages_sha256": _json_sha256(request["original_payload_messages"]),
                "candidate_messages_sha256": None if mode == "session" else _json_sha256(candidate),
                "candidate_reference_messages_sha256": _json_sha256(candidate),
                "candidate_hash_scope": "frozen_reference" if mode == "session" else "builder",
                "baseline_messages_sha256": _json_sha256(baseline),
                "conversation_sha256": _sha256_text(request["frozen_conversation"]),
                "history_sha256": _json_sha256(request["frozen_history"]),
                "knowledge": [
                    {
                        "path_sha256": _sha256_text(item["path"]),
                        "content_sha256": item["sha256"],
                    }
                    for item in request["frozen_knowledge"]
                ],
            })
        case_hashes.append({
            "request_id": case["request_id"],
            "sha256": info["sha256"],
            "targeted": info["targeted"],
            "requests": requests,
        })
    selected_ids = {_id_key(case.get("request_id")) for case in selected}
    all_ids = {_id_key(case.get("request_id")) for case in manifest.cases}
    summary = {
        "mode": mode,
        "dry_run": True,
        "integration_level": "generator",
        "selector_mode": "frozen",
        "cases": len(selected),
        "requests": len(selected) * 2,
        "planned": len(selected) * 2 * repeat,
        "repeat": repeat,
        "targeted_request_ids": list(manifest.targeted_request_ids),
        "selected_request_ids": [case["request_id"] for case in selected],
        "has_frozen_index": manifest.has_frozen_index,
        "partial": selected_ids != all_ids,
        "network_calls": 0,
        "credentials_loaded": False,
        "wrote_results": False,
        "case_hashes": case_hashes,
    }
    if mode == "session":
        summary["conversation_mode"] = "frozen_original"
        summary["suggestion_history"] = "replayed_successes"
        summary["session"] = {
            "initial_history_entries": len(_initial_session_history(selected)),
            "history_mode": "new_successes",
            "partial": selected_ids != all_ids,
        }
    return summary


def _resolve_out_dir(value: Path | None, cases_dir: Path) -> Path:
    if value is None:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        base = ROOT / "build"
        candidate = base / f"interview-trace-replay-{stamp}"
        counter = 2
        while candidate.exists():
            candidate = base / f"interview-trace-replay-{stamp}-{counter}"
            counter += 1
        return candidate
    out = Path(value).expanduser().resolve()
    root = cases_dir.resolve()
    _require(
        out != root and not out.is_relative_to(root),
        "results destination must not be inside the fixture tree",
    )
    _require(
        not out.exists() or out.is_dir(),
        "results destination is not a directory",
    )
    return out


def _write_summary(path: Path, summary: dict[str, Any]) -> None:
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    temporary.replace(path)


def _run_send(
    args: argparse.Namespace,
    manifest: Manifest,
    selected: list[dict[str, Any]],
    out_dir: Path,
) -> int:
    results_path = out_dir / "results.jsonl"
    summary_path = out_dir / "summary.json"
    _require(
        not results_path.exists() and not summary_path.exists(),
        "results destination already contains replay output",
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    from credentials import load_tokens

    load_tokens()
    budget = RequestBudget(args.max_requests, core.open_url)
    core.open_url = budget.open_url
    started_at = _utc_now()
    started = time.monotonic()
    items = _planned_items(selected, args.repeat)
    session_histories: dict[int, list[dict[str, Any]]] = {}
    if args.mode == "session":
        initial = _initial_session_history(selected)
        session_histories = {
            repeat_index: copy.deepcopy(initial)
            for repeat_index in range(1, args.repeat + 1)
        }
    quick_results: dict[tuple[int, str], dict[str, str] | None] = {}
    pre_quick_histories: dict[tuple[int, str], list[dict[str, Any]]] = {}
    budget_exhausted = False
    rows: list[dict[str, Any]] = []
    try:
        with results_path.open("w", encoding="utf-8", newline="\n") as handle:
            for item in items:
                case_id = _id_key(item.case.get("request_id"))
                history = session_histories.get(item.repeat_index)
                if (
                    args.mode == "session"
                    and item.tier == "quick"
                    and history is not None
                ):
                    pre_quick_histories[(item.repeat_index, case_id)] = list(history)
                elif args.mode == "session" and item.tier == "full":
                    history = pre_quick_histories.get(
                        (item.repeat_index, case_id), history
                    )
                basis: dict[str, Any] | None = None
                if not budget_exhausted and budget.attempts >= budget.limit:
                    budget_exhausted = True
                if budget_exhausted:
                    row = _unrun_row(item, args.mode, "budget")
                elif item.tier == "full":
                    original_basis = _basis_dict(
                        _request_for(item.case, "full").get("original_basis")
                    )
                    if original_basis is not None:
                        basis = quick_results.get((item.repeat_index, case_id))
                        if basis is None:
                            row = _unrun_row(item, args.mode, "quick_failed")
                        else:
                            row = _run_one(
                                item, args.mode, budget, history=history, basis=basis
                            )
                    else:
                        row = _run_one(
                            item, args.mode, budget, history=history, basis=None
                        )
                else:
                    row = _run_one(
                        item, args.mode, budget, history=history, basis=None
                    )
                rows.append(row)
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")
                handle.flush()
                if row["status"] == "finished":
                    if item.tier == "quick":
                        quick_results[(item.repeat_index, case_id)] = _basis_from_result(
                            row["result"]
                        )
                    if args.mode == "session":
                        session_histories[item.repeat_index] = [
                            *session_histories[item.repeat_index],
                            _history_entry(
                                item.case,
                                _request_for(item.case, item.tier),
                                row["result"],
                                basis if item.tier == "full" else None,
                            ),
                        ]
                elif row.get("budget_exhausted"):
                    budget_exhausted = True
    finally:
        core.open_url = budget.real_open
    finished_at = _utc_now()
    elapsed = round(time.monotonic() - started, 3)
    finished = sum(1 for row in rows if row["status"] == "finished")
    failed = sum(1 for row in rows if row["status"] == "failed")
    unrun = sum(1 for row in rows if row["status"] == "unrun")
    errors: dict[str, int] = {}
    for row in rows:
        if row["status"] == "failed":
            errors[row["error_type"]] = errors.get(row["error_type"], 0) + 1
    selected_ids = {_id_key(case.get("request_id")) for case in selected}
    all_ids = {_id_key(case.get("request_id")) for case in manifest.cases}
    summary = {
        "mode": args.mode,
        "dry_run": False,
        "integration_level": "generator",
        "selector_mode": "frozen",
        "conversation_mode": "frozen_original",
        "suggestion_history": "replayed_successes" if args.mode == "session" else "frozen",
        "cases": len(selected),
        "repeat": args.repeat,
        "planned": len(items),
        "finished": finished,
        "failed": failed,
        "unrun": unrun,
        "actual_http_attempts": budget.attempts,
        "max_requests": args.max_requests,
        "budget_exhausted": budget_exhausted,
        "selected_request_ids": [case["request_id"] for case in selected],
        "targeted_request_ids": list(manifest.targeted_request_ids),
        "partial": selected_ids != all_ids,
        "started_at": started_at,
        "finished_at": finished_at,
        "elapsed_s": elapsed,
        "results_file": results_path.name,
        "errors": errors,
    }
    if args.mode == "session":
        summary["session"] = {
            "initial_history_entries": len(_initial_session_history(selected)),
            "history_mode": "new_successes",
            "partial": selected_ids != all_ids,
        }
    _write_summary(summary_path, summary)
    print(json.dumps({
        "mode": args.mode,
        "dry_run": False,
        "out_dir": str(out_dir),
        "planned": len(items),
        "finished": finished,
        "failed": failed,
        "unrun": unrun,
        "actual_http_attempts": budget.attempts,
        "budget_exhausted": budget_exhausted,
        "results": str(results_path),
    }, ensure_ascii=False))
    return 0 if finished == len(items) and not budget_exhausted else 1


def _positive_int(value: str) -> int:
    try:
        number = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a positive integer") from exc
    if number <= 0:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return number


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cases-dir", required=True, type=Path)
    parser.add_argument(
        "--request-id",
        action="append",
        default=None,
        help="replay only this request_id; repeatable (default: targeted cases)",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="replay every manifest case instead of targeted_request_ids",
    )
    parser.add_argument(
        "--mode",
        choices=("baseline", "candidate", "session"),
        default="candidate",
        help="baseline recorded builder messages, current builder, or sequential history",
    )
    parser.add_argument("--repeat", type=_positive_int, default=1)
    parser.add_argument("--max-requests", type=_positive_int, default=180)
    parser.add_argument("--out-dir", type=Path, default=None)
    parser.add_argument(
        "--send",
        action="store_true",
        help="explicitly allow provider calls and private result files",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    try:
        cases_dir = Path(args.cases_dir).expanduser().resolve()
        manifest = load_manifest(cases_dir)
        selected = _select_cases(manifest, args.request_id, args.all)
        _require(bool(selected), "no cases selected")
        if not args.send:
            summary = _dry_run_summary(manifest, selected, args.repeat, args.mode)
            print(json.dumps(summary, ensure_ascii=False, indent=2))
            return 0
        out_dir = _resolve_out_dir(args.out_dir, cases_dir)
        return _run_send(args, manifest, selected, out_dir)
    except ReplayCaseError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

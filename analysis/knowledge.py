"""Local Interview knowledge files, validation, cache and provider selection.

The module has no GUI dependency. Callers must run filesystem and selector
requests in a worker, outside ``_interview_lock``.
Content is never clipped: only complete, normalized UTF-8 files are available
to the selector. Reports carry counts/statuses for the UI to localize.
"""
from __future__ import annotations

import hashlib
import json
import ntpath
import os
import posixpath
import re
import threading
import time
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, TextIO
from urllib.parse import unquote, urlsplit

from analysis import core
from analysis.interview import (
    InterviewFocus,
    _failure_summary,
    _fallback_allowed,
    _focus_block,
    _resolve_interview_transport,
    history_question,
)

KB_INDEX_NAME = "index.md"
MAX_INDEX_CHARS = 32_000
MAX_ENTRIES = 200
MAX_FILE_CHARS = 15_000
MAX_FILES_PER_ANSWER = 3
ALLOWED_SUFFIXES = (".md", ".txt")

_BULLET = re.compile(r"^\s*(?:[-*+]|\d+\.)\s+(.*)$")
_LINK_START = re.compile(r"\[([^\]\n]+)\]\(")
_LEGACY = re.compile(r"^(.+)\s+\(([^()]+\.(?:md|txt))\)\s*$", re.IGNORECASE)
_Thread = threading.Thread
_SELECTOR_CANCEL_POLL_S = 0.02
_SELECTOR_SYSTEM = (
    "Select knowledge files that help the candidate answer the current interviewer question. "
    "Return up to 3 entry numbers in descending order of usefulness. "
    "When the question is about the candidate's own work (projects, role, a case or bug they "
    "handled, tools they used, numbers, or experience missing from the CV), include the "
    "best-fitting file about the candidate's own experience together with any topic file. "
    "Return an empty list when no files are needed, including greetings, organizational "
    "questions and 'Do you have any questions for us?'. Do not select files just in case. "
    'Respond only with JSON, for example {"files": [3, 1]} or {"files": []}.'
)


@dataclass(frozen=True)
class RawEntry:
    path: str
    title: str
    notes: str = ""
    legacy: bool = False
    line: int = 0


@dataclass(frozen=True)
class KnowledgeEntry:
    id: int | None
    path: str
    title: str
    notes: str
    status: str
    chars: int = 0
    mtime: str = ""
    legacy: bool = False


@dataclass(frozen=True)
class KnowledgeIndex:
    dir: str
    status: str
    sha256: str
    chars: int
    entries: list[KnowledgeEntry]
    selector_text: str
    omitted_entries: int = 0


@dataclass(frozen=True)
class Selection:
    selected: list[int]
    rejected: list[dict]
    status: str


@dataclass(frozen=True)
class SelectionResult:
    status: str
    raw: str = ""
    selected: list[int] = field(default_factory=list)
    rejected: list[dict] = field(default_factory=list)
    provider: str = ""
    model: str = ""
    fallback_used: bool = False
    latency_s: float = 0.0
    usage: dict[str, Any] = field(default_factory=dict)
    messages: list[dict[str, str]] = field(default_factory=list)
    error: str = ""


@dataclass(frozen=True)
class FileContent:
    path: str
    content: str
    chars: int
    sha256: str
    mtime: str


@dataclass(frozen=True)
class DropReason:
    path: str
    reason: str
    chars: int = 0
    mtime: str = ""


@dataclass(frozen=True)
class _Text:
    content: str | None
    chars: int
    sha256: str
    mtime: str


@dataclass(frozen=True)
class _CachedText:
    stamp: tuple[int, int]
    value: _Text | DropReason


def _normalize(text: str) -> str:
    return text.removeprefix("\ufeff").replace("\r\n", "\n")


def count_chars(text: str) -> int:
    """Count Python characters, including whitespace, excluding a UTF-8 BOM."""
    return len(_normalize(text))


def _link(body: str) -> tuple[str, str, str] | None:
    """Extract the first inline link, allowing balanced parentheses in paths."""
    for match in _LINK_START.finditer(body):
        start = match.end()
        depth = 1
        for end in range(start, len(body)):
            if body[end] == "(":
                depth += 1
            elif body[end] == ")":
                depth -= 1
                if depth == 0:
                    tail = body[end + 1:].strip()
                    notes = tail[1:].strip() if tail.startswith(":") else ""
                    return match.group(1).strip(), body[start:end].strip(), notes
    return None


def parse_index(text: str) -> list[RawEntry]:
    """Parse entries without filesystem access; line numbers retain context."""
    return _parse_normalized_index(_normalize(text))


def _parse_normalized_index(text: str) -> list[RawEntry]:
    entries: list[RawEntry] = []
    for line_no, line in enumerate(text.split("\n")):
        bullet = _BULLET.match(line)
        body = bullet.group(1) if bullet else line.strip()
        link = _link(body) if bullet else None
        if link is not None:
            title, path, notes = link
            entries.append(RawEntry(path, title, notes, line=line_no))
        else:
            legacy = _LEGACY.match(body)
            if legacy:
                entries.append(RawEntry(
                    legacy.group(2).strip(), legacy.group(1).strip(),
                    legacy=True, line=line_no,
                ))
    return entries


def _inside(root: str, path: str) -> bool:
    try:
        return os.path.normcase(os.path.commonpath([root, path])) == os.path.normcase(root)
    except ValueError:  # Different drives, including Windows UNC paths.
        return False


def _materials_root(index_dir: str) -> str:
    """Freeze the nearest Obsidian vault, otherwise the selected directory."""
    root = current = os.path.realpath(index_dir)
    while True:
        if os.path.isdir(os.path.join(current, ".obsidian")):
            return current
        parent = os.path.dirname(current)
        if parent == current:
            return root
        current = parent


def _mtime(stamp: os.stat_result) -> str:
    return datetime.fromtimestamp(stamp.st_mtime, timezone.utc).isoformat().replace("+00:00", "Z")


def _read_normalized(stream: TextIO, limit: int) -> tuple[str | None, int, str]:
    """Count/hash the whole text without retaining oversized files in memory."""
    parts: list[str] = []
    chars = 0
    digest = hashlib.sha256()
    first = True
    pending_cr = ""
    while chunk := stream.read(8_192):
        if first:
            chunk = chunk.removeprefix("\ufeff")
            first = False
        chunk = pending_cr + chunk
        pending_cr = "\r" if chunk.endswith("\r") else ""
        if pending_cr:
            chunk = chunk[:-1]
        chunk = chunk.replace("\r\n", "\n")
        chars += len(chunk)
        digest.update(chunk.encode("utf-8"))
        if chars <= limit:
            parts.append(chunk)
        else:
            parts.clear()
    if pending_cr:
        chars += 1
        digest.update(b"\r")
        parts.append(pending_cr)
    return "".join(parts) if chars <= limit else None, chars, digest.hexdigest()


class KnowledgeStore:
    """A recording session's cache, revalidated by real path, mtime_ns and size.

    Every use stats the file, including cache hits. Missing/unreadable files
    never reuse old contents. Cached decoded text is immutable; each index
    load rebuilds entry availability so file edits need no index edit.
    """

    def __init__(self, dir: str | os.PathLike[str]):
        path = os.fspath(dir)
        self.dir = os.path.abspath(path) if path else ""
        self._materials_root = _materials_root(self.dir) if self.dir else ""
        self._cache: dict[str, _CachedText] = {}
        self._cache_lock = threading.Lock()

    def _resolve(self, path: str, *, encoded: bool = False) -> tuple[str, str, str]:
        """Return relative path, real absolute path and an optional drop reason."""
        # A literal fragment is a link anchor; escaped '#' remains a filename.
        relative = unquote(path.split("#", 1)[0]) if encoded else path
        relative = relative.replace("\\", "/")
        if "\x00" in relative:
            return relative, "", "unsupported"
        if not relative:
            return relative, "", "unsupported"
        try:
            scheme = urlsplit(relative).scheme
        except ValueError:
            return relative, "", "outside"
        if scheme or ntpath.splitdrive(relative)[0] or relative.startswith("/"):
            return relative, "", "outside"
        relative = posixpath.normpath(relative)
        root = os.path.realpath(self.dir)
        absolute = os.path.realpath(os.path.join(root, relative.replace("/", os.sep)))
        if not _inside(self._materials_root, absolute):
            return relative, "", "outside"
        if (
            posixpath.splitext(relative)[1].lower() not in ALLOWED_SUFFIXES
            or os.path.normcase(absolute) == os.path.normcase(os.path.realpath(os.path.join(root, KB_INDEX_NAME)))
        ):
            return relative, "", "unsupported"
        return relative, absolute, ""

    def _read_text(self, absolute: str, *, limit: int = MAX_FILE_CHARS) -> _Text | DropReason:
        key = os.path.normcase(absolute)
        try:
            stamp = os.stat(absolute)
        except OSError as exc:
            with self._cache_lock:
                self._cache.pop(key, None)
            reason = "missing" if isinstance(exc, (FileNotFoundError, NotADirectoryError)) else "unreadable"
            return DropReason(absolute, reason)
        signature = (stamp.st_mtime_ns, stamp.st_size)
        with self._cache_lock:
            cached = self._cache.get(key)
        if cached is not None and cached.stamp == signature:
            if (
                isinstance(cached.value, DropReason)
                or cached.value.content is not None
                or cached.value.chars > limit
            ):
                return cached.value
        try:
            with open(absolute, "r", encoding="utf-8", newline="") as stream:
                # The file can be replaced between stat and open. Metadata
                # must describe the actual opened version, not its predecessor.
                stamp = os.fstat(stream.fileno())
                signature = (stamp.st_mtime_ns, stamp.st_size)
                content, chars, sha256 = _read_normalized(stream, limit)
                after = os.fstat(stream.fileno())
                if signature != (after.st_mtime_ns, after.st_size):
                    with self._cache_lock:
                        self._cache.pop(key, None)
                    return DropReason(absolute, "unreadable", mtime=_mtime(after))
            result: _Text | DropReason = _Text(content, chars, sha256, _mtime(stamp))
        except UnicodeDecodeError:
            result = DropReason(absolute, "not_utf8", mtime=_mtime(stamp))
        except OSError as exc:
            reason = "missing" if isinstance(exc, (FileNotFoundError, NotADirectoryError)) else "unreadable"
            # A transient access failure must be retryable even if mtime/size stay unchanged.
            with self._cache_lock:
                self._cache.pop(key, None)
            return DropReason(absolute, reason, mtime=_mtime(stamp))
        with self._cache_lock:
            self._cache[key] = _CachedText(signature, result)
        return result

    def read(self, entry: KnowledgeEntry) -> FileContent | DropReason:
        """Read a selected file again safely; cached availability is not trusted."""
        relative, absolute, reason = self._resolve(entry.path)
        if reason:
            return DropReason(relative, reason)
        result = self._read_text(absolute)
        if isinstance(result, DropReason):
            return DropReason(relative, result.reason, result.chars, result.mtime)
        if result.chars > MAX_FILE_CHARS:
            return DropReason(relative, "too_large", result.chars, result.mtime)
        assert result.content is not None
        if not result.content.strip():
            return DropReason(relative, "empty", result.chars, result.mtime)
        return FileContent(relative, result.content, result.chars, result.sha256, result.mtime)

    def load_index(self) -> KnowledgeIndex:
        """Validate the index and all listed files; keep bad entries for reports."""
        def unavailable(status: str, text: _Text | None = None) -> KnowledgeIndex:
            return KnowledgeIndex(
                self.dir, status, text.sha256 if text else "", text.chars if text else 0, [], "",
            )

        if not self.dir:
            return unavailable("disabled")
        if not os.path.isdir(self.dir):
            return unavailable("missing_dir")
        root = os.path.realpath(self.dir)
        index_path = os.path.realpath(os.path.join(root, KB_INDEX_NAME))
        if not _inside(root, index_path) or not _inside(self._materials_root, index_path):
            return unavailable("missing_index")
        text = self._read_text(index_path, limit=MAX_INDEX_CHARS)
        if isinstance(text, DropReason):
            return unavailable("index_not_utf8" if text.reason == "not_utf8" else "missing_index")
        if text.chars > MAX_INDEX_CHARS:
            return unavailable("index_too_large", text)

        assert text.content is not None
        raw = _parse_normalized_index(text.content)
        entries: list[KnowledgeEntry] = []
        replacements: dict[int, str] = {entry.line: "" for entry in raw}
        seen: set[str] = set()
        next_id = 1
        for item in raw[:MAX_ENTRIES]:
            relative, absolute, status = self._resolve(item.path, encoded=True)
            identity = os.path.normcase(absolute)
            if not status and identity in seen:
                status = "duplicate"
            chars = 0
            mtime = ""
            if not status:
                seen.add(identity)
                file = self.read(KnowledgeEntry(None, relative, item.title, item.notes, "ok"))
                chars, mtime = file.chars, file.mtime
                status = file.reason if isinstance(file, DropReason) else "ok"
            entry_id = next_id if status == "ok" else None
            if entry_id is not None:
                label = f"[{entry_id}] {item.title}"
                replacements[item.line] = label + (f": {item.notes}" if item.notes else "")
                next_id += 1
            entries.append(KnowledgeEntry(
                entry_id, relative, item.title, item.notes, status, chars, mtime, item.legacy,
            ))
        lines = []
        for number, line in enumerate(text.content.split("\n")):
            if number not in replacements:
                lines.append(line)
            elif replacements[number]:
                lines.append(replacements[number])
        return KnowledgeIndex(
            self.dir, "ok" if next_id > 1 else "no_entries", text.sha256, text.chars,
            entries, "\n".join(lines), max(0, len(raw) - MAX_ENTRIES),
        )


def report(index: KnowledgeIndex) -> dict:
    """Return JSON-safe trace/UI data, with legacy syntax as an advisory only."""
    entries = [asdict(entry) for entry in index.entries]
    problems = []
    counts: Counter[str] = Counter()
    ok = 0
    for entry in entries:
        if entry["status"] == "ok":
            ok += 1
            if entry["legacy"]:
                problems.append({**entry, "status": "legacy_format"})
                counts["legacy_format"] += 1
        else:
            problems.append(dict(entry))
            counts[entry["status"]] += 1
    if index.omitted_entries:
        counts["over_limit"] = index.omitted_entries
        problems.append({"path": KB_INDEX_NAME, "title": "", "status": "over_limit", "count": index.omitted_entries})
    if index.status not in {"ok", "disabled", "no_entries"} or (index.status == "no_entries" and not problems):
        counts[index.status] += 1
        problems.append({"path": KB_INDEX_NAME, "title": "", "status": index.status, "chars": index.chars})
    return {
        "dir": index.dir,
        "status": index.status,
        "index_exists": index.status not in {"disabled", "missing_dir", "missing_index"},
        "index_sha256": index.sha256,
        "index_chars": index.chars,
        "entries": entries,
        "summary": {"ok": ok, "problems": sum(v for k, v in counts.items() if k != "legacy_format"), **counts},
        "problems": problems,
    }


def _selection_id(value: Any, entries: list[KnowledgeEntry]) -> int | None:
    available = {entry.id for entry in entries if entry.status == "ok" and entry.id is not None}
    if isinstance(value, int) and not isinstance(value, bool):
        return value if value in available else None
    if not isinstance(value, str):
        return None
    value = value.strip()
    if re.fullmatch(r"(?:[0-9]+|\[[0-9]+\])", value):
        try:
            number = int(value.strip("[]"))
        except ValueError:
            return None
        return number if number in available else None
    path = posixpath.normpath(value.replace("\\", "/"))
    matches = [entry.id for entry in entries if entry.id in available and entry.path == path]
    if len(matches) == 1:
        return matches[0]
    matches = [
        entry.id for entry in entries
        if entry.id in available and posixpath.basename(entry.path) == path
    ]
    return matches[0] if len(matches) == 1 else None


def build_selector_messages(
    index: KnowledgeIndex, *, clarification: str, focus: InterviewFocus, recent: list[dict],
) -> list[dict[str, str]]:
    """Send only the index, current target and two prior questions/file IDs."""
    previous = []
    for entry in [item for item in recent if isinstance(item, dict)][-2:]:
        files = []
        for value in entry.get("kb_files") or []:
            number = _selection_id(value, index.entries)
            if number is not None and number not in files:
                files.append(number)
        previous.append({"resolved_question": history_question(entry), "files": files})
    question = clarification.strip() or _focus_block(focus)
    return [
        {"role": "system", "content": _SELECTOR_SYSTEM},
        {"role": "user", "content": (
            f"<index>\n{index.selector_text}\n</index>\n"
            f"<question>\n{question}\n</question>\n"
            f"<recent>\n{json.dumps(previous, ensure_ascii=False)}\n</recent>"
        )},
    ]


def parse_selection(raw: str, index: KnowledgeIndex) -> Selection:
    """Read the first JSON object/array; bad or empty selections are terminal."""
    decoder = json.JSONDecoder()
    value: Any = None
    for match in re.finditer(r"[\[{]", raw):
        try:
            value, _end = decoder.raw_decode(raw, match.start())
            break
        except (ValueError, RecursionError):
            continue
    values = value.get("files") if isinstance(value, dict) else value
    if not isinstance(values, list):
        return Selection([], [], "unparsed")
    selected = []
    rejected = []
    seen: set[int] = set()
    for value in values:
        number = _selection_id(value, index.entries)
        if number is None:
            rejected.append({"value": value, "reason": "unknown_id"})
        elif number not in seen:
            seen.add(number)
            if len(selected) < MAX_FILES_PER_ANSWER:
                selected.append(number)
            else:
                rejected.append({"value": value, "reason": "over_limit"})
    return Selection(selected, rejected, "ok" if selected else "empty")


def _selection_error(exc: Exception, routes: list[dict]) -> str:
    # Remove configured keys before truncation; even arbitrary Custom tokens
    # must not survive in a provider's echoed error or an authorization header.
    text = " ".join(str(exc).split())
    for route in routes:
        key = str(route.get("key") or "").strip()
        if key:
            text = text.replace(key, "***")
    masked = _failure_summary(RuntimeError(text)).removeprefix("RuntimeError: ")
    return f"{type(exc).__name__}: {masked}"


def select_files(
    index: KnowledgeIndex, *, clarification: str, focus: InterviewFocus,
    recent: list[dict], primary: dict, fallback: dict | None,
    cancel: threading.Event | None, timeout_s: float = 20.0,
) -> SelectionResult:
    """One selector operation, using unchanged Interview streaming transports.

    A private cancel event interrupts both transport I/O and retry backoffs.
    The first stop source wins; a timer/cancel never opens the reserve path.
    Responses are parsed once without the adaptive validation retry layer.
    """
    started = time.monotonic()
    if index.status == "disabled":
        return SelectionResult("disabled")
    if index.status != "ok" or not any(e.status == "ok" and e.id is not None for e in index.entries):
        return SelectionResult("no_entries")
    messages = build_selector_messages(index, clarification=clarification, focus=focus, recent=recent)
    state: dict[str, Any] = {"messages": messages}
    selector_cancel = threading.Event()
    timed_out = threading.Event()
    externally_cancelled = threading.Event()
    finished = threading.Event()
    stop_lock = threading.Lock()

    def stop(reason: str) -> None:
        with stop_lock:
            if finished.is_set() or timed_out.is_set() or externally_cancelled.is_set():
                return
            (timed_out if reason == "timeout" else externally_cancelled).set()
            selector_cancel.set()

    def stop_status() -> str:
        if cancel is not None and cancel.is_set():
            stop("cancelled")
        with stop_lock:
            return "timeout" if timed_out.is_set() else "cancelled" if externally_cancelled.is_set() else ""

    def finish(status: str) -> SelectionResult:
        status = stop_status() or status
        with stop_lock:
            # Linearize completion against a timer that is already waking.
            status = "timeout" if timed_out.is_set() else "cancelled" if externally_cancelled.is_set() else status
            finished.set()
        if status in {"timeout", "cancelled"}:
            state["selected"] = []
        return SelectionResult(status, latency_s=round(time.monotonic() - started, 6), **state)

    if cancel is not None and cancel.is_set():
        stop("cancelled")
        return finish("cancelled")

    def watch_cancel() -> None:
        while not finished.is_set():
            if cancel is not None and cancel.is_set():
                stop("cancelled")
                return
            finished.wait(_SELECTOR_CANCEL_POLL_S)

    timer = threading.Timer(timeout_s, lambda: stop("timeout"))
    timer.daemon = True
    watcher = _Thread(target=watch_cancel, name="knowledge-cancel-watch", daemon=True) if cancel is not None else None
    routes = [primary] + ([fallback] if fallback else [])
    content_seen = False
    raw = ""

    def on_delta(kind: str, text: str) -> None:
        nonlocal content_seen, raw
        if kind == "reset":
            raw = ""
        elif kind == "content" and text:
            content_seen = True
            raw += text

    try:
        timer.start()
        if watcher is not None:
            watcher.start()
        for attempt, route in enumerate(routes):
            if stop_status():
                return finish(stop_status())
            state["fallback_used"] = bool(attempt)
            state["provider"] = str(route.get("provider") or "").strip().lower()
            state["model"] = str(route.get("model") or "")
            raw = ""
            try:
                provider, transport, model, _name = _resolve_interview_transport(
                    route.get("provider", ""), route.get("model", ""),
                    route.get("key", ""), route.get("base_url", ""),
                )
                state.update(provider=provider, model=model)
                payload = core._payload(
                    model, messages[1]["content"], system_prompt=messages[0]["content"],
                    schema={}, structured_output=False, provider_options=route.get("options"),
                    reasoning_field=core.REASONING_DISABLE_FIELDS.get(provider),
                )
                # Reuse reasoning controls without adding an analysis schema
                # to the selector's own plain-JSON instructions.
                payload["messages"] = [dict(message) for message in messages]
                core._raise_if_cancelled(selector_cancel)
                kwargs = {"on_delta": on_delta, "cancel": selector_cancel}
                if provider == "custom":
                    kwargs["base_url"] = route.get("base_url", "")
                response = transport._request_json(payload, route.get("key", ""), **kwargs)
                state["usage"] = core._usage_of(response) or {}
                state["model"] = str(response.get("model") or model)
                try:
                    message = response["choices"][0]["message"]
                    raw = core._message_text(message.get("content"))
                except (KeyError, IndexError, TypeError, AttributeError) as exc:
                    raise core.AnalysisError("Provider response has no result") from exc
                state["raw"] = raw
                content_seen = content_seen or bool(raw)
                if stop_status():
                    return finish(stop_status())
                selection = parse_selection(raw, index)
                state.update(selected=selection.selected, rejected=selection.rejected)
                return finish(selection.status)
            except Exception as exc:  # A knowledge failure is data, never an answer failure.
                state["raw"] = raw
                state["error"] = _selection_error(exc, routes)
                if isinstance(exc, TimeoutError):
                    stop("timeout")
                elif isinstance(exc, core.AnalysisCancelled) and not stop_status():
                    stop("cancelled")
                if stop_status():
                    return finish(stop_status())
                if not attempt and fallback and _fallback_allowed(exc, cancel=selector_cancel, content_seen=content_seen):
                    state["error"] = ""
                    continue
                return finish("error")
        return finish("error")
    finally:
        with stop_lock:
            finished.set()
        timer.cancel()
        if timer.ident is not None:
            timer.join(timeout=0.2)
        if watcher is not None and watcher.ident is not None:
            watcher.join(timeout=0.2)

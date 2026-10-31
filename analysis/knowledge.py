"""Local Interview knowledge files, index validation and per-session cache.

This module only reads the owner's files. It has no provider or GUI dependency;
callers must run its filesystem work in a worker, outside ``_interview_lock``.
Content is never clipped: only complete, normalized UTF-8 files are available
to the selector. Reports carry counts/statuses for the UI to localize.
"""
from __future__ import annotations

import hashlib
import ntpath
import os
import posixpath
import re
import threading
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import TextIO
from urllib.parse import unquote, urlsplit

KB_INDEX_NAME = "index.md"
MAX_INDEX_CHARS = 32_000
MAX_ENTRIES = 200
MAX_FILE_CHARS = 15_000
MAX_FILES_PER_ANSWER = 3
ALLOWED_SUFFIXES = (".md", ".txt")

_BULLET = re.compile(r"^\s*(?:[-*+]|\d+\.)\s+(.*)$")
_LINK_START = re.compile(r"\[([^\]\n]+)\]\(")
_LEGACY = re.compile(r"^(.+)\s+\(([^()]+\.(?:md|txt))\)\s*$", re.IGNORECASE)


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
        if not _inside(root, absolute):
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
        if not _inside(root, index_path):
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

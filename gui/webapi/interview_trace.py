"""Local Interview trace (INT-014): ``<stem>.interview.trace.jsonl``.

One line per event, append-only, written by a single background thread so
neither the capture thread nor a provider worker ever touches the disk. The
trace connects a press (button or hotkey, with the UI handler time and the
gray text the UI showed) to the frozen focus, the exact provider messages,
the Full decision, every displayed draft version, the UI's acknowledgement
that it applied the text, completion/error/cancel, and Copy.

Storage rules:

- Ordinary events are batched and appended at most once per second; actions
  and completions request an immediate flush. A failed append keeps the lines
  in RAM, reports once through ``on_failure`` and is retried by the next
  flush (the Interview "Retry saving" path also calls ``flush``).
- A session whose materials are not saved keeps its trace in RAM only.
- ``forget(stem)`` (meeting deletion) waits for an in-flight write, drops
  pending lines and tombstones the stem, so a deleted trace never reappears.
- The system prompt (preparation) is stored once per hash; later requests
  reference it. Draft versions that extend the previous text store only the
  appended suffix.
- An append-only log is a deliberate exception to the temp-file + rename
  rule: the trace only grows, and readers skip a torn last line.

Times: ``t`` is monotonic seconds since the trace began (durations), ``utc``
is wall-clock ISO-8601 for correlation; audio positions travel in their own
fields (``snapshot_end``, ``tail_start``).
"""
from __future__ import annotations

import datetime
import hashlib
import json
import logging
import threading
import time
from collections.abc import Callable
from typing import Any

log = logging.getLogger(__name__)

TRACE_VERSION = 1
TRACE_SUFFIX = ".interview.trace.jsonl"
# The writer is a long-lived daemon loop, never a unit of work: bind the real
# class so a test double that runs ``Thread`` targets inline cannot turn the
# loop into a blocking call.
_Thread = threading.Thread
# Ordinary events are appended at most this often (seconds).
FLUSH_INTERVAL_S = 1.0
# RAM bound per stem for a trace that cannot (or may not) reach the disk.
MAX_RAM_EVENTS = 20_000


def _utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="milliseconds")


def text_delta(previous: str, current: str) -> dict[str, str]:
    """``{"append": suffix}`` when ``current`` extends ``previous``, else the text."""
    previous = previous or ""
    current = current or ""
    if previous and current.startswith(previous):
        return {"append": current[len(previous):]}
    return {"text": current}


class InterviewTraceWriter:
    """Single-writer, append-only trace store keyed by meeting stem."""

    def __init__(
        self,
        append: Callable[[str, list[str]], None],
        *,
        on_failure: Callable[[str, str], None] | None = None,
    ) -> None:
        self._append = append
        self._on_failure = on_failure
        self._lock = threading.Condition()
        # Serializes the actual file I/O with ``forget``: a deletion never
        # races an append that would recreate the file.
        self._io_lock = threading.Lock()
        self._pending: dict[str, list[str]] = {}
        self._ram: dict[str, list[dict]] = {}
        self._persist: dict[str, bool] = {}
        self._started: dict[str, float] = {}
        self._prompt_hashes: dict[str, set[str]] = {}
        self._deleted: set[str] = set()
        self._failed: dict[str, str] = {}
        self._urgent = False
        self._closed = False
        self._thread: threading.Thread | None = None

    # ---------------------------------------------------------- lifecycle
    def begin(self, stem: str, *, session_id: str, persist: bool, app_version: str = "") -> None:
        """Start (or restart) the trace of one recording's Interview session."""
        clean = str(stem or "")
        if not clean:
            return
        with self._lock:
            self._deleted.discard(clean)
            self._persist[clean] = bool(persist)
            self._started.setdefault(clean, time.monotonic())
            self._prompt_hashes.setdefault(clean, set())
        self.record(clean, {
            "type": "trace_begin",
            "version": TRACE_VERSION,
            "session_id": str(session_id or ""),
            "app_version": str(app_version or ""),
            "persist": bool(persist),
        }, urgent=True)

    def set_persist(self, stem: str, persist: bool) -> None:
        with self._lock:
            if stem in self._persist:
                self._persist[stem] = bool(persist)
                if not persist:
                    self._pending.pop(stem, None)

    def record(self, stem: str, event: dict, *, urgent: bool = False) -> None:
        """Queue one event; never raises and never blocks on disk I/O."""
        clean = str(stem or "")
        if not clean or not isinstance(event, dict):
            return
        try:
            with self._lock:
                if clean in self._deleted or clean not in self._persist:
                    return
                started = self._started.setdefault(clean, time.monotonic())
                stamped = {
                    "t": round(time.monotonic() - started, 3),
                    "utc": _utc_now(),
                    **event,
                }
                ram = self._ram.setdefault(clean, [])
                ram.append(stamped)
                if len(ram) > MAX_RAM_EVENTS:
                    del ram[: len(ram) - MAX_RAM_EVENTS]
                if self._persist.get(clean):
                    self._pending.setdefault(clean, []).append(
                        json.dumps(stamped, ensure_ascii=False, default=str)
                    )
                    if urgent:
                        self._urgent = True
                    self._ensure_thread_locked()
                    self._lock.notify_all()
        except Exception:  # noqa: BLE001 - tracing must never break the caller
            log.debug("interview trace record failed", exc_info=True)

    def prompt_ref(self, stem: str, text: str) -> str:
        """Hash of a system prompt, recording its text once per trace."""
        digest = hashlib.sha256(str(text or "").encode("utf-8")).hexdigest()[:16]
        first = False
        with self._lock:
            seen = self._prompt_hashes.setdefault(str(stem or ""), set())
            if digest not in seen:
                seen.add(digest)
                first = True
        if first:
            self.record(stem, {"type": "prompt", "sha": digest, "text": str(text or "")})
        return digest

    def events(self, stem: str) -> list[dict]:
        with self._lock:
            return [dict(event) for event in self._ram.get(str(stem or ""), [])]

    def failure(self, stem: str) -> str:
        with self._lock:
            return self._failed.get(str(stem or ""), "")

    def forget(self, stem: str) -> None:
        """Drop a deleted meeting's trace; later events for it are ignored."""
        clean = str(stem or "")
        with self._io_lock:
            with self._lock:
                self._deleted.add(clean)
                self._pending.pop(clean, None)
                self._ram.pop(clean, None)
                self._persist.pop(clean, None)
                self._started.pop(clean, None)
                self._prompt_hashes.pop(clean, None)
                self._failed.pop(clean, None)

    def flush(self, stem: str | None = None) -> bool:
        """Write pending lines now (caller thread); True when nothing failed."""
        return self._write_pending(stem)

    def close(self) -> None:
        with self._lock:
            self._closed = True
            self._lock.notify_all()
        self._write_pending(None)

    # ---------------------------------------------------------- writer
    def _ensure_thread_locked(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._thread = _Thread(
            target=self._run, name="interview-trace", daemon=True
        )
        self._thread.start()

    def _run(self) -> None:
        while True:
            with self._lock:
                if not self._urgent and not self._closed:
                    self._lock.wait(FLUSH_INTERVAL_S)
                self._urgent = False
                if self._closed:
                    return
                idle = not any(self._pending.values())
            if not idle:
                self._write_pending(None)

    def _write_pending(self, only: str | None) -> bool:
        ok = True
        with self._io_lock:
            with self._lock:
                stems = [only] if only is not None else list(self._pending)
                batches = {
                    stem: self._pending.pop(stem, [])
                    for stem in stems
                    if self._persist.get(stem) and stem not in self._deleted
                }
            for stem, lines in batches.items():
                if not lines:
                    continue
                try:
                    self._append(stem, lines)
                except Exception as exc:  # noqa: BLE001 - keep the lines, report once
                    ok = False
                    message = str(exc)
                    with self._lock:
                        if stem not in self._deleted:
                            self._pending[stem] = lines + self._pending.get(stem, [])
                        first = stem not in self._failed
                        self._failed[stem] = message
                    log.warning("interview trace write failed for %s: %s", stem, message)
                    if first and self._on_failure is not None:
                        try:
                            self._on_failure(stem, message)
                        except Exception:  # noqa: BLE001
                            log.debug("interview trace failure hook failed", exc_info=True)
                    continue
                with self._lock:
                    self._failed.pop(stem, None)
        return ok


def read_trace(path: Any) -> list[dict]:
    """Parse a trace file, skipping malformed (e.g. torn last) lines."""
    events: list[dict] = []
    try:
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    value = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(value, dict):
                    events.append(value)
    except OSError:
        return []
    return events

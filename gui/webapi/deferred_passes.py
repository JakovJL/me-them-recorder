"""Deferred final passes (REC-006, stage 4 of the admission plan).

A new Start while the previous meeting's post-Stop pass runs does not wait
for that pass and does not lose it: the pass is cancelled, the meeting stays
in history with its quick text (or as an audio-only draft), and the pass goes
to an in-memory queue. A running deferred pass gets the same treatment, so a
Start never waits for one either.

The queue runs one pass at a time once nothing else uses the engine: no
capture, no audio being saved, no Stop between its save and its own pass, no
foreground pass or batch, no local setup, and no worker of an earlier pass
still winding down. The new meeting's own pass therefore always goes first,
and the live transcription of a recording never shares the engine with a
queued pass (owner decision 2026-11-27: no parallel pass, load).

Opening another meeting from history during that post-Stop pass (REC-007)
sends the pass to the same queue; with no capture waiting it runs again as
soon as the cancelled worker lets go of the engine. Each item records its
``cause`` (``recording``, ``open`` or ``tail``) so the page can say why it waits.

A fast Interview or Ghost Stop does not wait for recognition that fell behind
(BUG-122): its text gets the end here. Such an item carries ``resume_from``, the
last real pause of each channel; the pass recognizes the saved audio from there
on and leaves the lines before it alone.

Each deferred pass works on a snapshot taken when it was queued and writes
only its own meeting's files; the workspace changes only when that meeting
is the one open (it is reopened from disk). The queue is not persisted:
after a restart those meetings keep their draft and the normal Improve.
"""
from __future__ import annotations

import copy
import itertools
import logging
import threading
import time
from pathlib import Path

from gui.webapi._common import TranscriptionCancelled, msg

log = logging.getLogger(__name__)

# After work state changes, wait this long before starting a queued pass, so
# a Stop's next step (its own pass) always wins the engine.
_SETTLE_SECONDS = 1.0
# How long a Start waits for a cancelled pass to let go of its engine before
# cutting a Live Runtime pass off (or refusing the Start for a Local one).
_PREEMPT_JOIN_SECONDS = 3.0
# After a Start was refused because a Local pass was still stopping, the
# queue stays put for a while so the retried Start does not meet it again.
_HOLD_AFTER_REFUSAL_SECONDS = 15.0

# A resumed channel starts this much before the end of its pause, so the first
# sound after it is never cut (the live gate keeps the same pre-roll).
_LEAD_IN_SECONDS = 0.64

_ids = itertools.count(1)

# Queue item fields the page sees (``deferred_passes`` event).
_PUBLIC_FIELDS = ("id", "stem", "title", "state", "progress", "cause")


def with_tail(saved: list, tail: list, resume_from: dict[str, float]) -> list:
    """The saved lines up to where each channel resumed, then the new ones.

    A saved line after that point covers sound the new lines cover as well, so
    it gives way. It stays when they have nothing there: a second look must not
    lose words the first one had.
    """
    kept, doubled = [], {}
    for line in saved:
        cut = resume_from.get(line.speaker)
        # Saved times are rounded; a line after the pause starts well behind it.
        if cut is None or line.start < cut - 0.05:
            kept.append(line)
        else:
            doubled.setdefault(line.speaker, []).append(line)
    for channel, lines in doubled.items():
        end = max(line.end for line in lines)
        if not any(new.speaker == channel and new.start < end for new in tail):
            kept.extend(lines)
    return sorted(kept + list(tail), key=lambda line: (line.start, line.end))


class PassRefused(Exception):
    """A pass could not start (cloud probe, missing model); ``message`` is
    the user-facing ``msg`` dict."""

    def __init__(self, message) -> None:
        super().__init__(str(message))
        self.message = message


class DeferredPassMixin:
    """The deferred queue; mixed into ``WebApi`` after ``AdmissionMixin``."""

    # ------------------------------------------------------------ state
    def _deferred_lock_obj(self) -> threading.RLock:
        return self.__dict__.setdefault("_deferred_lock", threading.RLock())

    def _deferred_items(self) -> list:
        return self.__dict__.setdefault("_deferred_queue", [])

    def _deferred_snapshot(self) -> list[dict]:
        """Running pass first, then the queue, as the page shows them."""
        items = []
        running = getattr(self, "_deferred_running", None)
        if isinstance(running, dict):
            items.append(running)
        items.extend(list(self.__dict__.get("_deferred_queue") or []))
        out = []
        for item in items:
            row = {key: item.get(key) for key in _PUBLIC_FIELDS}
            if item.get("_cancel") is not None and item["_cancel"].is_set():
                row["state"] = "stopping"
            out.append(row)
        return out

    def _emit_deferred(self) -> None:
        if getattr(self, "_events", None) is None:
            return
        self._put("deferred_passes", self._deferred_snapshot())

    # ------------------------------------------------------------ queue
    def _deferred_job_from_pass(self, job: dict, *, cause: str = "recording") -> dict | None:
        """A queue item for the interrupted pass described by ``job``."""
        stem = str(job.get("stem") or "")
        wavs = {k: str(v) for k, v in dict(job.get("wavs") or {}).items() if v}
        if not stem or not wavs:
            return None
        if stem in getattr(self, "_ephemeral_stems", set()):
            return None  # Ghost "save meeting" off: nothing to write to
        if not all(Path(path).is_file() for path in wavs.values()):
            return None
        title = ""
        try:
            from output import load_meeting_title

            title = str(load_meeting_title(stem) or "")
        except (OSError, ValueError):
            title = ""
        item = copy.deepcopy({k: v for k, v in job.items() if not k.startswith("_")})
        item.update({
            "id": next(_ids),
            "stem": stem,
            "wavs": wavs,
            "title": title,
            "state": "queued",
            "progress": None,
            "cause": cause,
        })
        return item

    def _deferred_enqueue(self, item: dict, *, front: bool = False) -> None:
        with self._deferred_lock_obj():
            queue = self._deferred_items()
            queue[:] = [queued for queued in queue if queued.get("stem") != item["stem"]]
            if front:
                queue.insert(0, item)
            else:
                queue.append(item)
        log.info("deferred pass queued for %s", item["stem"])
        self._publish_admission()
        self._emit_deferred()
        self._emit_meeting_history()

    def _deferred_finish_text(
        self,
        stem: str,
        *,
        title: str,
        resume_from: dict[str, float],
        model: str,
        language: str,
        them_name: str,
        glossary_entries: list,
    ) -> None:
        """Queue the end of a text that a fast Stop left behind (BUG-122)."""
        log.info(
            "text of %s ends before the recording, resuming at %s", stem,
            ", ".join(f"{key}={value:.1f}s" for key, value in sorted(resume_from.items())),
        )
        self._deferred_enqueue({
            "id": next(_ids),
            "stem": stem,
            "title": title,
            "state": "queued",
            "progress": None,
            "cause": "tail",
            "engine": "nemotron",
            "model": model,
            "language": language,
            "resume_from": dict(resume_from),
            "them_name": them_name,
            "glossary_entries": glossary_entries,
        })

    def cancel_deferred_pass(self, stem: str) -> dict:
        """Drop a meeting's deferred pass; the meeting keeps its draft and
        the normal Improve. A running pass stops at its next checkpoint."""
        stem = str(stem or "")
        found = False
        with self._deferred_lock_obj():
            queue = self._deferred_items()
            kept = [item for item in queue if item.get("stem") != stem]
            found = len(kept) != len(queue)
            queue[:] = kept
            running = getattr(self, "_deferred_running", None)
            if isinstance(running, dict) and running.get("stem") == stem:
                running["_cancel"].set()
                found = True
        if found:
            log.info("deferred pass for %s cancelled by the user", stem)
            self._publish_admission()
            self._emit_deferred()
            self._emit_meeting_history()
        return {"ok": True, "cancelled": found}

    # ------------------------------------- make way for Start or an open
    def _defer_post_stop_pass(self, cause: str) -> dict | None:
        """Cancel the previous meeting's post-Stop pass and queue it.

        The meeting stays in history with its quick text (or as an empty
        draft). Returns ``None`` when no post-Stop pass runs, otherwise
        ``{"queued", "thread", "engine"}``: the worker and its engine, so a
        Start can wait for it to let go, and whether the pass was queued. A
        pass that finished between the check and the cancel has written its
        result already and is not queued to run again.
        """
        if not (self._transcribing and self._transcription_kind == "post_stop"):
            return None
        job = dict(getattr(self, "_transcription_job", None) or {})
        thread = getattr(self, "_transcription_thread", None)
        engine_key = str(getattr(self, "_transcription_engine_key", "") or "")
        stem = str(getattr(self, "_last_stem", "") or "")
        queued = False
        if self.cancel_transcription().get("cancelled"):
            log.info("deferred the final pass of %s (%s): %s", stem, engine_key, cause)
            self._keep_interrupted_meeting(stem)
            item = self._deferred_job_from_pass(job, cause=cause) if job.get("stem") == stem else None
            if item is not None:
                self._deferred_enqueue(item)
                queued = True
        return {"queued": queued, "thread": thread, "engine": engine_key}

    def _defer_running_passes(self) -> dict | None:
        """Move the pass a new Start would wait for into the deferred queue.

        Called by ``start_recording`` when admission marks the Start
        ``defers``. Returns a refusal when an engine could not be freed (a
        Local pass that ignores its cancel for longer than the wait).
        """
        refusal = None
        deferred = self._defer_post_stop_pass("recording")
        if deferred is not None:
            refusal = self._release_engine(deferred["thread"], deferred["engine"])
        running = getattr(self, "_deferred_running", None)
        if isinstance(running, dict):
            with self._deferred_lock_obj():
                cancelled_by_user = running["_cancel"].is_set()
                if not cancelled_by_user:
                    again = {k: v for k, v in running.items() if not k.startswith("_")}
                    # It now waits for this recording, whatever queued it.
                    again.update({
                        "id": next(_ids), "state": "queued", "progress": None,
                        "cause": "recording",
                    })
                    queue = self._deferred_items()
                    if not any(q.get("stem") == again["stem"] for q in queue):
                        queue.insert(0, again)
                    running["_requeued"] = True
                    running["_cancel"].set()
            log.info("deferred pass of %s goes back to the queue for a new recording", running.get("stem"))
            self._publish_admission()
            self._emit_deferred()
            refusal = self._release_engine(
                self.__dict__.get("_deferred_thread"), str(running.get("engine") or "")
            ) or refusal
        return refusal

    def _release_engine(self, thread, engine_key: str) -> dict | None:
        if thread is None or thread is threading.current_thread():
            return None
        thread.join(_PREEMPT_JOIN_SECONDS)
        if not thread.is_alive():
            return None
        if engine_key in ("nemotron", "native"):
            # The Live Runtime is one process: retire it so the recording
            # starts a fresh one instead of queueing behind the old decode.
            from live_runtime_client import retire_live_runtime_client

            retire_live_runtime_client()
            return None
        if engine_key == "groq":
            return None  # a cloud request holds no local engine
        log.warning("a cancelled %s pass is still running; Start refused", engine_key)
        self.__dict__["_deferred_hold_until"] = time.monotonic() + _HOLD_AFTER_REFUSAL_SECONDS
        return {"ok": False, "error": msg("error.passStillStopping")}

    # ------------------------------------------------------------ runner
    def _deferred_kick(self) -> None:
        """Arm the settle timer when a queued pass might be able to run.

        Called from ``_publish_admission`` on every work-state change, often
        with other locks held, so it takes none itself.
        """
        if not self.__dict__.get("_deferred_queue"):
            return
        if self.__dict__.get("_deferred_timer_armed") or getattr(self, "_closing", False):
            return
        self.__dict__["_deferred_timer_armed"] = True
        timer = threading.Timer(_SETTLE_SECONDS, self._deferred_pump)
        timer.daemon = True
        timer.start()

    def _deferred_blocked(self, item: dict) -> tuple[bool, bool]:
        """``(blocked, poll)``: whether the queue must wait, and whether no
        work-state change will announce the end of that wait."""
        if getattr(self, "_closing", False):
            return True, False
        if time.monotonic() < self.__dict__.get("_deferred_hold_until", 0.0):
            return True, True
        if (
            self.session is not None
            or self._saving_recording
            or self._stop_in_flight
            or self._transcribing
            or self._batch_running
            or getattr(self, "_deferred_running", None) is not None
        ):
            return True, False
        # A Start between freeing the engine and opening its capture.
        start_lock = self.__dict__.get("_recording_start_lock")
        if start_lock is not None and start_lock.locked():
            return True, True
        if self._pending_save_stems():
            return True, True
        setup = self._local_setup_thread
        if setup is not None and setup.is_alive():
            return True, True
        for name in ("_transcription_thread", "_deferred_thread"):
            thread = self.__dict__.get(name)
            if thread is not None and thread.is_alive():
                return True, True
        stem = item.get("stem")
        if (self._analyzing and self._analysis_job_stem == stem) or (
            self._asking_question and self._question_job_stem == stem
        ):
            return True, False
        return False, False

    def _deferred_pump(self) -> None:
        self.__dict__["_deferred_timer_armed"] = False
        poll = False
        started = False
        with self._deferred_lock_obj():
            queue = self._deferred_items()
            if queue and getattr(self, "_deferred_running", None) is None:
                blocked, poll = self._deferred_blocked(queue[0])
                if not blocked:
                    item = queue.pop(0)
                    item["state"] = "running"
                    item["progress"] = None
                    cancel = threading.Event()
                    item["_cancel"] = cancel
                    thread = threading.Thread(
                        target=self._deferred_worker,
                        args=(item, cancel),
                        name="deferred-pass",
                        daemon=True,
                    )
                    self.__dict__["_deferred_thread"] = thread
                    self._deferred_running = item
                    thread.start()
                    started = True
        if started:
            self._emit_deferred()
            self._emit_meeting_history()
        elif poll:
            self._deferred_kick()

    def _deferred_worker(self, item: dict, cancel: threading.Event) -> None:
        stem = item["stem"]
        outcome = "failed"
        try:
            log.info("deferred pass started for %s (%s)", stem, item.get("engine"))
            self._run_deferred_pass(item, cancel)
            outcome = "done"
        except TranscriptionCancelled:
            outcome = "cancelled"
        except PassRefused as refused:
            log.warning("deferred pass for %s could not start: %s", stem, refused.message)
        except Exception:  # noqa: BLE001 - the meeting keeps its draft
            log.exception("deferred pass for %s failed", stem)
        finally:
            with self._deferred_lock_obj():
                if outcome == "done":
                    # A Start that raced the final write queued it again.
                    queue = self._deferred_items()
                    queue[:] = [q for q in queue if q.get("stem") != stem]
                if getattr(self, "_deferred_running", None) is item:
                    self._deferred_running = None
            self._emit_deferred()
            self._emit_meeting_history()
        log.info("deferred pass for %s: %s", stem, outcome)
        if outcome == "failed":
            self._put("warn", msg("warn.deferredPassFailed", name=item.get("title") or stem))
        if outcome == "done":
            self._reopen_if_open(stem)

    def _deferred_progress(self, item: dict):
        """The ``put`` of a background pass: only its progress is shown."""
        def put(kind, payload):
            if kind != "progress":
                return
            done, total = payload
            pct = min(100, int(done * 100 / total)) if total else None
            if pct != item.get("progress"):
                item["progress"] = pct
                self._emit_deferred()

        return put

    def _run_tail_pass(self, item: dict, cancel: threading.Event) -> None:
        """Recognize the end of a saved text and join it on (BUG-122)."""
        import gui.web_api as root
        from audio.io import find_recording_audio

        stem, resume_from = item["stem"], item["resume_from"]
        wavs = {}
        for channel in resume_from:
            path = find_recording_audio(root.RECORDINGS_DIR, stem, channel)
            if path is None:
                raise FileNotFoundError(f"no saved audio of {channel}")
            wavs[channel] = str(path)
        tail, _warning = self._run_pass_engine(
            engine_key=item["engine"],
            engine_model=item["model"],
            language=item["language"],
            mode_key="call",
            wavs=wavs,
            with_diarization=False,
            max_speakers=None,
            glossary_prompt="",
            reuse_cached_engine=False,
            cancel_event=cancel,
            put=self._deferred_progress(item),
            start_at={
                channel: max(0.0, at - _LEAD_IN_SECONDS)
                for channel, at in resume_from.items()
            },
        )
        applied = self._auto_apply_glossary_result(tail, [], item["glossary_entries"])
        if applied:
            tail = applied["segments"]
        from output import load_saved_meeting, save_transcription_metadata, write_both

        with self._transcribe_state_lock:
            if cancel.is_set():
                raise TranscriptionCancelled()
            with self._output_guard():
                saved = load_saved_meeting(stem, root.OUTPUT_DIR)
                self._apply_role_display_names(
                    tail,
                    them_name=self._call_them_name(saved["segments"]) or item["them_name"],
                )
                segments = with_tail(saved["segments"], tail, resume_from)
                if not segments:
                    return  # an empty draft, and there were no words to add
                write_both(segments, stem=stem, out_dir=root.OUTPUT_DIR)
                source = saved["transcription"]
                save_transcription_metadata(
                    stem,
                    "quick",
                    source["method"] or "streaming",
                    source["model_id"] or item["model"],
                    source["language"] or item["language"],
                    root.OUTPUT_DIR,
                    engine=source["engine"] or item["engine"],
                    remote_speakers_combined=source["remote_speakers_combined"],
                    meeting_glossary=source["meeting_glossary"],
                    mode=saved["mode"],
                    incomplete=False,
                )
        self._interview_extend_archive(stem, segments)

    def _run_deferred_pass(self, item: dict, cancel: threading.Event) -> None:
        if item.get("resume_from"):
            self._run_tail_pass(item, cancel)
            return
        stem = item["stem"]
        mode_key = item["mode"]
        engine_key = item["engine"]

        segments, diarization_warning = self._run_pass_engine(
            engine_key=engine_key,
            engine_model=item["model"],
            language=item["language"],
            mode_key=mode_key,
            wavs=item["wavs"],
            with_diarization=item["with_diarization"],
            max_speakers=item["max_speakers"],
            glossary_prompt=item["glossary_prompt"],
            reuse_cached_engine=item["reuse_cached_engine"],
            cancel_event=cancel,
            put=self._deferred_progress(item),
        )
        if diarization_warning:
            log.info("deferred pass for %s: %s", stem, diarization_warning)
        if cancel.is_set():
            raise TranscriptionCancelled()
        quality, method, combined = self._pass_result_provenance(
            engine_key, mode_key, item["with_diarization"], item.get("result_quality")
        )
        self._name_pass_segments(
            segments,
            mode_key=mode_key,
            with_diarization=item["with_diarization"],
            speaker_names=item.get("speaker_names") or {},
            them_name=item.get("them_name") or "",
        )
        applied = self._auto_apply_glossary_result(segments, [], item.get("glossary_entries") or [])
        if applied:
            segments = applied["segments"]
        from output import save_transcription_metadata, write_both

        delete_wav = bool(self.settings.delete_wav_after) and quality not in {"quick", "final"}
        with self._transcribe_state_lock:
            if cancel.is_set():
                raise TranscriptionCancelled()
            with self._output_guard():
                write_both(
                    segments,
                    stem=stem,
                    wav_paths={k: Path(v) for k, v in item["wavs"].items()},
                    delete_wav=delete_wav,
                )
                save_transcription_metadata(
                    stem,
                    quality,
                    method,
                    item["model"],
                    item["language"],
                    engine=engine_key,
                    remote_speakers_combined=combined,
                    mode=mode_key,
                    stamp_saved_at=True,
                )
        if delete_wav:
            from gui.web_api import _recordings_storage_state

            self._put("storage", _recordings_storage_state())

    def _reopen_if_open(self, stem: str) -> None:
        """Show the finished text when its meeting is the one open."""
        if (
            getattr(self, "_last_stem", "") != stem
            or self.session is not None
            or self._transcribing
            or self._saving_recording
        ):
            return
        result = self.load_meeting(stem, refresh=True)
        if not result.get("ok"):
            log.info("could not reopen %s after its deferred pass: %s", stem, result.get("error"))

"""Fast Interview Stop and independently owned, retryable source-audio saves."""
from __future__ import annotations

import copy
import logging
import threading
from dataclasses import dataclass
from pathlib import Path

from gui.webapi._common import msg

log = logging.getLogger(__name__)

# Sound still waiting for recognition at Stop: below this only the last breath
# before the button is missing, from here on it can be words.
_UNFINISHED_SECONDS = 2.0



@dataclass
class _RecordingSave:
    stem: str
    title: str
    session: object
    audio_format: str
    recordings_dir: Path
    output_dir: Path
    generation: int
    recovery: dict | None = None
    state: str = "saving"
    error: object = ""


class RecordingSavesMixin:
    def _recording_saves_ensure(self) -> None:
        self.__dict__.setdefault("_recording_saves_lock", threading.Lock())
        self.__dict__.setdefault("_recording_saves", {})

    def _recording_saves_snapshot(self) -> list[dict]:
        self._recording_saves_ensure()
        with self._recording_saves_lock:
            return [
                {"stem": job.stem, "title": job.title, "state": job.state,
                 "error": copy.deepcopy(job.error)}
                for job in self._recording_saves.values()
            ]

    def _recording_saves_emit(self) -> None:
        self._put("recording_saves", self._recording_saves_snapshot())

    def _recording_save_pending(self, stem: str | None = None) -> bool:
        self._recording_saves_ensure()
        with self._recording_saves_lock:
            return bool(self._recording_saves) if stem is None else stem in self._recording_saves

    def _launch_recording_save(self, job: _RecordingSave) -> None:
        self._recording_saves_emit()
        try:
            threading.Thread(
                target=lambda: self._run_recording_save(job),
                name="recording-save", daemon=True,
            ).start()
        except Exception as exc:  # noqa: BLE001 - retain buffers if thread creation fails
            with self._recording_saves_lock:
                job.state = "error"
                job.error = msg("error.saveFailed", message=str(exc))
            self._put("error", job.error)
            self._recording_saves_emit()

    def retry_recording_save(self, stem: str) -> dict:
        """Retry one retained recording; never take ownership of the current capture."""
        self._recording_saves_ensure()
        with self._recording_saves_lock:
            job = self._recording_saves.get(stem) if isinstance(stem, str) else None
            if job is None:
                return {"ok": False, "error": msg("error.noDataToSave")}
            if job.state == "saving":
                return {"ok": True, "saving": True}
            job.state, job.error = "saving", ""
        self._launch_recording_save(job)
        return {"ok": True, "saving": True}

    def _run_recording_save(self, job: _RecordingSave) -> None:
        from audio.io import save_session
        from output import (
            _load_meeting_metadata_payload, save_meeting_title,
            save_transcription_metadata, write_both, write_qa_history,
        )

        try:
            # No shared output/state lock spans encoding a whole recording.
            # Capture is frozen; this job alone retains its audio buffers.
            paths = save_session(
                job.session.streams(), stem=job.stem,
                out_dir=job.recordings_dir, audio_format=job.audio_format,
            )
            if not paths:
                raise OSError("No source-audio tracks were saved")
            if job.recovery is not None:
                snapshot = job.recovery
                with self._transcribe_state_lock, self._output_guard():
                    # A successful explicit save/rename after Stop takes
                    # precedence over this recovery snapshot.
                    if not all((job.output_dir / f"{job.stem}{ext}").exists()
                               for ext in (".txt", ".json")):
                        write_both(
                            snapshot["segments"], job.stem, out_dir=job.output_dir,
                            draft=snapshot["draft"],
                        )
                    metadata = _load_meeting_metadata_payload(job.stem, job.output_dir)
                    if job.title and "title" not in metadata:
                        save_meeting_title(job.stem, job.title, out_dir=job.output_dir)
                    save_transcription_metadata(
                        job.stem, out_dir=job.output_dir, stamp_saved_at=True,
                        **snapshot["metadata"],
                    )
                    write_qa_history(snapshot["questions"], job.stem, out_dir=job.output_dir)
        except Exception as exc:  # noqa: BLE001 - partial atomic files and RAM stay retryable
            log.warning("background recording save failed for %s: %s", job.stem, exc)
            with self._recording_saves_lock:
                job.state = "error"
                job.error = msg("error.saveFailed", message=str(exc))
            self._put("error", job.error)
            self._recording_saves_emit()
            return

        with self._transcribe_state_lock:
            if (self.session is None and getattr(self, "_last_stem", "") == job.stem
                    and getattr(self, "_gen", 0) == job.generation):
                self._last_wavs = {key: str(path) for key, path in paths.items()}
                self._put("has_wav", True)
        with self._recording_saves_lock:
            self._recording_saves.pop(job.stem, None)
        self._recording_saves_emit()
        try:
            import gui.web_api as root

            self._put("storage", root._recordings_storage_state())
            self._emit_meeting_history()
        except Exception:  # noqa: BLE001 - a refresh failure cannot un-save the files
            log.debug("background recording save refresh failed", exc_info=True)

    def _unfinished_channels(self, coordinator, session) -> dict[str, float]:
        """Where the text of each channel must continue, ``{}`` when it is whole.

        ``coordinator`` is the live engine's bookkeeping, ``session`` the
        stopped recording.
        """
        reached = coordinator.progress()
        resume, waiting = {}, 0.0
        for channel, source in (("me", session.mic), ("them", session.loopback)):
            if source is None:
                continue
            captured = self._stream_capture_end(source.stream)
            processed, settled = reached.get(channel, (0.0, 0.0))
            waiting = max(waiting, captured - processed)
            if captured > settled:
                resume[channel] = settled
        return resume if waiting >= _UNFINISHED_SECONDS else {}

    def _stop_interview_recording(self, session, stem: str, mode_key: str, stop_lock) -> dict:
        """Retire the live engine at once and archive the text it has.

        What it had not reached is recognized later from the saved audio
        (``_deferred_finish_text``), so neither Stop nor the next Start waits.
        """
        from live_runtime_client import retire_live_runtime_client

        try:
            failed = bool(getattr(self, "_live_failed", False))
            coordinator = getattr(self, "_streaming_coordinator", None)
            # A Stop that has to be repeated (the capture would not close)
            # finds the engine gone; what it had recognized is still needed.
            before = getattr(self, "_stopping_engine", None)
            if coordinator is None and before is not None and before[0] is session:
                coordinator = before[1]
            self._stopping_engine = (session, coordinator)
            self._live_running = False
            event = getattr(self, "_live_stop_event", None)
            if event is not None:
                event.set()
            self._live_gen = getattr(self, "_live_gen", 0) + 1
            self._live_discard_before = self._live_gen
            retire_live_runtime_client(getattr(self, "_recording_live_client", None))
            self._live_thread = None
            self._live_stop_event = None
            self._streaming_coordinator = None
            session.stop()
            self._put("timer", session.elapsed())
            health = self._channel_health(session)
            self._put("channel_health", health)
            self._log_channel_health(health)
            self._set_capture_warning(self._warning_from_health(health, final=True))
            with self._live_segments_lock:
                lines = list(self._live_segments)
            unfinished: dict[str, float] = {}
            if coordinator is not None and not failed:
                # The engine is gone, so its bookkeeping no longer moves. A
                # result that arrived during this Stop is only there (its event
                # came too late for ``_live_segments``), and so are the grey
                # words of a sentence this Stop cut in two.
                unfinished = self._unfinished_channels(coordinator, session)
                lines = [*coordinator.segments, *coordinator.open_lines()]
            committed = sorted(copy.deepcopy(lines), key=lambda item: item.start)
            self._live_attempted = False
            self._interview_handle_stop_archive(stem, committed)
            saving = bool(getattr(self, "_recording_save_materials", True))
            title = str(getattr(self, "_meeting_title", "") or "")
            if saving and unfinished:
                # Queued before the text is published, so the page never shows
                # a text without its end as final; it runs once the audio is saved.
                self._deferred_finish_text(
                    stem,
                    title=title,
                    resume_from=unfinished,
                    model=self.settings.live_streaming_model,
                    language=self.settings.language,
                    them_name=str(getattr(self, "_them_name", "") or ""),
                    glossary_entries=copy.deepcopy(
                        list(self.settings.glossary or [])
                        + list(getattr(self, "_meeting_glossary", None) or [])
                    ),
                )
            if not saving:
                self.__dict__.setdefault("_ephemeral_stems", set()).add(stem)
            self._last_wavs = {}
            saved_text = self._commit_quick_transcript(
                committed, stem, {}, method="streaming",
                model_id=self.settings.live_streaming_model,
                mode_key=mode_key, engine=self.settings.engine, draft=failed or not committed,
                incomplete=bool(unfinished),
            )
            job = None
            if saving:
                import gui.web_api as root

                recovery = None
                if not saved_text or not committed:
                    recovery = {
                        "segments": copy.deepcopy(self._last_segments),
                        "draft": failed or not committed,
                        "questions": copy.deepcopy(getattr(self, "_question_history", [])),
                        "metadata": {
                            "quality": "unknown" if failed or not committed else "quick",
                            "method": "streaming", "model_id": self.settings.live_streaming_model,
                            "language": self.settings.language, "engine": self.settings.engine,
                            "mode": mode_key,
                            "meeting_glossary": copy.deepcopy(getattr(self, "_last_meeting_glossary", [])),
                        },
                    }
                job = _RecordingSave(
                    stem, title, session, self.settings.recording_audio_format,
                    root.RECORDINGS_DIR, self._interview_out_dir(), getattr(self, "_gen", 0), recovery,
                )
                self._recording_saves_ensure()
                with self._recording_saves_lock:
                    self._recording_saves[stem] = job
            with stop_lock:
                if self.session is session:
                    self.session = None
            self._put("has_wav", False)
            self._put("status", msg("status.savingWav" if saving else "ghost.saveMeetingOff"))
            if job is not None:
                self._launch_recording_save(job)
            self._stopping_engine = None
            self._finish_recording_context(session)
            self._put("state", "idle")
            from config import APP_VERSION

            self._update_tray_tooltip(f"Me/Them Recorder {APP_VERSION}")
        except Exception as exc:  # noqa: BLE001 - capture/buffers remain owned for Retry
            log.exception("Could not stop Interview recording")
            self._put("state", "save_error")
            return {"ok": False, "error": msg("error.saveFailed", message=str(exc)), "retryable": True}
        finally:
            with stop_lock:
                self._saving_recording = False
        return {"ok": True, "paths": {}, **(
            {"saving_in_background": True} if saving else {"ephemeral": True}
        )}

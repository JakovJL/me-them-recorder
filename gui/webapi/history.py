"""History domain of the WebApi bridge: saved-meeting CRUD and cleanup.

All methods were moved verbatim from ``gui/web_api.py``; the composition root
inherits ``HistoryMixin`` so the public js_api contract is unchanged.
"""
from __future__ import annotations

import copy
import logging
import time
from pathlib import Path
from typing import Optional

from gui.webapi.admission import Action
from gui.webapi._common import msg

log = logging.getLogger(__name__)


class HistoryMixin:
    """Saved-meeting history: list, open, delete, rename, export, cleanup."""

    @staticmethod
    def _meeting_history() -> list[dict]:
        from output import list_saved_meetings

        return list_saved_meetings()

    def _emit_meeting_history(self) -> None:
        self._put("meeting_history", self._meeting_history())
        # Every save of a meeting ends here: its readable folder follows.
        self._share_kick()

    def get_meeting_audio(self) -> dict:
        """Playable source-audio URLs for the current workspace meeting.

        Read-only: reports only tracks that still exist on disk, so a deleted
        source file simply disappears from the player instead of breaking it.
        URLs point at the loopback media server because WebView2 refuses
        ``file://`` media on the page's HTTP origin.
        """
        from audio.media_server import url_for as media_url_for

        tracks = []
        for label, value in (getattr(self, "_last_wavs", {}) or {}).items():
            path = Path(value)
            if path.is_file():
                tracks.append({"label": label, "url": media_url_for(path)})
        tracks.sort(key=lambda track: (track["label"] != "me", track["label"]))
        return {"ok": True, "tracks": tracks}

    def list_meetings(self) -> dict:
        """Return saved transcripts that can be reopened in the workspace."""
        return {"ok": True, "meetings": self._meeting_history()}

    def search_meetings(self, query: str) -> dict:
        """Full-text search over every saved transcript (history search).

        Read-only and lock-free like ``list_meetings``: it only reads the
        output folder, so it stays available while recording or a job runs.
        """
        from output import search_saved_meetings

        return {"ok": True, "query": str(query or ""), "results": search_saved_meetings(query)}

    def load_meeting(self, stem: str, refresh: bool = False) -> dict:
        """Replace the current workspace with one saved transcript.

        ``refresh`` is for the open meeting whose files a background pass has
        just rewritten: the page takes the new text and stays on the screen
        and tab the reader is on.

        Browsing stays available while an analysis or question runs in the
        background: the in-flight job detects the workspace change on completion
        and a summary persists for its original meeting; an unfinished question
        publishes only if its meeting is current again. Completed answers are
        saved before publication. Recording, saving, Improve, Transcribe again
        and imports still block loading (they mutate the workspace live).

        The previous meeting's post-Stop pass does not (REC-007): opening
        another meeting moves it to the deferred queue, where it finishes in
        the background and writes only its own meeting. Asking for the meeting
        that pass is writing changes nothing and answers ``current``.
        """
        refusal = self._admission_refusal(Action.LOAD_MEETING)
        if refusal is not None:
            return refusal
        defers = self._admit(Action.LOAD_MEETING).defers
        if defers and stem == getattr(self, "_last_stem", ""):
            return {"ok": True, "current": True}
        # An unsaved interview RAM session is flushed first; when persistence
        # still fails the open is refused and the old RAM session is kept.
        # A successful switch invalidates in-flight interview jobs so a late
        # answer can never attach to the wrong meeting.
        interview_block = self._interview_check_switch_for_load()
        if interview_block is not None:
            return {"ok": False, "error": interview_block}
        try:
            from output import load_saved_meeting

            loaded = load_saved_meeting(stem)
        except (OSError, ValueError) as exc:
            return {"ok": False, "error": msg("error.unexpected", message=str(exc))}
        # Read first, then cancel: a meeting that cannot be read leaves the
        # pass running. The cancel bumps the generation, so the stopped
        # worker can no longer publish into the workspace replaced below.
        if defers:
            deferred = self._defer_post_stop_pass("open")
            if deferred is not None and deferred["queued"]:
                self._put("notice", msg("notice.passInBackground"))

        segments = loaded["segments"]
        loaded_stem = str(loaded["stem"])
        transcription = dict(loaded.get("transcription", {}))
        # Resolve the saved analysis (and its display model name) before taking
        # the state lock so the lock is held only briefly.
        saved_analysis = loaded["analysis"]
        if isinstance(saved_analysis, dict):
            # Analyses saved before provider selection were necessarily OpenRouter.
            saved_analysis.setdefault("provider", "openrouter")
            if saved_analysis.get("model") and not saved_analysis.get("model_name"):
                saved_analysis["model_name"] = self._resolve_analysis_model_name(
                    str(saved_analysis["provider"]),
                    str(saved_analysis["model"]),
                )
        with self._transcribe_state_lock:
            # A question can finish after the initial disk read but before
            # this lock is acquired. Re-read its sidecar under the same locks
            # as completion so reopening never replaces a fresh answer with
            # an older snapshot. Lock order is state -> output, as on delete.
            from config import OUTPUT_DIR
            from output import load_qa_history

            with self._output_guard():
                saved_qa = load_qa_history(loaded_stem, out_dir=OUTPUT_DIR)
            # Opening a meeting deliberately does NOT bump ``_content_gen``: a
            # background job that belongs to this very meeting stays live and
            # publishes its result here on completion, so returning to a meeting
            # whose summary is still generating shows it finish instead of an
            # idle "create summary" button.
            self._last_segments = segments
            self._last_segments_raw = []
            self._last_transcript_is_draft = bool(loaded.get("draft", False))
            self._last_transcript_quality = str(
                transcription.get("quality", "unknown")
            )
            self._last_transcription_engine = str(
                transcription.get("engine", "")
            )
            self._last_transcription_method = str(
                transcription.get("method", "")
            )
            self._last_transcription_model_id = str(
                transcription.get("model_id", "")
            )
            self._last_transcription_language = str(
                transcription.get("language", "")
            )
            self._last_remote_speakers_combined = bool(
                transcription.get("remote_speakers_combined", False)
            )
            self._last_meeting_glossary = copy.deepcopy(
                transcription.get("meeting_glossary", [])
            )
            self._last_stem = loaded_stem
            self._loaded_stem = loaded_stem
            self._them_name = ""
            self._meeting_title = ""
            self._last_max_speakers = None
            self._transcription_warning = ""
            self._meeting_speaker_names = {
                loaded_stem: self._speaker_name_map(segments)
            }
            self._meeting_glossary = []
            self._meeting_template = None
            self._template_apply_undo = None
            self._transcript_content_dirty = False
            self._transcript_replaced = False
            analysis_running_here = (
                self._analyzing and self._analysis_job_stem == loaded_stem
            )
            question_running_here = (
                self._asking_question and self._question_job_stem == loaded_stem
            )
            self._last_analysis = saved_analysis
            self._analysis_state = (
                "running" if analysis_running_here else
                "ready" if saved_analysis else "idle"
            )
            # Even during a refresh, the sidecar remains the usable previous
            # result until the active worker publishes its replacement.
            self._analysis_saved = bool(saved_analysis)
            self._analysis_error = ""
            self._question_state = "running" if question_running_here else "idle"
            self._question_error = ""
            self._question_history = list(saved_qa)
            # Publish the analysis/question state under the lock so it is queued
            # before any concurrent background job — which must read
            # ``_last_stem`` under this same lock to decide where its result
            # goes — can emit its completion. That ordering is what guarantees a
            # "running" workspace is always resolved by the job that owns it.
            self._put("analysis_done", self._last_analysis)
            self._put("analysis_saved", self._analysis_saved)
            # A background job for another meeting keeps running across this
            # load; the workspace's analysis_state above is THIS meeting's,
            # so the sidebar chip needs the job's own signal to stay visible.
            self._put("analysis_job", bool(getattr(self, "_analyzing", False)))
            self._put("analysis_state", self._analysis_state)
            self._put("analysis_error", "")
            # Same for a background question about another meeting.
            self._put("question_job", bool(getattr(self, "_question_job_active", False)))
            self._put("question_restore", list(self._question_history))
            self._put("question_state", self._question_state)
        self._last_mode = "saved"
        self._has_transcript = bool(segments)
        self._transcription_state = "ready" if segments else "idle"
        self._capture_warning = ""

        from audio.io import find_recording_audio

        import gui.web_api as _root

        me_path = find_recording_audio(_root.RECORDINGS_DIR, self._last_stem, "me")
        them_path = find_recording_audio(
            _root.RECORDINGS_DIR,
            self._last_stem,
            "them",
            me_path.suffix if me_path is not None else "",
        )
        self._last_wavs = {}
        if me_path is not None:
            self._last_wavs["me"] = str(me_path)
        if them_path is not None:
            self._last_wavs["them"] = str(them_path)
        persisted_mode = str(loaded.get("mode") or "")
        if persisted_mode in {"call", "room", "online"}:
            # The sidecar mode is the recorded fact; the file-shape inference
            # below stays as the legacy fallback for meetings saved before it.
            self._last_mode = persisted_mode
        elif "me" in self._last_wavs and "them" in self._last_wavs:
            # Online meetings have the same two source tracks as Call, but
            # their remote turns retain speaker_id values. Use that persisted
            # shape when reopening a legacy meeting with no stored mode.
            self._last_mode = (
                "online"
                if any(getattr(segment, "speaker_id", None) for segment in segments)
                else "call"
            )
        elif "me" in self._last_wavs:
            self._last_mode = "room"
        if self._last_mode == "room" or any(
            getattr(segment, "speaker_id", None) for segment in segments
        ):
            self._ensure_speaker_ids(segments)
            self._meeting_speaker_names = {
                loaded_stem: self._speaker_name_map(segments)
            }        # Reloaded meetings default to diarization-on retry; the imported-audio
        # no-split choice is not persisted to the transcript schema.
        self._last_with_diarization = True
        # The sidebar's Meeting details fields now edit the *saved* meeting:
        # prefill them with the persisted title and (Call mode only) the frozen
        # "them" display name, and mark the context as loaded so the frontend
        # routes changes straight back into this meeting.
        from output import load_meeting_title

        self._put(
            "meeting_context",
            {
                "meeting_glossary": [],
                "them_name": self._call_them_name(segments),
                "meeting_title": load_meeting_title(loaded_stem),
                "loaded": True,
                "mode": self._last_mode,
            },
        )

        meeting = next(
            (
                item for item in self._meeting_history()
                if item.get("stem") == self._last_stem
            ),
            {
                "stem": self._last_stem,
                "saved_at": loaded["saved_at"],
                "segment_count": len(segments),
                "duration": max((segment.end for segment in segments), default=0),
                "excerpt": "",
                "has_analysis": self._last_analysis is not None,
            },
        )
        # Send the real capture mode (call/room/online), inferred just above
        # from the saved source tracks, so the right-sidebar meta never renders
        # a literal "mode.saved" i18n key.
        self._put("done", (
            self._last_stem,
            self._segment_payload(segments),
            self._last_mode,
            {
                "draft": bool(loaded.get("draft", False)),
                "finalizing": False,
                "quality": self._last_transcript_quality,
                "remote_speakers_combined": (
                    self._last_remote_speakers_combined
                ),
                "refresh": bool(refresh),
            },
        ))
        self._put("transcript_quality", self._last_transcript_quality)
        self._put("transcript_draft", bool(loaded.get("draft", False)))
        self._put("has_wav", bool(self._last_wavs))
        self._put("capture_warning", "")
        self._put("transcription_warning", "")
        self._put("meeting_loaded", {**meeting, "refresh": True} if refresh else meeting)
        self._put("status", msg("status.openedMeeting", stem=self._last_stem))
        # Restore the read-only interview session for this meeting. A missing
        # sidecar resets the viewing state (prep config untouched); a
        # malformed one warns and still leaves the transcript open.
        self._interview_ensure()
        with self._interview_lock:
            self._interview_restore_for_stem(loaded_stem)
        return {"ok": True, "meeting": meeting}

    def delete_meeting(self, stem: str) -> dict:
        """Delete all saved output files for a meeting."""
        refusal = self._admission_refusal(Action.DELETE_MEETING, stem)
        if refusal is not None:
            return refusal
        try:
            from output import delete_saved_meeting, load_folder_record

            folder_record = load_folder_record(stem)
            # Drop pending trace lines (waiting for an in-flight append) so
            # the deleted meeting's ``.interview.trace.jsonl`` never reappears.
            self._interview_trace_forget(stem)
            with self._transcribe_state_lock:
                with self._output_guard():
                    deleted = delete_saved_meeting(stem)
                current = self._last_stem == stem
                if current:
                    self._content_gen += 1
                    with self._gen_lock:
                        self._gen += 1
                    self._last_segments = []
                    self._last_segments_raw = []
                    self._meeting_speaker_names = {}
                    self._loaded_stem = None
                    self._last_transcript_is_draft = False
                    self._transcript_content_dirty = False
                    self._transcript_replaced = False
                    # The deleted meeting must stop being the workspace
                    # entirely (BUG-002a): stale _last_stem/_last_wavs kept
                    # the "Transcribe" button and the audio player alive for
                    # a meeting whose output files no longer exist, and
                    # transcribe_last would have resurrected it on disk.
                    self._last_stem = ""
                    self._last_wavs = {}
                    self._last_mode = ""
        except (OSError, ValueError) as exc:
            return {"ok": False, "error": msg("error.unexpected", message=str(exc))}
        # The sidecar leaves with the meeting (``output`` also deletes
        # ``.interview.json``); the RAM session drops only after that success.
        self._interview_discard_for_deleted(stem)
        self._share_forget(stem, folder_record)
        if current:
            self._has_transcript = False
            self._last_analysis = None
            self._analysis_state = "idle"
            self._analysis_error = ""
            self._analysis_saved = False
            self._question_state = "idle"
            self._question_error = ""
            self._question_history = []
            self._put("done", (stem, [], "saved"))
            self._put("has_transcript", False)
            self._put("has_wav", False)
            self._put("analysis_done", None)
            self._put("analysis_saved", False)
            self._put("analysis_job", bool(getattr(self, "_analyzing", False)))
            self._put("analysis_state", "idle")
            self._put("question_reset", None)
        self._emit_meeting_history()
        return {"ok": True, "deleted": deleted}

    def rename_meeting(self, stem: str, title: str) -> dict:
        """Set or clear a user-friendly title for a saved meeting."""
        refusal = self._admission_refusal(Action.RENAME_MEETING, stem)
        if refusal is not None:
            return refusal
        try:
            from output import save_meeting_title

            with self._transcribe_state_lock:
                save_meeting_title(stem, title)
                if (
                    stem == getattr(self, "_loaded_stem", None)
                    and self._loaded_meeting_active()
                ):
                    self._put(
                        "meeting_context", self._loaded_meeting_context_payload()
                    )
        except (OSError, ValueError) as exc:
            return {"ok": False, "error": msg("error.unexpected", message=str(exc))}
        self._emit_meeting_history()
        return {"ok": True, "title": title.strip()}

    def export_meeting(self, stem: str) -> dict:
        """Export the current RAM workspace, or a different saved meeting."""
        if (not self._admit(Action.EXPORT_MEETING).ok):
            return {"ok": False, "error": msg("error.waitCurrentOp")}
        try:
            from output import export_markdown

            meeting_override = None
            with self._transcribe_state_lock:
                if stem == getattr(self, "_last_stem", ""):
                    title = (
                        self._loaded_meeting_context_payload()["meeting_title"]
                        if self._loaded_meeting_active()
                        else getattr(self, "_meeting_title", "")
                    )
                    meeting_override = {
                        "segments": copy.deepcopy(getattr(self, "_last_segments", [])),
                        "analysis": copy.deepcopy(getattr(self, "_last_analysis", None)),
                        "qa_history": copy.deepcopy(getattr(self, "_question_history", [])),
                        "title": title,
                    }
            interview_lock = getattr(self, "_interview_lock", None)
            if meeting_override is not None and interview_lock is not None:
                with interview_lock:
                    if stem == getattr(self, "_interview_stem", ""):
                        meeting_override["interview"] = {
                            "history": copy.deepcopy(getattr(self, "_interview_history", []))
                        }
            with self._output_guard():
                path = export_markdown(
                    stem,
                    meeting_override=meeting_override,
                )
        except (OSError, ValueError) as exc:
            return {"ok": False, "error": msg("error.unexpected", message=str(exc))}
        return {"ok": True, "path": str(path)}

    def clear_recordings(self, max_age_days: Optional[int] = None) -> dict:
        """Delete source audio only; completed transcript files are untouched.

        Source audio of *draft* meetings (final pass failed, retry pending) is
        never deleted: it is the retry input, so it survives the sweep even
        when its meeting is not the one currently open (REC-005). ``draft``
        transcripts keep their audio on purpose at save time.

        ``max_age_days`` narrows the sweep to files whose modification time
        (the moment the recording finished writing) is at least that many days
        old; ``None`` keeps the historic behavior of deleting every
        source-audio file. Invalid ages are rejected outright — falling back
        to "delete everything" on bad input would be dangerous.
        """
        if getattr(self, "_last_transcript_is_draft", False):
            return {"ok": False, "error": msg("error.draftNotFinal")}
        if (not self._admit(Action.CLEAR_RECORDINGS).ok):
            return {
                "ok": False,
                "error": msg("warn.clearUnavailable"),
            }
        cutoff: Optional[float] = None
        if max_age_days is not None:
            try:
                days = int(max_age_days)
            except (TypeError, ValueError):
                return {"ok": False, "error": msg("error.invalidCleanupAge")}
            if days <= 0:
                return {"ok": False, "error": msg("error.invalidCleanupAge")}
            cutoff = time.time() - days * 86400.0
        deleted = 0
        skipped = 0
        protected_drafts = 0
        freed_bytes = 0
        errors = []
        import gui.web_api as _root

        # Prefix match (not exact stem+label) so every channel file of a draft
        # is covered; a coincidental longer stem only over-protects a file,
        # which is the safe direction for a destructive sweep. Scan failures
        # are logged inside and yield an empty set — same tolerance as the
        # history listing.
        from output import list_draft_stems

        protected_stems = set(list_draft_stems(_root.OUTPUT_DIR))
        protected_stems.update(job["stem"] for job in self._recording_saves_snapshot())
        try:
            from audio.io import source_audio_files

            paths = source_audio_files(_root.RECORDINGS_DIR)
        except OSError as exc:
            log.warning("recordings cleanup scan failed: %s", exc)
            return {
                "ok": False,
                "error": msg("error.folderReadFailed", message=str(exc)),
            }
        for path in paths:
            if any(path.name.startswith(f"{stem}_") for stem in protected_stems):
                protected_drafts += 1
                continue
            try:
                stat = path.stat()
                size = stat.st_size
                mtime = stat.st_mtime
            except OSError:
                if cutoff is not None:
                    # Unknown age: never guess with a scoped deletion.
                    skipped += 1
                    continue
                size = 0
                mtime = 0.0
            if cutoff is not None and mtime >= cutoff:
                skipped += 1
                continue
            try:
                path.unlink()
                deleted += 1
                freed_bytes += size
            except OSError as exc:
                log.warning("recording cleanup failed for %s: %s", path, exc)
                errors.append(path.name)
        self._last_wavs = {
            key: value for key, value in self._last_wavs.items()
            if Path(value).exists()
        }
        storage = _root._recordings_storage_state()
        self._put("has_wav", bool(self._last_wavs))
        self._put("storage", storage)
        result = {
            "ok": not errors,
            "deleted": deleted,
            "skipped": skipped,
            "protected_drafts": protected_drafts,
            "freed_bytes": freed_bytes,
            "storage": storage,
        }
        if errors:
            result["error"] = msg("error.deleteFailed", names=", ".join(errors))
        return result

    def copy_saved_meeting(self, stem: str) -> dict:
        """Copy a saved transcript without sending its full text over the bridge."""
        import gui.web_api as _root  # clipboard is patchable on the root module

        try:
            from output import load_saved_meeting
            from transcribe.types import segment_speaker_label

            segments = load_saved_meeting(stem)["segments"]
            lines = []
            for segment in segments:
                seconds = max(0, int(segment.start))
                hours, remainder = divmod(seconds, 3600)
                minutes, seconds = divmod(remainder, 60)
                label = segment_speaker_label(segment)
                lines.append(
                    f"[{hours:02d}:{minutes:02d}:{seconds:02d}] "
                    f"{label}: {segment.text}"
                )
            _root._set_clipboard("\n".join(lines))
        except Exception as exc:  # noqa: BLE001
            log.warning("copy saved meeting failed: %s", exc)
            return {"ok": False, "error": msg("error.copyFailed", message=str(exc))}
        return {"ok": True}

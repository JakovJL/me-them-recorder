# Audit 8 — data loss and recovery

Scope: capture, Stop/final drain, retry sources, audio formats, transcript and
analysis persistence, delete/cleanup, disk-full behavior, corruption, and
close/tray recovery.

## Findings

### P1 — Late final-drain window is missing from the live draft

Locations: `gui/web_api.py:2384-2422`, `2507-2527`, `2261-2266`.

If the live worker is still inside inference after the two-second Stop grace,
the bridge harvests `_live_segments` before the worker appends the late final
window. The saved source audio is still present and the full post-stop pass can
recover it, so this is live-draft/UX loss rather than source-audio loss.

Suggested fix: signal final-drain completion and harvest once more after the
worker exits, or make the stop path own a synchronized final segment buffer.

Suggested test: block `transcribe_live_chunk`, stop, release it after the grace,
and assert the late segment reaches the draft passed to final transcription.

### P2 — Failed second-track save destroys the retry path

Locations: `audio/io.py:168-192`, `gui/web_api.py:2271-2277`, `2285`.

If one track saves and the second track fails (for example disk full), the
completed first track is deleted and `_last_wavs` is cleared. The user cannot
retry or recover the surviving source audio.

Suggested fix: preserve completed tracks, expose partial paths, and retain a
retry handle instead of unlinking all progress.

Suggested tests: partial `save_session` failure preserves the first file;
`stop_recording` retains retryable paths after a save error.

### P2 — Token deletion is not crash-atomic

Location: `credentials.py:109-118`.

`delete_token` rewrites `.env` in place. A crash during the rewrite can truncate
all credentials. Settings already uses temporary-file plus replace semantics.

Suggested fix: write a temporary `.env` and replace atomically; test that a
failed replace leaves the original file intact.

### P2 — Q&A history is memory-only

Locations: `gui/web_api.py:3405-3409`, `3319-3433`, `3261-3277`.

Completed transcript answers disappear on close/reload or meeting switch. They
are not included in `.analysis.json` or `.summary.md`.

Suggested fix: deliberately extend the analysis schema with a `questions` list
and restore it when loading a saved meeting. This is a product/schema decision,
not a silent compatibility patch.

### P2 — Room diarization failure is silently unlabeled

Locations: `transcribe/pipeline.py:144-145`, `gui/web_api.py:2726-2734`.

If diarization fails, the transcript can be saved with unknown speakers and no
visible warning. The exact legacy worker response shape still needs a targeted
v1 test, but the failure presentation is insufficient.

Suggested fix: mark the meeting as unlabeled and show a localized warning while
retaining the transcript and retry sources.

### P3 — Renaming a meeting does not update saved text labels

Locations: `gui/web_api.py:2989-2998`, `output.py:163-178`.

The title is stored in metadata, while an already-written `.txt` can retain the
old display labels. This is UX inconsistency rather than loss of source data.

## Verified safe areas

- Atomic source-audio writes and cleanup of incomplete `.part` files.
- Transcript output deletes source audio only after successful writes.
- Corrupt saved JSON is rejected/skipped rather than trusted.
- Storage migration avoids overwriting existing destination data.
- Cleanup removes source audio without deleting transcripts.
- Close/tray attempts to save an active recording before shutdown.
- Retry preserves sources after a failed final transcription.
- Background analysis autosave and stale live-event filtering.
- Worker `.npy` temporary cleanup.
- Settings persistence rollback for failed device changes.

## Suggested order

1. Final-drain draft harvest.
2. Preserve retryable audio after partial save failure.
3. Atomic `.env` writes.
4. Deliberate Q&A persistence design.
5. Visible diarization-failure state.
6. Meeting-title propagation to saved text.

No files were modified by the audit.

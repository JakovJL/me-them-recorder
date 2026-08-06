# Audit 12 — bridge and state machine

Scope: JS→Python bridge methods, event payloads, frontend stores, recording
states, stale generations, meeting switching, background analysis/Q&A, tray,
close confirmation, and error recovery.

## Findings

### P1 — Late live final-drain segments are dropped from the draft

Locations: `gui/web_api.py:2261-2266`, `2507-2527`, `2348-2422`.

The Stop path harvests `_live_segments` after the two-second join grace, while
the in-flight worker may append the final window later. Source audio survives
and the full pass can recover it, but the visible draft misses the late window.

Suggested test: block `transcribe_live_chunk`, stop, release after grace, and
assert the late segment reaches `draft_segments`.

### P1 — Partial second-track save deletes the surviving first track

Locations: `audio/io.py:168-192`, `gui/web_api.py:2271-2285`.

On a second-track write failure, completed files are unlinked and `_last_wavs`
becomes empty. This destroys the retry path for a surviving channel.

Suggested fix/test: preserve completed paths and make them retryable.

### P1 — Room+Groq diarization failure looks like successful unlabeled output

Locations: `transcribe/pipeline.py:144-145`, `gui/web_api.py:2726-2734`,
`local_runtime_client.py:317-320`.

Diarization errors are caught and logged but no warning/state reaches the user.
Potential v1 response-shape compatibility should also accept both top-level and
wrapped `turns` forms.

### P2 — Stale `exit_confirm_pending` can suppress a later close prompt

Locations: `gui/tray.py:96-118`, `gui/web_api.py:3638-3647`, `3606-3618`.

The audit claims that after Keep working, a second native close while analysis
is still active can be treated as already prompted and proceed without a fresh
confirmation. This needs a focused event-sequence test.

### P2 — Event purge can drop queued `has_wav`

Locations: `gui/web_api.py:2617-2628`, `2224-2322`.

The transcription-start purge keeps only control events. A queued `has_wav` or
related state event may be discarded, leaving the frontend without its retry
source-audio action.

Suggested test: queue `has_wav` alongside transcription events and assert it
survives the purge or is re-emitted.

### P2 — Q&A history is memory-only

Locations: `gui/web_api.py:3405-3409`, `3319-3433`, `load_meeting` around
`2833-2956`.

Questions disappear on meeting switch/reload. Persisting them requires an
explicit analysis-schema/product decision.

### P3 — Locked setters silently diverge frontend and backend state

Locations: `gui/web_api.py:1526-1536`, `1797-1841`,
`frontend/src/components/Sidebar.svelte:68-70`.

When configuration is locked, some setters return `None` rather than a
structured error. Optimistic frontend state can therefore display a model or
setting the backend did not apply.

Suggested fix: return a structured `settingsLocked` error and roll back the
optimistic store.

### P3 — Engine operation locks retain replaced engines

Locations: `transcribe/engine_pool.py:34-35`, `80-100`.

Repeated model switches can keep old engines reachable through the lock table.

### P3 — Stale worker response kills a healthy worker

Location: `local_runtime_client.py:216-220`.

A stale response ID is treated as fatal. The current test encodes this behavior,
but a stale-then-current ordering test should decide whether it is intended.

## Protected areas

- Stop idempotency and save→transcribe ordering.
- Generation guards and stale analysis publication.
- Retry after final transcription failure.
- Tray hide/restore and explicit Exit flow.
- Frontend optimistic Stop rollback.
- Capture warning normalization and current bridge method/event coverage.

## Suggested order

1. Late final-drain harvest.
2. Preserve source track after partial save failure.
3. Visible diarization failure.
4. Exit-confirm event sequence.
5. Preserve/re-emit `has_wav` during event purge.
6. Decide Q&A persistence.
7. Engine lock cleanup and stale response handling.
8. Structured errors for locked setters.

No files were modified by the audit.

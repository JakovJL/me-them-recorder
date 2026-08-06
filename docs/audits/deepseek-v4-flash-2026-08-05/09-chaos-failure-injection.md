# Audit 9 — chaos and failure injection

Scope: network failures, malformed/corrupt runtime files, worker death/hang,
close during Stop, disk-full writes, device disappearance, settings failures,
and runtime switching during recording.

## Confirmed findings

### P1 — Failed in-app update leaves `installing` stuck

Location: `gui/web_api.py:1291-1307`.

Setup is launched without observing its exit code, while state is already
marked installing. A failed Setup can therefore leave the next launch in a
permanent non-retryable state.

### P1 — Room diarization failure silently saves an unlabeled transcript

Locations: `transcribe/pipeline.py:144-145`,
`local_runtime_client.py:317-319`, `gui/web_api.py:2726-2734`.

A diarization exception is logged/caught and the transcript can continue with
unknown speakers and no user-visible warning. The exact legacy v1 response
shape needs a targeted test, but the silent data-quality failure is real.

### P1 — Close can block on an in-flight runtime call

Locations: `gui/web_api.py:3694-3706`, `local_runtime_client.py:322-339`.

`shutdown()` waits while holding the same lock used by requests that may wait
up to the worker response timeout. Close should have a bounded path.

### P2 — Partial second-track save deletes the surviving first track

Locations: `audio/io.py:168-192`, `gui/web_api.py:2285`.

Disk-full/error on one Call track removes completed tracks and clears retry
paths, permanently losing a surviving source channel.

### P2 — Late final-drain window is absent from the live draft

Locations: `gui/web_api.py:2264-2266`, `2384-2422`, `2507-2527`.

The bridge can harvest before an in-flight live window finishes. Full source
audio remains available, so this is draft loss rather than source loss.

### P2 — Worker EOF leaves live transcription stopped without recovery

Locations: `local_runtime_client.py:207-211`, `gui/web_api.py:2396-2405`.

The client clears its process after EOF, but the live loop exits instead of
restarting on a later cadence. The engine lock retention on cache replacement
is also repeated from the earlier audit.

### P2 — `.env` token deletion is not atomic

Location: `credentials.py:109-118`.

A crash/disk-full during in-place rewrite can truncate all credentials.

### P2 — Current-version `.part` is deleted during cleanup

Location: `updater.py:375-393`.

Restarting after an interrupted current-version update loses the resume point.

### P2 — Transcript/analysis files are written directly, not atomically

Locations: `output.py:203-247`, `327-331`.

A crash/disk-full during direct `.json`/`.txt`/analysis writes can leave a
truncated file that disappears from history as corrupt, although source audio
survives in the normal output path.

### P3 — Runtime replacement can overlap a running worker

Locations: `runtime_manager.py:697-706`, configuration guard in
`gui/web_api.py:1355-1363`.

Recording configuration may be locked while a live/prewarm worker remains
active, allowing Windows file-lock/swap failures and stale backup directories.

## Verified safe or intentionally handled

- Network retry and bounded timeouts across updater, analysis, credentials,
  Groq, and fallback probing.
- Runtime index/part checks, staging, traversal rejection, and cleanup; the
  earlier variant-collision claim is withdrawn because asset names are
  variant-specific.
- App close during Stop saves source WAVs before returning.
- Device disappearance and settings persistence rollback.
- Analysis autosave on close and stale live-event filtering.
- Source audio is not deleted when transcript output fails.

## Suggested order

1. Update Setup exit-code handling.
2. Diarization shape compatibility plus visible warning.
3. Non-blocking runtime shutdown.
4. Preserve surviving audio after partial save failure.
5. Re-harvest late final-drain segments.
6. Engine-pool cleanup and worker restart after EOF.
7. Atomic `.env` writes.
8. Preserve current update partials.
9. Atomic transcript/analysis writes.
10. Defer runtime replacement while a worker runs.

No files were modified by the audit.

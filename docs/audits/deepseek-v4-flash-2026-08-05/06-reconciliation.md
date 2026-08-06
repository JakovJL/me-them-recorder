# Audit 6 — reconciliation and triage

Scope: all previous reports re-checked against `main@51338a3`, current source,
and existing tests. This report supersedes severity labels from the hostile
audits where the source contradicted them.

## Top confirmed items

1. **P1 — In-app update from a custom directory**
   - `gui/web_api.py:1291-1299`, `packaging/installer.iss:20-21,66`.
   - The update path does not prove that Setup will use the current executable's
     directory. A custom/portable installation can result in a duplicate
     default-directory installation.
   - Fix: pass a verified `/DIR=` for the frozen executable; add a custom-dir
     update smoke/test.

2. **P1 — Failed Setup leaves update state stuck at installing**
   - `gui/web_api.py:1285-1318`.
   - Setup is launched without waiting for its exit code; failed installation
     does not restore a retryable state.
   - Fix: monitor Setup, restore `error`/`available` on non-zero exit, and test
     both failure and success paths.

3. **P2 — Current-version `.part` is deleted on restart**
   - `updater.py:375-393`; the existing updater test encodes this behavior.
   - This defeats resumable update downloads after restarting the app.
   - Fix: delete only strictly older partials and preserve the current version.

4. **P1/P2 — Room + Groq diarization response-shape failure**
   - `local_runtime_client.py:228,316-320`, `transcribe/pipeline.py:144`.
   - The silent unlabeled-transcript failure mode is real, although the exact
     legacy worker payload shape still needs a targeted test.
   - Fix: accept both top-level and wrapped `turns`, and add v1 response tests.

5. **P2 — Stale worker response kills a healthy worker**
   - `local_runtime_client.py:216-220`; current tests expect the kill behavior.
   - A stale completed response is treated as fatal rather than discarded.
   - Fix: discard stale IDs and test stale-then-current response ordering.

6. **P2 — Operation locks retain replaced engines**
   - `engine_pool.py:35` and cache replacement path.
   - `clear_engine_cache()` clears the table, but ordinary replacement can keep
     old engines reachable and retain VRAM.
   - Fix: remove the old lock on cache replacement or key locks by cache key.

7. **P2 — Runtime shutdown can block close**
   - `local_runtime_client.py:322-339`.
   - Shutdown waits while holding the same lock as a request that may run for
     the full timeout.
   - Fix: snapshot the process and wait/terminate outside the request lock.

8. **P2 — Runtime fallback is reported as fully installed**
   - `runtime_manager.py:372-395`.
   - Legacy fallback can set `installed=true` even when the resolved device's
     current runtime is absent, suppressing the setup plan.
   - Fix: expose fallback state and make installed reflect device matching.

9. **P2 — Installer smoke has no Setup timeout**
   - `tools/build_release.ps1:208-215`, helper `Invoke-GuiProcessChecked`.
   - `Start-Process -Wait` can block the entire release build indefinitely.
   - Fix: use a bounded `WaitForExit` and terminate with diagnostics.

10. **P2 — Inactive runtimes are not automatically reclaimed**
    - `runtime_manager.py:821-839`.
    - Device switching can leave both large CUDA and CPU runtimes on disk.
    - Fix: call cleanup after successful active-device installation and expose
      the reclaimed size.

## Needs targeted Windows/process tests

- Live Stop race and late final-drain harvesting.
- Runtime directory replacement while a worker EXE is running.
- Worker EOF/orphan process behavior after a broken parent pipe.
- Double launch when Setup runs over a tray-hidden application.

## Not confirmed / corrected from earlier reports

- **CUDA/CPU `.part` collision:** not confirmed; current asset names include the
  variant (`cu121-v3` vs `cpu-v3`).
- **Legacy protocol mismatch:** not confirmed as described; supported protocol
  membership and capability checks already exist, though exact manifest-vs-ping
  matching could still be made clearer.
- **CPU `compute_type`:** not a defect; the worker correctly selects CPU `int8`.
- **Multipart boundary `readinto`:** no real trigger with the current local
  part-file reader.
- **Checksum design gap:** per-file hashes would harden post-install tamper
  detection, but the archive hash already protects the downloaded payload; it
  is a follow-up design item, not an immediate P1.

## Implementation order suggested by the triage

1. Failed Setup state recovery.
2. Custom-directory update path.
3. Preserve current-version update partials.
4. Stale-response handling in the runtime client.
5. Non-blocking runtime shutdown.
6. Room diarization response compatibility.
7. Engine lock cleanup.
8. Fallback-aware runtime snapshot.
9. Locked-backup handling and inactive-runtime cleanup.
10. Installer timeout and documentation test-command correction.

No files were modified by the model.

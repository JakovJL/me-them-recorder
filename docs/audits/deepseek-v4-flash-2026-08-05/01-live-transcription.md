# Audit 1 — live transcription and local inference

Scope: live transcription, Stop/final drain, engine pool, runtime client and
worker protocol, stale events, process shutdown, races, and data loss.

## Findings

### P1 — Room + Groq can lose diarization labels with preserved `cu121-v1`

Location: `local_runtime_client.py:316-320`, `transcribe/pipeline.py:144-145`.

The audit claims that `diarize()` expects a top-level `turns` list while the
client response normalization wraps the result under `value`. The resulting
error is caught and the Room transcript may be saved with every speaker as
`unknown`, making the failure look like a successful unlabeled transcript.

Suggested verification: fake the v1 worker response with `result.turns` and
assert that `RuntimeWorkerClient.diarize()` returns a `SpeakerTurn` list.

### P2 — Interleaved worker responses may kill a healthy worker

Location: `local_runtime_client.py:216-220`.

The audit claims that a stale response in the output queue is treated as a
protocol failure and aborts the process. This could discard the final live
draft when Stop or shutdown races a live inference response.

Suggested verification: queue a stale response followed by the requested
response and assert that the requested response is consumed without killing
the worker.

### P3 — Engine operation lock table may retain evicted engines

Location: `engine_pool.py:71-88`.

`_operation_locks` is keyed by `id(engine)`. The audit claims that cache
eviction does not remove old entries, keeping engines reachable and causing
unbounded memory/VRAM retention after repeated model switches.

Suggested verification: create an engine, use the operation lock, clear the
cache, and assert that the lock table no longer retains the engine.

### P4 — Live Stop can race event cleanup and draft harvesting

Locations: `gui/web_api.py:2417-2422`, `2507-2527`, `2283-2285`.

The audit claims that the worker thread and bridge thread mutate
`_live_stop_event`/`_live_thread` without synchronization. A late worker exit
could clear the event while the bridge is stopping, or append segments after
the draft has already been harvested.

Suggested verification: block `_live_drain_once`, call Stop, let the worker
finish after the grace period, and assert no `AttributeError` and no missed
final segments.

### P5 — WhisperX options mutation may race prewarm

Location: `transcribe/whisperx_engine.py:232-251`, `_ensure_model:112-145`.

The audit claims that `_model.options` is temporarily replaced for
`initial_prompt` while prewarm can bypass the operation lock. A concurrent
prewarm could therefore observe or change the wrong options.

Suggested verification: run prompt-bearing transcription and prewarm
concurrently with a hook that records the options observed by the model.

### P6 — Runtime directory replacement can overlap a running worker

Location: `runtime_manager.py:697-706`, setup flow in `gui/web_api.py:753`.

The audit claims that replacing a runtime directory while its worker EXE is
running is not a safe operation on Windows and can leave a partially swapped
or stale backup directory.

Suggested verification: simulate a live worker while installing a runtime and
assert that installation is refused or deferred without touching the active
runtime.

### P7 — Runtime shutdown can block close behind a long request

Location: `local_runtime_client.py:322-339`, `_start:104-160`.

The audit claims `shutdown()` waits while holding the client lock, so a worker
blocked for the full request timeout can block application close.

Suggested verification: fake a non-responding worker and assert shutdown has a
short bounded return time and kills the process.

### P8 — `prepare_close` can wait on the live worker a second time

Locations: `gui/web_api.py:3698-3699`, `2228-2291`.

The audit claims that closing during live inference can leave the worker alive
after the Stop grace, then block runtime shutdown on the same worker lock.

Suggested verification: block an engine call, invoke `prepare_close()`, and
assert bounded completion with no background worker left behind.

### P9 — Worker EOF/termination handling may leave orphaned processes

Location: `local_runtime_worker.py:119-133`.

The audit claims that a broken stdin pipe or parent crash is not handled
promptly on Windows, allowing the worker to retain model memory and making a
later client reuse unreliable process state.

Suggested verification: close the client pipe during inference and assert the
worker exits and the next client start creates a fresh process.

## Status

These are model-generated candidates. No production fix was applied.

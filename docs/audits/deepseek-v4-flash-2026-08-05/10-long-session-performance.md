# Audit 10 — long-session performance and resources

Scope: 4–8 hour meetings, RAM/VRAM, model switches, worker lifetime, temp
files, logs, history refresh, large transcripts, analysis, and close cycles.

## Findings

### P0 — Capture chunks accumulate in RAM for the entire meeting

Locations: `audio/capture.py:83`, `186-208`, `audio/io.py:113-140`,
`254-256`, `gui/web_api.py:2393`.

Every audio block is copied into an unbounded chunk list and remains there
until Stop. A 4–8 hour meeting can consume multiple GB of RAM plus Python
object overhead, followed by a large synchronous write at Stop. Live drain
advances indices but does not discard old chunks.

Suggested fix: stream to a `.part` audio file during capture, or spill old
chunks after each successful live drain while retaining enough metadata for
the final save.

Suggested test: simulate many minutes of chunks and assert bounded memory/chunk
count while final output remains byte-equivalent.

### P1 — Engine pool can retain every model ever selected

Locations: `transcribe/engine_pool.py:34-35`, `80-100`,
`gui/web_api.py:1535-1536`, `3694-3712`,
`local_runtime_worker.py:16,25-39`, `transcribe/whisperx_engine.py:117`.

Repeated model/device switches can leave multiple WhisperX engines, locks, and
alignment models resident. The app close path does not call the cache clear
path, so VRAM may remain allocated until process exit.

Suggested fix: evict old local engines on replacement, prune operation locks,
and explicitly release/clear caches during shutdown. Keep only a deliberate
bounded cache if warm switching is required.

Suggested test: warm small, medium, and large sequentially; assert the cache
and lock table obey the intended bound.

### P1 — Live partial events reserialize the full accumulated transcript

Locations: `gui/web_api.py:2494-2504`, `415`, `2489`, and LivePanel rendering.

Every live cadence event sends all prior segments again. Across hundreds of
windows, bridge bytes and frontend work grow quadratically, increasing latency
and event backlog.

Suggested fix: send only newly added segments for `partial` events and retain
the complete list only for final harvest.

Suggested test: assert each partial payload is bounded by the new delta rather
than total meeting length.

### P2 — Fixed 300-second response timeout can kill a healthy quiet worker

Location: `local_runtime_client.py:199-206`, timeout constant around `:28`.

A long local inference with no output line for five minutes can be killed even
though it is still working. Progress events should refresh an idle deadline or
the deadline should apply to the whole request with a clear expected maximum.

Suggested test: fake progress every 100 seconds for six minutes and assert the
request completes without killing the worker.

### P2 — Broken pipe/abnormal worker exit can orphan or duplicate workers

Locations: `local_runtime_client.py:194-196`, `85-94`, `337-339`, `128-142`.

Some broken-pipe/termination paths clear the client handle without proving the
old process is dead, while reader queues/threads are unbounded. A subsequent
request can start another worker while an old process still owns model memory.

Suggested fix: kill/escalate deterministically, use a Windows Job Object with
kill-on-close where possible, and bound/join reader lifecycle.

Suggested test: simulate broken pipe and hung worker; assert exactly one live
worker remains and shutdown is bounded.

### P2 — Full transcript copies and history reparsing scale poorly

Locations: `gui/web_api.py:2737-2740`, `2947-2951`, `3581-3584`,
`3045`, `3305-3306`, `output.py:112-145`, `242-245`.

Done/load/remap events and analysis/Q&A jobs repeatedly copy full segment lists;
history refresh reparses every saved meeting's full JSON. Large histories can
stall the bridge and increase memory peaks.

Suggested fix: maintain lightweight meeting indexes, cache transcript chunks by
content generation, and send deltas where possible.

### P2 — Long analysis can exceed context and take many serial requests

Locations: `analysis/core.py:798-851`, `823-841`, `21`, `690`,
`openrouter.py:153`, `custom_api.py:192`.

An 8-hour meeting can create many sequential requests and a merge containing
all part JSONs. Retry timeouts multiply total latency and merge input may exceed
provider context limits.

Suggested fix: bounded parallel part calls, hierarchical merge, and model-aware
context limits.

### P3 — Several cleanup paths can accumulate disk usage

Locations: `model_manager.py:478-499`, `runtime_manager.py:821-839`,
`gui/web_api.py:3435-3484`, `audio/io.py:196-200`, `output.py:152-157`,
`updater.py:375-393`, `config.py:242-244`.

Candidates include model `.part` files after failures, inactive runtimes,
stem-blind recording cleanup, unknown sidecars, retained Setup files, and a
storage limit that warns rather than enforces. Each needs a focused test before
changing behavior.

## Verified safe/bounded areas

- Q&A history is capped at 50.
- Event polling drains stale events.
- Clock/tray/session lifecycle has one owner per cycle.
- Groq retries and silence fill are bounded.
- `.npy` files clean up on ordinary success/error paths.
- Pause does not continue accumulating audio.

## Suggested order

1. Bound or stream capture chunks.
2. Bound engine/cache lifetime and shutdown release.
3. Change live partial events to deltas.
4. Improve worker timeout and process ownership.
5. Reduce transcript/history copying.
6. Bound long analysis merge/request count.
7. Close the cleanup gaps one by one.

No files were modified by the audit.

# Rust audio capture and recoverable spool

Status: opt-in prototype implemented and automatically tested; physical-device
acceptance pending. Results: `docs/testing/2026-12-12-rust-audio-capture.md`.

Requirements: REC-001, REC-003, REC-004, CAP-001, TRN-003, TRN-005,
NFR-001, INT-013, MEET-004. Branch: `codex/rust-audio-capture`,
merged on 2026-12-24 (alpha.406).

## Scope

Introduce an explicitly selected Windows Rust audio worker. Keep the existing
Python capture as the default until physical acceptance. Preserve the Svelte
bridge, inference runtimes, transcript formats and source-audio codecs. Tauri
is a separate future experiment, not part of this change.

`ME_THEM_AUDIO_BACKEND=rust` selects the worker; an unavailable worker or an
unresolved device refuses Start with the existing error surface. Never switch
backends, or devices chosen by name, silently; the automatic choices follow
Windows (BUG-100, BUG-114). Interview with material saving disabled retains
the Python RAM-only path and creates no spool.

## Ownership and data flow

One worker belongs to one recording. It owns WASAPI capture threads, a shared
pause-excluded clock and a bounded disk-writer queue. Python sends lifecycle
commands over a versioned JSON-lines control channel. PCM never passes through
JSON: the worker appends mono PCM16 and fixed-size timestamp/index records to
`recordings/.capture/<unique-id>/`; Python reads bounded windows from these
files for the existing live coordinator and streams them into the existing
Opus/FLAC/WAV writer after Stop. Neither audio nor its complete index is kept
in a growing Python list.

Capture threads do not write files or wait for the UI. The writer queue is
bounded by unsaved audio bytes (64 MiB, minutes of stall headroom), not by
packet count. Queue exhaustion and
write failure stop admission of new audio, preserve the committed prefix and
surface an error; they never silently claim a complete capture. A device error
on one stream is different: that stream is marked failed and reported while the
other keeps recording. A microphone that failed is opened again and the outputs
are found again, so a lost device does not end the recording.
Retrying final
encoding preserves the spool. Normal saving uses the existing `.part` and
same-directory atomic rename. The spool is retained until explicit cleanup;
no background deletion is introduced in the experimental phase.

## Why this boundary first

| Candidate | Evidence and priority |
|---|---|
| Capture ownership and continuous spool | Python `CapturedStream.chunks` retains every sample block until final save. Moving capture and bounded persistence together removes that recording-length memory growth and gives crash recovery. First priority; real-device loss still needs diagnosis. |
| Resampling and audio windows | Stateful device-rate conversion belongs beside native capture. The existing bounded NumPy live-window path remains; moving more DSP requires a measured CPU benefit. |
| Live-runtime transport | Existing JSON/base64 serialization measured about 0.075 ms per 320-ms frame, about 0.47 ms per second for two streams. This local microbenchmark does not justify replacing the inference protocol first. |
| Speech inference | Inference already runs in native transcribe.cpp or Torch/CTranslate2 runtimes. Capture migration does not establish faster recognition or lower model memory. |
| GUI, history and provider transports | No measured bottleneck justifies a Rust rewrite here. Changing the desktop shell is a separate compatibility and packaging project. Its benefit is **не проверено**. |

The three-hour synthetic spool probe demonstrates bounded worker/reader
memory, not successful physical capture. Two real microphone tests exposed
loss even with 200-ms buffering; the language change alone does not solve it.

## Timeline and recovery

Meet's explicit Don't record action stops the worker without flushing unwanted
audio, invalidates late live events and removes only its owned UUID spool after
absolute path checks and reader closure. Deletion errors preserve the stopped
owner for Retry and never claim that the discard completed (MEET-004).

Microphone and loopback remain independent mono tracks. Pause contributes no
recorded time. Real device gaps remain gaps and are restored as silence by
the source writer; callback jitter does not invent silence. System sound is
one track out of every output that plays: its packets are placed by their time
stamps, idle outputs contribute silence, and an output that repeats another one
is left out. Stop first freezes the clock, then closes capture and drains the
writer.
Valid WASAPI position jumps place missing frames at the affected packet
boundary immediately; accumulated arrival-lag resync is a fallback. Packet
position/QPC diagnostics are separate from saved-PCM counters and include
packets deliberately discarded while paused.

The writer writes PCM before its index entry and synchronizes data before
publishing a durable checkpoint. Index entries carry a checksum. A recovery
reader validates bounds, timestamps and checksums, ignores an incomplete tail
and exports only the verified prefix. It never rewrites the original spool.
Parent control-channel EOF stops capture and flushes accepted audio. A forced
worker kill may lose unsynchronized tail data; power-loss durability and
physical device behavior require separate acceptance.

Device selection resolves the existing selection against WASAPI endpoints.
Explicit friendly names must resolve uniquely; ambiguous/unsupported legacy
aliases fail rather than opening an unrelated default microphone. With
automatic system sound the worker follows the outputs itself; a chosen output
is recorded alone.

## Validation gates

- Rust: timeline transitions, resampling, bounded queue failure, spool commit
  ordering/checkpoints, failure handling and malformed control requests.
- Python: actual worker protocol on synthetic input, lazy bounded reads,
  gaps, all three codecs, corrupt/truncated tail recovery, no-save selection,
  command timeout/EOF and current recording/live/Stop regression tests.
- Resource probe: accelerated multi-hour synthetic input, process-tree RSS,
  spool growth and byte/timeline checks. Synthetic evidence is not a physical
  capture or live-latency claim.
- Manual Windows: mic + loopback, pause, idle loopback, output switch,
  Stop/Start, Ghost, parent exit/crash and disk error. Defaults do not change
  before these pass. Release/distribution is not authorized by this plan.

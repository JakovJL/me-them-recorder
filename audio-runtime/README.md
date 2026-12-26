# Experimental Rust audio recorder

Requirements: REC-001, REC-003, REC-004, CAP-001, TRN-003, TRN-005,
NFR-001, INT-013, MEET-004. The default application backend remains Python. This worker
is opt-in pending physical Windows acceptance; it is not part of the published
runtime catalog or release pipeline.

## Build and launch

Use a Windows Rust toolchain (tested compiler: 1.100.1). MSVC needs its C++
build tools; GNU needs a complete MinGW linker/binutils. On this workstation
a SHA-256-verified portable LLVM-MinGW (20261202, UCRT x86-64) is kept under ignored
`build/rust-toolchain/`; the build script discovers it without changing the
machine PATH and selects the matching `stable-x86_64-pc-windows-gnullvm`
toolchain. Install that with `rustup toolchain install
stable-x86_64-pc-windows-gnullvm --profile minimal` when using this portable
configuration. On a shell without Rust on PATH, call
`& "$env:USERPROFILE\.cargo\bin\rustup.exe"` instead of `rustup`.
Do not mix the GNU/MSVCRT standard library with LLVM/UCRT.
Rust dependencies are pinned by `Cargo.toml` and `Cargo.lock`.

From the repository root:

```powershell
.\tools\build_audio_runtime.ps1 -Test
.venv\Scripts\python.exe -m pytest tests/test_audio_spool.py tests/test_audio_runtime.py -q
.venv\Scripts\python.exe tools/audio_runtime_probe.py --seconds 10800
```

Build artifacts live in `build/audio-runtime/`. The resource probe generates
synthetic audio in `build/audio-runtime-probe/`, verifies every sample and
checkpoint, reports child/Python working sets and removes only its own
generated fixture unless `--keep-spool` was supplied. Packets default to 1024
frames; `--packet-frames` can vary their size. It never opens a mic or
render stream. `--devices` enumerates physical endpoints without starting them.

To find out whether Windows itself drops microphone frames (BUG-102), run the
headless probe against real devices; it needs no GUI or model, discards the
audio and appends each run to `build/audio-runtime-probe/mic-gap-history.jsonl`:

```powershell
.venv\Scripts\python.exe tools/mic_gap_probe.py --list
.venv\Scripts\python.exe tools/mic_gap_probe.py --dry-run --output
.venv\Scripts\python.exe tools/mic_gap_probe.py --label "headset, no call" --seconds 120
.venv\Scripts\python.exe tools/mic_gap_probe.py --label "built-in array" --mic "Microphone Array"
.venv\Scripts\python.exe tools/mic_gap_probe.py --label "array, raw, loaded" --mic "Microphone Array" --raw --cpu-load 10
.venv\Scripts\python.exe tools/mic_gap_probe.py --history
```

It reports frames absent between WASAPI device positions, the discontinuity
flags (not a frame count) and the largest packet interval per stream, so runs
under different conditions (another microphone, another USB port, a call
running or not, `--output` for a loopback stream) compare directly. `--raw`
opens the microphone as a raw stream without the endpoint's optional effects,
`--cpu-load N` keeps N busy processes running for the run, and every report
names the effects Windows applied to each stream; the history shows the mode
(`std`, `raw`, `+cpuN`). Only `--list` and `--dry-run` leave every device
closed. The numbers describe what Windows delivered, not why. Device selection
is as strict as in the app: an unknown or ambiguous name fails instead of
picking another device.

To test the app, close its existing instance, then run the prepared helper:

```powershell
.\tools\run_rust_audio.ps1
```

It launches this workspace's source app with the built Release worker and
restores the caller's backend/runtime overrides after the app exits.
The app chooses the microphone's processing mode by the loss it measures
(BUG-110, BACKEND.md `mic_mode.py`). `.\tools\run_rust_audio.ps1 -RawMic`
sets `ME_THEM_AUDIO_MIC_RAW=1` and fixes the raw mode instead. Raw skips the
driver's echo cancellation and noise suppression, so with laptop speakers the
other side may be heard in the "me" track (one recording on the built-in
Intel array showed no such leak; other devices are unchecked). To set the
backend manually instead:

```powershell
$env:ME_THEM_AUDIO_BACKEND = 'rust'
.venv\Scripts\python.exe app.py
```

The override belongs to that PowerShell process. Remove it with
`Remove-Item Env:ME_THEM_AUDIO_BACKEND` before another normal source launch.
`ME_THEM_AUDIO_RUNTIME` can select an explicit executable; otherwise the client
checks a bundled `audio-runtime/MeThemAudio.exe`, then the source Release and
Debug build outputs. A missing executable refuses Start. Nothing downloads at
application startup and the worker sends nothing over the network.

## Current behavior and limits

- Rust owns one recording's WASAPI devices, compact shared clock, bounded
  writer queue and disk spool. Python retains model/provider/business logic.
- Explicit device names must match a unique WASAPI endpoint. The Windows
  Sound Mapper/primary input aliases mean the Windows default microphone.
  Unsupported/ambiguous names fail instead of selecting another device.
- The app keeps the microphone (BUG-114). With an alias it looks up the default
  twice a second and moves to a new one, such as a headset that was plugged in.
  A microphone that failed is opened again at once, then after pauses of 0.5 s
  doubled up to 30 s: the current default for an alias, only the same device
  for a chosen name. Meanwhile the recording goes on, even without other sound.
- A microphone that was idle or in the other processing mode starts with 510 ms
  of digital silence (measured on both microphones of this workstation). A move
  therefore keeps the old stream until the new one hears something, at most a
  second; the hole is 10-26 ms. Only a microphone that failed leaves a longer
  one, and what follows a hole keeps its place in time.
- Both tracks are mono PCM16 at 48 kHz. Device-rate conversion is stateful and
  retains fractional frame counts. Physical quality/timing is not yet accepted.
- WASAPI requests 200 ms of shared-buffer headroom and drains available
  packets on every event. Startup logs report the actual buffer and MMCSS.
  Physical tests at both 20 and 200 ms exposed microphone gaps (BUG-102):
  the Windows audio engine drops whole periods when the driver's processing
  overruns, whichever program reads the microphone.
  Startup also logs the effects Windows applies to each stream (Windows 11
  effects manager). A stream named in `start`'s optional `raw` list is opened
  raw, without the endpoint's optional effects; if Windows refuses the option,
  that stream fails to open, and the effects line shows whether raw took
  effect. Raw is not loss-free by itself: on the built-in Intel array what
  matters is that every program uses the same mode (BUG-110). On battery, next
  to a Chromium call, raw lost 0-0.4 % and the normal mode 4-16 %; next to a
  normal stream raw is the one that causes the loss. On mains power neither
  lost more than 0.4 %.
- System sound is recorded from every output that plays when the output is
  chosen automatically (`follow_outputs`). The worker starts on the default
  output, opens a new default as soon as Windows reports it and any other
  output once its meter moves, and adds them up into the one `them` track. A
  chosen output is recorded alone. An output that failed is opened again when
  it is back: after 0.5 s, doubled up to 30 s, at once after a device change.
  After 3 s without any output the app warns and the microphone goes on.
- Virtual outputs (Krisp, Voicemeeter) repeat the sound of the device behind
  them, and adding both would record an echo. So an output that turns up later
  joins the track once it played 0.3 s that no other output repeated, or half a
  second after a shorter sound; what it played meanwhile is added too. Once a
  second its loudness over the last 2-3 s is compared with the outputs that
  joined before it: a copy (correlation 0.9 and more) is left out, a different
  sound joins even while the others play, which takes 2-3 s.
- The `them` track has no holes. Packets are placed by their WASAPI time
  stamps, and the silence of idle outputs, for which a loopback delivers
  nothing, is written half a second later. So a phrase before the silence is
  recognized without waiting for the next sound, and idle time does not count
  as lost audio: only frames the device reports as dropped, a hole under 50 ms
  or one after a late read do. If the computer slept, both tracks have a hole
  of that length.
- Windows' process loopback ("all programs except one") is not used. It also
  delivers silence and needs no particular output, but it does not hear
  streams of the categories Communications and GameChat: on this workstation a
  test tone there arrived at -139 dB against -57 dB through the output's
  loopback. That fits
  [reports](https://github.com/microsoft/Windows-classic-samples/issues/414)
  of silence instead of call voice from the Teams desktop app.
- Pause excludes time. Genuine microphone gaps remain on the timeline and are
  restored as silence during final encoding. A valid WASAPI device-position
  jump places the missing frames immediately before that packet; it does not
  wait for accumulated callback lag to reach 0.5 s. Callback-arrival resync
  remains a fallback for larger unaccounted gaps.
  This preserves timing but cannot restore absent sound or establish a fix
  for BUG-098's upstream cause.
- Unsaved audio (queued blocks plus blocks kept for a Retry) is bounded by
  64 MiB, not by packet count. A physical packet lasts about 10 ms, so the old
  512-packet cap held only ~2.5 s and a short disk or antivirus stall stopped
  the whole recording; 64 MiB is about five minutes of two active tracks. It is
  also the worker's worst-case memory; capture is paced, so steady state stays
  near zero (the three-hour probe peaks near 9 MiB). Exceeding the budget stops
  capture and reports failure. A disk-write error stops capture and keeps the
  failed/pending bounded blocks in the live worker for Stop/Retry. Do not kill
  that process if unsaved blocks must be retried.
- A device error on one stream does not stop the other. That stream keeps
  recording, the worker reports the reason in `stream_errors` and the app shows
  a persistent warning. Only when no configured stream is left, nor one the app
  opens again (`reopen`), does the failure become the capture error that stops
  the recording. System sound counts as failed only while no output can be
  recorded. A 3.5 mm headset was pulled out and plugged in during a recording;
  USB and Bluetooth: **не проверено**.
- A worker crash retains the verified disk prefix with a persistent incomplete
  capture warning. Parent EOF stops capture and attempts to flush. Power-loss
  durability and kill-during-write require separate acceptance.
- Final Opus/FLAC/WAV writes retain `.part` + atomic replacement. Neither final
  encoding nor live drains materialize the complete disk-backed recording.
- Interview's explicit no-save option always uses the existing RAM-only
  Python capture; no temporary PCM is written in that mode.
- Spools are retained in `recordings/.capture/<unique-id>/` during this
  experiment, including after successful encoding. They count in the storage
  gauge and consume about 691 MB/hour for the two tracks of a Call.
  The normal source-audio cleanup does not delete them. Remove a particular
  stopped spool only after checking its recovery/export; this retention policy
  must be revisited before making Rust the default.
- Meet's explicit Don't record discards the worker's pending audio and deletes
  only that session's spool. Absolute path/UUID checks protect other meetings;
  deletion failures report an error and keep the discard retryable.

## Protocol and recovery

The control stream is UTF-8 JSON lines, capped at 1 MiB per request/response.
Each request has `id`, `method`, `params`; each response echoes `id` and has
`ok` plus `result` or `error`. `hello` advertises protocol 1 and 48 kHz PCM.
Methods: `devices`, `start`, `stats`, `pause`, `resume`, `switch`, `flush`, `stop`.
`start` takes `session`, `me`, optional `them` (the output to begin with),
optional `raw` (`["me"]` opens the microphone raw), optional `reopen` (`["me"]`:
the client opens a failed microphone again, so losing it does not end the
recording) and optional `follow_outputs` (`true` records every output that
plays); a malformed value fails before any file is created. `switch` takes
`stream` (`me`), `device` and an optional `raw`: it moves the microphone to
another device or to the other processing mode. It opens the replacement and
retires a running stream only when the new one hears something, so the answer
takes about 0.6 s. `hello` lists
the labels it accepts in `switch_streams` and says `follows_outputs`; a client
must not ask a worker that does not. An older one would treat a microphone
switch as a system-sound move and needs the app's `OutputFollower`.
`inject`/`generate`/`fail_stream` require the process-level `--synthetic` flag
(`fail_stream` stands in for a device error on one stream). PCM never
passes through the production control stream. EOF stops and flushes capture.
Synthetic `inject` also accepts `gap_frames` at 48 kHz to exercise precise
device-gap placement through the real spool/export path without hardware, and
in a recording started with `follow_outputs` the name of an `output`.

Status snapshots/checkpoints carry `stream_errors` (label to reason, empty when
every stream works) next to `capture_error`, `outputs` (ids of the outputs that
are recorded now), and include `device_diagnostics`
for physical streams (`me`, `them`, and `them+1` and up for outputs opened
later):
source packet/frame counts, device-position gap frames/regressions,
discontinuity and timestamp-error counts, QPC timestamp span and largest packet
timestamp interval. These count every device packet, including Pause discards;
they do not describe only saved PCM. Invalid timestamps break the correlation.
The first five anomalous packets and final counters are logged per endpoint.
Discontinuity flags alone are not a count of lost frames. Device positions and
100-ns QPC timestamps follow
[IAudioCaptureClient::GetBuffer](https://learn.microsoft.com/en-us/windows/win32/api/audioclient/nf-audioclient-iaudiocaptureclient-getbuffer).

Each stream has raw little-endian PCM16 (`me.pcm`/`them.pcm`) and an index.
The 16-byte index header is `<8sII`: `MTCAP001`, sample rate, channels.
Each 48-byte entry is `<QQddfIII`: PCM byte offset, frame count, compact start,
compact end, RMS, flags (bit 0 = device discontinuity), PCM CRC32, entry CRC32
over the preceding 44 bytes. PCM is written before the index. Data and index
are synchronized before the atomic `checkpoint.json`; Stop also publishes
`stopped.json`. `session.json` identifies the format and labels.

Recovery never edits or truncates these files. It validates sequential offsets,
finite times, durations and both checksums; an incomplete/corrupt tail remains
on disk and is excluded from the exported prefix. Inspect first, then export
with an explicit new stem/destination (existing exports are refused):

```powershell
.venv\Scripts\python.exe tools/recover_capture.py recordings/.capture/<id>
.venv\Scripts\python.exe tools/recover_capture.py recordings/.capture/<id> --out-dir recordings --stem recovered_meeting --format flac
```

Physical acceptance and actual test results live in
[`docs/testing/2026-12-12-rust-audio-capture.md`](../docs/testing/2026-12-12-rust-audio-capture.md).

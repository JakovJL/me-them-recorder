# Rust capture: validation and manual acceptance

Requirements: REC-001, REC-003, REC-004, CAP-001, TRN-003, TRN-005,
NFR-001, INT-013, MEET-004. Branch: `codex/rust-audio-capture`, merged on
2026-12-24 (alpha.406).

Status: implementation and automated checks complete; physical Calls at both
20 and 200 ms exposed BUG-102. A diagnostic Call confirmed device-position
holes; physical verification of precise gap placement passed. Source-frame
loss remains unresolved and blocks default-backend acceptance.
Ghost, device switching and long-call
acceptance: **не проверено**.
Python remains the default. No release or provider replay is part of this test.

## Automated evidence

- Rust 1.100.1, Windows gnullvm/UCRT Release build: passed; 7 unit tests,
  formatting and Clippy on all targets with warnings denied passed.
- Compiled-worker/spool/recovery/Meet-discard selection: 71 passed. This includes real
  cross-process Windows byte-range-lock write failure and successful Retry,
  checkpoint failure, EOF/kill recovery and all three source codecs.
- Full Python suite: **3008 passed, 5 existing conditional skips** (3013
  collected), 57.63 s after the test-clock correction. An earlier green run
  overlapped the second physical recording. The gap-placement rebuild passed
  its 7 Rust tests, strict Clippy and the 71-test compiled-worker/spool/Meet-discard selection.
  Its new integration test verifies a 10-ms hole at the exact sample positions
  through the compiled worker, spool and final WAV (3013 Python tests collected).
- Requirement links: passed (79 requirements, 54 criteria, 73 scenarios).
- Physical endpoint enumeration: passed without opening capture. The selected
  Nemotron model and existing Live Runtime validate. The desktop source
  shortcut targets this workspace's `.venv/Scripts/pythonw.exe` and `app.py`.
- Current Release binary SHA-256 (200-ms buffer, precise gaps, byte-bounded
  queue, per-stream failures):
  `c8260705d88b06f1ffcd771fef38a971c10f1df37d99273cbce9c351feed9da4`. The
  physical Calls below ran on the earlier build
  `c5d90e6a5dddaf7c0a6686e03f00173ec9a8dce750d36b1849f638e44e0c57b1`.

Three-hour accelerated two-track run, 1024-frame packets, final 512-packet
queue: **passed**. 2,073,600,000 PCM bytes and 518,400,000 samples per channel
were written, read through bounded live windows and verified. Wall time was
56.84 seconds; this is a synthetic spool/reader result, not inference RTF.
Rust worker peak working set: **8.09 MiB** (baseline 6.55 MiB); Python reader
peak: **30.70 MiB** (baseline 30.03 MiB). The 64 MiB growth budget passed for
both processes. The generated fixture was removed after verification; the
machine-local raw report remains at
`build/audio-runtime-probe/report-8d4a516bcfe547189813be2848689dc4.json`.
That report used binary
`61580e7769208e15b4efdbe4a26f2cc9a53b49e06af64bb8d3f6d296987f1c6f`;
the subsequent buffer change is in physical capture only, which synthetic
input deliberately bypasses.

The resource probe measures the audio worker and its Python reader. It does
not include the GUI, conferencing app, ASR model or acoustic-to-display delay.
Synthetic packets default to 1024 frames; physical WASAPI packet sizes depend
on the endpoint and are tested separately.

## Worker hardening (2026-12-14)

Two failure-handling changes, checked without hardware and not yet exercised
on a physical Call:

- The writer queue is bounded by 64 MiB of unsaved audio instead of 512
  packets (~2.5 s of real 10-ms packets), so a short disk or antivirus stall no
  longer stops the recording.
- A device error on one stream leaves the other recording; the failed stream
  is reported in `stream_errors` and shown as a persistent warning. Only the
  loss of every stream stops the capture.

Evidence: 13 Rust unit tests, formatting and strict Clippy passed; the Python
selection covering the worker, spool, Meet discard, output following, recording
bridge and live drains passed with the rebuilt Release binary (SHA-256
`c8260705d88b06f1ffcd771fef38a971c10f1df37d99273cbce9c351feed9da4`). The
three-hour synthetic run verified every sample again: worker peak working set
9.2 MiB (baseline 6.5 MiB), Python reader 30.6 MiB, both inside the 64 MiB
growth budget. Synthetic replay is paced to a ~2 MiB backlog; otherwise it
would fill the whole budget and report the ceiling, not steady state. An
unpaced one-hour A/B showed the same throughput as the previous worker. Real
device unplug, the follow-output recovery of a failed system-sound stream and
disk stalls longer than the budget: **не проверено**.

The probe's frame-count check was flaky with both workers (2–4 of 12 runs).
The cause was BUG-104, a live-reader race that skipped a chunk appended while
a read was in progress; fixed, the 600-s probe then passed 25 of 25 runs.

## Merge check (2026-12-24)

Merged into the current line as alpha.406; only three documents conflicted.
Without `ME_THEM_AUDIO_BACKEND` Start still picks the Python
`RecordingSession`, and the release pipeline does not ship the worker.

- Worker rebuilt from the merged sources: 13 unit tests, formatting and strict
  Clippy passed. `record` carries one explicit `too_many_arguments` allowance:
  the `raw` option of 2026-12-17 made it eight arguments long.
- Python suite: 3075 passed, 5 skipped. Node suite: 1317 passed.
- 600-s synthetic run on the rebuilt worker: every frame verified, worker peak
  9.1 MiB, Python reader 30.7 MiB.
- The source app started twice on a throwaway data root: no Rust process, no
  page error, exit code 0 through the tray and through the window.
- The rebuilt worker opened the real speakers' loopback for 3 s while silence
  played: 299 packets, no missing frame, and an unknown endpoint was refused.
- The level meter of the current line reads the newest block, which the spool
  returns from disk; an unreadable block no longer stops the clock (BUG-109).
- No microphone was recorded. The manual scenarios below are still open, and
  the December recordings of the Python backend are analysed in BUG-102.

## Physical raw recording and the cause of the loss (2026-12-24)

The owner recorded 218.8 s with `-RawMic` through the laptop speakers. Rust
capture, raw microphone and live recognition ran as intended; both tracks
saved and every spool block validated. The microphone still lost 6.07 s
(2.77 %) in 548 holes of 10-30 ms. No usable echo was found: 3 of 196 windows
matched, near -85 dBFS, and none of 22 `me` lines repeated the other side.

Controlled runs then separated the causes; numbers and conditions are in
BUG-102 and BUG-110. The Windows audio engine needs about half a core for the
driver's processing of one microphone mode. On a slowed processor a second
mode (a Chromium call next to a normal recorder stream) overruns it: both
programs lose the same periods, 8-16 % on the evening of 24 December, 4-5 % on
25 December on battery, 0-0.3 % on mains power. The live recognizer added about
2 % on battery while it held both performance cores; on one it adds 0-0.2 %.
The sound of these runs was deleted.

The app now chooses the mode itself (BUG-110). With live recognition running
next to a Chromium call the Rust session moved to raw after 14.9 % loss in the
first seconds; from then on the call lost 1.5-1.9 %, a recording started in the
remembered mode 3.5-6 %, against 13 % and more before. With the engine on one
core (25 December, on battery) the same check gave 0-0.1 % after the move.

Not verified: a real Meet call, Zoom and Teams, other laptops.

## System sound from every output (2026-12-25)

First the Windows process loopback was tried ("all programs except one"),
because it needs no particular output and delivers silence. Eight quiet tones,
one per stream category, were recorded through it and through the output's
loopback at the same time:

| Category of the tone | Output's loopback | Process loopback |
|---|---:|---:|
| Communications | -57 dB | **-139 dB** |
| GameChat | -45 dB | **-125 dB** |
| Speech, Alerts | -44 dB | -52 dB |
| Other, Media, Movie, none (lowered by Windows during a call) | -72 to -78 dB | -80 dB |

The Teams desktop app is reported to be silent in it
([issue](https://github.com/microsoft/Windows-classic-samples/issues/414)), so
the worker instead records the loopback of every output that plays.

Checked on this laptop, which has one active output (no microphone opened for
the tones; all sound deleted):

- Seven tones with idle time and a 0.7 s Pause between them, recorded by the
  previous and the new path at once: all seven in both, the new track without a
  hole or reported loss. Without the Pause the two agree within 19 ms; the
  previous path placed the tone after the Pause 709 ms too late (BUG-113).
- 26 random tones in three categories within 46 s: all recorded in their
  length, nothing lost, worker memory unchanged at 11 MB (12 more on the final
  build).
- The same output opened a second time by the watcher: captured as `them+1`,
  not added, the level stays at -45 dB.
- Cost: worker about 1 % of a core while idle; with sound 4.0 % with and
  without the new track; no change in the Windows audio engine.
- The app itself, live recognition on: two spoken phrases, the first in the
  Communications category, with silence and a 2 s Pause. Text, order and times
  match a recording by the Python backend.

33 new Rust tests cover a second output, a moved call with short replies, a
virtual output with and without a noise filter, a failed and returning output,
clock drift, wrong time stamps, single lost packets, a driver that hangs and a
computer that slept, with scripted devices. One of them plays three outputs at
random and compares every moment of the track with what played.

The compiled worker also got real speech as two outputs, without devices. Two
voices at once: the second one is added from the third second on and complete
from there. A voice and its copy through a noise filter: the copy is left out,
after 1.1 s of echo at the start when the filtered one came first.

The likeness that tells a copy was measured on 31 s of two synthetic voices and
of music, over windows of 2 and 3 s: the same speech 40 ms later 1.00, through
a noise filter 0.99, with a compressor behind it 0.95 and more; the other voice
at most 0.70 and 0.55, music at most 0.39. The limit is 0.9.
Not verified: two real outputs at once, a USB or Bluetooth headset, a virtual
output such as Krisp, the load on battery.

## Recording next to a Chrome video (2026-12-26)

The owner talked for 2 min 12 s next to a YouTube conversation on the laptop
speakers, on mains power, with live recognition. A second program recorded
everything the computer played through process loopback, which depends on no
output.

- System sound: all 132 seconds of `them` match that copy. The offset stays
  within 0.12 ms, there is no hole and none is reported. The track is 3-8 dB
  louder and equalized, because an output's loopback is taken after the
  speakers' own processing. It has one arrival only, so nothing is doubled.
- Microphone: 45 packets lost, 0.5 s, all in the first minute. The video hardly
  reached `me` (the loudness of the two tracks does not correlate), but the
  voice next to it was recognized badly. The same model after the fact gave the
  same broken text, with the language automatic or set to Russian.
- The headset step did not happen. The owner plugged a headset in, but Windows
  showed no new device: the 3.5 mm jack last changed its state at 19:55:28,
  four minutes before the start. Why is not known. The question whether the
  right microphone was recorded led to BUG-114.

### The headset pulled out and plugged in

A second recording of 97 s the same evening, with the first version of the fix.
It began on the headset (3.5 mm jack); the owner pulled it out at 45 s and
plugged it back in at 67 s, talking all the time.

| | Pulled out | Plugged in |
|---|---|---|
| System sound against the copy | 60 ms missing: what Chrome had handed to the headset | nothing missing |
| Chrome itself silent while it moves | 300 ms | 380 ms |
| Place of the sound afterwards | -5 ms | +18 ms |
| Microphone | on the built-in one within a second, 0.35 s without any | on the headset within about a second |

The voice is recognized on both sides of both moves. Lost packets of the
microphone: 0.5 % on the headset, 1.5 % on the built-in one during those 22 s.
The live text spelled some Russian words in Ukrainian; the same model told the
language is Russian did not.

The recording showed two flaws, both fixed afterwards:

- The 0.35 s without a microphone left no hole, so the voice stood that much too
  early from then on.
- A microphone starts with digital silence. Three openings of each of the two
  microphones gave the first sound after 509-512 ms, a second stream in the
  same mode after 3-9 ms, a change of the mode after about 510 ms again (raw on
  the headset 9 ms). The usual recorder loses that half second too (BUG-115).

Checked after the fixes on the real microphones, without the owner; the sound
was deleted:

- The worker moved between the two microphones and the two modes: each request
  took 0.56-0.60 s, the largest hole was 26 ms, nothing overlapped.
- Another program took the microphone exclusively for 1.2 s, which ends a
  shared stream with the same error as an unplugged headset. The recording of
  the microphone alone went on, two attempts were refused, the third succeeded.
  The hole of 1.94 s is in its place, the track ends 3 ms before the clock.

Not verified: the unplugged headset again with the final version, USB and
Bluetooth.

## First physical Call and buffer retest

The owner reported normal sound after Call/Pause/Resume/Stop. Logs confirm
Rust capture and two saved Opus tracks of 371.573667 s / 17,835,536 frames,
48 kHz mono. The spool's 64,012 index entries and PCM checksums validate with
no corrupt or uncommitted tail. No writer/capture-fatal error was reported.

Capture integrity nevertheless **failed**: the microphone delivered only
353.910 s of PCM, recorded 35 resync gaps totaling 17.622 s and 1629 device
discontinuity flags. Its maximum processing interval was 45.686 ms, exceeding
the requested 20-ms WASAPI buffer. These counters do not prove the driver/
scheduler cause; they justify BUG-102 and a more conservative buffer. Equal
export durations alone do not prove completeness because gaps are padded.
Observed live recognition lag was peak 11.4 s / final 0.9 s; there is no
before/after inference-speed claim.

The second Call (`meeting_2026-12-12_21-03-29`) **also failed capture integrity**.
Both endpoints confirmed 9600-frame / 200-ms buffers and successful MMCSS.
Its compact duration was 341.717189 s. The microphone supplied 330.410 s of
PCM: 22 resync gaps / 11.051 s, 1066 discontinuity flags and a maximum 39.065-ms
processing interval. Loopback supplied 341.690 s, zero resync gaps and one
initial discontinuity flag. Both Opus files saved at 16,402,425 frames each;
all 67,210 spool entries/PCM checksums validate with no ignored tail. There
was no writer or capture-fatal error. Recognition lag was peak 50.2 s / final
0.6 s. The test suite overlapped the final part of the recording; mic gaps
were already present in its first minute, before that load began.

A 200-ms buffer did not resolve the mic loss, so the short-buffer hypothesis
is insufficient. The next build keeps that headroom and additionally logs
device-position gap frames, timestamp errors and raw source-frame counts.
These counters cover Pause discards too; the device-position comparison does
not infer missing frames merely from a discontinuity flag. A 30–40-second
diagnostic Call is requested. Its root cause is **не проверено**; neither
BUG-102 nor BUG-098 is closed. Original test audio/spools are retained.

## Device-position diagnostic Call

The owner heard one brief break in the second Call and completed the short
diagnostic run (`meeting_2026-12-12_21-14-59`). WASAPI reported 24,960 absent
source frames / **0.520 s** between packet positions, with zero position
regressions or timestamp errors. It delivered 2,652,000 frames / 55.250 s;
its QPC span was 55.770679 s. There were 49 discontinuity flags; their count
is not the lost-frame count. No loopback packets were delivered (no system
sound was required). The compact Stop duration was 55.787133 s.

This establishes holes in the source packets Windows supplied, separately
from writer failures. The lower-level driver/engine cause is **не проверено**.
It also exposed a timing issue in the prototype: sample-count timestamps
compressed small gaps until 0.5-s accumulated arrival lag caused a resync.
The next build uses valid device-position jumps immediately, preserving
each absent interval at its packet boundary. Synthetic spool/WAV placement
passes; physical confirmation is requested. It cannot reconstruct missing
audio, and default-backend acceptance remains blocked.

## Physical precise-gap verification

The owner completed `meeting_2026-12-12_21-19-27` on the precise-gap build:
184.601294 s compact duration. Both tracks saved as 48-kHz mono Opus with
8,860,862 frames each. All **35,556** index/PCM checksums validate with no
corrupt or ignored tail; no writer/capture-fatal error was reported.

| Stream | Absent source frames | Expected source gap | Saved timeline gaps |
|---|---:|---:|---:|
| Microphone | 312,960 | 6.520 s | 620 gaps, 6.520 s |
| System sound | 96 | 0.002 s | 2 gaps, 0.002 s |

The sums match within 1.4e-12 s for mic and 1.4e-14 s for loopback. This
confirms execution of the physical position-gap path and its persisted index;
the synthetic export test verifies exact sample placement. It does **not**
establish complete source capture: the mic still lost source frames (621
discontinuity flags, zero position regressions/timestamp errors; maximum
processing interval 31.842 ms with a 200-ms buffer). Loopback started later
and ended before Stop, so its initial/final silence is separate from those
96 frames. The full test suite overlapped this recording too.

The failed full-suite attempt after this change had one unstable lag-test
failure (3007 passed, 5 skipped). Two extra timer reads reproduce it in both
parameterizations; an iteration-driven fake clock fixes that test without
changing production lag sampling (BUG-103). Its isolated perturbation probe
and all 47 live-worker tests pass, followed by the green final full-suite run.

## Manual app check

1. Finish any existing recording and close the app. In this workspace run
   `tools/run_rust_audio.ps1` in PowerShell; the built Release binary is ready.
   This helper selects Rust only for that source-app process and restores the
   caller's override afterward. A second launch
   restoring an already-running instance does not change its backend.
2. Select the intended microphone and system output. Check that the log says
   `capture: Rust WASAPI session started` after Start. A device-resolution error
   is a failed test; report the selected name and host API rather than changing
   to an unrelated default device. Keep the existing provider choice; there is
   no need to run an LLM request for capture acceptance.
3. Record 1–2 minutes: say a recognizable phrase, play non-sensitive system
   audio, pause for 10 seconds, resume and say another phrase. Stop once.
   Expected: timer excludes the pause, both tracks play, the two phrases stay
   in order and there is no 10-second inserted pause.
4. Repeat with system sound silent for 15 seconds before playback. Expected:
   playback lands at the time it actually started; microphone and loopback
   remain aligned. Check Call and one mic-only Room capture.
5. In automatic system-sound mode plug a headset in and out while the other
   side talks, including a different mix rate if available. Expected: no word
   is missing or doubled at either change, the log names the output after
   `system sound: also recording` and the microphone after `microphone is now`,
   and Stop leaves no capture open. Then play
   something on a second output at the same time: both are in the track.
6. With normal interview saving enabled, enter/leave Ghost and Stop/Start
   twice. Expected: no extra microphone owner, each meeting has its own spool,
   previous saving never changes the new meeting's audio or title.
7. Disable interview material saving before a short capture. Expected: the log
   uses Python capture, no new `.capture` directory and no saved source audio.
8. After these pass, make a 30–50-minute non-sensitive recording under ordinary
   call load. Report missing phrases, timing shifts, peak/final live lag and
   the `capture timeline` log lines. The cause of BUG-098 is not presumed fixed.
9. With Meet auto-record explicitly enabled for a disposable call, press Don't
   record within the first 30 seconds. Expected: that session's PCM/index and
   sidecars disappear, older recordings remain, and a cleanup error is shown
   rather than a false successful discard.

## Failure acceptance (separate non-sensitive session)

- Exit/crash the parent on a disposable recording. Inspect and export the
  resulting spool with `tools/recover_capture.py`. The verified prefix must
  play, the source spool must remain unchanged, and an incomplete tail must
  never be reported as a complete recording.
- Kill only `MeThemAudio.exe` during a disposable capture. The app must stop,
  warn that capture is incomplete and retain/export the verified prefix.
- Exercise a write error only in an isolated test directory/volume, never by
  filling the normal system disk. Expected: capture stops, Retry retains the
  original queue/spool and no unrelated saved meeting is overwritten.

Keep the spool until its final audio has been checked. The normal desktop
shortcut selects the default Python backend; its target has not changed.
When setting the override manually instead of using the helper, remove it
afterward with `Remove-Item Env:ME_THEM_AUDIO_BACKEND`.

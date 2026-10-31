# Remote Nemotron live log: Intel UHD, alpha.363

Date: 2026-10-26 (Europe/Moscow). Covers: TRN-003, TRN-008, NFR-008.
Related: BUG-055, BUG-056 in `../plans_bugs.md`.

## Scope

The owner supplied an alpha.363 session log from a different Windows 10
computer and confirmed that the problem is Nemotron's live transcription.
The exact CPU SKU and the visible-text delay are not present in the log.
The supplied file remains outside the repository; this report stores only
diagnostic aggregates, never transcript or interview content.

## Confirmed in the log and current source

- All six model-load lines resolve to `backend=Vulkan0`; native stderr
  identifies the sole adapter as `Intel(R) UHD Graphics`. The actual path
  uses integrated graphics, rather than strict CPU inference.
- The model is Q4_K_M, right context is 13, AC power is reported true,
  no cached local WhisperX engine is reported, and the applied CPU mask
  is `0xff555` (14 allowed logical processors). This confirms the
  physical-core affinity change executes; it does not prove a speedup.
- `live_runtime_client.default_cpu_affinity()` selects one logical
  processor per physical core, including efficiency cores. The native
  source caps the default graph/decoder thread count at eight. With 14
  allowed processors this policy therefore leaves the inferred default
  count at eight; the original unrestricted mask, being a superset,
  also yields eight. Unlike the owner's four-core laptop, this machine
  gets no thread-count reduction from this fix. This inference was checked
  against the pinned native `default_n_threads(int cap = 8)` implementation;
  it does not measure actual thread activity in the remote binary. A
  performance-core-only policy remains diagnostic; the current policy
  was not accepted on this remote machine.
- The 922.469-second call records 43,240 microphone chunks and 43,226
  loopback chunks, both capture-health states `ok`. It saves 99 committed
  segments. Capture-health aggregates do not establish transcription
  completeness, timing correctness, or recognizer throughput.
- The only lag summary belongs to the 4.906-second initial test, where
  loopback has no chunks: peak 0.6 s, final 0.1 s. Five subsequent
  Interview recordings have no lag summary, including the long call.
- The source explains the missing summaries: Interview Stop advances
  `_live_gen` and retires its client in
  `gui/webapi/recording_saves.py::_stop_interview_recording`, whereas
  `_run_streaming_live` logs its summary only when the old generation is
  still current. This is an observability gap, not proof of the cause
  of the reported delay.
- Two settings saves fail with `SettingsClobberError` at 17:55:11 and
  17:56:50. The session started with a missing settings file and defaults;
  later the guard detects existing populated settings. A separate local
  reproduction with the same `Settings` object shows a false positive:
  save Interview with `launch_count=1`, then switch to Call with
  `interview_enabled=False` and save again. The guard refuses that normal
  change; the same sequence with `launch_count=2` succeeds. The log does
  not identify the remote user's exact action, so this is a reproduced
  compatible mechanism, not a confirmed remote trigger. These errors are
  separate from measured ASR performance; retain the guard's protection
  against genuinely fresh snapshots overwriting populated settings.
- The log does not identify the loaded runtime version/hash, exact CPU
  topology, driver version, per-feed service time, queue growth, or
  visible-text latency. App alpha.363 alone does not independently verify
  the remote runtime artifact or SIMD code generation.

## Diagnostic-tool repair

The old portable launcher hardcoded livefix3 and tested unrestricted
affinity as its default, so it could not reproduce the current product
policy. The package builder also referenced an absent ignored
`README.ru.txt`. Both paths are repaired: packaging derives the runtime
pin from `config.py`, carries tracked instructions, and defaults its output
to `release/live-diagnostics/`. The CMD wrapper preserves the test's exit
code after its pause.

Portable ZIP: `release/live-diagnostics/MeThemLiveDiagnostics-0.1.0-alpha.363.zip`
(24,874,338 bytes), SHA-256
`09d725cc984828b46bb9fd92a54ec8ab7e77d2a76303ce741afa4de4606fbefd`.

Compare the same public paired-channel fixture with auto/CPU backends and
physical/performance-core policies, resolving the device and actual mask in
each report. Full mode also compares unrestricted affinity. Do not force CPU
or performance-only affinity in the recorder based on this log alone.

## Verification

- Existing benchmark/topology tests: **60 passed**.
- Actual Windows PowerShell **5.1.19041.6456** parsed both scripts.
- PyInstaller build succeeded. Archive contents are an explicit eight-file
  allowlist: executable, two launchers, instructions, public WAV, paired
  fixture manifest, runtime pin, checksums. All seven listed SHA-256 values
  matched; the pin is BOM-free and resolves livefix4. No model, runtime,
  user settings, private speech, logs, or results are packaged.
- Extracted the ZIP to a path containing spaces and ran its quick launcher
  with Python absent from `PATH`. All four cases completed, two paired
  repeats each, using the real installed livefix4 and Q4 model. Every sample
  had WER 0.0 on the public fixture. Existing settings hashes stayed equal;
  the launcher's original data-root environment value was restored.
- Local warm paired RTF (owner's four-core i5/RTX machine): auto/physical
  **0.1213**, CPU/physical **0.2734**, auto/performance **0.1277**,
  CPU/performance **0.2779**. Auto resolved `Vulkan1`, both core policies
  applied `0x55` (four inferred threads). These validate the instrument;
  this CPU has no separate efficiency-core class, and these numbers say
  nothing about the affected Intel UHD computer's throughput.
- Failure probes: a missing runtime and an invalid traversal-like pin
  stopped before inference; an intentionally invalid synthetic model
  produced four retained error reports and exit 1. Both absent and existing
  data-root environment values survived their respective failure paths.
- Requirement links: **70 requirements, 45 acceptance criteria, 57 manual
  scenarios**. Whitespace checks passed. No app code/frontend changed;
  the app version remains alpha.363 and no app release was built/published.
- OpenCode's implementation run timed out after 480 seconds without a
  final answer. Its partial tool changes were reviewed, corrected and
  verified by the lead agent. The single bounded read-only review also
  timed out after 180 seconds, with no tool calls or findings returned;
  it is **not passed**. Recorded implementation step-cost subtotal is
  USD 0.05252; neither run provided a final cost/result summary.

## Remote procedure

1. Copy `release/live-diagnostics/MeThemLiveDiagnostics-0.1.0-alpha.363.zip`
   to the affected computer and extract the whole archive.
2. Close the recorder and connect AC power. Run `Diagnose.cmd -Quick` in
   the extracted folder (or double-click `Diagnose.cmd` for the full six
   cases). No Python installation is required.
3. Return the generated `results-*` folder. It identifies the CPU, graphics,
   driver, actual runtime hash, resolved device, applied masks and warm RTF.
   Identical physical/performance masks mean that Windows did not expose a
   distinct placement in this test; do not interpret that as an A/B win.
4. Use the same-machine comparison to choose the next experiment, then
   verify real live text in a call. If native throughput has headroom but
   live text still lags, measure the capture/drain/interview/UI path rather
   than attributing the delay to the native backend alone.

Remote throughput comparison and real live-call acceptance remain pending;
BUG-055 and BUG-056 remain open. The package repairs diagnosis, not the
reported live-transcription delay.

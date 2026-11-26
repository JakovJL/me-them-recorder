# Nemotron native performance: CPU / RTX / Iris Xe

Covers: TRN-003, TRN-008, NFR-008.

Date: 2026-10-16 (Europe/Moscow). Worktree branch `codex/nemotron-performance`,
base `main` `d44c516` (alpha.306). Diagnostic phase; no app/runtime release.
Resume state: [handoff](../research/2026-10-16-nemotron-performance-handoff.md).

## What was measured

Same Windows laptop: Intel i5-11300H, 4 physical / 8 logical CPUs, integrated
Intel Iris Xe and NVIDIA RTX 3050 Ti. The friend's reported 2P+8E laptop was
not accessible. Windows topology was queried: LP pairs 0/1, 2/3, 4/5, 6/7;
all EfficiencyClass=0, group 0. Masks below are specific to this laptop.

- Existing installed sidecar used read-only: livefix3, transcribe.cpp 0.2.3 / `63a44d9`.
- Executable SHA-256: `388ac9c637b74aca81bb875a03b0eafa5417d28ddc5d3693c622fa8c707adc43`.
- Nemotron 3.5 ASR 0.6B Q4_K_M SHA-256: `41c99fa5fb6f3d35f68e79adc3e755eca2232a8d921178bd647b71194792b8fd`.
- Public pinned upstream `samples/jfk.wav`, 11.0 s mono PCM16 / 16 kHz,
  SHA-256 `59dfb9a4acb36fe2a2affc14bacbee2920ff435cb13cc314a08c13f66ba7860e`.
- Two fully overlapping channels receive the same English fixture, 320 ms
  batches, language en-US, native context R=13. This is not a Russian WER corpus.
- A pair's denominator is **11 s wall audio**, not 22 s summed track audio.
  Service time counts native begin/feed/finalize requests and excludes pacing,
  file hashing, model load and report I/O. Wall time is also recorded.
- `GGML_VK_VISIBLE_DEVICES=0` in only the diagnostic child selects the Intel
  device; logs confirm its name. Device indexes can change after filtering.
- These final runs began after the OpenCode worker/full test process stopped.
  Ordering is recorded below; power/thermal/frequency and driver-cache state
  were not experimentally fixed. This is a bounded screening matrix.

## Native throughput results

Results in ignored `scratch/nemotron-performance/final-*.json`, ordered as run:

| Configuration | Actual backend / affinity | Pair service seconds | Pair RTF |
|---|---|---|---|
| Auto, all allowed CPUs, repeat 1 / 2 | RTX / Vulkan1, 0xff | 1.773 / 1.752 | 0.161 / 0.159 |
| Strict CPU, repeat 1 / 2 | CPU, 0xff (8 LP) | 21.074 / 22.945 | 1.916 / 2.086 |
| CPU, one LP per physical core | CPU, 0x55 (4 LP) | 24.220 | 2.202 |
| CPU, two different physical cores | CPU, 0x5 (2 LP) | 44.699 | 4.064 |
| Iris Xe, repeat 1 / 2 / 3 | Vulkan0, 0xff | 4.240 / 5.405 / 6.214 | 0.385 / 0.491 / 0.565 |
| Iris Xe + two CPU cores, repeat 1 / 2 | Vulkan0, 0x5 | 5.343 / 5.760 | 0.486 / 0.524 |

All final configurations returned the same hypothesis SHA-256 on both streams:
`9f8e19cfc179e7b33762d18d6f394cf31f5b09f004a220dff3b28734748a7d5d`;
normalized fixture WER was 0.0. This equality is limited to the public test sample.

Earlier independent stdlib screening (`%USERPROFILE%\.codex\scratch\nemotron-performance\quick-*.json`)
found an Iris first-compute request of 5.307 s. Its first pair took 9.162 s;
a later process completed in 4.830 s. Separate startup/cache costs from warm
throughput; do not average them into a promise of constant latency.

Interpretation:

- On this same laptop the installed runtime's strict CPU path cannot sustain
  the tested paired stream; the NVIDIA path has a large native throughput margin.
- Iris Xe can beat the current CPU path substantially. A blanket CPU fallback
  for every non-NVIDIA/integrated-GPU laptop would be unjustified.
- Two-core restriction is not a universal speedup. It made this homogeneous
  CPU encoder workload slower. This does not test the friend's hybrid topology.
- Iris times varied over successive runs; these are not controlled thermal or
  statistical benchmarks. No exact HT benefit or friend-device throughput is claimed.
- Wrapper CMake sets `TRANSCRIBE_X86_CONSERVATIVE=ON`; pinned upstream defaults
  SIMD tiers off unless overridden. The installed sidecar itself exposes no
  feature query, so its binary features remain unprobed; the controlled
  rebuild below reproduces the wrapper's conservative defaults as zero SIMD
  and measures the cost of that policy. Do not label the installed binary's
  exact content a confirmed root cause without probing it.

## Reproduction

In this task's worktree, the original profile/artifacts stay read-only:

```powershell
$python = 'D:\PROGS\proj\me-them-recorder\.venv\Scripts\python.exe'
$model = 'D:\PROGS\proj\me-them-recorder\models\live\nemotron-3.5-asr-streaming-0.6b-Q4_K_M.gguf'
$runtime = 'D:\PROGS\proj\me-them-recorder\live-runtimes\transcribe-cpp-0.2.3-63a44d9-protocol-1-livefix3\MeThemLiveRuntime.exe'
$manifest = Join-Path $env:USERPROFILE '.codex\scratch\nemotron-performance\paired.jsonl'
& $python -m tools.live_benchmark --manifest $manifest --model $model --runtime $runtime --backend auto --paired --repeat 2 --context-right 13 --no-realtime --out scratch/nemotron-performance/auto.json
& $python -m tools.live_benchmark --manifest $manifest --model $model --runtime $runtime --backend cpu --paired --repeat 2 --context-right 13 --no-realtime --out scratch/nemotron-performance/cpu.json
& $python -m tools.live_benchmark --manifest $manifest --model $model --runtime $runtime --backend vulkan --vulkan-device 0 --paired --repeat 3 --context-right 13 --no-realtime --out scratch/nemotron-performance/iris.json
```

For automatic topology-based P-core tests use `--cpu-policy performance`
(one logical processor per fastest physical core) or `performance-ht` (its
siblings too). Do not copy masks 0x5/0x55 to another laptop.

A positive right context is accepted only when the sidecar manifest matches
its executable name/size/SHA-256 and advertises `offline-context`. Unverified
legacy artifacts may be tested explicitly with `--context-right 0`; that is
a different workload, so do not compare it silently with R=13.

`paced_lag_seconds` is the **maximum feed admission queue delay**, not a sum
of repeated lateness and not the live UI's transcript lag. A 110-second paced
Iris test is being recorded separately; physical capture/WebView2 and the
friend's actual machine remain pending.

## Controlled SIMD experiment (2026-10-17, same compiler and source)

Resolves the "actual binary SIMD features remain unverified" limitation above.
Two CPU-only diagnostic builds of the same pinned source
(`63a44d9239d610b3908e8a66b384924cd4a77217`), built with the same portable
toolchain (LLVM-MinGW 20261006, Clang 23.1.3, Release, static, Vulkan off),
differing **only** in the six CMake SIMD flags (verified by CMakeCache diff):

- `b-base` — wrapper defaults (`TRANSCRIBE_X86_CONSERVATIVE=ON` path).
  Feature probe: `{"avx":0,"avx2":0,"fma":0,"f16c":0,"avx512":0}` —
  **no SIMD beyond baseline x86-64 is compiled in**.
  Exe 5,272,576 B, SHA-256 `53eb7bfc2319f12f456e6b2c1e08c0fbad7787c687c7a2d22832e5787215afde`.
- `b-avx2` — explicit `GGML_AVX/AVX2/FMA/F16C/BMI2/SSE42=ON`, AVX512/native off.
  Feature probe: `{"avx":1,"avx2":1,"fma":1,"f16c":1,"avx512":0}`.
  Exe 5,632,000 B, SHA-256 `71a78b3623d5a35f03c67fe12a672abf532ba5350e7e0176ae2a7edaf5417a3b`.

Both build dirs carry a diagnostic `runtime-manifest.json`
(`runtime_version diag-llvm-mingw-20261006-*`, capabilities without `vulkan`)
so the benchmark trusts `offline-context` for the exact artifact hashes.
Same workload as the matrix above: paired 2 × 11.0 s fixture, R=13, strict
CPU, `--no-realtime`, repeat 2 per invocation, ABA ordering for drift.
Runner: `%USERPROFILE%\.codex\scratch\nemotron-native-build\run_simd_matrix.sh`;
results in `scratch/nemotron-performance/simd-*.json`.

| Build | Mask | Pair service seconds | Pair RTF |
|---|---|---|---|
| b-base, repeat 1 / 2 / (rerun A) | 0xff | 13.276 / 13.090 | 1.207 / 1.190 |
| b-base, rerun B | 0xff | 13.730 / 15.445 | 1.248 / 1.404 |
| b-avx2, repeat 1 / 2 | 0xff | 3.471 / 3.356 | 0.316 / 0.305 |
| b-avx2, rerun B | 0xff | 3.585 / 3.071 | 0.326 / 0.279 |
| b-base, two physical cores | 0x5 | 29.795 / 30.270 | 2.709 / 2.752 |
| b-avx2, two physical cores | 0x5 | 4.692 / 4.756 | 0.427 / 0.432 |

All six runs returned the identical hypothesis SHA-256
`9f8e19cfc179e7b33762d18d6f394cf31f5b09f004a220dff3b28734748a7d5d`
on both streams with WER 0.0 — the SIMD change is quality-neutral on this
fixture. `backend_resolved` was CPU with the requested mask verified by
readback in every run. Hello reports `transcribe_commit: "unknown"` for the
source-archive builds, so the benchmark's thread-inference guard correctly
recorded no thread estimate.

Interpretation:

- **Enabling AVX2/FMA/F16C/SSE4.2 is worth ≈4× on the strict CPU path**
  (RTF 1.19-1.40 → 0.28-0.33 all-cores; 2.71-2.75 → 0.43 two cores). The
  second base pass drifted ~5-15% slower (thermal/order), far below the gap.
- The conservative SIMD default of the wrapper's CMake is therefore a
  dominant strict-CPU bottleneck on this machine, now measured rather than
  inferred. It plausibly explains most of the friend's "live lags on CPU"
  symptom if her machine resolves to CPU or falls back to it.
- b-base (LLVM-MinGW, no SIMD) measured 13-15 s pair service versus the
  installed MSVC livefix3's 21-23 s under the same workload. Compiler/CRT
  differences contribute, so installed-vs-new comparisons must not be
  attributed to SIMD alone; only the within-experiment b-base vs b-avx2
  ratio isolates the SIMD effect.
- An AVX2 CPU build at RTF ~0.3 also beats this laptop's Iris Xe Vulkan
  numbers (0.385-0.565), so an SIMD-enabled runtime could change the right
  backend choice on non-NVIDIA laptops. Device-specific confirmation still
  requires the friend's portable diagnostic run.
- Product consequence is a candidate livefix4 runtime built with explicit
  SIMD flags through the real release pipeline. That is a release decision
  requiring owner authorization, an MSVC toolchain (none installed locally;
  this experiment used portable LLVM-MinGW), and release-path validation.
  These prototype binaries are diagnostic-only and must not be distributed
  as app runtime updates.

## livefix4 product change (2026-10-17)

Owner authorized implementation ("делаем новый рантайм"). Shipped change set
(worktree `codex/nemotron-performance`):

- `live-runtime/CMakeLists.txt` pins the measured SIMD tier explicitly
  (`GGML_AVX/AVX2/FMA/F16C/BMI2/SSE42=ON`, conservative floor stays ON,
  no native/AVX512). `config.LIVE_RUNTIME_VERSION` → `…-livefix4`,
  `config.APP_VERSION` → `0.1.0-alpha.307`, same pins in
  `tools/build_live_runtime.ps1`; protocol stays 1, no C++ source change.
- **Wrapper-parity validation** (`b-wrap`, fresh configure of the edited
  wrapper with no command-line GGML flags, same portable LLVM-MinGW):
  feature probe `avx/avx2/fma/f16c = 1`, compile flags exactly
  `-mavx2 -mfma -mf16c -mbmi2 -msse4.2` on the same 15 targets, no
  `-march=native`. Benchmark paired CPU R=13 `--no-realtime`: RTF
  0.447/0.461, hypothesis hash `9f8e19cf…`, WER 0.0. A same-conditions
  control rerun of `b-avx2` measured 0.446/0.512 — parity confirmed; the
  earlier 0.28-0.33 window reflected a cooler machine state, and same-window
  comparisons are the only valid ones.
- All-variants runtime dispatch (`GGML_CPU_ALL_VARIANTS`) was attempted and
  rejected: configure fails with upstream's explicit guard
  `TRANSCRIBE_GGML_BACKEND_DL requires TRANSCRIBE_BUILD_SHARED=ON` — fat CPU
  lanes need shared backend modules, incompatible with this static
  single-exe wrapper. The artifact therefore has no runtime CPU dispatch
  and requires an AVX2-capable CPU (≈Haswell 2013+); documented in
  README/BACKEND.
- Tests: `tests/test_live_runtime_source.py` version guard bumped to
  livefix4 and extended with a SIMD-pin invariant (a revert to a zero-SIMD
  build fails loudly). Full suite: 1569 collected, 1568 passed, 1 failed =
  the pre-existing BUG-005 (independently reproduced on unchanged main).
- The release artifact (MSVC + Vulkan ON via `tools/build_live_runtime.ps1`)
  is the remaining build step; the local machine has the Vulkan SDK
  (1.4.357.0) and VS Build Tools installation was started 2026-10-17.
- Vulkan-enabled LLVM-MinGW build of the edited wrapper (`b-wrap-vk`,
  Vulkan ON, static, same pinned source; the nested `vulkan-shaders-gen`
  ExternalProject needs ninja on PATH — that was the only configure fix):
  probe `avx/avx2/fma/f16c = 1`; benchmark paired R=13 `--no-realtime`:
  `auto` resolved Vulkan1 (RTX 3050 Ti) RTF 0.177/0.185, `cpu` RTF
  0.404/0.410, hypothesis hash `9f8e19cf…`, WER 0.0 on both backends.
  Results: `scratch/nemotron-performance/livefix4-vk-{auto,cpu}.json`.

## livefix4 runtime release (2026-10-17, published)

Owner authorized the runtime release only; the app itself stays unreleased.
`tools/build_live_runtime.ps1` gained `-Toolchain llvm` (portable hash-verified
LLVM-MinGW; lld `--delayload,vulkan-1.dll` replaces MSVC `/DELAYLOAD`, so the
published "starts without any Vulkan loader, falls back to CPU" contract is
preserved — import table: only KERNEL32/ADVAPI32 + UCRT api-sets).

- Packaged artifact: zip 19,019,068 B, SHA-256
  `6386e4c4b1b9d5cbbdd9544a1a884e7c36eb10859d55b1b52685dea647ad48b7`;
  packaged exe `ab4cb02d75c5edb78aa325f2b21b380a4e1fe984d960b736dc89dfab53ad8970`.
- Packaged-exe validation (from the unzipped release archive): `auto`
  resolved Vulkan1 RTF 0.163/0.162, `cpu` RTF 0.298/0.315, hypothesis hash
  `9f8e19cf…`, WER 0.0, R=13 trusted from the packaged manifest.
  Results: `scratch/nemotron-performance/release-pkg-{auto,cpu}.json`.
- Published: assets `MeThemRecorder-LiveRuntime-…-livefix4.{zip,index.json}`
  uploaded to the `live-runtime-v1` release in
  `JakovJL/me-them-recorder-releases`; release body gained the livefix4
  section (SIMD tier, AVX2-era CPU requirement, LLVM toolchain lineage).
- End-to-end verification through the app's own install code:
  `live_runtime_manager.fetch_release_index()` against the published URL →
  `download_and_install()` (19 MB download, SHA-256 verified, atomic
  install) → `validate_install`/`snapshot` report `ready: True` with
  capabilities `streaming, multi-session, offline, cpu, offline-context,
  vulkan` and the exe hash above.
- Existing installs are unaffected: released app versions pin livefix3 and
  fetch the livefix3 index; livefix4 is consumed only by the future app
  release that bumps `config.LIVE_RUNTIME_VERSION` (alpha.307, not yet
  released).

## Code/test verification

- Focused topology/client/benchmark: **81 passed**.
- Full suite: **1567 passed, 1 failed** (34.26 s), 1568 collected.
- The one failure is `test_web_api_settings.py::test_local_setup_plan_lists_runtime_and_active_whisper`,
  `prompt_on_start` False vs expected True. Independently reproduced in a clean
  `git archive` of unchanged main `d44c516`, which collects 1498 baseline tests.
  Registered BUG-005; not changed as part of performance diagnostics.
- `tools/req.py --check`: **61 requirements / 36 acceptance criteria / 43 manual scenarios**.
- `git diff --check`: passed at the code integration checkpoint.
- No frontend files changed; no frontend build, NVDA or physical Call/UI acceptance claimed.
- `cmdc`/Hoplite were not run or polled; review gate is user opt-in.

The internal constructor launch controls are opt-in; normal app callers and
settings/bridge behavior stay unchanged. Alpha.306 is retained under the
zero shipped-product-effect diagnostic/test rule. No commit, push, PR, merge,
app release, runtime publication or driver/global power change was performed.

## Later run on the friend's laptop

A portable Windows diagnostic bundle is ready:
`scratch/nemotron-performance/MeThemLiveDiagnostics-20261016.zip`
(24,869,746 B, SHA-256 `940f6eb5a3c8e040f5de289cc7067de5238e2ca23865102666efdf259f694ab9`),
double-click `Diagnose.cmd`, tracked builder/launchers in `tools/build_live_diagnostics.ps1`
and `tools/live_diagnostics/`. It uses that laptop's existing livefix3/Q4
artifacts, an isolated diagnostic profile and only the included public
fixture. No Python installation, recording access, model download or
saved-settings edit is required. Results include hardware/driver metadata,
actual resolved device, affinity and warm repeat RTF.

Once available: run on AC power with Recorder closed, keep power mode unchanged,
then compare `auto-default`, `cpu-default`, `cpu-performance`,
`cpu-performance-ht`, `vulkan-default` and `vulkan-performance`. A custom data
root can be supplied to `Run.ps1 -DataDir`. Preserve the reports, including failures.
Then decide whether to fix GPU discovery/driver fallback, select a backend,
tune hybrid CPU placement, or develop and validate an optimized CPU runtime.
A separate 15-20 minute real Call is still necessary before claiming live stability.

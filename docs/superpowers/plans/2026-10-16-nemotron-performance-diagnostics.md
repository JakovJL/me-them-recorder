# Nemotron Performance Diagnostics Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Produce a tested, reproducible diagnostic runner and measure native Nemotron streaming across backend and child CPU-affinity configurations before changing product defaults.

**Architecture:** Extend the existing privacy-preserving `tools/live_benchmark.py`, retaining its manifest/WER mode. Add opt-in child process launch controls and a dependency-free Windows topology helper. Measure native protocol service time separately from paced waiting and report paired-channel load explicitly. Existing app behavior and published runtime artifacts remain unchanged in this diagnostic phase.

**Tech Stack:** Python 3.12, ctypes Win32 APIs, existing JSON-lines sidecar protocol, NumPy/soundfile, pytest. No frontend changes or runtime rebuild in this phase.

## Global Constraints

- Covers: TRN-003, TRN-008, NFR-008.
- Work only in `C:\Users\Yakau\.codex\worktrees\nemotron-performance\me-them-recorder`, branch `codex/nemotron-performance`, base main `d44c516` / alpha.306.
- User has no access to the friend's laptop now. Prepare a later-run procedure; do not claim that machine passed.
- No real-profile edits, downloads by the app, source audio mutation, global environment changes, global affinity/priority/power changes, commit/push/PR/release.
- Keep transcript/reference content out of diagnostic output and worker briefs; hashes and aggregate metrics only.
- Do not send unsupported `n_threads`/`cpu_threads` fields and claim an effect. The installed livefix3 wrapper does not consume those fields.
- Affinity is child-only, applied before model/session initialization, with readback. Discover physical core identities; never hardcode first-N logical CPU assumptions.
- Restrict this stage to diagnostics and opt-in internal launch options. Product default selection and user-facing controls require their own evidence-based follow-up plan.

## Task 1: Child topology and verified launch controls

**Files:** create `transcribe/runtime_cpu.py`; modify `live_runtime_client.py`; test `tests/test_live_runtime_cpu.py` and `tests/test_live_runtime_client.py`.

**Interfaces:** `CpuSet(group, logical_index, core_index, efficiency_class)`; `cpu_sets()` returns Win32 topology; `select_affinity(cpu_sets, allowed_mask, policy)` accepts `physical`, `performance`, `performance-ht`; `apply_process_affinity(process, mask)` checks allowed CPUs and reads back the child's actual mask. `LiveRuntimeClient` gains optional `cpu_affinity: int | None = None` and `vulkan_devices: tuple[int, ...] | None = None`; defaults preserve the old launch/wire behavior. A Vulkan selection changes only the child's copied environment through `GGML_VK_VISIBLE_DEVICES`.

- [ ] Test different physical cores vs HT siblings, hybrid classification, allowed-mask intersections, invalid/empty masks, unsupported groups, and failure cleanup. Example contract:

```python
topology = [CpuSet(0, 0, 0, 1), CpuSet(0, 1, 0, 1),
            CpuSet(0, 2, 1, 1), CpuSet(0, 3, 1, 1), CpuSet(0, 4, 2, 0)]
assert select_affinity(topology, 0b11111, "performance") == 0b00101
assert select_affinity(topology, 0b11111, "performance-ht") == 0b01111
```

- [ ] Implement controls without changing process-wide environment or the parent mask; kill/wait only a newly spawned diagnostic child when applying its requested affinity fails.
- [ ] Run focused tests once after integration; investigate failures before repeating.

## Task 2: Extend the existing benchmark

**Files:** modify `tools/live_benchmark.py`, `tests/test_live_benchmark.py`.

**Interfaces:** preserve `BenchmarkSample`, `load_manifest`, `run_sample`, and default CLI behavior. Add `--context-right {0,3,6,13}` (default 13), `--paired` (exactly two samples, distinct me/them), `--repeat` (positive integer), `--cpu-policy {default,physical,performance,performance-ht}`, `--cpu-mask` (explicit positive mask), and `--vulkan-device` (one enumerated index). Save requested vs resolved backend, source-derived thread estimate clearly labeled as inferred, actual affinity, runtime/model hashes, service time, load/start time and paced queue delays. Paired RTF denominator is the pair's wall audio duration, not the sum of track durations. Preserve reference/hypothesis hashes and WER, without transcript output. Failed setup or samples must save a failure report and exit nonzero.

- [ ] Test paired denominator with unequal/overlapping channels and a fake clock/client, exclusion of paced sleeps from service time, context forwarding, requested/resolved backend separation, nonzero failure status, and privacy of output.
- [ ] Implement paired execution through the same existing `LiveRuntimeClient` wire methods; each sample's language remains its actual configured locale.
- [ ] Verify compatibility with existing manifest tests and CLI `--help`.

## Task 3: Native measurements and documentation

**Files:** this plan; `docs/research/2026-10-16-nemotron-performance-handoff.md`; create `docs/testing/2026-10-16-nemotron-performance.md`; update relevant `BACKEND.md`, `README.md`, `AGENTS.md` counts if tests increase.

- [ ] Use the installed sidecar read-only, SHA-256 `388ac9c637b74aca81bb875a03b0eafa5417d28ddc5d3693c622fa8c707adc43`, and the installed Nemotron Q4 model. Place only public synthetic fixtures and aggregate results in ignored `scratch/nemotron-performance/`.
- [ ] Run a short CPU/default, CPU/physical, CPU/two-physical-core mask comparison, then auto/dGPU and Vulkan restricted to Iris Xe. Verify selected device from child logs rather than the post-filter Vulkan index alone. Run one and paired channels, R=13. Screen with short audio before expensive sustained checks.
- [ ] Record every command and result path. Report source SIMD policy separately from unverified compiled binary capabilities. Keep local throughput separate from physical Call/UI and friend-device acceptance.
- [ ] Independently run focused pytest and `tools/req.py --check`, then update the handoff with implemented interfaces, exact outputs, limitations and next action.

No commit is included in this plan because the user's current request did not authorize one. Retain all changes and task artifacts for review and continuation.

## Task 4: Controlled CPU compiler-feature experiment (added after measurements)

The native matrix showed current strict CPU RTF near 2 while Iris/RTX were
faster than real time. Resolve the SIMD candidate with a controlled experiment
rather than choosing a product default from source flags alone.

**Files/artifacts:** task-owned external
`C:\Users\Yakau\.codex\scratch\nemotron-native-build\`; no tracked C++/release
artifact changes. The baseline and AVX2 variants must share source, compiler,
Release/static options, Vulkan=OFF, and input fixture. Only SIMD options vary.
Use a small `MeThemCpuFeatures` target to observe actual compiled AVX2/FMA/F16C.

- [x] Download hash-verified official LLVM-MinGW 20261006 (Clang 23.1.3),
  target-local CMake 4.4.4/Ninja 1.13.2, and the pinned source archive. Hashes
  and installation paths are in the handoff. Do not modify system toolchains.
- [x] Finish `b-base` with conservative defaults; keep its CMake cache and logs.
- [x] Configure and link `b-avx2` with the same arguments and explicit
  `-DGGML_AVX=ON -DGGML_AVX2=ON -DGGML_FMA=ON -DGGML_F16C=ON
  -DGGML_BMI2=ON -DGGML_SSE42=ON`; native/AVX512 off. Feature probe run:
  b-base zero SIMD, b-avx2 all target flags on.
- [x] Generate diagnostic-only manifests bound to each new executable hash;
  benchmark both with explicit CPU backend, identical R=13 paired fixture,
  default and two-physical-core masks. Keep new-build comparisons distinct
  from the installed MSVC artifact.
- [x] Record transcript hashes/WER and service times, then choose the next
  optimization step. Do not distribute these prototypes as app runtime updates;
  source compatibility, compiler differences and missing field acceptance
  remain explicit limitations.
- Result (2026-10-17): ≈4× strict-CPU speedup from SIMD flags alone,
  identical transcripts, WER 0.0 (SIMD section of
  `docs/testing/2026-10-16-nemotron-performance.md`). Next optimization step
  is an owner decision: livefix4 runtime rebuild with explicit SIMD flags via
  the release pipeline (MSVC toolchain required, absent locally), optionally
  after the friend's portable diagnostic run.

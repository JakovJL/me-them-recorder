# Nemotron Live Performance Implementation Plan

> **For agentic workers:** Execute in the existing workspace; the owner has requested implementation and testing in this session.

**Goal:** Compare safe execution policies for two-channel live Nemotron and implement only a product change supported by evidence and protected against regressions.

**Architecture:** Compare independent native sidecars using public paired audio, the pinned runtime and model. A product optimization must act on the actual live recording path, preserve recording and session ownership, and never interrupt a recording to calibrate or switch the backend.

**Tech Stack:** Python 3.12, Windows 10/11, transcribe.cpp sidecar, pytest and existing benchmark harness.

## Global Constraints

- Stay in this workspace on `codex/nemotron-live-adaptive-performance`; preserve pre-existing dirty changes. No push, release, merge or PR.
- No private audio, settings changes, online providers, or hardware configuration changes for benchmarks.
- CPU selection must respect the allowed process mask and fall back safely on unavailable topology.
- A benchmark cannot use the shared sidecar or unload an active recording's model.
- A local non-hybrid CPU cannot establish the effect of P-only on a hybrid CPU; CPU/GPU service time is not end-to-end live latency.

## Acceptance criteria

- [x] Record warm paired throughput, actual device and CPU masks for the available local CPU, Intel integrated GPU and NVIDIA GPU, plus text-quality results; distinguish measured evidence from hypotheses. See `docs/testing/2026-10-29-nemotron-backend-comparison.md`.
- [ ] A candidate optimization is integrated into the real live Nemotron path and tested for fallback, error handling, shared-worker lifecycle, fast Stop/Start and saved audio integrity.
- [ ] Never switch the model or backend during a recording. Do not run a competing calibration during capture or destroy an existing sidecar session.
- [ ] Automatic selection must not rely on a hardware name or a single noisy cold measurement; failures, invalid results or unavailable device leave a working baseline.
- [x] No material accuracy regression on public fixtures; separately report that fixtures do not validate real meetings or the inaccessible Intel UHD computer.
- [ ] Run focused relevant tests and native two-channel checks, update matching contract docs and alpha version for user-visible behavior, and conduct one bounded read-only OpenCode review.
- [ ] Leave BUG-055 open unless the actual affected scenario is demonstrated fixed. Report any unmet criteria without describing them as passed.

## Work packages

- [x] Run the existing isolated two-channel benchmark using the current CPU policy on CPU, Intel and NVIDIA; include multiple warm repetitions and inspect actual selected devices.
- [x] Apply the owner's requested policy to the shared Live Runtime: prefer one logical processor on each highest-performance core exposed and allowed by Windows, retaining physical-core behavior on homogeneous CPUs and an inherited-mask fallback on topology/API failure. This process also handles offline Nemotron and native Parakeet/GigaAM; GPU backend selection remains unchanged. This does not prove BUG-055 fixed.
- [x] Verify hybrid P/E, homogeneous SMT, restricted allowed masks, topology failure and both CPU/Vulkan launches with focused tests; exercise the actual shared sidecar locally with the public two-channel fixture. Local hardware has no E-cores and cannot validate the hybrid speedup.
- [ ] Decide which candidate is supported by the measurements and investigate lifecycle before changing code. The comparison prototype and lag-log fix exist; automatic product selection is not implemented because resource admission and cancellation across competing operations are not yet safe.
- [ ] Add focused regression tests for the actual automatic integration and failure cases. The separate lag-log fix and comparison prototype have targeted tests; full automatic integration remains outstanding.
- [ ] Document measured results and limitations and complete product acceptance. A bounded read-only OpenCode review timed out; independent read-only reviews found BUG-063/064 and weaknesses in the initial comparator.

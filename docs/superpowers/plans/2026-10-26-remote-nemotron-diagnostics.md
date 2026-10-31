# Remote Nemotron Live Diagnostics Implementation Plan

> **For agentic workers:** Implement the bounded diagnostic-tool task below in the existing workspace. The lead agent owns diagnosis, evidence, and verification; OpenCode owns only the launcher and packaging changes.

**Goal:** Produce a portable comparison of the current product affinity policy and performance-core placement on CPU and auto-selected graphics, without changing recorder settings.

**Architecture:** Reuse `tools/live_benchmark.py` and its public paired-channel fixture. Bind the launcher to the runtime version in `config.py` during packaging; collect hardware and separate native service timing from real call acceptance.

**Tech Stack:** Python 3.12, existing PyInstaller environment, Windows PowerShell 5.1.

**Covers:** TRN-003, TRN-008, NFR-008. Related report: `docs/testing/2026-10-26-remote-nemotron-live-log.md`.

## Global Constraints

- One workspace, no extra clones or worktrees; preserve existing untracked work.
- Do not change the application's backend, affinity policy, settings, recording lifecycle, or version. This task changes diagnostic/build tools and documentation only.
- All generated build artifacts go under ignored `build/` and `release/`.
- Use public fixture audio only; never include private recordings, transcripts, settings, credentials, or user logs in the package or external review.
- Keep paired-channel RTF accounting, R=13, exact executable/capability verification, two repeats, resolved backend, and applied affinity reporting.
- Owner's hardware measurements verify the package; they do not establish performance on the remote computer.

## Task 1: Repair and package the portable comparison

**Files:**
- Modify: `tools/live_diagnostics/Run.ps1`, `tools/live_diagnostics/Diagnose.cmd`, `tools/build_live_diagnostics.ps1`.
- Create: `tools/live_diagnostics/README.md` (source for packaged `README.txt`).

**Interfaces:** Existing benchmark arguments `--backend auto|cpu`, `--cpu-policy default|physical|performance`, `--paired --repeat 2 --context-right 13 --no-realtime`. The package contains `runtime-version.txt` derived from `config.LIVE_RUNTIME_VERSION`; installed model/runtime files are read explicitly from the chosen data directory.

- [x] Replace the old hardcoded livefix3 runtime with the packaged version pin. Fail clearly on a missing or invalid pin, runtime, model, or benchmark executable.
- [x] Run `auto-physical`, `cpu-physical`, `auto-performance`, `cpu-performance`; full mode additionally runs `auto-default` and `cpu-default`. `default` in the benchmark means unrestricted, while `physical` reproduces the current product policy.
- [x] Save exact CPU/GPU/driver/OS metadata, runtime version/hash, per-case reports, exit codes, warm paired RTF, applied masks, and inferred thread counts. Preserve all reports and return failure if any case fails; the CMD wrapper preserves that exit after its pause.
- [x] Scope and restore `ME_THEM_DATA_DIR`, including failure paths. Use a unique results directory and retain the original app profile.
- [x] Package using the configured app/runtime versions and tracked Markdown instructions; place PyInstaller work in `build/live-diagnostics` and the portable output under `release/live-diagnostics`.

## Task 2: Validate and deliver

- [x] Run focused existing benchmark/topology tests (60 passed):

```powershell
.venv\Scripts\python.exe -m pytest tests/test_live_benchmark.py tests/test_live_runtime_cpu.py -q
```

- [x] Parse the PowerShell sources with Windows PowerShell 5.1 and build the actual portable package:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File tools/build_live_diagnostics.ps1
```

- [x] Verify ZIP membership/checksums, absence of private data, and the current runtime pin. Run `Run.ps1 -Quick -DataDir D:\PROGS\proj\me-them-recorder` from the package against the installed livefix4 runtime and public fixture. Also check missing-runtime failure and restoration of an existing environment value. All four native cases passed without Python in PATH; invalid pin/model and absent-environment probes passed.
- [x] Attempt one bounded read-only OpenCode review of tool changes only. It timed out after 180 seconds without findings or a final answer: review unavailable, **not passed**. The lead completed local code verification; requirement links and whitespace checks passed.
- [x] Record the log facts, missing measurements, package smoke results, and exact remote procedure. Keep the remote performance bug open until same-machine comparisons and a real call are available.

## Remote acceptance (pending access)

- [ ] Close the recorder, connect AC power, extract the portable ZIP, and run `Diagnose.cmd -Quick` on the affected computer.
- [ ] Compare the actual device and warm paired RTF across physical/performance policies and auto/CPU. A lower RTF identifies throughput headroom; it is not measured visible-text latency.
- [ ] Confirm the chosen candidate in a real live call before changing any product default or declaring the delay fixed.

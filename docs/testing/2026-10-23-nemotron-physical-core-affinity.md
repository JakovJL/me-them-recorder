# Nemotron: one native thread per physical core (alpha.348)

Covers: TRN-003, TRN-008, NFR-008.

Date: 2026-10-23 (Europe/Moscow). Bug: BUG-047 in `docs/plans_bugs.md`.
Earlier diagnostics: [2026-10-16 report](2026-10-16-nemotron-performance.md).

## Result

The product sidecar now starts on one logical CPU per physical core
(`live_runtime_client.default_cpu_affinity`, policy `physical`). On the owner's
laptop this is mask `0x55` (4 of 8 logical CPUs). Live streaming, the
post-Stop Nemotron final and the native final all use this shared client.
Transcripts are byte-identical. On this hardware the live path is 2–4× faster
and the final pass 2.3× faster.

## Why

Pinned transcribe.cpp `63a44d9` sizes its ggml thread pool with
`default_n_threads()` = `min(8, CPUs in the process affinity mask)` and
re-evaluates it on every encoder/decoder step
(`configure_sched_n_threads`, `src/transcribe-batch-util.cpp`). The RNN-T
predictor/joint stays on CPU even with Vulkan. On a 4-core/8-thread CPU the
runtime therefore ran 8 lockstep threads, two per core. Under ordinary
desktop load (browser, call client, other apps) one descheduled thread
stalls the whole step barrier. The 2026-10-16 matrix ran on an idle machine,
where all 8 threads were marginally best for strict CPU. These replays ran
with about 34% background CPU load, which is closer to a real call.

The other common ggml/ML runtimes default to physical cores: llama.cpp
`common_cpu_get_num_math()` (physical cores; P-cores only on hybrid Linux),
whisper.cpp `min(4, hardware_concurrency)`, PyTorch intra-op threads (4 in
this project's `.venv` on the same CPU).

## Setup

- Hardware: Intel i5-11300H (4 cores / 8 threads), RTX 3050 Ti Laptop 4 GB as
  `Vulkan1`, AC power, Windows "Balanced" plan.
- Runtime `transcribe-cpp-0.2.3-63a44d9-protocol-1-livefix4`; executable
  SHA-256 prefix `ab4cb02d75c5edb7` (the validated livefix4 artifact).
- Model `nemotron-3.5-asr-streaming-0.6b-Q4_K_M`, language `auto`, R=13.
- Live replays use the real `StreamingCoordinator` with the live silence gate.
  The me/them tracks are interleaved in 320 ms batches as fast as the runtime
  answers (no real-time pacing; model load excluded). Source: the owner's
  saved Call `meeting_2026-10-20_10-01-34` (Opus, 48 kHz). In the
  unrestricted app this 27-minute session had logged a peak live lag of
  57.9 s on the same RTX path.
- Only timing aggregates and SHA-256 prefixes of the joined segment text are
  recorded. No transcript text is stored here.
- RTF = processing time / audio duration; below 1 means faster than real time.

## Live path, first 120 s of the real Call

| Backend | CPU mask | RTF (runs) | Text SHA-256 prefix |
|---|---|---|---|
| Vulkan1 (RTX) | unrestricted (8 logical) | 0.733, 0.674 (gate off), 0.493, 0.389 | `31aa4c62e50cebb8` |
| Vulkan1 (RTX) | `0x55` (4 physical) | 0.197, 0.233 | `31aa4c62e50cebb8` |
| Vulkan1 (RTX) | `0x5` (2 physical) | 0.181, 0.168, 0.193 | `31aa4c62e50cebb8` |
| Vulkan1 (RTX) | product client, `0x55` applied | **0.153** | `31aa4c62e50cebb8` |

Unrestricted per-feed p95 was 300–690 ms (max 2.3 s). With `0x55` it was
about 100–165 ms. During an unrestricted run on the public JFK fixture the
RTX averaged 22% utilization, mostly in P5 (≈830 of 2100 MHz). The step
latency was CPU-side, not GPU-bound.

Strict CPU backend, first 60 s of the same Call:

| CPU mask | RTF | Text SHA-256 prefix |
|---|---|---|
| unrestricted (8 logical) | 1.178 (slower than real time) | `f7df686578933490` |
| `0x55` (4 physical) | **0.385** | `f7df686578933490` |
| `0xf` (2 physical × 2 HT) | 0.501 | `f7df686578933490` |

## Nemotron final pass (`transcribe.offline.decode_recording`)

Saved Call `meeting_2026-09-10_20-01-13`, 175 s, both tracks, product replay
path (speech-span gate, R=13, Q4_K_M, `auto` backend → Vulkan1), runs ABAB:

| CPU mask | Seconds | RTF | Segments | Text SHA-256 prefix |
|---|---|---|---|---|
| unrestricted | 57.2, 57.0 | 0.327, 0.326 | 42 | `0033e7f7e6e4b13b` |
| `0x55` | 25.7, 24.9 | 0.147, 0.142 | 42 | `0033e7f7e6e4b13b` |

## Limitations

- One laptop and two saved recordings. Absolute unrestricted numbers swing
  with background load (0.39–0.73 for the same input); the restricted runs
  stayed within 0.15–0.23.
- During this session one leftover single-threaded `find` process also held a
  logical CPU. It was present in both arms of every A/B.
- Hybrid P/E CPUs were not measured. The product uses `physical` (all
  physical cores, E-cores included, HT siblings removed), not P-core-only
  `performance`. Confirm on a hybrid laptop with the portable diagnostic ZIP
  (`--cpu-policy physical` vs `performance`).
- Not a physical capture/GUI acceptance. The next real Call log line
  `live: streaming model loaded … cpu_affinity=0x55` confirms the applied mask.

## Side observations from the same review (no product change)

- Language `ru` instead of `auto` (300 s, same Call, `0x55`): `auto` emitted
  three Ukrainian-letter words in one greeting; `ru` emitted none. The same
  10 Latin-script terms survived in both runs.
- Live linear 48→16 kHz resampling versus soxr HQ changed about 4% of words
  with no consistent direction. This is not a quality lever.
- `R=6` live with `0x55`: RTF 0.198 (p95 ≈70 ms, no spikes) at roughly 1.1 s
  less lookahead. The text differs slightly from R=13 (262 vs 258 words).
  This is an option for later, not a default.

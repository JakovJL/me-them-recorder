# Stack refresh, idle load and clean exit (2026-12-24)

Covers: TRN-003, TRN-008, NFR-006, NFR-008, APP-001.
Bugs: BUG-092, BUG-107, BUG-108 (`docs/plans_bugs_archive.md`).

## Setup and limits

- Intel i5-1335U (2 P cores with HT + 8 E cores), Iris Xe, 40 GB RAM, Windows
  11 build 26300, Python 3.12.10. **No NVIDIA GPU:** nothing here says anything
  about CUDA, WhisperX, CTranslate2 or pyannote.
- Engine runs feed public speech samples from the transcribe.cpp repository
  through the product `LiveRuntimeClient` at R=13. Old and new builds
  alternate, one at a time. RTF is processing time divided by audio time.
- Window runs start the real app on a throwaway `ME_THEM_DATA_DIR`. Load is CPU
  time of the whole process tree as a share of one core. It moves with the CPU
  frequency, so only alternating runs are compared.
- The probe scripts were temporary and are not in the repository.

## Component decisions

| Component | Pinned → newest | Decision |
|---|---|---|
| PySide6 (Qt WebEngine) | 6.10.2 → 6.12.1 | **6.11.3.** Chromium security patches move from level 144 to 155; the Qt advisory of 2026-12-07 names 6.11.3 as the fixed release. From 6.12 on WebEngine ships as a separate package, which is a packaging change of its own |
| Pillow | 12.3.0 → 13.0.0 | **Updated.** OSV lists critical advisories for 12.3.0, almost all fixed in 13.0.0. The app only opens its own icon |
| pytest | 8.3.3 → 9.2.0 | **Updated** (tests only) |
| Vite / plugin-svelte / Svelte / jsdom | 5.4.21 / 4.0.4 / 5.56.5 / 29.1.1 → 8.4 / 7.4 / 5.63 / 31.3 | **8.4.4 / 7.3.3 / 5.61.1 / 31.3.0**, the newest releases at least a week old. Vite 5 has a critical dev-server advisory without a fix. Production build 31–47 s → 3–6 s |
| transcribe.cpp | 0.2.3 → 0.6.0 | **Kept**, see below |
| pywebview | 5.2 → 6.2.1 | **Kept.** 6.2.1 no longer aborts on exit but still hangs (BUG-107), renames the internals `gui/qt_window.py` uses, and shows no measured gain |
| torch, torchaudio, transformers, huggingface_hub | 2.8.0, 2.8.0, 4.57.6, 0.36.2 | **Blocked** by WhisperX 3.8.6, its newest release (`torch~=2.8.0`, `huggingface-hub<1.0.0`). OSV lists advisories about loading untrusted checkpoints; the app loads a fixed set of model repositories |
| ctranslate2, pyannote.audio | 4.8.2 → 4.9.4, 4.0.7 → 4.2.0 | **Kept.** They need an NVIDIA machine and a new Local Runtime build |
| soxr | 1.1.0 → 1.2.0 | **Kept.** Bit-identical output on a 10-minute signal, not faster (80 vs 87 ms) |
| Other pinned Python packages | patch or minor | **Kept.** OSV lists no advisory for the pinned versions; their change logs were not reviewed one by one |
| filelock (not pinned, comes with huggingface_hub) | 4.2.4 → newest | Updated in the local `.venv`; a new install gets the current version by itself |

## transcribe.cpp 0.6.0 against 0.2.3

The wrapper `live-runtime/src/main.cpp` links with 0.6.0 unchanged (official
`windows-x86_64-cpu-vulkan` build). Transcripts were identical in every run.

| Path | 0.2.3 | 0.6.0 |
|---|---|---|
| Nemotron live, two channels, Vulkan, RTF (median of 4) | 0.383 | 0.378 |
| Same, private memory | 1199 MB | 1176 MB |
| Nemotron, one channel, CPU, RTF (2 runs of 8 s) | 0.229, 0.220 | 0.263, 0.255 |
| Parakeet v3 offline, 34 s, Vulkan, RTF (median of 3) | 0.039 | 0.036 |
| Parakeet v3 offline, 34 s, CPU, RTF (2 runs) | 0.111, 0.114 | 0.111, 0.119 |
| Same, peak committed memory | 1324 MB | 874 MB |

So the update buys no speed on this hardware and about 450 MB of memory on PCs
without a GPU. It would cost a new runtime release that every user downloads.
Two things would change the answer: a CPU-only memory problem, or a model that
only the new engine runs (GigaAM v4 for Russian). An earlier CPU run with RTF
1.49 for 0.6.0 did not reproduce and is discarded.

## Cores for the engine on a hybrid CPU

Nemotron live, two channels, Q4_K_M, R=13, pinned runtime. All transcripts
identical.

| Case | Mask | RTF | CPU s per audio s |
|---|---|---|---|
| Vulkan, idle machine | `0xff5` (2 P + 8 E, before) | 0.387 | 0.67 |
| | `0x5` (2 P, **after**) | 0.353 | 0.21 |
| | `0xf` (2 P with HT) | 0.574 | 0.81 |
| | `0xff0` (8 E) | 0.401 | 0.70 |
| Vulkan, 4 busy background processes | `0xff5` | 0.651 | 2.07 |
| | `0x5` | 0.387 | 0.24 |
| CPU backend, idle machine | `0xff5` | 0.294 | 2.07 |
| | `0x5` | 0.411 | 0.75 |

At real-time pace through the product client the engine went from 73 % to 22 %
of one core, and both channels were ready after 52 ms instead of 90 ms
(median). The Parakeet offline pass on Vulkan keeps its speed (RTF 0.039) on
3.5× less CPU time. The CPU backend needs all cores, so the mask follows the
backend. Not measured: CPUs with three or more P cores and NVIDIA GPUs. With
four or more P cores the mask does not change.

**Superseded on 2026-12-25: one P core (`0x4`) instead of two.** This comparison
did not look at the microphone. On battery the Windows audio engine needs a P
core for the driver's processing, and recognition on both cost the microphone
0.5-2 % of its audio; on one it is 0-0.2 % (BUG-102). Speed on battery, two
channels: RTF 0.56 on one, 0.51 on two, 0.58 on eight E cores; under four busy
processes 0.50, 0.45 and 0.47. CPU seconds per audio second: 0.26, 0.33 and
1.05. The pass after Stop is not slower. All transcripts identical.

## Idle load of the record screen

| State (before → after, two alternating runs each) | Share of one core |
|---|---|
| Window without focus | 37 %, 39 % → 14 %, 19 % |
| Window in focus, room with some sound | 32 %, 47 % → 42 %, 23 % |
| In the tray | 1–3 % both |

A focused window saves only while the room is silent. Stopping the disc's loop
entirely left 1 %, so the disc was the whole load; replacing its drawing calls
with empty ones changed almost nothing, so the cost is the produced frame.

## Exit

Before: 8 of 8 tray exits aborted (code 3), exits from the page aborted or hung.
After: 7 of 7 ended with code 0 in 0.3–0.5 s on Qt 6.10.2 and 6.11.3.
Per-pixel window transparency on Qt 6.11.3 was checked on screen: the same
pixel values as on 6.10.2.

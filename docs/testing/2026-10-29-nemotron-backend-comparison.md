# Nemotron two-channel backend experiment

Date: 2026-10-29. Related: BUG-055, TRN-003, TRN-008, NFR-008.

## Scope

This experiment uses the public 11-second `jfk.wav` fixture on both overlapping
channels, the local Nemotron 3.5 Q4 model and the pinned livefix4 runtime at
right context 13. It does not read meeting audio or change recorder settings.
The machine has an Intel i5-11300H, Intel Iris Xe and NVIDIA RTX 3050 Ti.
It does not have a hybrid P/E CPU: `physical` and `performance` both select
the same mask `0x55`. Neither these results nor the source log proves what
would happen on the inaccessible affected Intel UHD PC.

## Native measurements

Three unpaced paired runs, service RTF (lower is faster):

| Backend | Run 1 | Run 2 | Run 3 |
|---|---:|---:|---:|
| Intel Iris Xe Vulkan | 0.321 | 0.350 | 0.398 |
| CPU, physical | 0.296 | 0.295 | 0.272 |
| NVIDIA RTX Vulkan | 0.13 | 0.13 | 0.13 |

All six channel results per case reported WER 0 against this public fixture.
GPU indices were independently identified from the pinned sidecar's native
stderr: visibility index 0 is Intel Iris Xe and index 1 is NVIDIA. After
filtering, `Vulkan0` alone is not a physical-device identity.

In two capture-paced runs, Intel's service RTF was 0.57/0.46 and maximum
feed-queue admission delay 1.46/0.29 seconds; CPU was 0.32/0.28 and
0.43/0.03 seconds. Both ended without an accumulated feed queue. These short
replays do not measure text-display latency or represent a full conversation.

A separate 66-second capture-paced run repeated the same public clip six
times per channel. CPU service RTF was 0.268 with peak/final queue delay
0.265/0.0004 seconds; Intel Iris Xe was 0.478 with 0.927/0.232 seconds.
WER was 0 on each channel for both. This is one repeated synthetic input,
not independent speech and not a substitute for a real call.

The initial experimental sequential selector, after one warm-up and two measured
paired runs per candidate, selected CPU over Intel on a repeated run (median
RTF 0.306 versus 0.379), and retained NVIDIA over CPU in another run (0.127
versus 0.402). After review, the selector was strengthened to test both orders
using independent sidecars. On Intel, the repeated experiment observed CPU
RTF 0.321/0.326 versus Vulkan 0.377/0.355, so its conservative 15% threshold
was not met in both orders and it kept the baseline. These results illustrate
run-to-run variation. The two-order NVIDIA test retained the GPU: warm RTF
0.127/0.141 versus CPU 0.306/0.314. The selector does not change the application's backend;
heat and background load may still bias its preliminary output, and the
short fixture is not production acceptance.

## Product status and remaining acceptance

Interview workers now log their own sampled peak/final lag even after their
generation is retired. This improves observability; it does not establish the
cause or cure of the reported delay.

The recorder still uses its existing automatic backend. The shared Live Runtime
now prefers the highest-performance allowed CPU core class; this has not been
measured on a hybrid CPU. Automatic in-app calibration is **not integrated**: a safe version
needs resource admission and cancellation across recording, native replay,
imports, prewarming, model changes and app exit, plus a bundled public fixture
and cache invalidation. Starting an uncoordinated extra sidecar can compete
with or unload a recording's model. The single-machine fixture also cannot
validate P-only on a hybrid CPU or actual end-to-end Interview latency.
BUG-055 remains open.

## Shared runtime policy check, 2026-10-30

The product's shared runtime now selects one logical CPU from each allowed
core in the highest reported efficiency class. A local native smoke used the
actual shared client and live-gated coordinator with the public 11-second
fixture fed to both channels. Auto resolved NVIDIA Vulkan1; a separate run
used strict CPU. Both returned text segments for `me` and `them` and showed
the verified child affinity `0x55`, identical to the prior policy on this
non-hybrid laptop. Hybrid topology and restricted masks are covered by tests;
performance and live behavior on the unavailable hybrid computer are not
measured. GPU selection remains unchanged.

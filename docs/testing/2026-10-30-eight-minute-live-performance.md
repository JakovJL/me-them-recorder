# Eight-minute Nemotron performance check

Date: 2026-10-30. Related: BUG-055, TRN-003, TRN-008, NFR-008.

## Scope

On the owner's i5-11300H laptop (four physical cores, eight logical processors,
no P/E core classes), the public 11-second JFK sample was repeated 44 times
to make 484 seconds, fed concurrently to the `me` and `them` channels.
This is a synthetic sustained load: the two channels contain the same speech,
not two people in a real meeting. The local Nemotron 3.5 Q4 model and pinned
livefix4 runtime were used, with context R=13 and applied CPU affinity 0x55.
The three native comparisons ran sequentially in capture-paced mode. Each is
one run; background load, temperatures and run order were not controlled.

## Native two-channel feed results

| Device | Service RTF | Peak queue before a feed | Queue p95 | Queue before last feed | WER me/them |
|---|---:|---:|---:|---:|---:|
| Intel Iris Xe Vulkan | 0.472 | 2.33 s | 0.27 s | 0.27 s | 0 / 0 |
| CPU | 0.523 | 20.17 s | 4.38 s | 0.12 s | 0 / 0 |
| NVIDIA RTX 3050 Ti Vulkan | 0.245 | 1.10 s | 0.003 s | 0.06 s | 0 / 0 |

Service RTF is the total native request time divided by the overlapping audio
duration. Peak/p95/final measure admission delay before a pair of feed calls,
not text-display latency; the final reading does not include the last feed or
finalization. Actual wall time including finalization was 486.42 s (Intel),
484.29 s (CPU) and 484.28 s (NVIDIA). CPU's 20.17-second peak recovered by
the last feed; the benchmark has no per-minute history, so its cause and
precise time are unknown. A single pass cannot establish sustained behavior
under every system load.

## Production live worker replay on CPU

An isolated synthetic harness invoked the real `WebApi._run_streaming_live`,
the live-gated `StreamingCoordinator` and real in-memory Interview commit/tail
hooks. The fixture was resampled to 48 kHz and supplied in timestamped 1024-frame
chunks; no microphone, loopback device, real meeting, provider request or
private recording was used. CPU backend was explicitly forced for this test.

The worker finished successfully with no warning events; it emitted 828 live
delta events and produced 51 `me` and 52 `them` committed segments. WER on
the repeated fixture was 0 for both channels. The sampled `live_lag` maximum
was 3.5 s, p95 was 1.2 s and the last sample before Stop was 0.4 s. The first
sample at or after each minute was: 0.5, 0.4, 0.3, 0.8, 0.4, 0.4, 0.4 and
0.4 s. Synthetic input-producer lateness peaked at 0.052 s and ended at
0.001 s. The worker test includes model startup and uses a different workload
from the native comparison, including the live gate and resampling, so the
20.17 s native peak and 3.5 s worker peak are not a controlled A/B result.

The `live_lag` indicator is an estimate combining capture backlog and speech
without a text update. It is not the measured time between speaking and seeing
text on the screen. This harness bypasses Windows audio capture, actual
WebView rendering and the real Stop bridge; it cannot establish real-call
latency, P/E performance or the status of the inaccessible Intel UHD computer.
BUG-055 remains open.

Raw local reports and the test-only harness are under the ignored
`build/bug055/long-8min/` directory. They contain only public-fixture
statistics, hashes and aggregate counts; release-building may clear `build/`.

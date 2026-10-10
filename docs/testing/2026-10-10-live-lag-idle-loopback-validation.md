# Idle loopback lag counter: alpha.292 validation

Covers: REC-004, TRN-003.

## Change and failing path

WASAPI can stop delivering loopback chunks when browser playback pauses.
The stream's compact timestamps then freeze, while the recording clock
continues. Comparing that clock with processed audio fabricated an idle
interval of backlog and retained the offset after playback resumed.

The production worker now snapshots the newest captured `Chunk.t_end` for
each channel under its stream lock, including captured chunks awaiting the
drain. `lag_seconds` compares processing with `min(elapsed, capture_end)`.
Pending audio and voiced audio without returned text retain their previous
accounting. Capture, silence gating, native runtime and model are unchanged
by this counter fix. The preceding R=13 throughput change is included in
the same pending branch.

## Real GUI and physical capture

2026-10-10, `meeting_2026-10-10_19-43-02`, isolated `gui-idle292` profile:
real WebView2/frontend, WebApi start/pause/resume/stop, Sound Mapper mic,
Headphone (Realtek) WASAPI loopback, installed livefix3, Nemotron Q4,
Vulkan1, R=13. Instrumentation observes lag and capture cursors; it does
not replace the metric or inject capture chunks. Saved audio is played
through the physical output; both inputs are captured normally.

Schedule: 30 seconds playback, 65 seconds with playback stopped, resume;
pause the application for 8 seconds, resume and play again. Wall time was
160 seconds, recording time 152.172 seconds. Both source tracks persisted
as 7,304,256-frame WAVs; Stop returned successfully in 1.141 seconds and
the configured offline pass completed. The test window exited.

| Phase | Observed peak / final lag | Capture evidence |
|---|---|---|
| Playback | 1.5 / 0.6 s | Both streams advance |
| Idle loopback | 1.6 / 0.5 s | THEM cursor frozen at 30.6273 s, 1,433 chunks; ME continues and commits 13 segments during the idle window |
| Playback resumed | 1.4 / 0.3 s | THEM resumes on compact timestamps; no persistent offset |
| App paused | 0.3 / 0.3 s | Recording clock and capture freeze |
| After app resume | 1.2 / 0.6 s | Both streams resume normally |

The unchanged legacy clock-only formula, evaluated from the same observed
cursors, would have reached 64.3 seconds during idle and 65.8 seconds after
playback resumed. Those are counterfactual calculations, not a second
recording with the old code. Production log: **peak=1.6s final=0.6s**.
No live failure or forced runtime close occurred. The archive contains
24 ME / 13 THEM committed live segments, without publishing their text.

The probe used the final counter implementation before its cosmetic
version-line bump from alpha.291 to alpha.292. No behavior changed after
this run. Full traces, raw audio and the local harness remain outside git
in `scratch/live-throughput-audit/gui-idle292/` and the temporary folder.

## Regression checks

Seven added cases cover idle capture, compact-timestamp resume, true backlog
on either channel, pending/no-text stalls, mic-only and pause clock behavior,
empty/newest capture edges, and actual worker cursor plumbing. Existing
reentrant in-flight coverage now checks both legacy and capture-cursor
references with and without the live gate. OpenCode's focused run passed
91 cases. Codex independently reviewed the diff and ran the full Python
suite: **1479 passed in 51.11 seconds**. `tools/req.py --check` passed:
61 requirements / 36 acceptance criteria / 43 manual scenarios.
`git diff --check` passed. No frontend source changed in this update;
the prior alpha.290 frontend build and 771-test baseline remain unchanged.

The metric fix meets its physical capture and regression acceptance scope.
Sustained dual-channel compute saturation, runtime failures and word-level
acoustic latency are separate concerns; this run makes no general throughput
or ASR accuracy claim.

## Reviewed merge

Both Hoplite reports for PR #9 reviewed the exact head
ac1db0b7076d00651d66915f85fecaeacfd9c900 against main 8975c958020b941345b4fa2eec94c82e0d3e7d69
and returned LGTM:
[first](https://github.com/JakovJL/me-them-recorder/pull/9#issuecomment-6099974948), [second](https://github.com/JakovJL/me-them-recorder/pull/9#issuecomment-6099988712).
They independently passed 771 frontend tests, the frontend build and req-check;
they explicitly did not run pytest or physical Windows audio capture.
The local evidence above fills those gaps for this counter fix.

The owner authorized merging on 2026-10-10. The reviewed source and tests were
merged unchanged; only task/process documentation was completed in the merge
commit. Permanent cleanup was denied by automatic command approval (blocked by policy).
Synthetic playback video, duplicate benchmark WAVs and the unsuccessful
thread-probe source copy were instead moved into a recoverable local temporary
archive outside the workspace. The captured GUI evidence, its raw tracks,
traces and JSON results remain local and outside git.

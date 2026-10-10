# Live lag counter fabrication on idle loopback — fix plan

> **For agentic workers:** Use executing-plans to implement this bounded fix.
> This document is self-contained: the root cause below is proven with
> per-session arithmetic, not hypothesized. Do not re-litigate it; verify the
> fix against the acceptance criteria.

Covers: REC-004 (live transcript honesty), the live-lag readout contract.

**Goal:** Stop the live-lag readout from fabricating unbounded, unrecoverable
lag while the loopback (them) channel is capture-idle, without hiding real
backlog on either channel.

## Symptom (owner report, 2026-10-10)

"When the second speaker connects (jakov), the lag counter stops working."
The drawer shows fresh text, yet the readout warns "Live text is N s behind"
and the number climbs by ~1 s per second and never comes back down during
the session.

## Proven root cause

`StreamingCoordinator.lag_seconds` measures each *started* stream's backlog
against the session recording clock:

```
backlog_s = elapsed − (timeline_start + orig_ms / 1000)
```

(`transcribe/streaming.py:247-297`; documented in `BACKEND.md` "lag_seconds".)

`orig_ms` advances **only inside `feed()`**. The drain loop calls
`coordinator.feed("them", …)` only when `collect_chunk_samples` returned
samples (`gui/web_api.py:2280-2293`). A WASAPI loopback device delivers **no
chunks at all** while nothing renders on the output (news video paused/ended,
remote side silent in a call — `audio/io.py:99-101` already documents this
for the writer: "restores real gaps (especially loopback silence)"). So:

1. Loopback goes audibly silent → capture delivers no chunks.
2. `feed("them")` is not called → `them.orig_ms` freezes.
3. `elapsed` (session clock) keeps running → `backlog_them` grows 1 s/s with
   no ceiling, although there is no captured-but-unprocessed audio at all —
   silence has nothing to transcribe.
4. `worst = max(me, them)` publishes the fabricated number to `live_lag`
   every second (`gui/web_api.py:2091-2098`); the frontend warns at 10 s
   (`frontend/src/lib/bridge.js:130`, toast once per session).

**It never recovers, even if the audio source resumes:** resumed loopback
chunks continue the stream's *compact* timeline (`t_start = _next_t_end`,
`audio/capture.py:196-200`), so `timeline_start + Σfed_durations` can never
catch up to wall-clock `elapsed`. The accumulated idle gap stays baked into
the reading until Stop.

The "second speaker" correlation is indirect and expected: the second
speaker joining is exactly when the other side's audio goes quiet (video
paused, remote party listens). Mic channels never stop delivering chunks, so
only the loopback side of a Call recording can trigger this.

## Evidence (2026-10-10 sessions, `logs/app.log` + `output/*.json` + opus RMS)

| Session | Duration | Them last text | Logged final lag | Match |
|---|---|---|---|---|
| 11:32 (`meeting_2026-10-10_11-32-14`) | 710.3 s | 421.2 s | 289.4 s (peak 290.4) | 710.3 − 421.2 = 289.1 |
| 11:44 (`meeting_2026-10-10_11-44-18`) | 479.7 s | 355.8 s | 123.6 s (peak 124.4) | 479.7 − 355.8 = 123.9 |

Both `recordings/*_them.opus` files are absolute digital silence (−180 dBFS)
from the freeze point to the end — chunks stopped, the writer zero-padded.
The mic (`me`) captured continuously through the same window. Control: the
2026-10-08 13:40 session (7.5 min, them playing throughout) peaked at 6.4 s —
the machinery keeps up when the loopback never idles.

Both sessions ran the WIP R=13 context (`context_right=13`); the mechanism is
independent of R — do not chase R here.

## Fix semantics (the invariant)

**A channel with no freshly captured audio is not behind.** Backlog must be
measured against *what that stream has captured*, not against the session
wall clock. Real backlog — chunks captured but not yet fed (slow CPU), and
`stalled` (voiced audio fed with no text back) — must remain visible exactly
as today.

## Recommended approach

Give `lag_seconds` an honest per-stream capture cursor and compare the
processed position against it:

- The drain already knows each stream's chunk positions
  (`_stream_timeline_start`, `gui/web_api.py:2184`). Extend it to expose the
  **newest captured chunk's `t_end`** per stream (e.g. pass a
  `capture_end` alongside `timeline_start` into `feed`, or pass a callable
  `capture_cursor(stream_id)` into `lag_seconds`).
- In `lag_seconds`, replace `max(0, elapsed − processed_s)` with
  `max(0, min(elapsed, capture_end_stream) − processed_s)` per stream.
  For the always-delivering mic, `capture_end ≈ elapsed`, so current
  behavior is preserved; for an idle loopback, both sides freeze together
  and the fabricated growth disappears; on resume after a gap, both sides
  resume at the same compact position.
- Keep `stalled_s` and `pending_s` terms unchanged (they are duration-based
  and unaffected by idle gaps).

Acceptable alternative if the cursor plumbing proves invasive: freeze a
stream's backlog growth (exclude it from `worst`) once no new chunks arrived
for a grace period (~2 s), and clamp its backlog to the last value computed
while it was live. Document whichever semantics you ship in `BACKEND.md`.

## Constraints

- Do not hide real lag: the existing reentrancy/in-flight test
  (`tests/test_live_streaming.py::test_streaming_reentrant_lag_includes_inflight_quiet`)
  and the captured-but-unfed backlog semantics must stay green.
- No changes to capture delivery, the live gate, or the native runtime.
- Pause handling must stay correct: during an app pause, elapsed is frozen;
  the cursor must not fabricate lag on resume.
- Keep the one-number-per-recording `lag peak/final` log line
  (`gui/web_api.py:2178`) — owners compare it against what the drawer showed.

## Tasks

- [x] Extend the drain (`gui/web_api.py`) to expose each stream's newest
      captured chunk `t_end` to the coordinator, thread it into
      `lag_seconds` per the recommended approach (or implement the
      documented alternative).
- [x] Unit tests in `tests/test_live_streaming.py`:
      (a) them goes capture-idle (no feeds) while `elapsed` advances —
      `lag_seconds` must stay ≈ 0, not grow 1 s/s;
      (b) them resumes after a gap — lag stays bounded, no permanent offset;
      (c) real backlog still reported when capture outruns feeding;
      (d) mic-only behavior unchanged.
- [x] Update `BACKEND.md` (`lag_seconds` section, ~line 602) to the new
      semantics; check `ARCHITECTURE.md` live-drawer mentions.
- [x] Bump the prerelease counter per `AGENTS.md` versioning (user-facing
      fix), sync version lines, update `release-notes.md` delta.
- [x] Manual verification: Call recording, play audio on loopback, pause it
      ≥ 60 s while speaking on mic, resume — the readout must stay near zero
      and the session's `lag peak/final` log must stay small. Record results
      in `docs/testing/`.

## Acceptance criteria

Execution completed 2026-10-10 in alpha.292. The worker reads each newest
chunk end under its stream lock immediately before publishing lag; the
snapshot includes captured-but-undrained chunks. No grace-period heuristic
or changes to capture/runtime/gating were needed. Independent full suite:
1479 passed; requirement links: 61/36/43. Real WebView2/device verification
with 65 seconds idle, continuing mic speech, source resume and app pause
logged peak=1.6s final=0.6s. Evidence:
`docs/testing/2026-10-10-live-lag-idle-loopback-validation.md`.

1. Idle loopback for N seconds mid-recording adds **0** fabricated lag
   (readout stays at the honest value, typically < 2 s).
2. Resuming the loopback source leaves no permanent lag offset for the rest
   of the session.
3. Real-backlog tests (existing + new) still report lag honestly.
4. The two evidence sessions replayed (or a live reproduction) show
   peak/final lag ≈ the true transcription delay, not `elapsed − last them
   text`.

## Out of scope (separate problem families — do not fix here)

- `streaming runtime failed` sessions (2026-10-09, peaks 486/145/41.7 s):
  an exception kills the drain; the frozen huge lag is a symptom of that
  crash, not of this metric.
- Native throughput/backlog under sustained two-channel speech
  (`docs/superpowers/plans/2026-10-09-native-live-throughput.md` owns it).
- The small honest bump (~8 s) seen at dual-channel onset: compute
  saturation is real lag; not a counter bug.

## Review and closure (2026-10-10)

Both published Hoplite reports reviewed head ac1db0b7076d00651d66915f85fecaeacfd9c900 against
main 8975c958020b941345b4fa2eec94c82e0d3e7d69:
[first report](https://github.com/JakovJL/me-them-recorder/pull/9#issuecomment-6099974948), [second report](https://github.com/JakovJL/me-them-recorder/pull/9#issuecomment-6099988712).
Both returned LGTM within their stated frontend and code-reading scope.
Codex independently checked the capture -> drain -> cursor -> lag path;
local regression and physical-device evidence above cover the counter fix.
The older release-notes finding was real and is fixed in the reviewed head.

The owner authorized review triage, task cleanup and merge. PR #9 was merged
with its reviewed source and tests unchanged; the merge commit records
documentation closure. The separate-task PR and duplicate-review workflow
mistakes are recorded in docs/DEVELOPMENT_WORKFLOW.md. No release was published.
The idle/resume counter scope is complete; sustained throughput and runtime
failures retain their separate scope described above.

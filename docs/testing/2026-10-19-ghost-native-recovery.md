# Ghost native recovery — alpha.336

Covers: INT-011, INT-012, NFR-003.

Follow-up to the alpha.335 framework checkpoint `a6e1524`. BUG-022 exposed an
incorrect success claim after a native restore failure: the saved original state
could be overwritten on another entry, and mouse/capture flags were assumed to
be restored even when Windows calls failed.

## Result

- Failed exit now returns `ghost.restoreFailed` and keeps the original snapshot
  with `restoration_pending=true`. Effective native input/capture flags remain
  truthful. Compositor/minimum-size failures also retain ownership for retry.
- Another entry first retries the old restoration and cannot replace the
  original snapshot while the failure remains.
- Recovery shortcuts remain registered while pending. The window/click-through
  shortcut or ordinary application activation retries restoration and then
  returns through the normal show/restore path. A failed pending restore cannot
  silently become a window hide. Successful recovery removes the Ghost keys.
- All 15 locales contain the recovery message; pending state is volatile and
  does not add a persisted preference. Existing recording/generation ownership
  stays unchanged. AC-INT-009 was also corrected to match the already verified
  fresh-input behavior of manual Full without autostart.
- Sounds remain muted while restoration is pending without changing saved
  preferences. A destroyed HWND clears stale native references and visibility.

## Verification

| Check | Result |
| --- | --- |
| Relevant backend suite | 91 passed: native recovery/window, hotkeys, interview tiers/bridge and recording |
| Relevant frontend suite | 63 passed: Ghost/interview/sound, including failed-exit hydration and pending-state sound suppression |
| Frontend production build | Passed in 8.74 seconds after the final source changes; existing unrelated warnings remain |
| Locale parity | 82 keys, 15 locales, none empty/missing |
| Requirement links | 68 requirements, 43 acceptance criteria, 50 manual scenarios |
| Native production-host check | Passed on Windows 10 Pro 22H2, build 19045.6456 |

The new regression file has six cases: affinity failure and reentry, failed
style restoration with retained recovery hotkeys/tray activation, compositor
failure, minimum-size failure, capture-exclusion refusal and destroyed-HWND
cleanup. Total backend inventory is now 1670 tests (frontend: 924 in 44 files);
the earlier full framework run remains documented
separately. No repetitive full-suite run is claimed for this bounded correction.

The real-host check uses a separate writable profile and production bundle.
Transcript/provider output is synthetic; no microphone or provider request is
used. It repeats capture exclusion, background/input handling, both tier renders,
entry feedback and normal restoration, then injects one affinity-restore error.
The visible error, actual retained affinity `0x11`, original saved affinity `0`,
six retained Ghost shortcuts and rejected reentry were observed. After removing
the injected error, the real app-activation/tray restore callback restored
affinity `0`, cleared the snapshot and unregistered the recovery bindings.

Artifact: `%TEMP%/ghost-recovery-20261019/app_recovery_check.py` and
`app_check.json`; the last report has `failed_reentry_preserves_original=true`,
`relaunch_recovery_pass=true`, `normal_restored=true`, `no_meeting_files=true`
and `passed=true`. Failure injection verifies recovery, not the probability of a
real Windows failure. Framework real-call/conferencing/owner acceptance remains
open as listed in [the framework report](2026-10-18-interview-ghost-mode.md).

## Review

OpenCode/DeepSeek reviewed one read-only snapshot. The initial inline invocation
hit Windows' command-line length limit before model execution; the review moved
to a small snapshot directory. Its first response exhausted the bounded output
budget after four reads, so the same session was asked only to finalize, without
more tools or a repeated review. The final response completed normally. All four
snapshot files remained unchanged.

The reviewer raised two conditional concerns. Stale compositor/minimum-size
bookkeeping after HWND destruction was addressed with explicit cleanup and a
regression. The suggestion to clear a pending background restoration when its
WinForms owner is unavailable was rejected: pywebview 5.2 removes that owner in
`FormClosed`, and the host attaches a new controller to each new window. While a
live HWND still cannot restore its original colors, claiming success and dropping
the snapshot would violate recovery ownership. The pending/error state and
recovery shortcuts intentionally remain available until restoration or explicit
application exit. The reviewer could not verify tray/frontend behavior from its
bounded snapshot; Codex separately checked those paths with the production-host
failure injection and bridge/sound tests above.

No PR, push, release or deployment is part of this local correction.

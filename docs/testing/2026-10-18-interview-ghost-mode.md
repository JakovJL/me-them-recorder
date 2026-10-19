# Interview Ghost framework — local verification

Covers: INT-008, INT-009, INT-010, INT-011, INT-012, INT-013.

Development version: `0.1.0-alpha.335`, branch `codex/interview-ghost-mode`,
based on `745ad22`. The Ghost framework is a local development checkpoint. No PR,
push, installer, release or publication was made. The owner requested the
framework first and verification at the end. Real-call acceptance is still open.

The native restore-failure follow-up is alpha.336; see its
[recovery verification](2026-10-19-ghost-native-recovery.md). Counts and results
below describe the original framework checkpoint.
Real short-input primary/reserve requests were subsequently exercised on the
configured routes; see the [provider smoke](2026-10-19-ghost-real-provider-smoke.md).
That evidence does not replace long-context or actual-call acceptance.
An [isolated owner preview](2026-10-19-ghost-preview.md) is also prepared with
verified model/runtime, an actual runtime handshake and no automatic capture.
Synthetic speech subsequently passed the real Nemotron → Cerebras Quick/Full →
Stop/archive/export chain; see [ASR end-to-end evidence](2026-10-19-ghost-asr-e2e.md).
It used no capture devices and does not close physical Call acceptance.
The alpha.337 [capture-path follow-up](2026-10-19-ghost-capture-paths.md)
adds real GDI/DXGI positive controls and fixes a black capture surface after
hide/show. It does not close conferencing or Windows 11 acceptance.

## Implemented behavior

Interview is a selectable mode over Call capture and supported streaming
engines. Explicit preparation precedes the default Ghost transformation; the
normal interview view remains available. Quick starts independent quick/full
streams together when full autostart is enabled. They share one frozen
conversation/profile/history input; late cancelled workers cannot overwrite the
new request. Without autostart, each manual Full press freezes current input
again, including repeated Full-only use. Completed suggestions remain reachable.

Each tier has primary/reserve provider/model settings and a frozen retry input.
Reserve is attempted at most once, before any response content. Quick disables
reasoning and Full enables it where supported. Real provider compatibility and
latency are not inferred from synthetic results.

The native HWND owns reversible capture exclusion, neutral title, taskbar/Alt-Tab
styles, topmost placement, compact geometry, click-through and background alpha.
Text stays opaque; capability failures stay visible. Completion/preview sounds
are suppressed in Ghost. Six remappable Ghost shortcuts coexist with recording
shortcuts. Hiding clears click-through; app activation restores mouse control.
The no-save choice is frozen per recording, preventing audio/transcript/sidecar
writes even after later mode/settings changes. Tier/request export is additive.

## Automated and rendered checks

| Check | Evidence |
| --- | --- |
| Full Python suite | 1663 passed in 75.87 seconds |
| Full frontend suite | 923 passed, 44 files, no failures/cancellations, 182.24 seconds |
| Final backend corrections and no-save Stop regression | 81 interview bridge/tier/recording tests passed afterwards; 1664 Python tests at this checkpoint |
| Final tier identity/frontend correction | 47 Ghost/interview tests passed afterwards |
| Settings label/range correction | 8 Ghost/Settings mount tests passed; browser shows 85% unchanged and named controls |
| Production frontend build | Passed after final frontend changes; existing unrelated accessibility/CSS and bundle-size warnings remain |
| Requirement links | 68 requirements, 43 acceptance criteria, 50 manual scenarios |
| Localization | 81 Ghost/mode keys present and nonempty in all 15 locales |
| Whitespace | `git diff --check` passed |

Full-suite results precede the final bounded Full-request corrections; affected
suites were rerun afterwards. Browser preview exercised preparation, Start,
both tier tabs, Stop retaining Ghost/results, help/Escape, exit to the normal
shell and General settings. The stale-Full case also showed an enabled Get Full
button and exactly one bridge request after clicking it. Native capabilities are deliberately unavailable in
the browser preview. Synthetic transcript text is not real ASR evidence.

## Real Windows host check

Environment: Windows 10 Pro 22H2, build `19045.6456`, pywebview 5.2/WebView2.
Windows 11 was not tested. An isolated data root and production frontend
exercised the real host, WebApi, tray/hotkey manager and native controller.
Only transcript/provider results were synthetic: no microphone recording or
provider request occurred. A separate white WinForms window was the backdrop.

- Automatic Ghost entry applied affinity, neutral `Me/Them` title, 900×540
  geometry, hidden tray and six shortcut registrations, without document overflow.
  The entry confirmation appeared and cleared automatically; the help icon
  rendered at its intended 15-pixel width.
- Both real tier workers reached the UI through bridge/event polling. Stop kept
  Ghost and its completed Full answer.
- Captured pixels inside Ghost equalled the hidden-window reference,
  `[255,255,255]`; the backdrop remained visible, without a black rectangle.
- An independent 100%/85%/20% alpha probe changed background from `[20,60,100]`
  to `[208,216,224]` over white; opaque foreground stayed `[0,200,0]` throughout.
- Native hit testing changed from Ghost to the actual backdrop HWND after
  click-through. Hiding cleared it; tray/single-instance restore returned mouse
  control. Native hotkey message delivery exercised hide/show callbacks; physical
  key presses remain a manual check.
- Exit restored original geometry/affinity and removed Ghost hotkeys. No meeting
  files were created in the isolated output directory.

The host smoke was repeated successfully after the final tier/UI corrections.
The Stop-path regression calls the real `stop_recording`/quick-commit path and
rejects every audio/transcript/sidecar writer and final-pass attempt. It retains
RAM text and continues refusing persistence after future mode/settings changes.

Artifacts: `%TEMP%/ghost-native-check-20261018/check.py`/`check.json` (alpha and
capture), `app_check.py`/`app_check.json` (real host; last report `passed: true`).
Logs: `%TEMP%/ghost-implementation-20261018/`. This proves the supported capture
path on this machine, not every conferencing implementation. Microsoft documents
layered-window mouse pass-through in [Window Features](https://learn.microsoft.com/en-us/windows/win32/winmsg/window-features).

The real-host visual artifact is
`%USERPROFILE%/.codex/visualizations/2026/10/18/01a14fe9-0357-7390-b8f7-042de47e7f13/ghost-framework-native.png`.
It contains only synthetic text over the test's white backdrop. Capture affinity
was temporarily cleared solely to make this bounded diagnostic image, then
immediately restored before the capture-exclusion checks.

## Review decisions

OpenCode/DeepSeek implemented bounded backend/frontend packages in isolated
worktrees and performed one read-only review of the assembled diff. Codex
integrated/reviewed the files and ran the checks above. All three review findings
were resolved: Full now checks current request identity before focusing; manual
Full freezes fresh conversation each time; failed layered initialization restores
the exact prior style and retains the original error. Regression checks cover
the changed paths. No repeated full review was run to chase LGTM.

The premium static audit returned 170 findings across the application. Its
actionless-button detector misses Svelte `on:click`; the nine Ghost button
reports have real handlers. Global styling also causes unresolved per-file
reports. This is not a clean accessibility audit; remaining findings and actual
NVDA behavior are not dismissed by the smoke tests.

## Remaining acceptance / next session

- Real Call/Nemotron capture: committed/tail transcript, concurrent answers,
  interruption, Stop/final pass and saved versus unsaved materials.
- Real primary/reserve provider calls, cancellation/reasoning behavior and
  measured time to first useful Quick text.
- Meet/Teams/Zoom monitor/window sharing and screenshots, including capture
  choices; verify warnings when affinity cannot be installed.
- Windows 11, mixed DPI/monitors, disconnected-monitor geometry, physical
  shortcuts/conflicts, app relaunch from click-through, keyboard move and NVDA.
- Owner visual acceptance. The owner selected `MeThem.exe`; alpha.338 prepares
  that main image and legacy-shortcut forwarding with [frozen/installer
  evidence](2026-10-19-ghost-executable-name.md). Full application
  release notes/packaging/release remain deferred.

The running source/release worktree was preserved. Continue in the Ghost
worktree; local changes are not an installed/published version.

# Ghost owner feedback verification — alpha.339

Date: 2026-10-19. Branch: `codex/interview-ghost-mode`. Local source changes,
not a release. No recording or provider requests were started by these checks.

## Observed failure and fix

WinForms/WebView2 accepted DWM calls but flattened the actual transparent page
onto white. Pixels at 100/60/20% background opacity were approximately
(32,28,22), (121,119,115), (210,210,208), despite a green document behind it.
A successful native call was not proof of desktop transparency.

The Windows host now selects pinned PySide6/Qt WebEngine through pywebview
when installed; explicit `PYWEBVIEW_GUI` overrides selection. Its native surface
is translucent from construction. The WinForms fallback reports no background
alpha support. Main development environment was not modified: preview Qt deps
were installed in an isolated temporary target.

A second, separately reproduced failure occurred in Qt when the initial HTML
canvas was opaque and changed to transparent later: computed CSS changed but
pixels stayed opaque. Keeping html/body transparent from first paint and painting
ordinary background on `.app` fixed it. Ghost clears `.app`; controls/text do not
receive global opacity. Forced native `QWindow.destroy` is not used. Qt UI-thread
geometry is kept in sync before Show to prevent the old ordinary width returning.

## Actual source-host checks

The probe runs real `app.py`, `gui.host`, WebApi and built frontend, using its own
isolated empty data directory, synthetic answers and its own green backdrop.
No private profile, CV, desktop region outside its owned surfaces, audio device
or provider was used. Source inspection, browser mocks and native call return
values are not substituted for this check.

| Background opacity | Pixel over RGB(7,197,83) |
|---|---|
| 100% | (32,28,22) |
| 60% | (22,96,46) |
| 20% | (12,164,70) |

The expected blend matches within rounding. Multiple full-source runs passed,
including a clean run without diagnostic CSS overrides. Native WindowFromPoint
confirmed the measured HWND was the probe's current Qt root. Affinity was
cleared only on the owned diagnostic window for alpha sampling, then restored
and read back as `0x11`. The separate Qt backdrop probe confirmed excluded
capture shows the owned green backdrop instead of Ghost. This is not proof
for every conferencing application's capture implementation.

- Startup compact surface: 600×225 physical pixels at 100% scaling; native
  default 600×220 CSS-sized pixels, minimum 520×180. Short sample answers fit in
  600×243; a long answer grows to the monitor cap 936px without changing width.
- Both/quick/full view switching retains independently generated answers.
- Labelled shortcut disclosure shows all eight actual configured shortcuts;
  Escape closes it and restores trigger focus.
- Production pywebview mouse movement changed native x/y by 32/24 pixels.
- Click-through on/off and hide/show retained the same 60% background blend.
- Affinity0x11 retained during Ghost; normal 1100×760 geometry and affinity 0
  restored on shutdown. Normal UI background is painted by `.app`.
- The owner's temporary preview was reopened on Qt while no preview process
  was running. Ready readback confirmed no recording, native alpha capability,
  capture exclusion, no hotkey errors and all eight actions registered. Live
  native readback after compaction confirmed 600×227; UIAutomation later read 20%
  and the Start button, without starting capture.

Owner preview mapping:

| Shortcut | Action |
|---|---|
| Alt+1 | Quick answer |
| Alt+2 | Full answer |
| Alt+3 | Hide/show Ghost |
| Alt+4 | Click-through |
| Alt+5 / Alt+6 | Less/more background opacity |
| Alt+7 / Alt+8 | Start/Stop |

The source defaults already used Alt+1…6; the obsolete test-only rare bindings
were in the owner's preview settings. Those settings now use the table above.
Provider/model/reserve settings are in preparation; overlay Preparation and
provider dropdowns are removed. Text/status duplication was reduced.

## Automated checks

- Focused backend: 68 passed (native control/recovery, tiers, bridge, host).
- Full frontend: 934 passed, 45 files. The first broad run exposed missing
  GhostSettings dependencies in Recorder/tape test compilation; both fixture
  lists were fixed and the full suite rerun successfully.
- Backend inventory: 1698 tests collected; full ML/audio suite was not rerun.
- Production frontend build: passed, with pre-existing warnings.
- Requirement links: 68 requirements, 43 acceptance criteria, 50 manual scenarios.
- `git diff --check`: passed (line-ending notices only).
- OpenCode implemented the isolated UI batch. Final read-only review reached its
  time limit after source reads; a bounded same-session request for its final
  conclusion also timed out. No final reviewer verdict is claimed.
- Strict premium static audit is not clean: 169 findings, predominantly existing
  Svelte action-handler/resize/scrollbar recognition issues. No accessibility
  compliance claim is made.

## Remaining scope

Owner acceptance, real-call audio/provider checks, NVDA and conferencing capture
matrix remain pending. Qt frozen packaging/build smoke has not been performed;
source checks do not certify the future installer. No push, PR, release or
publication was performed. Existing main worktree and its unrelated changes
were preserved.

Diagnostic artifacts are in the task-owned temporary folder
`%TEMP%/ghost-owner-ux-check-20261019/` (result JSON, source-host probe, build and
test logs, owned-surface images); the Qt capability reproduction is in
`%TEMP%/ghost-qt-alpha-check-20261019/`. These are local diagnostics, not shipped assets.
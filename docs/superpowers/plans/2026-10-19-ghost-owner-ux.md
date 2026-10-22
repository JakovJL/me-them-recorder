# Ghost owner feedback implementation plan

> Execute in the existing isolated Ghost worktree. Owner feedback on 2026-10-19 supersedes the original overlay size, provider controls and single selected answer panel. No push, release or recording is authorized.

**Goal:** Make Ghost visibly transparent, movable and compact, with discoverable controls and both answers readable together or separately.

**Architecture:** Keep the native capture-exclusion transaction and independent answer jobs. Reuse the existing tier settings editor inside preparation. Render two independent answer sections; choose both/quick/full without changing generation. Measure answer content and request a bounded native height, preserving width and position within the monitor work area.

**Tech Stack:** Svelte 5, existing localization/shared controls, pywebview 5.2, PySide6/Qt WebEngine and Win32.

## Constraints and ownership

- Codex owns native changes, failing-path diagnosis, integration, docs and live verification.
- OpenCode owns an isolated frontend batch: GhostPanel, optional GhostAnswer component/helper, preparation integration, locale additions and focused component tests. No commits or private data.
- Preserve all capture exclusion, recovery, frozen-context, cancellation, save-choice and history behavior.
- Reuse theme tokens, Dropdown/Dialog/toasts and locale providers. Background alpha affects surfaces only; text remains opaque.
- Default size 600×220, native minimum 520×180; auto height is clamped to the current work area. Existing ordinary-window minimum is restored on exit.

## Work

- [x] Trace opaque surfaces and drag dispatch through the actual production host; record defects in docs/plans_bugs.md.
- [x] Replace overlay provider/preparation controls with opacity −/value/+, a labelled Hotkeys disclosure, compact Start/Stop, click-through and Exit.
- [x] Default to both answers stacked in the answer column; add both/quick/full view controls. Preserve independent loading, partial text, errors, retry/cancel and prior/history content.
- [x] Reuse GhostSettings tier routes in InterviewSetup preparation, keeping each tier's explicit save behavior.
- [x] Fit native height to natural rendered answer content, throttled and bounded; stop observers/timers on unmount. Transcript scroll never grows the window.
- [x] Fix mouse/keyboard movement using the existing pywebview movement mechanism and native UI thread respectively.
- [x] Bump to alpha.339; update spec, frontend/backend/architecture contracts, component inventory, plans and verification evidence.
- [x] Run focused frontend/backend checks, production frontend build, requirement links and a bounded OpenCode review attempt (no verdict returned). Verify real production HWND size, alpha, movement, both tier visibility, growing text, restored ordinary geometry and unchanged capture affinity.
- [x] Reload the owner's preview only after confirming it is idle; keep recording off.

OpenCode implemented the isolated UI batch. Final bounded review timed out
after source reads without a verdict; this is not approval. Source checks and
owner preview do not replace the pending frozen Qt build.

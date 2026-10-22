# Ghost legibility and shortcuts implementation plan

**Goal:** Readable transparent Ghost over light/dark/busy backgrounds and a compact,
fully visible keyboard shortcut sheet opened by Alt+9.

**Architecture:** Keep Qt native alpha/capture ownership and existing theme tokens.
Add one backend-registered help action with an additive settings field. A frontend
counter carries every help press without duplicate DOM shortcut listeners. Keep
shortcut sheet contents separate from an information popover. Protect glyphs and
control surfaces locally without making the whole Ghost background opaque.

- [x] OpenCode: settings/help registration, bridge counter, settings row, all15
  locale labels and focused backend/store tests in isolated worker worktree.
- [x] Codex: compact header, Alt+9 label, two-column9-row sheet without scrolling,
  information icon, escape/outside/focus, temporary height fit for the sheet.
- [x] Codex: render real source host over owned white/black/document/checkerboard
  backgrounds at20/60/100%; assess glyphs/buttons and preserve native alpha.
- [x] Integrate; targeted tests/build/requirement links; docs/version alpha.340.
- [x] Reload owner preview only if freshly confirmed idle. No recording/provider
  requests, pushes, PRs, publication or release; no main-worktree edits.
Completed bounded OpenCode review found a pending-help mount race; fixed by
remembering consumed counts. Owner preview was verified idle and reopened with
all 9 bindings; real Alt+9 showed and hid the entire list. No push/release.

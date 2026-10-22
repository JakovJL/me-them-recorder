# Interview Ghost Mode Implementation Plan

> Execute inline with `executing-plans`; use isolated OpenCode worktrees for the bounded backend and frontend packages. The owner's 2026-10-18 instruction overrides per-step test/approval checkpoints: implement the complete framework first, verify at the end.

**Goal:** Implement the approved interview mode, independent quick/full answers, and reversible Ghost transformation in the existing Windows application.

**Architecture:** Preserve the legacy single-answer interview API by default. Explicit quick/full requests use independent generation slots under the existing interview lock, sharing one frozen conversation snapshot and the existing history/persistence. A native window controller owns capture exclusion, reversible window styles, geometry and visibility; a Ghost bridge mixin coordinates preferences, tray and hotkeys. Svelte renders one compact surface from the same session stores.

**Tech Stack:** Python 3.12, ctypes/Win32, pywebview/WebView2, Svelte 5, current analysis transports, 15 locales.

## Constraints

- Source spec: `docs/superpowers/specs/2026-10-15-interview-ghost-mode-design.md` (§1–20).
- No automatic answers, screenshots, Room removal, PRs, push, release or deployment.
- Preserve existing settings, single-answer callers, saved meetings and unrelated working files.
- Capture remains Call audio; `interview` is a distinct selectable mode mapped explicitly to Call at capture/pipeline boundaries.
- One Quick press with autostart freezes one context for both tiers; manual Full without autostart freezes current input on every press. Stale jobs cannot overwrite the current request; fallback only before any response content.
- Native capture exclusion is applied before publishing the Ghost UI. Never report unverified background-only transparency as supported.
- Reopening the app clears click-through and restores a reachable window; exit restores native state.
- Version target: `0.1.0-alpha.335`; update docs together. No tests/build during implementation; the final pass owns verification.

## Tasks

- [x] Backend package: dual slots, reasoning profiles, frozen provider/fallback inputs, tier history/export and lifecycle cancellation.
- [x] Frontend package: two-pane view, tier actions, provider/settings controls, help and 15 locales.
- [x] Native controller and host/tray/hotkeys: affinity, reversible styles/geometry, show/hide, click-through and background-only alpha.
- [x] Ghost bridge/preferences: serialization, validation, initial state and events.
- [x] Interview selector/preparation and Call capture adapter with engine readiness.
- [x] Stores/events, sound suppression, shell and General settings integration.
- [x] INT-008..013 acceptance/traceability/manual registration; architecture/backend/frontend docs and alpha.335 version sync. Release notes stay deferred.
- [x] Local end-pass: full suites, final affected checks, frontend build, requirement links, bounded OpenCode review, real production-host HWND/visual checks. See the verification report.
- [x] Real short-input Quick/Full requests on Cerebras/OpenRouter/Custom and reserve recovery; [measured results](../../testing/2026-10-19-ghost-real-provider-smoke.md). Groq returned 403 and its account/route access remains unverified.
- [x] Prepare an isolated owner launch with independently verified model/runtime, actual runtime handshake and CPU model load/unload; [preview guide](../../testing/2026-10-19-ghost-preview.md). No recording started.
- [x] Synthetic speech through real native Nemotron streaming, committed interviewer input, concurrent real Cerebras tiers, Stop/archive and saved Markdown export; [ASR end-to-end evidence](../../testing/2026-10-19-ghost-asr-e2e.md). No device capture or playback; owner Call acceptance stays open.
- [x] BUG-023/alpha.337: verified GDI/DXGI controls and exclusion across native hide/show, visible activation and click-through; hidden affinity refresh removes the reproduced black capture surface. [Capture evidence](../../testing/2026-10-19-ghost-capture-paths.md).
- [x] Check the complete 900×540 owned area with provider dropdown, Help and an actual native WebView2 tooltip in GDI/DXGI; all remained excluded. [Spec completion audit](../../testing/2026-10-19-ghost-completion-audit.md) records every section and the owner-dependent evidence still missing.
- [x] Owner selected `MeThem.exe`; alpha.338 wires the main PE/metadata/installer/smoke paths and legacy-shortcut forwarding. A real frozen diagnostic PE and isolated Inno install/launch/uninstall passed; [name-change evidence](../../testing/2026-10-19-ghost-executable-name.md). BUG-024 restores tracked build pins for clean worktrees.
- [x] After the rename commit, execute the actual source `app.py` as `__main__` through ordinary startup and the production host: Ghost loads, capture remains idle, native exclusion/tray state applies and closing restores the original HWND state. Same [name-change evidence](../../testing/2026-10-19-ghost-executable-name.md); no physical recording started.
- [ ] Owner-driven real Call/Nemotron: live conversation/CV context, Quick/Full, interruption, Stop and persistence choice; the synthetic provider smoke does not close this acceptance.
- [ ] Meet/Teams/Zoom capture matrix, Windows 11/mixed DPI, physical shortcuts and NVDA.
- [ ] Owner visual acceptance before packaging/release preparation; executable-name decision is resolved as `MeThem.exe`.

## Verification status

The framework is implemented and locally verified. The real production host passed capture exclusion, alpha, hit testing, both tier streams, Stop retention, hotkey dispatch and native restoration on Windows 10 22H2. This does not close the real-call/conferencing acceptance items above. Evidence and next-session scope: [verification report](../../testing/2026-10-18-interview-ghost-mode.md).

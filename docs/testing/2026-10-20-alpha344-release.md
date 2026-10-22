# Alpha.344 release and workspace validation — 2026-10-20

Source: `f190a696d902cffa59c48319990de4532e98b75c`, following the Ghost
snapshot from `77921a4`. Previous public app release: alpha.292.

The owner authorized a testing release, then requested one active project.
The canonical build completed before its source was integrated into
`D:\PROGS\proj\me-them-recorder`. All other 16 worktrees were removed after
their source, uncommitted changes, local data, and commit references were
archived and checked. The private archive is
`D:\PROGS\archives\me-them-consolidation-20261020`; it includes a verified Git
bundle, per-copy patches, ZIP manifests, and SHA-256 checks. The main profile,
recordings, tokens, models, and unrelated owner research remain in place.

## Completed checks

- Canonical `BuildRelease.cmd`: 1,725 Python tests, 948 frontend tests,
  production frontend build, frozen smoke, installer install/uninstall, and
  migration from the previous executable name passed.
- Frozen smoke imports Qt, the native window adapter, and tray; a separate
  frozen Qt+tray probe also passed. System32 precedes external tools in the
  build process PATH, preventing the incompatible Poppler ICU from bundling.
- Final Setup installed into an isolated smoke directory. Its normal
  `MeThem.exe` launch selected Qt without a renderer override on Windows 10
  Pro 22H2, build 19045. The pywebview bridge responded.
- Synthetic saved Interview answers loaded through the real bridge. Both
  visible Quick and Full Copy buttons produced the exact answer plus details
  in the Windows clipboard. Clipboard verification awaited the asynchronous
  write; a first immediate read was too early.
- Ghost entry reported capture exclusion, supported background opacity,
  and no shortcut-registration errors. Exit restored the normal window and
  cleared capture exclusion, with no restoration pending. This is not a
  conferencing or physical-keypress check.
- The desktop shortcut now invokes the main workspace's Python environment
  and `app.py` directly. A real shortcut launch with a separate empty profile
  reported alpha.344 and a working bridge; 26 visible buttons were found.
  Recorder, Settings, History, model, language, and device controls rendered.
- After integration, the main frontend build and 56 focused host/window/
  recovery/launcher tests passed. Requirements check: 68 requirements,
  43 acceptance criteria, 51 manual scenarios; no broken links.

Setup: `MeThemRecorder-0.1.0-alpha.344-Setup.exe`, 200,622,468 bytes.

SHA-256: `4045dd114fd6d83b6229546b8fbba9e1f06b9d626912f35446194ec8df083fc5`.

## Review and remaining acceptance

The bounded OpenCode review of the earlier release snapshot returned LGTM.
Review of the later frozen-startup correction timed out; no successful review
is claimed for that correction. Its evidence is the frozen probe, full build,
installer checks, and installed normal launch above.

No audio recording, live model, provider request, conferencing capture,
Windows 11, NVDA, or physical hotkey acceptance was run in this release step.
The owner-reported device-disconnect failure remains in the live-acceptance
backlog. BUG-027 remains: long Interview history may stay on Recorder after
Stop and Ghost exit. Publishing the alpha does not close those scenarios.

Local evidence, including build logs and screenshots, is under
`%LOCALAPPDATA%\Temp\recorder-release-alpha343-20261020`. Synthetic QA profiles
are separate from the owner's profile; they are not release contents.

## Published artifact

[Public prerelease alpha.344](https://github.com/JakovJL/me-them-recorder-releases/releases/tag/v0.1.0-alpha.344) was fetched after publication.
The release is public, non-draft, and marked prerelease. Both assets are uploaded;
the Setup size and server SHA-256 digest match the canonical installer, the
downloaded public checksum matches locally, and the release body matches
`release-notes.md`. Only the binary repository and its notes were published.

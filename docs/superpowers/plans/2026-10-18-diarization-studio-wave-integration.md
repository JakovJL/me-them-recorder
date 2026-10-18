# Integrate the accepted diarization waveform into the primary checkout

**Covers:** REC-002, TRN-007, TRN-010

Owner request: the selected animation must be in the project launched by the
normal shortcut, not only in the isolated experimental checkout. The owner has
since confirmed the finished waveform works and requested cleanup.

Initial base: `412cc5a` (alpha.310); first primary transfer alpha.311. The
branch `codex/diarization-studio-wave-integration` in
`D:/PROGS/proj/me-them-recorder` now includes the current `origin/main` at
`2ec78bda75cd2f4adb0471579eba0daa7362b5bb` (nightly fixes and the simplified
PR workflow); the feature development version is `0.1.0-alpha.327`, advancing
from main's `alpha.326`.

- [x] Confirm the normal shortcut points to this checkout's `app.py`.
- [x] Preserve unrelated files and port the five frontend implementation/test
  files without reverting newer work.
- [x] Update the version, frontend contracts/file map, visual intent and manual
  scenario. Keep the published release notes unchanged until release
  preparation (deferred by the owner).
- [x] Check the integration with current main: 908 frontend tests, production
  build and requirement links pass; the strict UI audit adds no findings to
  main's existing baseline. Earlier alpha.311 results remain historical.
- [x] Verify the waveform in the actual application. The execution environment
  rejected the agent's isolated helper launch with `blocked by policy`, so no
  fresh agent native run was made; the owner confirmed on 2026-10-18 that the
  waveform is finished and works in the normally launched application (owner
  observation, not an agent-performed test).
- [x] Save the integration results in
  `docs/testing/2026-10-18-diarization-studio-wave-integration.md`.
- [x] Finish the cleanup after a verified backup outside the checkout: nine
  obsolete files (two split-head/dub-deck prototypes, six screenshots and their
  research document) are removed; the unrelated CPU streaming/interview B1 research file
  is kept.

Implementation, owner visual acceptance and local integration checks are
complete. The detailed verification report records their separate provenance.

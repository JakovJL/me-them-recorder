# Diarization waveform — completed primary-checkout integration, 2026-10-18

**Covers:** REC-002, TRN-007, TRN-010

The owner requested that the selected animation be present in the application
launched normally, rather than only in the experimental checkout. The accepted
implementation is integrated in `D:/PROGS/proj/me-them-recorder`, on
`codex/diarization-studio-wave-integration`. The branch now includes the
current `origin/main` at `2ec78bda75cd2f4adb0471579eba0daa7362b5bb` (nightly
fixes and the simplified PR workflow); the feature development version is
`0.1.0-alpha.327`, advancing from main's `alpha.326`. The initial primary
transfer was `alpha.311` on base `412cc5a`; the transfer checks further below
are historical.

The owner confirmed on 2026-10-18 that the waveform is finished and works in
the actual application launched from the normal shortcut. That confirmation is
the owner's observation of the real application, separate from an
agent-performed native launch.

## Current implementation and cleanup

- The five frontend files — `TranscriptionProgress.svelte`, `theme.css`,
  `transcription-tape-motion.test.mjs`, `diarization-wave.js` and
  `diarization-wave.test.mjs` — remain byte-for-byte the accepted
  implementation. No new design, inference, backend, bridge, localization or
  data-format changes were made.
- The existing cassette remains for recognition/model loading. Only the real
  `diarizing` stage selects the waveform; batch imports retain their current
  scene without stage events.
- Cleanup: nine obsolete files (two split-head/dub-deck HTML prototypes, six
  screenshots and their research document) were removed from the checkout after
  a verified backup outside it. A separate CPU
  streaming/interview B1 research file remains untouched and unrelated.
- Published release notes remain at `alpha.292` under the release-time rewrite
  convention recorded in `PLANS.md`; the owner deferred the release-notes
  update until release preparation.

## Current integration checks (`alpha.327` on main `2ec78bd`)

| Check | Result |
| --- | --- |
| Full frontend suite | 908 passed, 0 failed, 42 files; 93.53 seconds |
| Production frontend build | Passed, 12.54 seconds; existing warnings remain |
| `tools/req.py --check` | Passed: 61 requirements, 36 acceptance criteria, 43 manual scenarios |
| Strict premium UI audit | Exit 1: 156 existing findings, identical by file/rule/severity/message to current main; no added or removed findings |
| Accepted implementation preservation | SHA-256 checks confirm all five frontend feature files match the pre-cleanup accepted implementation |
| Unrelated research preservation | SHA-256 check confirms the CPU streaming/interview B1 research file is unchanged |
| `git diff --check` | Passed |

No Python behavior changed beyond the version constant, so the previously
verified main backend suite was not repeated. Current checks cover integration;
the running waveform's visual acceptance is the owner's confirmation below.

## Historical integration evidence (initial `alpha.311` transfer)

- The project shortcut `Me Them Recorder.lnk` points to this checkout's
  `.venv/Scripts/pythonw.exe` with this checkout's `app.py` argument and
  working directory.
- The three existing frontend files had not changed since the original
  implementation base. The patch applied cleanly; the two new renderer/test
  files were copied without overwriting existing files.
- All five frontend files match the earlier verified implementation byte for
  byte. The newer workspace, title, runtime and other project changes remain.
- The rebuilt `frontend/dist` contains `index-Bds9CTxA.js` and
  `index-BNDbKp_t.css`, both containing the waveform implementation/styles.
- Version and test counts were synchronized in `config.py`, `AGENTS.md` and
  `README.md`. Frontend behavior/file documentation, visual intent, manual
  scenario and the working plan were updated.

## Historical transfer checks (initial `alpha.311`)

| Check | Result |
| --- | --- |
| Full frontend suite | 840 passed, 0 failed, 39 files; 121.69 seconds |
| `npm run build` in `frontend` | Passed, 13.21 seconds; existing warnings remain |
| `tools/req.py --check` | Passed: 61 requirements, 36 acceptance criteria, 43 manual scenarios |
| Strict premium UI audit | 161 findings, identical to the 161 findings recorded before integration; no added/removed file/rule/message findings |
| `git diff --check` | Passed |

These recorded checks and counts describe the initial `alpha.311` transfer
only.

## Native verification provenance

The earlier implementation was exercised in the actual frameless WebView2
application at 1100×760 with synthetic stage events, including movement,
compact presentation, completion, cancellation and motion/theme preferences.
Those are earlier implementation results, not a fresh agent run of the current
head.

The execution environment rejected the new isolated preview-helper launch with
`blocked by policy`, without a more specific reason. A new native window was
therefore not started or claimed as verified by an agent. No real audio
capture, model inference, speaker-separation accuracy or NVDA verification was
performed by an agent. Owner acceptance rests on the owner's own observation of
the normally launched application on 2026-10-18.

The normal shortcut and built frontend point to the integrated code. Unrelated
files were preserved.

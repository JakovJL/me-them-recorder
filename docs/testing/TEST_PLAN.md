# Test plan

Status: initial baseline.

## Objectives

The test suite must protect the main user journey and the data-safety rules:

1. Record audio without losing capture or timer state.
2. Produce a correct and retryable transcript.
3. Preserve saved meetings and supported source formats across updates.
4. Keep cloud actions explicit and privacy behavior predictable.
5. Prevent unsafe concurrent operations, cleanup, downloads, and shutdown.

## Test levels

| Level | Scope | Main evidence |
|---|---|---|
| Unit | Pure helpers, settings validation, audio planning, glossary, model/runtime validation, output schemas | `pytest` and Node tests |
| Backend integration | WebApi state transitions, mocked engines/providers, filesystem persistence, worker protocol | `pytest tests/ -v` |
| Frontend integration | Event dispatch, stores, recorder controls, localization, model selection | `node --test frontend/tests/*.mjs` |
| Manual UI | Real pywebview behavior, audio devices, tray, dialogs, visual states, keyboard flows | [`MANUAL_SCENARIOS.md`](MANUAL_SCENARIOS.md) |
| Release smoke | Frontend build, frozen executable, isolated Setup install/uninstall, update verification | `BuildRelease.cmd` |

## Environment matrix

| Environment | Required coverage |
|---|---|
| Source/dev run | Settings, bridge, mocked providers, local filesystem, frontend browser/dev behavior. |
| Frozen Windows build | Resource paths, writable data paths, optional runtime setup, tray, update, installer. |
| NVIDIA/CUDA Local Runtime | Call and Room, Local transcription, prewarm, language changes, runtime protocol. |
| CPU Local Runtime | Call Local transcription, Room guard, device selection and persistence. |
| Native Live Runtime (CPU/Vulkan) | Q4/Q5/Q8 setup, two Call streams, committed/mutable deltas, pause/Stop/crash isolation. |
| Groq/mock cloud | Explicit upload flow, retries, VAD chunking, credentials, error states. |
| Room with pyannote | Diarization, stable numbered identities for 1/2/3+ voices, custom names, retry. |
| Opus, FLAC, WAV | New recording, retry, history load, cleanup, mixed-format history. |
| English plus one non-English locale | Initial language, runtime switch, all critical warnings and errors. Full locale coverage is a release regression pass. |

## Automated baseline

Run backend tests inside the project virtual environment:

```powershell
.venv\Scripts\python.exe -m pytest tests/ -v
```

Run the frontend Node suites without the virtual environment:

```powershell
node --test --test-concurrency=1 frontend/tests/audio.test.mjs frontend/tests/calendar.test.mjs frontend/tests/compiled-lock.test.mjs frontend/tests/contrast.test.mjs frontend/tests/dedupe.test.mjs frontend/tests/exit-dialog.test.mjs frontend/tests/glossary.test.mjs frontend/tests/guide.test.mjs frontend/tests/i18n.test.mjs frontend/tests/live-qa.test.mjs frontend/tests/live-sidebar.test.mjs frontend/tests/messages.test.mjs frontend/tests/models.test.mjs frontend/tests/participation.test.mjs frontend/tests/primitives.test.mjs frontend/tests/progress.test.mjs frontend/tests/recorder.test.mjs frontend/tests/speaker.test.mjs frontend/tests/transcription.test.mjs
```

The current repository baseline is 993 pytest tests and 422 frontend Node tests
across 19 files. Update the counts in `README.md` and `AGENTS.md` whenever tests
are added or removed.

## Required regression groups

Every release candidate must cover these groups:

- Start / pause / resume / immediate Stop / repeated Stop.
- Call channel health and source-audio persistence.
- Room/import preflight Auto/maximum-speaker selection, propagation through
  retry, distinct 1/2/3+ identities, editable custom names, and the warned
  plain-transcript fallback after a failed separation pass.
- Local setup consent, missing model, model prewarm, CPU Room guard.
- Local and Groq transcription, including final-pass retry.
- Off/Periodic/Streaming selection, Quick Ask/Keep/auto-improve lifecycle,
  glossary-aware Improve, missing native components, and forced sidecar failure.
- Opus, FLAC, WAV, mixed-format history, and cleanup protection.
- Transcript save failure, Markdown export of current analysis, and history
  corruption tolerance.
- Summary, Q&A evidence, preflight estimate, privacy errors, Custom API, and
  the customizable analysis focus (sections/emphasis/instructions and the
  saved default).
- Settings persistence, the Appearance tab's Language group with 15-locale
  message rendering, and tray lifecycle.
- History search, reopen, copy, delete/rename, and the per-day calendar heat
  and day filter.
- Resumable downloads, hash/size validation, update installation guards, and
  isolated installer smoke.
- Before publishing native assets, execute the 20-hour/30-meeting benchmark,
  four-hour stability run, 100 lifecycle cycles, licensing review, and clean plus
  two-version installed-update matrix; record the result under `docs/audits/`.

## Manual entry and exit criteria

Before manual testing:

- Record the app version from `config.APP_VERSION`.
- Record the build type: source, dev, or frozen release.
- Record the selected engine, runtime device, mode, language, and source format.
- Use a disposable test data directory for cleanup and installer tests.
- Do not use real confidential audio for cloud-provider tests.

Manual testing may start when the automated baseline passes and the build opens
without startup errors. A release candidate may pass when all P0 criteria pass,
all applicable P1 scenarios pass, no open P0/P1 defect remains, and the release
smoke path completes.

## Defect severity

| Severity | Meaning | Examples |
|---|---|---|
| S0 | Data loss, credential leak, unsafe cloud upload, or app cannot start | Source audio deleted after failed save; secret appears in logs. |
| S1 | Main workflow blocked or result is materially wrong | Stop loses audio; Local/Room cannot transcribe; saved JSON is unreadable. |
| S2 | Important feature is degraded with a workaround | Retry button fails but reopening the app works. |
| S3 | Cosmetic or low-risk usability issue | Minor alignment or non-critical copy issue. |

## Test case maintenance

Each manual case should record: date, app version, environment, result,
evidence, and defect ID if it fails. Add a regression case for every fixed S0,
S1, or recurring S2 defect. Keep the requirement-to-test links in
[`TRACEABILITY.md`](TRACEABILITY.md) current.

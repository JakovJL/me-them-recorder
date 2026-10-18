# Diarization animation — completed current-app restoration, 2026-10-18

**Covers:** REC-002, TRN-007, TRN-010

The owner confirmed that the accepted animation was finished and worked in the
actual application. A later checkout change omitted its source and rebuilt the
app without it. This was an integration regression, not unfinished animation
design or a new inference requirement.

The accepted implementation from `c2deec0` is now restored in the current
combined application, on top of `772a883` (Settings/model-card improvements and
the session Logs window). Development version: `0.1.0-alpha.334`.

## Preserved behavior

- The real `diarizing` stage selects the accepted animation in both the normal
  processing scene and the compact scene beside an existing transcript.
- Recognition/model loading retain their cassette. Shared progress, Cancel,
  focus, elapsed time, transcript selection and scroll behavior remain intact.
- The waveform is decorative activity: it does not invent percentages, speaker
  identities, counts or measured audio frequencies. Batch imports retain their
  existing presentation when the backend supplies no per-file stage events.
- Motion preferences, hidden/offscreen state, zero size, theme changes and
  renderer teardown retain the accepted implementation.
- The component, renderer and two test files match the accepted Git blobs
  exactly. Theme tokens were added without reverting the newer UI styles.

## Current verification

| Check | Result |
| --- | --- |
| Full frontend suite | 918 passed, 0 failed, 43 files; 116.04 seconds |
| Production frontend build | Passed, 24.63 seconds; existing warnings remain |
| Built-bundle presence | The current JS and CSS assets contain the diarization animation and scene styles |
| `tools/req.py --check` | Passed: 62 requirements, 37 acceptance criteria, 44 manual scenarios |
| Accepted implementation preservation | Four component/renderer/test Git blob hashes match `c2deec0`; the theme retains its newer UI changes |
| `git diff --check` | Passed |

OpenCode/DeepSeek reviewed the supplied accepted feature diff, renderer,
component, tests, transcription decoder and motion helper. Its source analysis
confirmed the lifecycle and stage/control paths. It noted a possible cosmetic
low-amplitude frame when parking mid-animation. Codex inspected `drawParked`
and the existing static-frame/preference tests: this is not the cause of the
missing animation and does not affect stage selection, progress or cancellation.
The owner's accepted visual implementation was preserved.

The review needed a finalization response after its first response exhausted
the output allocation; the final conclusion was read and assessed, rather than
treating the incomplete response as a passed review.

Python behavior did not change beyond the version constant in this restoration;
the combined baseline's backend tests were not repeated for the frontend port.
No new agent-performed native audio/GPU/NVDA acceptance is claimed. The owner's
earlier confirmation remains the visual acceptance of this unchanged animation.

## Cleanup and delivery

Two rejected HTML prototypes, six screenshots and their old research document
were removed after a verified backup outside the checkout. The separate CPU
streaming/interview B1 research file remains unchanged.

The owner paused PRs and Hoplite. These integration changes remain local;
future pushes require the owner's explicit command. Release notes remain
deferred until release preparation.

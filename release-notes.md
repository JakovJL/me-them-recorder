# Me/Them Recorder 0.1.0-alpha.289

> Planned — not yet a published release.

Changes since **0.1.0-alpha.288**.

## Live Call transcription

- Native streaming alternates small slices of microphone and system audio,
  so a backlog on one channel does not monopolize the worker. Stop drains
  every remaining captured slice before finalization.
- Very quiet live input skips inference with conservative thresholds and
  640 ms of retained pre-roll. Speech resumes independently per channel,
  including quiet replies; full source audio keeps recording throughout.
- A real pause completes the native decoder's held final word during
  recording. Later speech starts a fresh decoder on the resident model,
  retaining the full transcript and original timestamps.
- The lag indicator uses each channel's actual processing position. Its
  missing-speech counter stays separate from the low silence-gate floor,
  preventing low-level microphone noise from fabricating minutes of lag.
- Offline final transcription retains its existing continuous decoder.

## Validation

- Python: **1469 passed**; frontend: **771 passed**, 35 files.
- Focused audio/streaming regressions: **98 passed**.
- Requirement links: **61 requirements, 36 acceptance criteria, 43 manual scenarios**.
- Local native measurements and remaining live acceptance are recorded in
  `docs/testing/2026-10-09-live-streaming-lag-validation.md`.

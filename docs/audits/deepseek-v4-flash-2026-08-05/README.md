# DeepSeek V4 Flash audits — 2026-08-05

These reports were produced by read-only CMDС/DeepSeek V4 Flash audits of
`main` at `51338a3`.

No source files were modified by the audits. The findings are candidates for
local verification, not accepted bugs. Some reports explicitly withdrew
findings after checking the implementation.

## Reports

1. [Live transcription and local inference](./01-live-transcription.md)
2. [Local Runtime V3](./02-local-runtime-v3.md)
3. [Installer, updater, and tray](./03-installer-updater.md)
4. [Test coverage gaps](./04-test-coverage.md)
5. [Documentation drift](./05-documentation-drift.md)

## First triage queue

### Verify first

- Room + Groq diarization response handling with the preserved `cu121-v1` runtime.
- Live Stop/final-drain races and late segment harvesting.
- In-app update from a custom installation directory.
- Update failure recovery when Setup exits non-zero.
- CUDA/CPU runtime `.part` filename collision after an interrupted download.

### Likely high-value regression tests

- Final drain after Stop.
- Preserve retryable source audio when saving fails.
- Reject a worker whose protocol version does not match the selected runtime.
- Roll back device selection when settings persistence fails.
- Keep a cancelled/current-version update resumable.

### Known documentation fix

The documented frontend test command says it runs eight files but omits
`frontend/tests/exit-dialog.test.mjs`.

## Follow-up policy

Do not apply every model suggestion blindly. Confirm each P1/P2 against the
current code and add a focused regression test before changing production
behavior. Keep new model outputs in this directory.

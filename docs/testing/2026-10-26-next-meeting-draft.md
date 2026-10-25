# Next-meeting metadata validation

Source version: 0.1.0-alpha.363. Checked 2026-10-26 in the single development
workspace. Covers REC-001, REC-004, OUT-002, APP-004, APP-009 and BUG-053.

## Automated results

- Python: 1875 passed. The new recording-context file contains 22 regression
  cases covering loaded-workspace separation, old owner/revision rejection,
  successful/failed admission, active edits, single import, normal Stop,
  source-save Retry, late Interview saving and a Stop/admission race.
- Frontend: 1069 passed across 55 files. The 12 new cases cover a real mounted
  Recorder/Sidebar/Header, old loaded metadata, navigation/mode changes, last
  character before hotkey Start, failed flush/Start, scoped header flushing,
  late initial/ACK/workspace replies, live labels, Stop and Retry.
- Production frontend build: passed; existing Svelte accessibility/unused-CSS
  and bundle-size warnings remain outside this fix.
- Requirement links: passed (70 requirements, 45 acceptance criteria,
  57 manual scenarios). `git diff --check`: passed.

## Native source-window fixture

The ordinary app entry and built frontend were launched with pinned Qt 6.10.2
against an isolated synthetic profile under `build/next-meeting-native-qa-18a1ff50`.
The fixture called the real `load_meeting` for a synthetic saved Call and kept
the Recorder as its initial screen, delivering the real loaded-context event.
It did not replace the Recorder or its JavaScript bridge implementation.

Confirmed backend state: `meeting_context.loaded: true`, the previous title
`QA previous meeting`, and an independent draft with empty title/interlocutor.
The native accessibility tree for the alpha.363 window exposed the Next meeting
label plus both editable fields. SHA-256 checks of the previous `.json`, `.txt`
and `.meta.json` remained unchanged. No frontend source file was newer than the
production build. The desktop shortcut still points to this workspace's
`.venv/Scripts/pythonw.exe` and `app.py`.

Native interactive input was not established: window capture timed out and the
computer-use helper did not deliver observable click/key/value changes. This
fixture proves rendering with loaded metadata, not a completed native typing,
history-navigation, global-hotkey or physical-audio rehearsal. Those interactive
scenarios are covered by the automated component/bridge tests; a manual native
pass remains in PLANS.md. No provider, microphone or conferencing acceptance is
claimed, and no recording was started in the native fixture.

## External review limit

The delegated frontend implementation timed out after 900 seconds. Its partial
code was reviewed and completed by the lead, including three reproduced async
defects and additional Stop/workspace safeguards. The final bounded read-only
DeepSeek review also timed out (180 seconds) without a verdict, so it is skipped,
not passed. An initial attempt to inline the whole diff never launched because
of Windows command-length limits; the bounded review used read-only file input.
No final provider cost report was returned for the timed-out processes.

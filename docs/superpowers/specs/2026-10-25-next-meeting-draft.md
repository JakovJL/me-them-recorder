# Independent next-meeting metadata

Covers: REC-001, REC-004, OUT-002, APP-004, APP-009, NFR-001, NFR-003, NFR-004, NFR-005.
Approved by the owner on 2026-10-25. Fixes BUG-053.

The idle Recorder exposes optional meeting-title and interlocutor fields even
when a previous saved meeting is open. They edit a separate in-memory draft for
the next capture; the interlocutor field belongs to Call/Interview. The workspace
heading edits only its own meeting. Opening history must preserve the next draft.

A successful Start adopts the draft into its active recording. A rejected Start
preserves the draft and previous workspace. Mouse, Space and global hotkey Start
wait for the latest input acknowledgement. During capture, metadata remains
editable with explicit recording ownership. Stop freezes the stopped recording's
metadata before creating an empty next draft; source-save Retry preserves the
stopped metadata. Old responses, events and background-save completion must not
replace a newer draft. A single-file import retains the existing ability to use
the pending title/name; a rejected import preserves the draft.

Backend and frontend distinguish recording context from workspace context.
Recording snapshots carry an opaque owner, monotonically increasing generation,
per-owner revision, phase, meeting_title and them_name. Writes require a matching
owner and a newer revision. Workspace edits carry their target stem and cannot
fall through into an active recording or next draft. No existing public bridge
signature, settings key or saved-file format changes. Drafts are not persisted
across process exit. Existing save/recovery and analysis-title behavior remains.

Acceptance: old meeting open -> both pending Call fields visible; edit and Start
-> new meeting gets the values and old files stay byte-identical; failed Start
retains values; immediate hotkey Start includes the last character; history and
late old-save events preserve the draft; normal and Interview Stop/Retry freeze
their own values; saved-title editing stays scoped; import admission/failure
preserves its existing metadata behavior.

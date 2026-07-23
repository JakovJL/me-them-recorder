# Right sidebar → context stage panel

- **Date:** 2026-07-23
- **Status:** approved (design), pending implementation plan
- **Affected area:** `frontend/src/components/RightSidebar.svelte`, `frontend/src/components/Recorder.svelte`, `frontend/src/lib/store.js`, `frontend/src/lib/bridge.js`, `frontend/src/lib/i18n.js`; docs `FRONTEND.md`
- **Bridge / backend:** no change. No new `WebApi` method, no new backend event field, no `settings.json` change.
- **Version impact:** backward-compatible UX improvement (no breaking change, old data loads, bridge API unchanged) → in alpha this is a prerelease-counter bump per `AGENTS.md` (decided at the implementation commit, not here).

## Problem

The right sidebar is a static two-card action list (`2 PROCESSING`, `3 RESULTS`) that
renders the same buttons in every state. For most of a session those buttons are
disabled grey blocks:

- During **recording / pause** both cards are dead — the actions only make sense
  after Stop.
- During **auto-transcription** (which starts on its own after Stop, see
  `gui/web_api.py` `_start_transcription`) the "Transcribe" button is disabled while
  the work is already happening, so the panel shows a greyed button instead of the
  progress that is actually running.
- The section numbers `2` / `3` are a leftover from when the transport (Start/Stop)
  lived in this panel as step `1`. Step 1 was moved to the center, so the numbering
  now starts at 2 and reads as broken.
- The green `WAV` badge only ever mirrors "the Transcribe button is enabled" and
  keeps hanging even after a transcript exists, where "WAV" is meaningless.
- The detailed processing status (the save/transcribe progress line and the
  transcription-error + Retry block) currently lives in the **center**
  (`Recorder.svelte`), mixed in with capture/transport UI.

Net effect: the panel is a column of inert controls for the majority of the time,
and the one place that explains "what is happening right now" is split between two
unrelated regions.

## Solution (one paragraph)

Turn the right sidebar from a static action list into a single **context stage
panel**: one card whose contents switch on the current session stage, always
showing exactly what is relevant — a calm prompt when idle, a live status while
recording, a progress indicator while saving/transcribing, an error + Retry when
transcription fails, and a result passport with the Save / Open-folder / Re-transcribe
actions only once a transcript exists. The detailed processing status (progress +
error) moves here from the center, so there is exactly one place that narrates
processing. The center becomes pure capture transport. Numbers, the WAV badge, the
PROCESSING/RESULTS headers and the always-visible button list are removed. No
function disappears: `transcribe()` and `save()` are reachable on every stage where
they are meaningful and hidden exactly where they are disabled today.

## Stage map

The panel renders one `.stage-card`; its body is a single
`{#if}/{:else if}/{:else}` over the stage derived from existing stores.

| Stage | Condition (stores) | What the card shows | Actions in the card |
|---|---|---|---|
| **empty** | `recState=idle` ∧ `!hasWav` ∧ `!hasTranscript` | Dim prompt: mic icon + "Start a recording in the center" + one context line (mode Call/Room). | none |
| **recording** | `recState=recording` | Live dot (pulse) + "Recording in progress" + live timer `$recordingElapsed` (tabular-nums) + mode line. | none |
| **paused** | `recState=paused` | Pause glyph + "Recording paused" + frozen timer + mode line. | none |
| **saving** | `recState=saving` | Spinner + "Saving audio…". | none |
| **transcribing** | `transcriptionState=running` | Spinner + "Recognizing recording…" + thin progress bar with `%` (from `transcriptionProgress`). | none (work is in flight) |
| **transcribe error** | `transcriptionState=error` | Danger glyph + error text (from `transcriptionError`) + primary "Retry" button → `transcribe()`. | Retry (= `transcribe`) |
| **ready** | `hasTranscript` ∧ not running | Result passport: meta line `N segments · mode · duration`; then actions below. | primary "Save (txt/json)" → `save()`; secondary "Transcribe again" → `transcribe()`; "Open results folder" → `openFolder()` |

Ready-stage detail:
- Meta line uses `$transcript.length` (segments), mode = `$transcriptMode` when set,
  otherwise `channelHealth.mode` (Call/Room), duration = the frozen
  `$recordingElapsed`.
- "Save" shows the success check (`--success-text`) when `transcriptSaveState=saved`
  with the "resave" hint; it is disabled with the draft-blocked hint when
  `$transcriptDraft` (matches today's gating in `RightSidebar.svelte:51`).
- "Transcribe again" is the secondary style (no icon plate, dim surface) so the
  primary action in the ready stage is Save.

A background-job strip (`analysis`/`question` running) stays pinned at the bottom
exactly as today's `.background-job`, but now it no longer drowns among empty cards.

## Center ↔ right boundary (what moves)

**Moves to the right panel** (detailed processing status):
1. The save/transcribe status line — `Recorder.svelte` block `showStatus` +
   `.status-line` (`:153-158`, reads `$status` with the `%` progress). Becomes the
   `saving` and `transcribing` stages on the right. The `showStatus` flag (`:17`) is
   removed from the center.
2. The transcription-error + Retry block — `Recorder.svelte` `.transcription-error`
   (`:159-165`, button `on:click={transcribe}`). Becomes the `transcribe error`
   sub-stage on the right, next to where "transcribe" logically lives.

**Stays in the center** (capture/transport, not processing):
- `hint` (`:152`) — one word under the button (recording / paused / saving /
  processing / press-to-record). Not a duplicate: the right shows the bar + `%`,
  the center shows one word explaining why the main button is locked.
- `capture-warning` (`:148-150`) — channel-health warning; this is about *capture*,
  part of transport, not processing.
- The spinner drawn *on* the record button during saving (`:98`) — control feedback
  ("button busy"), no text. The words "saving audio…" live only on the right, so the
  word "saving" never appears in two places.

**Why there is no duplicate:** after the move, `$status` / progress is read *only*
on the right (the center's `status-line` is physically deleted); the center keeps
only the on-button spinner + the one-word hint. Different roles: center = "is the
button pressable", right = "what exactly is being done".

**Center cleanup** (because the blocks leave):
- Imports `transcribe`, `transcriptionError`, `hasWav` (`Recorder.svelte:3-4`) become
  unused in the center (their only use was the leaving error block) → remove.
- Dead CSS: `.status-line` / `.status-dot` / `.status-text` (`:292-294`),
  `@keyframes dotpulse` (`:297-300`), `.transcription-error` (`:295-296`) → delete.

Resulting split: **center = capture transport** (button, timer, meters, capture
warning); **right = processing stage + result actions**. One source of detailed
processing status — the right panel.

## Data

- **New store** `transcriptionProgress = writable([0, 0])` in `store.js`, mirroring
  the existing `analysisProgress` / `questionProgress` pattern. Filled in
  `bridge.js` `applyEvent` from the *same* `progress` event (`:270`, payload
  `[done, total]`) that currently packs the numbers into the localized `status`
  string — the same numbers, just decomposed so the right panel can draw a bar.
  Reset to `[0,0]` wherever `transcriptionState` is reset to `idle`/`running`
  (same places that already reset the analysis/question progress). **No new
  backend field.**
- **Result meta** is read from existing stores only: `$transcript.length`
  (segments), `$transcriptMode` / `channelHealth.mode` (mode), frozen
  `$recordingElapsed` (duration). No new backend payload.
- All other stage conditions already exist as stores (`recState`, `hasWav`,
  `hasTranscript`, `transcriptDraft`, `transcriptSaveState`, `transcriptionState`,
  `transcriptionError`).

## Visual style & feedback

Reuse existing classes/tokens (`action-row`, `folder`, `background-job`,
`action-icon`, `--card-bg`, `--accent-hover`, `--success-text`, `--danger-*`,
`--text-dim`, `--font-size-caption`); add no new color system. The panel is one
`.stage-card` (same shell as today's `.control-card`: border, radius, soft shadow)
whose inner content cross-fades between stages so a state change is *felt*, not
just swapped:

- **Stage transition:** the card body uses a short opacity/translate transition on
  stage change (Svelte `transition:` on the keyed body) so switching idle → recording
  → transcribing → ready animates rather than hard-cuts.
- **Recording stage:** the status dot pulses (reuse the existing pulse keyframe
  family) and the timer ticks in tabular-nums — the card is visibly *alive* while
  capturing.
- **Transcribing stage:** the progress bar fills with a smooth width transition
  (same easing as the Recorder meters) and the `%` updates live; the spinner rotates.
- **Ready stage:** the result meta line uses a strong size/weight contrast (bold
  segment count vs. dim `· mode · duration`) so the result reads as a passport, not
  a label. Action rows keep the existing hover (border + subtle surface) for tactile
  feedback; the secondary "Transcribe again" row is a dimmer surface with no icon
  plate to establish hierarchy.
- **Error stage:** danger-tinted icon + text with the primary Retry button, matching
  the existing transcription-error palette so the meaning is consistent with what
  users saw in the center before.
- **Empty stage:** deliberately quiet (dim icon + dim text) so an idle app does not
  shout; the mode line gives just enough context.

No numbers, no WAV badge, no PROCESSING/RESULTS uppercase headers.

## i18n

All strings in both dictionaries of `frontend/src/lib/i18n.js`; en⊆ru symmetry is
enforced by the existing i18n test, so the implementation must keep the key sets
identical.

- **Delete (dead today, confirmed unused in markup):** `rightbar.startRecording`,
  `rightbar.useButtons`, `rightbar.creatingWav`, `rightbar.processing`,
  `rightbar.micAndSystem`, `rightbar.processingTitle`, `rightbar.results`,
  `rightbar.useLastWav`, `rightbar.saveFormatHint`. (`rightbar.recordingOn` /
  `rightbar.recordingPaused` / `rightbar.saving` are also unread today but are
  exactly the stage labels the new panel needs, so they are **reused**, not
  deleted — see the Reuse list.)
- **Reuse as-is:** `rightbar.transcribing`, `rightbar.transcribeAgain`,
  `rightbar.transcribe`, `rightbar.savingTranscript`, `rightbar.transcriptSaved`,
  `rightbar.saveTranscript`, `rightbar.resaveHint`, `rightbar.openFolder`,
  `rightbar.draftSaveBlocked`, `rightbar.transcribeHint`,
  `rightbar.analysisInSummary`, `rightbar.answerInQuestions`,
  `rightbar.recordingOn`, `rightbar.recordingPaused`, `rightbar.saving`.
  (`rightbar.stop` / `rightbar.pause` / `rightbar.resume` stay — read by the center.)
- **Add (new stage strings, both locales):** empty-stage prompt
  (`rightbar.idlePrompt`), empty-stage mode-context line reuse existing mode labels,
  result meta label pieces if needed (`rightbar.resultMeta` with `{count}`/`{mode}`/
  `{duration}` params, or compose from existing tokens), and a transcribing-percent
  label if the bar needs one. Exact key names are finalized in the implementation
  plan; the constraint is: every added key lands in **both** `en` and `ru`, and every
  deleted key is removed from **both**.

The implementation step must re-read both dictionaries after editing and confirm
the i18n test (`frontend/tests/i18n.test.mjs`) passes (key symmetry + no orphaned
rightbar keys referenced by markup).

## What is physically removed from the current markup

- The two static `<section class="control-card">` blocks with their
  `.section-title` headers and the `<span>` number circles (`RightSidebar.svelte:28-66`).
- `.section-title > span` styling and the `.available` (WAV badge) markup + CSS
  (`:42`, `:101`).
- The always-visible button list → replaced by per-stage rendering.
- From `Recorder.svelte`: the `showStatus` flag, the `.status-line` block, the
  `.transcription-error` block, the now-unused imports, and the dead CSS listed in
  the boundary section.

## Verification

- `node --test frontend/tests/i18n.test.mjs frontend/tests/recorder.test.mjs` —
  i18n symmetry + Stop behavior unchanged.
- `frontend/tests/dedupe.test.mjs` (static source assertions) — update if it asserts
  the old two-card structure; it must still assert transport lives only in the
  center.
- `pytest tests/ -q` — backend unaffected (sanity).
- Manual: walk every stage (idle → record → pause → resume → stop → saving →
  transcribing → ready → save → open folder → transcribe-again → force a transcribe
  error and Retry) and confirm the right panel shows the matching stage with no
  duplicate status in the center.

## Out of scope

- Any backend / `WebApi` / pipeline change.
- Changing the auto-transcription-after-Stop behavior.
- Redesigning the center transport or the left sidebar.
- Adding a session "passport" richer than the result meta line (the full dashboard
  idea — mode/devices/health always shown — was the rejected Approach 3).

## Decisions log

- Approach chosen: **1 — context stage panel** (over Approach 2 minimal cleanup and
  Approach 3 full dashboard). Reason: it fixes both pains (grey dead stages + visual
  clutter) without the duplication and scope of the dashboard.
- Detailed processing status lives **only** on the right after this change; the
  center keeps transport-only feedback.
- No function is removed; `transcribe` / `save` / `openFolder` are reachable on
  every meaningful stage.

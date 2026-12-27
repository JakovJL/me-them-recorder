# `frontend/` structure

> Extracted from [`FRONTEND.md`](../FRONTEND.md) on 2026-10-17 — the
> file-by-file walkthrough of the `frontend/` tree. Keep it in sync in the
> same commit whenever a component, store, or `lib/` module is added,
> removed, or renamed.

## `src/App.svelte`

Layout shell: `TopBar` + flex `layout` (`Sidebar` + `content`, which
opens with `RecoveryBanner`) + the dialogs + the single global `Toasts`
layer above modal dialogs. There is no permanent right column; on mount
the shell starts `lib/meeting-context.js` and `lib/recording-context.js` before `init()`. A skip-to-content button is the document's first tab
stop — off-screen until focused, then a real pill; it is a button (not
an anchor) so its handler never touches `location.hash`, which carries
the boot theme/locale fragment, and it focuses the programmatically
focusable `main`. Every view owns an `h2` (History and the meeting
workspace render their own; the recorder's is screen-reader-only via
`recorder.ariaRecord`). Its global keydown handler scopes the Space-bar
start/stop shortcut to `view === 'recorder'` (BUG-008): in History and the
transcript workspace Space stays native reader scrolling and never
starts/stops a recording. Even inside the recorder Space is rejected on key
auto-repeat, during an IME composition, while any modal owns the keyboard
(Settings and the setup dialog included), and when a text field, contenteditable, or
native interactive control is focused. F11 and Escape stay global in every
view (see `fullscreen.js`). Switching `view` replays the shared `.mount-fade`
quiet entrance (killed by `motion-off` and `prefers-reduced-motion`).
The shell also selects normal/Ghost presentation, retains the global
dialogs, and owns ordinary opaque paint while `styles/theme.css` keeps the
document canvas transparent from start.

## `src/lib/` modules

- `i18n/locales/interrupt-feature.js` — the "record now, finish later"
  strings (REC-006) in all 15 locales: the **New recording** entry and disc
  title, the deferred-queue rows (`activity.deferred*`), the History marks
  (`history.deferred*`) and their refusals and failure warning.
- `i18n/locales/open-during-pass-feature.js` — opening a meeting while the
  previous recording is finalizing (REC-007) in all 15 locales: the
  background notice, the queued activity row and History hint for a pass an
  open deferred, and History's "cannot open right now" line.
- `i18n/locales/unfinished-text-feature.js` — a text whose end is not
  recognized yet, in all 15 locales: the notice over the transcript (on its way
  / missing), the queued activity row and the History hint.
- `i18n/locales/improve-results-feature.js` — the warning line, the
  "Previous text" mark and the reset notice for summary and answers during
  Improve (TRN-007) in all 15 locales.
- `i18n/locales/stalled-feature.js` — the "transcription is not moving"
  Background activity entry in all 15 locales.
- `admission.js` — the `admission` store fed by the backend's `admission`
  event and initial state, `decide(state, action, stem)`, and the derived
  `can` / `refusal` / `defers` helpers. Every lock on a bridge-backed action reads
  `$can('<action>')` (`$can('rename_meeting', stem)` for per-meeting
  actions, decided against `busy_stems`); components keep no lock rules on `recState`,
  `transcriptionState`, `batch`, `analysisState` or `questionState`
  (`frontend/tests/admission.test.mjs` scans for them). Before the first
  payload everything is allowed and the bridge stays the judge. Tests mount
  real backend decisions from `frontend/tests/fixtures/admission.json`
  (`tools/admission_fixture.py`) through ``helpers.mjs` `mirrorAdmission()``.

The shared glossary editor uses `glossary.renameGlossaryEntry` to merge
name collisions without losing either entry's variants, and
`appendGlossaryVariants` to refuse additions beyond eight without clearing
input. `GlossaryEditor` keeps expanded state on rename and explains the
250-term/eight-variant limits. `GlossaryHubDialog` snapshots the target
before AI generation and uses one pending-save state; create/draft saves
ask the backend's normalized-name guard before confirming replacement.
Known-template autosaves keep the existing two-argument bridge call.

Timestamp navigation shares `format.timestampSeconds` (finite seconds or
`MM:SS`/`HH:MM:SS`, optional brackets) and `meeting.closestTimestampIndex`.
Live Q&A uses the full clock; `TranscriptView` falls back from an exact
timestamp to the nearest segment and highlights its real timestamp.
`itemTimestamp` also preserves a numeric zero.

- `bridge.js` — wraps `window.pywebview.api`: the `poll()` loop with a
  shorter delay for active, visible sound-check animation and event
  dispatch into stores; `showToast(message, kind, target)` (the
  banner with four seconds of unpaused reading time; `error`/`warn` also record into the session message
  log via `pushMessage`; `target` = `{view, meetingTab}` jump for the
  log); theme/style/motion/locale application; startup waits for the real
  `pywebviewready` event before reading initial settings. The fake browser
  API exists only behind Vite's compile-time `DEV` flag, so it never ships
  in production bundles. Ghost native events and help actions dispatch
  through the same `applyEvent` path. The Interview knowledge preparation
  wrappers (`chooseInterviewKnowledgeDir`, `setInterviewKnowledgeDir`,
  `checkInterviewKnowledge`) preserve the native report/error/cancellation
  reply and leave settings updates to the backend event; boundary coverage
  lives in `frontend/tests/interview-knowledge-api.test.mjs`.
- `feedback.js` — independent polite/urgent announcement queues, latest pending
  stage per operation channel, locale-at-delivery translation, and pauseable
  toast lifetime (independent pointer/focus reasons). Bridge events announce
  coarse state changes, not token/clock/byte ticks; terminal summary/Q&A statuses
  distinguish actual completion from replaying a saved meeting. Inline errors
  remain readable but do not repeat the shared alert. No focus is moved by speech.
- `i18n/` — **single source of truth** for all UI text: `index.js` (public
  API: `messages`, `UI_LANGUAGES`, `translate`, `translatePlural`,
  `translateMsg`), `interpolate.js` (`{{param}}`, numeric `{{#if n > 1}}`,
  and plain truthiness `{{#if param}}`), `plural.js` (locale plural rules;
  East Asian, Indonesian, Vietnamese → `other`), and one flat key-value
  dictionary per locale under `locales/`. Feature-scoped blocks
  (`nemotron-feature.js`, `native-feature.js`, `messages-feature.js`,
  `live-feature.js`, `glossary-feature.js`, …) spread into all 15 locale
  dictionaries so a feature's cross-locale contract stays reviewable in
  one file (`interview-feature.js` spreads the whole interview contract
  into all 15 dictionaries). Adding a language = a dictionary + a plural rule +
  `UI_LANGUAGES` + the matching backend `config.UI_LANGUAGES` entry.
- `i18n.svelte.js` — reactive wrapper: the `locale` writable store and the
  `$t` / `$nt` / `$msg` derived translators (imperative modules use
  `tNow` / `msgNow`), initialized from `get_initial_state().ui_language`
  and updated by `api.set_ui_language`.
- `store.js` — the writable stores (`settings`, `status`, `transcript`,
  `level`, `channelHealth`, `audioDevices`, `headsetLine`, `captureWarning`, `recState`,
  `recordingElapsed`, `transcriptionState`, `hasWav`, `hasTranscript`,
  `transcriptDraft`, `transcriptSaveState`, `analysis`, `analysisSaved`,
`analysisJobRunning`, `analysisState`,
  `analysisError`, `analysisProgress`, `analysisPhase`,
  `transcriptionProgress`, `storage`, `meetings`, `currentMeeting`,
  `questionState`, `questionError`, `questionProgress`, `questionHistory`,
  `questionDraft` / `liveQuestionDraft` (the streamed answer preview of the
  running question; `''` when nothing streams), `meetingTab`, `transcriptFocus`, `view`, `fullscreen`, `settingsOpen`,
  `liveTranscript`, `liveUnstable`, `liveLag` / `liveLagKnown`, and the
  `liveActive` view gate for active two-channel Call/Online/Interview capture,
  `modelsState`, `modelDownload`, `localSetup`, `localSetupDialog`,
  `glossaryTemplates`, `themName`, `recordReadiness` (the host's record
  preflight, null until it answers), `keyPresence` (saved provider keys as
  booleans), `windowVisible` (false while the host reports the window
  hidden or minimized), `readinessAttention` (bumped to draw the eye to the
  readiness row) and `openSettingsAt(section)` (opens Settings on a
  section; Settings switches to it even when already open), the
  ephemeral `meetingGlossary`, …); the `displayDuration` derived store
  (the open meeting's duration when one exists, else the capture timer);
  the durable message log (`messages` newest-first, `messagesUnread`,
  `messagesOpen`, `MESSAGE_LIMIT`, `pushMessage` / `markMessagesRead` /
  `clearMessages` — deliberately survives `resetRecordingUi`, so a new
  recording never discards an unread warning); and `resetRecordingUi()`
  (the explicit **New recording** reset: clears timer, levels, warning,
  transcript, analysis/Q&A, save flags, and the current-meeting identity
  plus the ephemeral meeting glossary and them name — persisted history
  and source files are not deleted; `bridge.js` mirrors `meetingGlossary`
  edits and resets to the backend via `set_meeting_glossary`). An
  unsaved interview session (`save_error`) survives this reset — wiping
  it would discard the in-memory session the SaveRetry action still has
  to persist; the authoritative Start clear (bridge `state: recording`)
  owns the fresh-session reset, and a running interview job blocks the
  reset like any other worker. Interview stores add
  `getInterviewRevision` / `bumpInterviewRevision`: the authoritative
  `interview_session` event, the accepted-Start clear, the `meeting_loaded`
  clear, an explicit clean recording reset, and init hydration bump the revision, so an older API reply that
  captured a prior revision is dropped instead of restoring a stale view.
  Ghost adds additive settings defaults and sound suppression.
- `interview-knowledge.js` — pure Start-report normalization, warning counts,
  character/file limits and localized status-key mapping. Old snapshots default
  to disabled; pending checks and legacy-format advice do not create warnings.
- `interview.js` — the interview mode's pure contract next to thin
  API wrappers (`setInterviewProfile`, `refreshInterviewSession`,
  `askInterviewAnswer`, `retryInterviewAnswer`, `cancelInterviewAnswer`,
  `saveInterviewSession`, `resetManualEdit`), so Node tests drive it
  without a window: `INTERVIEW_LIMITS` (cv 40000 / position 8000 /
  instructions 10000 / question 4000, mirrored from the backend —
  over-limit rejected, never clipped), `validateProfile`,
  `normalizeInterviewSnapshot` (history REPLACED wholesale, never
  appended), `matchInterviewDelta` / `matchInterviewQuestion` (session+job
  epoch guards: a delta never revives a cancelled task, a question event
  never touches the manual edit), `effectiveQuestion` (legacy preview helper:
  manual text or `session.question`; the ordinary request sends `""`),
  `resetManualEdit` (drops the correction to
  `null`: blank closed editor, conversation mode again),
  `latestThemBlock` (committed 15 s-gap fallback) and `latestLiveThemBlock`
  (adds the current gray `them` tail for readiness, without auto-sending or
  touching the editable manual value), `applyReply` revision guard (a reply that captured an
  older `getInterviewRevision` is dropped once an authoritative event,
  accepted-Start clear, meeting restore, clean recording reset, or hydration bumped it; the
  settings mirror still applies on successful profile saves) with one
  shared in-flight job promise (double Get/Retry admits one job; Cancel
  always passes through), `interviewVisible` (a mode selected without a
  session stays hidden until the recording produces something to show),
  `recordTabHidesInterview` (a finished session left behind on Ghost exit
  is off the Record tab, unless its save failed),
  (the scenario lock is `$can('interview_profile')` from `admission.js`;
  Preparation permits editing for the next session during recording/paused
  capture),
  `interviewReadiness` (Nemotron engine, else
  `{reason: 'engine'}` and the card hides; then live on). Stores: `interviewSession` (full
  snapshot), `recordTabDismissedInterview` (the session id hidden from the
  Record tab after Ghost, `null` for none), `interviewEdit` (`null` = conversation mode, a
  string = the explicit manual clarification, blank until typed), `interviewPending` (local admission
  guard: profile save / job admission in flight). The DEV browser mock in
  `bridge.js` (`set_interview_profile`, `ask/retry/cancel/save`,
  `__interview_demo` strip) is synthetic-data only and never a
  production fallback. Ghost's additional tier snapshots normalize through
  the same contract, and the snapshot retains the `tiers` dictionary.
- `interview-prep.js` — the preparation dialog's sections in nav order
  (`PREP_SECTIONS`: cv, vacancy, knowledge, prompts, rules, language,
  providers, check),
  the profile fields each one owns (`sectionForField`), the nav lamps
  (`sectionLamp`) and `compactCount`. Tested in
  `frontend/tests/interview-prep.test.mjs`.
- `interview-check.js` — trial answers of the preparation dialog: the sample
  questions, `checkQuestions`/`checkProblem` (non-empty lines, up to six),
  `checkProfile` (the draft with the format texts on screen) and `runCheck`,
  which asks `check_interview_preparation` one question at a time, with the
  providers on screen (`routes`), and reports
  each state change; `cancelInterviewCheck`; `answerWordCount`,
  `previousAnswers` (the finished answers of the run leaving the screen, by
  question) and `ghostAnswerWidth` (width of the answer text in the Ghost
  window from its saved width). Tested in the same file.
- `interview-profiles.js` — preparation profiles: `profileList` (one
  migrated profile when the snapshot has no list), `activeProfileId`,
  `profileLabel` (the localized default name for the unnamed one),
  `checkQuestionsText` / `storedCheckQuestions` (samples shown when nothing
  is saved, stored as `""` when unchanged) and the bridge wrappers
  `selectInterviewProfile` / `createInterviewProfile` /
  `renameInterviewProfile` / `deleteInterviewProfile`, which fold a successful
  reply into the settings store and bump `interviewKnowledgeRevision`.
  Tested in `frontend/tests/interview-profiles.test.mjs`.
- `autosize.js` — `use:autosize={text}` for textareas as tall as their text:
  nothing to do where CSS `field-sizing: content` works, else it refits on
  input, on an outside text change and when the field's width changes,
  keeping the pane's scroll position (`fitHeight`). Tested in
  `frontend/tests/interview-prep.test.mjs`.
- `interview-prompts.js` — answer formats: draft fields, catalog and library
  lookup, which tier texts a Full choice uses, status, names and what Save writes.
  `interview-prompts-feature.js` installs its copy in all 15 locale dictionaries.
  Helper and compiled editor coverage: `interview-prompts.test.mjs` and
  `interview-prompts-ui.test.mjs`.
- `ghost.js` — effective native-state store (including pending restoration),
  tier actions and guarded deltas; `ghostDraftView` (draft ownership),
  `ghostActionContext` / `noteGhostUiEvent` / `ackGhostDraft` (trace-only
  context, UI events and applied acknowledgements); `retryGhostHotkeys`
  applies the native shortcut retry result without changing bindings.
  `applyGhostState` notices every exit from Ghost: once the recording is
  over it dismisses that session from the Record tab
  (`recordTabDismissedInterview`).
- `ghost-follow.js` — pure sticky-bottom policy for the Ghost transcript. It
  tracks the following state, the pending new text, held pointers and the
  reading pause on an injectable clock, and answers `idle` / `wait` (delay) /
  `return`. Tested in `frontend/tests/ghost-follow.test.mjs`.
- `ghost-demo.js` — synthetic browser preview of dual-tier flows; capture
  exclusion, native hiding and click-through are explicitly unavailable
  there.
- `answer-markup.js` — the light Markdown of AI interview answers as plain
  data: `answerBlocks` (paragraphs with line breaks, `-`/`*`/`•` and
  numbered list items; a leading `#` marker is dropped), `answerSpans`
  (`**bold**` and `code` spans; a streaming `**` without its pair bolds the
  rest of the line, bold markers inside code are dropped) and
  `answerPlainText` (the Copy text without the markers). Tested in
  `frontend/tests/answer-markup.test.mjs`.
- `i18n/locales/ghost-feature.js` — localized Ghost text for all 15
  languages.
- `i18n/locales/answers-feature.js` — localized strings (background Cancel,
  previous attempt / not finished / waiting / refined / understood labels,
  trace save warning) for all 15 languages, installed by `i18n/index.js`.
- `i18n/locales/meeting-canvas-feature.js` — the meeting canvas strings
  (chapter divider label, decision/task names, "back to the sound", the
  map's no-audio label, the Participation per-chapter headings and the
  average-phrase row) for all 15 languages, installed by `i18n/index.js`.
- `i18n/locales/onboarding-feature.js` — the readiness row and disc face,
  the silent-microphone note, the provider-key prompts (`keys.*`) and the
  one-time tray notice (`tray.hideHint*`) for all 15 languages, installed by
  `i18n/index.js`.
- `i18n/locales/headset-feature.js` — kinds of devices (`devices.*`) and the
  line about a headset (`headset.*`) for all 15 languages, installed by
  `i18n/index.js`.
- `i18n/locales/meet-feature.js` — Meet auto-record strings (Settings
  section, Recorder cards, tray switch, `warn./error./status.meet*` backend
  messages) for all 15 languages, spread into each locale dictionary.
- `recorder.js` — recording-control wrappers (`start` / `stop` /
  `retrySave` / `pause` / `transcribe` / `save` / `analyze` /
  `saveAnalysis` / `askQuestion` / `askLiveQuestion`; the ask wrappers fold
  the returned `recent_questions` ring into the settings store). `start` /
  `stop` take an explicit origin (`'mouse'` / `'keyboard'` / `'hotkey'`)
  for the once-per-session hotkey-hint toasts (retired for good the first
  time the user acts from the keyboard). Concurrent button, Space-key, and
  hotkey starts share one in-flight bridge promise; the backend
  independently rejects concurrent admission. Save reports `saved` only
  after the bridge confirms both output files. A retryable source-write
  failure moves to `save_error`; `retrySave` calls `stop_recording` again
  without resuming capture, and start/import/reset/navigation guards
  include that state so nothing can replace the backend-owned RAM session.
  Elapsed time comes from backend `timer` events — frozen when capture
  closes, reset only by a new Start or the explicit reset.
- `recording-context.js` — independent Recorder title/name draft, owned by an
  opaque token plus generation and revision. `applyRecordingContext` reconciles
  initial/transition snapshots without losing raw typing to trimmed echoes;
  `startRecordingContextSync` serializes writes and `flushRecordingContext`
  waits for the latest input before any Start or single-file import. Active
  Stop submits its latest fields in the same bridge call. Late replies cannot
  replace a newer draft. `recordingContextBusy` freezes input across admission.
- `meet-auto.js` — Meet auto-record, frontend half: `meetCardView(state,
  recState)` (pure: new-meeting prompt, 30-second discard, idle status line,
  or nothing; a meeting without a link code gets only "Don't record"),
  `stripCountdown(deadline, now)` (pure: seconds left and the bar fraction of
  the 30-second window), `prefillRecordingForm(detail)` (fills only empty
  Recorder fields, never an active form), the `meet-start` / `meet-stop`
  handlers (`start('meet')`, then `claim_meet_session(token)` only after
  admission, then `announceMeetStart`: when the start event's `notify` is on
  and the window is unfocused, the `meet_start` signal plus
  `notify_meet_recording`; `stop('meet')`), and the bridge wrappers for
  settings, rules, prompt answers, discard and pause that refresh the
  `meetAuto` / `meetState` stores.
- `meeting-context.js` — `startMeetingContextSync()` writes workspace title/name
  edits to their captured stem with `set_workspace_context`, preserving the
  350 ms debounce and pushed-value echo guards. A stale response never changes
  a newly opened meeting. `flushMeetingContext()` commits explicit heading
  edits before Start/import replaces the workspace; older no-stem bridges keep
  the legacy setter path. It does not write the independent Recorder fields.
- `background-jobs.js` — the `backgroundJobs` derived store: which
  summary/question entries are visible (a tab's own card covers its run only
  while that tab tracks it; a job for another meeting keeps its entry),
  their percents and the `count` the activity pill shows.
- `history-filters.js` — the History filter stores (`historyQuery`,
  `historyDate`, `historyFlags`, `historyPerson`, `historyHits`), the
  debounced `startHistorySearch` (≥2 characters; a reply applies only to
  the query it answered), and pure helpers: `filterHistory` (day, flags,
  person and text as AND; text matches the row haystack or a backend hit),
  `historyPeople` (one person per case/space-insensitive `personKey`,
  shown under its most common capitalized spelling), `historyFlagCounts`,
  `historyTotals`,
  `hasActiveHistoryFilters`, `resetHistoryFilters`.
- `speaker.js` — pure speaker resolver: a custom `speaker_name` wins;
  Room/import `speaker_id` values fall back to localized `Speaker N`;
  Call segments keep the live `meName` / `themName` fallback. Internal
  role keys are never renamed.
- `share.js` — sharing one meeting: the remembered choice
  (`mt.shareChoice` in local storage) cut to what the meeting has, `shareFiles`
  (flushes a pending title first, because it names the files), `applyShareJob`
  (an older job never overwrites a newer one; a toast only while the window is
  closed), the call link (`copyMeetingLink`, `saveMeetingLink`, `isMeetLink`) and
  `meetingStart(stem, savedAt)`: the start comes from the recording's name, the
  save moment only stands in for imports. `share-demo.js` is its Vite-preview
  bridge.
- `format.js` — `_hhmmss`, `recordingReadout` (floors while capturing and
  rounds after, so the readout and the sidebar duration never differ by a
  second), `formatDateTime`, `formatDay` (weekday and date, the year only when it
  is not this one), `formatTimeOfDay`, `formatDuration`, `formatLength` ("31 min":
  a length that cannot be read as a time of day), `displayModel`
  (human-friendly model name with `fallbackKey`), `mask`, and the
  locale-number helpers: `formatBytes(value, translate, activeLocale)`
  keeps the binary KiB/MiB/GiB units and the historical precision (2/1/0
  digits) while the digits follow the interface language;
  `formatUsd(value, activeLocale)` renders provider cost as USD — never
  converted — with three decimals below a cent and two otherwise;
  `formatCompactThousands` localizes the "12.3k" token bucket;
  `localeLower(text, activeLocale)` folds search text with the interface
  locale (query and haystack both, so Turkish "İlk" matches "ilk").
- `clipboard.js` — `buildTranscriptText(segments, {withTimestamp})` (the
  one `speaker: text` / `[HH:MM:SS] speaker: text` assembly),
  `buildSummaryText(result, t)` (the visible nonempty focus sections,
  localized headings/task details and normalized clocks), and
  `copyText` (clipboard write with a hidden-textarea fallback: the
  helper textarea is `aria-hidden` and never tabbable, and the caller's
  focus is restored after the copy — `select()` moves focus in
  Chromium, which a modal caller must not lose).
- `meeting.js` — timestamp normalization + navigation from a summary item
  (and `focusTranscriptWhenOpen(stem, seconds)`: a history search hit jumps
  to that moment once `load_meeting` has published the meeting)
  or Q&A evidence back to the highlighted transcript segment. On the split
  canvas (`workspaceSplit`) `goToTranscript` only scrolls the transcript,
  which is already on screen, and leaves the rail on the summary or answer
  the reader came from; in the tab layout it opens the Transcript tab.
- `audio.js` — player helpers: `seekRequest` / `requestAudioSeek`
  (a fresh request object per call, so seeking twice to the same second
  still fires), the shared playback clock `playbackPosition` (published by
  the player on every timeupdate/scrub/seek/reset so other views can mark
  where playback stands), `playbackPlaying` (true only while the source
  audio actually plays; the transcript follows the sound only then),
  `momentHover` (seconds of the summary item or answer source under the
  pointer, drawn as a dashed mark on the meeting map) and
  `formatPlaybackTime`.
- `calendar.js` — pure history helpers: `meetingDay` / `meetingsByDay`
  heat counts, Monday-start `monthGrid`, fixed month-independent
  `dayHeat` buckets, localized `weekdayLabels` (narrow glyphs with a
  `short` fallback when the seven collide) / `monthLabel` / `dateLabel`;
  the rolling recency filter `periodStartKey` / `meetingInPeriod`
  (`week`/`month`/`quarter` = the last 7/30/90 local days, undated
  records pass only `all`); and the grouped-list partition
  `meetingRecencyBucket` / `meetingRecencyGroups` (Today / Yesterday /
  This week / This month / Earlier, first matching bucket wins, undated →
  Earlier).
- `transcription.js` — `decodeTranscriptionProgress` (phase + one global
  percent from the backend's per-phase 1000-unit pairs — the bar spans all
  phases, so multi-track runs never spike to 100% per track),
  `transcriptionLabelKey` (stage i18n keys), `transcriptionModelLabel`
  (provenance chip labels like `WhisperX · large-v3-turbo` or
  `Parakeet TDT 0.6B v3 · Q5`; derives the engine from `method` /
  `model_id` for meetings saved before provenance existed, `''` when
  nothing can be named), and `effectivePostStopChoice`.
- `transcription-presentation.js` — one post-capture session per actual worker,
  including optimistic single-file admission and a separate session per current
  batch file. Its seed, elapsed-clock origin and decorative transport position
  survive workspace remounts, locale/theme changes and resize. Live capture and
  source saving do not start this clock. Shared predicates decide when the
  main scene owns the sidebar's progress feedback.
- `tape-mechanics.js` — pure cassette geometry and an unbounded transport cycle.
  A single Archimedean ribbon conserves material across both packs and the
  exposed span; the capstan controls transport, with coherent reel rotation,
  acceleration/braking and ordered cassette exchange (fling out, decelerating
  seat with one bounded settle rebound before the pinch closes). Three seeded
  constructions share the same drive socket. This clock never estimates job
  progress. `rotationFade` turns per-paint rotation into an honest motion blur:
  periodic details that would alias (read as false slow/reverse spin) fade to
  ghosts right at their aliasing threshold.
- `tape-deck.js` — the SVG action rendering two cassette bodies (current/incoming),
  continuous film, moving guides and fixed deck hardware. Ejection carries the
  complete ribbon out with its casing. Localized engraving wraps at a fixed type
  size. A geometry world bounded at 660 px scales the complete mechanism and
  engraving together in wider presentations. Instance-specific gradient IDs
  avoid collisions. The capstan/pinch turning basis accumulates across cycles
  so no exchange teleports their rotation; the read head follows the pinch arm
  with a short mechanical lag. Material-anchored texture (fine grain plus two
  long-period sheen bands wider than the per-paint tape advance) makes the
  ribbon flow readable without strobing. At most 30 paints/s;
  hidden panes/documents, zero-width scenes, OS reduced motion, Animations off
  and non-recognition stages park the loop. Unmount removes all observers,
  listeners and frames; returning never catches up for hidden time.
- `diarization-wave.js` — the Canvas action used only during speaker separation.
  Three translucent filled contours use the canonical `--diarization-wave-*`
  theme roles and a maximum 30 paints/s. Hidden/offscreen/inactive scenes,
  zero size, reduced motion and Animations off park the visible frame; paused
  time never advances contour lifetimes. Theme changes repaint parked frames.
  Unmount removes observers, listeners and scheduled frames. The MIT notice
  for the adapted SiriWave iOS9 contour equations is retained in the source.
- `analysisPhases.js` — the pure phase reducer behind the Summary loading
  card: canonical `PHASES` order, `visiblePhases` (merge only for
  multi-part), `createPhaseState` (stamps `startedAt`, the clock origin the
  card resumes from after a workspace remount), and `applyPhaseEvent`
  (folds one `analysis_phase` payload per the contract above; unknown
  values are ignored for forward compatibility).
- `analysis-providers.js` — `ANALYSIS_PROVIDERS`, the one provider list
  for the AI-models section (product labels untranslated by design so
  surfaces cannot drift).
- `summary-connections.js` — SVG connection geometry and the scene action:
  both endpoints and curve tangents follow the cards' and sheet's actual
  transform matrices. Six paths and their signal overlays update in the same
  animation frame as CSS motion, without Svelte state writes. The frame loop
  stops on unmount, document/scene hiding, OS reduced motion and app Animations
  off; static phase changes and returning to the pane refresh its connections.
- `models-view.js` — the one store-free module deciding what a model is
  called and how models are grouped (Speech recognition, history chips, and
  sidebar builders all import from here): `quantShort` /
  `quantFromModelId`, `nativeNameFromId` / `nativeModelLabel` / `nativeShortName`,
  `nemotronModelLabel`, `languageSummary`, `modelFamilies`,
  `familyForModel` / `familyDefaultQuant`, `computeView` (resolved device,
  adapter, VRAM, Call/Room/Online availability — Room/Online need CUDA),
  `recommendQuant` (the largest quant whose working set — download size ×
  a 1.25 residency factor — fits the detected VRAM; null without a VRAM
  reading, on CPU, or when nothing fits), `filterMatches` /
  `filterFamilies`, and `missingRequirements` (the attention card's
  reasons as i18n keys with jump targets).
- `local-models.js` — the model-selection flow: pure option builders for
  the sidebar's grouped dropdown (`whisperModelOptions`,
  `liveModelOptions`, `nativeModelOptions`, `groqModelOptions` — streaming
  and offline catalogs never leak across groups; `modelEngineFor`,
  `singleLanguageBadge`); `selectTranscriptionModel` (the one async pick:
  localized name/size-aware confirmation for a missing model → atomic
  `set_engine(engine, model)` → `mergeEngineSelection` merges the coupled
  `local_engine`/live fields, a returned `mode` (Call after leaving Interview)
  and remembers `native_model` → explicit
  `download_model` / `download_live_model` after consent → rollback on
  failure); `selectWhisperModel` / `offerActiveWhisperDownload` /
  `whisperModelEntry` for the recorder's direct missing-Whisper offer and
  the guide's promised size; `modelDownloadRelevant` (a download/prewarm
  blocks recording/final passes only when it belongs to the selected
  engine/mode, so Groq/Call records at once while a local model warms);
  `modelSelectionLocked` (a running download locks the Model picker, a
  prewarm never does — the backend re-warms the newly chosen size when the
  current load lands);
  `modelCapabilityReadiness` (the Settings status strip);
  `improveOptions` / `defaultImproveChoice` / `improveChoiceCapabilities`
  (a Nemotron Improve choice disables glossary and diarization, a native
  choice disables the glossary only).
- `glossary.js` — `normalizeGlossary` (trim, whitespace collapse, caps,
  case-insensitive dedupe — the stored value always matches the backend)
  with the limits mirrored from `transcribe/glossary.py` (`MAX_TERMS`
  250, `MAX_TERM_CHARS`, `MAX_VARIANTS`, `MAX_PROMPT_CHARS` 1024);
  structured-template helpers (`normalizeTemplateEntries`,
  `templateCanonicalTerms`, `mergeTemplateTerms`, `flattenTemplateEntries`
  / `flattenAllTerms` skipping flag-excluded entries, `entryExcluded`);
  the pure editor transforms behind `GlossaryEditor`
  (`filterGlossaryEntries`, `addGlossaryEntry`, `setGlossaryEntry`,
  `removeGlossaryEntry`, `moveGlossaryEntry` — position is prompt
  priority —, `toggleGlossaryPrompt`); `glossaryBudget` (the counter's
  backend-mirroring readout: `promptChars`, `included` / `excluded` term
  lists, the simulated prompt, per-term `boundaries`) with
  `entryOutOfBudget`; `draftIsDirty`; and `glossaryAutoApplyVisible`
  (the auto-apply card renders only for the current meeting stem with no
  pass running and at least one reported replacement).
- `hotkey.js` — shortcut capture helpers for `HotkeyInput`:
  `hotkeyFromEvent` (keydown → `{value}` / `{error}` / `{pending}`),
  `hotkeyParts` (stored value → keycap labels), `heldModifiers`.
- `readiness.js` — pure, node-tested onboarding facts. `recommendPath`
  (Nemotron when the spoken language — the transcription language, or the
  interface language with `auto` — is one it decodes, otherwise Whisper
  small; Interview always Nemotron, Room always Whisper),
  `recordReadiness({preflight, setupJob, modelDownload, liveDownload})` →
  `unknown` (no preflight, or nothing the row could install: the disc
  behaves as before) / `ready` / `downloading(pct, source)` /
  `needs_download(kind, bytes, diskBytes, components, target, error)` /
  `needs_key(provider, fallback)` / `blocked(reason)`, `setupProgress`
  (overall share across components), and the point-of-need key helpers
  `providerHasKey`, `credentialArgs`, `settingsSectionForError`,
  `isProviderSetupError`.
- `setup-path.js` — the readiness row's actions: `installTarget(target)`
  (Whisper first persists the promised model through `set_engine`, then
  `download_local_setup`, or `download_model` on a source run),
  `saveGroqKey`, `cancelSetup`, `refreshReadiness` (debounced
  `get_record_readiness`, newest reply wins; called on settings, models,
  key and setup-job events) and `openProviderSettings(errorKey)` (leaves
  Ghost first, then opens the section that fixes a provider error).
- `confirm.js` — the programmatic themed confirm (`confirmDialog(options)`
  stores a request and returns a promise; the global `ConfirmHost`
  renders and settles it — see `src/components/ConfirmHost.svelte`). An
  `extraLabel` adds a middle button that resolves `'extra'`.
- `motion.js` — `motionReduced()`: the reactive combination of
  `prefers-reduced-motion` and the persisted `settings.animations`
  preference.
- `fullscreen.js` — the pure keyboard gate behind the title-bar toggle:
  F11 toggles (even with a dialog open); Escape leaves full screen only
  while no dialog owns the key.
- `window-drag.js` — `startWindowDrag(mousedown)` / `stopWindowDrag()`:
  moves the frameless window through pywebview's `pywebviewMoveWindow`
  callback, binding the mousemove/mouseup listeners on each primary-button
  press, so a remounted title bar keeps dragging; a move without the button
  held ends a drag whose release was lost. Used by `TopBar` and `GhostPanel`.
- `sound.js` — completion sounds synthesized with Web Audio (no assets):
  `SOUND_MOTIFS` (three distinct short variants per event, keys
  `SOUND_VARIANTS` 1..3; `normalizeVariant` / `resolveMotif` fall back to
  variant 1 for anything else; plus the one-variant `meet_start` signal of
  Meet auto-record, gated by `meet_notify` instead of the completion master),
  `shouldPlaySound` (the pure gate: master switch, per-event flag, window
  focus, non-zero volume),
  `soundEventForBridgeEvent` (maps only real completions: `analysis_done`
  with a payload, `done` without `finalizing`, `question_done` /
  `live_question_done`), and `createSoundPlayer` (injectable
  `AudioContext` factory / focus probe / clock; lazily creates and
  resumes the context, selects the persisted `sound_<event>_variant`,
  enforces a 2 s cooldown so simultaneous jobs produce one signal, and
  exposes `preview` for the settings ▶ buttons — bypassing switches,
  focus, and cooldown while still honoring the volume). The bridge holds
  one shared player, calls it at the top of `applyEvent`, and exports
  `previewCompletionSound(kind, variant)`.
- `focus-trap.js` — the shared modal stack: available/tabbable controls,
  radio-group order, initial focus, topmost Escape, background `inert`, and
  restoration. A mutation observer keeps focus inside when a control is
  removed, hidden or disabled; a modal with no available controls owns focus.
  `subscribeModal` moves global feedback into the active dialog before its
  background becomes inert, then restores it through the nested lifecycle.
- `popup.js` — shared viewport placement for Dropdown and transcript actions:
  flips above the trigger, clamps width/height to the viewport, tracks resize
  and scrolling. Native manual popovers preserve DOM/AT ancestry while escaping
  clipping; older runtimes fall back to a portal in the owning modal layer
  (with `aria-owns`) or body.
- `disc-plate.js` — cached canvas layers for the vinyl grooves, fixed rim
  scale and rotating reflection. The compact transport uses the base alone.
- `disc-wave.js` — independent damped rings for the two live meters. The
  square roots of 24 band powers drive progressively shorter waves.
  A rise in the lowest three bands excites an annular membrane with
  fixed rims and a periodic angular axis. The surface pushes the leading
  contour while a delayed strand carries counter-moving upper bands.
- `disc-membrane.js` — shades the slope of each moving surface under two
  lights. Each channel caches its pixel projection and palette until
  resize or theme change. The surface and contours share the same taper
  ahead of the needle. Both modules are tested in
  `frontend/tests/disc-wave.test.mjs`.
- `disc-trace.js` — the conversation disc's trace as pure data: two rings
  of `DISC_SLOTS` level slots plus the captured seconds and the seconds
  one turn covers. `advanceDiscTrace` moves the clock and writes the
  current levels (a gap of up to 3 s is bridged, a longer blind stretch
  stays empty; a backend tick corrects the clock past 1.5 s of drift) and
  folds the trace each time the turn completes; `loadDiscEnvelope` redraws
  it from the backend's per-second history; `discLevel` is the drawn
  height of a meter level. Tested in `frontend/tests/disc-trace.test.mjs`.
- `disc-headset.js` — the headphones on the disc (REC-008): a pure model
  (`advanceHeadset` moves band, cups, microphone arm and the two lights towards
  `{worn, boom, voice, sound}`; the first known state and `snap` never play),
  the pose, a palette mixed from the theme's tokens, and the drawing. The body
  is cached at rest; the lights are pre-blurred sprites that follow the levels.
- `headset.js` — what is said about it, pure: `headsetNews` (the line between
  two `audio_devices` pictures), `microphoneLabel` / `outputLabel` (legend) and
  `discHeadset`. The bridge keeps the line in `headsetLine` for the big disc and
  sends a toast beside live text and on other screens. Both modules are tested
  in `frontend/tests/headset.test.mjs`.
- `meeting-print.js` — a meeting's picture as geometry: `printRing`
  (a ring of digits → silence and three strengths), `printHasSpeech`,
  `ringPaths` (consecutive slices of one strength join into one SVG arc,
  clockwise from 12 o'clock; a full turn is two halves) and
  `meetingDiscGeometry` (two rings for a Call, one wide ring when nobody
  spoke as `them`). Tested in `frontend/tests/meeting-print.test.mjs`.
- `sound-check.js` — the `soundCheck` store holds levels (`me`, `them`,
  0..1) and optional `meSpectrum` / `themSpectrum` from `sound_check_level`
  events through `noteSoundCheckLevel`. System sound sends nothing while
  nothing plays. After `SOUND_CHECK_STALE_MS` without updates, the level
  and spectrum clear together. `resetSoundCheck` clears both channels.
  Tested in `frontend/tests/sound-check.test.mjs`.
- `shortcuts.js`, `settings-nav.js`, `talktime.js` — the pure
  `spaceShortcutAllowed` gate (any open modal, text field, contenteditable or
  native interactive control owns Space, including its icon descendants);
  the Settings nav row order; Participation analytics (pure, frontend-only).
- `transcript-turns.js` — the transcript's reading model, pure:
  `buildTranscriptFlow` folds consecutive segments of one voice
  (`speakerIdentity`: `speaker_id`, else `speaker_name`, else the role)
  into turns, splits a long turn into paragraphs at sentence ends (about
  50 s, hard limit 110 s, or a 4 s pause; a 45 s silence starts a new turn)
  and interleaves the analysis chapters as dividers; empty pieces are not
  shown. `segmentAt` finds the segment being heard: through a start order
  cached per transcript array (saved Calls can be out of order) and a
  running latest-end index, the newest segment still sounding wins, an
  older long one keeps the highlight after a short reply inside it ends,
  and after the last phrase a 1.5 s tail keeps it lit. `segmentEnd` treats
  a saved end equal to the start (streaming engines emit such pieces) as a
  point, never stretching it over someone else's speech. `analysisMarks`
  maps decision/task stamps to the segment starting in that second, else
  the nearest visible words within 15 s. Replayed against every saved
  meeting before shipping; tested in `frontend/tests/meeting-canvas.test.mjs`.
- `meeting-map.js` — geometry for the meeting map and the Participation
  breakdown, pure: `meetingSpan`, `speakerLanes` (one lane per voice, the
  user first in a Call, at most four with the rest folded, runs merged
  across pauses up to 6 s), `chapterBands`, `analysisPins`, `chapterAt`,
  `meetingParts` (the chapters, or equal two-minute-plus slices, at most
  six, when there are none) and `speechByPart` (who spoke how much inside
  each part, drawn against the part's length; overlap scales down).
- `dev-meeting-demo.js` — DEV-only demo meeting for the Vite mock: the
  "Release planning" History row opens a 31-minute call with chapters,
  decisions, tasks and a silent 3 kHz WAV, so the canvas, the map and the
  follow-along can be judged without the desktop app. Only the dev API
  installer imports it; production builds drop it.

## `src/components/`

**Shell and navigation**

- `TopBar.svelte` — frameless title bar: the app identity (title, version,
  and the always-visible session-log button opening `LogsDialog`), the
  persistent update badge, the message-log
  chip (shown once the log is non-empty; opens `MessagesDialog`), window
  drag (`lib/window-drag.js`; none in full screen) / minimize / × (× hides
  to tray; it never stops work), and the
  full-screen toggle (F11; Escape leaves full screen while no dialog owns
  the key; the state persists as `window_fullscreen`). The tally
  lamp renders only while a session is actually live — and only outside the
  recorder view, where the central transport is the single recording signal.
  `ActivityCenter` sits before the window controls. While a batch runs, a compact
  batch-progress action sits in the same titlebar row on every view — the
  quiet rectangular native button (`on:mousedown|stopPropagation` so
  it never starts a window drag), showing `batch.progressTitle`, the
  truncated current filename, and `batch.progress` (the running file's
  1-based index, else done+failed+cancelled, bounded by the queue — never a
  percent; `batch.transcribing` names the file in the tooltip and
  `sidebar.recording` marks the click destination in the accessible label);
  the fixed label/count never shrink — only the filename ellipsizes — so
  long names cannot push the window controls off a 900px-wide shell.
  Clicking only sets `view = 'recorder'` (never mutates the queue or calls
  the backend) where the queue card and its Cancel live. No live region on
  the chip, so progress updates are not announced as a stream. It hides as
  soon as the queue leaves `running`.
- `Sidebar.svelte` — 264px, fits the 760px window without scrolling.
  Top: a view-only nav (Recording · History, plus a Meeting tab while a stem
  and transcript exist — it changes only `view`, preserving RAM results and
  the active workspace tab without a disk reload); a live capture lights a
  record lamp on the Recording tab. Then, top to bottom: **What are you
  recording** — four mode tiles (`.mode-tile`, `role="radio"`, ordered
  call · room · online · interview, short `sidebar.modeTile.*` labels, the
  `mode.*.hint` as tooltip and as one line under the tiles; Room/Online
  disabled with a hint on the CPU runtime; picking Interview merges the
  engine fields `set_mode('interview')` returns after switching a
  non-streaming engine to Nemotron, and picking any other mode clears the
  interview flag through the same settings event); the **Transcription** summary
  (`SidebarSummary`: model + Local/Cloud badge, "Language · Live text"
  line, a warning tone while the Nemotron Live Runtime is missing) that
  opens in place to the **Type** segment (`.type-seg`), the single grouped
  **Model** dropdown, language and the live section (Off | By chunks for
  Whisper/Groq, always-on for Nemotron with the inline runtime download,
  final-only for native; "Live settings…" opens Settings → Speech
  recognition at its live-text block);
  the **AI helper** (`AiHelperRow`); `GlossaryRow`; **Sound** — icon-labelled
  mic/loopback `Dropdown`s (explicit Auto system-output option) with a
  refresh button and 6-bar level meters while capturing; a danger
  **storage notice** only once `storage.over_limit` (its link opens
  Settings → Recording); and the footer **Settings** button.
  Every transcription pick goes through `selectTranscriptionModel` →
  `set_engine`. A missing model shows a download arrow (inline spinner +
  percent while downloading), a single-language model carries a short
  badge, a missing local pick asks the localized name/size-aware
  confirmation, and only a missing Room/pyannote bundle opens Settings via
  `desiredSettingsSection`. `needs_local_setup` responses keep the previous
  selection and open the consent dialog — no silent auto-download path. The
  selector lock uses `modelSelectionLocked`: a running download locks the
  picker, while a model prewarm does not. A running summary/Q&A does not
  lock Type, Model, or language — the pick only shapes the NEXT
  transcription and the job snapshots its provider/model/key at admission;
  mode, devices, and Settings keep the full lock (`selectionLocked` vs
  `locked`). Recording and pause lock all of these, including device
  handlers before any optimistic store update, and fold the Transcription
  summary; the AI helper stays live (`aiLocked` = saving, final pass or
  batch). History navigation stays available under its separate
  `navLocked` rule (BUG-006). A running batch joins
  `locked`/`selectionLocked` but never `navLocked`: navigation stays
  reachable, and the topbar batch action plus the recorder's queue card stay
  the way back to the queue and its Cancel.
- `SidebarSummary.svelte` — a sidebar group that is set once and read
  often: collapsed it is one summary line (title, optional badge, dim second
  line, `warn` tone); expanded the default slot opens below through
  `Expandable` (children stay mounted and inert while closed). `locked`
  keeps it closed behind a lock glyph.
- `AiHelperRow.svelte` — the AI provider for summaries, questions and
  interview answers, on `SidebarSummary`: collapsed it names the active
  provider and its model; opened it lists Open Router, Groq and Cerebras
  (disabled with "no key" when `get_credentials` has no token — only key
  presence is kept) plus every complete Custom API profile. A built-in pick
  calls `set_analysis_provider`; a profile calls `select_custom_profile`
  then `set_analysis_provider('custom')`. "Models and keys…" opens Settings
  → AI helper. Live during capture by design (the backend admits it).
- `GlossaryRow.svelte` — the next recording's glossary as one row of the
  sidebar (locked with the transcription pick): the compact
  `GlossaryCounter` (or the add-term placeholder) opens `GlossaryHubDialog`
  in meeting mode, the layers button opens `TemplatePickerDialog` and seeds
  the meeting list through `apply_glossary_template`.
- `ActivityCenter.svelte` — the titlebar activity pill and its popover, the
  one home for background work: one entry per download channel (Whisper/
  pyannote and the live catalog hold independent locks, so both can show),
  a `modelDownloadRelevant` prewarm, a final transcription pass the current
  screen does not show (`transcriptionSceneOwnsProgress`; label from
  `transcriptionLabelKey`, Cancel → `cancel_transcription`), the deferred
  final passes (running with percent, then queued — "After the recording"
  or, for a pass an open sent there, "Continues in the background" — each
  with Cancel → `cancel_deferred_pass`), and the `BackgroundJobs` entries. The download that makes recording possible
  (`recordReadiness` → `downloading`) is left out on the recorder, where the
  record disc and its readiness row narrate it; other views list it. A
  running entry is text + percent + bar, no
  spinner; an unknown total renders the shared indeterminate shimmer without
  a fake 0%. A failed download keeps a danger entry with Retry (the live one
  also its ✕ dismiss via `cancel_live_download`) and turns the pill red.
  The pill shows the single entry's label and percent, otherwise
  `activity.tasks`; it counts exactly what the popover lists. The wrapper
  stops `mousedown` so the titlebar drag never swallows a click;
  outside click and Escape close the popover.
- `RecoveryBanner.svelte` — failures that need the user's hand, above the
  content of every view but History: a failed final transcription pass
  (`status.transcriptionError` + the error, Retry → `transcribe`) and a
  source-save error away from the recorder (Retry → `retrySave`; the
  recorder narrates its own save failure). Retry is disabled and
  handler-guarded while a batch runs.
- `BackgroundJobs.svelte` — the background summary/question entries in the
  activity popover, driven by `lib/background-jobs.js`: an entry appears only
  once the user is actually away from its tab (the workspace is the active
  view AND the tab is selected) — except that a job running for another
  meeting keeps its entry even on its own tab, whose card covers only its
  own meeting's run (`analysis_job` / `question_job`). Each running entry
  ends with a Cancel button (`cancel_analysis` / `cancel_question`,
  labelled "Cancel summary" / "Cancel answer search"; BUG-038), so a job
  stays stoppable from History too. Each running entry is text + a progress
  bar only (no spinner icon): determinate at the backend ratio with the
  percent kept in the text, the shared indeterminate shimmer while a
  single-request job has no meaningful percent. An answer landing unseen
  turns the question entry into an **answer ready** jump that reopens the
  meeting on the Questions tab (and closes the popover). A summary and a
  question running together each keep their own Cancel.

**Recorder and workspace**

- `Recorder.svelte` — the recorder screen around its transport, the
  conversation disc (`ConversationDisc`, below): one instance for every
  layout, so the trace it holds survives the switch between the big disc
  and the compact transport. **Red strictly means capturing** — prewarm
  keeps the dark label while a pilot light circles the disc; post-Stop and
  single-file processing replace the transport with `TranscriptionProgress`.
  Batch processing shows the same scene for the current file, with
  cancellation owned by the existing queue card. The button is disabled
  only while a `modelDownloadRelevant` download/prewarm runs. A source-save
  failure turns the centre into Retry and mounts the `status.saveError`
  alert; it never relights the recording controls. There is no first-run
  wizard: when the host's preflight says Start could not transcribe, the
  disc shows what is missing and `RecordReadiness` (below the disc) offers
  the one install, key or mode switch that fixes it; once it is fixed the
  disc flashes and the row says "Ready" for six seconds. The recorder runs
  the sound check by itself while it is mounted, idle and on screen
  (`document.visibilityState` and the host's `windowVisible`); it closes
  immediately after a host hide or Start, with a 2 s grace only for page
  visibility changes. It reopens on a mode or device change, except when the
  automatic system sound follows Windows, which the backend does; probe RPCs are
  serialized and stale open replies are ignored so a late stop cannot close
  the replacement probes. A refused open retries three times 1.5 s apart. It
  names a channel in trouble in the disc's legend (`recorder.noData` /
  `recorder.weakSignal` from `channel_health`, a channel the check could
  not open, or `readiness.micSilentShort` with a line under the disc after
  5 s of exact digital zeros), and asks `get_capture_envelope`
  to redraw the trace when the disc appears in the middle of a recording
  or the window returns from hiding. While live transcription is active
  the centered UI collapses into a compact top transport (the small disc,
  the clock beside it, Pause and the two mini meters with the kind of device
  under each) and the `LivePanel`
  drawer (`.live-row`) fills the rest. While
  an interview session is visible (`interviewVisible`, minus a finished
  session left behind on Ghost exit: `recordTabHidesInterview`), `InterviewPanel`
  moves into a fixed 320px `.interview-rail` beside the capture column
  (`.recorder-shell` row; each pane keeps its own scroller). The pending
  meeting fields (title and, for Call/Interview, the "them" name) sit
  under the disc for the next meeting, including with a saved workspace
  open, and during capture (compact in the live strip). Next/Current labels
  make the owner visible; initialization/admission locks prevent stale edits.
  The fields hide while saving or a final pass
  runs. Idle state: one shared center-column width (`min(480px, 86%)`)
  across the meeting fields, a **source-ready** notice with Transcribe when
  audio exists without a transcript, the interview card (only in the
  Interview mode), and the quiet
  **Transcribe audio files** link (single or
  multi-select picker; an inline card with the optional "Separate
  speakers" toggle — shown only when diarization is available; the chosen
  file is copied into `recordings/` as `import_<unix_ts>_me.<ext>` so
  retry/save/cleanup match the normal flow; the batch card adds per-file
  progress, Stop, and an Open link per saved result); the Room/Online
  preflight **Maximum speakers** selector (Auto or 2–10, frozen into the
  recording at start from button, Space-key, and hotkey alike) joins the
  same column.
- `ConversationDisc.svelte` — the record transport. One Canvas: a record
  plate whose centre label is the Start/Stop button with the clock. During
  capture a needle travels the ring and leaves a continuous trace — the
  microphone outward, system sound inward, silence a hairline; the whole
  meeting always fits one turn (when the needle completes it the trace
  folds to half and the four rim numerals double; `lib/disc-trace.js`
  holds that model). The canvas reaches a tenth of the disc width past each
  side, never past the clipping column, so the side numerals stand beside
  their rim marks outside the plate; a narrow column shrinks the disc to
  keep that room. Before Start each open probe drives a wave that brightens
  briefly on bass attacks and settles to a hairline in silence. During
  capture the disc reads the two spectra from `channelHealth`. Only the
  unused arc carries the dimmed film and live strands, hidden on pause
  and in compact or reduced-motion mode. The reflection turns
  with the signal while the scale and engraved meeting title stay fixed.
  `warming` circles a pilot light while a model loads and flashes once
  when it is ready. `ready=false`
  (before Start only) dashes the baseline and the label rim, puts `face`
  (`download` / `downloading` / `key` / `blocked`) and `faceText` (a size,
  a share) in place of the dot and clock, marks the hub `aria-disabled`
  (hover and focus still work) and turns a click into a `blocked` event;
  `setupProgress` fills a ring hugging the label clockwise (0..1) or
  circles the pilot on it (-1) — inside the voices' band, so a live
  microphone contour of the same warm colour never hides it — and the
  not-ready → ready change flashes like a finished prewarm.
  `flash()` is the same greeting on demand. `loadEnvelope` redraws
  the trace from the backend's level history; a stretch nobody painted
  stays empty instead of being filled with the current level. `compact`
  is the 60px transport of the live-text layout: the whole disc is the
  button, without clock, numerals, engraving or legend. The legend under
  the big disc is the two channel meters (`role="meter"`, a lamp that
  follows the level, the device kind or the host's trouble note); `note` is
  one line below it, out of flow, with an optional button (`accept`).
  `headset` puts the headphones on (`disc-headset.js`), in the band of canvas
  above and beside the plate; the side numerals then stand on the cups. `marks`
  draws a line across the ring at the seconds the devices changed. It
  paints ~30 times a second while something happens and ~10 asleep. An open
  sound check counts as asleep while it is silent or the window has no focus:
  every paint makes the compositor produce the whole transparent window, so
  the loop sleeps on a timer between calm paints and wakes at once on sound or
  focus. A recording always keeps the full rate. With
  decorative motion off the reflection stops, the sound check uses plain
  level rings, the trace updates 5 times a second and an idle disc parks
  its frame loop entirely. Colours come from the theme tokens
  (`--me-rgb`, `--them-rgb`, `--record-color`,
  `--accent-rgb`) and repaint on theme change. `DISC_DEMO`
  (`lib/interview.js`: `?disc=demo` in the Vite dev server only) feeds a
  synthetic meeting for design work. No strings of its own.
- `LivePanel.svelte` — the live drawer over the Recorder: the accumulating
  me/them transcript (labels resolved against the `liveThemName` snapshot
  frozen at recording start — a name typed mid-call never rewrites shown
  lines), auto-follow that pauses when the user scrolls up and resumes at
  the bottom, dimmed `aria-hidden` streaming tails from `liveUnstable`, a
  header copy button, and the continuous lag readout (warning tone past
  5 s). Auto-follow takes the scroll intent synchronously — `wheel`-up and a
  scrollbar/touch `pointerdown` flip `following` off before the async scroll
  event and the next `afterUpdate` could re-pin the list, so manual
  scrolling works while lines keep arriving. The composer is the Questions
  recipe (a bordered footer holding a rounded `focus-halo` field, so the
  halo is never sliced by the drawer's `overflow: hidden`; both the
  Questions and live composers carry `aria-label` from their placeholder
  key, so the name survives typing); the retired
  draft note is gone. A failed live question renders a `notice danger`
  card in the thread with Retry (re-asks the last submitted question).
  While a live answer streams (`liveQuestionDraft`), its pending card shows
  the growing text and a "writing…" mark instead of the typing dots;
  `live_question_done` replaces it with the final answer and evidence.
  The transcript/lag/clock are not a live region; the bridge announces job
  changes and Q&A errors through global feedback. Real processed-part counts
  expose a named progressbar, without repeatedly speaking the transcript.
  Rendered only while `liveActive`, in normal flex flow; this includes the
  Interview mode's Call microphone/loopback path, so the Interview mode hides
  only ordinary live Q&A, never the transcript. No separate recording
  indicator. Mounted by `Recorder.svelte`. While the Interview mode is active
  the ordinary drawer composer is replaced by the one-click interview answer
  flow (`InterviewPanel` below).
- `InterviewSetup.svelte` — the preparation card on the idle recorder
  (rendered there only in the Interview mode): one row with the static
  Interview title on the left and the always-visible **Prepare…** and
  **Enter ghost mode** buttons on the right (Prepare opens the preparation
  dialog; a Settings-style two-pane window: the profile switcher above the
  sections (switching asks Save / Don't save / Cancel when the draft or the
  typed knowledge folder is unsaved), sections Resume,
  Vacancy, Quick and Full, Personal rules (+ the experience rule),
  Language (+ English level), Providers and Check on the left with status lamps,
  one editor on the right, explicit Save —
  never autosaved per keystroke; a failed save keeps the draft and opens the
  section of the invalid field). The next
  preparation draft always starts from the saved settings profile
  (`$settings.interview_profile`), never from an old archived frozen
  session profile. Each instance tracks a saved-profile
  baseline: clean cached drafts follow saved settings on hydration/reopen or a
  save from another instance; edited/rejected drafts keep their values
  (BUG-033). There is no scenario checkbox: the Interview mode is the switch,
  and leaving it clears the persisted flag (BUG-049).
  Readiness is computed live (`interviewReadiness`: Nemotron engine — on
  any other engine the whole card hides, no notice — plus live transcription
  with its hint; the Live notice jumps to transcription settings).
- `InterviewProfileSwitcher.svelte` — the profile button at the top of the
  preparation nav (eyebrow «Profile» over the profile name, up/down chevrons)
  and its `role="menu"` popup (`floatingPopup`): the profiles as
  `menuitemradio` with a check on the one on screen, a rule, then New, Copy,
  Rename and Delete as `menuitem`s. It only dispatches `select` / `create`
  (`true` = copy) / `rename` / `delete`; `InterviewSetup` asks about unsaved
  edits and calls the bridge.
- `InterviewCheck.svelte` — the Check section of the preparation dialog: an
  editable list of sample questions, Check / Stop, and one card per answered
  question with Quick and Full (`AnswerText`), their word count, time and
  model, the knowledge files used or the error. Answers sit in a column as
  wide as the Ghost answer text, and a repeated check shows the previous
  answers beside the new ones. It sends the dialog draft, saved or not;
  its questions are bound to the draft (`questionsText`) and saved with the
  profile, the answers are never saved, and switching profiles drops them;
  disabled while a recording is in progress.
  `interview-prep-feature.js` supplies its strings, the experience rule and
  the `by-question` format name in all 15 locales;
  `interview-profiles-feature.js` supplies the profile list, its actions and
  errors.
- `InterviewPrompts.svelte` — preparation-only list of answer formats, status,
  one Full choice and the three always-visible text fields, each as tall as
  its text. Copy, rename, delete
  and edits stay in the preparation draft; `commitForSave()` asks for a name when
  a built-in format was edited and returns what the dialog's Save writes.
  Preparation opens during recording/paused capture with the next-session
  explanation; save/transcription/batch outside capture retain the guard.
  All strings in all 15 locales. The optional global preparation
  dialog also carries primary/reserve provider settings for both answer tiers.
- `InterviewKnowledge.svelte` — the Knowledge base section of the
  preparation dialog: the section header, the editable path with native
  Choose beside it, a status bar (lamp lit only for a checked folder, the
  completion-only polite summary, Check and Clear), full problem
  list and inline index help (including shared notes within the same Obsidian
  vault, while index.md remains in the selected folder). Choose/Clear persist
  immediately; typed paths
  persist on Check or the parent's Save. It checks on open, preserves input
  across failures and ignores stale/unmounted replies, using the directory
  settings-event revision even for a batched change-and-revert. Reports never
  replace the recording's frozen report. `knowledge-feature.js` supplies all
  45 strings in each of 15 locales; compiled behavior and locale contracts
  live in `interview-knowledge-ui.test.mjs` and
  `interview-knowledge-locales.test.mjs`.
- `InterviewPanel.svelte` — the one-click answer, the first-person
  suggestion, and the suggestion history. Live on the recorder in the
  bounded `.interview-live-row` grid next to the transcript (wide panes
  adjacent; narrow panes stack with the answer taking 2/3 of the
  available stacked height via the Recorder `width < 692px` container
  query `minmax(0, 1fr) minmax(0, 2fr)` on `.with-interview` rows only;
  ordinary live recording keeps a single full-height transcript pane; answer more
  prominent than details). Exactly one default primary action lives in
  `.interview-controls` (`flex: 0 0 auto`, non-shrinking) outside the
  `.interview-body` scroller: Get answer / Cancel share one stable
  `.ask-slot`, plus the short transcript hint and the optional
  clarification. The clarification is a blank closed
  `details.manual-block` titled Clarify the question (optional) —
  never auto-filled from speech; empty/whitespace falls back to
  conversation mode; only typed text is an override. Scroll ownership is per-pane: the `LivePanel`
  `.live-list` and the `InterviewPanel` `.interview-body` scroll
  independently, headers never shrink (`flex-shrink: 0`, body `flex: 1`),
  and the row itself does not scroll; read-only (`readonly`) in the workspace Interview
  tab after Stop / history restore (that tab exists only while the
  session owns history). The typed clarification survives snapshots,
  transcript lines, errors, closing the details, and remount; "Use conversation" shows
  only while a manual edit exists and resets the store to `null`
  (blank/closed editor, conversation mode again). Get answer readiness
  follows committed interviewer speech or the current gray `them` tail
  (falling back to `session.question`) or a typed manual override — empty is
  refused only with neither; over-4 000-char manual input blocks with an error
  that stays visible even when the details block is closed, while a long
  automatic turn never blocks; empty/whitespace manual text sends `""`;
  double press admits one job; error cards are local with Retry reusing
  the frozen snapshot; a sidecar-save failure renders its own SaveRetry
  card distinct from provider errors, and SaveRetry stays available in
  the read-only view too (the RAM session survives there). The saved draft
  is labelled with the frozen `submitted_question` while the automatic
  choice already advances to the next turn. History rows use a stable key
  with the backend-order index (`id/question@index`), so duplicate or
  missing ids can never break the list; answers carry the real
  provider usage/cost footer. After Stop the panel turns
  read-only even on the recorder (only a live session accepts jobs).
  Streaming fills the draft without resetting scroll or text selection;
  job changes and errors announce through global feedback. All 15 locales
  carry `transcriptHint` / `manualQuestion` / `manualHint` plus the
  updated placeholder / wait / useLatest copy; both themes/styles. A DEV-only demo strip
  (`INTERVIEW_DEMO_STRIP`, Vite dev only) drives the empty / running /
  delta / error / ready / cancel / retry / save-fail states against the
  synthetic browser mock — never shipped, never a production fallback.
- `GhostPanel.svelte` — compact transcript and dual-answer surface, opacity
  controls, labelled shortcut disclosure, both/quick/full views, mouse
  movement from the grip or empty header (`lib/window-drag.js`) and
  debounced native height fitting, a right-edge width
  handle (drag or arrow keys, `resize_ghost_width`) whose extra width goes to
  the answer column; answer readiness also
  follows the visible gray interviewer tail. The transcript scroller has a
  sticky bottom: after a scroll into history it returns to the latest line
  once new text has waited out a 6 s reading pause. GhostPanel owns a compact
  nine-binding sheet and a separate information popover; answer metadata no
  longer occupies each tier's header. `ghost.js` exports `ghostHelpToggle`
  and `bridge.js` routes native help actions to it.
  `styles/theme.css:--ghost-text-halo` is the canonical Ghost glyph-edge
  recipe; GhostPanel reuses theme surfaces for controls while keeping panel
  alpha intact.
- `GhostAnswer.svelte` — independently loading/cancellable answer, partial
  output, errors/retry, prior answer and tier history. Current, prior and
  historical cards expose localized Copy actions through shared `copyText`;
  answer/details prose is selectable, and async copy snapshots never include
  another tier or UI labels. The main card shows only the current attempt's
  own text (`ghostDraftView`); an older text appears once as "Previous
  answer" / "Previous attempt" (a folded `<details>` while the tier still
  waits for its own text, `ghostPriorCollapsed`; GhostPanel holds the answer
  pane height meanwhile, `nextGhostHold`), interrupted text as "Not finished";
  "Understood as" shows the attempt's `resolved_question`, "Waiting for the
  quick answer" a waiting Full and a flag a refined Full; a continuing Full
  shows its story under "Continues Quick" ("Nothing to add to Quick" when the
  story is empty; "Understood as" only in the Full-only view, where `showLead`
  adds Quick's text above it, dimmed) and copies Quick, a blank line and the
  continuation as plain text (`answerPlainText`);
  Copy
  dispatches `copied` with the card owner for the trace.
- `AnswerText.svelte` — renders one answer or details field from
  `answerBlocks` as `<p>`/`<ul>`/`<ol>` with `<strong>`/`<code>` text nodes
  (never `{@html}`; no whitespace text nodes between elements, so a
  one-paragraph answer's `textContent` equals its text, while line breaks
  become `<br>` and list items); GhostAnswer and InterviewPanel use it for the current, previous,
  lead and history answers.
- `GhostSettings.svelte` — Ghost preferences, routes and hotkeys in Settings
  General; each tier card edits provider/model, reserve and reasoning level,
  saved together; `routesOnly`/`locked` reuse its tier editor in
  preparation (the dialog's section header, tiers named Quick and Full, no
  width cap), where the tiers have no buttons of their own: the host's Save
  calls `saveRoutes()`, `bind:edits` keeps unsaved edits across a close and
  `bind:routes` gives the check both tiers as on screen. The background
  opacity slider is disabled with the "not supported" warning only while
  Ghost is on and the OS refused transparency; with Ghost off the support is
  unknown, so the slider stays a usable default. Hotkeys use `HotkeyInput`.
- `HotkeyInput.svelte` (+ `lib/hotkey.js`) — the shortcut capture field for
  the Recording and Ghost hotkeys: click (or Enter/Space), press the
  combination; it shows the value as keycaps. The value is read from
  `KeyboardEvent.code` (any layout records the key Windows registers) in the
  backend's `ctrl+alt+r` form — modifiers ctrl/alt/shift/win plus a-z, 0-9,
  F1–F12, Space or Enter; a bare key other than an F-key, or one the backend
  cannot register, is refused with an inline line. Escape cancels without
  closing the dialog (`preventDefault`), Backspace/Delete clears (off), Tab
  leaves. Emits `change` with the new value.
- `SharePanel.svelte` — the Share window under the header's button: which files
  to copy with their sizes, the recording format, **Copy N files** and **Show in
  folder**. The button's place fills up while the recording is put together
  (Cancel beside it); after copying the window stays and names the files and
  Ctrl+V. The call link sits below with its own Copy, because a chat that
  receives files drops the text next to them; it can be added or changed there.
  Escape and a click outside close it, the focus stays inside until then. The
  chips under the meeting title (`.file-chip` in `MeetingHeader`) copy one thing
  at once: the recording, the transcript or the link.
- `MeetingsFolderCard.svelte` — Settings → Recording → Files: where the readable
  meeting folders live (Open, Change), the switch for every new meeting, earlier
  meetings without a folder with **Add them**, how many are still being made,
  and the last error.
- `SourceRecordingsCard.svelte` — Settings → Recording → Files: the
  source-audio storage gauge (hue interpolates green → amber → red toward
  the warning limit), file count and limit, the over-limit warning, and the
  scoped cleanup (all / older than 7/30/90 days, confirmed; disabled while
  capture, saving, a final pass, a batch, a summary/question or a draft
  owns the folder, or when there are no files). The count line is a plural
  (`sidebar.storageMeta` one/few/many). A disabled `.btn-danger` drops its
  red to read as an ordinary inactive button; Speech recognition's
  **Clear all** models is disabled while the models folder is empty.
- `RecordingSaveStatus.svelte` — shared source-save notice in GhostPanel and
  the normal App shell. `lib/store.js:recordingSaves` receives initial
  hydration and `recording_saves` bridge events, remains independent of
  current capture, and exposes per-stem Retry through
  `retry_recording_save`. Uses existing all-locale saving/error/retry strings
  and theme tokens. Ghost Start is disabled only by actual stopping/save-error
  or a running final pass; frozen recordings saving in the background do not
  block it.
- `HistoryView.svelte` — the whole archive, newest first, grouped under
  mono recency heads (Today / Yesterday / This week / This month / Earlier,
  each with its count and total length; in flow, not sticky). No rolling
  period: an empty week can never dead-end. The filters live in the sidebar
  (`HistoryFilters`) and the shared `lib/history-filters.js` stores; on
  mount the view resets them and starts the debounced backend full-text
  search. Active filters show as removable chips above the list with
  "Reset all"; the header shows the visible count and total length. A row:
  the meeting's disc with the analysis glyph in its centre (`MeetingDisc`),
  the title (or date), a `.hint` meta line (who — the
  `participants`, mode, `transcriptionModelLabel`), then a search hit
  snippet with the match highlighted, else the summary's first sentence,
  else the quoted opening transcript line; on the right the time (clock
  for today/yesterday, date + time earlier) and length, plus badges (hit
  time, draft, Q&A, interview hints). Each row is a plain container: one
  native **open** button (named `aria-labelledby` the title, metadata via
  `aria-describedby`, disabled while busy/opening) and a SIBLING ⋯ menu
  button (`role="menu"`: copy all, rename, export Markdown, results
  folder, delete) — never nested interactives. The ⋯ button is always
  visible (36px, quiet at rest, full strength on row hover/focus; a
  hover-only reveal vanished in the translucent Qt host). Opening a search
  hit lands on that moment (`focusTranscriptWhenOpen`). Opening follows
  `$can('load_meeting')`: during the previous meeting's post-Stop pass it
  stays open and that pass finishes in the background (REC-007; a reply
  `current` for the meeting that pass writes just shows its workspace);
  while opening waits (capture, saving, Improve and other passes) a
  `.open-lock` line under the heading names the reason instead of silently
  greying the rows. A meeting in the deferred queue shows a Finishing /
  Finishes-after-recording mark whose hint follows the item's `cause`. A
  running batch joins `busy`, so opening, rename and delete disable before
  the backend rejection; copy, export, search and the filters stay usable. The confirm
  handlers re-check the lock because the themed delete/rename dialog can
  already be open when a batch starts. Copy loads and formats the full
  transcript in Python; malformed files are omitted without breaking the
  list.
- `MeetingDisc.svelte` — a meeting's picture as a small record (SVG):
  the row's `print` drawn by `lib/meeting-print.js`, the user's voice on
  the outer ring and `them` on the inner one, three opacities for how much
  of each slice is speech; the default slot is the centre label.
  `HistoryView` shows it in place of the square glyph (the analysis glyph
  moves into its centre) for every meeting whose print has speech; a
  meeting without speech keeps the square glyph.
- `HistoryFilters.svelte` — the sidebar while History is open (in place of
  the recording rack): the search box (`historyQuery`, with a clear
  button), the embedded `MeetingsCalendar` (a click picks or clears the
  day), "Show" chips (with summary / with questions / drafts, counted,
  disabled at zero), "With whom" chips from `historyPeople` (the first 8,
  "N more" reveals the rest; the selected person always stays visible), and
  the archive total.
- `KnownNameInput.svelte` — a name field (combobox) that offers the people
  the user already talked to: focus or a click opens the list from
  `historyPeople` (most frequent first, filtered by what is typed; a filled
  exact name lists the others), one click or Arrow + Enter fills it,
  Escape closes the list and is marked handled so a parent editor does not
  also cancel. Typing a new name still works. Used for the Recorder's
  "them" field and the workspace header's "them" chip editor.
- `MeetingsCalendar.svelte` — the month heat plate (`embedded` renders it
  always open without the toggle, filling the History sidebar): fixed
  month-independent buckets, a warm digit plus a faint same-hue tint,
  Monday-start grid, localized labels, month navigation, `.mount-fade`
  on month change. APG day grid (`grid`/`row`/`gridcell` with a button
  per day, `aria-selected` on the selected cell and `aria-current="date"`
  on today): one roving tab stop (selected day, else today, else the
  1st), Arrow keys step a day/week and Home/End jump to the week's
  edges — crossing a month edge switches the month and refocuses the
  same date in the remounted grid, while the nav buttons keep focus on
  themselves and the month heading is `aria-live` so the switch is
  announced. "Today" follows the wall clock (`watchTodayKey`: refreshed
  at each local midnight and on visibility return; cleaned up on
  unmount) instead of freezing at the mount-time key.
- `MeetingWorkspace.svelte` — the meeting canvas. From 820 px of
  workspace width the transcript stays on screen in the left column through
  the full height, and Summary / Questions / (Interview) / Participation
  become the tabs of a side rail (`clamp(330px, 36%, 500px)`); narrower
  windows keep one tab strip that includes Transcript. Both layouts place
  the same mounted panes by CSS alone (a grid with the panel as
  `display: contents`), so a resize never loses scroll, search or a typed
  question; the split publishes `workspaceSplit`. On the canvas a request
  for the Transcript tab (a meeting load, a History jump) keeps the rail on
  its last tab, and the transcript is a labelled region instead of a tab
  panel. Tabs follow the APG pattern: tab↔panel ids are wired through
  `aria-controls`/`aria-labelledby`, one roving tab stop, and
  Arrow/Home/End move focus with automatic activation (hidden panes are
  `display:none` and out of the focus/AT tree). The tab strip is the header
  of the card it switches (the open tab underlined with the lamp): inside
  the panel in the narrow layout, and in the split the strip and the open
  pane draw one rail card whose header shares `--pane-head` height and the
  `--pane-line` hairline with the transcript toolbar. Readiness is a small
  dot drawn out of flow, not a badge — the row never shifts; the
  participation tab turns ready once the transcript carries any speaker
  separation. `MeetingHeader` sits above the canvas
  and the meeting map (`AudioPlayer.svelte`) below it.
- `MeetingHeader.svelte` — the open meeting's header. The title is its own
  rename button (pencil on hover/focus) that swaps to a same-size input
  bound to `meetingTitle` (Enter/blur keep, Escape restores); the meta line
  shows the day and time the meeting began (when they are not the title
  already), its length in words, the
  "them" chip (Call meetings: `workspace.withName` / `workspace.addThem`,
  editable in place) and the mode. Both edits freeze while saving,
  `save_error` or a final pass runs. Actions: a primary **Save** only for an
  unsaved result (the transcript saves itself by default), a primary
  **Transcribe** when source audio has no transcript, a primary **Share** for a
  saved meeting (opens `SharePanel`; another meeting closes it), and the ⋯ menu
  (`role="menu"`:
  Transcribe again, Save transcript with the draft/re-save hint). A running
  batch disables and handler-guards every save/transcribe action — the
  queue drives the same engine pool, so a click must never become the
  backend's `error.batchRunning` toast.
- `AudioPlayer.svelte` — the workspace's bottom transport and meeting map,
  fed by `get_meeting_audio`; the Call me/them tracks play in sync; Play
  after the end restarts both at zero, while explicit timestamp seeks keep
  their position. The map (`meeting-map.js`) draws the chapter bands
  (a title where it fits, else the chapter number), decision diamonds and
  task dots, one lane per voice with the played part brighter, the accent
  playhead, and a dashed mark for `momentHover`. Hovering shows a card
  with the time, the chapter and the words said there (or the pinned
  decision/task). The map is one `role="slider"` with
  `aria-valuetext` = human time plus the current chapter; pointer drag
  scrubs, Arrow ±5 s (Shift ±30 s), PageUp/PageDown ±60 s, Home/End, and
  Space/Enter toggle playback. Paused, a scrub on the canvas also scrolls
  the transcript to the new spot. Without source audio the map stays
  (no play button): a click or key opens that moment in the transcript.
  `playbackPlaying` mirrors the player state.
- `TranscriptView.svelte` — the transcript view. Its head row is the card's
  header bar (the rail tabs' height and hairline): search as a soft filled
  field, then frameless text controls — **Improve** in accent ink, Copy —
  and the More menu. Search, copy, native
  text selection, the unified Room/import speaker-naming editor (every
  detected `speaker_id` as localized `Speaker N` with sample turn and
  custom name; one field + an explicit whole-transcript warning when
  diarization is absent), the persistent `transcriptionWarning`, draft
  badge and live-draft banners. The text reads as turns
  (`transcript-turns.js`) on one time · speaker · text grid (turns and
  paragraphs are subgrids, so the name column fits the longest name, up to
  124 px, and every turn's text starts at the same edge; a hidden probe
  measures every name the whole transcript shows, and once one is wider
  than 96 px the whole transcript puts names above the text, so a long
  name never narrows the text): the name once
  per turn behind a voice dot, both in the voice color (diarized voices
  take their palette hue); a turn of several paragraphs draws a thin thread
  in that color from the dot past its continuation paragraphs (hidden once
  the name moves above the text),
  paragraphs inside a long monologue, the analysis chapters as dividers,
  a 76-character measure; under 560 px of transcript width the name moves
  above the text. Every paragraph time is a native button (Enter/Space, one
  `requestAudioSeek` per activation; on hover the time itself turns
  accent — no overlay appears on it, since the transparent Qt window can
  leave a hidden overlay painted; disabled without source audio). While audio plays, the phrase being heard
  (`segmentAt` on `playbackPosition`) carries an accent plate and the view
  keeps it in the calm middle band; a wheel, touch or scroll key while
  playing stops following and shows a **Back to the sound** pill. Search
  hits are marked inside the text. Decisions and tasks (`analysisMarks`)
  get the map's diamond/dot in the time gutter and a dotted underline,
  with the kind spoken to screen readers. The glossary-template apply preview with one-level
  Undo (saved text is restored on disk before success; failed writes keep
  the applied text and retry buffer), the `glossary_auto_applied` card
  (per-term counts, same Undo; adopted live Q&A retained),
  and the provenance tiers: `quality=quick` explains in a neutral notice
  strip and offers **Improve** (on Nemotron: **Decode offline** as a tinted
  button while source audio exists; under 620 px of transcript width the
  button moves under the text), `quality=final` is explained at the moment of decision inside
  `ImproveTranscriptDialog` (`improve.finalDraftHint`) with no persistent
  card, and improved is head-row only. Controls disable during
  recording/transcription/save and while analysis or Q&A runs. More actions
  is a disclosure (`aria-expanded`/`aria-controls`) containing a named group
  of ordinary buttons: Tab navigation, Escape/outside dismissal, viewport
  placement via `popup.js`. Opening a picker restores its trigger first, so
  closing the picker returns to More actions.
- `SummaryView.svelte` — empty / loading / ready states. Empty: title +
  description + one icon-free action row (Create, then the
  **Reasoning: on/off** toggle persisting `analysis_reasoning`, lit ink
  while on). The result toolbar's icon actions are frameless. Loading: the live
  `SummaryProgress` scene (described below), with a stable **Cancel** button
  (backend frees the slot at once and emits `analysis_state=idle` + cancellation
  status). Ready: one continuous
  document with inline timestamp links; the focus panel (`Expandable`)
  with sections/emphasis/instructions saved via
  `set_analysis_focus_default`; the footer shows the human-friendly model
  name and, when the pipeline reported it, the real token usage and cost,
  plus a chip naming the Custom API profile that produced the summary
  (`summary.profile`, rendered only when the result recorded
  `profile_name` — old saved analyses and other providers show the model
  line alone). The actions row's primary button reads the `analysisSaved`
  store: enabled **Save** while the shown summary is not on disk, disabled
  **Saved** once it is (the providers' active-button pattern) — the
  backend reports this via explicit `analysis_saved` events (autosave
  outcome, manual save, loaded meeting), never inferred from statuses.
  The ready toolbar is one row: Customize (opens the focus panel),
  reasoning, Refresh and Copy summary as labelled icon buttons, then
  Save/Saved. Item times are short `5:12` chips that reveal the transcript
  line; hovering an item marks its moment on the meeting map.
  **Copy summary** sends the currently displayed RAM result through the
  existing `copy_transcript` clipboard bridge. It includes all nonempty
  visible sections and reports refusal/rejection as an error, with no
  success toast; it locks during a summary run. Its label and feedback
  are localized in all 15 dictionaries (BUG-013).
  Create, Refresh, and Save stay enabled while a parallel question runs
  (the two jobs no longer block each other, policy 2026-09-30).
  The parts meter uses `ProgressBar`; a single request or unknown total is
  indeterminate. Clock, reasoning and prose are outside live regions. After a
  failed refresh the previous result appears with a compact Retry/error notice;
  cancellation restores the previous result without an error.
- `TranscriptionProgress.svelte` — one shared processing scene for post-Stop,
  single-file/current-batch import and a compact variant beside an existing
  draft or quick transcript. The normal scene has a centered status above the
  enlarged mechanism and progress/time/Cancel below, without an outer card or
  duplicate Transcript/Audio tape captions. The compact scene retains a smaller
  height and left-aligned status. Loading a model parks the cassette; recognition
  winds its tape. The actual `diarizing` stage replaces only the cassette with
  one broad, theme-colored waveform, retaining the scene footprint and Cancel
  identity/focus. Batch imports retain the cassette because their backend does
  not emit per-file stage events. Real stage labels and the shared
  `ProgressBar` use bridge progress; unknown work never shows a fabricated ratio.
  Engraving uses all 15 locales. The illustrative SVG/Canvas
  and elapsed clock are outside AT; central feedback remains the only live
  announcer. Cancel uses the existing bridge, blocks repeats while accepted,
  and recovers from refusal; a batch keeps its existing queue Cancel control.
  Worker completion/error/cancellation removes the scene immediately, without
  waiting for an exchange or implying that restored text is a new result.
  The existing draft remains searchable/copyable. The compact scene shares its
  existing text scroller, preserving usable height in small windows; the search
  and action row stays outside it. The scene cannot flex-shrink; Recorder scrolls
  oversized content and keeps batch queue cancellation reachable throughout
  admission/processing. Cassette material roles (`--tape-*`) are one `theme.css`
  recipe derived from existing surfaces/ink in studio and indigo, dark/light.
- `SummaryProgress.svelte` — an original SVG/CSS conversation-to-document scene:
  fragments, signal paths and a central sheet reflect actual send/reason/write/
  merge/finalize phases. The scene and Cancel keep their DOM identity across
  token updates. Phase changes orchestrate a fragment fan-out, a working sheet,
  a three-sheet merge and a local outline pulse; no full-screen flashes.
  Connections follow both paper transforms, including rotation and scaling.
  A bounded drift keeps reasoning alive after
  its entrance. Finished pose animations release their transforms (`backwards`
  fill), allowing the next CSS transition to move the fragments smoothly.
  Writing keeps the source cards visible, with flowing signals and repeated
  line reveals, so a provider without reasoning also gets continuous activity.
  Successful results unfold over 1.8 seconds with a perspective entrance and section
  reveals; controls, captions and the clock stay outside the large movement.
  A recorded clock origin survives remounts; reasoning is selectable and follows
  the newest lines unless the user scrolls back. Accepted characters and part
  counts use existing localized strings; the scene label exists in all 15 locales.
  The shared `ProgressBar` exposes only real multi-part progress; its unknown
  track is subdued and static because the scene already conveys activity.
  No fabricated completion percentage, text or minimum waiting time. Motion
  pauses when the document is hidden and stops under OS reduced motion or
  app Animations off. The result enters once for a successful replacement in
  the same meeting; opening saved results, cancellation and failure do not
  trigger that effect. Its 2-second lifetime is consumed even in a hidden pane,
  preventing a replay on tab return. The scene cannot flex-shrink into clipped
  content; the hosting view scrolls, and summary action rows wrap in small windows.
  All illustrative SVG content is hidden from AT; phase
  announcements still come from the central feedback channel.
- `QuestionsView.svelte` — chat-style grounded Q&A: the user's own recent
  questions as suggestions (`settings.recent_questions`, seeded at
  startup and folded after each ask) — only in the fully clean empty
  state, never inside a conversation; a chip click refills the composer,
  never sends. Fixed composer (blocked only by its own running question or
  a draft transcript — a parallel summary no longer freezes it), retry
  state, per-answer model metadata,
  clickable evidence excerpts (`speakerLabel`; hovering one marks its
  moment on the meeting map), Cancel. Loading uses
  `QuestionProgress` until the first `question_delta`; from then the pending
  card shows the submitted question and the growing answer text with a quiet
  pulsing "writing…" mark (static under reduced motion) and its own Cancel.
  The preview is not a live region (`aria-busy`), so only the finished
  answer is announced. The `question_done` entry replaces the preview at
  once, even a poll before the state leaves `running` (the card hides as
  soon as `questionCompletion` is set); a streamed answer "settles" — only
  its evidence and model line ease in — instead of unfolding again, and a
  not-found or unverified final wording simply replaces the streamed text; a user's new submission reveals its card in the scrollable
  conversation once, while progress updates preserve the reading position and
  focused Cancel. A newly completed supported answer unfolds over 1.8 seconds,
  with sources and model metadata appearing in sequence. Only a real ready
  result for the same meeting qualifies; history restore, cancellation, error
  and not-found remain still. The 2-second completion window expires even
  while hidden/off, preventing a later tab return from replaying it.
  Focusing evidence consumes the reveal immediately so the source remains
  fully visible and stationary for keyboard interaction.
- `QuestionProgress.svelte` — the optical search scene: a magnifying lens passes
  over illustrative transcript strips; signals travel along fixed attached
  curves into a reply bubble, whose lines appear continuously. All geometry
  keeps its DOM identity across progress updates; no RAF/canvas loop or new
  dependency. Existing strings cover all 15 locales. The shared `ProgressBar`
  reports only real multi-part percentages; unknown/single requests use a
  neutral rail. SVG is hidden from AT and announcements stay in `feedback.js`.
  OS reduced motion/app Animations off give static poses without light signals;
  hidden/offscreen scenes pause CSS cycles. Visibility subscriptions and the
  intersection observer are cleaned up on unmount. Cancel stays outside the
  movement, using the shared button recipe and a 32px minimum height.
- `ParticipationView.svelte` — talk-time analytics computed purely in the
  frontend by `lib/talktime.js`, laid out for the side rail (one column,
  capped at 720 px in a wide tab pane). Who spoke when is the meeting map's
  job, so this view answers the rest: the speech headline with one stacked
  share bar and a legend; a comparison table with speakers as columns and
  metrics as rows (share, talk time, words, words/min, phrases, average
  phrase; the leader of each row in its voice color; native row/column
  headers in a keyboard-scrollable region); **By chapter** rows
  (`meeting-map.js`: the analysis chapters, or equal parts **Over the
  meeting** when there are none and the meeting is long enough), each a
  track as long as the part with colored speech and empty silence plus the
  voice that held the floor and its share; and the notable moments as one
  list (longest monologue — same-speaker reliable spans merged across gaps
  ≤2 s —, longest pause between reliable spans, overlapping speech =
  per-speaker sum minus the wall-clock union, hidden per record when
  inapplicable). Every timed row is one jump affordance: with saved source
  audio it calls `requestAudioSeek` on the shared player; without it
  `goToTranscript` reveals the matching transcript line. The chapter being
  heard is outlined once playback has started. Percentages/counts use the
  active locale; timestamps keep their digital format. A native
  speech-interval disclosure lazily renders a chronological text
  equivalent including unreliable spans; Space scrolls both readouts
  without reaching the recording shortcut. A 2.4-second entrance runs on
  the first visible visit to each meeting, not hidden mounting: the share
  bar grows and each part track clips open. Data/numbers are final
  immediately; tab changes, document hiding, OS reduced motion and
  Animations off settle it. Returns/renames/locale changes do not replay
  it; a bounded 32-meeting session set is never persisted.
  Timer/media/visibility listeners are cleaned up. The bars are
  decoration beside the table and legend (`aria-hidden`), without live
  regions. Long low-density fragments (≥60 s under 30 words/min) are
  excluded as unreliable and counted in one translated note; an
  all-unreliable transcript has no invented bars, breakdown or moments.
  Every diarized `speaker_id` takes its own stable palette hue
  (`participationColor` in `talktime.js`, checked before the role so a
  diarized voice never collapses into the shared them-blue); role-only
  buckets keep the transcript colors, with contrast outlines in light
  themes. Speakerless data uses the shared EmptyState. Nothing is written
  to disk, sent over the bridge, or included in analysis prompts/exports
  by construction.
  `tools/check_participation_layout.ps1` checks actual `frontend/dist` geometry
  through an isolated fake bridge in Chromium: three window widths (split
  canvas and tab layout), all four style/theme combinations and long names. It requires PowerShell 7,
  `agent-browser` and a
  loopback Vite dev server (`npm run dev -- --host 127.0.0.1`); run the script
  after `npm run build`, optionally passing `-BaseUrl http://127.0.0.1:PORT`.
  This supplements jsdom tests, which cannot detect collapsed flex geometry;
  it does not replace live WebView2/NVDA acceptance.

**Dialogs**

- `Dialog.svelte` — the shared modal shell (title/subtitle, icon, footer
  slots). The shell owns initial focus, Tab/Shift+Tab, topmost Escape,
  background/lower-dialog `inert`, and focus restoration through
  `focus-trap.js`. Layers mount under `body`, outside scrolling/transformed
  ancestors; only the newest layer is interactive. `initialFocus` accepts a
  modal-local selector or an element getter; otherwise the first available
  control (or the modal itself) receives focus. `returnFocus` optionally
  supplies an element getter; the default is the opener, then the parent's
  last control, then a useful control in main. Disconnected/hidden/disabled
  targets are ignored. `onClose`, `closeDisabled`, `backdropClickable`,
  `bind:modalEl`, `modalTabindex` and `onModalKeydown` remain supported;
  the latter is an optional extra handler, not a second Tab trap.
  `closeDisabled` guards every dismissal path. Backdrops are pointer-only;
  close names fall back to localized Cancel and subtitles describe the dialog.
  An empty footer slot renders no strip. `headless` drops the visible header
  (the accessible title survives as a visually hidden heading) and floats
  the close in the dialog's top-right corner over the body, so the panel's
  own content starts at the top edge (Settings).
- `ConfirmDialog.svelte` + `ConfirmHost.svelte` — the themed replacements
  for `window.confirm` / `window.prompt` (shared `Dialog` shell, optional
  prompt input, danger variant, optional middle answer, shared focus lifecycle). Prompts initially
  focus their named input; other confirmations start on Cancel. Busy states
  retain focus even when every button is disabled. The history view
  drives it through component state; the programmatic `confirmDialog()`
  (via `lib/confirm.js`) renders above every other modal and backs all
  remaining confirms — model-download suggestions, source-audio cleanup,
  Settings' delete-model / clear-all / paid-model / data-training
  consents. Generic `dialog.*` i18n keys supply the labels.
- `SettingsDialog.svelte` — eight tabs: **Speech recognition**, **AI
  helper**, **Recording**, **Interview**, **Appearance**, **API keys**,
  **MCP**, **General** (the model and AI bodies live in their own section
  components, fed the saved-credential readiness). A pending
  `desiredSettingsSection` of `live` / `live-models` / `glossary` opens
  Speech recognition scrolled to `#settings-speech-live` /
  `#models-group-nemotron` / `#settings-speech-glossary`. The nav is a channel-strip patch bay:
  sentence-case sans labels (body size, wrapping to two lines in the
  longest locales) with a lamp LED and one sliding accent plate
  over the rows (`lib/settings-nav.js`). Tracked controls compose the
  shared `.seg-control` / `.choice-chip` primitives; section switches
  replay `.mount-fade`; the dialog is headless — no "Settings" header bar,
  the nav's channel strips start at the top edge, and the close ✕ floats
  in the dialog's top-right corner. The content pane opens with a sticky,
  opaque 56px section head naming the open section (the nav label), so the
  first line keeps real air below the button and scrolled rows pass under
  the head rather than under the ✕ (BUG-042); `scroll-padding-top` keeps
  anchor jumps below it. Every section switch resets the pane to its top.
  On/off settings are switches (`role="switch"`, no Yes/No caption); each
  carries `aria-label` with its setting name and `aria-describedby` to the
  description beside it (BUG-041; same recipe as the Ghost and Meet rows).
  **Speech recognition** slots its non-model settings into
  `SettingsModelsSection` below the tables: live text (per-model notes,
  the chunk cadence with a warning below 30 s, the post-Stop policy —
  nothing highlighted for the `auto` sentinel on `nemotron`/`native`),
  and the glossary (shared counter + `glossary.manage` → `GlossaryHubDialog`,
  and an `.inline-toggle` row titling the `glossary.autoApply` switch).
  Live on/off and method live in the Sidebar, not here. **Appearance**: the style picker (`theme_style`), dark/light,
  the interface-language chip grid, the "Animations" toggle
  (`set_animations` → the global `motion-off` kill-list; spinners keep
  spinning), and the update card. **API keys**: per-key cards, each with
  its own action — **Save and verify** while its field holds text (also on
  Enter; only that key goes to `save_credentials` via
  `readiness.credentialArgs`, and only that card's status line changes),
  **Verify only** for a stored key with an empty field, nothing for a card
  with neither (the stored key is only revealed on eye-click).
  **Recording**: Files (`MeetingsFolderCard`, `SourceRecordingsCard`, format, deleting source
  audio, auto-save of transcripts and summaries), Speakers (the "me"
  display-name input) and the global start/stop Hotkeys. **Meet auto-record**:
  `SettingsMeetSection`. **Interview**: `GhostSettings` (Ghost
  defaults, opacity, Quick/Full answer routes, Ghost hotkeys). **General**:
  Notifications (the completion-sound master switch; one row
  per event with its switch, a ▶ audition button, and three variant chips
  — picking a variant selects and auditions it; plus the volume slider —
  the dependent controls are disabled while the master is off, the slider
  previews while dragged and persists on release, and ▶ always plays so a
  signal can be heard before the feature is enabled), Updates, and
  Support groups (allowlisted contact copies). A `desiredSettingsSection`
  set while the dialog is already open switches to that section; landing on
  MCP reads the client list.
- `SettingsModelsSection.svelte` (+ `ComputeCard.svelte`,
  `ModelGroup.svelte`, `ModelRow.svelte`) — the model half of Speech
  recognition: a one-line lead, the compute card (detected adapter +
  VRAM, what Call/Room/Online the resolved device enables, the
  Auto/NVIDIA/CPU preference, the Live Runtime install action), the
  conditional attention card (reasons scroll to the fixing group or open
  the fixing tab), a column strip (model · size · speed · accuracy), and
  four always-rendered framed tables (never gated by the live toggle)
  named by the job they do: **Live text** (Nemotron quants), **Most
  accurate** (Whisper sizes), **Fast and light** (Parakeet/GigaAM, compact
  names from `nativeShortName`), **Who is speaking** (pyannote).
  `ModelGroup` is the frame (job name, muted engine hint, a "while
  recording"/"after Stop" tag, readiness lamp and reason); `ModelRow` is
  one model or quant per row sharing the `--model-cols` grid: a state dot
  (dashed = not downloaded, solid = on disk, amber = the one active
  model), name with quant and single-language tags, size, speed/accuracy
  meters, and one action (Active pill, Use, Download, or Cancel while
  downloading) plus the row-edge trash; progress, retry and the pyannote
  access gate ride a full-width sub-line. Rows select through the shared
  `selectTranscriptionModel`, so the tab is a full selection surface
  while the Sidebar stays the quick path. The dialog's live/glossary/name
  blocks render through the default slot (never gated by the hardware
  snapshot), followed by the storage line (disk use, runtime version,
  Delete all).
- `SettingsMeetSection.svelte` — Settings → Meet auto-record: the switch
  with the privacy line (only it while off), a "not available on this
  computer" notice when the microphone store cannot be read, the "Announce
  the start" switch (Windows notification + short sound while the window is
  hidden or unfocused), three `.seg-control` rows (new meetings: record and
  ask / record without asking; stop: when I leave / manually; model:
  Nemotron / as in the sidebar) and the remembered meetings (title, link
  code, last seen and Forget in the card head; choice, mode with the shared
  `mode.*` labels, Interview preparation, summary flag). Loads
  `get_meet_auto_state` on mount.
- `MeetAutoStrip.svelte` — the floating plaque for the first 30 s of an
  auto-started recording, mounted by `App.svelte` in a zero-height host at
  the bottom of the content area: centered over every view (Recorder,
  History, workspace), 76 px above the bottom so the live ask bar stays
  clear, never moving the layout. A red lamp, "New meeting: …" with
  "Always record / Only now / Never" or "Recording …" with "Don't record",
  "N s left" counted locally every 250 ms, and an accent bar draining with
  `stripCountdown` (no transition under reduced motion / `motion-off`).
- `MeetAutoCard.svelte` — on the idle Recorder only: a lamp plus "Meet
  auto-record is on" (green) or "… paused" (amber); nothing while off or
  recording. The content-sized row is centered below the channel legend;
  the lamp never shrinks, and long localized labels can wrap within the
  available column width.
- `SettingsAiSection.svelte` — a one-line lead (what the AI helper does,
  switchable from the sidebar even while recording), then the provider
  accordions; every collapsed row shows the chosen model and a status
  (Active, Ready, No key, Not set up, Coming soon): Open Router (the
  searchable catalogue with free/paid filter, sorting, per-million
  prices, random/manual choice, compatibility notices, explicit
  provider-data consent), Groq (reuses the transcription key, curated
  catalog, strict-TPM warning), Cerebras (own key card, curated catalog,
  reasoning-effort dropdown, gpt-oss cannot-disable-reasoning hint), and
  Custom API (a chip row of named profiles + Add; name, base URL, optional
  key, and model for the selected profile; "Load models" fills a catalogue
  from the live server but the model ID can also be typed by hand; profile
  deletion goes through `confirmDialog`, never `window.confirm`; a saved
  model stays visible during an outage).
  OpenAI / DeepSeek API / Ollama are "coming soon" notes. Provider
  metadata comes from `lib/analysis-providers.js`. The header pill of the
  active provider names the serving Custom API profile
  (`settings.activeProfile`, falling back to the plain
  `settings.activeProvider` label for the other providers, for a profile
  without a name, and while the panel is collapsed; the full name stays in
  the pill's `title` when it is ellipsized). All four panels share one
  activation button — "Save and use" while inactive (it saves everything
  belonging to the provider, then switches), "Provider active" and disabled
  while active with nothing unsaved — and one success toast
  (`settings.providerSelected`, `{{provider}}` = the panel's product name).
  A model pick persists the moment it is chosen (`set_groq_analysis_model`,
  `set_cerebras_analysis_model`, `set_cerebras_reasoning_effort`,
  `set_openrouter_model`), which is what keeps the button purely about
  activation; the Custom panel's button stays enabled while its form differs
  from the stored profile — a Custom configuration must always be saveable (a
  rotated key, a corrected URL) — and also while the active profile is still
  incomplete: the profile is what serves requests, so a draft without a base
  URL or model must not read as "Provider active".
- `UpdateDialog.svelte` — plain-text release notes (never rendered as
  HTML), version/date/size metadata, SHA-256 and unsigned-SmartScreen
  notices, resumable download progress/cancel, explicit
  install-and-restart. `ProgressBar` exposes real download percentages only
  when the total is known; unknown totals are indeterminate. Phase/error
  announcements are shared with toasts, with inline error text kept for recovery.
- `ExitConfirmDialog.svelte` — Keep working / Exit now / Wait and save,
  with initial focus on Keep working, focus trap, Escape, and focus
  restore.
- `LocalSetupDialog.svelte` — the icon-free component-and-size consent a
  sidebar engine or mode switch opens (text-only rows, one size line):
  missing components, combined sizes, local-privacy and Groq-upload
  disclosures, HF-token notes, stage progress, cancellation, localized
  errors. It never opens at startup and always closes; dismissing it
  preserves the working selection; a failed
  settings persist restores the previous engine/mode and reports the
  error instead of claiming success.
  Stage changes use the shared announcer; byte ticks do not. Named download
  progress is indeterminate until the backend reports a total.
- `RecordReadiness.svelte` — the one row under the record disc while
  Start could not transcribe: what is missing, the components with their
  download and disk sizes (AC-TRN-001), one primary "Download · size"
  button (the press is the consent), and links to the Groq key field (with
  the upload disclosure) and to Settings → models; a running download names
  what is coming and offers Cancel (its share is on the disc, not repeated
  here), a failed one shows its error and the same button;
  Groq without a key shows the key field; Room on a processor-only runtime
  offers "Switch to Call". `attention` bumps pulse the row and focus its
  button; `justReady` shows the six-second "Ready" line.
- `ProviderKeyPrompt.svelte` — "this needs a key" where the key is
  needed: the empty Summary and Questions views show it instead of a button
  that would only fail. A key field saves through `save_credentials` (the
  provider's own argument); a custom server gets a link to AI settings.
- `ImproveTranscriptDialog.svelte` — keeps Quick visible while the user
  chooses no glossary / meeting glossary / template, optional supported
  diarization, and the **Improve with** picker (cards: every downloaded
  Whisper size, Nemotron quant, and native offline model, plus Groq with
  a key — `improveOptions`; the default follows the effective
  engine/model via `defaultImproveChoice`). A Nemotron choice disables
  and annotates glossary and diarization (the replay cannot apply terms
  or split one mixed track); a native choice disables the glossary only.
  The choice passes as the one-off `engine`/`model` overrides and never
  mutates settings; a failed or cancelled pass cannot erase Quick or the
  source audio.
- `GlossaryHubDialog.svelte` — the one glossary hub: `mode="hub"`
  (Settings) is the master-detail manager (pinned global list +
  searchable templates with create/rename/delete, the selected list
  edited by `GlossaryEditor` under its `GlossaryCounter`); `mode=
  "meeting"` (Recorder) edits the ephemeral per-meeting list with a
  BookOpen header, the overlay rule as its subtitle, `GlossaryBudget`
  gauges only once the combined list has terms, and a ghost Done footer
  that closes the dialog. Mutations
  use the existing bridge methods; destructive actions use the global
  confirm host; editing locks while recording or any worker runs. AI
  drafting: `generate_glossary_draft(description, target, existing)` —
  `target` is the 10–250 slider, **Generate more…** passes the existing
  terms and appends with dedupe (disabled once the list overflows the
  prompt budget). The result is a local **unsaved** draft pane (the same
  editor; the template name prefills from the description; Save lives in
  the pane header) — a draft becomes a template only through that
  explicit Save; regeneration and closing with unsaved edits require a
  confirm (`draftIsDirty`). The **Via external AI** button opens the
  external-draft dialog.
- `GlossaryExternalDraftDialog.svelte` — the fully offline external-AI
  flow: `get_glossary_draft_prompt` builds the paste-ready prompt, a
  copy button and paste field, `import_glossary_draft` parses locally
  (fences/prose tolerated); a failed parse keeps the dialog open and
  shows the raw `detail` with its own copy button, so the error can be
  pasted back into the external AI with the answer. Import emits
  `imported`; the hub creates or appends-and-dedupes a draft.
- `GlossaryEditor.svelte` — the one structured editor shared by the
  global list, templates, and the per-meeting list: the search appears only
  with terms (with a clear control) and explains a query with no matches;
  one row per term, variants expanded on demand (Enter/blur commits; commas
  split several variants; × removes; clearing a term removes the row), a
  drag-to-reorder grip (position = prompt priority), and the
  exclude-from-prompt eye that shows state. The per-meeting dialog passes
  `intro` to lead an empty list with the intro card and example line; the
  add composer uses a primary button. Rows beyond the prompt cut
  line (`entryOutOfBudget`, fed by the parent's `includedTerms`) render
  dimmed with a disabled toggle. Controlled through a `values` prop in
  the mixed string/`{term, variants, prompt?}` wire shape; emits `change`
  with the full normalized list; a `disabled` prop locks it during
  recording/transcription/analysis/Q&A.
- `GlossaryCounter.svelte` — the read-only budget readout rendered by
  every glossary surface: `Terms N/250 · Prompt M/1024 · Reach the model:
  X/Y`, switching to the warning tone + truncation sentence once the
  1024-character budget drops terms, plus `Excluded: K`. A `compact` prop
  (the Capture glossary row's one-liner) moves the fraction and
  the sentence into the `title` tooltip — the fraction measures the
  already-truncated prompt, so inline it always reads as "fits". Consumes
  `glossaryBudget`; never mutates the list.
- `GlossaryBudget.svelte` — the per-meeting dialog's two-gauge budget from
  `glossaryBudget`: terms (plus the reach-the-model count when lower than
  the flat list) and the prompt character budget (warning tone and the
  excluded count when truncated). The compact/global readout remains in
  `GlossaryCounter`.
- `TemplatePickerDialog.svelte` — the shared searchable picker for prompt
  seeding, transcript apply, and source-audio re-transcription. With no
  templates it offers **Manage glossary…**, which closes the picker and
  opens Settings at the glossary (`openSettingsAt('glossary')`).
- `LogsDialog.svelte` — the in-session log viewer (APP-011): polls
  `get_session_log` by the monotonic `seq` cursor every 600 ms while open,
  renders the pre-formatted lines with WARNING/ERROR tones, follows the tail
  until the user scrolls up, and offers Copy (clipboard via the bridge) and
  Save (native dialog, default `methem-recorder-logs-<timestamp>.txt`) plus
  an honest trimmed-entries note; closing (header × or Escape) stops the
  polling. With no entries the pane shows one centered line and Copy/Save
  are disabled.
- `MessagesDialog.svelte` / `Toasts.svelte` — the durable message log
  (newest-first, per-kind coloring, empty state, Clear — clearing the
  whole durable log goes through the themed confirm first
  (`messages.clearConfirm`), click-through to
  the entry's `{view, meetingTab}`; navigation obeys the capture/transcription
  lock; reachable from every view including History) and the four-second
  transient toast layer. Toasts have localized severity text plus icons, wrap
  long content within the viewport, pause their timer on hover/focus, and dismiss
  by ID without clearing the log. Dismissal preserves keyboard focus. Two empty
  announcement regions mount before events; only the changed message is spoken.
  The feedback host follows the active modal's DOM/AT subtree, while a native
  manual popover keeps visible toasts above clipping and modal layers (fixed
  positioning fallback on older runtimes). The log remains session-only.
- `ProgressBar.svelte` — shared named `progressbar`, 0–100 range and a clamped
  value only for known totals; unknown progress omits `aria-valuenow`. Uses the
  `theme.css` progress recipe with OS/app reduced-motion support.
- `EmptyState.svelte`, `Expandable.svelte`, `Dropdown.svelte` — shared
  primitives: the tinted-icon empty state; the reduced-motion-safe
  `grid-rows` collapsible (its clip hides overflow only while
  animating — once the expand settles it releases to `overflow: visible`,
  and collapse re-arms the clip; its grid column is
  `minmax(0, 1fr)`, so a wide min-content child — the long unbreakable path
  in the manual-setup JSON `<pre>` — cannot inflate the track past the
  container and push panels/buttons out of the dialog); and the themed listbox
  that replaces every
  native `<select>` (options carry `icon` (download / spinner), `badge`,
  `percent`, `hint`; a hint renders a right-aligned «!» with a hover title
  plus a clipped text twin wired through `aria-describedby`, so keyboard and
  screen-reader users get it too; grouped options, the chosen row accented by
  color + weight (no check glyph), rotating chevron, a `title` tooltip on
  the trigger). Each Dropdown has stable generated IDs when no `id` is
  provided. The named listbox owns focus and `aria-activedescendant`;
  arrows/Home/End/typeahead skip headers and disabled options. Native
  Enter/Space opens once, Enter/Space selects, Tab closes and advances,
  Escape closes only the list and restores the trigger. Outside pointer or
  focus dismissal preserves the next control's focus. `popup.js` keeps the
  list visible at window edges and inside scrolling dialogs; option text
  wraps and scrolling stays within the list. `logo.ico` in
  `src/assets/` remains the multi-resolution Windows window/shortcut/tray
  icon; the in-app brand mark component is gone (removed from the UI).
  Its editable sources sit beside it: `logo.svg` (the cassette mark: cream
  shell, amber ME and blue THEM reels, red REC dot; the 48–256 px frames)
  and `logo-small.svg` (a 32-unit pixel-aligned master without the dot and
  tape guide; the 16–32 px frames). Edit the SVGs, rasterize each frame at
  its own size, and pack all seven sizes into the ICO; never resample the
  256 px frame down.

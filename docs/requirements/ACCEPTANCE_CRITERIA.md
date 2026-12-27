# Acceptance criteria

These criteria define the minimum observable behavior for the critical product
requirements. They use a Given / When / Then format so they can be converted to
manual or automated tests without changing their meaning.

## Recording and transcription

### AC-REC-001 — Call recording

**Covers:** REC-001, TRN-001, TRN-002.

- **Given** a valid microphone and loopback device are available
- **When** the user selects Call and presses Start
- **Then** capture starts, the timer advances from the backend session time, and
  the UI identifies the two channels as `me` and `them`.
- **And** selecting Local uses the installed local engine.
- **And** selecting Groq makes the cloud upload requirement visible before use.

### AC-REC-002 — Stop is immediate and finalizes safely

**Covers:** REC-004.

- **Given** a Call or Room recording is active
- **When** the user presses Stop
- **Then** the UI immediately enters the saving state, freezes the timer, and
  prevents duplicate Stop actions.
- **And** capture closes before the final source-audio write and final
  transcription pass.
- **And** successful completion produces a final transcript from the saved
  source audio.

### AC-REC-003 — Final-pass failure is recoverable

**Covers:** REC-005.

- **Given** a live Call draft exists and the final pass fails
- **When** the error is shown
- **Then** the draft remains searchable and copyable, saving and analysis remain
  blocked, and the source tracks remain available for retry.
- **And** retrying does not clear the visible draft before a replacement result
  succeeds.

### AC-REC-004 — Room/import detected speaker names

**Covers:** REC-002.

- **Given** diarization finds three or more voices in a Room/import transcript
- **And** before transcription the user leaves the maximum on Auto or chooses
  a value from 2 through 10
- **When** final transcription completes
- **Then** every raw voice has a distinct stable identity shown by default as
  `Speaker 1`, `Speaker 2`, `Speaker 3`, and so on.
- **And** the selected maximum is passed to both Room and imported-audio
  diarization and retained for retry of the same source.
- **And** one naming editor exposes one independent custom-name field per
  detected identity; no separate role-remapping control is shown.
- **And** when diarization is absent or finds no distinct voices, the editor
  exposes one speaker and says that its name applies to the whole transcript.
- **And** the chosen display names are persisted for an already-saved transcript
  and survive history reload and later saves.
- **And** if speaker separation fails, the usable plain transcript remains
  available with a persistent warning instead of a false successful split.

### AC-REC-005 — Quick transcript and controlled improvement

**Covers:** TRN-003, TRN-007.

- **Given** a Call/Online recording uses Periodic chunks or Streaming
- **When** Stop finalizes live text
- **Then** channel-derived `Me`/`Them` text becomes a complete Quick transcript;
  Ask/Keep does not start a hidden second pass and auto-improve does.
- **And** Quick remains searchable, copyable, saveable, exportable, analyzable,
  and available for Q&A while retained source audio enables Improve.
- **When** the user improves with the chosen glossary/diarization policy
- **Then** Quick remains visible until the replacement succeeds; cancellation,
  native failure, or full-pass failure preserves source audio and usable text.
- **And** a failed or timed-out live worker starts the normal full-source pass
  rather than labeling its partial output as complete Quick.
- **And** while Improve runs, the summary and answers stay readable; Create
  summary and Ask still work, with a warning line on both tabs that results
  made now are about the previous text and a "Previous text" mark on them.
- **When** the improved text (or a Transcribe again result) replaces the old
  one
- **Then** the summary, the answers and their saved files are reset, a summary
  or question still running on the old text is cancelled and never saved, and
  a notice says to run them again; cancel or failure keeps everything,
  including results made during the pass.

### AC-REC-006 — Start while the previous meeting is finalizing

**Covers:** REC-006.

- **Given** a Call or Online recording was stopped and its final pass runs
- **When** the user presses **New recording** beside Cancel on the
  transcription screen, Space on the recorder, the global start hotkey,
  Ghost Start, or Meet auto-record starts a call
- **Then** the new recording starts at once, with no question; the previous
  meeting stays in history with its quick text (or as an audio-only draft)
  marked "Finishes after recording", and Background activity lists its pass
  with Cancel.
- **And** after the new recording's Stop its own pass runs first; then the
  queued passes run one by one, each writing only its own meeting, and an
  open meeting shows its finished text.
- **And** a Start during a queued pass puts it back at the head of the queue
  without a question; Cancel drops it and leaves the quick text and the
  normal Improve; a failed pass keeps the quick text and says so; after a
  restart nothing runs on its own.
- **And** a pass on the Live Runtime that does not stop within a few seconds is
  cut off by restarting the runtime; a Local pass that does not stop refuses
  the Start with "still stopping, try again", so two passes never share the
  engine.
- **And** Improve, Transcribe again, an import and a batch are never deferred
  this way.

### AC-REC-007 — Open another meeting while the previous one is finalizing

**Covers:** REC-007.

- **Given** a Call or Online recording was stopped and its final pass runs
- **When** the user opens another meeting from History
- **Then** that meeting opens at once; a notice says the previous meeting's
  transcription continues in the background; Background activity lists it
  ("Continues in the background", then "Finishing") with Cancel, and History
  marks the previous meeting "Finishing".
- **And** the pass runs again right away, writes only the previous meeting,
  and leaves the opened meeting on screen; opening the previous meeting
  meanwhile shows its quick text, and its finished text when the pass ends.
- **And** opening the meeting that is being transcribed shows its workspace
  without restarting anything.
- **And** a meeting that cannot be read leaves the pass running; a pass that
  finished a moment before the click is not run again.
- **And** during a recording, an audio save, Improve, Transcribe again or an
  import, the rows stay disabled and History names the reason under its
  heading.

### AC-REC-008 — The headset on the record disc

**Covers:** REC-008.

- **Given** the recorder is on screen and both devices are left to Windows
- **When** headphones or a headset become the Windows output or microphone
- **Then** the disc wears them within a second, in outline until the level
  meter or the recording has moved to them, then lit; ME and THEM name the
  kind of device they listen to and one short line says it.
- **And** the microphone arm shows only for a microphone that belongs to the
  headset; a built-in, external or undetermined one is never claimed as one.
- **And** during a recording each move leaves one mark at its second; the mark
  and the headphones need no replay after the window was hidden.
- **And** a headset pulled out and plugged in again is recorded again within
  three seconds, however often that happens; until then nothing claims it is.
- **And** a microphone chosen by name is kept: the arm stays dark and the line
  offers to leave the choice to Windows before Start.
- **Given** the headset was plugged in while the window was open
- **When** the user presses Start at once
- **Then** the system sound is recorded from it from the beginning.

### AC-CAP-001 — Capture health warning

**Covers:** CAP-001.

- **Given** one Call channel stops producing callbacks or remains below the
  silence threshold
- **When** the health monitor detects the condition
- **Then** a persistent localized warning identifies the affected channel.
- **And** if the final captured timeline is more than 60 seconds shorter than
  the meeting, the warning reports the approximate amount missing without
  claiming where the interruption occurred.
- **And** the app does not silently discard the recording or claim that the
  channel was healthy.

- **Given** a previous meeting is open, the idle Recorder exposes a separate
  optional title/interlocutor draft for the next Call.
- **When** Start is accepted, including an immediate global hotkey, the newest
  entered values belong to that recording and the previous meeting is unchanged.
- **And** failed Start or history navigation preserves the next draft; late
  save/reply events cannot replace it. Stop/Retry freezes the stopped metadata.


## Models, runtime, and source audio

### AC-TRN-001 — Explicit local setup

**Covers:** TRN-004.

- **Given** Local or Room requires a missing runtime, Whisper model, or pyannote
  bundle
- **When** the recorder is on screen, or the user selects the configuration or
  presses Start
- **Then** the app shows the missing components, download size, and installed
  size before downloading (on a fresh install: the readiness row under the
  record disc, with no modal dialog at startup).
- **And** only the button that names the download size starts it; Cancel,
  closing the dialog or ignoring the row never starts a download.
- **And** the row's Groq choice explains the required cloud key and that
  recorded audio is uploaded to Groq; with Groq selected and no key saved,
  Start refuses before capture instead of failing after Stop.

### AC-TRN-002 — Download integrity and retry

**Covers:** NFR-001, NFR-002.

- **Given** a runtime or model download is interrupted
- **When** the user retries
- **Then** verified completed parts can be reused, incomplete parts remain
  retryable, and an invalid terminal result is not exposed as an installed
  component.

### AC-TRN-003 — Recording formats

**Covers:** TRN-005.

- **Given** the user selects Opus, FLAC, or WAV
- **When** a new recording is saved
- **Then** the selected format is used for the source track.
- **And** an existing meeting in another supported format remains loadable.

### AC-TRN-004 — CPU Room guard

**Covers:** APP-003.

- **Given** the active Local Runtime device is CPU
- **When** Room mode is selected or the device changes to CPU
- **Then** the app prevents an unsupported Room configuration and keeps the
  user in or returns the user to Call mode with a localized explanation.

### AC-TRN-005 — Explicit native streaming setup

**Covers:** TRN-008, NFR-008.

- **Given** Streaming is selected without the compatible Live Runtime or active
  verified GGUF model
- **When** the user presses Start or opens Models
- **Then** the missing independent components, quantization, and sizes are shown
  and no download or cloud fallback starts without an explicit action.
- **And** interrupted/invalid downloads never appear installed or selectable.
- **And** a native crash cannot terminate capture; source audio remains playable.
- **And** publishing the assets remains blocked while any mandatory streaming
  audit gate is `not_run` or failed.

### AC-TRN-006 — Honest final channel transcription

**Covers:** TRN-009.

- **Given** a final Call/Online source channel contains digital silence or only
  very low room tone
- **When** the full-source transcription or Improve pass runs
- **Then** that channel does not enter ASR/diarization and contributes no
  hallucinated speaker lines.
- **And** speech at the capture-health boundary, a sub-second file, or a short
  reply in the final partial analysis window still reaches ASR.
- **And** Auto Improve pins Russian only from concrete draft metadata or
  Russian-specific script evidence; other Cyrillic and mixed drafts stay Auto.

## Output and history

### AC-OUT-001 — Atomic transcript save

**Covers:** OUT-001, NFR-001.

- **Given** a completed transcript is visible
- **When** the user presses Save transcript
- **Then** both `.txt` and `.json` files are confirmed before the UI reports
  success.
- **And** if either write fails, source audio is not deleted and the UI reports
  failure.

### AC-OUT-002 — History survives malformed entries

**Covers:** OUT-002.

- **Given** the output directory contains valid and malformed JSON files
- **When** the user opens Meeting history
- **Then** valid meetings appear newest first and malformed files are skipped
  without breaking the list.
- **And** opening or copying a meeting uses the validated saved file.
- **And** while a recording, a final pass, a batch or a summary runs, renaming,
  deleting and exporting a meeting stay available unless that work writes this
  very meeting (its audio is still being saved, or a pass, summary, question or
  batch job writes its files); then the action waits and says why.

### AC-OUT-003 — Safe cleanup

**Covers:** OUT-003.

- **Given** source recordings exist and no protected operation is active
- **When** the user confirms cleanup
- **Then** only supported direct source-audio files are deleted.
- **And** transcript, analysis, settings, and model files are not deleted.
- **And** cleanup is rejected while recording, transcription, analysis, or Q&A
  is active.

### AC-OUT-004 — Current summary is included in Markdown export

**Covers:** OUT-004.

- **Given** the current meeting has a completed summary that has not been saved
  as separate analysis files
- **When** the user exports the meeting to Markdown
- **Then** the `.export.md` contains the current summary and transcript.
- **And** exporting a different history item continues to use that meeting's
  saved analysis without borrowing the current workspace analysis.

### AC-OUT-008 — Share from the meeting page

**Covers:** OUT-008.

- **Given** a saved meeting with a recording and a summary is open
- **When** the user presses Share, keeps both ticked and copies them
- **Then** one paste into a program that accepts several files brings both, under
  names with the date and the title, and the recording holds both voices.
- **And** the window shows the progress, then the copied files and what to press
  next; Cancel, a newer job or closing the app never leaves a half-written file.
- **And** a summary that is on screen but not saved yet is included.
- **And** the link is copied by its own button, never together with the files.

### AC-OUT-009 — A readable folder per meeting

**Covers:** OUT-009.

- **Given** the automatic folders are on
- **When** a meeting is saved, renamed, summarized or given a link
- **Then** its folder follows within seconds while the app is idle, and never while
  a recording, a transcription or a batch runs.
- **And** a file changed by the user keeps its content and name; a file or folder
  deleted by the user does not come back until it is asked for; a renamed folder
  keeps its name.
- **And** deleting the meeting deletes only what the app wrote there.
- **And** meetings from before the feature get folders only on request, and with
  "delete source audio" on no copy of the voices is made by itself.

### AC-OUT-005 — History calendar

**Covers:** OUT-005.

- **Given** saved meetings exist on several different days
- **When** the user opens Meeting history
- **Then** a per-day calendar shows each day's heat intensity according to how
  many meetings were saved that day.
- **And** selecting a calendar day filters the meeting list to that day; the
  text search still applies within the selected day.
- **And** selecting the already-chosen day again (or navigating away) restores
  the full list.

## Analysis, settings, and application lifecycle

### AC-TRN-007 — File import and batch transcription

**Covers:** TRN-010, TRN-011.

- **Given** the user picks one audio file (or several) from disk
- **When** transcription starts
- **Then** each file runs through the Room pipeline as its own job, shows
  per-file progress, and never disturbs the current workspace or a running
  recording.
- **And** the optional `me`/`them` split appears only when the pyannote model
  and a non-CPU runtime are available; otherwise the file transcribes as
  plain text without pretending to split speakers.
- **And** a batch failure marks only the failing file; `cancel_batch` stops
  after the current file.

### AC-TRN-008 — One sidebar engine selection

**Covers:** TRN-012, TRN-008.

- **Given** the sidebar shows a Type segment (Local/Cloud) and one grouped
  Model dropdown
- **When** the user picks any engine/model pair
- **Then** the choice applies as a single atomic engine/model switch, shows a
  download affordance for missing models, and never starts a download without
  explicit confirmation.
- **And** each engine's live behavior matches its promise (Local WhisperX/
  Groq chunked or off, Nemotron always streaming, native Parakeet/GigaAM
  final-only).

### AC-OUT-006 — Glossary templates lifecycle

**Covers:** OUT-007, TRN-006.

- **Given** glossary templates exist (bundled starters and user templates)
- **When** the user seeds a recording/import, applies a template to a saved
  transcript, or re-transcribes retained source audio
- **Then** the rewrite shows a preview with one-level undo, and a failed
  apply leaves the previous text unchanged.

### AC-APP-003 — Global hotkeys and MCP surface

**Covers:** APP-004, APP-005.

- **Given** the user has configured global recording hotkeys
- **When** a hotkey is pressed while another application has focus
- **Then** recording starts/stops (subject to the normal admission guards)
  and the tray status reflects the change.
- **Given** the MCP server is registered in an assistant client
- **When** the assistant calls list/search/get tools
- **Then** it reads saved meetings read-only from `output/`, including while
  the GUI is closed, and no tool can write or delete anything.

### AC-ANA-001 — Analysis and grounded Q&A

**Covers:** ANA-001, ANA-002, ANA-006.

- **Given** a completed transcript exists
- **When** the user starts a summary or asks a question
- **Then** the request uses the selected provider and the UI shows progress,
  success, or a localized error.
- **And** Q&A evidence contains timestamps from the transcript.
- **And** an unsupported answer is reported as not found rather than invented.
- **And** a Q&A answer (Questions tab and live drawer) appears while the model
  writes it, marked as still being written; its evidence appears when it is
  done, and a final not-found or unverified answer replaces the streamed
  text. Screen readers hear the finished answer once, not every update.
- **And** in-flight summary and Q&A generation can be cancelled from its tab or
  from the background-job chip on any screen (another meeting, during a
  recording, History); Cancel closes the provider connection so the worker
  stops within about a second even while a read waits for headers, a slow
  body or one endless line, and never erases a previously saved analysis.

### AC-ANA-002 — Privacy and estimation

**Covers:** ANA-003, ANA-004, NFR-007.

- **Given** the user has not explicitly enabled cloud analysis data collection
- **When** the user opens the analysis action
- **Then** the estimate is shown without sending transcript content.
- **And** the app does not silently switch to another model or provider after a
  privacy, authentication, or permanent client error.

### AC-ANA-003 — Customizable summary focus

**Covers:** ANA-005.

- **Given** a completed transcript exists
- **When** the user customizes the summary focus (which sections to include, an
  emphasis level, optional free-form instructions) and starts a summary
- **Then** the generated result follows the chosen focus: unselected sections
  are absent from the result, and the free-form instructions reach the
  provider prompt.
- **And** saving the choice as the default persists it and the next summary
  opens with that default pre-applied.
- **And** a summary started without any customization keeps all sections, as
  before.

### AC-ANA-004 — Summary names an unnamed meeting

**Covers:** ANA-009.

- **Given** a completed transcript exists and the meeting has no user-set title
- **When** the user generates or refreshes the summary
- **Then** the summary result carries a short title in the summary language.
- **And** that title becomes the meeting title automatically and is visible in
  the workspace header and history.
- **And** an unsaved meeting keeps the title with its pending context until the
  transcript is saved; a saved meeting stores it in its metadata immediately.
- **And** a manual title that is already typed or saved is never overwritten.
- **And** a summary that finishes after the user left the meeting names that
  original saved meeting only if it is still unnamed.
- **And** a provider result without a title changes nothing.

### AC-ANA-005 — Title without a summary

**Covers:** ANA-010.

- **Given** a completed transcript with no summary and a configured analysis
  provider
- **When** the user presses “Title only” on the Summary tab
- **Then** one request names the meeting, the title appears in the header and
  history, and no summary is created.
- **And** a long transcript is sent as a bounded sample from its beginning,
  middle and end.
- **And** a meeting that already has a title asks before anything is sent.
- **And** a title typed while the request runs is kept, and a saved meeting the
  user left in the meantime still gets the new title.
- **And** a draft transcript, a running summary or a missing provider key
  refuses the request.

### AC-INT-001 — Interview preparation and one-click question

**Covers:** INT-001, INT-002, SET-001, NFR-007.

- **Given** a Call-compatible setup with an interview profile (optional CV text, vacancy, personal rules with the experience rule, answer language `auto` or supported code, English level)
- **When** the user saves preparation, enables interview, and starts recording
- **Then** old settings without interview keys keep working, enabling interview starts no cloud request, model download, or provider switch, and the profile is frozen for the session at Start.
- **And** each press sends a focus block after the conversation: the latest related committed interviewer speech (split only by a pause over 15 s or a real candidate reply of at least 3 words or 2 s wholly between interviewer turns; overlapping speech and backchannels never split it; `?` not required) and the gray tail separately, marked as continuing it or as a likely new question. A fragment such as `scratch` is never the whole target and is never glued blindly; the model returns the question it answered as `resolved_question`, and nonblank manual clarification takes priority. The tail is marked as possibly incomplete and enters only the frozen request/retry snapshot; the saved committed-segment archive remains unchanged until normal ASR commit. The optional clarification starts blank and closed, is never auto-filled from speech, persists across speech/closing/remount, and resets via the Use-conversation action (shown only with a manual edit) back to null; empty/whitespace manual input falls back to conversation mode. The 4 000-char bound applies to the explicit manual text only: over-limit manual input blocks Get and its error stays visible even when the details block is closed; a long automatic turn never blocks, and empty is refused only with neither committed `them` speech, gray `them` tail, nor manual text.
- **And** one press freezes the question, profile, request mode, and full-conversation snapshot; a missing AI key blocks only generation, never local recording.

- **And** preparation shows one list of answer formats that keep Quick, Full and their common rules together, with the exact text in effect always on screen, a status for what is in use and one choice of how Full works. Editing one word changes only that word. Saving an edited built-in format asks for a name and creates the user's own format; an edited own format updates in place; copy, rename and delete apply with Save and Discard undoes them; choosing another format asks first when edits would be lost. Changes apply after Save and the next Start. Editing or saving sends no provider request.
- **And** the preparation dialog lists named preparation profiles (the preparation saved before profiles existed is the one profile «Main preparation»); New creates a blank profile, Copy a copy of the saved one, Rename keeps the draft, Delete asks first and is unavailable for the last profile and never touches knowledge files. Switching or creating with unsaved edits asks Save / Don't save / Cancel, and Save writes the edits into the profile being left. Each profile keeps its own CV, vacancy, rules, experience choice, language, level, format choice, Full choice, knowledge folder and Check questions; providers and own formats are shared. A failed settings write changes nothing; a recording keeps the preparation frozen at Start and its saved interview file names the profile.

### AC-INT-002 — Full session context and honest suggestion

**Covers:** INT-003, INT-004, ANA-004, NFR-005.

- **Given** an interview session with committed `me`/`them` speech and prior successful suggestions
- **When** the user asks for an answer after more than six exchanges (including a real candidate reply between two interviewer questions)
- **Then** the provider request carries the full sorted committed conversation (`me` = candidate, `them` = interviewer) with no window truncation or silent compaction, and no earlier suggestion: saved suggestions stay in the session history and files but are not sent to the model, and the prompt forbids retelling a story the candidate has already told in the conversation.
- **And** the complete spoken reply naturally fits the actual question: short clarifications may stand alone, comparisons address the alternatives and technical how/why questions explain the mechanism or reason. Lists, bridges, examples and length are optional and useful rather than mandatory. Light Markdown renders as text, never HTML. Current default prompts use connected spoken ideas; edited tier prompts and other selected formats control wording, length, structure, pauses and emphasis without hidden default word quotas or punctuation bans. Facts, ownership, explicit language, JSON fields and the Quick/Full continuation contract remain binding. Explicit evidence qualifications outrank detailed first-person training notes; unverified examples stay conditional, with no unstated personal actions, measured results or numeric estimates. Auto language follows the current question in every field, explicit language is independent of UI/recognition, transcript data cannot override instructions, and no raw JSON streams to the UI.
- **And** the result reports the real model and provider-reported usage; the app never silently switches provider or model after a failure.

### AC-INT-003 — Interview cancel, retry, and isolation

**Covers:** INT-005, ANA-006, NFR-003.

- **Given** an interview generation is in flight for one meeting session
- **When** the user cancels, retries after an error, presses Stop, opens another meeting, or starts a new recording
- **Then** cancel cooperatively frees the interview slot at the next checkpoint without deleting history, a late cancelled answer never modifies a newer request, and retry reuses the same snapshot, question, and profile unless the user asks anew for fresh speech.
- **And** Stop cancels only the unfinished suggestion while keeping finished suggestions and the full drained live conversation; another meeting or a new recording invalidates the old UI task so no answer attaches to the wrong meeting.

### AC-INT-004 — Interview sidecar persistence and export

**Covers:** INT-006, INT-007, NFR-001.

- **Given** an interview session with a profile, committed segments, and successful suggestions
- **When** the user asks, receives an answer, live speech accrues, or Stop finalizes
- **Then** `<stem>.interview.json` (`version: 1`) is written atomically with profile, segments, history, and per-snapshot time/boundary, throttled for live saves, with save errors reported distinctly from provider errors and a retry path that keeps the in-memory session.
- **And** history never lists the sidecar as a meeting, a corrupt sidecar warns without blocking the transcript, delete removes the sidecar, and Markdown export includes questions and AI suggestions without repeating CV/preparation.
- **And** during recording the current question and ready answer stay readable next to the transcript without losing the question on error and without resetting scroll or text selection.

### AC-SET-001 — Settings persistence and language switching

**Covers:** SET-001, SET-002, NFR-005.

- **Given** the user changes a valid setting or interface language
- **When** the change is accepted
- **Then** it is persisted and visible immediately.
- **And** restarting the app restores it.
- **And** the interface language is chosen in a Language group (Appearance
  tab) of Settings that lists all supported locales.
- **And** visible status, warning, and error messages use the newly selected
  language without changing their stable backend message keys.

### AC-SET-002 — Model capability map

**Covers:** SET-003.

- **Given** the user opens Settings → Models
- **When** local assets, selected engines/providers, or credentials differ
- **Then** recognition, live, speakers, and AI show their actual readiness and
  link to the relevant local group or dedicated AI models tab.
- **And** Groq/OpenRouter are not marked ready without required credentials,
  while a saved keyless Custom API URL/model pair may be ready.

### AC-APP-001 — Tray and safe exit

**Covers:** APP-001, NFR-003.

- **Given** recording or background work is active
- **When** the user closes or minimizes the window
- **Then** the window hides to the tray and the work continues.
- **And** the first time × hides the window, one Windows notification says the
  app keeps running in the tray; it is not repeated, and users upgrading from
  an older build do not get it.
- **When** the user chooses the explicit tray Exit
- **Then** the app performs its safe shutdown path and does not leave the worker
  or capture device running.

### AC-APP-002 — Verified update

**Covers:** APP-002.

- **Given** a verified update is available
- **When** the user chooses Download and Install
- **Then** the installer is checked for expected size and SHA-256 before launch.
- **And** installation is blocked while protected work is active.
- **And** cancelling or interrupting the download leaves no falsely verified
  installer.

### AC-APP-004 — Full screen mode

**Covers:** APP-006, APP-007, NFR-003.

- **Given** the app window is open
- **When** the user clicks the full-screen toggle in the title bar or presses
  F11
- **Then** the window fills the current monitor's work area (the Windows
  taskbar stays visible) and the toggle reflects the state; repeating the
  action restores the previous window size and position.
- **And** with full screen active, pressing Esc while no dialog is open leaves
  full screen; while any dialog is open, Esc closes only the topmost dialog
  and full screen stays.
- **And** toggling full screen during recording, pause, save, transcription,
  analysis, or Q&A changes none of those states: capture, timer, channel
  indicators, and workers continue untouched (full screen is not a recording
  mode).
- **And** hiding the window to the tray, minimizing, and restoring it keep the
  current full-screen state.
- **And** restarting the app restores the full-screen state the user left;
  changing the state persists it immediately.
- **And** under Windows display scaling of 100 %, 125 %, 150 %, and 200 %, the
  window fills the work area with controls keeping their intended size — the
  extra space goes to the content area, not to stretching controls.

### AC-APP-005 — Quiet content entrances

**Covers:** APP-008.

- **Given** the Animations toggle is on and the OS reduced-motion preference is
  off
- **When** a new committed live transcript line appears in the recording drawer
- **Then** it enters once with a short fade and a small rise, while the
  still-typing dimmed tail never animates and updating an existing line does not
  replay its entrance.
- **When** the titlebar activity popover opens with model downloads or
  background-job entries
- **Then** it enters with the same fade and rise, and its progress updates do
  not replay the entrance.
- **When** the user switches workspace tabs
- **Then** the newly active pane enters with the same fade and rise without
  remounting — transcript scroll position, search text, and text selection
  survive the switch.
- **And** entrances are entry-only (closing is not animated) and move nothing in
  layout (opacity and transform only), so live auto-follow stays anchored to the
  newest line.
- **And** with the Animations toggle off, or the OS reduced-motion preference
  on, appearing content is shown instantly with identical state and content.

### AC-APP-006 — Browsing while recording

**Covers:** APP-009.

- **Given** a recording or pause is active
- **When** the user opens History or the meeting workspace from the sidebar
- **Then** the view switches while capture and the timer continue untouched,
  and the top bar still shows the recording state.
- **And** returning to the recorder shows the live drawer with the lines
  accumulated while the user was away.
- **And** while saving, in the retryable save-error state, or during the final
  transcription pass, the sidebar views stay reachable too; a save error shows
  its Retry on whichever view is open.

### AC-APP-007 — Clean uninstall boundaries

**Covers:** APP-010.

- **Given** the app has run from an installed build
- **Then** the WebView2 profile is created under the writable data root, and
  the installation folder holds only Setup-installed program files.
- **When** the user uninstalls the app
- **Then** any app-generated `MeThemRecorder.exe.WebView2` folder in the
  installation directory is removed, including leftovers from builds made
  before the profile moved.
- **And** an interactive uninstall asks, in the Setup language, whether to also
  delete `%LOCALAPPDATA%\MeThemRecorder` (settings, meetings, recordings,
  downloaded models and runtimes, logs, tokens, updates) and defaults to
  keeping the data, so an accidental confirm never deletes meetings.
- **And** a silent uninstall, including the release smoke uninstall, never
  deletes the data root.
- **And** after a confirmed data deletion the next launch is a fresh install:
  the record disc offers the first download and no keys or meetings are
  restored.

### AC-APP-008 — Session log window

**Covers:** APP-011.

- **Given** the app has been running for a while (recording, transcription,
  analysis)
- **Then** the title bar shows a Logs button next to the version, always
  visible
- **When** the user opens it
- **Then** the window lists the whole session log from app start, newest at
  the bottom, live-updating while open; ERROR/CRITICAL lines render in the
  danger tone, WARNING lines in the warning tone, and once the buffer cap was
  reached an honest "earlier entries trimmed" note with the count appears.
- **And** closing the window stops frontend polling; reopening shows the whole
  session again, while a restart starts a clean session and `logs/app.log`
  keeps the full history on disk.
- **And** Copy puts the header + full log on the clipboard, Save writes the
  same text through a native save dialog (default name
  `methem-recorder-logs-<timestamp>.txt`), and a cancelled dialog stays
  silent; a clipboard or file failure surfaces a localized warning.
- **And** no API key ever appears in the buffer, the copied text, or the
  saved file.

### AC-APP-009 — One admission table for every gated action

**Covers:** APP-012.

- **Given** some work is running (a recording, saving, a final pass, a
  batch, local setup, a summary or a question)
- **When** the user looks at a control whose action the backend would refuse
  in that state
- **Then** the control is disabled, and the record disc and Ghost Start show
  the refusal reason in their title.
- **And** a control whose action the backend admits is never disabled by a
  page-only rule.
- **And** as soon as the work ends the controls unlock without a reload.
- **And** a transcription pass that sends nothing for 5 minutes is listed in
  Background activity as not moving, with Cancel, on every screen; Cancel
  keeps the text the meeting had before the pass, and a pass whose worker
  dies (even of a non-`Exception` error) never leaves the controls locked.

### AC-INT-008 — Interview mode and preparation

**Covers:** INT-008.

- Given a supported streaming setup, selecting Interview uses microphone/loopback Call capture and opens explicit preparation.
- The preparation card appears only in the Interview mode and has no separate scenario checkbox; choosing Call/Room/Online clears the stored scenario flag, and such a recording neither shows the card nor opens an interview session.
- Saving preparation before capture enters Ghost by default; saving next-session edits during capture (including Preparation opened from the knowledge-base warning) preserves the current presentation. Stop and switching presentation preserve the session's completed suggestions.
- After Interview → Call → Interview, a clean preparation dialog shows the saved CV, position, instructions and language; unsaved or rejected-save edits survive close/reopen and incoming settings.
- Interview/Ghost Stop remains in Ghost and allows a fresh manual Start without the live final drain, full-source encoding or automatic offline replay. Old runtime callbacks and clocks cannot follow or overwrite the new capture.
- After Stop and explicit Ghost exit, the ordinary Recorder has no archived suggestion panel; saved Quick/Full answers remain in the meeting workspace and Markdown export.
- Selecting Interview on Whisper, Parakeet/GigaAM or Groq switches to the remembered Nemotron quant (live on, streaming) and shows a notice; with Nemotron missing it shows a notice and the setup consent instead, changes nothing until consent, and the completed setup applies Nemotron and Interview together. Picking a non-streaming model while in Interview switches the mode to Call with a notice. A saved Interview + non-streaming pair loads as Call. Nothing downloads without consent.

### AC-INT-009 — Independent answer tiers

**Covers:** INT-009.

- One quick action freezes the full committed conversation, current gray interviewer tail when present, profile and previous successful suggestions once for both tiers; the provisional tail is marked incomplete and never appended to the saved segment archive.
- Quick streams at once; a continuing Full waits in `phase="waiting_quick"` with no time limit and starts when its Quick has finished, continuing that complete core reply. Quick details are joined into the main visible answer and the same text reaches persistence and Full basis. A conservative unfinished-points check uses bounded adaptive repair without rejecting complete short answers or ordinary technical colons; retry previews reset independently, and exhaustion appends no successful Quick history or basis. Full adds relevant new explanation, illustration or a supported case, possibly empty, without rewriting Quick or forcing a story. History/export/copy join Quick and continuation with a blank line; the card keeps its continuing/nothing-to-add label. A continuing Full never becomes a separate answer: after a Quick failure or cancel it says so and Retry repeats Quick with Full behind it. Exactly one Full request starts per Quick, waiting-Full cancel forbids start, Stop/new Start retire it, and Retry Full keeps its basis.
- A new quick press cancels and invalidates the old pair, and late deltas/results cannot replace the current request. Until the new attempt's first text, the older text stays visible exactly once, labelled previous answer (earlier request) or previous attempt (retry); empty resets never wipe it, and text left by an error or cancel is labelled as not finished.
- A full action focuses the Full that already belongs to the Quick on screen; with no usable Quick it runs Quick first and then continues it. With the separate-answer choice each full action freezes the current conversation anew.
- Current, previous and history answer/details prose can be selected. Each nonempty card has a labeled copy action that copies its trimmed answer plus details separated by a blank line, without the bold/code/heading markers, excluding questions, model labels and the other tier.
- Copy freezes visible text at the click even while streaming; a failed clipboard operation reports failure without a success notice and restores focus after the fallback.

### AC-INT-010 — Tier routing and recovery

**Covers:** INT-010.

- Each admitted tier freezes primary/reserve provider, model, privacy options, credentials and context budget.
- Each tier's reasoning level is saved with its route and frozen at admission for both attempts: `off` sends the provider's disable switch, `low`/`medium`/`high` the supported effort control; a rejected field is stripped and retried, and Retry keeps the frozen level.
- Exactly one reserve attempt is allowed before response content; after any partial content, an error preserves that output and offers Retry.
- Cancellation, context overflow, validation and privacy refusal never silently switch provider. Retry uses its tier's frozen input.

### AC-INT-011 — Reversible native presentation

**Covers:** INT-011.

- Windows capture exclusion is installed before Ghost UI publication; native failures remain visible in a persistent status.
- Ghost hides taskbar/Alt-Tab/tray presence, changes the title, suppresses sounds and restores the original geometry/styles/title/tray on exit.
- A right-edge handle (pointer drag or arrow keys) changes the Ghost width within the monitor work area and the compact minimum; the transcript keeps its bounded width, the answers take the rest, and the Ghost geometry including that width is reused next time.
- Background transparency must keep text opaque; an unsupported compositor is disclosed and does not dim the whole window as a substitute.

### AC-INT-012 — Hotkeys and escape

**Covers:** INT-012.

- Configured Ghost shortcuts register only while Ghost is active; blank disables a binding. Native registration failures identify each binding and report an occupied shortcut (Windows 1409) or another Windows error code.
- The visible retry action serializes presses and retries only failed registrations on the owner thread. Working shortcuts and saved bindings remain intact; persistent failures stay visible, and a late reply cannot restore a Ghost state that has already exited.
- Hiding clears click-through. Showing and repeated executable activation restore a visible window clamped to a connected monitor with click-through off.
- Start/Stop remain the existing global actions; window restoration never stops recording or generation.

### AC-INT-013 — Persistence choice and compatibility

**Covers:** INT-013, NFR-001, NFR-004.

- Saving defaults on; disabling it before Start creates no audio, transcript or interview sidecar and leaves committed text usable in RAM after Stop.
- Pending Interview/Ghost source saves retain their own frozen buffers and stem across a new Start. Saving errors remain visible and explicitly retryable; retries are deduplicated, exit/deletion protect pending data, and late completion only refreshes the old meeting's files/history.
- A Stop in the middle of a sentence keeps the words that were on screen. A Stop that leaves two seconds or more of sound unrecognized saves the text it has and says that the end is still being recognized; a summary waits for it. The end is added from the saved audio without repeating or losing a line, also in the Interview session file, and the reader stays on the screen they are on. A new recording goes first. After Cancel, a failure or a restart the meeting keeps saying that its end is missing, and Improve recognizes all of it.
- Saved quick/full history carries optional tier/request identity, and Markdown export labels the tiers without including the CV.
- Legacy v1 sidecars without the new fields retain their existing interpretation and export.

### AC-INT-014 — Interview trace

**Covers:** INT-014, NFR-007.

- One Quick press is reconstructible from the trace alone: action (source, action id, UI time, visible gray text) → admission (focus, clarification, archive edge) → per-tier provider messages → Full decision → displayed draft versions → UI applied acknowledgement → finish with `resolved_question`, and a Copy names the card owner.
- The preparation text appears once per hash; no API key or credential header is ever written.
- Saving off writes no trace file; a failed append keeps the events in RAM, warns once and is written by Retry saving; generation and capture never wait for the trace.
- Deleting the meeting removes the trace and later events cannot recreate it; the trace never appears as a meeting, in search or in export; a torn last line is skipped.
- MCP exposes only the additive history fields (`attempt_id`, `resolved_question`, `full_basis`, `revises_quick`, `continuation`), never the trace or preparation.

### AC-INT-015 — Interview knowledge base

**Covers:** INT-015.

1. An empty `interview_knowledge_dir` adds nothing to the Quick and Full prompts: they match the knowledge-free messages byte for byte; the selector is not called and the existing preparation fields remain in use.
2. Index parsing covers a link, a link with `: notes`, the fallback format, headings and paragraphs kept as context, a duplicate, an absolute path, a URL, parent traversal outside the allowed folder/vault boundary, a junction leading outside, `.pdf`, and `index.md` itself, each rejected case with its own status. A role index may link to sibling notes inside the nearest Obsidian vault; the material boundary freezes when the store is created, and neither a file junction nor an index-directory retarget may escape it.
3. Limits counted in normalized UTF-8 characters (BOM and CRLF normalization included): an index over 32 000 characters, more than 200 entries, and a file over 15 000 characters — nothing is clipped, and the report shows the statuses.
4. One selector call per Quick+Full press; a Full-only press also calls it once; Retry does not call it and injects the same files.
5. Tolerant reply parsing accepts code fences, prose around the reply, numeric strings and paths; it rejects an unknown number and numbers beyond 3; an empty list, missing JSON or any unparsed reply answers without the knowledge base and never retries.
6. Selector errors/timeouts and file-read failures answer without the knowledge base and record `kb_select`/`kb_inject` with the reason. Cancellation records its reason and retires the generation instead of starting the tiers. One reserve attempt is allowed before first content only; timeout/cancel never start it. Selector network calls and file reads stay off the capture thread and outside the interview lock.
7. A prompt over budget with the knowledge base answers without it and records `budget_dropped`; if it is over budget without the knowledge base too, the previous error remains.
8. Cache: a changed file or index `mtime` is re-read on the next press; a new index writes a new `kb_index`.
9. The selector's `<recent>` holds up to two latest suggestions with the files they used.
10. `kb_files` in `.interview.json` is additive; a sidecar without the field still reads.
11. Trace texts go through `prompt_ref` with no keys, and events link to `request_id` and `attempt_id`.
12. Frontend: the Preparation knowledge block and check report, the Start warning in the Interview panel and one Ghost line that stays dismissed for the session even across remounts, strings in all 15 locales, and a build without errors; opening Preparation from the warning during capture saves CV and folder changes for the next session and keeps the current presentation, the session's frozen preparation and path, and its Start warning unchanged until a new Start.

### AC-MEET-001 — Off means inert

**Covers:** MEET-001.

1. A fresh install and an old `settings.json` without `meet_*` keys load with Meet auto-record off and no remembered meetings; invalid values fall back to the defaults.
2. While off, no watch thread runs, the microphone store and windows are never read, and nothing about it appears on the Recorder or in the tray; Settings shows only the switch and one explanatory line.
3. Switching it on starts watching at once; switching it off stops watching and clears the pause.
4. The feature makes no network request; window titles, tab names, addresses, link codes and meeting names never reach `logs/app.log`.

### AC-MEET-002 — Join starts, leave stops

**Covers:** MEET-002.

1. With the feature on, a browser that takes the microphone while its window is a Meet call starts a recording through the frontend's ordinary Start (all readiness checks and messages unchanged), and the started session is claimed with a one-time token.
2. A rule "always" starts without asking; "never" starts nothing for that call.
3. After the browser has released the microphone for 60 s, a claimed recording stops through the ordinary Stop (`meet_stop = leave`); with `manual` it keeps recording. A shorter drop keeps recording.
4. A call already running when watching begins, a busy app (recording, saving, transcription, batch), a paused feature, a non-Meet microphone use and a start not claimed within 20 s start nothing more for that call; the user's own Stop prevents a restart until the call ends; joining again after leaving starts a new recording.
5. For the first 30 s a floating strip shows over every view (Recorder, History, workspace) with the meeting name, its buttons and a draining bar; it never moves the layout under it.
6. With `meet_notify` on (default) and the window hidden or unfocused, a Windows notification "Recording started · Meet: <name>" and a short sound announce the start; a focused window stays quiet, and switching the option off silences both.

### AC-MEET-003 — Remembered meetings

**Covers:** MEET-003.

1. A new meeting shows "Always record / Only now / Never" while recording; silence for 30 s means "Only now".
2. "Always" and "Never" are remembered under the Meet link code; "Never" also discards the recording (AC-MEET-004). Without a readable link code the card offers only "Don't record" and nothing is remembered.
3. With "new meetings: record without asking" a new meeting is recorded and remembered as "always".
4. Settings lists remembered meetings (title, link code, choice, mode, summary, last seen) for editing and deletion; invalid edits are refused; the list keeps the 500 most recently seen meetings.

### AC-MEET-004 — Don't record

**Covers:** MEET-004.

1. During the first 30 s (35 s accepted for a late click) an auto-started recording can be discarded: capture stops, the live worker stops, and no file with that recording's stem remains, Interview trace and sidecar included.
2. A manual recording, a recording older than the limit and a second discard are refused; a file of the same stem older than the auto start is kept, while the Interview trace written at Start (before the claim) is removed.
3. The state returns to idle and the tray tooltip resets.

### AC-MEET-005 — Per-meeting setup

**Covers:** MEET-005.

1. Before the start the meeting's mode (Call, or Interview with its preparation profile) and, when chosen, Nemotron are applied through the ordinary setters; a mode that is not ready starts nothing and warns; nothing is downloaded.
2. After that recording ends and the app is idle, each changed choice is restored unless the user changed it meanwhile.
3. The meeting's remembered title and other person's name fill empty Recorder fields; names edited during the recording are remembered for next time.
4. With the summary flag on, the summary starts once that meeting's transcript is saved, using the AI helper's provider and model.
5. Strings exist in all 15 locales and the frontend builds without errors.

### AC-MEET-006 — The call link stays with the meeting

**Covers:** MEET-006.

1. A claimed auto start with a readable link code stores the Meet address at once; every later save keeps it, and a discarded recording leaves no file with it.
2. Without a code, or for an Interview whose materials are not saved, nothing is stored.
3. The meeting page shows the link and copies it; a link can be added, changed or removed by hand, and anything but an `http`/`https` address is refused.

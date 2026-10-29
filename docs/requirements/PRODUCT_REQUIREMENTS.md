# Product requirements

Status: living document.

This document describes what Me/Them Recorder must do from a user and product
perspective. It intentionally avoids implementation details. The acceptance
criteria and test plan make the most important requirements verifiable.

## Product goal

The application records calls and meetings locally, produces a transcript with
a stable `me` / `them` speaker split, and lets the user save, search, summarize,
and question the result. Cloud processing is explicit and opt-in.

## Users and assumptions

- The primary user runs Windows 10 22H2 or later.
- The user may have an NVIDIA GPU, a CPU-only machine, or an internet connection
  for Groq transcription.
- The user may work in any of the 15 supported interface languages.
- A meeting can contain sensitive information. The application must make data
  movement clear before audio or transcripts leave the machine.

## Functional requirements

Priority meanings: **P0** blocks the main workflow, **P1** is important for a
release, and **P2** is useful but can be deferred.

| ID | Priority | Requirement |
|---|---:|---|
| REC-001 | P0 | The user can record a Call with microphone audio as `me` and system/loopback audio as `them`. |
| REC-002 | P0 | Before Room capture or a split audio-file import, the user can leave speaker count on Auto or cap it at 2–10. Every diarized voice keeps a distinct numbered identity and can receive a per-meeting custom name. An unsplit or failed-separation transcript exposes exactly one identity plus an explicit warning. |
| REC-003 | P1 | The user can pause and resume an active recording, and paused time is excluded from the meeting duration. |
| REC-004 | P0 | Stop freezes capture, the timer, and recording controls immediately; the remaining captured audio is still saved and processed. |
| REC-005 | P0 | If the final transcription fails, the draft remains visible and the source audio remains available for retry. |
| CAP-001 | P1 | The app warns when a Call channel is missing, silent, or finishes materially shorter than the meeting, without silently claiming that the capture is complete. |
| TRN-001 | P0 | The user can transcribe with the Local engine when the required runtime and models are installed. |
| TRN-002 | P0 | The user can choose Groq transcription and is informed that audio will be uploaded. |
| TRN-003 | P1 | In Call/Online room, the user can choose live transcription Off, Periodic chunks, or true native Streaming. Live channel identity is `me` for microphone and `them` for loopback; Room never claims live speaker separation. |
| TRN-004 | P0 | The app never silently downloads a missing multi-gigabyte local runtime or model. It asks for explicit consent and shows component and size information. |
| TRN-005 | P1 | The user can select Opus, FLAC, or WAV for new source recordings. Existing recordings remain readable and are not converted automatically. |
| TRN-006 | P1 | The user can configure a global glossary and a per-meeting glossary. Terms are normalized, bounded, and used only for transcription prompts. |
| TRN-007 | P1 | After live Stop, the user can keep a complete Quick transcript, ask before further work, or improve automatically. While source audio exists, Improve can re-run the selected engine with no glossary, current terms, or a template and supported diarization without erasing Quick on failure/cancel. |
| TRN-010 | P1 | The user can transcribe a chosen external audio file through the Room pipeline, with an optional `me`/`them` split when local components allow it and plain text otherwise. |
| TRN-011 | P1 | The user can pick several audio files for batch transcription; each file runs as its own job with per-file progress, failure isolation, and auto-save, without touching the current workspace. |
| TRN-012 | P1 | The user can choose among four local/cloud transcription engines (WhisperX, native streaming Nemotron, offline native Parakeet/GigaAM, Groq) through one sidebar Type/Model flow; each engine states its live behavior honestly, and missing models are never downloaded without explicit consent. |
| TRN-008 | P1 | Native streaming runtime and selectable Q4/Q5/Q8 GGUF models are independent, explicit, size/SHA-256-verified downloads. An absent component blocks Streaming Start with setup guidance, not a silent fallback. |
| TRN-009 | P1 | A final Call/Online pass does not invent transcript lines for a raw silent channel, does not discard quiet or short closing speech, and may reuse only an unambiguous Quick-draft language hint when Auto detection is unreliable. |
| OUT-001 | P0 | Saving a completed transcript writes both a human-readable `.txt` file and a machine-readable `.json` file. |
| OUT-002 | P1 | The user can search, reopen, and copy saved meetings from local history. Malformed history files do not break the history list. |
| OUT-005 | P2 | In history, the user can browse saved meetings on a per-day calendar. Days with meetings show a heat intensity, and choosing a day filters the list to that day. |
| OUT-003 | P1 | Source-audio cleanup requires confirmation, is blocked during active work, and never deletes transcript files. |
| OUT-004 | P1 | A one-file Markdown export includes the transcript and all current non-empty analysis sections, including a generated summary that has not been saved separately yet. |
| OUT-006 | P1 | Every saved meeting exposes a transcription provenance (engine, model, quality, method) persisted in its metadata and shown in history when present. |
| OUT-007 | P1 | The user can keep reusable glossary templates with canonical terms and alternative spellings: seed a recording/import, rewrite a completed transcript with preview and undo, or re-transcribe retained source audio. Bundled starter templates exist; user overrides stay separate and private. |
| ANA-001 | P1 | The user can request a summary with overview, decisions, tasks, questions, and timestamped chapters. |
| ANA-002 | P1 | The user can ask questions about a completed transcript and receive timestamped evidence, or a clear not-found result when the transcript does not support an answer. |
| ANA-003 | P1 | Before analysis, the app shows an estimate based on the real transcript chunk plan. The estimate is clearly not a billing guarantee. |
| ANA-005 | P2 | The user can customize summary generation: choose which sections to include, set an emphasis level, and add free-form instructions. The choice can be saved as the default for later analyses. |
| ANA-004 | P0 | Analysis privacy settings are explicit. The app does not automatically switch providers or paid models after a failure. |
| ANA-006 | P1 | The user can cancel in-flight summary and Q&A generation from its tab or from the background-job chip on any screen (another meeting, during a recording, History). Cancel frees the slot immediately, closes the provider connection instead of waiting for the next stream line, and never erases a previously saved analysis. |
| ANA-007 | P1 | The user can use an OpenAI-compatible Custom API provider for summary and Q&A with honest auth-error messaging. |
| ANA-008 | P1 | In-flight generation can be aborted by app exit at the next checkpoint, and a completed-but-unsaved analysis survives a closed window via the exit-confirm path. |
| ANA-009 | P1 | When the user generates a summary for a meeting with no user-set title, the summary's generated title becomes the meeting title automatically. A manual title, pending or saved, is never overwritten. |
| INT-001 | P0 | The user can prepare an interview on a Call profile (`me` = candidate microphone, `them` = interviewer loopback) with optional CV text (up to 40 000 chars), vacancy (role, company and job description, up to 8 000), answer style (up to 4 000, from built-in or own saved templates), personal rules (up to 4 000), answer language (`auto` or a supported code) and English level (standard/B2/B1); old settings without these keys keep working, enabling interview never starts a cloud request, model download, or provider switch by itself, and preparation is saved explicitly and frozen for the session at Start. |
| INT-002 | P0 | The user can press Get answer as soon as interviewer text is visible, including the current gray live tail. Each press sends a focus block: the latest related committed interviewer speech (collected back to a pause over 15 s or a real candidate reply wholly between interviewer turns, at least 3 words or 2 s; overlapping speech and backchannels never split it; `?` not required, empty lines skipped) and, separately, the current gray tail marked as continuing that speech or as a likely new question. Nothing is glued blindly: the model resolves the latest question inside the same request and returns it as `resolved_question` (streamed first, kept in the slot, history, export and later prompts); the captured hint owns readiness and `submitted_question` until then. The frozen focus follows full conversation and suggestion history in both tier prompts, and the marked provisional tail enters only the frozen request/retry snapshot, never the saved committed-segment archive. An optional blank closed clarification (up to 4 000 chars, never auto-filled) overrides conversation mode only when non-blank, empty/whitespace falls back to the conversation, a long automatic turn never blocks, and empty is refused only with neither committed `them` speech nor a current gray `them` tail nor manual text; one press freezes the question, profile, request mode, and full-conversation snapshot. |
| INT-003 | P0 | One recording is one interview session that keeps every committed `me`/`them` line and every successful suggestion with its snapshot boundary; each request carries the full accumulated conversation plus the whole suggestion history (no `history[-6:]` cap, no silent compaction), roles `candidate`/`interviewer`/`assistant_suggestion` stay separated so a shown suggestion is never treated as spoken, and an over-budget model is rejected honestly with the archive preserved. |
| INT-004 | P1 | The user gets a short first-person `answer` (usually 2–5 sentences) plus expandable `details`; in Ghost the tier decides which part of the spoken answer it delivers and outranks length/structure wishes in the general prompt and the answer preferences, while their tone, facts, ownership, consistency and sensitive-topic rules always apply. The model builds the most fitting answer even when the preparation has no ready material (plausible generalizations, examples and approximate details) and follows the fact priority: the candidate's latest explicit words, then the preparation, then the current Quick draft, then new details. It never contradicts stated projects, employers, dates, stack or numbers, keeps number categories distinct, adds no new employers/projects/roles and phrases unknown numbers as approximate. It never makes the candidate repeat themselves: an example, story, case, number or stock phrase already used in the candidate's lines or an earlier suggestion is not retold unless asked about directly. `auto` language follows the current question (explicit language independent of UI/recognition), streamed text never shows raw JSON, and the real model and provider-reported usage are shown. |
| INT-005 | P1 | Interview generation has its own slot, cancel event, and job generation separate from transcript Q&A; cancel frees the slot without deleting history and a late cancelled answer never touches a newer request, retry reuses the same snapshot/question/profile, Stop cancels only the unfinished suggestion while keeping finished ones and the full drained live conversation, and opening another meeting or starting a new recording invalidates the old UI task. |
| INT-006 | P1 | Each session persists atomically as additive `<stem>.interview.json` (`version: 1` with profile, all committed segments, successful suggestions, and per-snapshot time/boundary) on ask/success/Stop plus throttled live saves, save errors are distinct from provider errors with retry, history never lists the sidecar as a meeting, a corrupt sidecar warns without blocking the transcript, delete removes the sidecar, and Markdown export includes questions/suggestions without repeating CV/preparation. |
| INT-007 | P2 | During recording the current question and ready answer stay readable next to the transcript (answer more prominent than details, vertical stacking on narrow windows), preparation shows field labels, local-save notice, and provider-send explanation and can collapse, actions keep stable sizes, errors are local and recoverable without losing the question, and keyboard/focus/IME-safe input, accessible disclosures, and non-disruptive streaming (no scroll/selection reset, no per-token status chatter) hold in both themes. |
| SET-001 | P1 | Accepted settings changes persist across restart, while invalid or partial settings safely fall back to validated defaults. |
| SET-002 | P1 | All user-facing UI text and backend message payloads work in each supported interface language. Settings exposes a Language group (Appearance tab) listing all supported locales; changing the language updates visible messages immediately. |
| SET-003 | P2 | Settings separates local recording/live resources from AI providers and shows honest readiness for recognition, live, speaker separation, and the selected AI provider. |
| APP-001 | P1 | Closing the window hides it to the Windows tray without stopping recording or background work; an explicit Exit performs a safe shutdown. |
| APP-002 | P1 | Updates require user approval and a size/hash verification before installation. Installation is blocked while recording or processing is active. |
| APP-003 | P1 | A CPU local runtime supports Call mode and prevents an unsupported Room configuration. |
| APP-004 | P1 | The user can configure global start/stop recording hotkeys that work while any other application has focus. |
| APP-005 | P2 | A local read-only MCP server lets installed AI assistants (Claude Desktop, Cursor, and others) list, search, and read saved meetings; registration is explicit, one-click, with a config backup. |
| APP-006 | P1 | The user can expand the frameless window over the current monitor's work area (the Windows taskbar stays visible) and return: a title-bar toggle beside minimize/close, F11 as the keyboard shortcut, and Esc to leave full screen while no dialog is open (a dialog keeps Esc for closing the topmost dialog). Full screen adds space without resizing controls and never changes capture state or the timer. |
| APP-007 | P1 | The full-screen choice is remembered across restarts and survives hiding to the tray, minimizing, and restoring; none of those actions changes capture state or the timer. |
| APP-008 | P2 | Content that appears during work enters with one shared quiet entrance — a short fade plus a small rise (about 0.12–0.18 s, ease-out), entry-only, no layout shift. It covers newly committed live transcript lines (not the still-typing unstable tail), the titlebar activity popover with its download and background-job entries, and the workspace pane of the selected tab; future appearing surfaces reuse the same vocabulary. Entrances never replay on in-place updates and never reset scrolling, search, or text selection, and they honor the Animations toggle and the OS reduced-motion preference. |
| APP-009 | P2 | The user can switch between the recorder, history, and the meeting workspace while a recording or pause continues; capture and the timer are untouched, and the top bar keeps showing the recording state. Only the save/retry moment and the final transcription pass keep the sidebar view navigation locked, because their retry lives on the recorder view. |
| APP-010 | P2 | Installing and uninstalling leave the machine predictable: app-generated files live either in the installation folder (Setup-installed program files only) or in the single per-user data root (`%LOCALAPPDATA%\MeThemRecorder`), the WebView2 profile included. Uninstall always removes the app-generated WebView2 profile and asks, with keeping data as the default (silent uninstall included), before deleting the data root with settings, meetings, recordings, and downloaded models and runtimes. |
| APP-011 | P2 | The user can open a session-log window from the title bar (next to the version) that shows the whole log of the current app session live, with Copy and Save; the log is collected from app start whether or not the window is open, a restart starts a clean session, and the full history stays in `logs/app.log`. |

## Interview Ghost mode

| ID | Priority | Requirement |
|---|---:|---|
| INT-008 | P1 | Interview is a selectable mode using the Call microphone/loopback audio path and a supported streaming engine. Selecting it on another engine switches transcription to the remembered Nemotron quant and says so (a missing runtime/quant is downloaded only after the setup consent, whose completion applies Nemotron and Interview together); picking a non-streaming model in Interview returns the mode to Call and says so, and a saved Interview + non-streaming pair loads as Call. Explicit preparation precedes the default Ghost transformation; clean preparation drafts restore saved fields after Interview/Call mode changes while unsaved edits remain intact. Start/Stop never exits Ghost or resets the session on a view change. Interview/Ghost Stop releases the old streaming engine for a fresh manual Start without waiting for full-audio saving or offline replay. After Stop and explicit Ghost exit, the ordinary Recorder is clean while saved suggestions remain available in the meeting workspace and export. The preparation card and the interview session exist only in the Interview mode; leaving the mode clears the stored scenario flag, so Call/Room/Online never show the card or open a session, and the card has no separate scenario checkbox. |
| INT-009 | P1 | One explicit quick-answer action freezes one conversation/profile/history snapshot and starts the quick stream and, with full autostart, a full stream that waits for that Quick (at most 15 s from admission) and continues its finished answer, an AI suggestion the candidate is starting to say: the paired Quick gives the core answer (3–5 sentences covering the essence and each part of the question) and Full writes only the continuation spoken after it (example, story or depth, never restating Quick), which the app joins after Quick; when Quick answered a different question or contradicts the facts, Full gives a complete corrected answer; on timeout, Quick failure or Quick cancel it runs standalone on the same snapshot. Exactly one Full request starts per press, a late Quick changes nothing, cancelling a waiting Full forbids its start, Retry keeps its basis, and a corrected Quick is flagged as a refined answer. The full stream never overwrites the quick stream; a new quick action invalidates both older jobs. A continuing Full card shows its continuation under a "continues Quick" label (Quick's text above it, dimmed, in the Full-only view) and copies the whole joined answer. Every displayed draft names its request and attempt: an older text stays visible once, labelled as the previous answer or previous attempt, until the new attempt's first text, and text left by an error or cancel is labelled as not finished. Current, previous and history answer prose is selectable, and each card can copy only its answer and details, frozen at the click, with honest success/failure feedback. |
| INT-010 | P1 | Each tier has a frozen primary and optional reserve provider/model plus a hidden-reasoning level (off/low/medium/high; Quick defaults to off, Full to medium) chosen next to the model in Interview preparation. At most one reserve attempt occurs before any response content; partial answers are retained with a retryable error, context overflow is explicit, and provider changes affect only future requests. |
| INT-011 | P1 | Ghost reversibly excludes its native window from supported capture, hides taskbar/Alt-Tab/tray presence, suppresses app sounds, uses a neutral title and compact geometry, and exposes failed capabilities honestly. Background transparency preserves fully opaque text. |
| INT-012 | P1 | Remappable Ghost-only shortcuts control quick/full, visibility, click-through and background opacity. A hidden window never retains click-through; repeating the application launch restores a visible reachable window with mouse control. Failed registrations identify the binding and Windows reason/code; an explicit retry reattempts only failed bindings on their owning message thread without changing settings or unregistering working shortcuts. |
| INT-013 | P1 | Materials are saved by default. Interview/Ghost source-audio saving uses independently owned background jobs; failures retain buffers for explicit retry and block exit/deletion without blocking a new recording. Explicitly disabling interview saving prevents audio, transcript and interview-sidecar writes for the session. Saved tier/request labels extend v1 sidecars and Markdown export additively; older meetings remain readable. |
| INT-014 | P2 | Each Interview/Ghost session keeps a local append-only trace `<stem>.interview.trace.jsonl` linking a press (source, UI handler time, visible gray text) to the frozen focus, the exact provider messages (preparation stored once per hash, no credentials), the Full basis decision, each displayed draft version, the UI's applied acknowledgement, completion/error/cancel and the Copy owner. One background writer appends it (no disk I/O on the capture thread); it stays in RAM when saving is off or a write fails (warning plus the shared Retry saving), is deleted with its meeting and never reappears, stays out of history/search/export, and only safe history fields reach MCP. |

## Non-functional requirements

| ID | Requirement |
|---|---|
| NFR-001 | **Data safety:** transcript and source files are not deleted after a failed write, failed transcription, or interrupted download unless the user explicitly requests cleanup. |
| NFR-002 | **Recovery:** model, runtime, update, and source-audio operations must leave retryable state after a recoverable network or worker failure. |
| NFR-003 | **Concurrency:** capture, transcription, model operations, analysis, and shutdown must not corrupt the current meeting or allow conflicting engine operations. |
| NFR-004 | **Compatibility:** saved transcript schemas remain readable across normal app updates. |
| NFR-005 | **Localization:** the frontend owns translations; backend events remain locale-agnostic and contain stable message keys. |
| NFR-006 | **Release quality:** the canonical release build runs the frontend build, automated tests, executable smoke test, and isolated installer smoke test. |
| NFR-007 | **Privacy by default:** no audio or transcript is sent to a cloud service without an explicit cloud transcription, summary, or Q&A action. |
| NFR-008 | **Streaming release quality:** native streaming assets are not distributed until the documented corpus, latency, stability, memory, data-integrity, licensing, and installed-update gates pass. |

## Out of scope for the current product

- Full realtime diarization for Room mode.
- Automatic cloud fallback after a Local engine failure.
- Automatic silent downloads of runtimes or models.
- Editing the audio waveform or transcript text as a general-purpose editor.
- Mobile or macOS support.

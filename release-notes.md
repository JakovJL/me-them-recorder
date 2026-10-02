# Me/Them Recorder 0.1.0-alpha.268

Cumulative alpha release from 0.1.0-alpha.152 through 0.1.0-alpha.268.
Local-first Windows recorder for microphone and system audio, transcription,
speaker-aware meeting notes, summaries, and Q&A.

## Fixes

- **The model picker stays live during a summary or Q&A.** Engine, model, and
  language changes only shape the next transcription, so the sidebar selectors
  are no longer greyed out while an analysis job runs; the running job keeps
  its own snapshot. Mode and device changes still wait for the capture chain.
  Choosing an undownloaded model can start its download mid-analysis.
- **Live recordings keep the meeting-details fields and navigation.** The
  live worker no longer marks the final transcription state as running (it
  has its own live state), so the title/interlocutor fields stay editable and
  Recorder/History navigation works for the whole live recording; both lock
  only for the actual final pass after Stop.
- **The live-drawer lag strip tells the truth.** It now measures captured
  audio that has not reached the recognizer yet against the recording clock
  instead of resetting on every partial update, so a slow runtime shows the
  real tens of seconds rather than a fake 0.2 s.
- **The live drawer scrolls during recording.** Wheel-up and scrollbar drags
  stop auto-follow synchronously, so the next incoming line cannot yank the
  list back to the bottom; scrolling back to the bottom resumes following.
- **Sidebar download plates show one indicator.** The spinner above the
  progress bar is gone; an unknown total renders the shared indeterminate
  shimmer without a fake 0%.
- **Live Q&A failures are visible.** A failed question shows an alert card in
  the drawer with a Retry button instead of silently disappearing; the draft
  disclaimer under the composer is gone, and the composer field carries a
  proper focus halo.
- **The manual-setup JSON panel no longer bleeds past the settings dialog,**
  and its Copy button is fully visible at narrow window widths.
- **The recorder screen shows a single recording signal** (the transport):
  the title-bar REC tally and the sidebar recording plate now narrate the
  other views, where the transport is not visible.

## Local Runtime v4 (new local GPU stack)

- **WhisperX transcription and pyannote diarization moved to the v4 stack:**
  torch 2.8 on CUDA 12.6, whisperx 3.8.6, and pyannote.audio 4 with the
  community-1 speaker-diarization pipeline — better speaker assignment and
  faster diarization.
- Frozen-runtime diarization was fixed for the new stack, so the packaged
  worker returns speakers instead of a transcript-only fallback.
- The v4 Local Runtime is an optional, consent-gated download; already
  installed v3 runtimes keep working, and app updates keep reusing the
  installed runtime instead of re-downloading it.

## Installer and data cleanup

- **Uninstall no longer leaves hidden gigabytes behind.** The WebView2
  profile now lives in the user data root instead of next to the installed
  executable, uninstall always removes a legacy
  `MeThemRecorder.exe.WebView2` folder, and it asks — in the installer's
  language, with "keep" preselected — whether to also delete
  `%LOCALAPPDATA%\MeThemRecorder` (settings, meetings, recordings, downloaded
  models and runtimes). Silent uninstall keeps user data, and reinstalling
  after a full cleanup starts fresh with the setup guide.

## UI polish

- **The first-run guide is icon-free and quieter:** the path cards carry a
  title plus a one-line description instead of an icon and a run-on label,
  a "Step N of 3" counter with a three-segment track frames the wizard, a
  Back button moves between steps without clearing the mic/path facts, and
  a finished path shows an explicit ready line. The local-component
  consent dialog drops its icon set too (text-only rows, one size line).
- **Full-screen window mode:** a title-bar toggle beside minimize/close, F11
  to switch, and Escape to leave full screen while no dialog is open (an open
  dialog keeps Escape for itself). The window fills the monitor's work area,
  so the Windows taskbar stays visible. The mode survives hiding to the tray,
  minimizing, and restarts, is remembered in settings as
  `window_fullscreen`, and never touches capture, the timer, or workers;
  controls keep their size at any Windows display scaling.
- **Spinner glyphs rotate about their own center:** loader wrappers now
  shrink-wrap the icon instead of inheriting the line box, so the model
  dropdown and update-dialog spinners no longer swing on a small orbit.

## Performance

- **Diarization on 4 GB GPUs no longer crawls:** the local Room/Online pass
  now hands the device to pyannote before speaker separation (ASR and
  alignment residency released first, ASR re-warmed afterwards) instead of
  letting Windows page the diarizer into shared system memory — measured
  24.7 min → ~1.3 min for the diarization step of a 25-minute track. The
  "Separating speakers" phase also starts when separation actually begins,
  not while the system track is still being transcribed.

## Transcription engines

- **The improved transcript keeps the quick transcript's granularity:** the
  final pass merges the recognizer's 2-4 s fragments into 20-30 s lines
  (break on a real pause or the duration cap; punctuation alone no longer
  chops a line), so a saved meeting reads like the quick transcript the user
  already accepted instead of a pile of one-sentence lines.

- **Nemotron streaming engine (new local engine):** live transcription with
  independent `Me`/`Them` decoder states that stays resident during recording,
  plus a faster-than-realtime offline replay of the saved tracks after Stop.
- **Parakeet / GigaAM engine (new local engine):** final-only offline
  transcription decoded by the bundled native Live Runtime — the recording
  path no longer needs the Torch stack for these models.
- **Local Runtime line:** verified, resumable runtime and model downloads,
  compatible-version selection, and app updates that reuse the already
  installed runtime instead of re-downloading it.

## Analysis: summaries and Q&A

- **Streaming summaries with a live phase card:** provider Server-Sent-Events
  reach the UI as reasoning/writing phases, with cooperative cancel, an
  idle-gap watchdog, and honest timeouts that scale with the payload.
- **Four analysis providers:** OpenRouter, Groq, Cerebras, and a Custom
  OpenAI-compatible server — with per-model chunk ceilings so free-tier
  rate limits stop breaking long transcripts, reasoning on/off (including a
  reasoning-effort level for Cerebras), and real provider token usage and
  cost reported in the result footer.
- **Named Custom API profiles:** several endpoints with their own keys,
  saved without requiring a live server, one consistent activate button per
  provider, and the active profile visible on the provider pill and in the
  summary footer.
- **Summary Save state:** once the summary is on disk, the Save button shows
  a `Saved` state and disables instead of inviting a redundant write.

## Glossary v2

- A unified templates hub and editor with a 250-term budget and visible
  prompt accounting (priority by position, per-term exclusion).
- Auto-apply that rewrites spelling variants into saved transcripts with a
  per-term card and one-level Undo.
- AI drafting of term sets, an external-AI paste flow for any chat model,
  and "generate more" that appends deduplicated terms.

## Meetings, history, and playback

- **Recency filter (All / Week / Month / 3 months)** composed with text
  search and the calendar heat map. The history tab now opens on the week
  window, and any calendar day or search that needs older meetings widens
  the window automatically instead of dead-ending.
- **Timestamp double-click seeks** the built-in source-audio player; the
  player streams the meeting audio from the app.
- **Participation tab:** talk-time shares per speaker with distinct,
  stable colors for diarized `speaker_id`s.
- Per-meeting provenance (engine, model, quality, method) recorded in the
  meeting sidecar and shown in the workspace; meta editing (title and
  interlocutor) including mid-recording.
- Transcript rows render as paragraphs across the full row width, and the
  workspace drops decorative icons where a label already speaks.

## Recording reliability and data safety

- **Single-instance guard:** a second launch restores the running window
  instead of silently becoming a second writer.
- **Settings durability:** every save keeps backup generations, a lost or
  damaged `settings.json` is recovered from them on boot, and a fresh
  first-launch snapshot is refused over a lived-in file (with a rescue
  copy) instead of silently replacing it.
- Stop retains the frozen in-memory recording if the source-audio write
  fails, offers an explicit Retry, and refuses normal exit until
  persistence succeeds; draft recovery covers failed final passes.
- Mistimed transcript segments (end before start) are healed on load
  instead of hiding whole meetings; imports are dated in the local time
  zone.

## Onboarding and platform

- **First-run guide:** OS-language autodetect, a mic-first scenario path
  with local/cloud setup plans, and consent-gated model downloads.
- **In-app updates** from the public GitHub Releases repository with
  SHA-256 verification and resumable downloads. A found update is
  re-offered on every launch until it is installed, and every update
  check is logged (only an up-to-date result claims the daily check
  window). The install handoff itself is fully logged too: every waiter
  step plus the Setup's own Inno trace land in
  updates/update-install.log, and errors are no longer swallowed.
- **Local MCP server** exposing read-only saved-meeting queries to external
  assistants (Claude Desktop, Cursor, ZCode, OpenCode, Codex CLI) with
  in-app client registration.
- UI localized in 15 languages; Windows tray flow and configurable global
  start/stop hotkeys.

## Model management

- The Models tab is an inventory: local and streaming models with quant
  families, download/delete, VRAM guidance, and engine selection in one
  place; the live model catalog downloads are verified and resumable.

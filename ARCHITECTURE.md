# ARCHITECTURE.md

How Me/Them Recorder turns audio into a `me/them` transcript.

## End-to-end pipeline

```
                 ┌──────────────── Record ────────────────┐
  mic ─────────► │ audio/capture.RecordingSession         │
  loopback ─────►│   start / pause / resume / stop        │
                 │   per-channel RMS / callback health    │
                 │ audio/io.save_session                  │
                 └────► recordings/<stem>_me.<audio>  ─┐
                        recordings/<stem>_them.<audio> ─┤
▼
                  ┌────────────── Transcribe ──────────────┐
   _me.<audio> ──►│ transcribe/pipeline.transcribe_call    │
   _them.<audio> ─►│  + engine (local|groq|nemotron|native)│
                  └────► list[Segment] (speaker = me/them) ─┐
                                                            │
   single audio ─► transcribe/pipeline.transcribe_room ────┤
                   │   + pyannote diarization                │
                  └────► list[Segment] (raw SPEAKER_xx) ─────┤
                                                            │
   chosen file ─► pick_audio_file → transcribe_imported_file│
                  │   copy to recordings/import_<ts>_me.ext │
                  │   transcribe_room(with_diarization=…)    ┤
                  │   • split when pyannote+GPU available   │
                  │   • plain transcript otherwise           │
                  └────► list[Segment] ──────────────────────┤
   chosen files ─► pick_audio_files → transcribe_imported_batch
                  │   copy each to recordings/<stem>_me.ext
                  │   transcribe_room(with_diarization=…) per file
                  │   auto-save each to output/<stem>.txt + .json
                  └────► meeting history (workspace untouched)
                                                            ▼
                  ┌──────────── Assign / Output ────────────┐
  Room: assign_speaker_ids + internal assign_me_them      │
  output.write_both ─► output/<stem>.txt + .json           │
                 (or draft wrapper after final-pass failure)
                 └──────────────────┬──────────────────────┘
                                    ├─► local meeting history
                                    │   list / search / reopen saved JSON
                                    │ explicit, optional
                                    ▼
                 ┌──────────── Meeting analysis ───────────┐
                 │ analysis/core + selected provider       │
                 │ OpenRouter | Groq | Cerebras | Custom   │
                 │ summary / decisions / tasks / questions │
                 │ / timestamped chapters                  │
                 └────► <stem>.summary.md + .analysis.json ┘
                                    │
                                    └─► grounded Q&A + timestamped evidence
```

Saved meetings are additionally exposed read-only to external AI assistants:
a local MCP server (`mcp/`; stdio JSON-RPC via `MeThemRecorder-mcp.exe` or
`python -m mcp`, registered into Claude Desktop/Cursor from Settings) can list,
search, and read `output/` — the surface never writes meeting artifacts.

## Core data model

`transcribe/types.Segment` is the single currency between stages:

```python
@dataclass
class Segment:
    start: float            # seconds from session t0
    end: float
    text: str
    speaker: Optional[str]  # None until diarization; one of me / them / unknown
    confidence: Optional[float]
    speaker_name: Optional[str]  # custom display name; None uses numbered fallback
    speaker_id: Optional[str]    # stable diarized voice: speaker_1, speaker_2, ...
    language: Optional[str]      # ISO 639-1 code detected/forced for the transcript
```

Engines emit `Segment`s with `speaker = None`; diarization/assignment sets it.
Downstream code is engine-agnostic because everything normalizes to `Segment`.
`speaker` remains the compatible `me`/`them` role key used by existing
processing. Room/import/Online-room diarization additionally assigns a stable `speaker_id`
to every distinct raw voice in first-appearance order. The UI renders localized
`Speaker 1`, `Speaker 2`, ... fallbacks and stores only an optional custom
`speaker_name`; saved human-readable output uses the numbered identity in
English when no custom name exists. This prevents third and later voices from
being visually collapsed into the shared internal `them` role.
When a saved meeting is reopened and written again, its existing display names
remain authoritative; the current meeting's ephemeral name is never inferred
from another meeting's segments.

## Three modes

| Mode | Input | Speaker split | Diarization |
|---|---|---|---|
| `call` | mic (`me`) + loopback (`them`) | By device channel — 100% accurate | Not needed |
| `room` | single mic | pyannote `SPEAKER_xx` → me/them | Required |
| `online` | mic (`me`) + loopback | mic stays `me`; loopback voices become `Speaker 1..N` | Required on loopback |

- **Call:** `transcribe_call` transcribes each source track independently and tags by
  source channel. No diarization.
- **Room:** `transcribe_room` transcribes, then runs pyannote and
  `merge.merge` the turns into segments. The caller maps raw `SPEAKER_xx`
  labels to stable first-appearance `speaker_N` identities before applying the
  compatible internal roles (first voice = `me`, rest = `them`). Raw labels are
  retained for compatibility, but user-facing names are edited per
  `speaker_id`; the old separate remap control is no longer shown.
  Before capture, Room exposes an ephemeral `Auto` / `maximum 2..10` speaker
  hint. The selected cap is frozen on that recording, passed as
  `max_speakers` to pyannote after Stop, and reused by Retry. The imported-file
  card exposes the same control when speaker splitting is enabled.
 - **Online room:** `transcribe_online` keeps the microphone as `me`, runs the
   Room diarization path on the system-audio track, and gives remote voices
   stable `speaker_N` identities. If separation fails, remote segments fall
   back to the compatible `them` role with a persistent warning. It uses the
   same Auto / maximum 2..10 hint and captures both tracks like Call mode.
   On the `nemotron` engine the routing differs: Room recordings fall back to
   the local WhisperX pipeline for the final (with a persistent
   `warn.nemotronRoomFallback` banner — the offline replay cannot split one
   mixed track into voices), while Online room keeps the Nemotron offline
   final with all remote voices combined under `them` (`remote_speakers_combined`
   provenance), matching exactly what its live draft already shows; the Ask
   choice offers keep-quick, the offline final, or Improve.
   On the `native` offline engine both modes keep the ordinary merge shape
   above: Room transcribes the mixed track with the native ASR and fuses the
   pyannote turns, and Online room diarizes the loopback track as usual;
   because the engine is final-only, Stop always runs that merge pass (the
   Groq + Room shape).
  `transcribe_room(with_diarization=False)` skips pyannote entirely and emits a
  plain transcript with `speaker=None` segments; the "Transcribe a chosen audio
  file" importer (`pick_audio_file` + `transcribe_imported_file`) uses this so a
  single file transcribes on any engine/device — including a Groq/Call setup with
  no local models — and reports `diarization_available` so the UI only offers a
  speaker split when pyannote and a non-CPU runtime are present. The chosen file
  is copied into `recordings/import_<unix_ts>_me.<ext>` so retry, save, and
  cleanup stay compatible with the normal recording flow. The no-split choice
  itself remains in-memory only (`_last_with_diarization`); the compatible JSON
  schema persists only the resulting optional `speaker_id` per segment.
  **Batch transcription** (`pick_audio_files` + `transcribe_imported_batch`)
  extends the same importer to many files at once. It runs as its own
  background job that never touches the current workspace: every file is copied
  to `recordings/<stem>_me.<ext>` and transcribed through the identical Room
  path (same engine readiness checks, glossary, pooled local engine, and
  pyannote fallback), then auto-saved directly to `output/<stem>.txt/.json`
  under a stem derived from the sanitized source filename (deduplicated against
  existing meetings). Results appear in meeting history immediately; a failing
  file is isolated and the batch continues; `cancel_batch` (or closing the app)
  stops after the current file with already-saved results intact. Progress is
  published as `batch` / `batch_progress` events, and the batch is exclusive
  with recording and ordinary transcription (they share the engine pool).

## Engines and model responsibility

| Engine | Key | Notes |
|---|---|---|
| WhisperX (local) | `local` | Offline; source runs use the corrected in-process aligned diarization path. Installed builds reuse Local Runtime v3's existing `transcribe` + `diarize(max_speakers)` methods and merge by timestamp, avoiding a runtime rebuild; CPU runtime is Call-only. |
| Groq API | `groq` | Cloud; audio leaves the machine; VAD-based chunking in `groq_engine.py`; each upload reports an indeterminate in-flight stage |
| Nemotron (fast local) | `nemotron` | The native streaming model as a full engine: instant live draft plus a faster-than-realtime offline final (`transcribe/offline.py` replays the saved tracks through `StreamingCoordinator` at `context_right=13`, capability-gated on the installed Live Runtime's `offline-context` support); no glossary on this path — Improve owns glossaries; Room falls back to the `local` pipeline and imports transcribe as plain text. |
| Parakeet/GigaAM (native offline) | `native` | Final-only offline native runtime (Parakeet TDT 0.6B v2/v3, Parakeet 110M, GigaAM v3 e2e-RNNT): no live pass. Call transcribes each saved track offline without Torch or a Whisper model; Room/Online pair the same native ASR with the pyannote merge (the Groq + Room shape, so they still need the Local Runtime + pyannote bundle); imports run through the same Room pipeline (split when pyannote and a GPU runtime are present, plain text otherwise). Single-language models always receive their own language, v3 takes the app language when supported, and GigaAM spans are chunked. |

The engine is not chosen separately: the sidebar offers one **Type** segment
(Local/Cloud) and one grouped **Model** dropdown, and the picked model
determines the engine through the atomic `set_engine(engine, model)` bridge
call. Local lists the WhisperX sizes (chunked live or off), the Nemotron
quants (always streaming), and the final-only Parakeet/GigaAM offline models
(live off); Cloud lists Groq (chunked live or off). Each local
engine's live responsibility is fixed: WhisperX and Groq can only run chunked
live or stay off, while a Nemotron quant always streams. The persisted
`local_engine` key remembers the last local engine so the Type toggle restores
Whisper, Nemotron, or the native offline engine after a Cloud session. Settings load normalizes the
coupling (`nemotron` forces `live_transcription=True` + `method="streaming"`;
`native` forces live off + `method="chunked"` and records
`local_engine="native"`; `local`/`groq` coerce `streaming` to `chunked`), and
the bridge enforces it at the one point state can change:
`set_live_transcription_method("streaming")` off Nemotron is refused with
`error.streamingNotSupported`, and `set_live_transcription` is a no-op there.
A model that declares exactly one language is badged in the dropdown; a
missing model carries a download arrow.

The pipeline engines are created via `transcribe/pipeline._create_engine` and share the
`engine.transcribe(path, params, progress=...)` interface. In an installed
build, `LocalRuntimeEngine` preserves that interface over a versioned JSON-lines
protocol to `MeThemLocalRuntime.exe`; live arrays travel through short-lived
`.npy` files, while source-audio paths and progress events travel directly.
The persistent worker keeps the selected WhisperX engine hot for ordinary
Call work. Full source operations bound auxiliary GPU lifetime: source runs
drop cached alignment models and collect unused Torch CUDA blocks before and
after each serialized engine pass while retaining the CTranslate2 ASR model;
installed Room/Online diarization terminates the backward-compatible Local
Runtime v3 worker afterward because that published protocol cannot selectively
release its process-cached pyannote model. The next local operation starts a
clean worker. Its client uses a bounded five-minute no-response wait and
terminates protocol-desynchronized workers before a later request can reuse
them. Installed Local + Room and Groq + Room send the local diarization pass
through that worker. A diarization
failure preserves the plain transcript, publishes a persistent localized
warning, and never masquerades as a successful one-speaker split. The immutable
`cu121-v1` runtime was
published before the optional glossary field existed, so optional request
fields are sent only when the selected runtime manifest advertises the matching
capability. This preserves its original wire shape across app reinstalls.

  Before capture, the bridge verifies the optional runtime, selected local
  Whisper model, and (for Room/Online room) managed pyannote bundle. A missing installed-build
dependency returns a structured setup plan with the exact component list and
combined sizes; the frontend opens the same consent dialog on first launch,
Local/Room selection, or Start. **Later** on first launch explicitly persists
Call + Groq and discloses its network/API-key/audio-upload requirements. Nothing
silently downloads gigabytes. Runtime and model downloads use atomic,
size-validated manifests, and every consumer uses the same app-owned cache.
App-produced Ogg Opus, FLAC, and PCM WAV files are decoded in-process with
`soundfile`, not through WhisperX's external-`ffmpeg` helper, so the installed
executable has no system `ffmpeg.exe` prerequisite. The persisted
`recording_audio_format` setting defaults to compact Opus; FLAC provides
lossless compression and WAV remains the compatibility choice. Publication is
atomic (`.part` → final path), and history/retry scans accept mixed old/new formats.
An already downloaded active Whisper model is prewarmed at startup (and after
selection/download) — except in the one configuration that provably never
uses it (Call/Online + streaming live + installed native components + a
post-Stop action that keeps the quick transcript), where warming would only
pit WhisperX against the native sidecar for VRAM and a later Improve loads
on demand; settings changes that exit that configuration warm again; both Call and Room final paths use that pooled instance,
including recordings made with live transcription disabled.
Before each local inference, the pooled engine keeps its tokenizer only when it
matches the same explicitly forced language. A language change discards that
small tokenizer so WhisperX can rebuild it without reloading the model; Auto
mode starts fresh for each independent input so one channel or live window does
not pin the language of the next one.

Call/Online-room live transcription follows the selected model: WhisperX and
Groq are Off or Periodic chunks (both user-selectable), while a Nemotron quant
always streams. Periodic chunks retain the existing cached
WhisperX/Groq worker and configurable window size; each channel's window is
resampled from that channel's own capture rate and carries its own timeline
offset, because WASAPI loopback runs at the system mix format (often 44.1 kHz)
on an independently started clock. Streaming uses the separate
`MeThemLiveRuntime.exe` sidecar (`transcribe.cpp`) with one loaded Nemotron GGUF
model and two decoder states: microphone is always `me`, loopback is always
`them`. The coordinator resamples each channel to 16 kHz PCM16, feeds about
320 ms at a time, and publishes only newly committed segments plus one mutable
 tail per channel. Durable lines flush at sentence punctuation or a real
 pause — including a deeper 1.4 s pause that releases the single-word replies
 typical of the local caller within ~2 s instead of stranding them in the
 gray tail — and each line starts at the onset of its own voiced run, so
 sparse microphone turns sort at the drawer's live bottom rather than at a
 stale previous-segment timestamp; the four-updates-per-second emit budget is
 per stream, so the always-first microphone feeds cannot starve loopback
 updates, and no-op updates (nothing newly committed, tail unchanged) are
 not sent. A generation number prevents late native events from changing
 a later recording. The sidecar uses an eager generic stable-prefix policy and
sets Nemotron's native right-context `R` to zero, rather than the previous
240-ms lookahead. It compares the last three raw `full_text` hypotheses and
publishes their common complete-word prefix as append-only committed text,
leaving only the newest tail replaceable. This supplements native segment
boundaries during continuous speech; finalization remains authoritative for the
saved transcript. The owning worker immediately drains the next available
capture snapshot after each feed and sleeps only 10 ms while audio is arriving
(100 ms when idle); the previous unconditional 100-ms poll could make Q8 lose
real time even when native inference itself was faster than the 320-ms window.
That budget has little headroom: a Call feeds two streams at real time through
sequential synchronous round-trips to the sidecar, so the live drawer depends on
the model actually running on the GPU. The runtime resolves `backend="auto"`
itself, so the coordinator keeps what `load_model` reported and the worker logs
it with the power state and whether a warmed local engine is still resident —
three facts that separate a throughput problem from a device-selection one
(the CPU path is slower than real time on this hardware, and a resident
WhisperX engine holds memory the live model needs). The coordinator also
reports how much speech has been fed without text coming back — a duration of
voiced audio, so a quiet channel can never accumulate a fake backlog — which
the worker publishes for the UI; a live view that has stopped being live is now
stated rather than inferred from text that quietly recedes. Because of that
memory competition, leaving the local engine releases its pooled WhisperX
instance instead of keeping it resident for the whole session, and says so,
since the next local transcription will pay a cold load.
The same coordinator powers the `nemotron` engine's post-Stop offline final
(`transcribe/offline.py.decode_recording`): a dedicated worker loads each saved
track as 16 kHz mono (`audio.io.load_audio_mono`), feeds it through a fresh
coordinator faster than real time in 1-second chunks, and finalizes — replaying
the identical segmentation/timestamping/me-them-pairing code rather than a
second ASR implementation. The replay starts the streams with
`context_right=13` (Nemotron's trained maximum right-context: −5…−7 pp WER and
a faster decode versus the live R=0) only when the installed Live Runtime
manifest advertises the `offline-context` capability (protocol unchanged at
1 — the optional field is omitted otherwise, so a preserved older runtime
still decodes, degraded at R=0); failures surface as one
`OfflineDecodeError` contract with the quick transcript kept usable and
source audio retained for retry.

The same native sidecar is the final-only `native` engine's runtime: the
livefix3 release (`transcribe-cpp-0.2.3-63a44d9-protocol-1-livefix3`)
advertises the additive `offline` capability and exposes
`offline_begin`/`offline_feed`/`offline_run`, which buffer one 16 kHz mono
track and return full text plus timestamped segments. `NativeOfflineEngine`
uses them for Parakeet/GigaAM — Call decodes each saved channel without Torch
or a Whisper model, Room/Online reuse the pyannote merge, GigaAM audio is split
at silence into `chunk_seconds`-bounded spans while unchunked Parakeets are
split by the same helper at a 120-second cap (a single multi-minute span asks
Vulkan for gigabytes of device memory and kills the worker), the sidecar caps
the buffer at
four hours, and the client scales the run timeout to the buffered duration, so
a long CPU decode cannot trip the shared 30-second response limit.

Stop freezes capture and the timer, performs the last live drain/finalize, saves
the uninterrupted source tracks, and commits the resulting text as a normal
`quality=quick` transcript. `post_stop_transcription` then either asks the user,
keeps that result, or automatically runs the existing full-source
WhisperX/Groq pipeline. Its default is method- and engine-aware: the `"auto"`
sentinel resolves to `keep_quick` when the live method is streaming (the native draft is
already a complete transcript, so the same recording is not transcribed a
second time by default), to `ask` for chunked, to the internal
`nemotron_final` action on the `nemotron` engine (the offline replay that
spawns the same coordinator's decode), and to `native_final` on the final-only
`native` engine, which has no live draft to keep and always runs its offline
pass. Either offline final rewrites segments as `quality="final"`,
`method="offline"` with the quant's `model_id`; failure or cancel leaves any
quick transcript usable and keeps the source audio. Explicit choices and the
`auto_improve` migration value pass through unchanged (a `nemotron` + Room
recording routes `auto_improve`/`nemotron_final` through the local WhisperX
pipeline fallback regardless). A later **Improve** action offers no glossary, the current
meeting glossary, or a selected template, plus supported final diarization; it
can re-run WhisperX or Groq that way, or replay a downloaded Nemotron quant
offline (committing `quality="improved"`, `method="offline"`; the replay cannot
apply a glossary or diarize, so the dialog disables both — Call/Online keep
their channel split, while a Room meeting cannot regain its speaker
identities). The quick transcript stays usable until improvement succeeds. A live-runtime error
or timeout never promotes partial text to Quick: the ordinary full-source pass
runs and the partial segments remain only as a recovery draft. The engine pool
continues to serialize Periodic-chunk inference against its final pass; the
native Live Runtime is independently terminated on a two-second Stop timeout.
If source persistence fails, Stop instead enters `save_error`: the already
stopped `RecordingSession`, captured chunks, and live-finalization metadata stay
owned by the backend. Retry repeats only the atomic source write; Quick/final
transcription remains blocked until every required track is saved.

Groq VAD calculates adaptive thresholds in 60-second analysis windows using a
robust RMS percentile, so a clipped click cannot hide quiet speech across a
long meeting. Detected spans are kept on their real timeline and grouped into
continuous upload windows of at most 600 seconds; only a speech span that
itself crosses a boundary uses the configured 2-second overlap. Frame RMS is
calculated in a vectorized pass; chunk plans retain zero-copy views and each
window is normalized only immediately before upload, bounding extra memory to
one upload window.
Before each cloud upload (including a retry after a previous completed chunk),
the engine emits a coarse transcription stage. The frontend clears the old
numeric percentage and shows an indeterminate pulse until that request
finishes, so a long in-flight chunk cannot look like a frozen 15%.

All inference audio passes through the shared preprocessor: mono conversion,
anti-aliased soxr HQ resampling when available, and robust 99.9th-percentile
normalization with a 30 dB gain cap. Frozen runtimes without soxr use the
legacy linear-resampling fallback, which uses interpolation rather than unsafe
stride decimation; source-audio persistence keeps its separate deterministic
linear int16 conversion.

Live windows take a rolling-context snippet from previously finalized segments,
combined with the glossary prompt via `transcribe/glossary.combine_prompt`. This
improves cross-window coherency without additional VRAM cost; the post-stop
full-source pass remains glossary-only. WhisperX receives that optional context
through its per-call `TranscriptionOptions`, because the installed pipeline
does not accept `initial_prompt` as a public `transcribe` keyword.

Named glossary templates add two routes around that prompt boundary. Applying a
template before recording or import copies its structured canonical terms and
variants into the meeting glossary, so every existing transcription path sees
the same bounded prompt. Applying one after transcription performs a
deterministic, offline canonical-spelling rewrite on a deep copy of the current
segments, previews the changes, and supports one-level Undo. A committed rewrite
bumps the transcript content generation, clears in-memory analysis/Q&A, marks the
transcript dirty, and removes stale saved analysis sidecars on the next transcript
save. Re-transcription uses retained source audio and the ordinary full-pass
pipeline; it never creates a second transcription implementation.

During a retry or template-driven re-transcription, the frontend leaves the
frozen capture timer alone: the recorder readout and the result passport both
render the selected meeting's own duration (the `displayDuration` store), so a
capture time from an earlier recording is never presented as current work. The
final transcription `done` event carries the new maximum segment end timestamp,
which replaces the old meeting duration in the result passport after success.

## Capture health and automatic output

In Call and Online room modes, `loopback_auto` resolves the current default Windows loopback
again immediately before recording starts. `CapturedStream` tracks per-block
RMS and a session peak while capture callbacks append chunks. The bridge turns
that metadata into `channel_health` events without rescanning the recorded source audio.
High-volume `Chunk` records use slots and keep only timing, samples, and RMS;
device/rate metadata remains once on the owning `CapturedStream`.
The callback and health monitor share that stream's lock, so live snapshots do
not race with chunk appends.
No callbacks for 3 seconds is `missing`; 15 seconds below -50 dBFS is `silent`.
These states warn the user but never stop recording or automatic transcription.
At Stop, a non-empty channel whose compact captured timeline is over 60 seconds
shorter than the pause-adjusted session gets another localized warning with the
approximate missing duration. A recovered callback stream remains compact, so
the app reports the amount without pretending to know whether the gap was in
the middle or at the end.
The persistent warning is a list of message-key payloads (one per affected
channel); an empty list is normalized to the absence sentinel before it crosses
the bridge, preventing a blank warning banner.
Before the final Call/Online ASR pass, each raw channel is checked without peak
normalization. Digital silence and very low room tone skip Whisper/diarization
to avoid hallucinated speakers, while the -50 dBFS boundary, short files, and a
final partial analysis window preserve quiet or closing speech. An Auto-language
Improve pass can reuse a concrete Russian Quick-draft hint; distinct non-Russian
Cyrillic markers leave language detection automatic.

## Threading model (important)

`gui/host.py` starts the `pywebview` event loop; `app.py` is a thin entry that
calls `gui.host.run()`. Model download/prewarm, transcription, optional
provider analysis, and transcript Q&A run in separate **daemon worker threads**.
Workers never touch
the DOM; they post events (`status` / `progress` / `error` / `done`,
`analysis_*`, and `question_*`) onto `self._events`,
which the frontend drains via `api.poll()` (a ~120 ms timer loop in
`frontend/src/lib/bridge.js`).

Recording start has one non-blocking backend admission lock, and the frontend
shares one in-flight Start promise across button, Space-key, and global-hotkey
intents. Two bridge threads therefore cannot both pass the pre-session readiness
checks and create competing `RecordingSession` / native-streaming coordinators.

`gui/tray.py` runs the Windows notification icon through pystray's detached
message loop. The frontend supplies localized Open/Exit menu labels after its
locale is initialized. × or Alt+F4 hides the pywebview window and its taskbar
button while capture and background workers continue; tray Open restores it.
Only tray Exit performs the existing safe `prepare_close` sequence and destroys
the window; if a frozen recording still cannot be persisted, that sequence
restores the window instead of exiting. `gui.host` also owns a WinAPI
`HotkeyManager` for configurable global start/stop shortcuts; it dispatches
browser events to the main window and updates the tray tooltip as recording
state changes. A tray startup failure keeps the normal close-and-exit fallback.

Transcription is exclusive with other transcription, but meeting analysis and
transcript Q&A run as **background jobs** that do not block recording, meeting
browsing, or a subsequent transcription: they are pure HTTP requests to the
analysis provider and share no audio/engine resource with capture or inference.
Each job snapshots its transcript, meeting stem, and a content generation token
(`self._content_gen`) at start. The content generation is bumped only when the
current transcript's *content* changes — a new recording, a fresh transcription,
a speaker remap, or deleting the current meeting — and deliberately NOT when
merely opening another saved meeting. On completion a job publishes live when the
user is still on the same transcript (same stem, same content generation, not
recording/transcribing); this includes browsing away to another meeting and back.
With `auto_save_analysis` (default on) a completed summary is written to the
meeting's analysis sidecars immediately, while the user is looking at it; the
manual Save stays as an idempotent overwrite. A job whose transcript the user has left persists its analysis to the original
meeting's saved transcript (`<stem>.analysis.json` + `.summary.md`, only when that
transcript is saved) and emits a `status.analysisAutosaved` notice, while a stale
Q&A result is dropped. Loading a meeting whose summary is still generating shows
that running state instead of an idle "create summary" button. Configuration
mutations (mode/model/language/devices/credentials) remain rejected while
any job runs. A second analysis or question still waits for the first. Each
worker releases its state into `ready` or `error`; a failed transcription keeps
its source inputs for retry. A monotonic generation token (`self._gen`)
additionally prevents stale transcription events or output writes from leaking
into a newer recording. An active transcription can be cancelled from the
right-sidebar stage panel: the bridge marks its generation stale immediately,
restores the pre-run transcript and meeting context synchronously, and lets
any uncancellable WhisperX or cloud request finish silently in the background.
The source audio remains available for another attempt. The
explicit New-recording UI action clears the previous timer, channel health,
warning, transcript, analysis, Q&A, and current-meeting flags without deleting
files. The idle Recorder's ephemeral glossary, `them_name`, and `meeting_title`
survive the start of a recording or imported-file transcription so that
transcription can use them. The title and interlocutor name are editable in the
right sidebar while idle, recording, or paused — `set_meeting_title` and
`set_them_name` are meeting context, so they are accepted during capture and
the name applies to the final transcript. At Stop the frontend hides the
fields, freezing the meeting's meta (later edits happen in the meeting
history); the pending title is persisted with the transcript when it is
actually saved (`_auto_save_transcript` / `save_outputs`), so a meeting named
before or during recording keeps its name in history. Live-draft labels use the
interlocutor name frozen at recording start (`liveThemName`), so typing a new
name mid-call never rewrites already-shown lines. Successful final
transcription freezes display names on that meeting and — once the transcript
is actually saved — clears the pending context through a `meeting_context`
event (now carrying `meeting_title` too); with auto-save disabled the pending
title deliberately survives for the manual Save. Loading another
meeting also clears it, so a new workspace cannot inherit terms, titles, or
display names.

An **open saved meeting** is the one exception to "pending context":
`load_meeting` records `_loaded_stem` and prefills the `meeting_context` event
(`loaded: True`, the resolved `mode`, the saved title, and the frozen Call-mode
"them" name), so the sidebar edits that meeting's persisted values — the title
via `save_meeting_title`, the "them" name by rewriting the role segments and
resaving the transcript — until any new capture, import, or deletion clears the
open meeting. History and the workspace therefore stay consistent: renaming an
opened meeting from the sidebar behaves like `rename_meeting` plus a speaker
rename.
Once capture starts
successfully, the backend also clears its previous retryable-source handle
before publishing the new session state.

Stopping has a separate admission gate. The frontend immediately mirrors the
first Stop intent as `saving`, and the backend publishes the same state before
it freezes `RecordingSession`, closes capture devices, waits for the final live
drain, or starts source-audio I/O. The authoritative timer is frozen at that transition.
Repeated Stop calls are idempotent until persistence finishes. This prevents
continued capture during a slow live drain and prevents one long in-memory
session from being written and transcribed multiple times. A failed write keeps
any track that already completed its atomic replace, emits `save_error`, and
retains the frozen session for another Stop/Retry attempt. Start, import,
history replacement, and configuration stay locked while that owner exists;
normal titlebar/native/tray exit is refused if its final retry still fails, so
ordinary shutdown cannot discard the only remaining RAM copy.

Analysis and Q&A are local-first by default: no transcript leaves the machine
until the user explicitly starts an optional action. `analysis/core.py` formats
speaker turns with timestamps, splits long input at segment boundaries, owns the
prompts and schemas, validates results, and consolidates multi-part output.
`analysis/openrouter.py` and `analysis/custom_api.py` select the transport.
Both first request strict `json_schema`; an explicit incompatibility or invalid
result gets one non-identical plain-JSON compatibility attempt. OpenRouter keeps
its catalogue, pricing, privacy policy, and `provider` routing fields; Custom API
uses only OpenAI-compatible `/models` and `/chat/completions` payloads. The
random `openrouter/free` router remains the OpenRouter default; the user may
instead select one model returned by a Custom API. Q&A uses
the transcript as its only factual source, returns timestamped evidence, keeps
up to 50 UI entries, and sends only the last six exchanges as follow-up context.

Live-draft Q&A: while a Call/Online recording is live, the drawer composer
snapshots `_live_segments` and answers through the same transport; entries are
marked `draft: true` and published as `live_question_*` events. At Stop,
`_start_transcription` adopts the live thread into the workspace question
history (`_adopt_live_questions`), so it appears in the Questions tab and is
persisted. Q&A chat is persisted with the meeting as `<stem>.qa.json`
(`output.write_qa_history` / `load_qa_history`), restored on load via the
`question_restore` event, and deleted with the meeting; unlike analysis it
survives transcript content changes because it is a chat log. History lists
`has_qa` alongside `has_analysis`.

Before analysis, the bridge no longer surfaces a preflight estimate to the
Summary tab — `get_analysis_estimate` remains on the bridge, but the UI shows
real provider usage after a run instead. The analysis path is model-aware: the
bridge resolves the selected OpenRouter model's context length from the cached
catalogue and caps each transcript chunk at `context // 2` characters, bounded
to a 24,000-character floor and a 128,000-character ceiling (Custom APIs and
the random free router keep the 24k default), and the HTTP timeout scales with
prompt size so the largest chunks finish. Summary generation streams: each
part request reads the provider's SSE stream under a 90-second per-read
silence guard (no total cap), Cancel is honored between lines, and the bridge
relays throttled `analysis_phase` events so the Summary tab shows the live
phase. Every summary HTTP pass — parts,
merge, adaptive retries — is captured by a usage accumulator in
`analysis/core.py`; when the provider reported usage on at least one pass, the
result carries `usage = {prompt_tokens, completion_tokens, total_tokens,
requests, cost_usd?}`, where `cost_usd` survives only when every counted pass
reported one. Provider queues, tokenizers, and automatic retries make any
pre-run number a guess, which is why the honest numbers come from the run
itself.

If the user closes the window or chooses Tray → Exit while analysis or Q&A is
running, the frontend shows an explicit choice: keep working, exit immediately,
or wait for the current job to finish and save. The wait path marks shutdown
before joining active worker(s) for a bounded 120 seconds; a completed analysis
is persisted to the meeting's analysis files even though the window is closing,
while a Q&A answer is joined and discarded rather than written as analysis.
Exit-now remains an explicit opt-out and may abandon the provider request. The
window's × hides to the tray when the tray is available, so ordinary closing does
not trigger this choice or stop background work.

Saved-meeting history is filesystem-backed and local. `output/*.json` remains
the source of truth; `output.list_saved_meetings` derives compact metadata,
including unique recorded speaker names, and skips malformed files, while
`load_saved_meeting` validates the exact stem and reconstructs `Segment` objects
plus optional saved analysis. The frontend searches title, date, transcript text,
and speakers. Draft wrappers remain compatible with legacy segment arrays and
are marked in the loaded UI. `output.export_markdown` writes an explicit
`<stem>.export.md` workspace export. A current workspace export receives the
fresh in-memory analysis so its summary is included even before separate
analysis files are saved; history-only exports use saved analysis. Cleanup
removes the sidecar with the meeting. Loading is rejected during recording or
processing and does not alter the existing output schemas.
The history copy action loads that validated file on the Python side, formats
the full timestamped transcript, and writes it directly to the Windows clipboard
without sending long transcript text over the JS bridge.

OpenRouter requests use `data_collection=deny` by default. Because some free
endpoints may train on or retain prompts, they remain unavailable until the
user explicitly enables data collection in the app and permits free-model
training in the OpenRouter account privacy settings. The app never relaxes this
policy silently, never switches to a paid model automatically, and maps a
matching provider rejection to a dedicated localized explanation. Temporary
transport failures retain their bounded retry loop. Received-but-invalid model
results use at most three distinct attempts: truncated output gets one larger
output budget, incompatible strict structured output falls back to schema-guided
plain JSON, and a final retry is explicitly compact. A second truncated response
fails immediately instead of repeating the same request. Permanent key,
privacy-policy, and other client errors also fail immediately.

The settings bridge fetches OpenRouter's current model catalogue and exposes
all current models that accept text and return text-only results. Free and paid
models are marked separately, structured-output capability and context size are
preserved for UI sorting, and paid entries include the current input/output
price per million tokens. The `openrouter/free` random router remains the
default, and manual model IDs remain available if catalogue loading fails or a
model is not listed. Selecting a paid model requires explicit UI confirmation.
For Custom API, activation requires one successful `GET <base>/models` response
with at least one `{id}`; the optional key is sent as `Authorization: Bearer`.
Both HTTP and HTTPS are accepted so localhost works; requests to loopback
hosts bypass the system proxy (a machine-wide VPN proxy would otherwise route
`127.0.0.1` through itself and drop it), while remote hosts keep the system
proxy. Remote hosts see that proxy because the startup bootstrap
(`system_proxy.py`) mirrors the Windows WinINET settings into the process
environment; without it Python's registry fallback is skipped whenever
`NO_PROXY` is set, and VPN users go direct. Switching providers retains
both configurations, and a previously saved Custom model remains visible while
its server is temporarily offline.

The backend recording timer comes from `RecordingSession.elapsed()` rather than
a browser wall clock. Pause intervals therefore do not advance it. Source-audio
storage usage is rescanned after each save/delete and sent as a `storage` event;
cleanup is restricted to direct WAV/FLAC/Opus files and is unavailable while busy.

The Svelte frontend is single-threaded; all state crosses the pywebview bridge
one way (calls go `api.<method>()`, events come back via `poll()`). Startup waits
for `pywebviewready` before reading persisted state. The plain-browser fake API
is Vite-dev-only and is compiled out of the desktop production bundle.

### Localization (i18n)

The backend is locale-agnostic: it never translates. Every user-facing event
(`status` / `warn` / `error` / `capture_warning`) and method-error return carries
a locale-agnostic `{key, params}` message payload built by `_msg()`. The
frontend owns all translation: `frontend/src/lib/i18n/` is the single source of
truth (one dictionary per supported locale plus `translate` / `translatePlural` /
`translateMsg` helpers), and `frontend/src/lib/i18n.svelte.js` exposes derived
translator stores consumed as `$t` / `$nt` / `$msg`. Persistent event payloads
remain untranslated in frontend state and are resolved only during component
rendering, so an active status, warning, or error follows runtime locale changes.
The active locale is `ui_language` (from `settings.json`; `"en"` whenever no explicit
preference exists, including a migrated pre-key file) and is surfaced in
`get_initial_state()["ui_language"]`, switched at runtime via the Settings
language selector through `WebApi.set_ui_language`; the same 15-value allowlist
is shared by settings validation and the bridge. `mode` / `engine` are
exchanged as keys and device lists as `[{name, automatic}]` so the frontend
renders them through the same dictionary. Credential verification results and
known provider errors follow the same key-payload contract; provider/model IDs
remain locale-neutral and acquire friendly labels only in the frontend.

## Runtime layout and Windows delivery

Source runs use the repository root for resources and writable data. Frozen
releases split those concerns: the small PyInstaller application `_internal`
tree contains the compiled frontend, icon, Python runtime, audio stack, Groq,
analysis features, and the bundled starter `templates.json`. The writable
`templates.json` under the user data root becomes authoritative once created;
an optional `templates.local.json` overlays same-named shared entries without
mutating or leaking into the shared store. Torch/CUDA/WhisperX/pyannote live in independently
versioned Local Runtime archives, installed only after consent under
`%LOCALAPPDATA%/MeThemRecorder/runtime/<runtime>`. A schema-v2 release index can
split that archive into ordered assets below GitHub's per-file limit and attach
HTTPS mirrors. Parts resume and verify separately, are exposed to Zstandard as
one input stream, and are deleted after a successful install or any terminal
verification/extraction failure; only an interruption while reading an active
response keeps resumable partials, while terminal download failures clean them;
multipart metadata keeps `assets` authoritative
without naming the temporary unsplit archive; the legacy single `.tar.zst`
release remains supported. Settings,
credentials, logs, source recordings, saved meetings, and downloaded model
caches live beside it under `%LOCALAPPDATA%/MeThemRecorder`. The
`ME_THEM_DATA_DIR` override exists for portable diagnostics and frozen smoke
tests. Startup migration copies only missing legacy settings, credentials, and
saved-meeting files; it never overwrites current data or synchronously copies
multi-gigabyte source-audio/model directories.

`BuildRelease.cmd` is the canonical no-options app-release entry point. It runs
frontend build → pytest → Windows version metadata → lightweight PyInstaller
bundle → base smoke → Inno Setup → isolated install/smoke/uninstall → SHA-256,
while reusing the published immutable Local Runtime. `BuildRuntime.cmd` owns the
rare full runtime build: it freezes the CUDA `cu121-v3` worker from the main
environment, creates a separate CPU venv with CPU Torch wheels, freezes and
smokes both workers, then prepares both archives and indexes for one
`local-runtime-v3` release. The superseded V2 worker is not selected by newer
app builds; the `cu121-v1` runtime remains a compatible fallback without the
optional live prompt.
The smoke installation uses a separate AppId and data root, so it cannot replace
the developer's normal installation or user data. Diagnostic skip flags remain
available only when calling the PowerShell implementation directly and are
recorded in the manifest.
The base installer deliberately excludes the several-GiB Torch/CUDA stack, so
ordinary app updates stay small and users choosing Groq never download it. The
CUDA and CPU runtime indexes and their parts are published together once under
the stable `LOCAL_RUNTIME_RELEASE_TAG` and survive app upgrades.
`settings.local_device` accepts `auto`, `cuda`, or `cpu`; Auto detects NVIDIA
from the Windows PCI registry first (including Optimus laptops), then uses the
display-device API as a fallback. Installed versions prefer a matching device
and retain an older compatible variant as a fallback. CPU uses CTranslate2 /
WhisperX int8 and blocks Room/Online room modes because this release requires a GPU for
pyannote speaker separation. Protocol capabilities gate optional request
  fields, and a protocol/runtime change still requires a new immutable version.
The optional native streaming stack is independent again: the protocol-pinned
runtime is installed under `live-runtimes/<LIVE_RUNTIME_VERSION>/`, while each
catalogued GGUF plus its completion marker lives under `models/live/`. Runtime
ZIP and model downloads are explicit, resumable where applicable, size/SHA-256
verified, and atomically published. `BuildLiveRuntime.cmd` builds the pinned
transcribe.cpp CPU+Vulkan sidecar and prepares its release archive/index; it is
not part of the ordinary app or Torch Local Runtime build. During a recording,
the coordinator exposes both native tentative text and any unpunctuated committed
prefix as one replaceable live tail. The buffered prefix stays beside the newest
tentative suffix, so it cannot vanish before a sentence, pause, or finalization
flush turns it into a durable transcript segment. The live drawer therefore
remains visible even when the native model emits no separate tentative hypothesis.
Inno installs per-user under `%LOCALAPPDATA%/Programs/MeThemRecorder`, registers
Start-menu/uninstall integration, always shows the destination selection and
Ready-page path, and leaves the separate data root intact.

Installed releases also have an explicit, user-approved update path. A daemon
check queries the public binary-only GitHub Releases repository at most once per
24 hours (or on demand), selects a newer compatible SemVer release, and exposes
one locale-neutral `update` state through the bridge. The full Setup downloads
to `%LOCALAPPDATA%/MeThemRecorder/updates` with resumable HTTP Range requests.
Only an active response-read interruption preserves the `.part` file for retry;
terminal HTTP, space, size, checksum, redirect, and filesystem errors clean it.
The updater validates the advertised size and GitHub SHA-256 digest (falling
back to the published `SHA256SUMS.txt`) before Inno Setup can run. Installation
is blocked during recording or processing; `/UPDATEFROMAPP=1` performs a silent
in-place upgrade and relaunches the application. Source/dev runs never check the
network, and the separate writable data root survives the upgrade unchanged.

## Known limitations

- **Clock drift:** mic and loopback are independent clocks; drift up to ~50 ms
  per hour, compensated via chunk timestamps (not perfect).
- **Bluetooth HFP:** hands-free headsets expose no loopback; the GUI warns.
- **Loudspeaker echo in Streaming live:** loopback bleed into the microphone
  above the voice RMS floor keeps the `me` channel's pause detection from
  firing, so short local replies lag again until the channel's next utterance
  and segment ends stretch with the echo. Headphones (or OS echo
  cancellation) keep the streaming drawer responsive; an adaptive threshold
  fix is gated behind the hardware audit.
- **Groq overlap:** a 2 s overlap is used when a continuous speech span crosses
  a 600 s boundary; seam duplicates are removed heuristically by
  `_dedupe_overlap` (not perfect).
- **Live transcription is Call/Online-room only:** channel identity supplies the
  immediate `Me`/`Them` split. Online quick text combines all remote voices as
  `Them`; Room still needs post-Stop pyannote because the native model does not
  diarize. Japanese and Chinese streaming choices are visibly beta. The native
  Live Runtime is published under the immutable `live-runtime-v1` release tag;
  the app verifies its SHA-256 index before install.

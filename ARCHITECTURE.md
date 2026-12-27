# ARCHITECTURE.md

How Me/Them Recorder turns audio into a `me/them` transcript.

Per-field contracts live in [`BACKEND.md`](./BACKEND.md) (processing,
settings, runtimes) and [`FRONTEND.md`](./FRONTEND.md) (bridge, UI). This
file owns the end-to-end flow, the data model, mode/engine responsibility,
the threading model, and Windows delivery — it states each once and points
at the deeper doc instead of repeating it.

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
  chosen file ─► pick_audio_files → transcribe_imported_file│
                  │   copy to recordings/import_<ts>_me.ext │
                  │   transcribe_room(with_diarization=…)    ┤
                  │   • split when pyannote+GPU available   │
                  │   • plain transcript otherwise           │
                  └────► list[Segment] ──────────────────────┤
   chosen files ─► pick_audio_files → transcribe_imported_batch
                  │   freeze engine/model/language/glossary/names/audio
                  │   copy each to recordings/<stem>_me.ext
                  │   transcribe_room(with_diarization=…) per file
                  │   auto-apply frozen canonical glossary variants
                  │   auto-save each to output/<stem>.txt + .json + .meta.json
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
                 │ title / summary / decisions / tasks     │
                 │ / questions / timestamped chapters      │
                  └────► <stem>.summary.md + .analysis.json ┘
                                     │
                                     └─► grounded Q&A + timestamped evidence
```

A completed summary also carries a generated title; the bridge adopts it for a
meeting that still has no user-set title (ANA-009).

Saved meetings are additionally exposed read-only to external AI assistants:
a local MCP server (`mcp/`; stdio JSON-RPC via `MeThemRecorder-mcp.exe` or
`python -m mcp`, registered into Claude Desktop/Cursor from Settings) can
list, search, and read `output/` — the surface never writes meeting
artifacts.

**Interview data flow (INT-001..007).** The interview scenario rides on the
Call profile above without changing it: `me` is the candidate
(microphone), `them` is the interviewer (loopback). The preparation card and
the session exist only in the Interview mode; leaving it clears the stored
scenario flag, so Call/Room/Online never show the card or open a session. The
card also needs the Nemotron streaming engine — elsewhere it is hidden and
Start is never blocked. The Interview mode keeps that pairing itself:
`set_mode('interview')` switches another engine to Nemotron
(or returns its setup consent), and a non-streaming `set_engine` in
Interview falls back to Call and clears the scenario; both announce the change. One recording is one
session. While capture runs, both live workers feed only committed
segments into a session archive (`analysis/interview.py` owns the prompt
and context rules, `analysis/interview_prompts.py` owns editable tier presets
and named-prompt validation, `gui/webapi/interview.py` owns the lifecycle). At a
Get-answer click, the frozen request may also include the current gray
interviewer tail as a marked possibly incomplete line; this provisional
segment stays in the request/retry snapshot and never enters the saved
committed-segment archive. Every answer request is self-contained — the
full sorted committed conversation plus that optional live tail and the
frozen preparation are assembled into one provider call, so no
provider-side chat memory is assumed. Earlier suggestions are not sent:
the model relies on what was really said. The flow
is one click: the user can press Get answer as soon as an interviewer
line is visible, even before it turns white. After the conversation
the request carries a focus block — the related
interviewer speech and the gray tail kept apart — and the model resolves the
latest question in that same call, returning it as `resolved_question`
(BUG-034). No separate extraction call or classifier is used.
Mere speech, edits, or toggles never send a provider request; the full
actual candidate speech takes priority over prior AI text, suggestions
travel explicitly tagged NOT spoken, and the per-request CV/preferences/
system ride every call because the provider is stateless. Recording
continues throughout.
Suggestions persist as an additive `<stem>.interview.json`
sidecar next to the transcript pair (BACKEND.md "Output"); opening a saved
meeting restores its session read-only, and Markdown export appends the
questions/suggestions without repeating the CV/preparation.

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

Engines emit `Segment`s with `speaker = None`; diarization/assignment sets
it. Downstream code is engine-agnostic because everything normalizes to
`Segment`. `speaker` remains the compatible `me`/`them` role key;
Room/import/Online-room diarization additionally assigns a stable
`speaker_id` to every distinct raw voice in first-appearance order, so
third and later voices are never visually collapsed into `them` (the UI
renders localized `Speaker 1`, … fallbacks and stores only an optional
custom `speaker_name`). When a saved meeting is reopened and written again,
its existing display names remain authoritative; the current meeting's
ephemeral name is never inferred from another meeting's segments.

The final pass also normalizes line granularity: `merge_fragments`
(`transcribe/pipeline.py`) regroups same-speaker fragments into 20-30 s
lines — break on a >0.8 s pause or the 30 s cap — so the improved
transcript keeps the quick transcript's read instead of one line per 2-4 s
recognizer fragment.

## Three modes

| Mode | Input | Speaker split | Diarization |
|---|---|---|---|
| `call` | mic (`me`) + loopback (`them`) | By device channel — 100% accurate | Not needed |
| `room` | single mic | pyannote `SPEAKER_xx` → me/them | Required |
| `online` | mic (`me`) + loopback | mic stays `me`; loopback voices become `Speaker 1..N` | Required on loopback |

- **Call:** `transcribe_call` transcribes each source track independently
  and tags by channel. No diarization.
- **Room:** `transcribe_room` transcribes, then runs pyannote and
  `merge.merge` the turns into segments; raw `SPEAKER_xx` labels map to
  stable first-appearance `speaker_N` identities before the compatible
  internal roles (first voice = `me`, rest = `them`). Room exposes an
  ephemeral Auto / maximum-2..10 speaker hint before capture, frozen on the
  recording, passed as `max_speakers` after Stop, and reused by Retry.
- **Online room:** `transcribe_online` keeps the mic as `me`, runs the Room
  diarization path on the loopback track (`speaker_N` identities; a
  separation failure falls back to the `them` role with a persistent
  warning). Same speaker hint; captures both tracks like Call.
- Engine-specific routing: on `nemotron`, Room recordings fall back to the
  local WhisperX pipeline for the final (persistent
  `warn.nemotronRoomFallback` — the replay cannot split one mixed track)
  while Online keeps the offline final with remote voices combined under
  `them` (`remote_speakers_combined` provenance). On `native`, both modes
  keep the ordinary merge shape above and always run it at Stop (the engine
  is final-only).
- `transcribe_room(with_diarization=False)` skips pyannote and emits a
  plain `speaker=None` transcript — the importer path
  (`pick_audio_files` + `transcribe_imported_file`), which works on any
  engine/device (including Groq/Call with no local models) and reports
  `diarization_available` so the split is offered only when pyannote and a
  non-CPU runtime are present. The chosen file is copied into
  `recordings/import_<unix_ts>_me.<ext>`. **Batch** extends the same
  importer to many files as its own background job that never touches the
  workspace, auto-saving each result to `output/` (details in BACKEND.md
  "Transcription").

## Engines and model responsibility

| Engine | Key | Notes |
|---|---|---|
| WhisperX (local) | `local` | Offline; source runs use the corrected in-process aligned diarization path. Installed builds reuse Local Runtime v3's existing `transcribe` + `diarize(max_speakers)` methods and merge by timestamp, avoiding a runtime rebuild; CPU runtime is Call-only. |
| Groq API | `groq` | Cloud; audio leaves the machine; VAD-based chunking in `groq_engine.py`; each upload reports an indeterminate in-flight stage |
| Nemotron (fast local) | `nemotron` | The native streaming model as a full engine: instant live draft plus a faster-than-realtime offline final (`transcribe/offline.py` replays the saved tracks through `StreamingCoordinator` at `context_right=13`, capability-gated on the installed Live Runtime's `offline-context` support); no glossary on this path — Improve owns glossaries; Room falls back to the `local` pipeline and imports transcribe as plain text. |
| Parakeet/GigaAM (native offline) | `native` | Final-only offline native runtime (Parakeet TDT 0.6B v2/v3, Parakeet 110M, GigaAM v3 e2e-RNNT): no live pass. Call transcribes each saved track offline without Torch or a Whisper model; Room/Online pair the same native ASR with the pyannote merge (the Groq + Room shape, so they still need the Local Runtime + pyannote bundle); imports run through the same Room pipeline (split when pyannote and a GPU runtime are present, plain text otherwise). Single-language models always receive their own language, v3 takes the app language when supported, and GigaAM spans are chunked. |

The engine is not chosen separately: the sidebar offers one **Type**
segment (Local/Cloud) and one grouped **Model** dropdown, and the picked
model determines the engine through the atomic `set_engine(engine, model)`
call. Each local engine's live responsibility is fixed — WhisperX and Groq
run chunked live or stay off, a Nemotron quant always streams, `native` is
final-only — and the persisted `local_engine` key restores the last local
engine after a Cloud session. Load-time normalization and the bridge
enforce the coupling (full rules in BACKEND.md "Settings" and FRONTEND.md
"Bridge contract": `set_live_transcription_method("streaming")` off
Nemotron refuses with `error.streamingNotSupported`). A single-language
model is badged in the dropdown; a missing model carries a download arrow.

**Runtime topology.** Pipeline engines are created via
`transcribe/pipeline._create_engine` and share the
`engine.transcribe(path, params, progress=...)` interface. In dev runs
everything is in-process. In installed builds, `LocalRuntimeEngine`
preserves that interface over a versioned JSON-lines protocol to the
persistent `MeThemLocalRuntime.exe` worker (live arrays through short-lived
`.npy` files; the worker keeps the selected WhisperX engine hot), while the
Nemotron/native sidecar `MeThemLiveRuntime.exe` owns streaming and offline
native decode. Optional request fields (glossary prompt, right context)
are sent only when the selected runtime manifest advertises the matching
capability, preserving the immutable `cu121-v1` wire shape across
reinstalls. Full source operations bound auxiliary GPU lifetime (alignment
models dropped, CUDA blocks collected, the CTranslate2 ASR model retained —
except right before local pyannote diarization, where tight free VRAM on the
4 GB class unloads it too and re-warms it once the diarizer is gone; the
`diarizing` stage is emitted at that hand-off). Installed Room/Online
diarization terminates the v3 worker afterward
because that protocol cannot selectively release its cached pyannote —
details in BACKEND.md "Local model management".

Native performance diagnostics run separately through `tools/live_benchmark.py`:
an isolated sidecar receives one or two overlapping test streams with explicit
backend/context and optional child-only CPU affinity or Vulkan visibility.
`transcribe/runtime_cpu.py` discovers physical cores and HT siblings rather
than guessing logical CPU indexes. Service RTF, capture-paced queue admission
delay, resolved device and artifact hashes are separate evidence; the tool
does not change saved settings or establish physical Call/GUI acceptance.
`tools/live_auto_compare.py` experimentally compares sequential public paired
fixtures and reports a conservative winner without changing product settings.
The published native protocol stays unchanged. The app's shared sidecar
(live, Nemotron replay, native final) prefers one logical CPU per
highest-performance allowed physical core. If Windows exposes one core class,
it selects one logical CPU per physical core, as does a hybrid CPU with fewer
than four physical performance cores; if topology is unavailable it keeps the
inherited mask. The policy applies to CPU work with either CPU or Vulkan
inference and leaves GPU selection unchanged. A `cpu topology` log line records
what Windows reported and the resulting mask. Throughput on a hybrid machine
remains unmeasured.

**Before capture** the bridge verifies the optional runtime, the selected
local Whisper model, and (Room/Online) the pyannote bundle; a missing
installed-build dependency returns a structured setup plan with the exact
component list and sizes, and the frontend opens the consent dialog on
first launch, Local/Room selection, or Start. **Later** on first launch
persists Call + Groq and discloses its network/key/audio-upload
requirements. Nothing silently downloads gigabytes. App-produced Opus/FLAC/
WAV files decode in-process with `soundfile` (no system `ffmpeg.exe`).
An already-downloaded active Whisper model is prewarmed at startup (and
after selection/download) — except in the one configuration that provably
never uses it (Call/Online + streaming live + installed native components
+ a keep-quick post-Stop action), where warming would only pit WhisperX
against the sidecar for VRAM. The pooled engine keeps its tokenizer only
while the explicitly forced language matches; Auto starts fresh per
independent input.

**Live transcription.** WhisperX/Groq Periodic chunks keep the cached
worker and configurable window; each channel's window is resampled from
its own capture rate and carries its own timeline offset (WASAPI loopback
runs at the system mix format on an independently started clock — one
shared rate would compress the loopback timeline). Streaming uses the
`MeThemLiveRuntime.exe` sidecar with one loaded GGUF model and two decoder
states (mic = `me`, loopback = `them`): the coordinator resamples to
16 kHz PCM16, feeds ~320 ms frames, and publishes only newly committed
segments plus one mutable tail per channel, flushing durable lines at
sentence punctuation or real pauses (exact rules, per-stream emit budget,
lag semantics, and the pause/onset bookkeeping live in BACKEND.md "Native
Live Runtime"). The worker drains bounded alternating slices (~320 ms of
whole capture chunks per channel, no slicing/dropping, never across a
capture gap, repeated to exhaustion after Stop), steps the coordinator
over each capture gap as silence before the audio after it, and runs the
coordinator with the opt-in live
silence gate (conservative −60 dBFS floor, 640 ms pre-roll, per-utterance
native finalize/begin turns after 1920 ms minimum trailing plus three
agreeing native responses, true-timeline mapping). The live worker selects
trained right context R=13 (1040 ms lookahead, 1120 ms encoder steps) when
the installed manifest advertises `offline-context`; older runtimes keep
R=0. This reduces R=0's repeated 80 ms encoder jobs across the two
sequential channels; it does not guarantee sufficient headroom under load.
Decoder restarts retain the selected context; the
transport still feeds every 320 ms. Lag reports
the worst started channel against its newest captured chunk end, capped at
the pause-excluded recording clock. Idle WASAPI delivery freezes that cursor;
resumed compact timestamps leave no permanent lag offset. Captured-but-unfed
audio stays visible. A stronger speech threshold is used for missing-text
accounting than for the conservative inference gate. A generation number prevents late native events from
changing a later recording. Each worker logs its own sampled peak and final
lag, including after Interview retires it; these are samples, not end-to-end
display latency. Simultaneous speech has little headroom — both
channels share sequential synchronous native round-trips — so
the native backend and CPU decoder capacity both matter. The worker
logs the resolved backend, selected right context, power state, and whether
a warmed local engine is still resident. These distinguish throughput
from device-selection problems. Leaving the local engine releases its pooled
WhisperX instance instead of keeping it resident against the sidecar.

The same coordinator powers the post-Stop offline finals:
`transcribe/offline.py.decode_recording` replays the saved tracks faster
than real time through the identical segmentation/timestamping/me-them
pairing code (not a second ASR implementation) at `context_right=13`
(Nemotron's trained maximum: −5…−7 pp WER and a faster decode versus live
R=0), capability-gated so a preserved runtime still decodes at R=0; the
`native` engine decodes through the same sidecar's buffered `offline_*`
protocol (span chunking and timeout scaling in BACKEND.md). The replay
feeds only speech spans, gated on raw levels by the shared
`transcribe/silence.py` helpers (both offline engines, and the WhisperX
file paths too): silence never reaches the decoder, each
span is normalized on its own, and the decoded timestamps are mapped back
onto the true timeline. The gate's floor is
track-adaptive (window-RMS p20 + 10 dB, clamped to −60…−50 dBFS) so a
quiet microphone's real speech survives while flat noise stays out.

**Stop and after (ordinary Recorder; Interview/Ghost exception below).** Stop freezes capture and the timer, performs the last
live drain/finalize, saves the uninterrupted source tracks, and commits
the text as a normal `quality=quick` transcript. `post_stop_transcription`
then asks, keeps, or improves; the `"auto"` sentinel resolves per method
and engine (streaming → keep quick, chunked → ask, `nemotron` → the
`nemotron_final` replay, `native` → `native_final`) — full routing rules in
BACKEND.md "Transcription". Either offline final rewrites segments as
`quality="final"`, `method="offline"` with the quant's `model_id`; failure
or cancel leaves Quick usable and the source retained. A later **Improve**
offers no/meeting/template glossary plus supported diarization, or a
one-off Nemotron/native replay override (`quality="improved"`; the replay
cannot glossary or diarize — Call/Online keep their channel split, a Room
meeting cannot regain speaker identities). A live-runtime error or timeout
never promotes partial text to Quick: the full-source pass runs and the
partial segments remain only as a recovery draft. If source persistence
fails, Stop enters `save_error` instead (retry semantics in BACKEND.md
"Audio").

**Interview/Ghost fast Stop.** Stop retires the old native client
and discards its generation, freezes capture and archives the already committed
text/suggestions. The next Start does not wait for a final drain, whole-audio
encoding or offline replay. Frozen source tracks belong to independent
`recording_saves` jobs; failures remain in RAM with Retry and block exit/deletion,
while later capture has its own session/client. Late worker/clock events and
source-save completion cannot replace the new capture's state. Existing live
failures remain drafts; retained source audio can be transcribed explicitly later.

**Groq VAD** computes adaptive thresholds in 60-second windows with a
robust RMS percentile (a clipped click cannot hide quiet speech); spans
stay on their real timeline, grouped into ≤600 s upload windows with the
2 s overlap only for spans crossing a boundary; frame RMS is vectorized
and plans keep zero-copy views, normalizing one window at upload time.
Before each upload (including after a completed chunk) the engine emits a
coarse stage so the frontend can show an indeterminate pulse instead of a
frozen percentage.

**Preprocessing.** All inference audio passes the shared preprocessor —
mono, anti-aliased soxr HQ resampling when available, robust
99.9th-percentile normalization with a 30 dB cap; frozen runtimes without
soxr use the interpolation-based linear fallback (never stride
decimation); source persistence keeps its deterministic linear int16
conversion. `audio.io.load_audio_mono` preserves the recorded levels by
default (`normalize=False`). Decoders normalize selected spans after raw
gating; direct loader callers can opt into whole-input gain with
`normalize=True`.
Live windows take a rolling-context snippet from previously
finalized segments combined with the glossary prompt
(`transcribe/glossary.combine_prompt`) — cross-window coherency without
VRAM cost; the post-stop pass stays glossary-only. Named glossary
templates add the pre-recording apply (structured terms into the meeting
glossary) and the post-transcription deterministic rewrite with preview
and one-level Undo. Explicit spelling edits retain summary/Q&A and quality;
Apply persists before publishing, and Undo rewrites an already saved transcript
before success (write failure retains the applied text and retry buffer).
Quick auto-apply retains adopted live Q&A and records whether its write
actually succeeded. A committed re-transcription bumps the content generation and
invalidates derived analysis (BACKEND.md "Glossary templates"). During
retry/re-transcription the frontend keeps the frozen timer and renders the
selected meeting's own duration (`displayDuration`), and the final `done`
event's new maximum segment end replaces the loaded meeting's old
duration.

## Capture health and automatic output

Capture normally uses the Python `RecordingSession`. The explicit
`ME_THEM_AUDIO_BACKEND=rust` override selects `audio/rust_capture.py` and one
`MeThemAudio.exe` per session. The Rust worker owns WASAPI capture, the compact
clock and a writer queue bounded by 64 MiB of unsaved audio; it appends timestamped PCM16 to a recoverable
spool in `recordings/.capture/`. `audio/spool.py` exposes lazy indexed chunks to
the existing live drains and final audio writer, with no full-recording audio
or index list. Control messages use protocol-1 JSON lines; audio stays on disk.
Physical packet diagnostics track device-position gaps and QPC timestamps
separately from writer/compact-timeline counters, including Pause discards.
Valid position jumps preserve missing frames at that packet's boundary, so
later speech is not compressed until a cumulative arrival-time resync.
Interview's no-save choice always retains the RAM-only Python path. Rust is
experimental until physical acceptance; build/protocol/recovery details live
in `audio-runtime/README.md` and BACKEND.md "Audio". Spool errors freeze capture
and enter the ordinary Stop/save-error path; a live worker retains bounded
pending audio for Retry, while a crashed worker exposes only its validated
prefix with an incomplete-capture warning. A device error on one stream leaves
the other recording and surfaces a persistent warning. The microphone follows
the Windows default (a headset plugged in or out) and is opened again after a
failure, so losing it does not stop the recording either. Spools remain for
explicit recovery
and count in the storage gauge; normal source cleanup does not delete them.
Meet's explicit Don't record action stops without saving pending audio and
removes only that session's guarded spool; cleanup failures remain retryable
and never report a successful discard.

The microphone is shared with the call. Two processing modes of one built-in
microphone can overload the Windows audio engine on a slowed processor
(battery), and it then drops audio for the call as well as for the recording
(BUG-110). `audio/mic_mode.py` therefore measures the loss in the recording and
in the level meter before Start; while another program reads the same
microphone it moves ours to the other mode with the old stream still running
and keeps the mode that loses less. Python and Rust capture
share the rule; `ME_THEM_AUDIO_MIC_RAW` fixes the mode by hand.

The default microphone is followed by the recorder, not left to Windows, which
can put a stream back on the wrong one when a headset is plugged in again
(BUG-118). `audio/mic_follow.py` compares the default with what the process
really reads, in the recording and in the level meter, and opens the right
endpoint directly; a microphone that died is opened again the same way, one
chosen by name only when it is back.

`loopback_auto` re-resolves the current default Windows loopback
immediately before recording starts, and the session then follows the
output that is actually playing: `audio/output_follow.py` reads every
playback endpoint's peak through Core Audio (`audio/output_meters.py`) and
moves the loopback to the endpoint carrying sound once the captured one has
been quiet (10 s; 3 s when the candidate is the new Windows default or the
captured endpoint has played nothing). The move keeps the same `them`
stream, so the timeline, live recognizer and saved track continue; a
chosen concrete device is never moved. The Rust worker does not move: it
records every output that plays at the same time and adds them up.
`CapturedStream` tracks per-block RMS
and a session peak, which the bridge turns into `channel_health` events.
The live disc also receives 24 frequency weights per channel. Before Start
the probe analyses its current block without retaining audio. During capture
the clock thread analyses only the newest block after releasing the stream
lock. The one-second history remains level-only. Slotted `Chunk` records
keep only timing, samples, and RMS (device/rate metadata once on the stream); the
callback and health monitor share the stream's lock. Blocks follow by
frame count after each stream's first; once that count trails the session
clock by more than 0.5 s (idle loopback, dropped input buffers) the next
block is re-anchored at arrival and the lost span stays a gap between
chunks (`gap_seconds`), so transcript times, the saved tracks and the live
recognizer stay on real time; callbacks also count input overflows, and a
`capture timeline:` log line per channel every 60 s records drift, gaps
and callback pauses. 3 s without callbacks is `missing`; 15 s
below −50 dBFS is `silent` — warnings only, work continues. At Stop, a
non-empty channel that lost >60 s (gaps plus any tail after its last
chunk) gets a localized warning with the approximate missing duration.
The persistent warning is a list of message-key payloads;
an empty list is normalized away. Before the final Call/Online ASR pass
each raw channel is checked without peak normalization by the coarse
whole-track preflight owned by `transcribe/silence.py`
(`track_has_speech`, re-exported through the pipeline): digital silence
and very low room tone skip ASR/diarization (hallucination guard), while
the −50 dBFS boundary, short files, and a final partial window preserve
quiet or closing speech (BACKEND.md "Transcription" has the exact
preflight). That coarse rule stays deliberately distinct from the same
module's adaptive span/feed gate: fixed −50 dBFS with no floor
adaptation, used only to decide whether a track deserves ASR at all. The
native engine's span split, the nemotron replay, and the WhisperX file
paths follow the adaptive raw-level rule: the silence floor
sees the un-normalized signal, each selected span is normalized on its
own before the decode, and a flat below-floor track saves an empty
transcript instead of decoded noise.
Groq retains its specialized VAD for cloud upload windows.

## Threading model (important)

`gui/host.py` starts the `pywebview` event loop; `app.py` is a thin entry
that calls `gui.host.run()`.
For frozen legacy `MeThemRecorder.exe` shortcuts, `app.py` first forwards to
the sibling `MeThem.exe` and exits before loading profile, credentials or GUI.
The new main executable starts the normal host and single-instance flow.
Model download/prewarm, transcription,
optional provider analysis, and transcript Q&A run in separate **daemon
worker threads**. Workers never touch the DOM; they post events
(`status` / `progress` / `error` / `done`, `analysis_*`, `question_*`)
onto `self._events`, which the frontend drains via `api.poll()` in
`frontend/src/lib/bridge.js` (normally ~120 ms, ~48 ms while an active
sound check drives the visible animated disc). The Svelte frontend is
single-threaded; all state crosses the bridge one way. Startup waits for
`pywebviewready`; the plain-browser fake API is Vite-dev-only, compiled
out of production.

**Devices in use.** The recorder shows what it really listens to (REC-008).
Windows' description of each endpoint gives its kind (`audio/device_kind.py`),
the recording session or the level meter says which ones it reads, and a watcher
in `gui/webapi/audio_devices.py` publishes both as one picture. The disc wears
the headset in outline when Windows sees it and lit when the recording uses it.
Before Start the same watcher moves the level meter to a new output.

**Action admission.** Whether a user action may run while other work is
running is decided in one place, `gui/webapi/admission.py`: a pure
`admit(action, state)` over a table of ordered rules, where every refusal
names the resource it protects and the message key it returns. Bridge
methods call `_admit` / `_admission_refusal` / `_reject_unadmitted` instead
of reading work flags (a source-scan test enforces this). The work flags
(`session`, `_saving_recording`, `_transcribing`, `_batch_running`,
`_analyzing`, `_asking_question`, `_local_setup_thread`) are `WorkFlag`
descriptors, so every assignment republishes the `admission` event when a
decision changes; the page reads its locks from that event. Atomic
check-and-set admission of a job slot stays inside its lock
(`_begin_transcription`, `_begin_analysis`, `_begin_question`).

**Deferred final passes.** A Start never waits for the previous meeting's
post-Stop pass (REC-006): `start_recording` cancels it, keeps the meeting
with its quick text, and queues the pass's snapshot in
`gui/webapi/deferred_passes.py`. The in-memory queue runs one pass at a time
only when no capture, save, Stop, foreground pass, batch or setup needs the
engine, so the new meeting's own pass goes first and a live transcription
never shares the engine with it. A deferred pass uses the same engine path
as a workspace pass but writes only its meeting's files, outside the
workspace; a Start during it puts it back at the head of the queue.
Opening another meeting from History during that post-Stop pass (REC-007)
sends the pass to the same queue (`load_meeting` reads the chosen meeting,
then cancels and queues the pass, then swaps the workspace); with no
capture to wait for it runs again as soon as the cancelled worker exits.

**Summary and answers during Improve.** Improve and Transcribe again keep
the open meeting's summary, answers and content generation until the new
text commits; during Improve new ones may run on the previous text, and the
page marks them. The commit bumps the generation, cancels jobs still running
on that meeting, deletes the derived files and records the replaced
generation, so a late result never lands in the meeting. Cancel and failure
keep everything.

**Stalled passes.** A watchdog per pass reports one that has sent nothing
for 5 minutes (`transcription_stalled`); the page offers Cancel, which
restores the previous text. It only informs, because diarization and model
loading legitimately send no progress. A worker dying of any exception
still clears the transcription flag.

Frontend announcements use a separate feedback queue: coarse stages and terminal
statuses are spoken, while streaming prose, clocks and numeric progress remain
readable without repeated announcements. The feedback host follows the active
modal's accessible subtree. Summary refreshes keep the prior result until a new
one succeeds; cancellation/error does not clear it or its saved flag, and meeting
load restores the saved result even when a replacement job is still running.

**Recording start** has one non-blocking backend admission lock, and the
frontend shares one in-flight Start promise across button, Space-key,
global-hotkey and Meet auto-record intents — two bridge threads cannot both
create competing `RecordingSession`s or native-streaming coordinators.

**Meet auto-record** (`meet_auto/`, `gui/webapi/meet_auto.py`) runs one
`meet-auto` daemon thread only while switched on. Every 2 s it reads which
browser holds the microphone (Windows privacy store), identifies the Meet
call through UI Automation on a join, and lets a pure controller decide.
Starts and stops travel the host's window-event queue (the same queue as the
global hotkeys, held until the frontend has loaded) as `meet-start` /
`meet-stop`; the frontend runs its ordinary `start()` / `stop()` and claims an
admitted session with the one-time token. Only a claimed session can be
stopped on leave or discarded in its first seconds. Nothing goes over the
network.

**Stopping** has a separate admission gate: the frontend mirrors the first
Stop intent as `saving` and the backend publishes the same state before it
freezes the session, closes devices, waits for the final live drain, or
starts I/O; the authoritative timer freezes at that transition; repeated
Stops are idempotent. A failed write keeps every already-atomically-
published track, emits `save_error`, and retains the frozen session for
another Stop/Retry; start, import, history replacement, and configuration
stay locked while that owner exists, and normal exit is refused if the
final retry still fails — ordinary shutdown cannot discard the only
remaining RAM copy.

**`gui/tray.py`** runs the Windows notification icon through pystray's
detached message loop (localized Open/Exit labels supplied by the frontend
after locale init). × or Alt+F4 hides the window and its taskbar button
while work continues, closes the recorder's sound check, and the first time
shows one Windows notification that the app keeps running there; tray Open
restores it; only tray Exit performs the
safe `prepare_close` sequence (which restores the window instead of
exiting if a frozen recording still cannot be persisted). `gui.host` also
owns the WinAPI `HotkeyManager` for the global shortcuts, dispatching
browser events to the main window and updating the tray tooltip; a tray
startup failure keeps the normal close-and-exit fallback. The host holds the
Qt window object until the event loop has ended (pywebview drops its own
reference during the close event, which aborted the process) and then releases
bridge calls that still wait for a reply from the closed page, so every exit
ends the process with code 0.

**Exclusivity model.** Transcription is exclusive with transcription;
meeting analysis and transcript Q&A run as **background jobs** that do not
block recording, browsing, or a subsequent transcription (pure HTTP, no
shared audio/engine resource). Each job snapshots its transcript, meeting
stem, and a content-generation token (`self._content_gen`) at start; the
generation bumps only when the transcript's *content* changes (new
recording, fresh transcription, speaker remap, deleting the current
meeting) — deliberately not when merely opening another meeting. A job
publishes live while the user is on the same transcript (browsing away
and back included); a job whose transcript the user left persists its
analysis to the original meeting's saved files with a
`status.analysisAutosaved` notice; a stale Q&A answer is likewise appended
to its own meeting's chat when another meeting or a recording owns the
workspace, so the background chip's promise holds.
Loading a meeting whose summary is still generating shows the running
state. Configuration mutations stay rejected while any job runs — except the
transcription pick (engine/model/language) and model downloads, which only
shape the next pass and may change mid-run (`ignore_analysis_jobs`); mode,
devices, and credentials stay locked. A
monotonic generation token (`self._gen`) additionally prevents stale
transcription events or output writes from leaking into a newer recording;
cancelling an active transcription marks the generation stale immediately,
restores the pre-run transcript and meeting context synchronously, and
lets an uncancellable WhisperX/cloud request finish silently — the source
audio stays available for another attempt.

**Meeting context.** Recorder title/name preparation is independent of the
open saved meeting. `RecordingContextMixin` owns an in-memory form with an
opaque owner, generation, revision and draft/recording phase; it appears beside
Record even when history has loaded a previous meeting. Frontend and backend
reject stale owners, generations and revisions. All Start origins flush current
input before admission; a failed Start preserves both draft and workspace.
Only successful capture adopts the draft into the active pipeline buffers.
During capture edits retain that recording owner; live labels use the name
frozen at Start. Stop freezes that capture's values before creating the next
empty draft. Failed source saves retain the stopped owner and buffers for Retry;
Interview background jobs keep their own frozen title after the next draft is
edited. A single-file import stages the same draft and consumes it only after
admission. Browsing history or completing an old save never replaces it.

The workspace heading edits its own stem through `set_workspace_context`;
its debounce/echo guards are separate and explicit heading edits flush before
Start/import replaces the workspace. `meeting_context` describes that workspace
and legacy pipeline metadata, not the next form. Existing setters remain as
compatibility methods. Active/unsaved pipeline title buffers still participate
in atomic transcript saves, draft recovery, cancellation and summary naming.
The per-meeting glossary retains its existing overlay lifecycle. Draft title/name
is not a settings key and is not persisted across process exit.

**Live-draft Q&A:** while a Call/Online recording is live, the drawer
composer snapshots `_live_segments` and answers through the same transport
(`draft: true`, `live_question_*` events); at Stop `_start_transcription`
adopts the live thread into the workspace history
(`_adopt_live_questions`). Q&A chat persists with the meeting as
`<stem>.qa.json` (`output.write_qa_history` / `load_qa_history`), is
restored on load via `question_restore`, and is deleted with the meeting.
Each completed question for the current saved meeting writes this sidecar
atomically before its answer is published. Completion and the sidecar re-read
on load share the state → output lock order, so reopening cannot restore an
older chat snapshot. A failed write preserves the previous file and the live
answer, with a localized warning and retry through transcript Save.
It survives a glossary apply or Undo (the same text with respelled terms).
A pass that replaces the text of a final transcript (Improve, Transcribe
again) makes its answers stale: the workspace thread is cleared when the
pass starts and `<stem>.qa.json` is removed with the derived analysis files
when the new text is saved (`_transcript_replaced`; a cancelled or failed
pass keeps both). History lists `has_qa` alongside `has_analysis`.

**Interview generation** has its own slot beside analysis/Q&A: one daemon
worker per request under `InterviewMixin`'s own RLock, job epoch, and
cancel event (lock order `_interview_lock` → `_output_lock`, never
reversed), so a suggestion never mixes with workspace Q&A. The worker
closes over an immutable snapshot (segments, history, question, profile,
provider, key, model) taken at admission; the snapshot includes the current
gray interviewer tail as a marked provisional line when present, while the
persistent archive remains committed-only. Live speech after admission reaches
the next request. An empty admission is conversation mode: `select_focus`
collects the related committed interviewer speech (a pause over 15 s or a real
candidate reply splits it; backchannels and overlap do not) and reports the
gray tail separately as continuing it or as a likely new question. Both tiers
receive this `<focus>` after the conversation and return
the `resolved_question` they answered. An explicit
manual clarification takes priority; its 4 000-char bound never blocks a
long automatic turn. Readiness, `submitted_question`, history metadata and
the request mode (`question_override`) freeze with the snapshot for retry. Streaming previews publish
as `interview_delta` (throttled to 4/s, forced on reset/final), admission
and completion as `interview_session`, question changes as
`interview_question` — all three in `transcription_control_events`, with
frontend-side session/job epoch guards. A second press while running
admits nothing; cancel frees the slot without deleting history; Stop
cancels only the unfinished suggestion while keeping finished ones; a
meeting switch or a new recording invalidates the old job so a late
answer can never attach to the wrong meeting. The scenario switch itself
is refused while capture, saving, transcription, or batch owns the
workspace; profile text stays editable and applies to the next recording.
Start preflight requires Call mode with live transcription on and refuses
the final-only `native` engine — without mutating recording config,
downloading models, or switching providers.

Preparation can be kept as named profiles (`interview_profiles`); the active
one is always mirrored in `interview_profile`, `interview_knowledge_dir` and
`interview_check_questions`, which is all Start, Check and the requests read,
so switching never touches a running session.

The optional Interview knowledge folder (INT-015) freezes at Start beside preparation.
Its index remains in that folder; relative links can reuse shared notes within
the nearest Obsidian vault, detected and frozen by its ancestor .obsidian
directory. Ordinary folders retain the selected-folder boundary; absolute
paths and realpath escapes remain unavailable.
`InterviewKnowledgeMixin` checks it asynchronously; the session exposes only
the frozen Start report. Each press then selects files once on a worker before
answer generation, using Quick's frozen route or Full when Quick is unusable.
Its cache holds complete contents and version metadata shared by Quick, Full
and Retry; a new press revalidates live files. Neither file reads nor selector
requests hold `_interview_lock`. Failures leave ordinary preparation available,
and the existing background trace writer records the selection and each actual
injection. Complete files follow CV in the system prompt; a knowledge-only
budget overflow drops that whole block and preserves the ordinary answer path.
An empty folder adds nothing: the messages match the knowledge-free ones byte
for byte. Preparation can open during capture for next-session edits without
replacing the frozen report.
No-save sessions keep the trace and file provenance only in RAM.

**Analysis/Q&A behavior** (transports, catalogs, streaming, usage, and
the proxy bootstrap are specified in BACKEND.md "Meeting analysis"):
local-first by default — no transcript leaves the machine until the user
explicitly starts an optional action. `analysis/core.py` formats speaker
turns with timestamps, splits long input at segment boundaries, owns the
prompts/schemas, validates, and consolidates; strict `json_schema` is
requested first with one non-JSON compatibility fallback. Q&A uses the
transcript as its only factual source, returns timestamped evidence, keeps
≤50 UI entries, and sends only the last six exchanges as follow-up
context. A title-only request names a meeting from a bounded transcript
sample without summarizing it. The Summary tab shows no preflight estimate — real provider
usage (`usage = {prompt_tokens, completion_tokens, total_tokens,
requests, cost_usd?}`) arrives after the run. Closing/Exit while a job
runs offers keep-working / exit-now / wait-and-save (the wait path joins
workers for a bounded 120 s and persists a completed analysis; a Q&A
answer is joined and discarded). Cancel (summary, Q&A, Interview) closes the
provider socket through `core.open_url`, so the worker stops within a poll
interval instead of finishing the request (BUG-037); the
background-job chip offers Cancel on every screen, including History
(`analysis_job` / `question_job`, BUG-038).

**History & export.** Saved-meeting history is filesystem-backed:
`output/*.json` is the source of truth; `list_saved_meetings` derives
compact metadata (unique speaker names, provenance, icon) and skips
malformed files; `load_saved_meeting` validates the exact stem and
reconstructs `Segment`s plus optional saved analysis; draft wrappers stay
compatible. The frontend searches title, date, transcript text, and
speakers. **Sharing** builds readable copies in a folder per meeting
(`meeting_folder.py`, `audio/mixdown.py` for both voices in one file) and puts them
on the Windows clipboard as files; `gui/webapi/share.py` runs the explicit job and
the quiet `meeting-folders` thread that keeps a folder for every new meeting while
nothing else works. `output/` stays the source of truth; the folders are derived
and never read back. `output.export_markdown` writes `<stem>.export.md`; a current
workspace export receives the fresh in-memory analysis, history exports
use the saved one. Cleanup removes the sidecars with the meeting. The
history copy action formats the full timestamped transcript on the Python
side and writes it to the clipboard directly (no long bridge payload).
OpenRouter defaults to `data_collection=deny` — free endpoints that may
train on prompts stay unavailable until the user explicitly enables
collection and account-level free-model training; the app never relaxes
the policy silently and never switches to a paid model automatically. The
backend recording timer comes from `RecordingSession.elapsed()` (pause
intervals do not advance it); source-audio usage is rescanned after each
save/delete as a `storage` event.

### Localization (i18n)

The backend is locale-agnostic: every user-facing event and method-error
return carries a `{key, params}` payload built by `_msg()`; the frontend
owns all translation (`frontend/src/lib/i18n/` dictionaries + the
`$t`/`$nt`/`$msg` stores; persistent payloads stay untranslated until
rendering, so visible messages follow runtime locale switches). The active
locale is `ui_language` (`"en"` without an explicit preference), switched
via `WebApi.set_ui_language` under the shared 15-value allowlist;
`mode`/`engine` cross the bridge as keys, device lists as
`[{name, automatic}]`. Full contract: FRONTEND.md, BACKEND.md "Settings".

## Runtime layout and Windows delivery

Source runs use the repository root for resources and writable data.
Frozen releases split those concerns: the small PyInstaller `_internal`
tree holds the compiled frontend, icon, Python runtime, audio stack, Groq,
and analysis features plus the bundled starter `templates.json` (a
writable `templates.json` under the user data root becomes authoritative
once created; `templates.local.json` overlays without mutating the shared
store). Torch/CUDA/WhisperX/pyannote live in independently versioned
Local Runtime archives installed only after consent under
`%LOCALAPPDATA%/MeThemRecorder/runtime/<runtime>`; settings, credentials,
logs, recordings, saved meetings, model caches, and the WebView2 profile
live beside it.
`ME_THEM_DATA_DIR` overrides the root for portable diagnostics and frozen
smoke tests. One application process per data root: `gui.host.run()`
claims a per-root single-instance mutex first (`single_instance.py`), and a
second launch restores the running instance's window instead of holding a
second settings snapshot. Startup migration copies only missing legacy settings/
credentials/meetings — never overwriting current data or copying
multi-gigabyte directories (download/resume/verification mechanics:
BACKEND.md "Optional Local Runtime").

`BuildRelease.cmd` is the canonical no-options app-release entry point
(frontend build → pytest → Windows version metadata → lightweight
PyInstaller bundle → base smoke → Inno Setup → isolated
install/smoke/uninstall → SHA-256), reusing the published immutable Local
Runtime. `BuildRuntime.cmd` owns the rare full runtime build (CUDA
`cu126-v4` worker from the main environment + a separate CPU venv, both
frozen and smoked, both archives and indexes for one `local-runtime-v4`
release; already-installed `cu121-v3` workers stay compatible and the
superseded V2 worker is not selected; `cu121-v1` remains a
compatible fallback). The smoke installation uses a separate AppId and
data root; diagnostic skip flags exist only when calling the PowerShell
implementation directly and are recorded in the manifest. The base
installer deliberately excludes the several-GiB Torch/CUDA stack, so
ordinary updates stay small and Groq users never download it. The native
streaming stack is independent again: the protocol-pinned runtime under
`live-runtimes/<LIVE_RUNTIME_VERSION>/`, each catalogued GGUF + completion
marker under `models/live/` (`BuildLiveRuntime.cmd` builds the pinned
CPU+Vulkan sidecar; it is not part of the ordinary app or Torch build).
`settings.local_device` (`auto`/`cuda`/`cpu`) prefers a matching installed
variant; Auto detects NVIDIA from the Windows PCI registry first
(Optimus laptops included). CPU uses CTranslate2 int8 and blocks
Room/Online (this release requires a GPU for pyannote). Protocol
capabilities gate optional request fields; a protocol/runtime change
requires a new immutable version. Inno installs per-user under
`%LOCALAPPDATA%/Programs/MeThemRecorder`, registers Start-menu/uninstall
integration, always shows the destination selection, and keeps the data
root intact on upgrade; uninstall removes the program folder (including a
legacy WebView2 profile left next to the executable by older builds) and
asks, with "keep" preselected, before deleting the data root (APP-010).
The owner-selected main PE is `MeThem.exe`; the same bundle
also ships a legacy-named copy whose entry immediately forwards old shortcuts.
The installer/macros launch the new name and close both names during upgrade.
The stable installation/data/AppId, Setup asset prefix and MCP helper identity
preserve existing update and client-registration paths. Build-only pins are
tracked in `requirements-build.txt`, with an explicit `.gitignore` exception.

Installed releases have an explicit, user-approved update path: a daemon
check queries the public binary-only GitHub Releases repository at most
once per 24 h (or on demand), selects a newer compatible SemVer release,
and exposes one locale-neutral `update` state. The Setup downloads to
`%LOCALAPPDATA%/MeThemRecorder/updates` (resumable; terminal failures
clean the `.part`), is size/SHA-256 verified before Inno runs
(`SHA256SUMS.txt` fallback), is blocked during recording/processing, and
`/UPDATEFROMAPP=1` performs a silent in-place upgrade with relaunch.
Source/dev runs never check the network; the writable data root survives
upgrades (the detached-waiter and `PrepareToInstall` mechanics: BACKEND.md
"Application updates").

## Known limitations

- **Clock drift:** mic and loopback are independent clocks; drift up to
  ~50 ms per hour, compensated via chunk timestamps (not perfect).
- **Bluetooth HFP:** hands-free headsets expose no loopback; the GUI warns.
- **Loudspeaker echo in Streaming live:** loopback bleed into the
  microphone above the voice RMS floor keeps the `me` channel's pause
  detection from firing, so short local replies lag again until the
  channel's next utterance and segment ends stretch with the echo.
  Headphones (or OS echo cancellation) keep the streaming drawer
  responsive; an adaptive threshold fix is gated behind the hardware
  audit.
- **Groq overlap:** a 2 s overlap is used when a continuous speech span
  crosses a 600 s boundary; seam duplicates are removed heuristically by
  `_dedupe_overlap` (not perfect).
- **Live transcription is Call/Online-room only:** channel identity
  supplies the immediate `Me`/`Them` split. Online quick text combines all
  remote voices as `Them`; Room still needs post-Stop pyannote because the
  native model does not diarize. Japanese and Chinese streaming choices
  are visibly beta. The native Live Runtime is published under the
  immutable `live-runtime-v1` release tag; the app verifies its SHA-256
  index before install.

## Interview Ghost framework

`settings.mode="interview"` is a product mode; `config.capture_mode` maps it
explicitly to Call at audio/transcription admission. Preparation and Start keep
using the existing interview lifecycle and committed-speech archive.

Legacy one-answer callers retain their existing slot. Explicit quick/full
requests use independent slots with a shared frozen request identity, so a new
quick press invalidates the old pair without mixing contexts or providers.
Preparation freezes `full_mode` and the exact texts of the selected answer
format. A continuing Full stays queued until its Quick finishes, with no timer,
and returns only new text joined after Quick; pressed with no usable Quick it
runs Quick first. A separate Full freezes the current conversation
independently. Continuations never silently become separate answers, and one
Quick starts one Full request. Slots track the attempt owning the visible draft, so an older
text is shown once as previous until the new attempt's first text. A single
background writer appends the Interview trace (`.interview.trace.jsonl`,
INT-014) so neither capture nor provider threads touch the disk for it.

On Windows the host selects pywebview Qt/PySide6 when available; an explicit
`PYWEBVIEW_GUI` override takes precedence. The translucent surface is allocated
before Show. `gui/qt_window.py` queues flags, minimum size, geometry and visibility
on the UI thread and updates native HWND consumers after a window type change.
Affinity is primed while hidden and verified after Show. WinForms remains a
fallback with no claimed background-alpha capability.

`gui/ghost_window.py` owns the reversible HWND presentation transaction:
capture exclusion before publication, tool-window styles, neutral title,
compact work-area-clamped placement, input pass-through and restoration.
The Ghost window adds DPI-scaled 600×220 initial geometry, a 520×180
minimum and content-driven height fitting capped at 90% of monitor work
height. Streaming fit requests preserve width and do not persist settings
or emit state events.
Mouse movement reuses pywebview's move callback; keyboard movement is dispatched
onto the HWND's UI thread without keeping the controller lock in its modal loop.
`gui/webapi/ghost.py` coordinates that controller with additive preferences,
the tray and the hotkey message thread; it never owns recording buffers.
Failed shortcuts retain their Windows error codes. Explicit retry is posted
to the native message owner and preserves successful registrations and settings;
the resulting Ghost state stays authoritative for the failure notice.
Repeating the executable activation clears click-through and restores reachability.
A genuinely hidden HWND resets/primes capture affinity before
Show, then verifies it after Show. A visible activation never clears protection.
This prevents the reproduced Win10 black capture surface after hide/show; a
failed refresh keeps the window reachable and publishes a capture error.
After a failed native exit, the original snapshot remains owned until restoration
succeeds. `restoration_pending` keeps recovery hotkeys and app activation usable;
a new entry cannot overwrite this snapshot with partially restored state.
The single Svelte shell switches presentation while retaining the same session.
Background-only transparency is capability-gated. Capture exclusion, alpha,
click-through and restoration passed a real isolated host check on Windows 10
22H2; real-call/conferencing acceptance remains pending. See
[verification](docs/testing/2026-10-18-interview-ghost-mode.md).

The presentation-only help action maps native hotkey ID9 -> host generic
Ghost callback -> `ghost_action:help` event -> bridge action dispatcher -> help
counter -> GhostPanel shortcut sheet. No recording/provider state changes occur.
Readability is frontend-only: theme-matched glyph halo and stable local control
surfaces preserve the native translucent document canvas and capture ownership.

Ghost answer copying uses the shared frontend clipboard helper and localized
feedback. It copies only the selected card's answer/details snapshot, including
previous and historical cards; answer prose opts into text selection locally.
It does not change native input/capture state or persist the session.

The frozen GUI's custom runtime hook gives virtual `six.moves` its implementing
`six.py` source path before the PyInstaller Qt hook enables Shiboken inspection.
Inspection can then report unavailable source normally, preserving DLL load order.
In every Qt process `gui.host.run` also guards Shiboken's source probe before
`WebApi` starts the startup prewarm thread: a module whose source cannot be
inspected counts as not using PySide6, so a later import that reaches a lazy
module (WhisperX → transformers → pandas → dateutil → `six.moves`) is not
aborted by the probe's own AttributeError.
The release smoke imports the Qt backend and adapter as well as the codecs.

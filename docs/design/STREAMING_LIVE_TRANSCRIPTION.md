# Streaming live transcription — product and architecture design

Status: implemented on the feature branch; **NO-GO for distribution** until the
native build, corpus, hardware, licensing, and installed-update audit gates pass.
Target branch: `codex/streaming-live-transcription`.

## 1. Decision summary

Me/Them Recorder will keep the existing chunk-based live transcript and add a
second, genuinely streaming draft method. The first native streaming engine is
`transcribe.cpp` with Nemotron 3.5 ASR Streaming. The native engine produces a
fast transcript during recording; the existing WhisperX or Groq pipeline remains
the optional higher-quality pass after Stop.

The feature does **not** rewrite the Python backend or replace the existing
Local Runtime. It introduces a small independent Live Runtime and catalog-driven
streaming models.

The user controls both decisions independently:

1. How the transcript is produced during recording: off, periodic chunks, or
   streaming.
2. Whether the quick transcript is sufficient after Stop or should be improved
   with Whisper/Groq, optionally using a glossary and diarization.

## 2. Goals

- Show useful text within approximately 0.5–1.5 seconds while a person speaks.
- Preserve the current 30–60 second chunk method as a supported option.
- Produce immediate `Me`/`Them` labels in Call mode without live diarization.
- Let the user keep the quick transcript as a normal saved meeting.
- Keep an **Improve** action available later while source audio exists.
- Re-transcribe through Whisper/Groq with no glossary, the meeting glossary, or
  a selected glossary template.
- Keep the quick transcript until the improved transcript has completed and
  been saved successfully.
- Download the native runtime and each streaming model independently.
- Let the user select a verified streaming model and quantization.
- Preserve the existing Python UI/backend, output compatibility, updater, and
  Local Runtime.

## 3. Non-goals for the first release

- Rewriting the application in Rust or Tauri.
- Replacing WhisperX, Groq, or pyannote in the final pipeline.
- Live speaker diarization in Room mode.
- Treating arbitrary GGUF files as supported streaming models.
- Silently changing to Groq or any other cloud service.
- Running the live model and local Whisper simultaneously on the GPU.
- Applying glossary prompts inside Nemotron streaming. The first streaming
  version deliberately leaves terminology correction to the optional improved
  pass; the existing chunk method keeps its current glossary behavior.

## 4. User-visible terminology

Use these concepts consistently in the UI:

| Internal concept | User-facing English | Meaning |
|---|---|---|
| quick transcript | Quick transcript | Complete transcript accepted from the live/chunk method |
| mutable partial | Live text | Unstable final words that may still change |
| improved transcript | Improved transcript | Full post-Stop Whisper/Groq result |
| recovery draft | Draft | Incomplete recovery result after a failure |

An accepted quick transcript is not called a draft. `Draft` remains reserved
for incomplete recovery data, so users can distinguish “fast but complete” from
“processing failed before completion”.

## 5. Settings and defaults

### 5.1 Transcript during recording

Settings → Transcription contains one three-way choice:

```text
Transcript during recording

( ) Streaming
    Text appears while people speak. Requires a Live model.

( ) Periodic chunks
    Text updates every 30–60 seconds through the selected Whisper/Groq engine.

( ) Off
```

Persisted representation:

```text
live_transcription: bool
live_transcription_method: "chunked" | "streaming"
live_chunk_seconds: float
live_streaming_model: str
```

The existing `live_transcription` key remains the master on/off value for
backward compatibility. Existing installations keep `chunked` when the new
method key is absent. No saved key is removed or repurposed.

### 5.2 Action after Stop

```text
After recording

( ) Ask every time
( ) Always improve automatically
( ) Keep the quick transcript
```

Persisted value:

```text
post_stop_transcription: "ask" | "auto_improve" | "keep_quick"
```

New installations default to `ask`. For an existing `settings.json` without
this field, migration uses `auto_improve` to preserve the behavior the user had
before this feature.

### 5.3 Live model selection

The first verified family is shown as one model with separate size/quality
choices:

```text
Live transcription model

Nemotron 3.5 ASR Streaming

(*) Q4_K_M   473 MB   Compact — recommended
( ) Q5_K_M   534 MB   Balanced
( ) Q8_0     716 MB   Highest fidelity
```

The catalog is capability-driven so later verified streaming families can be
added without changing the UI contract. A model is selectable only when its
manifest declares:

- `streaming: true`;
- support for the selected transcription language or `auto`;
- an input sample rate accepted by the Live Runtime;
- a tested unbounded or safely resettable long-session contract;
- a compatible Live Runtime protocol version;
- expected size and SHA-256;
- license metadata.

The first release does not expose custom GGUF discovery. It lists only model
files pinned and tested by the project.

## 6. Recording-mode behavior

### 6.1 Call

Call is the first production target. It uses one loaded model and two decoder
stream states:

```text
microphone PCM  -> stream "me"   -> speaker = "me"
loopback PCM    -> stream "them" -> speaker = "them"
```

Speaker identity comes from the capture channel, not voice recognition.
Simultaneous speech is allowed: results from the two streams are merged by
their monotonic recording timestamps.

Known limitation: loudspeaker echo may place the remote voice in both streams.
Headphones or OS echo cancellation produce the cleanest separation. Echo also
degrades *live latency* bookkeeping, not just speaker attribution: loopback
bleed that stays above the coordinator's voice RMS floor (~-40 dBFS) keeps
the microphone channel's silence counter reset, so the pause/deep-pause flush
and the per-run speech-onset tracking never fire — short local replies again
wait for the channel's next utterance or Stop, and segment ends stretch with
the echo. A robust fix needs an adaptive per-channel threshold tuned on real
hardware and stays gated behind the corpus/hardware audit.

### 6.2 Online room

The live transcript uses:

```text
microphone -> Me
loopback   -> Them
```

All remote participants are grouped under `Them` in the quick transcript. The
Improve action can run the existing final Online pipeline with pyannote and
separate the remote participants. If the user keeps the quick transcript, the
UI must state that remote speakers remain combined.

### 6.3 Room

Room is explicitly excluded from native streaming v1 because all voices share
one microphone and Nemotron does not diarize. The settings UI explains:

> Live speaker separation is not available for Room yet. Record normally and
> improve after Stop to detect speakers.

Room continues using its current post-Stop WhisperX/pyannote pipeline. A later
streaming-diarization project requires its own quality gate and is not part of
this feature.

## 7. Live transcript UI

The existing live drawer stays in place. Streaming changes its update behavior,
not its overall layout.

```text
LIVE · QUICK TRANSCRIPT                            Copy

Me:   Let us review the rollout plan.

Them: I think we can finish by the end of next…
      └─ the lighter tail may still change
```

Rules:

- Committed words use the normal transcript color.
- Only the current unstable tail uses the dimmed style.
- Updates must replace that tail rather than append duplicate words.
- Committed lines never change during the same stream generation.
- The frontend follows new text only while the reader remains at the bottom.
- A model-loading state names the selected model.
- A visible error states that source audio continues recording normally.
- The bridge rate-limits UI updates to at most four per second.

The backend publishes deltas instead of re-sending the complete transcript on
every update:

```json
{
  "kind": "live_delta",
  "payload": {
    "generation": 42,
    "stream": "them",
    "committed": [
      {"start": 12.4, "end": 14.8, "speaker": "them", "text": "I think we can"}
    ],
    "unstable": {
      "start": 14.8,
      "end": 16.1,
      "speaker": "them",
      "text": "finish by the end of next"
    }
  }
}
```

`generation` prevents a late worker event from changing a newer recording or
an improved transcript.

## 8. Stop and post-processing UX

Stop always performs these operations in order:

1. Freeze capture and the timer.
2. Feed the final captured PCM into both live streams.
3. Finalize the live streams and freeze the quick transcript.
4. Save source audio.
5. Save the quick transcript and mark its meeting metadata as `quality=quick`.
6. Release the streaming model’s GPU/Vulkan resources.
7. Apply the configured post-Stop action.

For `ask`, the workspace displays a non-blocking action card:

```text
Quick transcript is ready

Use it now, or improve accuracy from the saved source audio.

[Keep quick transcript]                  [Improve transcript]

Whisper large-v3-turbo · Local
Estimated time: 2–4 minutes
```

The transcript remains copyable, searchable, exportable, and eligible for
analysis/Q&A while this card is visible.

For a cloud final engine the card must state that audio will leave the device.
No countdown or automatic cloud fallback is allowed.

## 9. Improve action

Every quick transcript has an Improve button while matching source audio exists:

```text
Improve transcript

Engine:     Local WhisperX
Model:      Whisper large-v3-turbo
Language:   English

Glossary:
( ) No glossary
(*) Current meeting glossary
( ) Choose a glossary template…

[x] Separate speakers when the recording mode supports it

The quick transcript remains available until this operation succeeds.

[Cancel]                                      [Start improvement]
```

Improve always re-runs ASR from source audio; it is not a text rewrite. The
existing **Apply glossary template** action remains separate and continues to
perform a deterministic text-only correction with preview and Undo.

The Improve action uses the engine/model selected in the dialog, not a hidden
engine captured at recording time. It supports:

- Local WhisperX with any installed Whisper model;
- Groq with explicit cloud consent already satisfied;
- no glossary;
- the current per-meeting glossary;
- a selected glossary template;
- existing Call, Room, and Online diarization rules.

If improvement succeeds:

1. Save the improved TXT/JSON atomically per file.
2. Change meeting metadata to `quality=improved`.
3. Replace the quick transcript in the workspace.
4. Invalidate summary/Q&A artifacts produced from the quick text, because their
   evidence may no longer match.
5. Apply the normal source-audio deletion preference only now.

If it fails or is cancelled, the quick transcript and source audio remain
unchanged and usable.

## 10. Source-audio retention

Improvement requires source audio. Therefore:

- Automatic source deletion is suppressed while the saved transcript has
  `quality=quick`.
- The UI explains that audio is retained to allow later improvement.
- The user may explicitly delete source audio; the confirmation says that
  Improve will become unavailable.
- When audio is missing, Improve remains visible but disabled with “Source
  audio was deleted”.
- After an improved transcript is committed, the existing deletion preference
  applies normally.

Meeting quality and live provenance are stored in the existing
`<stem>.meta.json` sidecar, not by changing the stable transcript array schema:

```json
{
  "title": "Weekly planning",
  "transcription": {
    "quality": "quick",
    "method": "streaming",
    "model_id": "nemotron-3.5-asr-streaming-0.6b-Q4_K_M",
    "language": "en",
    "meeting_glossary": ["Project Atlas"]
  }
}
```

Old meetings without this block are treated as `quality=improved` for backward
compatibility.

## 11. Live Runtime architecture

The Live Runtime is a native sidecar process, not an in-process DLL. A native
crash must not terminate the recorder or lose capture.

```text
Python WebApi / live coordinator
        |
        | JSON-lines control + base64 PCM16 frames
        v
MeThemLiveRuntime.exe
        |
        v
transcribe.cpp -> selected GGUF model
```

### 11.1 Installation layout

```text
%LOCALAPPDATA%/MeThemRecorder/
  live-runtimes/
    transcribe-cpp-0.2.0-856d7c1-protocol-1/
      MeThemLiveRuntime.exe
      runtime-manifest.json
      *.dll
  models/
    live/
      nemotron-3.5-asr-streaming-0.6b-Q4_K_M.gguf
      nemotron-3.5-asr-streaming-0.6b-Q4_K_M.gguf.manifest.json
```

The runtime and models are downloaded separately, size/SHA-256 verified, and
installed through staging directories followed by same-volume atomic rename.
Interrupted model downloads may resume; a model is never selectable until its
completion manifest validates.

### 11.2 Protocol v1

Requests carry monotonically increasing numeric IDs and responses echo the ID.
The sidecar itself emits responses only; the Python coordinator adds the active
stream and generation when publishing rate-limited `live_delta` events to the
frontend.

Supported commands:

```text
hello
load_model(path, backend)
unload_model
begin(stream, language)
feed(stream, pcm16)
finalize(stream)
shutdown
```

PCM is resampled once in the Python coordinator to signed 16-bit mono at 16 kHz
and sent in approximately 320 ms batches. One model instance serves both Call
streams. Control messages are bounded to 1 MiB and the worker accepts model
paths only under the application-owned live-model directory.

On Stop, `finalize` has a short UI grace. If the worker is wedged, the
app terminates it, keeps all source audio, and retains the last committed quick
text. The final Whisper/Groq operation never waits indefinitely for Live
Runtime shutdown.

## 12. Model and language rollout

The initial primary-language acceptance set is:

- English;
- Spanish;
- German;
- French;
- Portuguese;
- Russian.

Japanese and Simplified Chinese are offered as beta only after their smoke and
quality gates pass. Italian, Polish, Ukrainian, Dutch, and Turkish are the next
catalog candidates but are not launch blockers.

Nemotron 3.5 advertises these languages, but the transcribe.cpp port’s published
WER validation is strongest for English. The project must not infer equal
quality from language-list membership.

Useful upstream references:

- [Nemotron 3.5 ASR Streaming model card](https://github.com/handy-computer/transcribe.cpp/blob/main/docs/models/nemotron-3.5-asr-streaming-0.6b.md)
- [transcribe.cpp repository and streaming C API](https://github.com/handy-computer/transcribe.cpp)

## 13. Benchmark and release gates

No native streaming assets ship until the PoC satisfies all mandatory gates:

| Gate | Required result |
|---|---|
| Corpus | At least 30 real or consented synthetic meetings, at least 20 total hours |
| English | At least 10 hours, including accents, noise, and simultaneous Call speech |
| Other primary languages | At least 1.5 hours each |
| Japanese/Chinese beta | At least 1.25 hours each before the beta label is exposed |
| Display latency | p95 ≤ 1.5 s from captured speech to visible partial on the reference RTX 3050 laptop |
| Stability | One uninterrupted four-hour Call plus 100 start/pause/resume/Stop cycles |
| Memory | No growth proportional to meeting duration after committed text is emitted |
| Quality | Primary-language quick WER ≤ 1.30× the same audio’s final Whisper large-v3-turbo WER |
| Data integrity | Forced runtime crash still leaves playable source audio and the last committed quick text |
| Update | Clean install plus in-place update from the two most recent published versions |

Q4_K_M is the initial default only if it passes these gates. Q5_K_M or Q8_0 may
become the recommended choice if the measured multilingual loss is material.

Before distributing the model, record the transcribe.cpp MIT attribution and
complete a deliberate review of the model’s OpenMDW-1.1 terms in the packaging
third-party notices.

## 14. Delivery sequence

The implementation is intentionally split into independently useful releases:

1. **Quick transcript lifecycle:** retain the existing chunk method, add
   Ask/Keep/Improve, quality metadata, source retention, and the unified Improve
   dialog. This delivers user control without a new runtime.
2. **Native streaming PoC:** build the Live Runtime and benchmark Nemotron
   outside the production UI.
3. **Call streaming production:** model catalog/downloads, two stream states,
   mutable-tail UI, crash isolation, and installed-build verification.
4. **Online rollout:** aggregate live `Them`, then offer final diarization.
5. **Language expansion:** expose only languages that pass the corpus gates.

Room streaming diarization remains a separate future feature.

## 15. Acceptance summary

The feature is complete only when a user can:

1. Select Off, Periodic chunks, or Streaming.
2. Select an installed Nemotron quantization and see its language/size limits.
3. Record a Call and see stable `Me`/`Them` live text with an editable tail.
4. Stop without automatically triggering a second pass when Ask/Keep is set.
5. Save, copy, search, export, analyze, and query a quick transcript.
6. Improve it later with Whisper/Groq and a chosen glossary policy.
7. Cancel or survive a failed improvement without losing the quick transcript.
8. Understand when remote speakers are combined or Room speakers are not yet
   separated.
9. Understand why source audio is retained and explicitly remove it if desired.
10. Upgrade an existing installation without losing settings, meetings, or the
    existing chunk-based workflow.

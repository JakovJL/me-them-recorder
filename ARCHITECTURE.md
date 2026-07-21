# ARCHITECTURE.md

How Me/Them Recorder turns audio into a `me/them` transcript.

## End-to-end pipeline

```
                 ┌──────────────── Record ────────────────┐
  mic ─────────► │ audio/capture.RecordingSession         │
  loopback ─────►│   start / pause / resume / stop        │
                 │   per-channel RMS / callback health    │
                 │ audio/io.save_session                  │
                 └────► recordings/<stem>_me.wav  ─┐
                        recordings/<stem>_them.wav ─┤
                                                    ▼
                 ┌────────────── Transcribe ──────────────┐
  _me.wav ──────►│ transcribe/pipeline.transcribe_call    │
  _them.wav ────►│   + engine (local | groq)              │
                 └────► list[Segment] (speaker = me/them) ─┐
                                                           │
  single wav ───► transcribe/pipeline.transcribe_room ────┤
                 │   + pyannote diarization (Room only)    │
                 └────► list[Segment] (raw SPEAKER_xx) ─────┤
                                                           ▼
                 ┌──────────── Assign / Output ────────────┐
  Room: diarize/assign.assign_me_them (or manual remap)    │
  output.write_both ─► output/<stem>.txt + .json           │
                 └──────────────────┬──────────────────────┘
                                    ├─► local meeting history
                                    │   list / search / reopen saved JSON
                                    │ explicit, optional
                                    ▼
                 ┌──────────── Meeting analysis ───────────┐
                 │ analysis/openrouter (selected model)    │
                 │ summary / decisions / tasks / questions │
                 │ / timestamped chapters                  │
                 └────► <stem>.summary.md + .analysis.json ┘
                                    │
                                    └─► grounded Q&A + timestamped evidence
```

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
```

Engines emit `Segment`s with `speaker = None`; diarization/assignment sets it.
Downstream code is engine-agnostic because everything normalizes to `Segment`.

## Two modes

| Mode | Input | Speaker split | Diarization |
|---|---|---|---|
| `call` | mic (`me`) + loopback (`them`) | By device channel — 100% accurate | Not needed |
| `room` | single mic | pyannote `SPEAKER_xx` → me/them | Required |

- **Call:** `transcribe_call` transcribes each WAV independently and tags by
  source channel. No diarization.
- **Room:** `transcribe_room` transcribes, then runs pyannote and
  `merge.merge` the turns into segments. Speakers stay as **raw** `SPEAKER_xx`
  / `unknown` labels — the caller applies `diarize/assign.assign_me_them`
  (first speaker on the timeline = `me`, rest = `them`). Raw labels are kept so
  the GUI's manual remap dialog can re-map from scratch (idempotent).

## Two engines

| Engine | Key | Notes |
|---|---|---|
| WhisperX (local) | `local` | GPU, offline; `align_and_diarize` does transcription + alignment + diarization in one pass |
| Groq API | `groq` | Cloud; audio leaves the machine; VAD-based chunking in `groq_engine.py` |

Both are created via `transcribe/pipeline._create_engine` and share the
`engine.transcribe(path, params, progress=...)` interface.

Call-mode live transcription is intentionally a two-result flow. During capture,
the cached engine transcribes configurable short windows and emits a fast draft.
Stop performs one last drain, saves the uninterrupted `_me.wav` and `_them.wav`,
then always runs `transcribe_call` over those full tracks. That final pass reuses
the warmed live engine (avoiding a second WhisperX model in VRAM), and its result
atomically replaces the draft. If it fails, the draft remains available for
viewing, searching, and copying while the WAV tracks remain retryable; saving,
WAV cleanup, analysis, and Q&A stay locked. Closing during Stop persists the WAVs
without starting a new background final pass.

Groq VAD calculates adaptive thresholds in 60-second analysis windows using a
robust RMS percentile, so a clipped click cannot hide quiet speech across a
long meeting. Detected spans are kept on their real timeline and grouped into
continuous upload windows of at most 600 seconds; only a speech span that
itself crosses a boundary uses the configured 2-second overlap. Frame RMS is
calculated in a vectorized pass; chunk plans retain zero-copy views and each
window is normalized only immediately before upload, bounding extra memory to
one upload window.

## Capture health and automatic output

In Call mode, `loopback_auto` resolves the current default Windows loopback
again immediately before recording starts. `CapturedStream` tracks per-block
RMS and a session peak while capture callbacks append chunks. The bridge turns
that metadata into `channel_health` events without rescanning the recorded WAV.
High-volume `Chunk` records use slots and keep only timing, samples, and RMS;
device/rate metadata remains once on the owning `CapturedStream`.
The callback and health monitor share that stream's lock, so live snapshots do
not race with chunk appends.
No callbacks for 3 seconds is `missing`; 15 seconds below -50 dBFS is `silent`.
These states warn the user but never stop recording or automatic transcription.
The persistent warning is a list of message-key payloads (one per affected
channel); an empty list is normalized to the absence sentinel before it crosses
the bridge, preventing a blank warning banner.

## Threading model (important)

`gui/host.py` starts the `pywebview` event loop; `app.py` is a thin entry that
calls `gui.host.run()`. Transcription, optional OpenRouter analysis, and
transcript Q&A run in separate **daemon worker threads**. Workers never touch
the DOM; they post events (`status` / `progress` / `error` / `done`,
`analysis_*`, and `question_*`) onto `self._events`,
which the frontend drains via `api.poll()` (a ~120 ms timer loop in
`frontend/src/lib/bridge.js`).

One admission lock allows **one processing job at a time**: transcription,
meeting analysis, or a transcript question. While one is running, conflicting
recording/processing requests and configuration mutations are rejected. Each worker releases its
state into `ready` or `error`; a failed transcription keeps its WAV inputs for
retry. A monotonic generation token (`self._gen`) additionally prevents stale
transcription events from leaking into the UI. The explicit New-recording UI
action clears the previous timer, channel health, warning, transcript, analysis,
Q&A, and current-meeting flags without deleting files. Once capture starts
successfully, the backend also clears its previous retryable-WAV handle before
publishing the new session state. Starting a new recording, transcription, or
speaker remap invalidates previous analysis and Q&A history.

Stopping has a separate admission gate. The first Stop call changes the public
recording state to `saving` before WAV I/O starts; repeated Stop calls are
idempotent until persistence finishes. This prevents one long in-memory session
from being written and transcribed multiple times when the bridge receives
several clicks during a slow save.

Analysis and Q&A are local-first by default: no transcript leaves the machine
until the user explicitly starts an optional action. `analysis/openrouter.py`
formats speaker turns with timestamps, splits long input at segment boundaries, asks
for a strict JSON schema when the selected model supports it, otherwise embeds
the same schema in the prompt and validates the returned JSON, then consolidates
multi-part results. The random
`openrouter/free` router remains the default; the user may explicitly pin a
free or paid model. Q&A uses
the transcript as its only factual source, returns timestamped evidence, keeps
up to 50 UI entries, and sends only the last six exchanges as follow-up context.

Before analysis, the bridge applies the real 24,000-character chunk plan and
combines it with current catalogue prices to return deliberately broad request,
token, usual-time, and cost ranges. Estimation does not send the transcript.
Provider queues, tokenizers, and automatic retries can exceed the displayed
range, so it is never presented as a billing guarantee.

Saved-meeting history is filesystem-backed and local. `output/*.json` remains
the source of truth; `output.list_saved_meetings` derives compact metadata and
skips malformed files, while `load_saved_meeting` validates the exact stem and
reconstructs `Segment` objects plus optional saved analysis. Loading is rejected
during recording or processing and does not alter the existing output schemas.

OpenRouter requests use `data_collection=deny` by default. Because some free
endpoints may train on or retain prompts, they remain unavailable until the
user explicitly enables data collection in the app and permits free-model
training in the OpenRouter account privacy settings. The app never relaxes this
policy silently. Temporary transport failures and received-but-invalid model
results use separate bounded retry loops (three attempts each); permanent key,
privacy-policy, and other client errors fail immediately.

The settings bridge fetches OpenRouter's current model catalogue and exposes
all current models that accept text and return text-only results. Free and paid
models are marked separately, structured-output capability and context size are
preserved for UI sorting, and paid entries include the current input/output
price per million tokens. The `openrouter/free` random router remains the
default, and manual model IDs remain available if catalogue loading fails or a
model is not listed. Selecting a paid model requires explicit UI confirmation.

The backend recording timer comes from `RecordingSession.elapsed()` rather than
a browser wall clock. Pause intervals therefore do not advance it. WAV storage
usage is rescanned after each save/delete and sent as a `storage` event; cleanup
is restricted to direct `recordings/*.wav` files and is unavailable while busy.

The Svelte frontend is single-threaded; all state crosses the pywebview bridge
one way (calls go `api.<method>()`, events come back via `poll()`). Startup waits
for `pywebviewready` before reading persisted state. The plain-browser fake API
is Vite-dev-only and is compiled out of the desktop production bundle.

### Localization (i18n)

The backend is locale-agnostic: it never translates. Every user-facing event
(`status` / `warn` / `error` / `capture_warning`) and method-error return carries
a locale-agnostic `{key, params}` message payload built by `_msg()`. The
frontend owns all translation: `frontend/src/lib/i18n.js` is the single source of
truth (the `en` / `ru` dictionaries plus `translate` / `translatePlural` /
`translateMsg` helpers), and `frontend/src/lib/i18n.svelte.js` exposes derived
translator stores consumed as `$t` / `$nt` / `$msg`. Persistent event payloads
remain untranslated in frontend state and are resolved only during component
rendering, so an active status, warning, or error follows runtime locale changes.
The active locale is `ui_language` (from `settings.json`; `"en"` whenever no explicit
preference exists, including a migrated pre-key file) and is surfaced in
`get_initial_state()["ui_language"]`, switched at runtime via the Settings
language selector through `WebApi.set_ui_language`. `mode` / `engine` are
exchanged as keys and device lists as `[{name, automatic}]` so the frontend
renders them through the same dictionary. Credential verification results and
known provider errors follow the same key-payload contract; provider/model IDs
remain locale-neutral and acquire friendly labels only in the frontend.

## Runtime layout and Windows delivery

Source runs use the repository root for resources and writable data. Frozen
releases split those concerns: PyInstaller's immutable `_internal` tree contains
the compiled frontend, icon, Python runtime, audio stack, and local ML/CUDA
runtime, while `%LOCALAPPDATA%/MeThemRecorder` contains settings, credentials,
logs, source recordings, saved meetings, and downloaded model caches. The
`ME_THEM_DATA_DIR` override exists for portable diagnostics and frozen smoke
tests. Startup migration copies only missing legacy settings, credentials, and
saved-meeting files; it never overwrites current data or synchronously copies
multi-gigabyte WAV/model directories.

`BuildRelease.cmd` is the canonical no-options release entry point; it invokes
`tools/build_release.ps1` with the complete clean profile: frontend build →
pytest → Windows version metadata from the canonical `APP_VERSION` →
PyInstaller `onedir` → frozen ML/audio/resource smoke test → Inno Setup →
isolated install/installed-runtime/uninstall smoke test → SHA-256 manifest.
The smoke installation uses a separate AppId and data root, so it cannot replace
the developer's normal installation or user data. Diagnostic skip flags remain
available only when calling the PowerShell implementation directly and are
recorded in the manifest.
The one-folder package is deliberate because the Torch/CUDA runtime is several
GiB and a one-file executable would extract that payload on every launch.
Inno installs per-user under `%LOCALAPPDATA%/Programs/MeThemRecorder`, registers
Start-menu/uninstall integration, always shows the destination selection and
Ready-page path, and leaves the separate data root intact.

## Known limitations

- **Clock drift:** mic and loopback are independent clocks; drift up to ~50 ms
  per hour, compensated via chunk timestamps (not perfect).
- **Bluetooth HFP:** hands-free headsets expose no loopback; the GUI warns.
- **Groq overlap:** a 2 s overlap is used when a continuous speech span crosses
  a 600 s boundary; seam duplicates are removed heuristically by
  `_dedupe_overlap` (not perfect).
- **Live transcription is Call-mode only:** it transcribes the mic + loopback
  channels in independent windows during the recording; Room mode stays
  sequential because per-chunk diarization would drift. The live text is a draft;
  the final transcript always comes from a separate pass over the saved continuous
  WAV tracks. Full realtime streaming is not implemented.

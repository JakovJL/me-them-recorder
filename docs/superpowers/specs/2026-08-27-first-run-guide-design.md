# First-Run Guide — Design

Date: 2026-08-27
Status: approved design (brainstorm complete), pre-implementation
Related: AGENTS.md versioning/docs rules, `FRONTEND.md`, `BACKEND.md`

## Problem

A fresh install currently opens with the LocalSetupDialog (component/size
consent: multi-hundred-MB download or Later→Cloud+key), then drops the user
onto a console-like screen full of dropdowns where starting a recording is
not obvious. The "first five minutes" — the moment that decides perceived
quality for a non-technical user — is friction.

## Goal

Get a new, non-technical user to a running first recording in about a
minute, with the heavy setup (Whisper model download / Groq key) started in
the guide and finishing in the background, so the first Stop can transcribe.

## Decisions (agreed during brainstorm)

1. **Hybrid approach**: a Dialog-based wizard makes the choices (scenario →
   mic check → transcription path), then hands off to the real main screen
   (pulsing record dial + toast). No full-screen wizard, no coach-marks over
   the live UI.
2. **Guide ends at "recording started"**; heavy setup is triggered at the
   path step and completes in the background.
3. **Local first-run model is `whisper-small` (480 MB)** regardless of the
   sidebar default; the user upgrades to larger models later in the sidebar.
4. **Audience**: fresh installs (guide flag unset, no saved meetings) get
   the dialog; "stuck" installs (multiple launches, zero meetings, flag
   unset) get a soft re-engagement card; a Settings entry re-runs the guide.
5. **The cold-start LocalSetupDialog is replaced by the guide**; its
   disclosure (what is downloaded, sizes) is embedded in the path step.
   LocalSetupDialog stays as the on-demand fallback (`needs_local_setup`
   flow, repeat prompting when Local/Room lacks components).

## Non-goals

Accounts/registration, telemetry, video, automatic scenario detection,
pyannote/diarization onboarding, changes to post-Stop flows.

## User journey

1. **Scenario**: two cards — "Online calls" (mode `call`: mic + system
   loopback) and "In-room meetings" (mode `room`: mic only). The room card
   is disabled with an honest note when the machine is GPU-blocked
   (`_room_blocked_by_device`).
2. **Microphone check**: new backend capability
   `test_microphone_start(device_id)` / `test_microphone_stop()` opens the
   input for a few seconds and publishes level events only — no files, not
   a recording. UI shows the device name and a live meter. Missing device /
   denied access shows guidance and a Windows-settings hint, but continuing
   is allowed.
3. **Path**: two cards.
   - *Local & private*: embedded disclosure (replaces the consent dialog):
     "Whisper small, 480 MB, downloading now" with inline progress; selects
     engine `local` + model `whisper-small` and starts
     `download_model("whisper-small")` immediately (background).
   - *Cloud Groq*: key paste field validated via the existing credentials
     verify path; honest notice that audio goes to the provider; selects
     engine `groq` (mode `call`).
4. **Hand-off**: the dialog closes; the main screen shows a one-time
   pulsing hint on the record dial plus a toast with the actual configured
   start hotkey. The model download continues in the background; pressing
   record before it finishes shows the existing honest "preparing model"
   state.

## Components

### Frontend
- `FirstRunGuide.svelte` on the existing `Dialog` shell; the step machine
  is extracted into a pure helper module (`frontend/src/lib/guide.js`:
  step order, can-advance predicates, per-step state) so it is node-testable.
- `guideState` store (open, current step, mode card/stuck).
- Dial pulse: one-shot highlight in `Recorder.svelte` (reuses existing
  hover/ignite motion machinery) + toast via `showToast`.
- i18n: every user-facing string in all 15 locales.

### Backend
- `test_microphone_start` / `test_microphone_stop` bridge methods: open the
  input via the existing audio device layer, publish level events, save
  nothing; fail with known message keys (no device / access denied).
- `complete_first_run_guide` bridge method: sets
  `settings.first_run_guide_done = True` and
  `settings.local_runtime_prompt_seen = True` (the guide inherits the
  consent dialog's "seen" role), persists settings.
- New settings keys (additive, migrated defaults):
  `first_run_guide_done: bool = False`, `launch_count: int = 0`
  (incremented once per host process start).
- `get_initial_state` gains `first_run_offer`: `"fresh"` / `"stuck"` /
  `null`, computed by the backend as the single source of truth:
  - flag unset + no saved meetings + `launch_count == 1` → `"fresh"`;
  - flag unset + no saved meetings + `launch_count >= 3` → `"stuck"`;
  - otherwise `null` (in particular launch 2 stays quiet — the user already
    said "later" once; the stuck card picks them up from launch 3).
- Settings → General entry "Run setup again" opens the guide regardless of
  the flag (completion re-sets the flags).

### Fallbacks kept
- Guide dismissed (X): flags untouched; the existing `needs_local_setup`
  consent still guards a local recording, and repeat prompting for missing
  components is unchanged.
- Groq path without a working key cannot finish step 3 (inline validation
  error), same error keys as today.

## Testing

- **pytest**: migration defaults for the new settings keys; the
  `first_run_offer` predicate matrix (fresh / stuck / null / history
  non-empty suppresses); `complete_first_run_guide` flag effects; mic-test
  lifecycle with a mocked device (start → level events → stop, no files).
- **Node**: guide step-machine helper (order, can-advance, stuck mapping);
  i18n key parity; one-shot dial hint flag.
- **Visual (mandatory, see workflow memory)**: fresh-install simulation
  needs storage isolation — add a test-only env override in `storage.py`
  (e.g. `ME_THEM_HOME`) redirecting the writable root; then screenshot every
  guide step, the hand-off pulse, and the stuck card; restore afterwards.
- **Docs in the same commits**: `FRONTEND.md` (new component/store/bridge
  methods), `BACKEND.md` (mic test, settings keys, predicate), README +
  AGENTS version line per the release that ships it.

## Risks / notes

- The repo/dev instance shares the user's real meeting history — visual
  guide testing must run against the isolated storage root, never the real
  profile.
- `whisper-small` quality is below `large-v3-turbo`; the guide says so in
  one honest sentence and points at the sidebar switch for later.
- A Room-scenario user gets mode `room` but not pyannote onboarding: until
  they download a pyannote model (Settings → Models, HF token), their first
  transcript is plain text with the existing honest speaker-separation
  warning. The guide's room card says so in one line.
- LocalRuntime/index edges stay untouched: the guide uses the same
  `download_model` pipeline (resumable, verified manifests) as the sidebar.

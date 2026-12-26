# Headset on the disc: implementation plan

> Tasks 1-4 are done in alpha.407 (2026-12-26). Task 5: the first pass with the
> owner's headset found BUG-118, fixed on 2026-12-27. Repeat it with sound
> playing; then the spec and this plan go to the archive.

**Goal:** the recorder shows which microphone and output the recording really
uses; a headset appears on the disc when Windows sees it and lights up when the
recording has moved to it.

**Design:** [spec](../specs/2026-12-26-headset-on-disc.md) (states, geometry,
device kinds, acceptance). **Covers:** CAP-001, REC-001, NFR-005, REC-008 (new).
**Version:** a new feature, so the prerelease counter goes up by one.

## Facts this plan relies on

| Fact | Where |
|---|---|
| Windows names the kind of every endpoint; the existing reader can fetch it, 2.7 ms for all devices | probe on the owner's laptop, 2026-12-26 |
| `resolve_endpoint`, `_mic_endpoint` and the `switch` answer know the Rust microphone; its outputs are only in the log | `audio/rust_capture.py`, `audio-runtime/src/outputs.rs` |
| The usual recorder moves the system sound itself (`switch_to_endpoint`); its default microphone is moved by Windows, and by the recorder when Windows gets it wrong (BUG-118) | `audio/capture.py`, `audio/output_follow.py`, `audio/mic_follow.py` |
| Nothing notices a device change before Start; PortAudio keeps its device list while the level meter is open | `gui/web_api.py::_start_recording`, `audio/capture.py::switch_to_endpoint` |
| The page restarts the level meter when a device label changes | `Recorder.svelte::discRestartOn` |
| The plate is a cached layer; the canvas has free room at the sides, none on top | `lib/disc-plate.js`, `ConversationDisc.svelte::resize` |

## Task 1: device kinds

`audio/device_kind.py`: a pure `describe(output, microphone) -> Worn` with
`on_ears`, `boom`, `out_kind`, `mic_kind` (`speakers`, `headphones`, `headset`,
`display`, `built_in`, `external`, `other`); `OutputMeters` returns FormFactor,
JackSubType, ContainerId and adapter name of the two default endpoints.
Tests: the table of the spec, unknown values, no device at all.

## Task 2: what is seen and what is used

- `devices_in_use()` on both recording sessions; the Rust worker adds its open
  outputs to the snapshot.
- One watcher thread, twice a second, while the window is visible or a
  recording runs. It publishes `audio_devices` (`seen`, `used`, recording
  second) on a change only.
- Before Start a change closes the system-sound probe, renews the device list
  and publishes `devices`; the page then reopens the meter by itself.
- Fixes BUG-116: Start closes the system-sound probe before it reads the list.

Tests: event only on a change, seen before used, a chosen device, unplugging,
hidden window, Start after a change.

## Task 3: words

Legend shows the kind, the tooltip the full name; the four-second line with
**Switch** for a chosen microphone, before Start only: it sets the automatic
choice, which the admission table locks during a recording. All strings in 15
locales.

## Task 4: drawing

- `lib/disc-headset.js`: pure state (`hidden`, `outline`, `lit`, per part),
  progress of the motion, geometry; Node tests.
- `ConversationDisc.svelte`: room above the canvas, the headset as a cached
  layer with light on top, numerals on the cups, the mark on the ring, the
  60 px variant, no replay after hiding, no motion when reduced.
- Extend the `?disc=demo` preview with the states of the spec.

## Task 5: acceptance

Built frontend, both recorders, the owner's headset pulled out and plugged in
once before Start and once during a recording: give the whole sequence before
it begins. Disc load against the previous build. Docs (FRONTEND,
FRONTEND_STRUCTURE, BACKEND, DESIGN, requirements, manual scenario), version,
release notes.

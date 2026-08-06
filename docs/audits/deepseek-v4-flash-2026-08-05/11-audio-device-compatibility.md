# Audit 11 — Windows audio-device compatibility

Scope: device enumeration, WASAPI loopback, sounddevice/PyAudioWPatch,
default-device changes, unplug/reconnect, Bluetooth HFP, sample rates, modes,
persistence, and CUDA/CPU fallback.

## Findings

### P1 — `set_devices` does not roll back after settings-save failure

Location: `gui/web_api.py:1912-1920`.

Device settings are mutated before `_persist_settings()` and the return value is
ignored. A disk-full/locked-settings failure leaves in-memory device choices
different from disk; a later save can persist the unconfirmed selection.

Suggested fix: snapshot input/loopback/auto values and restore them when save
fails, mirroring `set_local_device`.

Suggested test: make settings persistence fail and assert all device values
remain unchanged with a localized warning.

### P2 — Bluetooth HFP warning promised by docs is not implemented

Locations: `audio/devices.py:12-13`, `README.md:210`,
`ARCHITECTURE.md:399`.

The app does not detect Hands-Free/AG Audio profiles at selection time. A HFP
loopback may produce a silent `them` track and only trigger a generic post-hoc
health warning.

Suggested fix: detect HFP/Hands-Free/AG Audio names, mark/filter them in the
loopback choices, and correct documentation to match the real behavior.

### P2 — Device disappearance is warning-only, not recoverable

Locations: `audio/capture.py:150-169`, `audio/devices.py:77-105`, health logic
in `gui/web_api.py:254-292`.

Unplugging a USB/Bluetooth device can stop callbacks while the timer continues.
The app warns after the missing threshold but does not re-open/re-resolve the
device or pause with an actionable state. Stop produces a one-sided recording.

Suggested fix: strengthen the persistent warning and document that re-plug
requires Stop/Start, or implement a controlled auto-pause/reconnect flow.

### P3 — Loopback can save 44.1 kHz despite the 48 kHz contract

Location: `audio/capture.py:222-229`.

Loopback opens at the device default sample rate. WAV/FLAC can therefore be
saved at 44.1 kHz while docs state mono 48 kHz; Opus already resamples.

Suggested fix: enforce 48 kHz or document/test the exception.

### P3 — Switching to Auto retains a stale manual loopback identity

Locations: `gui/web_api.py:2074-2076`, `audio/devices.py:227-233`.

Auto mode wins at runtime, but the old manual identity remains persisted. If
the user later disables Auto, an old device may reappear unexpectedly.

Suggested fix: clear the manual identity when Auto is enabled.

## Verified safe areas

- Default loopback is re-resolved at recording start.
- Local-device persistence rollback works.
- Missing/silent health thresholds and final warnings exist.
- Mono downmix, pause/resume, CUDA→CPU fallback, Room setup guards, and
  no-silent-download preflight are covered.
- Opus resampling and atomic source writes are handled.

## Hypothetical/not demonstrated

- Exotic >2-channel loopback devices.
- Clock drift beyond the documented limitation.
- Future PyAudioWPatch API shape changes.

## Suggested order

1. `set_devices` rollback.
2. HFP detection/warning or documentation correction.
3. Actionable device-disconnect state.
4. 48 kHz loopback policy.
5. Clear stale manual identity on Auto.

No files were modified by the audit.

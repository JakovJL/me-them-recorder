# Studio waveform during speaker separation

**Covers:** REC-002, TRN-007, TRN-010

The owner selected the amber SiriWave iOS9-inspired concept shown in this chat,
`studio-phosphor-wave.html`, for a first implementation in the application.

## Composition and behavior

- During `stage === 'diarizing'`, replace the cassette with one broad amber
  waveform occupying the same scene footprint. Keep the established header,
  progress readout, elapsed time, Cancel and compact layout.
- Preserve the cassette's current appearance, size and mechanics for recognition
  and the parked model-loading presentation. Do not add a second cassette or a
  side analyzer. No viewfinder, bars, threaded lines, fabricated speaker colors,
  percentage or speaker counts.
- Use three translucent filled contours with different envelopes, phases and
  lifetimes. Rounded pulses overlap, rise and fade. Their screen blend derives
  from the existing theme accent and warm surfaces; no rainbow or hot yellow
  clipping. The background blends into the current console surface.
- The waveform is decorative indeterminate activity. Its shapes do not report
  actual audio frequencies, inference completion or speaker identities. Only
  existing real stage text/progress is exposed to assistive technology.
- Recognition to separation swaps only the scene content. The shared controls
  retain their DOM identity, focus and cancellation behavior. Completion or
  cancellation removes the scene immediately through existing store state.
- Support normal and compact scenes, 360/540 px columns, both themes and styles.
  Honor the Animations setting, `prefers-reduced-motion`, hidden documents and
  offscreen views. Park a visible frame; clean up animation and observers on
  unmount, and handle zero width or unavailable Canvas without exceptions.
- Batch imports keep the existing cassette presentation: their backend does not
  emit per-file stage events. Extending that backend contract is outside this change.

## Boundaries

No backend, bridge, transcript, speaker-label, data-format or inference changes
are added. The initial implementation was developed in an isolated worktree
based on `92ae056`. On 2026-10-18 the owner requested integration into the
primary project checkout; it was first ported onto `412cc5a` as alpha.311,
preserving unrelated files, and the accepted implementation now sits on
`codex/diarization-studio-wave-integration` including the current `origin/main`
at `2ec78bda75cd2f4adb0471579eba0daa7362b5bb`, with the feature development
version at `0.1.0-alpha.327`. This integration preserves the accepted visual
implementation and the newer main fixes.

The contour equation is based on kopiro/SiriWave's MIT-licensed iOS9 renderer;
retain its copyright and license notice in the adapted source.

## Acceptance evidence

Focused renderer lifecycle and component stage/cancel regression tests, the
mandatory frontend build, requirements link check and the earlier frameless
WebView2 application-window checks with synthetic stage injection. Synthetic
stage injection validates presentation, not actual diarization accuracy. On
2026-10-18 the owner confirmed that the waveform is finished and works in the
normally launched application; that acceptance is the owner's observation of
the real application, separate from the agent's synthetic checks and from any
agent-performed native launch.

# Me/Them Recorder 0.1.0-alpha.285

Changes since **0.1.0-alpha.277**.

## Magnetic tape during transcription

- Processing after Stop and audio import now shows a mechanical cassette.
  One continuous tape winds between fixed reels, with coherent speed, braking,
  a reading head and drive contact. Full cassettes leave with all their tape
  before a fresh cassette is seated and started.
- Three varied constructions have different spokes, vents, ribs, fasteners
  and engraved cassette numbers. Their identity survives resize, theme/language
  changes and returning to the screen. New runs get fresh combinations.
- An open scene presents the enlarged cassette without an outer UI card.
  Status is centered above it; progress, elapsed time and Cancel sit below.
  Resizing scales the mechanism and engraved details together.
- A compact scene accompanies transcript improvement/finalization while the
  existing text remains searchable and copyable through the same scroller,
  including small windows. A batch shows the current file and keeps the
  queue's existing cancellation control reachable throughout processing.
- Real progress and Cancel stay independent of the decorative mechanism.
  Finished text appears immediately; model loading and speaker separation keep
  the cassette parked. Hidden scenes stop drawing without catching up later.
- The motion stays honest at speed: fast periodic parts (spokes, rim
  perforation, capstan/roller markers) motion-blur to faint ghosts exactly at
  their aliasing threshold instead of strobing into false slow or reversed
  rotation, while slower reels keep visible spokes. Material-anchored sheen
  bands make the ribbon flow readable in both themes. The exchange flings the
  finished cassette out, seats its successor with a short damped settle, keeps
  the capstan/pinch rotation continuous across cycles, and presses the read
  head in with a short mechanical lag.
- Both themes of studio and indigo use shared material roles. Engraved labels
  work in all 15 languages. OS reduced motion and app
  Animations off keep the full static view; artwork does not add live narration.

## Fixed

- Final-only native transcription (Parakeet/GigaAM) no longer hallucinates a
  speaking "me" on a silent microphone channel. The silence gate now sees raw
  levels: previously the whole track was peak-normalized first (up to +30 dB),
  which lifted quiet room noise above the silence floor, and the decoder wrote
  fluent phantom lines across minutes where nobody spoke — a silent observer's
  34-minute interview gained 204 phantom "me" lines. Each selected span is now
  normalized on its own just before the decode, and a flat below-floor track
  saves an honest empty transcript.
- The Nemotron post-Stop/improve replay now feeds the runtime only the
  speech spans of each saved channel, gated on raw levels: silence never
  reaches the decoder, each span is normalized on its own, and decoded
  timestamps are mapped back onto the meeting timeline. Previously the
  whole track was peak-normalized first (up to +30 dB on a quiet
  microphone) and streamed end to end — the streaming decode then wrote
  fluent phantom lines across minutes where nobody spoke (the same bug
  class as the native fix above). The gate's floor adapts to each track's
  noise floor (clamped to −60…−50 dBFS), so a quiet microphone's real
  speech survives while flat silence contributes nothing.
- Local WhisperX transcription (all model sizes, both the pure-transcript
  and the Room/Online diarization pass) receives the same raw-level gate:
  only speech spans that clear the adaptive floor are normalized and fed,
  alignment and diarization see the same gated audio, and decoded
  timestamps are mapped back onto the meeting timeline. Previously the
  whole track was peak-normalized before decoding, so a silent microphone
  channel produced a fluent phantom speaker (54 lines / 953 words on a
  silent observer's interview); after the fix it saves an honest empty
  transcript while real speech — however quiet — still decodes whole.
- Picking the Groq cloud engine in a region Groq blocks no longer waits
  for a post-recording failure: the preflight probe makes one
  authenticated /models request instead of a bare TCP connect (which a
  region block passes), so a blocked region or an invalid key stops the
  engine before recording starts with a concrete reason. Groq API errors
  during transcription surface as one failure type carrying the HTTP
  status instead of a raw SDK exception. Selecting Groq in the sidebar
  runs the same probe in the background right after the pick and shows
  a localized reason next to the cloud-engine notice, so a blocked region is
  known before any recording starts.

No new dependencies, settings migration, or saved-file changes. The tape
introduces no transcription-engine changes beyond the silence-gate fixes
above.

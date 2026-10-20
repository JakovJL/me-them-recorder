# Interview live-draft answer and microphone routing — 2026-10-19

## Request

Two behaviors were reported during a Nemotron Interview recording: speech from
the system recording appeared under `me` while the user was silent, and an
interviewer line stayed gray for several seconds before Get answer became
available.

## Microphone and speaker routing

The live path assigns microphone samples to `me` and the WASAPI loopback
samples to `them` (`audio/capture.py`, `gui/web_api.py`). The screenshot's
selected microphone is `Microsoft Sound Mapper - Input`; the app log resolves
it as the default input, while the loopback is `Speaker (Realtek(R) Audio)
[Loopback]`. A read-only device query resolved that input alias to
`Microphone Array (Realtek(R) Audio)`, not Stereo Mix.

The live streaming path labels each input by its capture source and does not
identify speakers across the two streams. The code therefore does not show a
`me`/`them` swap. The most likely explanation is that the microphone array
also heard the playback from the Realtek speakers, so its recognized text was
correctly assigned to the microphone lane. This is not proven without an
isolated capture check. A headphones/direct-microphone comparison is still
needed; automatic relabeling would risk assigning actual user speech to the
interviewer.

## Gray interviewer draft

The answer controls in normal Interview and Ghost now become ready from the
current gray `them` tail. Clicking freezes that text alongside the committed
conversation for the provider request; the prompt marks it as an incomplete
live draft. Ghost Quick and Full receive the same snapshot, and retry reuses
the original snapshot. New recognition updates do not trigger a request. The
tail stays out of the saved transcript and `.interview.json` segments until
the recognizer commits it normally.

## Verification

- Regression-first check: the new backend and UI cases failed before the
  implementation because the live tail was not stored for requests and did
  not enable the controls.
- Focused Python: 77 passed across interview, bridge, and tier tests.
- Full frontend suite: 941 passed, 0 failed.
- `python tools/req.py --check`: 68 requirements, 43 acceptance criteria, 50
  manual scenarios; no drift reported.
- `cd frontend && npm run build`: passed. The existing build emitted unrelated
  accessibility/unused-CSS and large-chunk warnings.
- `git diff --check`: passed; Git printed only CRLF normalization notices.

Physical validation of a gray-before-white click during a live call, saved
archive after Stop, and the microphone bleed hypothesis remain pending. The
active recording shown in the screenshot was left untouched; no provider call
was made.

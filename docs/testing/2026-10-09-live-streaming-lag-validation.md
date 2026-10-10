# Native live transcription lag — alpha.289 validation

Covers: TRN-003, REC-004, NFR-008.

Follow-up: the owner reproduced growing lag in alpha.290 after restart.
The short replay below was insufficient to establish capacity for that
scenario. See [the alpha.291 throughput investigation](2026-10-09-native-live-throughput-validation.md)
for the new measurements and native-context policy.

## Failing path and independent review

The source app used Nemotron Q4 on `Vulkan1`, with no cached WhisperX
engine, on AC power. The actual live worker was sampled for 12 seconds:
566 of 598 worker samples were in synchronous native requests; 514 were
feeding ME and 52 THEM. The interview commit hook accounted for two
samples. The quiet microphone sample had PCM16 RMS 11.48. This was a native
work/queue problem, rather than evidence of a slow interview provider call.
The recording log eventually reported peak/final lag of 486.4 seconds.
Both source tracks were saved after Stop.

Codex reviewed OpenCode's changes independently and corrected a finite
Stop drain cap, growing timestamp-map recomputation, advancement of
processed counters before inference returned, and native final-word
handling. The installed runtime's `complete_word_boundary` backs to
whitespace even when three full hypotheses agree: a terminal word can
remain tentative indefinitely until a later word or actual finalization.
An earlier mock incorrectly committed that terminal word and could not
prove real native behavior. New lifecycle tests model that boundary,
per-stream finalization, and the reset input counter on a fresh begin.

The conservative gate floor must also remain separate from definite-speech
lag accounting. In the first 600 seconds of the saved mic track, 387 of
1875 windows were above the gate's quiet predicate, but only two reached
the existing stronger RMS speech threshold. Counting every gate-open
window as missing speech fabricated 123.84 seconds of stall despite a
processed input queue. The corrected counter preserves weak audio for
inference and onset timing, while low-level room tone does not inflate
missing-text lag. A real capture-clock backlog is still visible at any level.

## Automated checks

| Check | Result |
| --- | --- |
| Audio/streaming/lag/worker/output isolation regressions | 98 passed, 7.57 s |
| Full Python suite | 1469 passed, 57.89 s |
| Frontend suite | 771 passed, 35 files, 74.66 s |
| Frontend build | Passed; existing CSS/a11y and bundle-size warnings remain |
| Requirement links | 61 requirements, 36 acceptance criteria, 43 manual scenarios; passed |

Regressions cover whole-chunk sample continuity, bounded alternating drains,
a Stop backlog of 10001 slices, quiet pre-roll, quiet speech, a held
one-word reply becoming durable before Stop, later replies reopening only
their own stream, residual speech at Stop, locale/context preservation,
true onsets and capped ends, the slower channel's backlog, in-flight
native work, and low-level input without fabricated missing-speech lag.

## Real installed native engine

All audio processing was local, with the installed Q4 GGUF and
`transcribe-cpp-0.2.3-63a44d9-protocol-1-livefix3`, backend `Vulkan1`.
The ordinary app and its saved source files were left intact. The audio
and transcript were not sent to OpenCode or an external ASR/LLM provider.

### Synthetic capture-paced control

28 seconds: an English question on THEM, quiet ME, then a quiet spoken
`Yes` with PCM16 RMS about 110. The real native decoder recognized both
texts, and `Yes` became durable before Stop after the fix. The latest
controlled run took 28.078 seconds including pacing; peak measured
coordinator lag was 1.151 seconds. ME made 10 native feeds and THEM 28.
Feed work totaled 5.687 seconds; begin/finalize were instrumented separately.
This is a short behavior check, not proof of long-session capacity.

### Saved paired recording, accelerated

The full common span of a locally saved Call was replayed through the
production bounded drain with real native inference: 2299.266 seconds
(38:19.266), 110364768 original 48 kHz frames per track. The mic source
has an additional 928-frame overhang (19.3 ms) beyond that common span;
the benchmark excluded that overhang and did not alter either source file.

Wall time was 1171.328 seconds (19:31.328), RTF 0.5094. The runtime
completed without rewriting committed text or raising a pipeline error.
Before and after Stop there were 16 ME and 264 THEM segments; all segment
timestamps satisfied `0 <= start <= end <= replay duration + 0.25 s`.
This demonstrates ongoing two-channel native output, not an accuracy score:
there was no human-verified reference transcript for this recording.

| Native operation | Calls | Total seconds | p95 seconds | Maximum seconds |
| --- | ---: | ---: | ---: | ---: |
| ME feed | 4139 | 463.923 | 0.193 | 1.002 |
| THEM feed | 5792 | 684.485 | 0.192 | 0.911 |
| ME begin | 261 | 4.589 | 0.045 | 0.059 |
| THEM begin | 17 | 0.319 | 0.044 | 0.045 |
| ME finalize | 261 | 7.174 | 0.045 | 0.127 |
| THEM finalize | 17 | 0.477 | 0.041 | 0.043 |

This replay was already running when the low-level-noise lag counter was
corrected. Its old indicator peaked at 150.256 seconds and is not a result
for the final counter. The measured inference/timestamp behavior was unchanged
by that counter correction. A queue model using actual pass costs peaked at
28.528 seconds while the full Python/Node suites ran concurrently, versus
2.541 seconds before that additional load. These are modeled queue figures
from an accelerated replay, not observed live-window delays. Later passes
and the end-of-file drain continued; the runtime did not stop emitting text.

### Final code through the production live worker, capture-paced

Passed: a 300-second excerpt starting at source position 690 seconds,
covering mic conversation and system speech, supplied in 1024-frame capture
blocks at the original 48 kHz rate. This calls `_run_streaming_live` itself,
including its normal coordinator construction, bounded drains, live events,
lag publication, interview-disabled commit hook, and Stop drain. Only capture
devices and the UI receiver are substituted. Native inference is real.

Wall time was 300.031 seconds including pacing and the final drain.
The worker did not fail. All 14400000 source frames per track were supplied;
12 ME and 46 THEM segments were durable before Stop and remained after Stop.
All timestamps were valid. The worker emitted 683 live-delta events and
264 lag readings. Maximum published lag was 3.2 seconds, with the last
measured reading before exit at 1.3 seconds; the routine 30-second samples
after the initial speech were 0.2–0.8 seconds. There was no sustained growth.
The exit reset to zero is excluded from the last-measured figure.

ME made 717 native feeds (86.027 seconds total, p95 0.184 s, maximum
0.459 s); THEM made 880 (110.958 seconds, p95 0.175 s, maximum 0.510 s).
ME begin/finalize ran 34 times each, THEM five times each. The other
ordinary app's native runtime stayed idle throughout this test.

This is evidence for the final live worker and corrected lag counter on
a real recording. It remains a replay with paced capture blocks, not a
physical-microphone or WebView2 interaction test.

## Remaining acceptance boundary

The currently open user window loaded alpha.288 before these changes and
needs a restart to load the new backend. Physical audio-device callbacks,
pause/resume, screen-reader behavior, and live acceptance in that restarted
WebView2 window have not been checked in this run. No new runtime/model assets
were built or published, and no commit was made.

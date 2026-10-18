# Ghost — real provider smoke, 2026-10-19

Covers: INT-009, INT-010.

Version: alpha.336 (`acaf2dc`). These are real network requests through the
current tier configuration resolver and `analysis.interview`, using existing
configured credentials. The input was one synthetic public question about
testing HTTP status codes, an empty CV/position/history and a generic English
response preference. No saved recording, personal transcript or CV was sent.
Settings/credentials were read but not changed; provider overrides existed only
in the diagnostic child process. No key, server address or answer text is saved
in the result summaries.

## Observed results

“First answer” means the first nonempty answer field delivered by the analysis
stream callback. It is not microphone-to-text latency, raw first-byte latency,
or WebView2 paint latency. Each row is a single short-input observation, not a
benchmark or a stable model/provider ranking.

| Route / requested model | Tier | First answer, s | Completion, s | Result |
| --- | --- | ---: | ---: | --- |
| Cerebras / `gpt-oss-120b` | Quick | 0.562 | 0.609 | Nonempty answer; 645 reported total tokens |
| Cerebras / `gpt-oss-120b` | Full | 0.563 | 0.703 | Separate answer/details; 1008 tokens |
| OpenRouter / `deepseek/deepseek-v4.1-flash` | Quick | 3.109 | 12.875 | Answer/details; 551 tokens |
| OpenRouter / `deepseek/deepseek-v4.1-flash` | Full | 11.094 | 48.094 | Answer/details; 1664 tokens |
| Active Custom profile / `gpt-6-luna` | Quick | 35.734 | 35.906 | Nonempty answer; 514 tokens |
| Active Custom profile / `gpt-6-luna` | Full | 4.016 | 4.578 | Answer/details; 671 tokens |
| Groq / `groq/compound` | Quick / Full | — | 0.297 / 0.265 | Both returned HTTP 403 before content; access/compatibility not established |
| Groq primary → Cerebras reserve | Full | 0.766 | 0.813 | Success with `fallback_used=true`, actual provider `cerebras`, actual model `gpt-oss-120b`; 917 tokens |

The initial Cerebras, OpenRouter and Custom checks admitted each pair
concurrently on the same synthetic input. The first diagnostic used a 45-second
client cancellation budget: OpenRouter Full had emitted answer text by 21.219 s
but was not finished at the deadline; Custom Full had no answer yet. Both were
then tested separately with a 180-second diagnostic budget and completed, as
shown above. These diagnostic limits were not added to the product; Full has no
latency promise in the spec.

For the later Full checks, transport callback timing was also observed.
OpenRouter first emitted reasoning at 0.750 s and content at 11.094 s; its first
answer preview arrived at the same measured content time. Custom first content
and answer preview both arrived at 4.016 s. There is no measured preview-parser
delay in those observations. The large difference between the two Custom runs
is not attributed to a particular cause; no claim about caching or provider load
is made from this sample.

Groq 403 is recorded as an external access failure, not a proven application
regression. No account, privacy, proxy or provider setting was altered to work
around it. The separate reserve check used the failing Groq primary and an
explicit Cerebras reserve; no response content from different providers was
combined. Primary success on the other routes kept `fallback_used=false`.

## Reproduction evidence / limits

Local script: `%TEMP%/ghost-provider-smoke-20261019.py`.
Sanitized results: `%TEMP%/ghost-provider-smoke-20261019/`:

- `result-cerebras.json`
- `result-openrouter.json`, `result-openrouter-full-180.json`
- `result-custom.json`, `result-custom-full-180.json`
- `result-groq.json`, `result-groq-full-90-reserve-cerebras.json`

The script prints only provider/model, timings, character counts, token counts,
fallback/cancellation flags and sanitized error classification. Streaming timing
instrumentation only observes callbacks; it does not modify request payloads.

This closes a real short-input primary/reserve transport smoke on the available
routes. It does not close real Call/Nemotron, long conversation/CV budget,
conferencing, physical shortcuts, Windows 11/mixed DPI or owner visual acceptance.
Those remain in [the framework report](2026-10-18-interview-ghost-mode.md).

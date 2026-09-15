# Summary generation UX overhaul — empty state, honest usage, 128k chunks, streaming phases

Date: 2026-09-14 · Status: approved by user in chat; spec awaiting review
Visual reference (approved): `mockups/summary-phases.html`

## Problem

The Summary tab's empty state promises numbers we do not honestly compute
(time corridor, cost corridor built on heuristic token counts that ignore
reasoning tokens), shows a confusing "1 request" fact without context, and
its action hierarchy puts a setting (reasoning toggle) above the primary CTA.
During generation the UI is blind: the transport is blocking, so the app
shows a fake skeleton until the whole response arrives. Real provider `usage`
data (including OpenRouter's computed cost) is discarded on every request.

`MAX_CHUNK_CHARS = 24_000` characters dates from small-context models; the
median OpenRouter catalog context today is 256k tokens and the user's model
(deepseek-v4-flash) is 1.3M. Measured on the user's 141 saved meetings:
17 exceed 24k chars (36 requests for the 16 hour-long ones), only 1 exceeds
64k, none exceeds 128k. The single largest transcript is 71,160 chars / 2.2 h.

## Decisions locked with the user

1. Empty state: `[Размышления: вкл] [Создать резюме]` on one row, both
   without icons.
2. Pre-flight cost estimate is removed (we cannot compute it accurately).
   Real usage from the provider replaces it in the result footer.
3. Pre-flight time estimate is removed (models reason differently per
   context); removed from the loading state too.
4. The whole estimate card is removed (time and cost were its content;
   parts are visible in progress and footer). The caption under the CTA
   («Транскрипт будет отправлен выбранной облачной модели») is removed.
5. Chunk ceiling raised to 128,000 chars with a model-aware cap;
   Custom API keeps today's static 24,000.
6. Streaming phases UI per the approved mockup: stepper, phase icon,
   live reasoning tail, received-chars counter, parts meter, elapsed timer.

## Batch 1 — honest empty state, real usage, 128k cap

### Frontend (`SummaryView.svelte`)

- Empty state keeps title + description only, then the one-row action pair
  (ghost reasoning toggle + primary CTA), no icons, no card, no sent-note.
- All estimate code paths removed from the component: `refreshEstimate`,
  signature watcher, `compactNumber` / `timeRange` / `timeValue` /
  `tokenRange` / `costRange`, the estimate card markup, and the
  «Обычно …» line in the loading state.
- Loading state (interim, replaced by phases in batch 2): title + description,
  progress bar with `analysis_progress` parts, Cancel.
- Result footer (key `summary.model`) appends real usage when present:
  `Модель X · 2 части · 18 400 токенов · $0.013`. Tokens formatted with the
  existing thousands key; cost shown as a plain USD amount — two decimals
  when ≥ $0.01, three below (`$0.013`) — omitted when zero/absent (free
  models, Custom, local). Old saved analyses
  without usage render exactly as today.

### Bridge / backend

- `analysis` transports stop discarding `usage`. Every successful HTTP
  response contributes `prompt_tokens` / `completion_tokens` (and OpenRouter's
  `usage.cost`, USD, computed by the provider) to a per-generation accumulator
  covering all parts, the merge request, and every retry that produced a 200.
  Failed attempts contribute nothing (usage arrives only with a completed
  response). The accumulated `usage` dict is persisted into the analysis
  result alongside `model` / `model_name` / `parts`. Q&A and glossary draft
  are out of scope.
- One logger line after each generation: provider, model, parts, tokens,
  cost when known (the long-standing "log usage" offer, now green-lit).
- Chunk cap: `analysis/core.py` accepts a per-call `max_chars`; the bridge
  resolves the selected OpenRouter model's `context_length` from
  `_openrouter_models_cache` (refreshing the catalog when the model is
  missing) and computes `cap = min(128_000, max(24_000, context_length // 2))`.
  Unknown context (fetch failure, free router) → 24,000. Custom API → 24,000.
  The cap applies to summary and Q&A alike (shared `_chunk_transcript`).
- Static HTTP timeout scales with input until batch 2 replaces it:
  `120 s + 30 s per additional 24k chars` above the first chunk.

- `get_analysis_estimate` / `estimate_analysis` become unused by the UI but
  stay (removing a public bridge method is breaking; revisit at 1.0).

### i18n

New keys (`usageTokens`, cost suffix if needed) in all 15 locales; removed
keys (`summary.volume`, `summary.usual`, `summary.cost`, `summary.estimating`,
`summary.estimateUnavailable`, `summary.tokensApprox`, `summary.sec`,
`summary.min`, `summary.sentToCloud`, `summary.shortTranscript`,
`summary.request` — verify exact list against remaining usages in Q&A before
deleting).

## Batch 2 — streaming transport and live phases

### Transport

- `analysis/openrouter.py` and `analysis/custom_api.py` send `"stream": true`
  (Custom adds `stream_options.include_usage`), parse SSE lines incrementally
  via the same urllib stack, and accumulate `delta.reasoning`
  (OpenRouter normalization; `delta.reasoning_content` for DeepSeek-style
  Custom servers) and `delta.content`. A shared SSE line-reader in
  `analysis/core.py` handles partial lines and `[DONE]`.
- Cancel becomes immediate: the cancel event is checked between lines and
  closes the connection.
- Timeout becomes an idle-gap guard: no bytes for 90 s → abort and retry
  (existing retry/backoff rules); no total-duration cap. A server that
  rejects streaming (Custom) falls back to the current blocking call with a
  single honest phase.
- Usage is read from the final stream chunk (OpenRouter sends `usage` in it;
  Custom with `include_usage`).

### Bridge protocol

- New event `analysis_phase` next to `analysis_progress`:
  `{phase: send|reason|write|merge|finalize|done, part, parts, chars?}`
  plus a throttled (≤4/s, matching the live-drawer budget) rolling reasoning
  window of the last ~350 characters — never the full reasoning text.
- `finalize` covers the local post-pass (JSON parse, glossary rewrite, save);
  `merge` is emitted only when parts > 1.

### Frontend (`SummaryView.svelte` + `lib/analysisPhases.js`)

phase state machine extracted into a pure lib module (node-testable), view
per the approved mockup: stepper with the merge step hidden for single-part
runs; 56px icon crossfade with breathing while tokens flow; reasoning tail shown
only while reasoning deltas arrive (naturally gated by the existing
«Размышления» switch — when it is off, the phase is skipped); shimmer + char
counter while writing; deterministic parts fill with flow stripe; elapsed
timer; Cancel; done state with result rows and the usage footer.

## Live verification gate

Before shipping batch-2 claims: probe `deepseek/v4-flash` streaming once and
confirm (a) `delta.reasoning` actually arrives, (b) `usage` appears in the
final chunk, (c) idle-gap behavior under a stalled stream. Probes log into the
same investigation notes as the α.210 reasoning-skip work.

## Out of scope

Q&A phases/display, glossary draft streaming, local-provider summaries
(none exist), per-request cost history, any redesign outside the Summary pane.

## Tests

- pytest: SSE reader (chunk splits, partial lines, `[DONE]`, malformed),
  usage accumulation (parts + merge + retry), usage persistence and footer
  shape, cap formula (known/unknown context, free router, Custom), timeout
  scaling, phase event emission/throttling, idle-gap retry.
- node: `lib/analysisPhases.js` reducer (phase order, merge hidden at 1 part,
  tail gating, done transition), i18n key parity (existing suite).

## Versioning, docs, packaging

Batch 1 = `feat:` → alpha.212; batch 2 = `feat:` → alpha.213. Same-commit doc
updates: FRONTEND.md (bridge contract + component list), BACKEND.md
(transports, cap, usage), ARCHITECTURE.md (pipeline shape), README.md +
AGENTS.md release lines and test counts, PLANS.md status.

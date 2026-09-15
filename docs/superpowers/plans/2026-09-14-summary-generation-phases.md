# Summary Generation Phases Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement the approved spec `docs/superpowers/specs/2026-09-14-summary-generation-phases-design.md`: an honest empty state, real provider usage in the summary footer, a 128k model-aware chunk cap, and a streaming transport with live generation phases (two shipped batches).

**Architecture:** Batch 1 is frontend surgery + a usage accumulator around the existing `request_json` seam in `analysis/core.py`. Batch 2 turns both HTTP transports into SSE readers that report deltas through a new `analysis_phase` bridge event, consumed by a pure phase-reducer module and a mockup-mirroring loading view.

**Tech Stack:** Python 3.12 stdlib (urllib), Svelte 5, Vite, pytest, `node --test`.

## Global Constraints

- Spec: `docs/superpowers/specs/2026-09-14-summary-generation-phases-design.md`. Mockup (approved, batch-2 UI source of truth): `mockups/summary-phases.html`.
- Versioning: batch 1 squashes to one `feat:` commit bumping `config.APP_VERSION` `0.1.0-alpha.211` → `0.1.0-alpha.212`; batch 2 → `0.1.0-alpha.213`. Sync the string into `README.md` "Current release" and the `AGENTS.md` note in the same commit.
- Every user-visible string goes into **all 15** locale files under `frontend/src/lib/i18n/locales/`. Removing a key removes it from all 15.
- One clean commit per batch: tasks below commit incrementally, then the batch's final task squashes them (`git reset --soft <batch-base>` + recommit). Never `git add -A` — standing dirty files exist (`templates.json`, `.agents/`, `.openclaw*`, `HEARTBEAT.md`, `IDENTITY.md`, `SOUL.md`, `TOOLS.md`, `USER.md`).
- No AI/tool attribution in commit messages.
- After any `frontend/` change: `cd frontend && npm run build` must succeed.
- Before claiming anything works over the wire (batch 2), run the live probe task — tests-green with mocked transports is not "works".
- Docs updated in the same squash commit: `FRONTEND.md`, `BACKEND.md`, `ARCHITECTURE.md`, `README.md`, `AGENTS.md`, `PLANS.md`.
- Run the review gate once per final batch diff (`tools/review.sh`); exit 2 is advisory.

---

## Batch 1 — honest empty state, real usage, 128k cap

Base for the batch squash: the commit `docs: spec for summary generation phases and honest usage` (`bdc7152`).

### Task 1: Usage accumulation in the analysis core

**Files:**
- Modify: `analysis/core.py` (module top: near `MAX_CHUNK_CHARS = 24_000` at line 22; `analyze_transcript` at lines 967–1099)
- Test: `tests/test_analysis_usage.py` (new)

**Interfaces:**
- Produces: `core._usage_of(response: dict) -> dict | None`, `core._sum_usage(events: list[dict]) -> dict`; `analyze_transcript` results now carry `result["usage"] = {"prompt_tokens": int, "completion_tokens": int, "total_tokens": int, "requests": int, "cost_usd"?: float}` — only present when the provider returned usage on every successful response.
- `cost_usd` is included **only if every** captured event carried one (a partial cost would be dishonest).

- [ ] **Step 1: Write the failing test**

```python
# tests/test_analysis_usage.py
from __future__ import annotations

import json

import pytest

from analysis import core
from analysis.core import AnalysisError
from transcribe.types import Segment


def _segment(text: str) -> Segment:
    return Segment(start=0.0, end=1.0, text=text, speaker="them")


def _response(content: str, usage: dict | None) -> dict:
    return {
        "model": "test-model",
        "choices": [{"message": {"content": json.dumps({"summary": content})}, "finish_reason": "stop"}],
        **({"usage": usage} if usage else {}),
    }


def _run(request_json) -> dict:
    return core.analyze_transcript(
        [_segment("hello"), _segment("world")],
        "key",
        model="test-model",
        request_json=request_json,
        model_validator=lambda m: m,
        require_api_key=False,
    )


def test_usage_summed_across_requests():
    usage = {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120, "cost": 0.0001}

    def fake(payload, key):
        return _response("s", usage)

    result = _run(fake)
    assert result["usage"]["prompt_tokens"] == 100
    assert result["usage"]["completion_tokens"] == 20
    assert result["usage"]["total_tokens"] == 120
    assert result["usage"]["requests"] == 1
    assert result["usage"]["cost_usd"] == pytest.approx(0.0001)


def test_usage_absent_when_provider_sends_none():
    result = _run(lambda payload, key: _response("s", None))
    assert "usage" not in result


def test_cost_dropped_when_only_some_responses_carry_it():
    responses = [_response("s", {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2, "cost": 0.1}),
                 _response("m", {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2})]

    def fake(payload, key):
        return responses.pop(0)

    result = _run(fake)
    assert result["usage"]["requests"] == 2
    assert "cost_usd" not in result["usage"]


def test_adaptive_retry_attempts_are_counted():
    responses = [_response("not json", None), _response("s", {"prompt_tokens": 5, "completion_tokens": 5, "total_tokens": 10, "cost": 0.0})]

    def fake(payload, key):
        return responses.pop(0)

    result = _run(fake)
    assert result["usage"]["requests"] == 2
    assert result["usage"]["prompt_tokens"] == 5
```

(The second `_response` in the retry test returns invalid JSON content first, forcing one adaptive retry inside `_request_validated`; both attempts must land in the accumulator.)

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/Scripts/python.exe -m pytest tests/test_analysis_usage.py -v`
Expected: FAIL — `KeyError: 'usage'` (accumulator not wired).

- [ ] **Step 3: Implement in `analysis/core.py`**

Add helpers after `_content_from_response` (near line 544):

```python
def _usage_of(response: dict[str, Any]) -> dict[str, Any] | None:
    usage = response.get("usage")
    if not isinstance(usage, dict):
        return None

    def _int(key: str) -> int:
        try:
            return max(0, int(usage.get(key) or 0))
        except (TypeError, ValueError):
            return 0

    cost = usage.get("cost")
    return {
        "prompt_tokens": _int("prompt_tokens"),
        "completion_tokens": _int("completion_tokens"),
        "total_tokens": _int("total_tokens"),
        "cost_usd": float(cost) if isinstance(cost, (int, float)) else None,
    }


def _sum_usage(events: list[dict[str, Any]]) -> dict[str, Any]:
    total: dict[str, Any] = {
        "prompt_tokens": sum(e["prompt_tokens"] for e in events),
        "completion_tokens": sum(e["completion_tokens"] for e in events),
        "total_tokens": sum(e["total_tokens"] for e in events),
        "requests": len(events),
    }
    costs = [e["cost_usd"] for e in events if e.get("cost_usd") is not None]
    if len(costs) == len(events):
        total["cost_usd"] = round(sum(costs), 6)
    return total
```

In `analyze_transcript` (line 1015 area), wrap the injected transport so every successful HTTP pass — parts, merge, adaptive retries — is captured:

```python
    usage_events: list[dict[str, Any]] = []

    def request_json_with_usage(payload: dict[str, Any], key: str) -> dict[str, Any]:
        response = request_json(payload, key)
        captured = _usage_of(response)
        if captured:
            usage_events.append(captured)
        return response
```

Pass `request_json=request_json_with_usage` into the per-part `_analyze_part(...)` call and the merge `_request_validated(...)` call (replacing the raw `request_json`). Q&A keeps the raw callback (out of scope). Before `return result` (line 1099), add:

```python
    if usage_events:
        result["usage"] = _sum_usage(usage_events)
```

- [ ] **Step 4: Run the new tests plus the analysis suite**

Run: `.venv/Scripts/python.exe -m pytest tests/test_analysis_usage.py tests/test_analysis.py tests/test_analysis_cancel.py tests/test_web_api_analysis.py -v`
Expected: PASS (existing suites keep passing — results only gain an optional key).

- [ ] **Step 5: Commit** `git add analysis/core.py tests/test_analysis_usage.py && git commit -m "wip: accumulate provider usage across analysis requests"`

### Task 2: Model-aware chunk cap (24k floor, 128k ceiling)

**Files:**
- Modify: `analysis/core.py` (`MAX_CHUNK_CHARS` area, `analyze_transcript` line 1015, `answer_question`'s `_chunk_transcript` call — grep `_chunk_transcript(` for both call sites), `analysis/openrouter.py:232-260` (adapter), `gui/web_api.py` (analysis worker ~line 8036 and question workers — grep `answer_question(`)
- Test: `tests/test_analysis_usage.py` (extend) 

**Interfaces:**
- Produces: `core.MAX_CHUNK_CEILING = 128_000`, `core.chunk_cap_for_context(context_length: int | None) -> int`; `core.analyze_transcript(..., max_chunk_chars: int = MAX_CHUNK_CHARS)`; `openrouter.analyze_transcript(..., max_chunk_chars=...)` forwards it; the bridge computes the cap for OpenRouter only (Custom keeps the 24k default).

- [ ] **Step 1: Write the failing tests**

```python
from analysis.core import MAX_CHUNK_CHARS, chunk_cap_for_context

def test_cap_unknown_context_is_conservative_default():
    assert chunk_cap_for_context(None) == MAX_CHUNK_CHARS
    assert chunk_cap_for_context(0) == MAX_CHUNK_CHARS

def test_cap_formula_edges():
    assert chunk_cap_for_context(32_000) == MAX_CHUNK_CHARS      # 16k -> floor wins
    assert chunk_cap_for_context(65_536) == 32_768
    assert chunk_cap_for_context(262_144) == 128_000             # 131k -> ceiling
    assert chunk_cap_for_context(1_310_720) == 128_000           # deepseek-v4-flash
```

- [ ] **Step 2: Verify fail** — `pytest tests/test_analysis_usage.py -v` → FAIL (helper missing).

- [ ] **Step 3: Implement**

In `core.py` next to `MAX_CHUNK_CHARS`:

```python
MAX_CHUNK_CEILING = 128_000


def chunk_cap_for_context(context_length: int | None) -> int:
    """Transcript-chunk ceiling for a model context: context//2 chars, bounded
    to [24k, 128k]. Unknown contexts keep the conservative 24k default."""
    if not context_length or int(context_length) <= 0:
        return MAX_CHUNK_CHARS
    return min(MAX_CHUNK_CEILING, max(MAX_CHUNK_CHARS, int(context_length) // 2))
```

In `analyze_transcript` signature add keyword `max_chunk_chars: int = MAX_CHUNK_CHARS`; change line 1015 to `chunks = _chunk_transcript(segments, max_chars=max_chunk_chars)`. Do the same for `answer_question` (its own `_chunk_transcript` call). In `openrouter.py:analyze_transcript` add the same keyword and forward it. In `gui/web_api.py` analysis worker (before `run_analysis(...)` at ~line 8053):

```python
                def _resolve_chunk_cap(provider: str, model: str) -> int:
                    if provider != "openrouter" or model == DEFAULT_OPENROUTER_MODEL:
                        return MAX_CHUNK_CHARS  # imported from analysis.core
                    context_length = None
                    for entry in self.list_openrouter_models().get("models", []):
                        if entry.get("id") == model:
                            context_length = entry.get("context_length")
                            break
                    from analysis.core import chunk_cap_for_context
                    return chunk_cap_for_context(context_length)

                max_chunk_chars = _resolve_chunk_cap(provider, model)
```

(Put `_resolve_chunk_cap` on the class as a small method if the worker closure prefers `self` access — either shape is fine; the invariant is: OpenRouter + known context → `chunk_cap_for_context(context_length)`, everything else → 24k. Pass `max_chunk_chars=max_chunk_chars` to the OpenRouter `run_analysis(...)` call only.) Grep the question worker call sites (`answer_question(`) and pass the same resolved cap.

- [ ] **Step 4: Run** — `pytest tests/test_analysis_usage.py tests/test_analysis.py tests/test_custom_api.py -v` → PASS.
- [ ] **Step 5: Commit** — `git commit -m "wip: model-aware chunk cap up to 128k"`

### Task 3: Input-scaled HTTP timeout (interim until streaming)

**Files:**
- Modify: `analysis/core.py` (new helper), `analysis/openrouter.py:140-158` (`_request_json`), `analysis/custom_api.py:196-215` (`_request_json`)
- Test: `tests/test_analysis_usage.py` (extend)

**Interfaces:**
- Produces: `core.request_timeout_for(payload: dict) -> float` — `120.0 + 30.0 * ceil((chars − 24_000) / 24_000)`, floor `120.0`, where `chars` sums `len(str(message["content"]))` over `payload["messages"]`.

- [ ] **Step 1: Failing test**

```python
from analysis.core import request_timeout_for

def test_timeout_scales_with_payload():
    small = {"messages": [{"content": "x" * 10_000}]}
    big = {"messages": [{"content": "x" * 100_000}]}
    assert request_timeout_for(small) == 120.0
    assert request_timeout_for(big) == 120.0 + 30.0 * 4
```

- [ ] **Step 2: Verify fail.** 
- [ ] **Step 3: Implement** the helper in `core.py` (`math` is already imported) and replace both hardcoded `timeout=120` calls (`openrouter.py:157`, `custom_api.py:215`) with `timeout=core.request_timeout_for(payload)`.
- [ ] **Step 4: Run** `pytest tests/test_analysis_usage.py tests/test_custom_api.py -v` → PASS.
- [ ] **Step 5: Commit** — `wip: scale analysis HTTP timeout with input size`

### Task 4: Footer, empty state, i18n (frontend)

**Files:**
- Modify: `frontend/src/components/SummaryView.svelte` (script lines 72–121, markup 204–236, CSS 363–371)
- Modify: `frontend/src/lib/i18n/locales/*.js` (all 15)
- Test: existing `frontend/tests/i18n.test.mjs`, `frontend/tests/messages.test.mjs` must stay green

**Interfaces:**
- `summary.model` template gains `{{#if usage}} · {{usage}}{{/if}}`; the component passes `usage` as a preformatted string (`"18 400 tokens · $0.013"`), so cost formatting lives in one place.
- New plural key `summary.token` mirroring the existing shape of `summary.request` (grep it in `en.js` first and copy its plural structure).

- [ ] **Step 1: Rewrite the empty state markup** (replaces lines 204–236):

```svelte
{:else if !$analysis}
    <EmptyState width="min(560px, 94%)" title={$t($transcriptDraft ? 'summary.draftTitle' : 'summary.emptyTitle')} description={$t($transcriptDraft ? 'summary.draftDesc' : 'summary.emptyDesc')}>
      <div class="start-row">
        <button class="btn btn-ghost reasoning-toggle" class:off={!$settings.analysis_reasoning} on:click={toggleReasoning} aria-pressed={$settings.analysis_reasoning} title={$t($settings.analysis_reasoning ? 'summary.reasoningOn' : 'summary.reasoningOff')} disabled={asking}>{$t($settings.analysis_reasoning ? 'summary.reasoningOn' : 'summary.reasoningOff')}</button>
        <button class="btn btn-primary create" on:click={analyze} disabled={asking || $transcriptDraft}>{$t('summary.createSummary')}</button>
      </div>
    </EmptyState>
{/if}
```

CSS: add `.start-row { margin-top: 18px; display: flex; gap: 7px; align-items: center; }`, delete `.estimate-card` rules (lines 366–371) and `.sent-note` (365).

- [ ] **Step 2: Delete the estimate machinery** from the script: `estimate`/`estimating`/`estimateSignature`/`estimateRequest` state, the `signature` reactive, `refreshEstimate`, `compactNumber`, `timeValue`, `timeRange`, `tokenRange`, `costRange` (lines 72–121), the loading-state estimate hint (line 183), and now-unused icon imports (`Clock3`, `Coins`, `Layers3` — keep `RefreshCw`/`Sparkles`/`Brain`/`Settings2`/`X`/`Save`).

- [ ] **Step 3: Footer usage string.** In the result `<footer class="hint model">` (lines 319–322) pass `usage`:

```svelte
<footer class="hint model">{$t('summary.model', {
  model: displayModel($analysis.model_name, $analysis.model, $t),
  parts: $analysis.parts,
  usage: usageLabel($analysis.usage),
})}</footer>
```

```js
  function usageLabel(usage) {
    if (!usage || !usage.total_tokens) return '';
    // Tokens: reuse the app's existing number formatting used by
    // 'number.thousand' (grep its usages first — do not invent a locale rule).
    const tokens = formatTokens(usage.total_tokens);
    let label = $nt('summary.token', usage.total_tokens, { tokens });
    const cost = usage.cost_usd;
    if (typeof cost === 'number' && cost > 0) {
      label += ' · $' + (cost < 0.01 ? cost.toFixed(3) : cost.toFixed(2));
    }
    return label;
  }
```

The i18n `{{#if usage}}` guard must treat `''` as hidden — verify against the
i18n engine's `{{#if}}` implementation (the existing `{{#if parts > 1}}` block
proves boolean blocks work); if `''` is truthy there, return `null` instead of
`''`.)

- [ ] **Step 4: i18n.** New keys in all 15 locales: `summary.model` gains `{{#if usage}} · {{usage}}{{/if}}`; add `summary.token` (plural, mirroring `summary.request`'s structure). Then grep-verify and remove the now-unused keys from all 15 files: candidates `summary.volume, summary.usual, summary.cost, summary.estimating, summary.estimateUnavailable, summary.tokensApprox, summary.sentToCloud, summary.shortTranscript, summary.part, summary.request, summary.free, summary.costUnknown, summary.min` — for each, `grep -rn "<key>" frontend/src --include=*.svelte --include=*.js | grep -v locales` must come back empty before removal (`summary.sec` STAYS — `SettingsDialog.svelte:1645` uses it).
- [ ] **Step 5: Run** `cd frontend && npm run build` and `node --test --test-concurrency=1 frontend/tests/i18n.test.mjs frontend/tests/messages.test.mjs` → zero errors.
- [ ] **Step 6: Commit** — `wip: honest empty state and real usage footer`

### Task 5: Batch-1 verification, docs, squash → alpha.212

- [ ] **Step 1:** Full suites: `.venv/Scripts/python.exe -m pytest tests/ -v` and the full 19-file node command from AGENTS.md. Fix or adjudicate every failure.
- [ ] **Step 2:** Smoke the real path once: run the app, generate a summary on the OpenRouter provider, confirm the footer shows real tokens + cost and `logs/app.log` carries the usage line (add the `log.info` in `gui/web_api.py` after `result["model_name"]` decoration at line 8072 if not yet present: provider, model, parts, requests, prompt/completion tokens, cost).
- [ ] **Step 3:** Docs: `FRONTEND.md` (SummaryView, `summary.model` usage segment, estimate removal), `BACKEND.md` (usage accumulation, chunk cap, timeout), `ARCHITECTURE.md` (pipeline note), `PLANS.md` status. Bump `config.py` `APP_VERSION` to `0.1.0-alpha.212`; sync `README.md` + `AGENTS.md` release lines.
- [ ] **Step 4:** Squash: `git reset --soft bdc7152`, re-stage everything from the batch, single commit `feat: honest summary empty state, real provider usage, 128k chunk cap` with body `Bump 0.1.0-alpha.211 → 0.1.0-alpha.212`. Run `tools/review.sh` once on the staged diff; act on real findings only.

---

## Batch 2 — streaming transport and live phases

### Task 6: SSE line parser in core

**Files:**
- Modify: `analysis/core.py` (new pure parser)
- Test: `tests/test_analysis_usage.py` (extend, or new `tests/test_sse.py`)

**Interfaces:**
- Produces: `core.parse_sse_line(line: str) -> dict | None` — `None` for non-data/keep-alive lines, `{"_done": True}` for `[DONE]`, else the JSON dict. Raises `AnalysisError` on undecodable JSON data lines.

```python
def parse_sse_line(line: str) -> dict[str, Any] | None:
    text = line.strip()
    if not text.startswith("data:"):
        return None
    data = text[5:].strip()
    if not data:
        return None
    if data == "[DONE]":
        return {"_done": True}
    try:
        return json.loads(data)
    except json.JSONDecodeError as exc:
        raise AnalysisError("Провайдер вернул некорректный потоковый ответ") from exc
```

TDD: test data lines, keep-alive comments (`: ping`), `[DONE]`, split JSON → error. Commit `wip: sse line parser`.

### Task 7: OpenRouter streaming request

**Files:**
- Modify: `analysis/openrouter.py` (`_request_json` gains `on_delta=None, cancel=None`; streaming branch), `analysis/core.py` (`IDLE_TIMEOUT_S = 90.0`; `analyze_transcript` gains `on_event: Callable[[dict], None] | None = None` emitting `{"phase": "send", "part": i, "parts": n}` before each part and `{"phase": "merge"}` before the merge request), `analysis/openrouter.py:analyze_transcript` forwards `on_event` into a closure around `_request_json`
- Test: `tests/test_openrouter_stream.py` (new) — fake a `urlopen` returning an iterable of SSE byte lines (monkeypatch `urllib.request.urlopen`); assert assembled blocking-style response, reasoning/content delta callbacks, usage from final chunk, cancel raising `AnalysisCancelled` between lines.

**Interfaces:**
- Streaming branch returns the SAME shape the blocking path returns: `{"choices": [{"message": {"content": <accumulated>}, "finish_reason": "stop"}], "model": <last seen>, "usage": <final chunk usage or absent>}` — so `_usage_of`, `_content_from_response`, and adaptive retries work unchanged.
- `on_delta(kind: str, text: str)` with `kind in {"reasoning", "content"}`; `text` is the raw delta.
- Request body: `stream: true` + `stream_options: {"include_usage": true}`. Per-read socket timeout = `core.IDLE_TIMEOUT_S` (silence = dead; no total cap). `cancel.is_set()` checked between lines → raise `AnalysisCancelled`.
- Server responds non-SSE (first line starts `{`)? Parse the whole body as blocking JSON and return it (graceful degradation).
- Retry loop: keep the existing 429/5xx/backoff handling around the streaming open+read; `HTTPError` paths unchanged.

TDD steps as usual (write failing stream-assembly test → implement → pass → full `pytest tests/ -v`). Commit `wip: openrouter streaming transport with reasoning deltas`.

### Task 8: Custom API streaming + fallback

**Files:**
- Modify: `analysis/custom_api.py` (`_request_json` gains the same `on_delta`/`cancel` params; `delta.reasoning_content` recognized for the reasoning kind; if the server rejects `stream` (HTTP 400 mentioning stream/unknown parameter) → one automatic blocking retry)
- Test: `tests/test_custom_api.py` (extend: streaming happy path, reasoning_content mapping, 400-fallback)

Same interfaces as Task 7. Commit `wip: custom api streaming with blocking fallback`.

### Task 9: Bridge phase events

**Files:**
- Modify: `gui/web_api.py` — event whitelist (line ~131: add `"analysis_phase"`), analysis worker (`on_event` callback passed into `run_analysis` for **both** providers — Task 8 gave Custom a streaming path too; a Custom server on the blocking fallback simply never fires deltas and the UI holds the honest `phaseIdle` line), finalize emission after `result["model_name"]` decoration (line ~8075): `self._put("analysis_phase", {"phase": "finalize"})`
- Throttle helper (worker-local closure): reasoning window keeps the last 350 chars, emits ≤4/s (`time.monotonic()`); content events accumulate `written += len(text)` and emit throttled `{"type": "content", "written": n, "part": p, "parts": total}`; phase dicts pass through immediately.
- Reset `analysis_phase` to `{"phase": "idle"}` next to `_put("analysis_progress", (0, 0))` at line 8167 and in the cancel/error paths.

Test: `tests/test_web_api_analysis.py` (extend — drive a fake `run_analysis` that invokes `on_event`; assert whitelisted event lands, throttling bounds emissions, finalize arrives after the result). Commit `wip: analysis_phase bridge event`.

### Task 10: Frontend phase state + loading view

**Files:**
- Create: `frontend/src/lib/analysisPhases.js`
- Modify: `frontend/src/lib/store.js` (line ~99 area: `export const analysisPhase = writable(null);`), `frontend/src/lib/bridge.js` (`case 'analysis_phase':` next to line 785 — `analysisPhase.set(ev.payload)`; also clear on `analysis_done`/`analysis_state` transitions), `frontend/src/components/SummaryView.svelte` (loading branch per mockup), `frontend/src/lib/i18n/locales/*.js` (all 15)
- Test: `frontend/tests/phases.test.mjs` (new)

**Interfaces:**
- `analysisPhases.js`: `export const PHASES = ['send', 'reason', 'write', 'merge', 'finalize'];` `export function createPhaseState(parts)` → `{ parts, phase: 'send', part: 1, tail: '', written: 0 }`; `export function applyPhaseEvent(state, event)` → new state (no mutation): `send` sets `phase/part`; `reasoning` events set `phase='reason'` and append `event.text` to a ≤350-char `tail`; `content` sets `phase='write'`, `written=event.written`; `merge`/`finalize` set `phase`. Unknown events ignored.
- SummaryView loading branch mirrors the mockup: stepper (merge chip only when `parts > 1`), 56px icon square crossfading `SendHorizontal/Brain/PenLine/GitMerge/ListChecks` (lucide-svelte) with breathing while phase ∈ {send, reason, write}, reasoning tail block (mono, accent left border, only when `tail` non-empty), «принято N знаков» counter (new key `summary.phaseWritten`: `'accepted {{written}} characters'` — localize in 15), parts meter (`analysisProgress` fill + flow stripe), elapsed timer (`setInterval` 100 ms while `analysisState === 'running'`, cleared on exit), Cancel unchanged.
- i18n keys (all 15): `summary.phaseSendTitle` (`Sending part {{part}} of {{parts}}` / `Отправляю часть {{part}} из {{parts}}`; single-part variant `{{part}}`==1 → plain title `Sending the transcript` / `Отправляю транскрипт` — render from one key with `{{#if (eq parts 1)}}` if the engine supports it, else two keys), `summary.phaseReasonTitle` (`Model is reasoning…` / `Модель рассуждает…`), `summary.phaseWriteTitle` (`Writing the summary…` / `Пишет саммари…`), `summary.phaseMergeTitle` (`Merging drafts…` / `Склеиваю части…`), `summary.phaseFinalizeTitle` (`Polishing…` / `Оформляю…`), `summary.phaseParts` (`part {{part}} of {{parts}}` / `часть {{part}} из {{parts}}`), `summary.phaseWritten`, `summary.phaseIdle` (`Model is thinking…` / `Модель думает…` — the non-streaming fallback line).
- Run `npm run build` + `node --test --test-concurrency=1 frontend/tests/phases.test.mjs frontend/tests/i18n.test.mjs frontend/tests/messages.test.mjs` green. Commit `wip: live phase view in summary loading state`.

### Task 11: Live probe (gates the batch)

- [ ] **Step 1:** Throwaway script (not committed) run with `.venv/Scripts/python.exe`, reading the key from `.env`, calling `analysis.openrouter._request_json` with `stream: true` payload for `deepseek/deepseek-v4-flash` on a small fake transcript prompt. Assert/record: (a) SSE lines arrive, (b) `delta.reasoning` events occur (reasoning on), (c) final chunk carries `usage` incl. `cost`, (d) cancel mid-stream raises promptly.
- [ ] **Step 2:** Record outcomes in this plan's checkboxes. If `delta.reasoning` does NOT arrive, the reasoning-tail UI stays but the phase falls back to `write` immediately — note the finding and adjust `analysisPhases.js` expectations; do not ship a "reasoning" phase the provider never produces.
- [ ] **Step 3:** Manual smoke: real summary in the running app — phases advance, footer usage correct, cancel stops instantly.

### Task 12: Batch-2 docs, squash → alpha.213

- [ ] **Step 1:** Full pytest + full node suites (AGENTS.md command). Update test counts in `README.md` + `AGENTS.md` with the actual numbers (new `tests/test_openrouter_stream.py`, `frontend/tests/phases.test.mjs`).
- [ ] **Step 2:** Docs: `FRONTEND.md` (bridge contract gains `analysis_phase`, `analysisPhases.js`, SummaryView), `BACKEND.md` (streaming transports, idle timeout, usage-from-stream), `ARCHITECTURE.md` (pipeline), `PLANS.md`. Bump `config.APP_VERSION` → `0.1.0-alpha.213`, sync `README.md`/`AGENTS.md`.
- [ ] **Step 3:** Squash batch-2 wip commits onto the batch-1 squash commit; single `feat: streaming summary phases with live reasoning and instant cancel`, body `Bump 0.1.0-alpha.212 → 0.1.0-alpha.213`. Gate once, act on real findings.

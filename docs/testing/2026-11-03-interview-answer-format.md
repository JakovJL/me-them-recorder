# Interview answers: format, Quick model, reasoning level, personal-only index (2026-11-03, evening)

Real-provider text checks on the Interview path (`WebApi` with the owner's
saved preparation, no audio). Quick on Cerebras, Full on OpenRouter
`deepseek/deepseek-v4.1-flash` (reasoning `high`). Questions are submitted
as committed interviewer speech. Artifacts (texts, traces, owner's
preparation) stay in the ignored `scratch/interview-answer-eval-2026-11-03/`.

## 1. Answer format (α.374 prompt) vs α.372

Same 11 questions, knowledge base on, Quick `gpt-oss-120b` at the time.

| | α.372 | α.374 |
|---|---|---|
| Quick, median words | 48 | 85–89 |
| Full (continuation), median words | 56 | 82–104 |
| Bold key phrases / bullets | none | in every Quick |
| Quick done, median | 2.5 s | 3.1–4.3 s |

Answers changed from choppy B1 sentences ("I ran… I used… I added…") to a
direct answer with a reason plus key-point bullets, and a one-paragraph
story. The few Full answers that restated the whole question were standalone
Fulls after Quick missed the 15 s deadline, not continuations.

## 2. Knowledge base with and without the index (α.372 prompt)

Length and tone did not depend on the index. Topic files helped on narrow
subjects (Selenide conditions, RabbitMQ harness) and the Appium gap answer
(from the personal legend). Theory files twice turned into "my experience"
(a WireMock setup, an Appium `udid` story), and in the owner's live session
the selector picked three theory files for a question about own work.

## 3. Quick model on Cerebras (reasoning `high`, 8 questions, one by one)

| | gpt-oss-120b | qwen-3.8-27b |
|---|---|---|
| Quick done, usual | 2–4 s | 4–11 s (mostly 4–5) |
| Runaway reasoning (~43k tokens, truncated, retry, ~26 s) | 2 of 8 | 0 of 8 |
| Honesty trap (own Appium framework, client, devices) | invented a Selenide shift | "I should correct one point…", no client or count |
| Payment WireMock question | `verify(1)` then `verify(0)` on the same request | one payment record per order |

Qwen received no reasoning level before α.374 (`_apply_reasoning_level`
covered only gpt-oss); every Cerebras model now gets `reasoning_effort`.

## 4. Qwen reasoning level (owner's question replayed, 3 runs per level)

| | low | medium | high |
|---|---|---|---|
| Reasoning tokens | 250–370 | 960–1400 | 2300–4500 |
| Thinking time (~1700 tokens/s) | 0.2–0.3 s | 0.6–0.8 s | 1.3–2.7 s |
| Wait before the first token | 1.3–12.2 s | 0.6–2.1 s | 1.0–1.7 s |
| Answers with bold | 0 of 6 | 4 of 6 | 6 of 6 |
| Tools outside the preparation | none | none | none |

The text itself streams in ~0.1 s. Waiting time is unrelated to the level
and occasionally ~12 s (BUG-071).

## 5. Personal-only index (owner's settings: Quick Qwen `high`)

The index kept 5 personal entries (Q&A, project intro, CV, legend, CV vs
requirements; 21 trainee theory links removed, files untouched). 10 questions
one by one: the selector picked personal files for questions about own work
and none for pure theory or "questions for us". Median selector 0.46 s,
Quick 2.3 s, Full 10 s; the first request waited 11.9 s in the selector.
Bug outcomes are recorded in BUG-066…068 and BUG-071.

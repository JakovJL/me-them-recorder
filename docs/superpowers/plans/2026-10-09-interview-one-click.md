# Interview one-click answers Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Covers:** INT-002, INT-003, INT-005, INT-007.

**Goal:** Wait for the question's transcript, press Get answer once, and read the answer without selecting or filling a question field.

**Architecture:** Empty `ask_interview_answer("")` answers the latest interviewer request from the full frozen conversation. Only an explicitly entered optional clarification overrides it. One provider call identifies the question and generates the answer; immutable retry retains the mode.

**Tech Stack:** Python 3.12, existing transports, Svelte 5, WebView2.

## Global Constraints

- Preserve all dirty work and alpha.287 window/layout fixes. No commits, push, dependencies, or real profile/recording data in workers.
- Use OpenCode sequentially in the shared checkout; Codex reviews and verifies the actual UI.
- No automatic provider call, question classifier, extra extraction call, or transcript truncation.
- Full conversation, actual candidate answers, prior suggestions marked NOT spoken, and frozen CV remain in every request; existing model context budgets apply.
- The 4,000-char question limit is for manual clarification only. A long interviewer turn cannot block ordinary Get answer.
- Copy in all 15 locales. Primary Get/Cancel stays outside the answer/history scroller.
- Target alpha.288; synchronize version, current delta, affected requirements/docs, and verified test counts.

## Task 1: Conversation request and immutable retry

**Files:** `analysis/interview.py`, `gui/webapi/interview.py`, `tests/test_interview.py`, `tests/test_interview_bridge.py`.

**Interfaces:** Keep `ask_interview_answer(question: str = "")`. Internal admission/run/retry carry `question_override: bool`; generation receives the question only when true, otherwise `""`.

- [x] Cover automatic >4,000-char speech, actual candidate answer/follow-up, no interviewer text, manual limits, frozen automatic retry, and exactly one provider call.
- [x] Explicit text uses `<current_question>`; otherwise ask the model to answer the most recent interviewer request in `<conversation>`, without duplicating an automatic block.
- [x] Empty generation requires committed interviewer speech; overall budgets and cancel remain enforced.
- [x] Freeze request mode with the snapshot, retaining existing question metadata/history/archive compatibility.
- [x] Run both affected Python suites.

```python
provider_question = question if question_override else ""
result = generate_interview_answer(segments, profile, history, provider_question, **provider_config)
```

## Task 2: Visible action and optional clarification

**Files:** `frontend/src/components/InterviewPanel.svelte`, `frontend/src/lib/interview.js`, `frontend/src/lib/i18n/locales/interview-feature.js`, `frontend/tests/interview-ui.test.mjs`, `frontend/tests/interview.test.mjs`.

**Interfaces:** Ordinary `askInterviewAnswer()` sends `""`. Only nonblank explicitly edited text is an override. Readiness uses committed interviewer text, not an editable automatic question.

- [x] Add Get/Cancel plus short instruction in a nonshrinking controls area, outside the body scroller.
- [x] Blank textarea inside a closed `<details>`: no speech auto-fill; empty means conversation. Preserve manual text across updates/navigation; reset returns to conversation mode.
- [x] Manual >4,000 chars requires correction; long automatic turns do not.
- [x] Translate `interview.transcriptHint`, `interview.manualQuestion`, `interview.manualHint`; update wait/placeholder/reset copy in all locales.
- [x] Update compiled tests for one click with disclosure closed, long speech, edit/reset, double press, no automatic request, and read-only/cancel/retry.
- [x] Run affected Node suites and mandatory frontend build.

```javascript
await askInterviewAnswer(manualText.trim() ? manualText : '');
```

## Task 3: Integration and currency

**Files:** feature spec/requirements/acceptance/manual/traceability, `FRONTEND.md`, `BACKEND.md`, `README.md`, `AGENTS.md`, `PLANS.md`, `docs/DESIGN.md`, `docs/UX-CONTRACT.md`, `release-notes.md`, and a dated validation report.

- [x] Review worker diffs; run full Python/Node suites, `tools/req.py --check`, and UI audit with existing findings separated.
- [x] In isolated production WebView2, submit synthetic native speech, click once without editing, inspect the local mock request, and observe short answer/details while recording continues.
- [x] Verify next-request speech, actual spoken follow-up context, optional edit/reset, frozen retry, and zero requests from mere transcript updates.
- [x] Check normal/minimum/expanded layout with long transcripts/history, independent scroll, visible Stop/Pause/Get, and titlebar drag after fullscreen restore.
- [x] Update docs/counts from completed evidence; state ASR/hardware, paid provider, NVDA, and owner acceptance limits. No commit without user instruction.

# Product and QA documentation

This directory contains the product requirements and test documentation for
Me/Them Recorder. The root technical documents remain the source for
implementation details:

- [`ARCHITECTURE.md`](../ARCHITECTURE.md) — data flow and system boundaries.
- [`FRONTEND.md`](../FRONTEND.md) — UI components and bridge contract.
- [`BACKEND.md`](../BACKEND.md) — processing, storage, and runtime behavior.
- [`README.md`](../README.md) — user-facing overview and developer quickstart.
- [`../PLANS.md`](../PLANS.md) — working roadmap: what is planned next, user
  requests, and the per-feature process checklist. Step-by-step implementation
  plans for features in development live under [`superpowers/plans/`](superpowers/plans/)
  with design specs in [`superpowers/specs/`](superpowers/specs/).

## Directory structure

| Path | Purpose |
|---|---|
| [`requirements/PRODUCT_REQUIREMENTS.md`](requirements/PRODUCT_REQUIREMENTS.md) | User and system requirements. |
| [`requirements/ACCEPTANCE_CRITERIA.md`](requirements/ACCEPTANCE_CRITERIA.md) | Testable acceptance criteria for critical flows. |
| [`testing/TEST_PLAN.md`](testing/TEST_PLAN.md) | Test levels, environments, release gates, and commands. |
| [`testing/MANUAL_SCENARIOS.md`](testing/MANUAL_SCENARIOS.md) | Reusable manual test cases. |
| [`testing/TRACEABILITY.md`](testing/TRACEABILITY.md) | Links between requirements, criteria, tests, and automation. |
| [`PRODUCT_ROADMAP_KNOWLEDGE_BASE.md`](PRODUCT_ROADMAP_KNOWLEDGE_BASE.md) | Proposed roadmap for turning the recorder into a local knowledge base. |
| [`design/GLOSSARY_TEMPLATES.md`](design/GLOSSARY_TEMPLATES.md) | Implemented design for named glossary templates (canonical term + variants, apply before/after/re-transcribe). |
| [`design/STREAMING_LIVE_TRANSCRIPTION.md`](design/STREAMING_LIVE_TRANSCRIPTION.md) | Proposed user-controlled quick transcript, native streaming runtime, model selection, and optional Whisper/Groq improvement. |
| [`CONFLUENCE_PUBLICATION_WORKFLOW.md`](CONFLUENCE_PUBLICATION_WORKFLOW.md) | Safe two-stage workflow for drafting, automating, verifying, and handing off Confluence articles without publishing them. |
| [`audits/bug-hunt-2026-09-21.md`](audits/bug-hunt-2026-09-21.md) | Bug-hunt findings of 2026-09-21 (recorded only, not fixed): invalid-meeting data loss, `set_engine` bypass gaps, download-plate states, dead code, artifacts. |
| [`audits/test-suite-review-2026-09-21.md`](audits/test-suite-review-2026-09-21.md) | Test-suite necessity review of 2026-09-21 (suite untouched): two files to remove later, false duplicates, brittle-but-keep guards. |
| [`audits/dead-code-tails-2026-09-22.md`](audits/dead-code-tails-2026-09-22.md) | Dead-code tails audit of 2026-09-22 (recorded only, not removed): bridge methods the frontend no longer calls, backward-compat aliases, test-only Python helpers, and the tiered removal plan. |
| [`superpowers/plans/2026-08-12-streaming-live-transcription.md`](superpowers/plans/2026-08-12-streaming-live-transcription.md) | Staged implementation plan for the quick-transcript lifecycle and native Call streaming. |

## Working rules

1. Add or update a requirement when the expected user-visible behavior changes.
2. Add acceptance criteria before implementing a new critical flow.
3. Add at least one regression test case when fixing a user-visible defect.
4. Keep requirement and test IDs stable. Do not reuse an ID for a different
   behavior.
5. Mark automation status honestly. A manual scenario is not an automated test
   until it is implemented and run by a test command.
6. Update the relevant technical document in the same change when the
   implementation contract also changes.

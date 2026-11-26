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
  with design specs in [`superpowers/specs/`](superpowers/specs/). Finished
  pairs are folded into [`archive/README.md`](archive/README.md) — one line
  each, full text stays in git history.

## Directory structure

| Path | Purpose |
|---|---|
| [`requirements/PRODUCT_REQUIREMENTS.md`](requirements/PRODUCT_REQUIREMENTS.md) | User and system requirements. |
| [`requirements/ACCEPTANCE_CRITERIA.md`](requirements/ACCEPTANCE_CRITERIA.md) | Testable acceptance criteria for critical flows. |
| [`testing/TEST_PLAN.md`](testing/TEST_PLAN.md) | Test levels, environments, release gates, and commands. |
| [`testing/MANUAL_SCENARIOS.md`](testing/MANUAL_SCENARIOS.md) | Reusable manual test cases. |
| [`testing/TRACEABILITY.md`](testing/TRACEABILITY.md) | Links between requirements, criteria, tests, and automation. |
| [`PRODUCT_ROADMAP_KNOWLEDGE_BASE.md`](PRODUCT_ROADMAP_KNOWLEDGE_BASE.md) | Proposed roadmap for turning the recorder into a local knowledge base. |
| [`archive/README.md`](archive/README.md) | Archive registry: finished superpowers plans/specs and design docs folded to one line each (full text in git history). |
| [`FRONTEND_STRUCTURE.md`](FRONTEND_STRUCTURE.md) | File-by-file walkthrough of `frontend/` (extracted from `FRONTEND.md`). |
| [`superpowers/plans/2026-10-03-ui-design-a11y-consolidated.md`](superpowers/plans/2026-10-03-ui-design-a11y-consolidated.md) | Single queue reconciling three frontend reviews, with source IDs, disputed claims and eight acceptance stages. Stage 1 is implemented in α.269 and awaits user verification/commit; section 7 records verdicts, automated/WebView2 evidence and remaining AT checks. |
| [`CONFLUENCE_PUBLICATION_WORKFLOW.md`](CONFLUENCE_PUBLICATION_WORKFLOW.md) | Safe two-stage workflow for drafting, automating, verifying, and handing off Confluence articles without publishing them. |
| [`transcription-artifacts.md`](transcription-artifacts.md) | Реестр ложных сегментов (галлюцинаций) из реальных встреч: титры, однословные артефакты, точки, мис-детект языка. Пока только запись — рантайм-фильтра нет. |
| [`audits/README.md`](audits/README.md) | Consolidated audit registry: per-audit verdicts and open tails; architecture-review measurements and the live-streaming release gate kept as data. |
| [`UX-CONTRACT.md`](UX-CONTRACT.md) / [`DESIGN.md`](DESIGN.md) | Cross-screen behavior contract and the recorder visual identity (moved out of the repo root). |
| [`UNHANDLED_USE_CASES.md`](UNHANDLED_USE_CASES.md) / [`plans_bugs.md`](plans_bugs.md) | Researched edge-case backlog and the open `BUG-NNN` register (moved out of the repo root); closed entries in [`plans_bugs_archive.md`](plans_bugs_archive.md). |
| [`PLANS_ARCHIVE.md`](PLANS_ARCHIVE.md) | Finished `PLANS.md` sections, moved whole. |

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

## Public examples and evidence

Historical reports may use documentation-only identifiers such as
`recording-A001` instead of private recording names. The mapping to original
files stays outside version control. Actual saved files still use the
`meeting_YYYY-MM-DD_HH-MM-SS` naming format; an opaque report identifier is not
a path to a downloadable recording.

Keep aggregate measurements, request ordering, technical findings and their
limitations when anonymizing a report. Summarize private preparation and real
conversation excerpts rather than publishing them. Mark newly written
illustrations as synthetic; they are examples of a failure class, not new
measurements or verbatim evidence. Use neutral company names and portable
user-directory placeholders. Do not include the private mapping or original
preparation in public documentation.

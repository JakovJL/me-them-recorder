# Publication Anonymization Implementation Plan

> **For agentic workers:** Execute this maintenance plan inline using the applicable `executing-plans` workflow. The owner has already authorized the local preparation. Preserve the existing workspace and unrelated changes.

**Goal:** Remove personal preparation details and identifying examples from the current files while preserving useful engineering evidence.

**Architecture:** Change documentation and synthetic test inputs only. Keep aggregate measurements and their uncertainty. Replace private recording identifiers with consistent opaque aliases, and label rewritten illustrative questions as synthetic rather than claiming they are original observations.

**Tech Stack:** Markdown, Python 3.12, pytest, Git, local secret scanning.

## Global Constraints

- Work only in `D:\PROGS\proj\me-them-recorder`, on `codex/publication-anonymization`.
- Preserve existing staged deletions, unstaged changes and untracked files; capture their baseline hashes under ignored `build/`.
- Change no runtime behavior, API, product requirement, test count or version.
- Preserve requirement IDs, bug IDs, document links, measured outcomes and acceptance limitations.
- Keep deliberately public author contact details and synthetic security fixtures.
- Keep original private material, recording-to-alias mappings and audit evidence out of tracked documentation.
- Do not rewrite Git history or publish anything in this task.

## Task 1: Establish the baseline and exact edit scope

**Files:** Existing audit findings under `build/publication-audit-2026-11-20/`; baseline under its ignored `anonymization/` directory.

- [x] Save current HEAD, branch, index diff hash and file hashes before editing.
- [x] Create the local task branch without changing existing file contents or index entries.
- [x] Identify the precise personal passages, aliases and paths to replace; exclude ordinary synthetic test fixtures and format examples.

## Task 2: Anonymize the current documents and one test module

**Files:** `PLANS.md`; affected files in `docs/research/`, `docs/testing/`, `docs/superpowers/`, `docs/plans_bugs*.md` and `docs/transcription-artifacts.md`; `docs/README.md`; `tests/test_interview_profiles.py`.

- [x] Replace named work-account and job-preparation references with neutral descriptions.
- [x] Generalize personal home-directory paths without breaking executable command examples.
- [x] Replace real recording identifiers consistently across affected documentation; keep the mapping only in ignored audit evidence.
- [x] Remove personal interview rules and raw question/answer excerpts; use explicitly synthetic illustrations where necessary to explain the failure.
- [x] Document the meaning of anonymized evidence identifiers and the distinction between original aggregate measurements and synthetic illustrations.
- [x] Replace all three matching job-directory literals in the profile test with the same neutral `D:/kb/sample-role` value.

## Task 3: Review and verify

**Verification:** Use the project `.venv` for pytest. External providers remain mocked.

- [x] Search the publishable current files for the identified private markers and review remaining matches.
- [x] Review the task diff against saved pre-edit file contents; confirm unrelated files and the staged diff are unchanged.
- [x] Run `.venv\Scripts\python.exe -m pytest tests/test_interview_profiles.py -q`.
- [x] Run `.venv\Scripts\python.exe tools/req.py --check` and `git diff --check`.
- [x] Re-scan the current publishable files for secrets and classify any remaining fixture matches.
- [x] Save a concise completion record under ignored audit output and report remaining publication prerequisites.

No new unit tests are needed for documentation redaction or a renamed synthetic directory. Frontend production files are outside this edit scope, so no frontend build is required.

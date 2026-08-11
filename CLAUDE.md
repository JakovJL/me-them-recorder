# CLAUDE.md

This repository's guidance for AI agents lives in [`AGENTS.md`](./AGENTS.md).
Read it first — it links to `ARCHITECTURE.md`, `FRONTEND.md`, and `BACKEND.md`,
and covers the stack, quickstart, tests, conventions, and the repo map.

Quick notes:
- Code is English; user-facing UI strings are localized in 15 languages
  via `frontend/src/lib/i18n/locales/` (English by default; reactive runtime
  switching). Add every UI string to all dictionaries in that folder;
  never hardcode a translation in a component.
- Commit messages are English with conventional prefixes (`feat:`, `fix:`,
  `docs:`, `refactor:`, `test:`). Never add assistant or tool attribution to
  them — no `Co-Authored-By:` trailers or "Generated with …" lines — unless
  the user explicitly asks.
- Run `tools/review.sh` on staged changes before committing.
- **Read all four docs** (`ARCHITECTURE.md`, `FRONTEND.md`, `BACKEND.md`,
  `README.md`) before any non-trivial task, and **update the affected ones in
  the same commit as the code**. Doc drift is the recurring failure mode here —
  see AGENTS.md "Documentation currency".
- Don't commit `.venv/`, `models/`, `recordings/`, `output/`, `logs/`, or `.env`.

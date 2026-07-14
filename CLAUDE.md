# CLAUDE.md

This repository's guidance for AI agents lives in [`AGENTS.md`](./AGENTS.md).
Read it first — it links to `ARCHITECTURE.md`, `FRONTEND.md`, and `BACKEND.md`,
and covers the stack, quickstart, tests, conventions, and the repo map.

Quick notes:
- Code is English; GUI strings and many comments are Russian — keep UI labels Russian.
- Commit messages are English with prefixes (`Stage N:`, `fix:`, `docs:`).
- Run `tools/review.sh` on staged changes before committing.
- **Read all four docs** (`ARCHITECTURE.md`, `FRONTEND.md`, `BACKEND.md`,
  `README.md`) before any non-trivial task, and **update the affected ones in
  the same commit as the code**. Doc drift is the recurring failure mode here —
  see AGENTS.md "Documentation currency".
- Don't commit `.venv/`, `models/`, `recordings/`, `output/`, `logs/`, or `.env`.

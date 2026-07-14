#!/usr/bin/env bash
# Pre-commit review gate (plan v3 — process rule #2).
#
# Usage:
#   tools/review.sh            # reviews staged diff (git diff --cached)
#   tools/review.sh HEAD       # reviews last commit's diff
#
# Pipes the diff into cmdc in print mode. cmdc prints its verdict to stdout.
# Exit codes (from cmdc print mode):
#   0 success   3 not auth   5 rate-limit   6 network   7 server   8 max-turns
#
# Exit codes:
#   0  cmdc returned "LGTM" — safe to commit
#   1  tool failure (cmdc not auth / network / server) — do NOT commit blindly
#   2  cmdc returned findings — caller reads verdict and decides whether to fix
set -euo pipefail

cd "$(dirname "$0")/.."

if [[ "${1:-}" == "HEAD" ]]; then
    DIFF=$(git diff HEAD~1 HEAD)
else
    DIFF=$(git diff --cached)
fi

if [[ -z "$DIFF" ]]; then
    echo "review: nothing staged to review"
    exit 0
fi

# Doc-drift guard (AGENTS.md "Documentation currency"). If code files changed
# but no .md did, warn loudly — the agent is expected to update the matching
# doc in the same commit. Lists which docs likely need a touch.
CODE_CHANGED=$(git diff --cached --name-only -- '*.py' '*.svelte' '*.js' 'frontend/src/lib/*.js' | grep -v '\.venv/' || true)
DOC_CHANGED=$(git diff --cached --name-only -- '*.md' || true)
if [[ -n "$CODE_CHANGED" && -z "$DOC_CHANGED" ]]; then
    echo "⚠ review: code changed but NO .md updated (AGENTS.md 'Documentation currency' rule)."
    echo "  Likely needs a doc update in the same commit:"
    # Hint which doc based on what kind of code changed.
    if git diff --cached --name-only -- 'frontend/' | grep -q .; then echo "    - FRONTEND.md (frontend component/bridge changed)"; fi
    if git diff --cached --name-only -- 'transcribe/' 'diarize/' 'audio/' 'output.py' | grep -q .; then echo "    - BACKEND.md / ARCHITECTURE.md (processing pipeline changed)"; fi
    if git diff --cached --name-only -- 'gui/web_api.py' | grep -q .; then echo "    - FRONTEND.md (public bridge API may have changed)"; fi
    echo "  Update the doc and re-stage, or confirm this is a pure refactor with no contract change."
fi

PROMPT='You are reviewing a staged diff for a Python desktop app (Me/Them audio recorder).
Focus ONLY on: bugs, security issues, regressions, data loss, and correctness.
Do NOT comment on style, naming, or formatting.
Output a concise bullet list of findings. If there are none, output exactly: LGTM'

VERDICT=$(printf '%s\n\n--- DIFF ---\n%s' "$PROMPT" "$DIFF" \
    | cmdc -p --skip-onboarding --max-turns 15 2>/dev/null) || {
        echo "review: cmdc failed (exit $?). Check cmdc status / network."
        exit 1
    }

echo "$VERDICT"
# Honest exit contract: LGTM -> 0, findings -> 2.
if [[ "$VERDICT" == *"LGTM"* ]]; then
    exit 0
fi
exit 2

// Live summary-generation phase state. The bridge forwards the analysis
// pipeline's coarse phases and token deltas as `analysis_phase` events; this
// module is the pure reducer that folds them into one UI state object.
// Nothing here imports Svelte — the bridge calls applyPhaseEvent and the
// components read the resulting shape.

// Canonical phase order. The pipeline emits `merge` only for multi-part runs;
// the scene renders the current real phase rather than inventing intermediate steps.
export const PHASES = ['send', 'reason', 'write', 'merge', 'finalize'];

// Applicable phases for a run of `parts` requests. A single-part run has
// nothing to merge; retained for phase consumers and contract tests.
export function visiblePhases(parts) {
  return Math.floor(Number(parts) || 1) > 1
    ? PHASES
    : PHASES.filter((phase) => phase !== 'merge');
}

// The reasoning tail the UI shows is the tail of the model's reasoning
// stream. The bridge sends the FULL accumulated window on every `reasoning`
// event (see gui/web_api.py `_ANALYSIS_REASONING_WINDOW_CHARS`), so the
// consumer replaces — never appends. The clamp here is a second belt: a
// future bridge change cannot grow the state unbounded.
export const REASONING_TAIL_CHARS = 350;

// Initial state for a run of `parts` requests. `part` is 1-based like the
// bridge's `send` payloads. `startedAt` is the run's clock origin: the card
// reads it back after a workspace remount so the elapsed counter resumes
// instead of restarting at zero.
export function createPhaseState(parts) {
  const total = Math.max(1, Math.floor(Number(parts) || 1));
  return {
    parts: total, phase: 'send', part: 1, tail: '', written: 0,
    startedAt: Date.now(),
  };
}

// Fold one `analysis_phase` payload into the state, returning a new object
// (never mutating). Contract mirrors the bridge emission in gui/web_api.py:
// - {"phase": "send", "part": N, "parts": M}  — coarse, before each part
// - {"phase": "merge"} / {"phase": "finalize"} — coarse, single-shot
// - {"phase": "idle"}                          — run over: clears the state
// - {"type": "reset", "text": ""}              — retry/new attempt: discard tail
// - {"type": "reasoning", "text": <full window>, "part": N, "parts": M} —
//   phase 'reason', replace tail, adopt the part pair when present
// - {"type": "content", "written": N, "part": N, "parts": M} — phase 'write'
// Unknown `type` or `phase` values are ignored (forward compatibility).
export function applyPhaseEvent(state, event) {
  if (!event || typeof event !== 'object') return state;
  const base = state || createPhaseState(1);

  // --- Delta-kind events (carrying `type`) ---
  if (event.type === 'reset') {
    // A retry re-streams from scratch: discard the accumulated reasoning
    // tail. The written counter stays — the bridge emits cumulative totals
    // across parts and the merge pass and restarts it only on a true retry,
    // so the next content event carries the recomputed total.
    return { ...base, tail: '' };
  }
  if (event.type === 'reasoning') {
    // The bridge sends the full window each time — replace, not append.
    // The merge pass may reason too; its deltas refresh the tail but must
    // not pull the stepper back from Merging to Reasoning. The part pair
    // rides along so a card restored from a lost coarse state still meters
    // the run correctly.
    const text = typeof event.text === 'string' ? event.text : '';
    const parts = Math.max(1, Math.floor(Number(event.parts) || base.parts));
    const part = Math.min(
      Math.max(1, Math.floor(Number(event.part) || base.part)),
      parts,
    );
    return {
      ...base,
      phase: base.phase === 'merge' ? 'merge' : 'reason',
      parts,
      part,
      tail: text.slice(-REASONING_TAIL_CHARS),
    };
  }
  if (event.type === 'content') {
    const written = Math.max(0, Math.floor(Number(event.written) || 0));
    const parts = Math.max(1, Math.floor(Number(event.parts) || base.parts));
    const part = Math.min(
      Math.max(1, Math.floor(Number(event.part) || base.part)),
      parts,
    );
    // The merge pass streams content too — it feeds the counter but must
    // not pull the stepper back from Merging to Writing.
    return {
      ...base,
      phase: base.phase === 'merge' ? 'merge' : 'write',
      written,
      parts,
      part,
    };
  }
  if (event.type !== undefined) {
    // Unknown delta kinds are ignored silently (forward compatibility).
    return state;
  }

  // --- Coarse phase events (carrying `phase`) ---
  switch (event.phase) {
    case 'send': {
      const parts = Math.max(1, Math.floor(Number(event.parts) || base.parts));
      const part = Math.min(
        Math.max(1, Math.floor(Number(event.part) || 1)),
        parts,
      );
      return { ...base, phase: 'send', parts, part };
    }
    case 'merge':
      return { ...base, phase: 'merge' };
    case 'finalize':
      return { ...base, phase: 'finalize' };
    case 'idle':
      // Terminal event on every success/cancel/error path: no live phase.
      return null;
    default:
      // Unknown coarse phases are ignored silently.
      return state;
  }
}

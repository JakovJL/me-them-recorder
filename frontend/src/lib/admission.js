// Which gated actions the backend allows right now.
//
// The backend decides every gated action in one table
// (`gui/webapi/admission.py`) and sends the decisions as the `admission`
// event plus `admission` in the initial state. Components read their locks
// from here and keep no lock rules of their own, so the page can never offer
// what the bridge would refuse (or hide what it would allow).
//
// Action names are `gui.webapi.admission.Action` values. A decision is
// `{ok: true}` or `{ok: false, reason, resource}`; `reason` is the message key
// the bridge method returns, ready for `$t`. An allowed Start may carry
// `defers: true`: it moves the running final pass to the deferred queue,
// which finishes it after the recording (REC-006).
import { derived, get, writable } from 'svelte/store';

// `null` until the first payload arrives. Production always seeds it from the
// initial state; before that (tests, the Vite fake bridge) everything is
// allowed and the bridge stays the final judge.
export const admission = writable(null);

const ALLOWED = Object.freeze({ ok: true });

// Rename and delete wait only for work on the same meeting: its audio still
// being saved, its deferred pass, or a pass / summary / question / batch job
// writing its files.
const PER_MEETING = new Set(['rename_meeting', 'delete_meeting']);

export function decide(state, action, stem) {
  if (!state || !state.actions) return ALLOWED;
  if (PER_MEETING.has(action) && stem) {
    if ((state.pending_save_stems || []).includes(stem)) {
      return { ok: false, reason: 'error.waitSavePrevious', resource: 'stem' };
    }
    if ((state.deferred_stems || []).includes(stem)) {
      return { ok: false, reason: 'error.meetingFinishing', resource: 'stem' };
    }
    if ((state.busy_stems || []).includes(stem)) {
      return { ok: false, reason: 'error.waitCurrentOp', resource: 'stem' };
    }
  }
  return state.actions[action] || ALLOWED;
}

// `$can('capture_config')` / `$can('delete_meeting', stem)`.
export const can = derived(admission, ($a) => (action, stem) => decide($a, action, stem).ok);

// `$defers('start_recording')`: an allowed Start that finishes the running
// final pass later instead of waiting for it.
export const defers = derived(admission, ($a) => (action) => decide($a, action).defers === true);

// `$refusal('start_recording')` → `null` or `{reason, resource}` for a title.
export const refusal = derived(admission, ($a) => (action, stem) => {
  const decision = decide($a, action, stem);
  return decision.ok ? null : decision;
});

// Event/initial-state sink: a payload older than the one shown is dropped.
export function applyAdmission(payload) {
  if (!payload || typeof payload !== 'object' || !payload.actions) return;
  const current = get(admission);
  if (
    current
    && Number.isFinite(current.rev)
    && Number.isFinite(payload.rev)
    && payload.rev > 0
    && payload.rev < current.rev
  ) {
    return;
  }
  admission.set(payload);
}

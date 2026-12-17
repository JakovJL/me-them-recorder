import { test } from 'node:test';
import assert from 'node:assert/strict';
import { get } from 'svelte/store';
import { setupPywebviewMock } from './helpers.mjs';

setupPywebviewMock();
const ghost = await import('../src/lib/ghost.js');
const store = await import('../src/lib/store.js');
const { settings, interviewSession } = store;
const { normalizeInterviewSnapshot } = await import('../src/lib/interview.js');
const { applyEvent, previewCompletionSound } = await import('../src/lib/bridge.js');

function session() {
  return normalizeInterviewSnapshot({
    session_id: 'current', active: true,
    tiers: { quick: { state: 'running', job_id: 3, request_id: 2, draft: { answer: 'kept', details: '' } } },
  });
}

test('tier deltas require the current session, request and job together', () => {
  const base = session();
  const delta = { session_id: 'current', tier: 'quick', job_id: 3, request_id: 2, draft: { answer: 'new', details: '' } };
  for (const changed of [{session_id: 'old'}, {job_id: 2}, {request_id: 1}, {tier: 'full'}]) {
    assert.equal(ghost.applyGhostTierDelta(base, { ...delta, ...changed }), null);
  }
  assert.equal(ghost.applyGhostTierDelta(base, delta).tiers.quick.draft.answer, 'new');
  assert.equal(base.tiers.quick.draft.answer, 'kept');
});

test('bridge routes a tier delta without replacing the legacy answer', () => {
  interviewSession.set({ ...session(), draft: { answer: 'legacy', details: '' } });
  applyEvent({ kind: 'interview_delta', payload: {session_id: 'current', tier: 'quick', job_id: 3, request_id: 2, draft: {answer: 'quick', details: ''}} });
  assert.equal(get(interviewSession).draft.answer, 'legacy');
  assert.equal(get(interviewSession).tiers.quick.draft.answer, 'quick');
});

test('Full only focuses an existing autostarted answer', async () => {
  settings.update((value) => ({ ...value, interview_full_autostart: true }));
  const snapshot = normalizeInterviewSnapshot({ ...session(), tiers: {
    request_id: 2, quick: {state: 'ready', request_id: 1}, full: {state: 'running', request_id: 2},
  } });
  assert.equal(snapshot.tiers.request_id, 2);
  assert.equal(ghost.normalizeGhostTiers(snapshot.tiers).request_id, '2');
  assert.equal(ghost.ghostHasCurrentFull(snapshot), true);
  interviewSession.set(snapshot);
  let calls = 0;
  window.pywebview.api.ask_interview_answer = async () => { calls++; return {ok: true}; };
  await ghost.askTier('full');
  assert.equal(calls, 0);
  assert.equal(get(ghost.activeGhostTier), 'full');
});

test('Full starts when its slot belongs to an older Quick press', async () => {
  settings.update((value) => ({ ...value, interview_full_autostart: true }));
  interviewSession.set({ ...session(), tiers: {
    request_id: 3,
    quick: {state: 'running', request_id: 3},
    full: {state: 'done', request_id: 2},
  } });
  assert.equal(ghost.ghostHasCurrentFull(get(interviewSession)), false);
  let calls = 0;
  window.pywebview.api.ask_interview_answer = async () => { calls++; return {ok: true}; };
  await ghost.askTier('full');
  assert.equal(calls, 1);
});

test('failed native exit keeps effective flags and pending restoration', () => {
  ghost.applyGhostState({ok: false, state: {enabled: false, capture_excluded: true, click_through: true, opacity: 75, restoration_pending: true}});
  assert.equal(get(ghost.ghostState).enabled, false);
  assert.equal(get(ghost.ghostState).capture_excluded, true);
  assert.equal(get(ghost.ghostState).click_through, true);
  assert.equal(get(ghost.ghostState).restoration_pending, true);
  assert.equal(get(settings).interview_ghost_opacity, 75);
  ghost.applyGhostState({enabled: false, capture_excluded: false, click_through: false, restoration_pending: false});
});

test('pending native restoration mutes completion and preview without changing preferences', () => {
  const previousAudio = window.AudioContext;
  const previousDocument = globalThis.document;
  const before = get(settings);
  let audioAttempts = 0;
  window.AudioContext = class {
    constructor() { audioAttempts++; throw new Error('No audio device in this test'); }
  };
  globalThis.document = {hasFocus: () => false};
  try {
    ghost.applyGhostState({enabled: false, transitioning: false, restoration_pending: true});
    previewCompletionSound('qa', 1);
    applyEvent({kind: 'analysis_done', payload: {summary: 'synthetic'}});
    assert.equal(audioAttempts, 0);
    assert.deepEqual(get(settings), before);
    ghost.applyGhostState({enabled: false, restoration_pending: false});
    previewCompletionSound('qa', 1);
    assert.equal(audioAttempts, 1);
  } finally {
    window.AudioContext = previousAudio;
    if (previousDocument === undefined) delete globalThis.document;
    else globalThis.document = previousDocument;
    ghost.applyGhostState({enabled: false, restoration_pending: false});
  }
});

test('leaving Ghost after Stop dismisses that session from the Record tab only (BUG-027)', () => {
  const { recState, recordTabDismissedInterview } = store;
  const finished = normalizeInterviewSnapshot({ session_id: 'meeting_1', active: false, history: [{ id: 'h' }] });
  try {
    recordTabDismissedInterview.set(null);
    interviewSession.set(finished);
    recState.set('idle');
    ghost.applyGhostState({ enabled: true });
    assert.equal(get(recordTabDismissedInterview), null, 'entering Ghost dismisses nothing');
    ghost.applyGhostState({ enabled: false });
    assert.equal(get(recordTabDismissedInterview), 'meeting_1');
    assert.equal(get(interviewSession).history.length, 1, 'the answers themselves are kept');

    // Leaving mid-recording keeps the live panel: the session goes on.
    recordTabDismissedInterview.set(null);
    interviewSession.set({ ...finished, session_id: 'meeting_2', active: true });
    recState.set('recording');
    ghost.applyGhostState({ enabled: true });
    ghost.applyGhostState({ enabled: false });
    assert.equal(get(recordTabDismissedInterview), null);
    // A repeated "off" snapshot is no exit and changes nothing.
    ghost.applyGhostState({ enabled: false });
    assert.equal(get(recordTabDismissedInterview), null);
  } finally {
    recState.set('idle');
    recordTabDismissedInterview.set(null);
  }
});

test('help actions bump the overlay counter without changing the answer tier', () => {
  ghost.applyGhostState({ enabled: true });
  ghost.ghostHelpToggle.set(0);
  ghost.activeGhostTier.set('full');
  applyEvent({ kind: 'ghost_action', payload: { action: 'help' } });
  applyEvent({ kind: 'ghost_action', payload: { action: 'help' } });
  assert.equal(get(ghost.ghostHelpToggle), 2);
  assert.equal(get(ghost.activeGhostTier), 'full');
  assert.equal(ghost.applyGhostAction({ action: 'unknown' }), null);
  assert.equal(get(ghost.ghostHelpToggle), 2);
  ghost.applyGhostState({ enabled: false });
  assert.equal(ghost.applyGhostAction({ action: 'help' }), null);
  assert.equal(get(ghost.ghostHelpToggle), 2, 'inactive Ghost ignores help');
  ghost.ghostHelpToggle.set(0);
});

test('answer actions still select their tier and leave the help counter alone', () => {
  ghost.ghostHelpToggle.set(0);
  assert.equal(ghost.applyGhostAction('quick'), 'quick');
  assert.equal(get(ghost.activeGhostTier), 'quick');
  assert.equal(ghost.applyGhostAction({ action: 'full' }), 'full');
  assert.equal(get(ghost.activeGhostTier), 'full');
  assert.equal(get(ghost.ghostHelpToggle), 0);
});

test('shortcut recovery calls the native bridge without changing saved bindings', async () => {
  ghost.applyGhostState({ enabled: true, hotkeys_ok: false, hotkey_errors: ['alt+1'] });
  const before = get(settings);
  const args = [];
  window.pywebview.api.retry_interview_ghost_hotkeys = async (...values) => {
    args.push(values);
    return { ok: true, state: { enabled: true, hotkeys_ok: true, hotkey_errors: [] } };
  };
  await ghost.retryGhostHotkeys();
  assert.deepEqual(args, [[]]);
  assert.equal(get(ghost.ghostState).hotkeys_ok, true);
  assert.deepEqual(get(ghost.ghostState).hotkey_errors, []);
  assert.deepEqual(get(settings), before);
});

test('a late shortcut retry cannot resurrect Ghost after a newer exit event', async () => {
  ghost.applyGhostState({ enabled: true, hotkeys_ok: false, hotkey_errors: ['alt+1'] });
  let finish;
  window.pywebview.api.retry_interview_ghost_hotkeys = () => new Promise((resolve) => { finish = resolve; });
  const pending = ghost.retryGhostHotkeys();
  applyEvent({ kind: 'ghost_state', payload: { enabled: false, hotkeys_ok: false, hotkey_errors: [], capture_excluded: false } });
  finish({ ok: true, state: { enabled: true, hotkeys_ok: true, hotkey_errors: [] } });
  await pending;
  assert.equal(get(ghost.ghostState).enabled, false);
  assert.equal(get(ghost.ghostState).capture_excluded, false);
});

test('INT-014: the UI acknowledges an attempt\'s first and finished text only', async () => {
  const notes = [];
  window.pywebview.api.note_interview_ui_event = async (event) => { notes.push(event); return { ok: true }; };
  const base = { tier: 'quick', attempt_id: 'q-ack-1', request_id: 7 };
  ghost.ackGhostDraft({ ...base, draft_version: 1 });
  ghost.ackGhostDraft({ ...base, draft_version: 2 });
  ghost.ackGhostDraft({ ...base, draft_version: 3, draft_complete: true });
  ghost.ackGhostDraft({ tier: 'quick', draft_version: 1 });
  await Promise.resolve();
  assert.deepEqual(notes.map((note) => [note.type, note.attempt_id, note.version]), [
    ['draft_applied', 'q-ack-1', 1],
    ['draft_applied', 'q-ack-1', 3],
  ]);
});

test('INT-014: an action context carries the visible text but no transcript', () => {
  const context = ghost.ghostActionContext('button', { tail: 'scratch?', block: 'Have you built it from scratch?' });
  assert.equal(context.source, 'button');
  assert.equal(context.visible_tail, 'scratch?');
  assert.match(context.action_id, /^ui-/);
  assert.notEqual(ghost.ghostActionContext().action_id, context.action_id);
  assert.ok(Number.isFinite(context.ui_ts));
});

test('a Full delta carries the Quick lead it continues', () => {
  const base = normalizeInterviewSnapshot({
    session_id: 'current', active: true,
    tiers: { full: { state: 'running', job_id: 5, request_id: 3, attempt_id: 'f5' } },
  });
  const delta = {
    session_id: 'current', tier: 'full', job_id: 5, request_id: 3, attempt_id: 'f5',
    draft: { answer: 'For example', details: '' }, lead: 'I track lead time.',
  };
  const next = ghost.applyGhostTierDelta(base, delta);
  assert.equal(next.tiers.full.lead, 'I track lead time.');
  assert.equal(next.tiers.full.draft.answer, 'For example');
  assert.equal(ghost.applyGhostTierDelta(next, { ...delta, lead: '' }).tiers.full.lead, '', 'a revision drops the lead');
  assert.equal(ghost.normalizeGhostTier({}).lead, '');
});

test('a question-only delta keeps the older draft owner', () => {
  const base = normalizeInterviewSnapshot({
    session_id: 'current', active: true,
    tiers: { quick: { state: 'running', job_id: 4, request_id: 3, attempt_id: 'q4',
      draft: { answer: 'old answer', details: '' }, draft_owner: { request_id: 2, attempt_id: 'q2' }, draft_complete: true } },
  });
  const next = ghost.applyGhostTierDelta(base, {
    session_id: 'current', tier: 'quick', job_id: 4, request_id: 3, attempt_id: 'q4',
    draft: { answer: 'old answer', details: '' }, draft_owner: { request_id: 2, attempt_id: 'q2' },
    draft_complete: true, resolved_question: 'Which metrics?',
  });
  assert.equal(next.tiers.quick.draft_owner.attempt_id, 'q2');
  assert.equal(next.tiers.quick.resolved_question, 'Which metrics?');
  assert.equal(ghost.ghostDraftView(next.tiers.quick).stale, true);
});

test('a running tier folds the previous answer until its own text streams in', () => {
  const stale = {
    state: 'running', phase: 'waiting_quick', request_id: 2, attempt_id: 'f9',
    draft: { answer: 'old continuation', details: '' },
    draft_owner: { request_id: 1, attempt_id: 'f5' }, lead: 'old Quick lead', draft_complete: true,
  };
  assert.equal(ghost.ghostPriorCollapsed(stale), true, 'stale text of an earlier request stays folded');
  assert.equal(ghost.ghostPriorCollapsed({ ...stale, draft: { answer: '', details: '' }, draft_owner: { request_id: 0, attempt_id: '' } }), true, 'a history entry below the status stays folded');
  assert.equal(ghost.ghostPriorCollapsed({ ...stale, draft_owner: { request_id: 2, attempt_id: 'f9' }, draft_complete: false }), false, 'the attempt\'s own text is the main answer');
  assert.equal(ghost.ghostPriorCollapsed({ ...stale, state: 'error' }), false, 'a failed run keeps the previous answer open');
  assert.equal(ghost.ghostPriorCollapsed({ ...stale, state: 'ready' }), false);
  assert.equal(ghost.ghostPriorCollapsed(null), false);
});

test('the answer pane holds the height it had when a run started, until every tier settles', () => {
  assert.equal(ghost.nextGhostHold(false, true, 238.4, 0), 239, 'measured once at the start edge');
  assert.equal(ghost.nextGhostHold(true, true, 52, 239), 239, 'a shrinking pane never lowers the hold');
  assert.equal(ghost.nextGhostHold(true, false, 52, 239), 0, 'released when nothing runs');
  assert.equal(ghost.nextGhostHold(false, false, 300, 0), 0);
  assert.equal(ghost.nextGhostHold(false, true, 0, 0), 0, 'an empty pane holds nothing');
  assert.equal(ghost.nextGhostHold(false, true, Number.NaN, 0), 0);
  assert.equal(ghost.nextGhostHold(true, true, 80, Number.NaN), 0);
});


test('a cancelled partial Full is not the Full of its Quick', () => {
  const value = { profile: { full_mode: 'auto_continue' }, tiers: {
    request_id: '1', quick: { state: 'ready', request_id: '1', attempt_id: 'q1' },
    full: { state: 'ready', request_id: '1', attempt_id: 'f1', draft_complete: false, draft_owner: { attempt_id: 'f1' } },
  } };
  assert.equal(ghost.ghostHasCurrentFull(value), false);
  value.tiers.full.draft_complete = true;
  assert.equal(ghost.ghostHasCurrentFull(value), true);
  value.tiers.full.draft_owner.attempt_id = 'f0';
  assert.equal(ghost.ghostHasCurrentFull(value), false, 'a cancelled retry shows only older text');
});

test('a Full queued behind a running Quick counts as the current Full', () => {
  const value = { profile: { full_mode: 'manual_continue' }, tiers: {
    request_id: '1', quick: { state: 'running', request_id: '1', attempt_id: 'q1' },
    full: { state: 'running', phase: 'waiting_quick', request_id: '1' },
  } };
  assert.equal(ghost.ghostHasCurrentFull(value), true);
});

test('manual Full follows only the completed current Quick attempt', () => {
  const value = { profile: { full_mode: 'manual_continue' }, tiers: {
    request_id: '1', quick: { state: 'ready', request_id: '1', attempt_id: 'q2',
      draft: { answer: 'New Quick' }, draft_owner: { attempt_id: 'q2' }, draft_complete: true },
    full: { state: 'ready', request_id: '1', attempt_id: 'f1', draft_complete: true, draft_owner: { attempt_id: 'f1' },
      full_basis: { source: 'quick', quick_attempt_id: 'q1' } },
  } };
  assert.equal(ghost.ghostHasCompletedQuick(value), true);
  assert.equal(ghost.ghostHasCurrentFull(value), false);
  value.tiers.full.full_basis.quick_attempt_id = 'q2';
  assert.equal(ghost.ghostHasCurrentFull(value), true);
  value.tiers.quick.draft_complete = false;
  assert.equal(ghost.ghostHasCompletedQuick(value), false);
  assert.equal(ghost.ghostHasCurrentFull(value), false);
});

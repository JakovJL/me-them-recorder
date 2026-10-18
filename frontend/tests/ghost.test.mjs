import { test } from 'node:test';
import assert from 'node:assert/strict';
import { get } from 'svelte/store';
import { setupPywebviewMock } from './helpers.mjs';

setupPywebviewMock();
const ghost = await import('../src/lib/ghost.js');
const { settings, interviewSession } = await import('../src/lib/store.js');
const { normalizeInterviewSnapshot } = await import('../src/lib/interview.js');
const { applyEvent } = await import('../src/lib/bridge.js');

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

test('native state replies hydrate the effective state envelope', () => {
  ghost.applyGhostState({ok: true, state: {enabled: true, capture_excluded: true, opacity: 75}});
  assert.equal(get(ghost.ghostState).enabled, true);
  assert.equal(get(ghost.ghostState).capture_excluded, true);
  assert.equal(get(settings).interview_ghost_opacity, 75);
  ghost.applyGhostState({enabled: false});
});

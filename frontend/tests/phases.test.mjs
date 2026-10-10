import { test, describe } from 'node:test';
import assert from 'node:assert/strict';
import { get } from 'svelte/store';
import { setupPywebviewMock } from './helpers.mjs';

setupPywebviewMock();

const { createPhaseState, applyPhaseEvent, visiblePhases, PHASES, REASONING_TAIL_CHARS } = await import('../src/lib/analysisPhases.js');
const { analysisPhase, analysisSaved } = await import('../src/lib/store.js');
const { applyEvent } = await import('../src/lib/bridge.js');

const WINDOW = 'x'.repeat(350);

describe('createPhaseState', () => {
  test('seeds a send-phase state for N parts with the run clock origin', () => {
    const before = Date.now();
    const state = createPhaseState(3);
    assert.equal(state.parts, 3);
    assert.equal(state.phase, 'send');
    assert.equal(state.part, 1);
    assert.equal(state.tail, '');
    assert.equal(state.written, 0);
    assert.ok(Number.isFinite(state.startedAt) && state.startedAt >= before,
      'the state records when the run started');
  });
  test('single-part run seeds parts=1', () => {
    assert.equal(createPhaseState(1).parts, 1);
  });
  test('invalid input falls back to a single part', () => {
    assert.equal(createPhaseState(0).parts, 1);
    assert.equal(createPhaseState(NaN).parts, 1);
    assert.equal(createPhaseState(undefined).parts, 1);
  });
});

describe('visiblePhases', () => {
  test('multi-part runs show every phase including merge', () => {
    assert.deepEqual(visiblePhases(2), ['send', 'reason', 'write', 'merge', 'finalize']);
    assert.deepEqual(visiblePhases(5), PHASES);
  });
  test('single-part runs hide merge', () => {
    assert.deepEqual(visiblePhases(1), ['send', 'reason', 'write', 'finalize']);
  });
  test('invalid input is treated as a single part', () => {
    assert.deepEqual(visiblePhases(0), ['send', 'reason', 'write', 'finalize']);
  });
});

describe('applyPhaseEvent', () => {
  test('send updates the phase and the part/parts pair', () => {
    const state = applyPhaseEvent(createPhaseState(1), { phase: 'send', part: 2, parts: 3 });
    assert.equal(state.phase, 'send');
    assert.equal(state.part, 2);
    assert.equal(state.parts, 3);
  });
  test('send clamps the part into the 1..parts range', () => {
    const state = applyPhaseEvent(createPhaseState(2), { phase: 'send', part: 9, parts: 2 });
    assert.equal(state.part, 2);
    assert.equal(applyPhaseEvent(createPhaseState(2), { phase: 'send', part: 0, parts: 2 }).part, 1);
  });
  test('reasoning sets phase reason and stores the window', () => {
    const state = applyPhaseEvent(createPhaseState(1), { type: 'reasoning', text: WINDOW });
    assert.equal(state.phase, 'reason');
    assert.equal(state.tail, WINDOW);
  });
  test('reasoning adopts part/parts when the bridge sends them', () => {
    let state = applyPhaseEvent(createPhaseState(1), { phase: 'send', part: 1, parts: 3 });
    state = applyPhaseEvent(state, { type: 'reasoning', text: 'r', part: 2, parts: 3 });
    assert.equal(state.phase, 'reason');
    assert.equal(state.part, 2);
    assert.equal(state.parts, 3);
  });
  test('the run clock origin survives every folded event', () => {
    let state = createPhaseState(2);
    const origin = state.startedAt;
    state = applyPhaseEvent(state, { phase: 'send', part: 1, parts: 2 });
    state = applyPhaseEvent(state, { type: 'reasoning', text: 'r' });
    state = applyPhaseEvent(state, { type: 'content', written: 10, part: 1, parts: 2 });
    assert.equal(state.startedAt, origin);
  });
  test('reasoning REPLACES the tail — never appends', () => {
    let state = applyPhaseEvent(createPhaseState(1), { type: 'reasoning', text: 'first window' });
    state = applyPhaseEvent(state, { type: 'reasoning', text: 'second window' });
    assert.equal(state.tail, 'second window');
  });
  test('an oversized window is clamped to the tail budget', () => {
    const long = 'a'.repeat(400) + 'tail-end';
    const state = applyPhaseEvent(createPhaseState(1), { type: 'reasoning', text: long });
    assert.equal(state.tail.length, REASONING_TAIL_CHARS);
    assert.ok(state.tail.endsWith('tail-end'));
  });
  test('reset discards the tail; the counter waits for the next content event', () => {
    let state = applyPhaseEvent(createPhaseState(2), { type: 'reasoning', text: 'thinking…' });
    state = applyPhaseEvent(state, { type: 'content', written: 1200, part: 1, parts: 2 });
    state = applyPhaseEvent(state, { type: 'reset', text: '' });
    assert.equal(state.tail, '');
    // The bridge owns cumulative counting: a reset alone does not zero the
    // counter — the next content event carries the recomputed total.
    assert.equal(state.written, 1200);
  });
  test('content sets phase write and the accepted counter', () => {
    const state = applyPhaseEvent(createPhaseState(1), { type: 'content', written: 9800, part: 1, parts: 1 });
    assert.equal(state.phase, 'write');
    assert.equal(state.written, 9800);
  });
  test('content keeps the counter cumulative across parts', () => {
    let state = applyPhaseEvent(createPhaseState(2), { type: 'content', written: 9800, part: 1, parts: 2 });
    state = applyPhaseEvent(state, { type: 'content', written: 18400, part: 2, parts: 2 });
    assert.equal(state.written, 18400);
    assert.equal(state.part, 2);
  });
  test('merge sets the merge phase', () => {
    const state = applyPhaseEvent(createPhaseState(2), { phase: 'merge' });
    assert.equal(state.phase, 'merge');
  });
  test('content during the merge phase keeps the merge step lit', () => {
    let state = applyPhaseEvent(createPhaseState(2), { phase: 'merge' });
    state = applyPhaseEvent(state, { type: 'content', written: 20400, part: 2, parts: 2 });
    assert.equal(state.phase, 'merge');
    assert.equal(state.written, 20400);
  });
  test('reasoning during the merge phase does not regress the stepper', () => {
    let state = applyPhaseEvent(createPhaseState(2), { phase: 'merge' });
    state = applyPhaseEvent(state, { type: 'reasoning', text: 'merging thoughts' });
    assert.equal(state.phase, 'merge');
    assert.equal(state.tail, 'merging thoughts');
  });
  test('finalize sets the finalize phase', () => {
    const state = applyPhaseEvent(createPhaseState(1), { phase: 'finalize' });
    assert.equal(state.phase, 'finalize');
  });
  test('idle clears the state to null', () => {
    const state = applyPhaseEvent(createPhaseState(1), { phase: 'idle' });
    assert.equal(state, null);
  });
  test('unknown event types are ignored', () => {
    const state = createPhaseState(1);
    assert.equal(applyPhaseEvent(state, { type: 'citation', text: 'x' }), state);
    assert.equal(applyPhaseEvent(state, { type: 'something_new' }), state);
  });
  test('unknown coarse phases are ignored', () => {
    const state = createPhaseState(1);
    assert.equal(applyPhaseEvent(state, { phase: 'quantum' }), state);
  });
  test('no state + unknown event stays null (nothing materialized)', () => {
    assert.equal(applyPhaseEvent(null, { type: 'citation' }), null);
    assert.equal(applyPhaseEvent(null, { phase: 'quantum' }), null);
  });
  test('a null state is seeded on the first real event', () => {
    const state = applyPhaseEvent(null, { phase: 'send', part: 1, parts: 4 });
    assert.equal(state.parts, 4);
    assert.equal(state.phase, 'send');
    assert.equal(state.part, 1);
    assert.equal(state.tail, '');
    assert.equal(state.written, 0);
    assert.ok(Number.isFinite(state.startedAt));
  });
  test('malformed events never throw nor mutate', () => {
    const state = createPhaseState(2);
    assert.equal(applyPhaseEvent(state, null), state);
    assert.equal(applyPhaseEvent(state, 'junk'), state);
    const frozen = Object.freeze({ ...state });
    assert.deepEqual(
      applyPhaseEvent(frozen, { type: 'reasoning', text: 'w' }),
      { parts: 2, phase: 'reason', part: 1, tail: 'w', written: 0, startedAt: state.startedAt },
    );
  });
});

describe('bridge analysis_phase wiring', () => {
  test('analysis_phase folds payloads into the analysisPhase store', () => {
    applyEvent({ kind: 'analysis_state', payload: 'running' });
    applyEvent({ kind: 'analysis_phase', payload: { phase: 'send', part: 1, parts: 2 } });
    const state = get(analysisPhase);
    assert.equal(state.parts, 2);
    assert.equal(state.phase, 'send');
    assert.equal(state.part, 1);
    assert.equal(state.tail, '');
    assert.equal(state.written, 0);
    assert.ok(Number.isFinite(state.startedAt));
    applyEvent({ kind: 'analysis_phase', payload: { type: 'reasoning', text: WINDOW } });
    assert.equal(get(analysisPhase).phase, 'reason');
    assert.equal(get(analysisPhase).tail, WINDOW);
    applyEvent({ kind: 'analysis_phase', payload: { type: 'content', written: 640, part: 1, parts: 2 } });
    assert.equal(get(analysisPhase).phase, 'write');
    assert.equal(get(analysisPhase).written, 640);
  });
  test('a reset event through the bridge discards the tail and keeps the counter', () => {
    applyEvent({ kind: 'analysis_phase', payload: { type: 'reset', text: '' } });
    const state = get(analysisPhase);
    assert.equal(state.tail, '');
    assert.equal(state.written, 640); // the bridge recomputes on the next content event
  });
  test('an idle event through the bridge clears the store', () => {
    applyEvent({ kind: 'analysis_phase', payload: { phase: 'idle' } });
    assert.equal(get(analysisPhase), null);
  });
  test('unknown event types through the bridge are ignored', () => {
    applyEvent({ kind: 'analysis_phase', payload: { phase: 'send', part: 1, parts: 1 } });
    const before = get(analysisPhase);
    applyEvent({ kind: 'analysis_phase', payload: { type: 'hologram', text: '?' } });
    assert.deepEqual(get(analysisPhase), before);
  });
  test('analysis_state leaving running clears the phase', () => {
    applyEvent({ kind: 'analysis_phase', payload: { phase: 'send', part: 1, parts: 1 } });
    applyEvent({ kind: 'analysis_state', payload: 'ready' });
    assert.equal(get(analysisPhase), null);
  });
  test('analysis_error state transition clears the phase too', () => {
    applyEvent({ kind: 'analysis_state', payload: 'running' });
    applyEvent({ kind: 'analysis_phase', payload: { phase: 'send', part: 1, parts: 1 } });
    applyEvent({ kind: 'analysis_state', payload: 'error' });
    assert.equal(get(analysisPhase), null);
  });
  test('only the terminal state clears the phase, not a replayed saved result', () => {
    applyEvent({ kind: 'analysis_state', payload: 'running' });
    applyEvent({ kind: 'analysis_phase', payload: { phase: 'send', part: 1, parts: 1 } });
    applyEvent({ kind: 'analysis_done', payload: { summary: 'done' } });
    assert.equal(get(analysisPhase).phase, 'send');
    applyEvent({ kind: 'analysis_state', payload: 'ready' });
    assert.equal(get(analysisPhase), null);
  });
  test('analysis_done with a null payload keeps the live phase while running', () => {
    // load_meeting re-emits analysis_done=None for a meeting whose job is
    // still running; the phase stream continues, so the card must keep its
    // live state (regression 2026-09-29).
    applyEvent({ kind: 'analysis_state', payload: 'running' });
    applyEvent({ kind: 'analysis_phase', payload: { phase: 'send', part: 1, parts: 2 } });
    const before = get(analysisPhase);
    applyEvent({ kind: 'analysis_done', payload: null });
    assert.deepEqual(get(analysisPhase), before);
    // A saved result can be replayed during a refresh, too.
    applyEvent({ kind: 'analysis_done', payload: { summary: 'done' } });
    assert.deepEqual(get(analysisPhase), before);
    applyEvent({ kind: 'analysis_state', payload: 'ready' });
    assert.equal(get(analysisPhase), null);
  });
});

describe('analysisSaved flag', () => {
  test('analysis_saved dispatch drives the store; anything non-true is unsaved', () => {
    applyEvent({ kind: 'analysis_saved', payload: true });
    assert.equal(get(analysisSaved), true);
    applyEvent({ kind: 'analysis_saved', payload: false });
    assert.equal(get(analysisSaved), false);
    applyEvent({ kind: 'analysis_saved', payload: 1 });
    assert.equal(get(analysisSaved), false);
  });
});

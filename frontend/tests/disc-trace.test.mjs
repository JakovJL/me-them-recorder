import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  DISC_SLOTS, advanceDiscTrace, createDiscTrace, discLevel, discTracePosition, foldDiscTrace,
  loadDiscEnvelope, resetDiscTrace,
} from '../src/lib/disc-trace.js';

// The conversation disc's trace: two rings of level slots that always hold
// the whole recording in one turn.

const near = (actual, expected) => assert.ok(
  Math.abs(actual - expected) < 1e-9, `${actual} is not ${expected}`,
);

test('the drawn height keeps quiet speech visible and stays within the ring', () => {
  assert.equal(discLevel(0), 0);
  assert.equal(discLevel(1), 1);
  assert.equal(discLevel(-3), 0);
  assert.equal(discLevel(7), 1);
  assert.equal(discLevel('loud'), 0);
  near(discLevel(0.25), Math.pow(0.25, 0.7));
  assert.ok(discLevel(0.25) > 0.25);
});

test('a new trace is empty and one turn covers the revolution', () => {
  const trace = createDiscTrace();
  assert.equal(trace.slots, DISC_SLOTS);
  assert.equal(trace.turn, 300);
  assert.equal(trace.seconds, 0);
  assert.equal(trace.me.length, DISC_SLOTS);
  assert.ok(trace.me.every((value) => value === 0) && trace.them.every((value) => value === 0));
});

test('the current levels land under the needle and a short gap is bridged', () => {
  const trace = createDiscTrace(300, 720); // 2.4 slots per second
  assert.equal(advanceDiscTrace(trace, 1, 0.5, 0), 0);
  assert.equal(trace.seconds, 1);
  // One second of missed paints is painted with the level that was playing.
  assert.deepEqual(trace.me.slice(0, 4), [0.5, 0.5, 0.5, 0]);
  assert.ok(trace.them.every((value) => value === 0));
  near(discTracePosition(trace), 2.4);
});

test('the louder level of a slot wins', () => {
  const trace = createDiscTrace(300, 720);
  advanceDiscTrace(trace, 0.1, 0.8, 0.1);
  advanceDiscTrace(trace, 0.1, 0.2, 0.6);
  assert.equal(trace.me[0], 0.8);
  assert.equal(trace.them[0], 0.6);
});

test('a blind stretch stays empty instead of being painted with the current level', () => {
  const trace = createDiscTrace(300, 720);
  advanceDiscTrace(trace, 1, 0.5, 0);
  // The window was hidden for ten seconds: nobody saw that sound.
  advanceDiscTrace(trace, 10, 0.9, 0);
  assert.equal(trace.seconds, 11);
  assert.ok(trace.me.slice(3, 26).every((value) => value === 0));
  assert.equal(trace.me[26], 0.9);
});

test('a backend tick corrects the clock only once it drifts apart', () => {
  const trace = createDiscTrace(300, 720);
  for (let i = 0; i < 5; i += 1) advanceDiscTrace(trace, 1, 0.4, 0);
  advanceDiscTrace(trace, 0.1, 0.4, 0, 5.9);
  near(trace.seconds, 5.1);
  advanceDiscTrace(trace, 0.1, 0.4, 0, 20);
  assert.equal(trace.seconds, 20);
  // The jump is not bridged: the skipped slots stay empty.
  assert.ok(trace.me.slice(13, 48).every((value) => value === 0));
  assert.equal(trace.me[48], 0.4);
  // No tick at all leaves the local clock alone.
  advanceDiscTrace(trace, 0.5, 0, 0, null);
  assert.equal(trace.seconds, 20.5);
});

test('folding keeps the louder of each pair and doubles the turn', () => {
  const trace = createDiscTrace(10, 8);
  trace.me.splice(0, 8, 0.1, 0.9, 0, 0, 0.5, 0.4, 0, 0.3);
  trace.them.splice(0, 8, 0, 0, 0.7, 0.2, 0, 0, 0, 0);
  foldDiscTrace(trace);
  assert.deepEqual(trace.me, [0.9, 0, 0.5, 0.3, 0, 0, 0, 0]);
  assert.deepEqual(trace.them, [0, 0.7, 0, 0, 0, 0, 0, 0]);
  assert.equal(trace.turn, 20);
});

test('the needle completing a turn folds the trace and continues from the half', () => {
  const trace = createDiscTrace(10, 8);
  let folds = 0;
  for (let i = 0; i < 10; i += 1) folds += advanceDiscTrace(trace, 1, 0.6, 0);
  assert.equal(folds, 1);
  assert.equal(trace.turn, 20);
  assert.equal(discTracePosition(trace), 4);
  assert.deepEqual(trace.me, [0.6, 0.6, 0.6, 0.6, 0.6, 0, 0, 0]);
  // The whole meeting keeps fitting one turn however long it runs.
  for (let i = 0; i < 70; i += 1) advanceDiscTrace(trace, 1, 0.6, 0);
  assert.equal(trace.turn, 160);
  assert.equal(trace.seconds, 80);
  assert.equal(discTracePosition(trace), 4);
});

test('reset empties the rings and sizes the turn for the clock it starts at', () => {
  const trace = createDiscTrace(300, 720);
  advanceDiscTrace(trace, 2, 0.5, 0.5);
  resetDiscTrace(trace, 700);
  assert.equal(trace.seconds, 700);
  assert.equal(trace.turn, 1200);
  assert.ok(trace.me.every((value) => value === 0) && trace.them.every((value) => value === 0));
  resetDiscTrace(trace);
  assert.equal(trace.seconds, 0);
  assert.equal(trace.turn, 300);
});

test('the level history redraws the trace second by second without gaps', () => {
  const trace = createDiscTrace(300, 720);
  advanceDiscTrace(trace, 1, 0.9, 0.9); // an older picture, replaced wholesale
  const total = loadDiscEnvelope(trace, { step: 1, me: [0, 100, 0, 25], them: [0, 0, 49, 0] }, 4);
  assert.equal(total, 4);
  assert.equal(trace.seconds, 4);
  // Second 1 covers slots 2.4–4.8, second 3 covers 7.2–9.6.
  assert.deepEqual(trace.me.slice(0, 11).map((value) => Number(value.toFixed(4))),
    [0, 0, 1, 1, 1, 0, 0, 0.3789, 0.3789, 0.3789, 0]);
  assert.deepEqual(trace.them.slice(3, 9).map((value) => Number(value.toFixed(4))),
    [0, 0.6069, 0.6069, 0.6069, 0.6069, 0]);
});

test('a long history picks the turn that holds it and follows the capture clock', () => {
  const trace = createDiscTrace(300, 720);
  const me = new Array(700).fill(50);
  assert.equal(loadDiscEnvelope(trace, { step: 1, me, them: null }, 705.5), 705.5);
  assert.equal(trace.turn, 1200);
  // 700 s of speech fill the first 420 slots; the rest of the turn is empty.
  assert.ok(trace.me.slice(0, 420).every((value) => value > 0));
  assert.ok(trace.me.slice(420).every((value) => value === 0));
  assert.ok(trace.them.every((value) => value === 0));
  // A broken reply draws nothing and does not throw.
  assert.equal(loadDiscEnvelope(trace, null, 0), 0);
  assert.equal(trace.seconds, 0);
});

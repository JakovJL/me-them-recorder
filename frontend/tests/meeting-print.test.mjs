import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  meetingDiscGeometry, printHasSpeech, printRing, ringPaths,
} from '../src/lib/meeting-print.js';

// A meeting's picture in a history row: two rings of digits from the backend
// become arcs of a small disc.

test('digits read as silence and three strengths', () => {
  assert.deepEqual(printRing('0139467'), [0, 1, 1, 3, 2, 2, 3]);
  // Anything that is not a string of digits draws nothing.
  assert.deepEqual(printRing(''), []);
  assert.deepEqual(printRing('12a'), []);
  assert.deepEqual(printRing(undefined), []);
});

test('a print has speech when either ring does', () => {
  assert.equal(printHasSpeech({ outer: '0090', inner: '' }), true);
  assert.equal(printHasSpeech({ outer: '', inner: '0001' }), true);
  assert.equal(printHasSpeech({ outer: '0000', inner: '' }), false);
  assert.equal(printHasSpeech(null), false);
});

test('consecutive slices of one strength join into one arc from 12 o’clock', () => {
  // Four slices: the first half spoken at full strength.
  const paths = ringPaths('9900', 20, 20, 10);
  // Starts at the top (20, 10), sweeps clockwise to the bottom (20, 30).
  assert.equal(paths[3], 'M20.00 10.00A10 10 0 0 1 20.00 30.00');
  assert.equal(paths[1], '');
  assert.equal(paths[2], '');
});

test('each strength gets its own path and silence leaves a gap', () => {
  const paths = ringPaths('9020', 20, 20, 10);
  assert.equal(paths[3], 'M20.00 10.00A10 10 0 0 1 30.00 20.00');
  assert.equal(paths[1], 'M20.00 30.00A10 10 0 0 1 10.00 20.00');
  assert.equal(paths[2], '');
});

test('a ring spoken all the way round is drawn as two halves', () => {
  const paths = ringPaths('9999', 20, 20, 10);
  assert.equal(
    paths[3],
    'M20.00 10.00A10 10 0 0 1 20.00 30.00A10 10 0 0 1 20.00 10.00',
  );
});

test('a run longer than half the ring uses the large arc', () => {
  const paths = ringPaths('9990', 20, 20, 10);
  assert.equal(paths[3], 'M20.00 10.00A10 10 0 1 1 10.00 20.00');
});

test('a call draws two rings, a one-voice meeting one wide ring', () => {
  const call = meetingDiscGeometry({ outer: '9000', inner: '0900' }, 40);
  assert.ok(call.inner);
  assert.ok(call.inner.radius < call.outer.radius);
  // The rings do not overlap and stay inside the plate, outside the hub.
  assert.ok(call.outer.radius - call.width / 2 > call.inner.radius + call.width / 2);
  assert.ok(call.outer.radius + call.width / 2 < call.plate);
  assert.ok(call.inner.radius - call.width / 2 > call.hub);

  const room = meetingDiscGeometry({ outer: '9090', inner: '' }, 40);
  assert.equal(room.inner, null);
  assert.ok(room.width > call.width);
  assert.ok(room.outer.radius - room.width / 2 > room.hub);
});

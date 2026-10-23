import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  createGhostFollow, GHOST_FOLLOW_RETURN_MS, GHOST_FOLLOW_RECHECK_MS,
} from '../src/lib/ghost-follow.js';

// Sticky bottom of the Ghost live transcript: a manual scroll into history is
// temporary; once the reader leaves the scroller alone for the reading pause
// and new text is waiting, it returns to the latest line.

function clock(start = 0) {
  let value = start;
  return { now: () => value, set: (next) => { value = next; } };
}

test('follows new text by default and has nothing to schedule', () => {
  const follow = createGhostFollow({ now: clock().now });
  assert.equal(follow.following, true);
  assert.equal(follow.noteContent(), 'scroll');
  assert.deepEqual(follow.check(), { action: 'idle' });
});

test('returns to the latest line after the reading pause once new text waits', () => {
  const time = clock(1_000);
  const follow = createGhostFollow({ now: time.now });
  follow.leave();
  assert.equal(follow.following, false);

  time.set(2_000);
  assert.equal(follow.noteContent(), 'wait', 'history reading is not interrupted at once');
  assert.deepEqual(follow.check(), { action: 'wait', delay: GHOST_FOLLOW_RETURN_MS - 1_000 });

  time.set(1_000 + GHOST_FOLLOW_RETURN_MS);
  assert.deepEqual(follow.check(), { action: 'return' });

  follow.arrive();
  assert.equal(follow.following, true);
  assert.equal(follow.pendingNew, false);
  assert.equal(follow.noteContent(), 'scroll', 'follows again after the return');
});

test('silence never yanks the reader back', () => {
  const time = clock();
  const follow = createGhostFollow({ now: time.now });
  follow.leave();
  time.set(GHOST_FOLLOW_RETURN_MS * 10);
  assert.deepEqual(follow.check(), { action: 'idle' });

  assert.equal(follow.noteContent(), 'wait');
  assert.deepEqual(follow.check(), { action: 'return' }, 'text after a long pause returns at once');
});

test('continued scrolling while away restarts the reading pause', () => {
  const time = clock();
  const follow = createGhostFollow({ now: time.now });
  follow.leave();
  time.set(4_000);
  follow.leave();
  time.set(5_000);
  follow.noteContent();
  time.set(7_000);
  assert.deepEqual(follow.check(), { action: 'wait', delay: GHOST_FOLLOW_RETURN_MS - 3_000 });
  time.set(4_000 + GHOST_FOLLOW_RETURN_MS);
  assert.deepEqual(follow.check(), { action: 'return' });
});

test('a held pointer postpones the return; release restarts the pause', () => {
  const time = clock();
  const follow = createGhostFollow({ now: time.now });
  follow.leave();
  follow.noteContent();
  follow.hold(true);
  time.set(GHOST_FOLLOW_RETURN_MS * 2);
  assert.deepEqual(follow.check(), { action: 'wait', delay: GHOST_FOLLOW_RECHECK_MS });

  follow.hold(false);
  time.set(GHOST_FOLLOW_RETURN_MS * 2 + 2_000);
  assert.deepEqual(follow.check(), { action: 'wait', delay: GHOST_FOLLOW_RETURN_MS - 2_000 });
  time.set(GHOST_FOLLOW_RETURN_MS * 3);
  assert.deepEqual(follow.check(), { action: 'return' });
});

test('a live selection postpones the return without restarting the pause', () => {
  const time = clock();
  const follow = createGhostFollow({ now: time.now });
  follow.leave();
  follow.noteContent();
  time.set(GHOST_FOLLOW_RETURN_MS + 1);
  assert.deepEqual(follow.check({ selection: true }), { action: 'wait', delay: GHOST_FOLLOW_RECHECK_MS });
  assert.deepEqual(follow.check({ selection: false }), { action: 'return' });
});

test('reaching the bottom by hand cancels the pending return', () => {
  const time = clock();
  const follow = createGhostFollow({ now: time.now });
  follow.leave();
  follow.noteContent();
  follow.arrive();
  time.set(GHOST_FOLLOW_RETURN_MS * 2);
  assert.deepEqual(follow.check(), { action: 'idle' });
});

test('releasing a pointer while following does not start a pause', () => {
  const time = clock();
  const follow = createGhostFollow({ now: time.now });
  follow.hold(true);
  follow.hold(false);
  assert.equal(follow.following, true);
  assert.equal(follow.noteContent(), 'scroll');
});

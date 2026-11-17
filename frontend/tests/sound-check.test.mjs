import { test } from 'node:test';
import assert from 'node:assert/strict';
import { get } from 'svelte/store';
import {
  noteSoundCheckLevel, resetSoundCheck, soundCheck, SOUND_CHECK_STALE_MS,
} from '../src/lib/sound-check.js';
import { applyEvent } from '../src/lib/bridge.js';

// Levels of the recorder's sound check before Start.

const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

test('each channel keeps its own level, clamped to the meter range', () => {
  resetSoundCheck();
  noteSoundCheckLevel({ channel: 'me', level: 0.42 });
  noteSoundCheckLevel({ channel: 'them', level: 7 });
  assert.deepEqual(get(soundCheck), { me: 0.42, them: 1 });
  noteSoundCheckLevel({ channel: 'me', level: -3 });
  assert.equal(get(soundCheck).me, 0);
  resetSoundCheck();
});

test('unknown channels and broken payloads are ignored', () => {
  resetSoundCheck();
  noteSoundCheckLevel({ channel: 'left', level: 0.9 });
  noteSoundCheckLevel(null);
  noteSoundCheckLevel({ channel: 'me', level: 'loud' });
  assert.deepEqual(get(soundCheck), { me: 0, them: 0 });
});

test('a level that stops arriving falls back to silence', async () => {
  resetSoundCheck();
  // System sound sends nothing while nothing plays: the last value must not
  // stay lit.
  noteSoundCheckLevel({ channel: 'them', level: 0.8 });
  assert.equal(get(soundCheck).them, 0.8);
  await wait(SOUND_CHECK_STALE_MS + 80);
  assert.equal(get(soundCheck).them, 0);
});

test('a fresh level keeps the channel lit past the first deadline', async () => {
  resetSoundCheck();
  noteSoundCheckLevel({ channel: 'me', level: 0.5 });
  await wait(SOUND_CHECK_STALE_MS - 120);
  noteSoundCheckLevel({ channel: 'me', level: 0.6 });
  await wait(200);
  assert.equal(get(soundCheck).me, 0.6);
  resetSoundCheck();
  assert.deepEqual(get(soundCheck), { me: 0, them: 0 });
});

test('sound_check_level bridge events feed the store', () => {
  resetSoundCheck();
  applyEvent({ kind: 'sound_check_level', payload: { channel: 'them', level: 0.31 } });
  assert.equal(get(soundCheck).them, 0.31);
  resetSoundCheck();
});

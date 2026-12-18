import { test } from 'node:test';
import assert from 'node:assert/strict';
import { get } from 'svelte/store';
import {
  noteSoundCheckLevel, resetSoundCheck, soundCheck, SOUND_CHECK_STALE_MS, MIC_DEAD_AFTER_MS,
} from '../src/lib/sound-check.js';
import { applyEvent, bridgePollDelay } from '../src/lib/bridge.js';
import { settings, windowVisible } from '../src/lib/store.js';

// Levels of the recorder's sound check before Start.

const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const silent = { me: 0, them: 0, meDead: false, meSpectrum: null, themSpectrum: null };

test('each channel keeps its own level, clamped to the meter range', () => {
  resetSoundCheck();
  noteSoundCheckLevel({ channel: 'me', level: 0.42 });
  noteSoundCheckLevel({ channel: 'them', level: 7 });
  assert.deepEqual(get(soundCheck), { ...silent, me: 0.42, them: 1 });
  noteSoundCheckLevel({ channel: 'me', level: -3 });
  assert.equal(get(soundCheck).me, 0);
  resetSoundCheck();
});

test('unknown channels and broken payloads are ignored', () => {
  resetSoundCheck();
  noteSoundCheckLevel({ channel: 'left', level: 0.9 });
  noteSoundCheckLevel(null);
  noteSoundCheckLevel({ channel: 'me', level: 'loud' });
  assert.deepEqual(get(soundCheck), silent);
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
  assert.deepEqual(get(soundCheck), silent);
});

test('sound_check_level bridge events feed the store', () => {
  resetSoundCheck();
  applyEvent({ kind: 'sound_check_level', payload: { channel: 'them', level: 0.31 } });
  assert.equal(get(soundCheck).them, 0.31);
  resetSoundCheck();
});

test('only an audible, visible, animated probe needs the faster bridge cadence', (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const initial = get(settings);
  const visible = get(windowVisible);
  t.after(() => {
    resetSoundCheck();
    settings.set(initial);
    windowVisible.set(visible);
  });
  resetSoundCheck();
  settings.set({ ...initial, animations: true });
  windowVisible.set(true);
  const idle = bridgePollDelay();
  const spectrum = new Array(24).fill(10);
  noteSoundCheckLevel({ channel: 'me', level: 0.1, spectrum });
  noteSoundCheckLevel({ channel: 'them', level: 0.9 });
  assert.equal(bridgePollDelay(), idle);
  for (const channel of ['them', 'me']) {
    noteSoundCheckLevel({ channel, level: 0.7, spectrum });
    assert.ok(bridgePollDelay() <= 50 && bridgePollDelay() < idle);
    windowVisible.set(false);
    assert.equal(bridgePollDelay(), idle);
    windowVisible.set(true);
    settings.set({ ...initial, animations: false });
    assert.equal(bridgePollDelay(), idle);
    settings.set({ ...initial, animations: true });
    t.mock.timers.tick(SOUND_CHECK_STALE_MS);
    assert.equal(bridgePollDelay(), idle);
  }
});

test('a changing spectrum at a fixed level reaches its own channel and expires with it', (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  resetSoundCheck();
  const send = (channel, band) => {
    const spectrum = new Array(24).fill(0);
    spectrum[band] = 255;
    applyEvent({ kind: 'sound_check_level', payload: { channel, level: 0.6, spectrum } });
  };
  send('them', 4);
  send('them', 7);
  assert.equal(get(soundCheck).themSpectrum[7], 255);
  t.mock.timers.tick(100);
  send('me', 2);
  t.mock.timers.tick(SOUND_CHECK_STALE_MS - 100);
  assert.equal(get(soundCheck).themSpectrum, null);
  assert.equal(get(soundCheck).meSpectrum[2], 255);
  resetSoundCheck();
  assert.deepEqual(get(soundCheck), silent);
});

test('a microphone sending exact zeros is called out only after a while', (t) => {
  t.mock.timers.enable({ apis: ['Date'], now: 1_000 });
  resetSoundCheck();
  noteSoundCheckLevel({ channel: 'me', level: 0, digital_silence: true });
  assert.equal(get(soundCheck).meDead, false);
  t.mock.timers.tick(MIC_DEAD_AFTER_MS);
  noteSoundCheckLevel({ channel: 'me', level: 0, digital_silence: true });
  assert.equal(get(soundCheck).meDead, true);
  // Any real sound (even a quiet room) clears it at once.
  noteSoundCheckLevel({ channel: 'me', level: 0.01 });
  assert.equal(get(soundCheck).meDead, false);
  resetSoundCheck();
});

test('a quiet but live microphone is never called silent', (t) => {
  t.mock.timers.enable({ apis: ['Date'], now: 1_000 });
  resetSoundCheck();
  for (let i = 0; i < 20; i += 1) {
    noteSoundCheckLevel({ channel: 'me', level: 0 });
    t.mock.timers.tick(1_000);
  }
  assert.equal(get(soundCheck).meDead, false);
  resetSoundCheck();
});

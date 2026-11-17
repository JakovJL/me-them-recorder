import { test, describe, before } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { get } from 'svelte/store';
import { formatPlaybackTime, requestAudioSeek, seekRequest } from '../src/lib/audio.js';
import { mount, unmount, tick } from './svelte-client.mjs';
import { setupJsdom, loadComponents } from './svelte-components.mjs';

const dom = setupJsdom();
dom.window.pywebview = { api: {
  get_meeting_audio: async () => ({ ok: true, tracks: [
    { label: 'me', url: 'http://localhost/synthetic-me.wav' },
    { label: 'them', url: 'http://localhost/synthetic-them.wav' },
  ] }),
} };
const { hasWav, currentMeeting } = await import('../src/lib/store.js');
let AudioPlayer;
before(async () => {
  ({ AudioPlayer } = await loadComponents(['components/AudioPlayer.svelte']));
});

async function openPlayer() {
  seekRequest.set(null);
  currentMeeting.set({ stem: 'synthetic_player' });
  hasWav.set(true);
  const instance = mount(AudioPlayer, { target: document.body });
  await tick();
  await new Promise((resolve) => setImmediate(resolve));
  await tick();
  const tracks = [...document.querySelectorAll('audio')];
  assert.equal(tracks.length, 2);
  const starts = [];
  tracks.forEach((element, index) => {
    Object.defineProperty(element, 'duration', { value: 10 + index * 2 });
    Object.defineProperty(element, 'readyState', { value: 1 });
    Object.defineProperty(element, 'ended', { get: () => element.currentTime >= element.duration });
    element.play = async () => { starts.push(element.currentTime); };
    element.pause = () => {};
    element.dispatchEvent(new dom.window.Event('loadedmetadata'));
  });
  await tick();
  return { tracks, starts, instance };
}

describe('BUG-015: replay after the audio ends', () => {
  test('Play after both tracks finish restarts both at zero', async () => {
    const { tracks, starts, instance } = await openPlayer();
    try {
      for (const element of tracks) {
        element.currentTime = element.duration;
        element.dispatchEvent(new dom.window.Event('timeupdate'));
        element.dispatchEvent(new dom.window.Event('ended'));
      }
      document.querySelector('.play').click();
      await tick();
      assert.deepEqual(starts, [0, 0]);
      assert.deepEqual(tracks.map((element) => element.currentTime), [0, 0]);
    } finally { await unmount(instance); document.body.innerHTML = ''; }
  });

  test('mid-track Play and an explicit seek keep their requested positions', async () => {
    const { tracks, starts, instance } = await openPlayer();
    try {
      tracks.forEach((element) => { element.currentTime = 5; });
      tracks[0].dispatchEvent(new dom.window.Event('timeupdate'));
      document.querySelector('.play').click();
      await tick();
      assert.deepEqual(starts, [5, 5]);
      requestAudioSeek(12);
      await tick();
      assert.deepEqual(tracks.map((element) => element.currentTime), [10, 12]);
    } finally { await unmount(instance); document.body.innerHTML = ''; }
  });
});

describe('formatPlaybackTime', () => {
  test('formats minutes and zero-padded seconds under an hour', () => {
    assert.equal(formatPlaybackTime(0), '0:00');
    assert.equal(formatPlaybackTime(5), '0:05');
    assert.equal(formatPlaybackTime(59), '0:59');
    assert.equal(formatPlaybackTime(60), '1:00');
    assert.equal(formatPlaybackTime(83.7), '1:23');
    assert.equal(formatPlaybackTime(3599), '59:59');
  });
  test('adds an hour field beyond 59:59', () => {
    assert.equal(formatPlaybackTime(3600), '1:00:00');
    assert.equal(formatPlaybackTime(5025), '1:23:45');
  });
  test('clamps invalid or negative input to zero', () => {
    assert.equal(formatPlaybackTime(-3), '0:00');
    assert.equal(formatPlaybackTime(NaN), '0:00');
    assert.equal(formatPlaybackTime(Infinity), '0:00');
    assert.equal(formatPlaybackTime(undefined), '0:00');
    assert.equal(formatPlaybackTime('bogus'), '0:00');
  });
});

describe('requestAudioSeek', () => {
  test('stores a fresh request object for each call', () => {
    requestAudioSeek(12.5);
    const first = get(seekRequest);
    assert.equal(first.seconds, 12.5);
    requestAudioSeek(12.5);
    const second = get(seekRequest);
    assert.equal(second.seconds, 12.5);
    assert.notEqual(second, first);
  });
  test('ignores invalid seconds so a bad timestamp cannot seek', () => {
    requestAudioSeek(7);
    requestAudioSeek(-1);
    requestAudioSeek(NaN);
    requestAudioSeek('bogus');
    assert.equal(get(seekRequest).seconds, 7);
  });
});

describe('stage 4: player and timestamp seek semantics', () => {
  const read = (rel) => readFileSync(new URL(rel, import.meta.url), 'utf8');

  test('the map slider announces human time (and the chapter) via aria-valuetext', () => {
    const src = read('../src/components/AudioPlayer.svelte');
    assert.match(src, /role="slider"/);
    assert.match(src, /aria-valuetext=\{valueText\}/);
    assert.match(src, /valueText = formatPlaybackTime\(tracks\.length \? current : 0\)/);
  });

  test('the transcript timestamp is a native button with one seek per activation', () => {
    const src = read('../src/components/TranscriptView.svelte');
    assert.match(src, /<button\s+type="button"\s+class="gutter-time"/);
    assert.match(src, /on:click=\{\(\) => playFrom\(paragraph\.start\)\}/);
    assert.match(src, /function playFrom\(seconds\) \{\s*follow = true;\s*requestAudioSeek\(seconds\);/);
    assert.doesNotMatch(src, /on:dblclick=\{\(\) => \{ if \(\$audioAvailable\)/,
      'no dblclick-only seek: keyboard activation must exist');
  });
});

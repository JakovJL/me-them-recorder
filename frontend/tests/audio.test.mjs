import { test, describe } from 'node:test';
import assert from 'node:assert/strict';
import { get } from 'svelte/store';
import { formatPlaybackTime, requestAudioSeek, seekRequest } from '../src/lib/audio.js';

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

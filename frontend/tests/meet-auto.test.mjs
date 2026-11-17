import { test, describe, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { get } from 'svelte/store';
import { setupPywebviewMock } from './helpers.mjs';
import { messages } from '../src/lib/i18n/index.js';
import { SETTINGS_NAV, settingsNavIndex } from '../src/lib/settings-nav.js';

const api = setupPywebviewMock();
const { recordingContext, recState, meetState } = await import('../src/lib/store.js');
const {
  meetCardView, prefillRecordingForm, onMeetStart, onMeetStop, formatLastSeen, answerMeetPrompt,
  stripCountdown, announceMeetStart, MEET_WINDOW_SECONDS,
} = await import('../src/lib/meet-auto.js');
const { shouldPlaySound, resolveMotif } = await import('../src/lib/sound.js');

const ON = { enabled: true, available: true, paused: false, claimed: false };

describe('meetCardView', () => {
  test('nothing while the feature is off', () => {
    assert.equal(meetCardView({ enabled: false }), null);
    assert.equal(meetCardView(null), null);
  });
  test('quiet status line only while idle', () => {
    assert.deepEqual(meetCardView(ON, 'idle'), { kind: 'status', paused: false, available: true });
    assert.equal(meetCardView(ON, 'recording'), null);
    assert.equal(meetCardView({ ...ON, paused: true }, 'idle').paused, true);
  });
  test('new meeting prompt while the claimed recording runs', () => {
    const view = meetCardView({ ...ON, claimed: true, prompt: true, can_remember: true, title: 'Sync', discard_seconds: 24 }, 'recording');
    assert.deepEqual(view, { kind: 'prompt', title: 'Sync', discardSeconds: 24 });
  });
  test('without a link code the card offers only "Don\'t record"', () => {
    const view = meetCardView({ ...ON, claimed: true, prompt: true, can_remember: false, title: 'Daily', discard_seconds: 20 }, 'recording');
    assert.deepEqual(view, { kind: 'discard', title: 'Daily', discardSeconds: 20 });
  });
  test('after 30 s the ordinary recording UI takes over', () => {
    assert.equal(meetCardView({ ...ON, claimed: true, prompt: false, discard_seconds: 0 }, 'recording'), null);
  });
});

describe('recording form prefill', () => {
  beforeEach(() => {
    recordingContext.update((value) => ({ ...value, phase: 'draft', meeting_title: '', them_name: '' }));
  });
  test('fills empty fields with the remembered meeting', () => {
    assert.equal(prefillRecordingForm({ title: 'AI Experts: Sync', them_name: 'Hanna' }), true);
    const form = get(recordingContext);
    assert.equal(form.meeting_title, 'AI Experts: Sync');
    assert.equal(form.them_name, 'Hanna');
  });
  test('never overwrites what the user typed', () => {
    recordingContext.update((value) => ({ ...value, meeting_title: 'My own title' }));
    prefillRecordingForm({ title: 'Remembered', them_name: 'Hanna' });
    const form = get(recordingContext);
    assert.equal(form.meeting_title, 'My own title');
    assert.equal(form.them_name, 'Hanna');
  });
  test('leaves an active recording form alone', () => {
    recordingContext.update((value) => ({ ...value, phase: 'recording' }));
    assert.equal(prefillRecordingForm({ title: 'Remembered' }), false);
  });
});

describe('meet-start and meet-stop', () => {
  beforeEach(() => {
    recState.set('idle');
    for (const key of Object.keys(api)) delete api[key];
  });
  test('an admitted start is claimed with its token', async () => {
    const calls = [];
    api.start_recording = async () => { calls.push('start'); return { ok: true }; };
    api.claim_meet_session = async (token) => { calls.push(`claim:${token}`); return { ok: true }; };
    const claimed = await onMeetStart({ detail: { token: 't-1', title: 'Sync' } });
    assert.equal(claimed, true);
    assert.deepEqual(calls, ['start', 'claim:t-1']);
  });
  test('a refused start is never claimed', async () => {
    const calls = [];
    api.start_recording = async () => { calls.push('start'); return { ok: false, error: { key: 'error.recordingInProgress' } }; };
    api.claim_meet_session = async () => { calls.push('claim'); return { ok: true }; };
    assert.equal(await onMeetStart({ detail: { token: 't-2' } }), false);
    assert.deepEqual(calls, ['start']);
  });
  test('an event without a token does nothing', async () => {
    api.start_recording = async () => assert.fail('started without a token');
    assert.equal(await onMeetStart({ detail: {} }), false);
  });
  test('meet-stop uses the ordinary stop', async () => {
    const calls = [];
    recState.set('recording');
    api.stop_recording = async () => { calls.push('stop'); return { ok: true }; };
    await onMeetStop();
    assert.ok(calls.includes('stop'));
  });
  test('prompt answers go to the bridge', async () => {
    let answered = '';
    api.answer_meet_prompt = async (choice) => { answered = choice; return { ok: true }; };
    await answerMeetPrompt('always');
    assert.equal(answered, 'always');
  });
});

describe('strip countdown and start announcement', () => {
  beforeEach(() => {
    for (const key of Object.keys(api)) delete api[key];
  });
  test('the bar drains over the 30-second window', () => {
    assert.equal(MEET_WINDOW_SECONDS, 30);
    assert.deepEqual(stripCountdown(30_000, 0), { seconds: 30, fraction: 1 });
    assert.deepEqual(stripCountdown(30_000, 15_000), { seconds: 15, fraction: 0.5 });
    assert.deepEqual(stripCountdown(30_000, 29_100), { seconds: 1, fraction: 0.03 });
    assert.deepEqual(stripCountdown(30_000, 31_000), { seconds: 0, fraction: 0 });
    assert.deepEqual(stripCountdown(null, 0), { seconds: 0, fraction: 0 });
  });
  test('a focused window gets no notification', async () => {
    api.notify_meet_recording = async () => assert.fail('notified while focused');
    assert.equal(await announceMeetStart({ title: 'Sync', notify: true }, { focused: true }), false);
  });
  test('switched off means silent', async () => {
    api.notify_meet_recording = async () => assert.fail('notified while switched off');
    assert.equal(await announceMeetStart({ title: 'Sync', notify: false }, { focused: false }), false);
  });
  test('an unfocused window gets a localized notification', async () => {
    let shown = null;
    api.notify_meet_recording = async (title, message) => { shown = [title, message]; return { ok: true }; };
    assert.equal(await announceMeetStart({ title: 'Sync', notify: true }, { focused: false }), true);
    assert.equal(shown[0], messages.en['meet.notifyTitle']);
    assert.equal(shown[1], 'Meet: Sync');
  });
  test('the start sound has its own motif and switch', () => {
    assert.ok(resolveMotif('meet_start', 1).length >= 2);
    const muted = { sound_notifications: false, sound_volume: 0.6 };
    assert.equal(shouldPlaySound({ ...muted, meet_notify: true }, 'meet_start', false), true,
      'the completion master switch does not mute the start signal');
    assert.equal(shouldPlaySound({ ...muted, meet_notify: false }, 'meet_start', false), false);
    assert.equal(shouldPlaySound({ sound_volume: 0.6, meet_notify: true }, 'meet_start', true), false,
      'a focused window stays quiet');
  });
});

describe('settings and strings', () => {
  test('the section sits right after Recording', () => {
    assert.equal(settingsNavIndex('meet'), settingsNavIndex('recording') + 1);
    assert.equal(SETTINGS_NAV.find((entry) => entry.key === 'meet').labelKey, 'settings.meetTab');
  });
  test('last seen dates', () => {
    assert.equal(formatLastSeen(0), '');
    assert.equal(formatLastSeen('x'), '');
    assert.ok(formatLastSeen(1763424000, 'en').length > 0);
  });
  test('backend Meet message keys exist in all 15 locales', () => {
    const source = readFileSync(new URL('../../gui/webapi/meet_auto.py', import.meta.url), 'utf8');
    const keys = [...source.matchAll(/msg\(\s*["']([a-zA-Z]+\.meet[a-zA-Z]+)["']/g)].map((match) => match[1]);
    assert.ok(keys.length >= 6, 'expected the Meet message keys');
    for (const key of keys) {
      for (const locale of Object.keys(messages)) {
        assert.ok(messages[locale][key], `${locale} missing ${key}`);
      }
    }
  });
  test('the live state store starts off', () => {
    assert.equal(get(meetState).enabled, false);
  });
});

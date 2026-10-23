// Meeting-context echo guard (BUG-001a / review F4): values the backend
// pushed through meeting_context are the persisted truth of the open meeting,
// so the sync must not echo them back — and when the user types and then
// reverts to such a value, the pending debounced send of the intermediate
// value must be cancelled, not fired after the fact. A value the backend
// ACKNOWLEDGED (ok response) becomes the new suppression reference, so a
// later user revert to it is still correctly recognized as already saved.
import { test, describe, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import { get } from 'svelte/store';
import { setupPywebviewMock } from './helpers.mjs';

const sent = [];
const mockApi = setupPywebviewMock({
  set_meeting_title: async (value) => {
    sent.push(['title', value]);
    return { ok: true, meeting_title: value };
  },
  set_them_name: async (value) => {
    sent.push(['them', value]);
    return { ok: true, them_name: value };
  },
});

const {
  meetingTitle, meetingTitlePushed, themName, themNamePushed,
  meetingMetaLoaded, meetingMetaMode, settings,
} = await import('../src/lib/store.js');
const { startMeetingContextSync } = await import('../src/lib/meeting-context.js');

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const tick = () => Promise.resolve();
const titleSends = () => sent.filter(([kind]) => kind === 'title');
const themSends = () => sent.filter(([kind]) => kind === 'them');

beforeEach(() => {
  sent.length = 0;
});

describe('meeting context echo guard', () => {
  test('revert to a backend-pushed value sends nothing and cancels the debounce', async () => {
    window.pywebview = { api: mockApi };
    settings.update((s) => ({ ...s, mode: 'call' }));
    meetingMetaLoaded.set(true);
    meetingMetaMode.set('call');
    meetingTitlePushed.set('X');
    meetingTitle.set('X');
    themNamePushed.set('Анна');
    themName.set('Анна');

    const stop = startMeetingContextSync();
    try {
      await tick();
      assert.deepEqual(titleSends(), [], 'the initial pushed value is not echoed');

      // Type, then revert inside the 350 ms debounce window.
      meetingTitle.set('Xa');
      await tick();
      meetingTitle.set('X');
      await tick();
      await sleep(500);
      assert.deepEqual(
        titleSends(), [],
        'revert to the pushed value must send nothing; the intermediate Xa timer must be cancelled'
      );
      assert.equal(get(meetingTitle), 'X');

      // Same shape for the "them" field.
      themName.set('Аннаб');
      await tick();
      themName.set('Анна');
      await tick();
      await sleep(500);
      assert.deepEqual(themSends(), []);
    } finally {
      stop();
    }
  });

  test('a real edit is sent and acknowledged, and reverts to it stay suppressed', async () => {
    window.pywebview = { api: mockApi };
    settings.update((s) => ({ ...s, mode: 'call' }));
    meetingMetaLoaded.set(true);
    meetingMetaMode.set('call');
    meetingTitlePushed.set('X');
    meetingTitle.set('X');

    const stop = startMeetingContextSync();
    try {
      await tick();

      meetingTitle.set('Y');
      await tick();
      await sleep(500);
      assert.deepEqual(titleSends(), [['title', 'Y']]);
      assert.equal(
        get(meetingTitlePushed), 'Y',
        'the acknowledged value becomes the guard reference'
      );

      sent.length = 0;
      meetingTitle.set('Yx');
      await tick();
      meetingTitle.set('Y');
      await tick();
      await sleep(500);
      assert.deepEqual(
        titleSends(), [],
        'revert to the acknowledged value is already on disk; nothing to send'
      );
      assert.equal(get(meetingTitle), 'Y');
    } finally {
      stop();
    }
  });

  test('pending context sends at once, a loaded meeting waits for a typing pause', async () => {
    window.pywebview = { api: mockApi };
    meetingMetaLoaded.set(false);
    meetingTitlePushed.set('');
    meetingTitle.set('');

    const stop = startMeetingContextSync();
    try {
      meetingTitle.set('Plan');
      await sleep(0);
      assert.deepEqual(titleSends(), [['title', 'Plan']], 'pending context is sent immediately');

      sent.length = 0;
      meetingMetaLoaded.set(true);
      meetingTitle.set('Plan B');
      await sleep(0);
      assert.deepEqual(titleSends(), [], 'a loaded meeting debounces the rewrite');
      await sleep(450);
      assert.deepEqual(titleSends(), [['title', 'Plan B']]);
    } finally {
      stop();
    }
  });
});

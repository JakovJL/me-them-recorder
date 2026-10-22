// Sidebar echo guard (BUG-001a / review F4): values the backend pushed
// through meeting_context are the persisted truth of the open meeting, so
// the sidebar must not echo them back — and when the user types and then
// reverts to such a value, the pending debounced send of the intermediate
// value must be cancelled, not fired after the fact. A value the backend
// ACKNOWLEDGED (ok response) becomes the new suppression reference, so a
// later user revert to it is still correctly recognized as already saved.
import { test, describe, before, beforeEach } from 'node:test';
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
  get_meeting_audio: async () => ({ ok: true, tracks: [] }),
});

const {
  meetingTitle, meetingTitlePushed, themName, themNamePushed,
  meetingMetaLoaded, meetingMetaMode, settings,
} = await import('../src/lib/store.js');
const { setupJsdom, loadComponents } = await import('./svelte-components.mjs');
const { mount, unmount, tick } = await import('./svelte-client.mjs');

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const titleSends = () => sent.filter(([kind]) => kind === 'title');
const themSends = () => sent.filter(([kind]) => kind === 'them');

let components;
before(async () => {
  components = await loadComponents([
    'components/RightSidebar.svelte',
    'components/BackgroundJobs.svelte',
    'components/AudioPlayer.svelte',
  ]);
});

beforeEach(() => {
  sent.length = 0;
});

describe('sidebar echo guard', () => {
  test('revert to a backend-pushed value sends nothing and cancels the debounce', async () => {
    setupJsdom();
    window.pywebview = { api: mockApi };
    settings.update((s) => ({ ...s, mode: 'call' }));
    meetingMetaLoaded.set(true);
    meetingMetaMode.set('call');
    meetingTitlePushed.set('X');
    meetingTitle.set('X');
    themNamePushed.set('Анна');
    themName.set('Анна');

    const instance = mount(components.RightSidebar, { target: document.body });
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
      unmount(instance);
    }
  });

  test('a real edit is sent and acknowledged, and reverts to it stay suppressed', async () => {
    setupJsdom();
    window.pywebview = { api: mockApi };
    settings.update((s) => ({ ...s, mode: 'call' }));
    meetingMetaLoaded.set(true);
    meetingMetaMode.set('call');
    meetingTitlePushed.set('X');
    meetingTitle.set('X');

    const instance = mount(components.RightSidebar, { target: document.body });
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
      unmount(instance);
    }
  });
});

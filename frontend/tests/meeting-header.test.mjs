// MeetingHeader: in-place editing of the meeting title and the "them" name,
// the Call-only "them" chip, the lock while a final pass runs, when the meeting
// began, and the result actions (Save for an unsaved fresh result, Share and
// the one-click chips for a saved meeting).
import { test, describe, before, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import { get } from 'svelte/store';
import { setupPywebviewMock } from './helpers.mjs';

const calls = [];
function recorder(name, result = { ok: true }) {
  return async (...args) => {
    calls.push({ name, args });
    return typeof result === 'function' ? { ...result(...args) } : { ...result };
  };
}

const api = setupPywebviewMock({
  save_outputs: recorder('save_outputs'),
  transcribe_last: recorder('transcribe_last'),
  share_meeting: recorder('share_meeting', { ok: true, job: 1 }),
  get_share_info: recorder('get_share_info', {
    ok: true, stem: 'm1', formats: {}, items: [{ kind: 'transcript', size: 2048 }], link: '', folder: '',
  }),
  set_meeting_title: recorder('set_meeting_title'),
  set_them_name: recorder('set_them_name'),
});

const {
  transcript, currentMeeting, meetings, meetingTitle, themName,
  meetingMetaLoaded, meetingMetaMode, settings, transcriptMode, channelHealth,
  transcriptDraft, transcriptSaveState, hasWav, hasTranscript,
  transcriptionState, recState, batch, shareJob,
} = await import('../src/lib/store.js');
const { setupJsdom, loadComponents } = await import('./svelte-components.mjs');
const { mount, unmount, tick } = await import('./svelte-client.mjs');

setupJsdom();
window.pywebview = { api };

const IDLE_BATCH = {
  state: 'idle', total: 0, done: 0, failed: 0, cancelled: 0,
  current: null, current_name: '', jobs: [],
};

function resetStores() {
  transcript.set([]);
  currentMeeting.set(null);
  meetings.set([]);
  meetingTitle.set('');
  themName.set('');
  meetingMetaLoaded.set(false);
  meetingMetaMode.set('');
  settings.update((value) => ({ ...value, mode: 'call' }));
  transcriptMode.set(null);
  channelHealth.set({ mode: 'call', me: null, them: null });
  transcriptDraft.set(false);
  transcriptSaveState.set('idle');
  hasWav.set(false);
  hasTranscript.set(false);
  transcriptionState.set('idle');
  recState.set('idle');
  batch.set(IDLE_BATCH);
  shareJob.set(null);
}

let components;
before(async () => {
  components = await loadComponents([
    'components/MeetingHeader.svelte', 'components/SharePanel.svelte',
    'components/KnownNameInput.svelte',
  ]);
});

beforeEach(() => {
  calls.length = 0;
  resetStores();
});

function mountHeader() {
  const instance = mount(components.MeetingHeader, { target: document.body });
  return {
    instance,
    cleanup() {
      unmount(instance);
      document.body.innerHTML = '';
    },
  };
}

function callNames() {
  return calls.map((entry) => entry.name);
}

function press(input, key) {
  input.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true }));
}

describe('meeting title editing', () => {
  test('clicking the title swaps in the bound input and Enter keeps the new value', async () => {
    meetingTitle.set('Alpha');
    const { cleanup } = mountHeader();
    try {
      await tick();
      assert.match(document.querySelector('.head-name')?.textContent ?? '', /Alpha/);

      document.querySelector('.head-title').click();
      await tick();
      await tick();
      const input = document.querySelector('.head-input');
      assert.ok(input, 'clicking the title opens the in-place input');
      assert.equal(input.value, 'Alpha', 'the input starts with the current title');

      input.value = 'Beta';
      input.dispatchEvent(new Event('input', { bubbles: true }));
      await tick();
      assert.equal(get(meetingTitle), 'Beta', 'the input writes through the store');

      press(input, 'Enter');
      await tick();
      assert.equal(document.querySelector('.head-input'), null, 'Enter closes the editor');
      const name = document.querySelector('h2.head-name');
      assert.ok(name, 'the heading returns');
      assert.match(name.textContent, /Beta/, 'the new title is shown');
      assert.equal(get(meetingTitle), 'Beta', 'Enter keeps the edited value');
    } finally {
      cleanup();
      resetStores();
    }
  });

  test('Escape restores the title the meeting had when editing started', async () => {
    meetingTitle.set('Alpha');
    const { cleanup } = mountHeader();
    try {
      await tick();
      document.querySelector('.head-title').click();
      await tick();
      await tick();
      const input = document.querySelector('.head-input');
      input.value = 'Changed';
      input.dispatchEvent(new Event('input', { bubbles: true }));
      await tick();

      press(input, 'Escape');
      await tick();
      assert.equal(get(meetingTitle), 'Alpha', 'Escape restores the starting value');
      assert.equal(document.querySelector('.head-input'), null, 'the editor closes');
      assert.match(document.querySelector('h2.head-name')?.textContent ?? '', /Alpha/);
    } finally {
      cleanup();
      resetStores();
    }
  });

  test('the title and the them chip freeze while a final pass runs', async () => {
    meetingTitle.set('Alpha');
    transcriptionState.set('running');
    const { cleanup } = mountHeader();
    try {
      await tick();
      const title = document.querySelector('.head-title');
      const chip = document.querySelector('.them-chip');
      assert.equal(title.disabled, true, 'the title is locked');
      assert.ok(chip, 'a pending Call meeting shows the chip');
      assert.equal(chip.disabled, true, 'the chip is locked');

      title.click();
      chip.click();
      await tick();
      assert.equal(document.querySelector('.head-input'), null, 'the title never opens');
      assert.equal(document.querySelector('.them-input'), null, 'the chip never opens');
      assert.equal(get(meetingTitle), 'Alpha', 'the title is unchanged');
    } finally {
      cleanup();
      resetStores();
    }
  });
});

describe('them chip visibility', () => {
  test('a loaded meeting follows its own mode, pending context the selected mode', async () => {
    settings.update((value) => ({ ...value, mode: 'room' }));
    meetingMetaLoaded.set(true);
    meetingMetaMode.set('call');
    const { cleanup } = mountHeader();
    try {
      await tick();
      assert.ok(document.querySelector('.them-chip'), 'a loaded Call meeting shows the chip');

      meetingMetaMode.set('room');
      await tick();
      assert.equal(document.querySelector('.them-chip'), null, 'a loaded Room meeting hides it');

      meetingMetaLoaded.set(false);
      meetingMetaMode.set('call');
      await tick();
      assert.equal(document.querySelector('.them-chip'), null, 'pending context follows settings.mode');

      settings.update((value) => ({ ...value, mode: 'call' }));
      await tick();
      assert.ok(document.querySelector('.them-chip'), 'switching the selected mode to Call shows it');
    } finally {
      cleanup();
      resetStores();
    }
  });
});

describe('result actions', () => {
  test('an unsaved fresh result offers Save, which reaches save_outputs', async () => {
    hasTranscript.set(true);
    transcript.set([{ start: 0, end: 1, text: 'hello' }]);
    const { cleanup } = mountHeader();
    try {
      await tick();
      const save = document.querySelector('.workspace-actions .btn-primary');
      assert.ok(save, 'the unsaved result offers Save in the header');
      assert.equal(save.disabled, false);

      save.click();
      await tick();
      await tick();
      assert.equal(
        callNames().filter((name) => name === 'save_outputs').length,
        1,
        'clicking Save calls the bridge once',
      );
    } finally {
      cleanup();
      resetStores();
    }
  });

  test('a saved meeting replaces Save with Share', async () => {
    hasTranscript.set(true);
    transcript.set([{ start: 0, end: 1, text: 'hello' }]);
    currentMeeting.set({ stem: 'm1' });
    const { cleanup } = mountHeader();
    try {
      await tick();
      const primary = [...document.querySelectorAll('.workspace-actions .btn-primary')];
      assert.deepEqual(primary.map((node) => node.textContent.trim()), ['Share'],
        'a saved meeting has nothing to save in the header');
      assert.equal(document.querySelector('.share-panel'), null, 'the window waits for a click');

      primary[0].click();
      await tick();
      assert.ok(document.querySelector('.share-panel'), 'Share opens its window');
      assert.equal(primary[0].getAttribute('aria-expanded'), 'true');

      currentMeeting.set({ stem: 'm2' });
      await tick();
      assert.equal(document.querySelector('.share-panel'), null, 'another meeting closes it');
    } finally {
      cleanup();
      resetStores();
    }
  });

  test('chips copy one thing at once and show what the meeting has', async () => {
    hasTranscript.set(true);
    transcript.set([{ start: 0, end: 1, text: 'hello' }]);
    currentMeeting.set({ stem: 'm1' });
    const { cleanup } = mountHeader();
    try {
      await tick();
      const chips = () => [...document.querySelectorAll('.file-chip')].map((node) => node.textContent.trim());
      assert.deepEqual(chips(), ['Transcript'], 'no audio and no link: only the text');

      hasWav.set(true);
      meetings.set([{ stem: 'm1', link: 'https://meet.google.com/abc-defg-hij' }]);
      await tick();
      assert.deepEqual(chips(), ['Recording', 'Transcript', 'Meet link']);

      document.querySelector('.file-chip').click();
      await new Promise((resolve) => setTimeout(resolve, 0));
      const share = calls.find((entry) => entry.name === 'share_meeting');
      assert.deepEqual(share.args, ['m1', ['recording'], 'mp3', 'copy']);
      shareJob.update((job) => ({ ...job, percent: 40 }));
      await tick();
      assert.match(chips()[0], /40%/, 'the chip shows how far the recording is');
      assert.equal(document.querySelector('.file-chip').disabled, true);
    } finally {
      cleanup();
      resetStores();
    }
  });
});

describe('when the meeting began', () => {
  test('the header shows the start of the recording and its length in words', async () => {
    hasTranscript.set(true);
    transcript.set([{ start: 0, end: 1860, text: 'hello' }]);
    currentMeeting.set({ stem: 'meeting_2020-12-23_10-30-00' });
    meetings.set([{
      stem: 'meeting_2020-12-23_10-30-00', title: 'Release', duration: 1860,
      // The text was saved when the meeting was over (BUG-128).
      saved_at: '2020-12-23T11:57:00',
    }]);
    const { cleanup } = mountHeader();
    try {
      await tick();
      const meta = document.querySelector('.head-meta').textContent.replace(/\s+/g, ' ');
      assert.match(meta, /Wednesday, December 23, 2020/);
      assert.match(meta, /10:30 AM, 31 min/);
      assert.doesNotMatch(meta, /11:57/);

      meetings.update(([meeting]) => [{ ...meeting, title: '' }]);
      await tick();
      assert.match(document.querySelector('.head-name').textContent, /December 23, 2020.*10:30/,
        'a meeting without a title is named by its start');
      assert.doesNotMatch(document.querySelector('.head-meta').textContent, /December/);
    } finally {
      cleanup();
      resetStores();
    }
  });
});

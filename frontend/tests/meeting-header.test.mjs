// MeetingHeader: in-place editing of the meeting title and the "them" name,
// the Call-only "them" chip, the lock while a final pass runs, and the result
// actions (Save for an unsaved fresh result, Export for a saved meeting).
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
  export_meeting: recorder('export_meeting', (stem) => ({ ok: true, path: `${stem}.md` })),
  open_folder: recorder('open_folder'),
  set_meeting_title: recorder('set_meeting_title'),
  set_them_name: recorder('set_them_name'),
});

const {
  transcript, currentMeeting, meetings, meetingTitle, themName,
  meetingMetaLoaded, meetingMetaMode, settings, transcriptMode, channelHealth,
  transcriptDraft, transcriptSaveState, hasWav, hasTranscript,
  transcriptionState, recState, batch,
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
}

let components;
before(async () => {
  components = await loadComponents([
    'components/MeetingHeader.svelte',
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

  test('a saved meeting replaces Save with Export', async () => {
    hasTranscript.set(true);
    transcript.set([{ start: 0, end: 1, text: 'hello' }]);
    currentMeeting.set({ stem: 'm1' });
    const { cleanup } = mountHeader();
    try {
      await tick();
      assert.equal(
        document.querySelector('.workspace-actions .btn-primary'),
        null,
        'a saved meeting has nothing to save in the header',
      );
      assert.ok(document.querySelector('.export-btn'), 'the export action is present');
    } finally {
      cleanup();
      resetStores();
    }
  });
});

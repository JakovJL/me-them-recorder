// BUG-122: a fast Interview or Ghost Stop while recognition was behind leaves
// a text without its end. The deferred queue adds it; the page says so while it
// does, and keeps saying it when that pass was cancelled, failed or lost with
// the app. A text that is whole says nothing.
import { test, describe, before, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import { get } from 'svelte/store';
import { setupPywebviewMock } from './helpers.mjs';

const api = setupPywebviewMock({ list_meetings: async () => ({ ok: true, meetings: get(meetings) }) });
globalThis.ResizeObserver ??= class { observe() {} unobserve() {} disconnect() {} };

const {
  currentMeeting, deferredPasses, hasWav, meetings, transcript, transcriptionState, transcriptDraft,
  transcriptQuality, meetingTab, view,
} = await import('../src/lib/store.js');
const { applyEvent } = await import('../src/lib/bridge.js');
const { setupJsdom, loadComponents } = await import('./svelte-components.mjs');
const { mount, unmount, tick } = await import('./svelte-client.mjs');

setupJsdom();
window.pywebview = { api };
globalThis.window.ResizeObserver ??= globalThis.ResizeObserver;

let components;
before(async () => {
  components = await loadComponents([
    'components/ProgressBar.svelte',
    'components/Dialog.svelte',
    'components/ConfirmDialog.svelte',
    'components/Dropdown.svelte',
    'components/Expandable.svelte',
    'components/TemplatePickerDialog.svelte',
    'components/ImproveTranscriptDialog.svelte',
    'components/TranscriptionProgress.svelte',
    'components/TranscriptView.svelte',
    'components/BackgroundJobs.svelte',
    'components/ActivityCenter.svelte',
    'components/MeetingDisc.svelte',
    'components/MeetingsCalendar.svelte',
    'components/EmptyState.svelte',
    'components/HistoryView.svelte',
  ]);
});

const STEM = 'meeting_a';
const row = (incomplete) => ({
  stem: STEM, title: 'Design review', saved_at: new Date().toISOString(), duration: 60,
  segment_count: 1, excerpt: 'x', speakers: [], draft: false,
  transcription: { quality: 'quick', ...(incomplete ? { incomplete: true } : {}) },
});
const pass = (extra = {}) => ({
  id: 9, stem: STEM, title: 'Design review', state: 'queued', progress: null, cause: 'tail', ...extra,
});

beforeEach(() => {
  currentMeeting.set({ stem: STEM });
  transcript.set([{ start: 0, end: 1, speaker: 'me', text: 'hello' }]);
  transcriptDraft.set(false);
  transcriptQuality.set('quick');
  transcriptionState.set('ready');
  hasWav.set(true);
  meetings.set([row(true)]);
  deferredPasses.set([]);
  view.set('transcript');
});

async function shown(name) {
  const instance = mount(components[name], { target: document.body });
  await tick();
  await tick();
  return () => {
    unmount(instance);
    document.body.innerHTML = '';
  };
}

const notice = () => document.querySelector('.draft-notice')?.textContent.replace(/\s+/g, ' ').trim() || '';

describe('the notice over the text', () => {
  test('says the end is on its way while its pass waits or runs', async () => {
    for (const state of ['queued', 'running']) {
      deferredPasses.set([pass({ state })]);
      const cleanup = await shown('TranscriptView');
      try {
        assert.match(notice(), /still being recognized.*added on its own/);
      } finally {
        cleanup();
      }
    }
  });

  test('a new recording that pushed the pass back changes nothing for the reader', async () => {
    deferredPasses.set([pass({ cause: 'recording' })]);
    const cleanup = await shown('TranscriptView');
    try {
      assert.match(notice(), /still being recognized/);
    } finally {
      cleanup();
    }
  });

  test('without a pass it says the end is missing and names the button', async () => {
    const cleanup = await shown('TranscriptView');
    try {
      assert.match(notice(), /has no end of the conversation.*press “Improve”/);
      assert.ok([...document.querySelectorAll('button')].some((item) => item.textContent.trim() === 'Improve'));
    } finally {
      cleanup();
    }
  });

  test('without saved sound it does not offer what cannot work', async () => {
    hasWav.set(false);
    const cleanup = await shown('TranscriptView');
    try {
      assert.match(notice(), /has no end of the conversation/);
      assert.doesNotMatch(notice(), /Improve/);
    } finally {
      cleanup();
    }
  });

  test('a whole text, another meeting and a running Improve show nothing', async () => {
    const cases = [
      () => meetings.set([row(false)]),
      () => currentMeeting.set({ stem: 'meeting_b' }),
      () => transcriptionState.set('running'),
      () => currentMeeting.set(null),
    ];
    for (const arrange of cases) {
      currentMeeting.set({ stem: STEM });
      meetings.set([row(true)]);
      transcriptionState.set('ready');
      arrange();
      const cleanup = await shown('TranscriptView');
      try {
        assert.equal(notice(), '');
      } finally {
        cleanup();
      }
    }
  });

  test('goes away when the finished text arrives, and only then the text is called ready', async () => {
    const ready = () => /Quick transcript is ready/.test(document.body.textContent);
    deferredPasses.set([pass({ state: 'running' })]);
    const cleanup = await shown('TranscriptView');
    try {
      assert.notEqual(notice(), '');
      assert.ok(!ready());
      applyEvent({ kind: 'deferred_passes', payload: [] });
      applyEvent({ kind: 'meeting_history', payload: [row(false)] });
      await tick();
      await tick();
      assert.equal(notice(), '');
      assert.ok(ready());
    } finally {
      cleanup();
    }
  });
});

test('the finished text comes in place: the reader stays where they are', () => {
  const text = [{ start: 0, end: 1, speaker: 'me', text: 'hello' }, { start: 9, end: 10, speaker: 'me', text: 'bye' }];
  const arrive = (extra) => {
    applyEvent({ kind: 'done', payload: [STEM, text, 'call', { quality: 'quick', ...extra }] });
    applyEvent({ kind: 'meeting_loaded', payload: { ...row(false), ...extra } });
  };
  view.set('recorder');
  meetingTab.set('questions');
  arrive({ refresh: true });
  assert.deepEqual([get(view), get(meetingTab)], ['recorder', 'questions']);
  assert.equal(get(transcript).length, 2);
  assert.equal(get(currentMeeting).title, 'Design review');
  assert.ok(!('refresh' in get(currentMeeting)), 'the mark of the event is not kept on the meeting');

  arrive({});
  assert.deepEqual([get(view), get(meetingTab)], ['transcript', 'transcript'], 'opening from History still goes there');
});

test('Background activity says what is being added', async () => {
  deferredPasses.set([pass()]);
  const cleanup = await shown('ActivityCenter');
  try {
    document.querySelector('.activity-pill').click();
    await tick();
    assert.match(document.querySelector('[data-activity="deferred-9"]').textContent,
      /The end is added in the background: “Design review”/);
  } finally {
    cleanup();
  }
});

test('History marks the meeting as finishing and says why', async () => {
  deferredPasses.set([pass()]);
  view.set('history');
  const cleanup = await shown('HistoryView');
  try {
    const badge = document.querySelector('.bdg.draft');
    assert.match(badge.textContent, /Finishing/);
    assert.doesNotMatch(badge.textContent, /after recording/);
    assert.match(badge.getAttribute('title'), /Recognition fell behind/);
  } finally {
    cleanup();
  }
});

test('every locale carries the strings, with the same placeholders', async () => {
  const { default: feature } = await import('../src/lib/i18n/locales/unfinished-text-feature.js');
  const places = (text) => (text.match(/\{\{\w+\}\}/g) || []).sort();
  assert.equal(Object.keys(feature).length, 15);
  for (const [code, table] of Object.entries(feature)) {
    assert.deepEqual(Object.keys(table).sort(), Object.keys(feature.en).sort(), code);
    for (const [key, text] of Object.entries(table)) {
      assert.deepEqual(places(text), places(feature.en[key]), `${code} ${key}`);
      if (code !== 'en') assert.notEqual(text, feature.en[key], `${code} ${key} is not translated`);
    }
  }
});

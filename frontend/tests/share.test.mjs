// The Share window (OUT-008), the call link (MEET-006) and the meetings folder
// card (OUT-009): what is offered, what reaches the bridge, what the user sees
// while files are prepared and after they are copied.
import { test, describe, before, beforeEach, afterEach } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { get } from 'svelte/store';
import { setupPywebviewMock } from './helpers.mjs';

const calls = [];
let replies = {};
const reply = (name, fallback) => async (...args) => {
  calls.push({ name, args });
  const value = replies[name] ?? fallback;
  return structuredClone(typeof value === 'function' ? value(...args) : value);
};

const INFO = {
  ok: true, stem: 'm1',
  formats: { mp3: { size: 11_160_000, ready: false }, flac: { size: 98_000_000, ready: false }, wav: { size: 178_000_000, ready: true } },
  items: [{ kind: 'summary', size: 2300 }, { kind: 'transcript', size: 13_400 }],
  link: 'https://meet.google.com/abc-defg-hij', folder: '',
};
const FOLDER = { ok: true, path: 'C:\\data\\Meetings', auto: true, waiting: 0, older: 0, error: null };

const api = setupPywebviewMock({
  get_share_info: reply('get_share_info', INFO),
  share_meeting: reply('share_meeting', { ok: true, job: 7 }),
  cancel_share: reply('cancel_share', { ok: true, cancelled: true }),
  set_meeting_link: reply('set_meeting_link', (stem, link) => ({ ok: true, link })),
  get_meetings_folder_state: reply('get_meetings_folder_state', FOLDER),
  set_meetings_folder_auto: reply('set_meetings_folder_auto', (auto) => ({ ...FOLDER, auto })),
  add_older_meetings_to_folder: reply('add_older_meetings_to_folder', { ...FOLDER, waiting: 23 }),
  choose_meetings_folder: reply('choose_meetings_folder', { ...FOLDER, path: 'D:\\Calls' }),
  open_meetings_folder: reply('open_meetings_folder', { ok: true }),
});

const { shareJob, sharePanelOpen, meetingsFolder, toasts, settings } = await import('../src/lib/store.js');
const share = await import('../src/lib/share.js');
const { messages, translatePlural } = await import('../src/lib/i18n/index.js');
const { SHARE_LANGUAGES, SHARE_TEXTS } = await import('../src/lib/i18n/locales/share-feature.js');
const { formatLength } = await import('../src/lib/format.js');
const { setupJsdom, loadComponents } = await import('./svelte-components.mjs');
const { mount, unmount, tick } = await import('./svelte-client.mjs');

setupJsdom();
window.pywebview = { api };
const saved = new Map();
globalThis.localStorage = {
  getItem: (key) => saved.get(key) ?? null, setItem: (key, value) => saved.set(key, String(value)), removeItem: (key) => saved.delete(key),
};
const clipboard = [];
Object.defineProperty(globalThis, 'navigator', { configurable: true, value: { clipboard: { writeText: async (text) => { clipboard.push(text); } } } });

const settle = async () => { await new Promise((resolve) => setTimeout(resolve, 5)); await tick(); };
const named = (name) => calls.filter((entry) => entry.name === name);
const button = (text) => [...document.querySelectorAll('button')].find((node) => node.textContent.trim() === text || node.getAttribute('aria-label') === text);

let components;
let mounted;
before(async () => {
  components = await loadComponents(['components/SharePanel.svelte', 'components/MeetingsFolderCard.svelte']);
});
beforeEach(() => {
  calls.length = 0;
  clipboard.length = 0;
  replies = {};
  saved.clear();
  shareJob.set(null);
  meetingsFolder.set(null);
  toasts.set([]);
});
afterEach(() => {
  if (mounted) unmount(mounted);
  mounted = null;
  document.body.innerHTML = '';
});

async function openPanel() {
  mounted = mount(components.SharePanel, { target: document.body, props: { stem: 'm1' } });
  await settle();
}

describe('the Share window', () => {
  test('offers what the meeting has, with sizes, and copies the picked files', async () => {
    await openPanel();
    const rows = [...document.querySelectorAll('.kind')];
    assert.deepEqual(rows.map((row) => row.querySelector('input').checked), [true, true, false]);
    assert.match(rows[0].textContent, /Recording.*both voices together.*≈ 10\.6 MB/s);
    assert.match(rows[2].textContent, /Transcript.*13 KB/s);

    button('Copy 2 files').click();
    await settle();
    assert.deepEqual(named('share_meeting')[0].args, ['m1', ['recording', 'summary'], 'mp3', 'copy']);
  });

  test('shows the preparation, the copied files and what to press next', async () => {
    await openPanel();
    button('Copy 2 files').click();
    await settle();
    share.applyShareJob({ id: 7, stem: 'm1', action: 'copy', state: 'running', percent: 42 });
    await tick();
    assert.match(document.querySelector('.preparing').textContent, /42%/);
    assert.equal(document.querySelector('.kind input').disabled, true);

    share.applyShareJob({
      id: 7, stem: 'm1', action: 'copy', state: 'done', percent: 100,
      files: [{ kind: 'recording', name: '2026-12-23 Release - recording.mp3', size: 11_160_000 }, { kind: 'summary', name: '2026-12-23 Release - summary.txt', size: 900 }],
    });
    await tick();
    const result = document.querySelector('.result').textContent.replace(/\s+/g, ' ');
    assert.match(result, /2 files copied/);
    assert.match(result, /recording\.mp3.*summary\.txt/);
    assert.match(result, /press Ctrl \+ V\. All of them are pasted at once\./);
    assert.deepEqual(get(toasts), [], 'the open window says it; no toast on top');

    button('Choose others').click();
    await settle();
    assert.ok(button('Copy 2 files'), 'the choice is back');
  });

  test('a failure is shown in place and can be tried again', async () => {
    await openPanel();
    button('Copy 2 files').click();
    await settle();
    share.applyShareJob({ id: 7, stem: 'm1', action: 'copy', state: 'error', error: { key: 'error.shareFailed', params: { message: 'disk full' } } });
    await tick();
    assert.match(document.querySelector('[role="alert"]').textContent, /disk full/);
    assert.equal(button('Copy 2 files').disabled, false);
  });

  test('remembers the choice and never opens empty', async () => {
    await openPanel();
    const [recording, summary] = document.querySelectorAll('.kind input');
    [...document.querySelectorAll('.seg-control button')].find((node) => node.textContent === 'WAV').click();
    recording.click();
    summary.click();
    await tick();
    assert.equal(button('Nothing selected').disabled, true);
    unmount(mounted);

    await openPanel();
    assert.deepEqual([...document.querySelectorAll('.kind input')].map((node) => node.checked), [true, false, false],
      'nothing remembered here is available, so the first kind is picked');
    assert.equal(document.querySelector('.seg-control [aria-pressed="true"]').textContent, 'WAV');
  });

  test('a meeting without audio offers only its texts', async () => {
    replies.get_share_info = { ...INFO, formats: {}, items: [{ kind: 'transcript', size: 100 }], link: '' };
    await openPanel();
    assert.equal(document.querySelector('.seg-control'), null);
    assert.ok(button('Copy the file'));
    button('Show in folder').click();
    await settle();
    assert.deepEqual(named('share_meeting')[0].args, ['m1', ['transcript'], 'mp3', 'show']);
  });

  test('a meeting that is not saved says so', async () => {
    replies.get_share_info = { ok: false, error: { key: 'error.shareNotSaved', params: {} } };
    await openPanel();
    assert.match(document.querySelector('[role="alert"]').textContent, /Save the meeting first/);
    assert.equal(document.querySelector('.link'), null);
  });
});

describe('the call link', () => {
  test('is copied on its own and takes the files off the clipboard message', async () => {
    await openPanel();
    assert.match(document.querySelector('.link').textContent, /Google Meet link.*meet\.google\.com\/abc-defg-hij/s);
    share.applyShareJob({ id: 7, stem: 'm1', action: 'copy', state: 'done', files: [{ kind: 'summary', name: 'a.txt', size: 1 }] });
    shareJob.update((job) => ({ ...job, origin: 'panel' }));
    await tick();
    assert.ok(document.querySelector('.result'));

    button('Copy').click();
    await settle();
    assert.deepEqual(clipboard, ['https://meet.google.com/abc-defg-hij']);
    assert.equal(document.querySelector('.result'), null, 'the files are no longer on the clipboard');
    assert.ok(button('Copied'));
  });

  test('can be added by hand to an older meeting', async () => {
    replies.get_share_info = { ...INFO, link: '' };
    await openPanel();
    assert.match(document.querySelector('.link').textContent, /Not saved for this meeting/);
    button('Add').click();
    await settle();
    const input = document.querySelector('.link-input');
    input.value = 'not a link';
    input.dispatchEvent(new Event('input', { bubbles: true }));
    replies.set_meeting_link = { ok: false, error: { key: 'error.linkInvalid', params: {} } };
    button('Save').click();
    await settle();
    assert.ok(document.querySelector('.link-input'), 'a refused link stays in the field');
    assert.equal(get(toasts).at(-1).kind, 'error');

    replies.set_meeting_link = { ok: true, link: 'https://zoom.us/j/1' };
    input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true }));
    await settle();
    assert.match(document.querySelector('.link').textContent, /Call link.*zoom\.us\/j\/1/s);
  });
});

describe('share jobs', () => {
  test('an older job cannot overwrite a newer one, and a reply never undoes a result', async () => {
    share.applyShareJob({ id: 9, stem: 'm1', action: 'copy', state: 'running', percent: 10 });
    share.applyShareJob({ id: 8, stem: 'm1', action: 'copy', state: 'cancelled' });
    assert.equal(get(shareJob).id, 9);

    // The worker finished before the reply to share_meeting arrived.
    replies.share_meeting = () => {
      share.applyShareJob({ id: 10, stem: 'm1', action: 'copy', state: 'done', files: [] });
      return { ok: true, job: 10 };
    };
    await share.shareFiles('m1', ['summary'], 'mp3', 'copy', 'chip');
    assert.deepEqual([get(shareJob).state, get(shareJob).origin], ['done', 'chip']);
  });

  test('without the window a toast tells the result', () => {
    share.applyShareJob({ id: 1, stem: 'm1', action: 'copy', state: 'done', files: [] });
    assert.match(String(get(toasts).at(-1).message), /Ctrl\+V/);
    share.applyShareJob({ id: 1, stem: 'm1', action: 'copy', state: 'done', files: [{ name: 'a' }, { name: 'b' }] });
    assert.match(String(get(toasts).at(-1).message), /2 files copied/);
    share.applyShareJob({ id: 2, stem: 'm1', action: 'copy', state: 'error', error: { key: 'error.shareNothing', params: {} } });
    assert.equal(get(toasts).at(-1).kind, 'error');
    const before = get(toasts).length;
    sharePanelOpen.set(true);
    share.applyShareJob({ id: 3, stem: 'm1', action: 'copy', state: 'done', files: [] });
    share.applyShareJob({ id: 4, stem: 'm1', action: 'show', state: 'done', files: [] });
    sharePanelOpen.set(false);
    assert.equal(get(toasts).length, before);
  });
});

describe('helpers', () => {
  test('the start comes from the recording name, a save moment only stands in', () => {
    const start = share.meetingStart('meeting_2026-12-23_10-30-05_2', '2026-12-23T11:57:00');
    assert.deepEqual([start.getHours(), start.getMinutes(), start.getSeconds()], [10, 30, 5]);
    assert.equal(share.meetingStart('interview', '2026-12-23T11:57:00').getHours(), 11);
    assert.equal(share.meetingStart('interview', 'soon'), null);
  });

  test('links are told apart and shortened', () => {
    assert.equal(share.isMeetLink('https://meet.google.com/abc-defg-hij'), true);
    assert.equal(share.isMeetLink('https://meet.google.com.evil.example/abc'), false);
    assert.equal(share.isMeetLink(''), false);
    assert.equal(share.shortLink('https://www.zoom.us/j/1/'), 'zoom.us/j/1');
  });

  test('lengths read as words', () => {
    const t = (key, params) => messages.en[key].replace(/\{\{(\w+)\}\}/g, (_, name) => params[name]);
    assert.deepEqual([20, 90, 1860, 3599, 4320].map((value) => formatLength(value, t)), ['0:20', '2 min', '31 min', '1 h 00 min', '1 h 12 min']);
  });

  test('broken stored choices fall back to the defaults', () => {
    saved.set('mt.shareChoice', '{"format":"ogg","recording":"no"}');
    assert.deepEqual(share.loadShareChoice(), { recording: true, summary: true, transcript: false, questions: false, format: 'mp3' });
    saved.set('mt.shareChoice', 'oops');
    assert.equal(share.loadShareChoice().format, 'mp3');
  });
});

describe('the meetings folder card', () => {
  async function openCard(state = FOLDER) {
    replies.get_meetings_folder_state = state;
    settings.update((value) => ({ ...value, meetings_folder_auto: true }));
    mounted = mount(components.MeetingsFolderCard, { target: document.body });
    await settle();
  }

  test('shows the place, opens it and changes it', async () => {
    await openCard();
    assert.equal(document.querySelector('.path').textContent, 'C:\\data\\Meetings');
    button('Open').click();
    await settle();
    assert.equal(named('open_meetings_folder').length, 1);
    button('Change').click();
    await settle();
    assert.equal(document.querySelector('.path').textContent, 'D:\\Calls');
    assert.match(String(get(toasts).at(-1).message), /stay where they were/);

    get(toasts).length = 0;
    replies.choose_meetings_folder = { ...FOLDER, cancelled: true };
    button('Change').click();
    await settle();
    assert.equal(get(toasts).length, 0, 'closing the dialog says nothing');
  });

  test('earlier meetings wait for a click, then the count goes down', async () => {
    await openCard({ ...FOLDER, older: 23 });
    assert.match(document.querySelector('.older').textContent, /23 earlier meetings have no folder yet/);
    button('Add them').click();
    await settle();
    assert.match(document.querySelector('[role="status"]').textContent, /23 left/);
    meetingsFolder.set({ ...FOLDER, waiting: 1 });
    await tick();
    assert.match(document.querySelector('[role="status"]').textContent, /1 left/);
  });

  test('switched off it promises nothing, and an error is shown', async () => {
    await openCard({ ...FOLDER, older: 3 });
    document.querySelector('input[role="switch"]').click();
    await settle();
    assert.deepEqual(named('set_meetings_folder_auto')[0].args, [false]);
    assert.equal(document.querySelector('.older'), null);
    meetingsFolder.set({ ...FOLDER, error: { key: 'error.meetingsFolder', params: { message: 'disk full' } } });
    await tick();
    assert.match(document.querySelector('[role="alert"]').textContent, /disk full/);
  });
});

describe('words in files', () => {
  test('every language names its folder, and git never picks it up', () => {
    const ignored = readFileSync(new URL('../../.gitignore', import.meta.url), 'utf8').split(/\r?\n/);
    for (const [index, language] of SHARE_LANGUAGES.entries()) {
      const folder = SHARE_TEXTS['share.file.folder'][index];
      assert.ok(ignored.includes(`/${folder}/`), `/${folder}/ (${language}) is missing in .gitignore`);
    }
  });

  test('counts read naturally in Russian', () => {
    assert.deepEqual([1, 2, 5].map((count) => translatePlural('ru', 'share.copyFiles', count, { count })),
      ['Скопировать файл', 'Скопировать 2 файла', 'Скопировать 5 файлов']);
  });
});

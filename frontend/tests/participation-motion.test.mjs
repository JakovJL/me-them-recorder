import { test, before, beforeEach, afterEach } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { compile } from 'svelte/compiler';
import { mount, unmount, tick } from './svelte-client.mjs';
import { setupJsdom, loadComponents } from './svelte-components.mjs';

const dom = setupJsdom();
const stores = await import('../src/lib/store.js');
const audio = await import('../src/lib/audio.js');
const { applyLocale } = await import('../src/lib/i18n.svelte.js');
const originalMedia = window.matchMedia;
const originalVisibility = Object.getOwnPropertyDescriptor(document, 'visibilityState');
const call = [
  { start: 0, end: 10, speaker: 'me', text: 'hello there friend' },
  { start: 10, end: 30, speaker: 'them', text: 'hi how are you' },
  { start: 40, end: 60, speaker: 'me', text: 'great thanks' },
];
let components, instance, media, mediaListeners;
const panel = () => document.querySelector('.participation');
before(async () => {
  components = await loadComponents(['components/ParticipationView.svelte', 'components/EmptyState.svelte']);
});
beforeEach(() => {
  applyLocale('en');
  stores.settings.update(s => ({ ...s, animations: true, me_name: 'Jakov' }));
  stores.themName.set('Guest');
  stores.currentMeeting.set({ stem: 'meeting-a', duration: 60 });
  stores.transcript.set(call);
  stores.meetingTab.set('transcript');
  stores.analysis.set(null);
  mediaListeners = new Set();
  media = { matches: false, addEventListener: (_event, callback) => mediaListeners.add(callback),
    removeEventListener: (_event, callback) => mediaListeners.delete(callback) };
  window.matchMedia = () => media;
  Object.defineProperty(document, 'visibilityState', { value: 'visible', configurable: true });
  instance = mount(components.ParticipationView, { target: document.body });
});
afterEach(async () => {
  if (instance) await unmount(instance);
  instance = null; document.body.innerHTML = '';
  audio.audioAvailable.set(false);
  audio.playbackPosition.set(null);
  stores.analysis.set(null);
  window.matchMedia = originalMedia;
  if (originalVisibility) Object.defineProperty(document, 'visibilityState', originalVisibility);
  else delete document.visibilityState;
});
async function open() { stores.meetingTab.set('participation'); await tick(); }
function storeValue(store) {
  let value;
  const unsubscribe = store.subscribe((v) => { value = v; });
  unsubscribe();
  return value;
}
async function expand() {
  const disclosure = document.querySelector('details');
  disclosure.open = true;
  disclosure.dispatchEvent(new dom.window.Event('toggle'));
  await tick();
}
function visibility(value) {
  Object.defineProperty(document, 'visibilityState', { value, configurable: true });
  document.dispatchEvent(new dom.window.Event('visibilitychange'));
}

test('hidden mounting does not consume the entrance; first opening reveals real data once', async () => {
  await tick();
  assert.equal(panel().classList.contains('revealing'), false);
  assert.equal(document.querySelectorAll('thead th[scope="col"]').length, 2, 'one column per speaker');
  assert.equal(document.querySelectorAll('tbody tr').length, 6, 'one row per metric');
  assert.match(document.querySelector('h2').textContent, /0:50.*1:00/);
  await open();
  assert.ok(panel().classList.contains('revealing'));
  assert.match(document.querySelector('tbody').textContent, /60%/);
  assert.match(document.querySelector('.share-value').textContent, /60%/);
  await new Promise(resolve => setTimeout(resolve, 2450)); await tick();
  assert.equal(panel().classList.contains('revealing'), false);
  stores.meetingTab.set('summary'); await tick(); await open();
  assert.equal(panel().classList.contains('revealing'), false);
});

test('tab changes settle immediately; names and locale preserve focused rows and do not replay', async () => {
  await open();
  stores.meetingTab.set('summary'); await tick();
  assert.equal(panel().classList.contains('revealing'), false);
  await open();
  const row = document.querySelector('thead th[scope="col"]');
  const readout = document.querySelector('.table-scroll'); readout.focus();
  const longName = 'A'.repeat(210);
  stores.settings.update(s => ({ ...s, me_name: longName })); applyLocale('de'); await tick();
  assert.equal(document.querySelector('thead th[scope="col"]'), row);
  assert.equal(document.activeElement, readout);
  assert.ok(row.textContent.includes(longName), 'full names are available, not title-only ellipses');
  assert.equal(panel().classList.contains('revealing'), false);
});

test('another meeting has its own entrance; returning to a visited meeting stays still', async () => {
  await open();
  stores.currentMeeting.set({ stem: 'meeting-b', duration: 60 }); await tick();
  assert.ok(panel().classList.contains('revealing'));
  stores.meetingTab.set('transcript'); await tick();
  stores.currentMeeting.set({ stem: 'meeting-a', duration: 60 }); await open();
  assert.equal(panel().classList.contains('revealing'), false);
});

test('Animations off consumes the entrance and enabling it later never causes a delayed reveal', async () => {
  stores.settings.update(s => ({ ...s, animations: false })); await open();
  assert.equal(panel().classList.contains('revealing'), false);
  assert.equal(document.querySelectorAll('.balance-part').length, 2);
  stores.settings.update(s => ({ ...s, animations: true })); await tick();
  assert.equal(panel().classList.contains('revealing'), false);
  stores.currentMeeting.set({ stem: 'meeting-c', duration: 60 }); await tick();
  assert.ok(panel().classList.contains('revealing'));
  stores.settings.update(s => ({ ...s, animations: false })); await tick();
  assert.equal(panel().classList.contains('revealing'), false);
});

test('reduced motion is honored at admission and changes finish an active entrance', async () => {
  media.matches = true; for (const listener of mediaListeners) listener(); await open();
  assert.equal(panel().classList.contains('revealing'), false);
  media.matches = false; for (const listener of mediaListeners) listener(); await tick();
  assert.equal(panel().classList.contains('revealing'), false);
  stores.currentMeeting.set({ stem: 'meeting-c', duration: 60 }); await tick();
  assert.ok(panel().classList.contains('revealing'));
  media.matches = true; for (const listener of mediaListeners) listener(); await tick();
  assert.equal(panel().classList.contains('revealing'), false);
});

test('hiding the document settles motion; opening while hidden waits for actual visibility', async () => {
  await open(); visibility('hidden'); await tick();
  assert.equal(panel().classList.contains('revealing'), false);
  visibility('visible'); await tick();
  assert.equal(panel().classList.contains('revealing'), false);
  stores.currentMeeting.set({ stem: 'meeting-d', duration: 60 });
  visibility('hidden'); await tick();
  assert.equal(panel().classList.contains('revealing'), false);
  visibility('visible'); await tick();
  assert.ok(panel().classList.contains('revealing'));
});

test('overlapping speech keeps an honest headline and an accessible comparison table', async () => {
  stores.currentMeeting.set({ stem: 'meeting-overlap', duration: 15 });
  stores.transcript.set([
    { start: 0, end: 10, speaker: 'me', text: 'a b' },
    { start: 5, end: 15, speaker: 'them', text: 'c d' },
  ]); await open();
  assert.match(document.querySelector('h2').textContent, /0:15.*0:15/);
  const parts = [...document.querySelectorAll('.balance-part')];
  assert.equal(parts.length, 2);
  assert.equal(parts[0].style.width, '50%');
  assert.equal(document.querySelectorAll('th[scope="col"]').length, 2);
  assert.equal(document.querySelectorAll('th[scope="row"]').length, 6);
  assert.equal(document.querySelectorAll('[aria-live]').length, 0);
  // The bars are decoration for the table and the legend beside them.
  assert.equal(document.querySelector('.balance').getAttribute('aria-hidden'), 'true');
  assert.equal(document.querySelectorAll('.interval-list li').length, 0);
  await expand();
  const intervals = [...document.querySelectorAll('.interval-list li')].map(li => li.textContent);
  assert.match(intervals[0], /0:00.*0:10.*Jakov/);
  assert.match(intervals[1], /0:05.*0:15.*Guest/);
});

test('chapter rows show who held the floor and jump like every other row', async () => {
  stores.currentMeeting.set({ stem: 'meeting-chapters', duration: 60 });
  stores.analysis.set({ chapters: [
    { timestamp: '00:00:00', title: 'Opening' },
    { timestamp: '00:00:30', title: 'Wrap-up' },
  ] });
  await open();
  assert.match(document.querySelector('.parts h3').textContent, /By chapter/);
  const rows = [...document.querySelectorAll('.part')];
  assert.equal(rows.length, 2);
  assert.match(rows[0].textContent, /Opening/);
  assert.match(rows[0].textContent, /Guest.*67%/, 'them 10–30 of the 30 s spoken in 0–30');
  assert.match(rows[1].textContent, /Wrap-up.*Jakov.*100%/);
  // The track is drawn against the part's length, so silence stays empty.
  const fills = [...rows[1].querySelectorAll('.part-fill')];
  assert.equal(fills.length, 1);
  // Style values are stored rounded ("66.6667%"), as browsers do.
  assert.ok(Math.abs(parseFloat(fills[0].style.width) - 100 * 20 / 30) < 1e-3);
  // Without saved audio a row opens the transcript; with audio it seeks.
  rows[1].click(); await tick();
  await new Promise(resolve => setTimeout(resolve, 5));
  assert.equal(storeValue(stores.transcriptFocus), '00:00:30');
  stores.meetingTab.set('participation'); await tick();
  audio.audioAvailable.set(true); await tick();
  document.querySelector('.part').click(); await tick();
  const seek = storeValue(audio.seekRequest);
  assert.equal(seek.seconds, 0);
  assert.ok(Number.isFinite(seek.at));
});

test('a long meeting without chapters is broken into equal parts; a short one is not', async () => {
  stores.currentMeeting.set({ stem: 'meeting-slices', duration: 600 });
  stores.transcript.set([
    { start: 0, end: 200, speaker: 'me', text: Array(200).fill('w').join(' ') },
    { start: 300, end: 500, speaker: 'them', text: Array(200).fill('w').join(' ') },
  ]); await open();
  assert.match(document.querySelector('.parts h3').textContent, /Over the meeting/);
  assert.equal(document.querySelectorAll('.part').length, 5, '600 s in two-minute parts');
  assert.match(document.querySelector('.part').textContent, /0:00 – 2:00/);
  stores.currentMeeting.set({ stem: 'meeting-a', duration: 60 });
  stores.transcript.set(call); await tick();
  assert.equal(document.querySelector('.parts'), null, 'one minute has nothing to break down');
});

test('moment cards state honest records and jump like the blocks', async () => {
  await open();
  const cards = [...document.querySelectorAll('.moment')];
  assert.equal(cards.length, 2, 'monologue + pause; a zero overlap shows no card');
  assert.match(cards[0].textContent, /Longest monologue/);
  assert.match(cards[0].textContent, /0:20/); // them 10–30
  assert.match(cards[0].textContent, /Guest/);
  assert.match(cards[1].textContent, /Longest pause/);
  assert.match(cards[1].textContent, /0:10/); // the 30–40 s gap
  audio.audioAvailable.set(true); await tick();
  cards[0].click(); await tick();
  assert.equal(storeValue(audio.seekRequest).seconds, 10);
});

test('the shared playback clock marks the chapter being heard', async () => {
  stores.analysis.set({ chapters: [
    { timestamp: '00:00:00', title: 'Opening' },
    { timestamp: '00:00:30', title: 'Wrap-up' },
  ] });
  await open();
  audio.audioAvailable.set(true); await tick();
  assert.equal(document.querySelectorAll('.part.current').length, 0, 'nothing is lit before playback');
  audio.playbackPosition.set(45); await tick();
  const current = [...document.querySelectorAll('.part.current')];
  assert.equal(current.length, 1);
  assert.match(current[0].textContent, /Wrap-up/);
  audio.playbackPosition.set(null); await tick();
  assert.equal(document.querySelectorAll('.part.current').length, 0);
});

test('interval rows carry the same jump affordance as the blocks', async () => {
  await open(); await expand();
  const first = document.querySelector('.interval-time');
  assert.equal(first.tagName, 'BUTTON');
  first.click(); await tick();
  await new Promise(resolve => setTimeout(resolve, 5));
  assert.equal(storeValue(stores.meetingTab), 'transcript');
  assert.equal(storeValue(stores.transcriptFocus), '00:00:00');
});

test('all unreliable fragments remain hatched and excluded, with one honest explanation', async () => {
  stores.currentMeeting.set({ stem: 'bad', duration: 400 });
  stores.transcript.set([{ start: 0, end: 400, speaker: 'me', text: 'four words here' }]); await open();
  assert.equal(document.querySelector('table'), null);
  assert.equal(document.querySelector('.balance-part'), null);
  assert.equal(document.querySelector('.moments'), null, 'no records without reliable speech');
  assert.equal(document.querySelector('.parts'), null, 'no breakdown without reliable speech');
  assert.match(document.querySelector('.unreliable-note').textContent, /1/);
  assert.equal((panel().textContent.match(/No reliable speech to compare/g) || []).length, 1);
  await expand();
  assert.match(document.querySelector('.interval-list').textContent, /0:00.*6:40.*Jakov.*Unreliable/);
});

test('a speakerless transcript uses the shared empty state, with no pretend score', async () => {
  stores.transcript.set([{ start: 0, end: 5, speaker: 'unknown', text: 'a b' }]); await open();
  assert.ok(document.querySelector('.empty-state'));
  assert.equal(document.querySelector('.balance'), null);
  assert.equal(document.querySelector('.parts'), null);
  assert.equal(document.querySelector('.moments'), null);
  assert.equal(document.querySelector('table'), null);
  assert.equal(panel().classList.contains('revealing'), false);
});

test('all 15 locales have translated labels and native-formatted percentages', async () => {
  await open();
  for (const locale of ['en', 'ru', 'uk', 'de', 'es', 'fr', 'it', 'pt', 'pl', 'tr', 'ja', 'ko', 'zh', 'id', 'vi']) {
    applyLocale(locale); await tick();
    assert.doesNotMatch(panel().textContent, /participation\.[a-z]/);
    assert.equal(document.querySelector('.share-value').textContent,
      new Intl.NumberFormat(locale, { style: 'percent', maximumFractionDigits: 1 }).format(.6));
  }
});

test('keyboard scrolling and the text disclosure keep focus without invoking recording Space', async () => {
  await open();
  let bubbled = 0;
  const listener = event => { if (event.key === ' ') bubbled++; };
  window.addEventListener('keydown', listener);
  try {
    const readout = document.querySelector('.table-scroll'); readout.focus();
    const space = new dom.window.KeyboardEvent('keydown', { key: ' ', bubbles: true, cancelable: true });
    readout.dispatchEvent(space);
    assert.equal(space.defaultPrevented, false, 'native scrolling remains available');
    assert.equal(bubbled, 0);
    assert.equal(document.activeElement, readout);
    await expand();
    const text = document.querySelector('.interval-scroll'); text.focus();
    text.dispatchEvent(new dom.window.KeyboardEvent('keydown', { key: ' ', bubbles: true }));
    assert.equal(bubbled, 0);
    assert.equal(document.activeElement, text);
  } finally { window.removeEventListener('keydown', listener); }
});

test('unmount clears the pending entrance and visibility/motion subscriptions', async () => {
  const set = globalThis.setTimeout, clear = globalThis.clearTimeout;
  let timer, cleared = false;
  globalThis.setTimeout = (callback, ms, ...args) => {
    if (ms === 2400) { timer = {}; return timer; }
    return set(callback, ms, ...args);
  };
  globalThis.clearTimeout = id => { if (id === timer && timer) cleared = true; else clear(id); };
  try {
    await open(); assert.ok(timer); assert.equal(mediaListeners.size, 1);
    await unmount(instance); instance = null;
    assert.ok(cleared);
    assert.equal(mediaListeners.size, 0);
    visibility('hidden'); // no destroyed-component callback remains
  } finally { globalThis.setTimeout = set; globalThis.clearTimeout = clear; }
});

test('compiled motion guards and responsive rules survive Svelte scoping without accessibility warnings', () => {
  const source = readFileSync(new URL('../src/components/ParticipationView.svelte', import.meta.url), 'utf8');
  const result = compile(source, { generate: 'client', filename: 'ParticipationView.svelte' });
  assert.deepEqual(result.warnings, []);
  assert.match(result.css.code, /@container \(max-width: 660px\)/);
  assert.match(result.css.code, /@media \(prefers-reduced-motion: reduce\)/);
  assert.match(result.css.code, /\.motion-off[^]*animation: none !important/);
  assert.match(result.css.code, /@keyframes [\w-]*track-open/);
  assert.match(result.css.code, /@keyframes [\w-]*balance-open/);
  assert.doesNotMatch(result.css.code, /animation:[^;]*infinite/);
  assert.doesNotMatch(source, /requestAnimationFrame|call\(/);
});

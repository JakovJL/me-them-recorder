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
  assert.equal(document.querySelectorAll('tbody tr').length, 2);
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
  const row = document.querySelector('tbody tr');
  const readout = document.querySelector('.table-scroll'); readout.focus();
  const longName = 'A'.repeat(210);
  stores.settings.update(s => ({ ...s, me_name: longName })); applyLocale('de'); await tick();
  assert.equal(document.querySelector('tbody tr'), row);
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
  assert.equal(document.querySelectorAll('.speech-block').length, 3);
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

test('overlapping speech uses independent lanes on one real time axis and an accessible table', async () => {
  stores.currentMeeting.set({ stem: 'meeting-overlap', duration: 15 });
  stores.transcript.set([
    { start: 0, end: 10, speaker: 'me', text: 'a b' },
    { start: 5, end: 15, speaker: 'them', text: 'c d' },
  ]); await open();
  assert.match(document.querySelector('h2').textContent, /0:15.*0:15/);
  const me = document.querySelector('[data-speaker="me"] .speech-block');
  const them = document.querySelector('[data-speaker="them"] .speech-block');
  assert.equal(me.style.left, '0%');
  assert.ok(Math.abs(parseFloat(me.style.width) - 100 * 10 / 15) < 1e-8);
  assert.ok(Math.abs(parseFloat(them.style.left) - 100 * 5 / 15) < 1e-8);
  assert.equal(document.querySelectorAll('th[scope="col"]').length, 7);
  assert.equal(document.querySelectorAll('th[scope="row"]').length, 2);
  assert.equal(document.querySelectorAll('[aria-live]').length, 0);
  // The score is interactive, so the sheet itself must stay in the a11y tree;
  // only the decorative rulers are hidden, and every block names itself.
  assert.equal(document.querySelector('.score-sheet').getAttribute('aria-hidden'), null);
  assert.equal(document.querySelector('.grid-lines').getAttribute('aria-hidden'), 'true');
  assert.equal(document.querySelector('.time-axis').getAttribute('aria-hidden'), 'true');
  assert.match(document.querySelector('[data-speaker="me"] .speech-block').getAttribute('aria-label'), /Jakov.*0:00/);
  assert.equal(document.querySelectorAll('.interval-list li').length, 0);
  await expand();
  const intervals = [...document.querySelectorAll('.interval-list li')].map(li => li.textContent);
  assert.match(intervals[0], /0:00.*0:10.*Jakov/);
  assert.match(intervals[1], /0:05.*0:15.*Guest/);
});

test('timeline blocks seek the shared player with audio and reveal the transcript line without it', async () => {
  await open();
  const block = document.querySelector('[data-speaker="them"] .speech-block');
  // Without saved audio the click opens the transcript on the matching line.
  block.click(); await tick();
  await new Promise(resolve => setTimeout(resolve, 5)); // goToTranscript defers the focus by a macrotask
  assert.equal(storeValue(stores.meetingTab), 'transcript');
  assert.equal(storeValue(stores.transcriptFocus), '00:00:10');
  stores.meetingTab.set('participation'); await tick();
  // With audio the same click asks the shared player to seek and keep playing.
  audio.audioAvailable.set(true); await tick();
  document.querySelector('[data-speaker="me"] .speech-block').click(); await tick();
  const seek = storeValue(audio.seekRequest);
  assert.equal(seek.seconds, 0);
  assert.ok(Number.isFinite(seek.at));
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

test('the shared playback clock lights the current block and draws one playhead', async () => {
  await open();
  audio.audioAvailable.set(true); await tick();
  audio.playbackPosition.set(15); await tick();
  assert.equal(document.querySelectorAll('.speech-block.lit').length, 1);
  assert.ok(document.querySelector('[data-speaker="them"] .speech-block').classList.contains('lit'));
  const playhead = document.querySelector('.playhead');
  assert.ok(playhead, 'the accent playhead mirrors the clock');
  assert.ok(Math.abs(parseFloat(playhead.style.left) - 25) < 1e-6); // 15 of 60 s
  audio.playbackPosition.set(null); await tick();
  assert.equal(document.querySelector('.playhead'), null);
  assert.equal(document.querySelectorAll('.speech-block.lit').length, 0);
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
  assert.equal(document.querySelector('.balance-fill'), null);
  assert.equal(document.querySelector('.moments'), null, 'no records without reliable speech');
  assert.equal(document.querySelectorAll('.unreliable').length, 1);
  assert.equal(document.querySelector('.silence'), null, 'unreliable audio is not silence');
  assert.equal((panel().textContent.match(/No reliable speech to compare/g) || []).length, 1);
  await expand();
  assert.match(document.querySelector('.interval-list').textContent, /0:00.*6:40.*Jakov.*Unreliable/);
});

test('a speakerless transcript uses the shared empty state, with no pretend score', async () => {
  stores.transcript.set([{ start: 0, end: 5, speaker: 'unknown', text: 'a b' }]); await open();
  assert.ok(document.querySelector('.empty-state'));
  assert.equal(document.querySelector('.score'), null);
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
  assert.doesNotMatch(result.css.code, /animation:[^;]*infinite/);
  assert.doesNotMatch(source, /requestAnimationFrame|call\(/);
});

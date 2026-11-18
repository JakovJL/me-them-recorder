import { test, before, beforeEach, afterEach } from 'node:test';
import assert from 'node:assert/strict';
import { get } from 'svelte/store';
import { mount, unmount, tick } from './svelte-client.mjs';
import { setupJsdom, loadComponents } from './svelte-components.mjs';

const dom = setupJsdom();
const stores = await import('../src/lib/store.js');
const { applyEvent } = await import('../src/lib/bridge.js');
const { applyLocale } = await import('../src/lib/i18n.svelte.js');
const event = (kind, payload) => applyEvent({ kind, payload });
let requests = [];
let cancelled = 0;
let instance;
let components;
let scrolls = [];
const previous = { question: 'Earlier question', answer: { answer: 'Earlier answer', parts: 1 } };
const observerBefore = dom.window.IntersectionObserver;
const visibilityBefore = Object.getOwnPropertyDescriptor(document, 'visibilityState');
const scrollBefore = dom.window.Element.prototype.scrollIntoView;
dom.window.pywebview = { api: {
  ask_transcript: async question => {
    requests.push(question);
    event('question_progress', [0, 0]);
    event('question_state', 'running');
    return { ok: true, recent_questions: [question] };
  },
  cancel_question: async () => {
    cancelled++;
    event('question_state', 'idle');
    return { ok: true };
  },
} };

before(async () => {
  components = await loadComponents(['QuestionsView', 'ProviderKeyPrompt', 'QuestionProgress', 'ProgressBar', 'EmptyState', 'Expandable'].map(name => `components/${name}.svelte`));
});
beforeEach(() => {
  applyLocale('en');
  stores.currentMeeting.set({ stem: 'meeting-a' });
  stores.questionHistory.set([previous]);
  stores.questionState.set('idle'); stores.questionError.set('');
  stores.questionProgress.set([0, 0]); stores.questionCompletion.set(null);
  stores.transcriptDraft.set(false);
  requests = []; cancelled = 0; scrolls = [];
  dom.window.Element.prototype.scrollIntoView = function(options) { scrolls.push({ node: this, options }); };
  instance = mount(components.QuestionsView, { target: document.body });
});
afterEach(async () => {
  if (instance) await unmount(instance);
  instance = null;
  document.body.innerHTML = '';
  dom.window.IntersectionObserver = observerBefore;
  dom.window.Element.prototype.scrollIntoView = scrollBefore;
  if (visibilityBefore) Object.defineProperty(document, 'visibilityState', visibilityBefore);
  else delete document.visibilityState;
});
async function start(question = 'What was agreed?') {
  const input = document.querySelector('textarea');
  input.value = question;
  input.dispatchEvent(new dom.window.Event('input', { bubbles: true }));
  await tick();
  input.dispatchEvent(new dom.window.KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true }));
  await tick();
  assert.equal(requests.at(-1), question, 'the real composer calls ask_transcript');
}
async function finish(answer = {}) {
  const entry = { question: requests.at(-1), answer: { answer: 'New grounded answer', parts: 1, model: 'test', ...answer } };
  event('question_done', entry); event('question_state', 'ready');
  await tick();
  return entry;
}

test('the real submit opens a stable accessible scene; progress keeps Cancel focus and cancellation preserves history', async () => {
  await start();
  const scene = document.querySelector('.search-table');
  const cancel = document.querySelector('.cancel-question'); cancel.focus();
  assert.ok(scene.closest('[aria-hidden="true"]'));
  assert.equal(cancel.closest('[aria-hidden="true"]'), null);
  assert.equal(document.querySelector('.question-progress-scene [aria-live]'), null);
  assert.equal(scrolls.length, 1, 'the submitted card is revealed in a long conversation');
  assert.equal(scrolls[0].node, document.querySelector('.loading-answer'));
  for (let i = 0; i < 40; i++) {
    event('question_progress', [i % 4, 4]); await tick();
    assert.equal(document.querySelector('.search-table'), scene);
    assert.equal(document.querySelector('.cancel-question'), cancel);
    assert.equal(document.activeElement, cancel);
  }
  assert.equal(scrolls.length, 1, 'progress does not steal the reading position');
  cancel.click(); await tick();
  assert.equal(cancelled, 1);
  assert.deepEqual(get(stores.questionHistory), [previous]);
  assert.equal(document.querySelector('.search-table'), null);
  assert.equal(document.querySelector('.fresh'), null);
});

test('only real multi-part progress has a percentage; unknown and single requests remain indeterminate', async () => {
  await start();
  const bar = document.querySelector('.question-progress-scene [role="progressbar"]');
  assert.equal(bar.hasAttribute('aria-valuenow'), false);
  event('question_progress', [0, 1]); await tick();
  assert.equal(bar.hasAttribute('aria-valuenow'), false);
  event('question_progress', [2, 4]); await tick();
  assert.equal(bar.getAttribute('aria-valuenow'), '50');
  assert.match(document.querySelector('.parts').textContent, /2.*4/);
  event('question_progress', [9, 4]); await tick();
  assert.equal(bar.getAttribute('aria-valuenow'), '100');
  assert.match(document.querySelector('.parts').textContent, /4.*4/);
});

test('a real completion reveals only its new answer with immediately available evidence', async () => {
  await start();
  const entry = await finish({ evidence: [{ start: 15, speaker: 'me', excerpt: 'The actual transcript fact' }] });
  const fresh = document.querySelector('.answer-card.fresh');
  assert.ok(fresh);
  assert.match(fresh.textContent, /New grounded answer/);
  assert.match(fresh.querySelector('.source').textContent, /The actual transcript fact/);
  assert.equal(document.querySelectorAll('.answer-card.fresh').length, 1);
  assert.equal(document.querySelector('.search-table'), null);
  assert.equal(get(stores.questionCompletion).entry, entry);
  const source = fresh.querySelector('.source'); source.focus(); await tick();
  assert.equal(document.querySelector('.fresh'), null, 'focused evidence is fully visible and stationary');
  assert.equal(document.activeElement, source, 'settling the reveal keeps source focus');
});

test('restoring history never manufactures a completion, including during a running request or another meeting', async () => {
  await tick();
  assert.equal(document.querySelector('.fresh'), null);
  await start();
  event('question_restore', [{ ...previous, answer: { ...previous.answer } }]);
  event('question_state', 'ready'); await tick();
  assert.equal(document.querySelector('.fresh'), null);
  assert.equal(get(stores.questionCompletion), null);
  await start(); await finish();
  assert.ok(document.querySelector('.fresh'));
  stores.currentMeeting.set({ stem: 'meeting-b' }); await tick();
  assert.equal(document.querySelector('.fresh'), null);
});

test('completion expires while its pane is hidden, and tab return cannot replay it', async () => {
  await start();
  document.querySelector('.questions-view').style.display = 'none';
  await finish();
  assert.ok(document.querySelector('.fresh'));
  await new Promise(resolve => setTimeout(resolve, 2050)); await tick();
  document.querySelector('.questions-view').style.display = '';
  assert.equal(document.querySelector('.fresh'), null);
  assert.match(document.querySelector('.conversation').textContent, /New grounded answer/);
});

for (const state of ['idle', 'error']) {
  test(`${state} retires the search without changing earlier answers or celebrating success`, async () => {
    await start();
    if (state === 'error') event('question_error', 'Provider failed');
    event('question_state', state); await tick();
    assert.deepEqual(get(stores.questionHistory), [previous]);
    assert.equal(document.querySelector('.fresh'), null);
    assert.equal(document.querySelector('.search-table'), null);
    if (state === 'error') assert.match(document.querySelector('.question-error').textContent, /Provider failed/);
  });
}

test('a full 50-answer history still reveals the newest answer; not-found has no success effect', async () => {
  stores.questionHistory.set(Array.from({ length: 50 }, (_, i) => ({ question: `Earlier ${i}`, answer: { answer: `Saved ${i}`, parts: 1 } })));
  await tick(); await start();
  await finish();
  assert.equal(get(stores.questionHistory).length, 50);
  assert.equal(document.querySelectorAll('.answer-card.fresh').length, 1);
  assert.match(document.querySelector('.answer-card.fresh').textContent, /New grounded answer/);
  await start('Is the absent fact mentioned?');
  await finish({ answer: 'The transcript does not contain this fact', not_found: true });
  assert.equal(document.querySelector('.fresh'), null);
  assert.match(document.querySelector('.answer-card.not-found').textContent, /does not contain this fact/);
});

test('hidden/offscreen scenes pause, resume and disconnect safely after unmount', async () => {
  let intersection;
  let disconnected = false;
  dom.window.IntersectionObserver = class {
    constructor(callback) { intersection = callback; }
    observe() {}
    disconnect() { disconnected = true; }
  };
  Object.defineProperty(document, 'visibilityState', { configurable: true, value: 'visible' });
  await start();
  const root = document.querySelector('.question-progress-scene');
  intersection([{ isIntersecting: false }]); await tick();
  assert.equal(root.classList.contains('paused'), true);
  intersection([{ isIntersecting: true }]); await tick();
  assert.equal(root.classList.contains('paused'), false);
  Object.defineProperty(document, 'visibilityState', { configurable: true, value: 'hidden' });
  document.dispatchEvent(new dom.window.Event('visibilitychange')); await tick();
  assert.equal(root.classList.contains('paused'), true);
  await unmount(instance); instance = null;
  assert.equal(disconnected, true);
  intersection([{ isIntersecting: true }]);
  document.dispatchEvent(new dom.window.Event('visibilitychange')); await tick();
  assert.equal(document.querySelector('.question-progress-scene'), null);
});

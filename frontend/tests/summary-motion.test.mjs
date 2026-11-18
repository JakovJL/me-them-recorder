import { test, before, beforeEach, afterEach } from 'node:test';
import assert from 'node:assert/strict';
import { mount, unmount, tick } from './svelte-client.mjs';
import { setupJsdom, loadComponents } from './svelte-components.mjs';
import { summaryConnectionPath, connectSummaryFragments } from '../src/lib/summary-connections.js';

const dom = setupJsdom();
let cancelled = 0;
dom.window.pywebview = { api: { cancel_analysis: async () => { cancelled++; return { ok: true }; } } };
const stores = await import('../src/lib/store.js');
const { applyEvent } = await import('../src/lib/bridge.js');
const { applyLocale } = await import('../src/lib/i18n.svelte.js');
let components;
let instance;
const previous = { summary: 'Previously saved summary', model: 'test' };
const event = (kind, payload) => applyEvent({ kind, payload });

before(async () => {
  components = await loadComponents(['SummaryView', 'ProviderKeyPrompt', 'SummaryProgress', 'ProgressBar', 'EmptyState', 'Expandable'].map((name) => `components/${name}.svelte`));
});
beforeEach(() => {
  applyLocale('en');
  stores.currentMeeting.set({ stem: 'meeting-a' });
  stores.analysis.set(previous); stores.analysisState.set('ready');
  stores.analysisSaved.set(true); stores.analysisError.set(''); stores.analysisPhase.set(null);
  stores.analysisProgress.set([0, 0]); stores.transcriptDraft.set(false);
  cancelled = 0;
  instance = mount(components.SummaryView, { target: document.body });
});
afterEach(async () => { await unmount(instance); document.body.innerHTML = ''; });
async function start() {
  event('analysis_state', 'running');
  event('analysis_phase', { phase: 'send', part: 1, parts: 1 });
  await tick();
}

test('streaming updates preserve the scene, phase heading and focused Cancel; the real cancel action still runs', async () => {
  await start();
  event('analysis_phase', { type: 'reasoning', text: 'First thought' }); await tick();
  const scene = document.querySelector('.assembly');
  const heading = document.querySelector('.phase-copy h2');
  const button = document.querySelector('.cancel'); button.focus();
  for (let i = 0; i < 100; i++) {
    event('analysis_phase', { type: 'reasoning', text: `Real reasoning ${i}` }); await tick();
  }
  assert.equal(document.querySelector('.assembly'), scene);
  assert.equal(document.querySelector('.phase-copy h2'), heading, 'no heading intro replay per token');
  assert.equal(document.activeElement, button);
  assert.equal(scene.closest('[aria-hidden="true"]') !== null, true);
  assert.equal(document.querySelector('.reasoning-tail').textContent, 'Real reasoning 99');
  assert.equal(document.querySelector('.reasoning-tail').closest('[aria-live], [role="status"], [role="alert"]'), null);
  event('analysis_phase', { type: 'content', written: 300 }); await tick();
  assert.equal(document.querySelector('.assembly'), scene, 'a new phase changes the pose, not the scene');
  assert.equal(document.activeElement, button);
  assert.equal(document.querySelector('.summary-machine').dataset.phase, 'write');
  button.click(); await tick();
  assert.equal(cancelled, 1);
});

test('completion motion belongs to a new successful result and does not replay on saved snapshots', async () => {
  await tick();
  assert.equal(document.querySelector('.summary-content').classList.contains('fresh'), false);
  await start();
  const ready = { summary: 'New result', model: 'test' };
  event('analysis_done', ready); event('analysis_state', 'ready'); await tick();
  const result = document.querySelector('.summary-content');
  assert.equal(result.classList.contains('fresh'), true);
  assert.match(result.textContent, /New result/);
  event('analysis_saved', true); await tick();
  assert.equal(document.querySelector('.summary-content'), result);
  assert.equal(document.querySelector('.summary-machine'), null);
  event('analysis_done', { ...ready }); await tick();
  assert.equal(result.classList.contains('fresh'), false, 'a history snapshot is not another completion');
});

test('a completion is consumed even in a hidden pane, so returning to it cannot replay success', async () => {
  await start();
  document.querySelector('.summary-view').style.display = 'none';
  event('analysis_done', { summary: 'Completed while reading the transcript', model: 'test' });
  event('analysis_state', 'ready'); await tick();
  const result = document.querySelector('.summary-content');
  assert.equal(result.classList.contains('fresh'), true);
  await new Promise(resolve => setTimeout(resolve, 2050)); await tick();
  document.querySelector('.summary-view').style.display = '';
  assert.equal(result.classList.contains('fresh'), false);
  assert.match(result.textContent, /Completed while reading the transcript/);
});

for (const state of ['idle', 'error']) {
  test(`${state} after a refresh preserves the previous result without a success animation`, async () => {
    await start();
    if (state === 'error') event('analysis_error', 'Provider failed');
    event('analysis_state', state); await tick();
    const result = document.querySelector('.summary-content');
    assert.match(result.textContent, /Previously saved summary/);
    assert.equal(result.classList.contains('fresh'), false);
    assert.equal(document.querySelector('.summary-machine'), null);
  });
}

test('opening another meeting while a job runs does not celebrate its old saved summary', async () => {
  await start();
  stores.currentMeeting.set({ stem: 'meeting-b' });
  event('analysis_done', { summary: 'Another saved meeting', model: 'test' });
  event('analysis_state', 'ready'); await tick();
  assert.equal(document.querySelector('.summary-content').classList.contains('fresh'), false);
});

test('unknown progress stays indeterminate and a provider can go directly to writing without a fake reasoning phase', async () => {
  event('analysis_state', 'running'); await tick();
  assert.equal(document.querySelector('.summary-machine').dataset.phase, 'waiting');
  assert.equal(document.querySelector('[role="progressbar"]').hasAttribute('aria-valuenow'), false);
  event('analysis_phase', { type: 'content', written: 120, part: 2, parts: 4 });
  event('analysis_progress', [2, 4]); await tick();
  assert.equal(document.querySelector('.summary-machine').dataset.phase, 'write');
  assert.equal(document.querySelector('.reasoning-note'), null);
  assert.equal(document.querySelector('[role="progressbar"]').getAttribute('aria-valuenow'), '50');
});

test('connections stay on both paper edges when cards and the sheet rotate or scale independently', () => {
  const identity = { a: 1, b: 0, c: 0, d: 1, e: 0, f: 0 };
  assert.equal(summaryConnectionPath(identity, identity, { width: 60, left: true, y: 58 }),
    'M60.00 16.00 C108.00 16.00, 160.00 58.00, 204.00 58.00');
  const rotated = { a: 0, b: 1, c: -1, d: 0, e: 100, f: 40 };
  const scaled = { a: 2, b: 0, c: 0, d: 2, e: -260, f: -96 };
  assert.equal(summaryConnectionPath(rotated, scaled, { width: 60, left: true, y: 58 }),
    'M84.00 100.00 C84.00 148.00, 60.00 20.00, 148.00 20.00');
  assert.equal(summaryConnectionPath(rotated, scaled, { width: 60, left: false, y: 94 }),
    'M84.00 40.00 C84.00 -8.00, 460.00 92.00, 372.00 92.00');
});

test('connection tracking follows motion, stops while hidden or reduced, updates static poses and cleans up', () => {
  const frames = new Map();
  const listeners = new Map();
  let nextFrame = 0;
  let observer;
  let intersect;
  let disconnected = false;
  let intersectionDisconnected = false;
  let motionOff = false;
  const media = { matches: false, addEventListener: (_, fn) => listeners.set('reduce', fn), removeEventListener: () => listeners.delete('reduce') };
  const win = {
    matchMedia: () => media,
    requestAnimationFrame: fn => { frames.set(++nextFrame, fn); return nextFrame; },
    cancelAnimationFrame: id => frames.delete(id),
    MutationObserver: class { constructor(fn) { observer = fn; } observe() {} disconnect() { disconnected = true; } },
    IntersectionObserver: class { constructor(fn) { intersect = fn; } observe() {} disconnect() { intersectionDisconnected = true; } },
  };
  const doc = {
    defaultView: win, visibilityState: 'visible', documentElement: { classList: { contains: () => motionOff } },
    addEventListener: (name, fn) => listeners.set(name, fn), removeEventListener: name => listeners.delete(name),
  };
  let cardMatrix = { a: 1, b: 0, c: 0, d: 1, e: 20, f: 10 };
  const identity = { a: 1, b: 0, c: 0, d: 1, e: 0, f: 0, inverse() { return this; }, multiply(matrix) { return matrix; } };
  const path = () => ({ value: '', getAttribute() { return this.value; }, setAttribute(_, value) { this.value = value; } });
  const line = path(); const signal = path();
  const svg = {
    ownerDocument: doc, getCTM: () => identity, closest: () => ({}),
    querySelector: () => ({ getCTM: () => identity }),
    querySelectorAll: selector => ({ '.fragment-paper': [{ getCTM: () => cardMatrix }], '.thread': [line], '.thread-signal': [signal] })[selector],
  };
  const action = connectSummaryFragments(svg, [{ x: -100, width: 60 }]);
  assert.match(line.value, /^M80.00 26.00/);
  cardMatrix = { ...cardMatrix, e: 25, f: 12 };
  const [id, frame] = frames.entries().next().value; frames.delete(id); frame(40);
  assert.match(line.value, /^M85.00 28.00/);
  assert.equal(signal.value, line.value, 'the luminous signal uses the same attached curve');
  doc.visibilityState = 'hidden'; listeners.get('visibilitychange')();
  assert.equal(frames.size, 0);
  doc.visibilityState = 'visible'; listeners.get('visibilitychange')();
  assert.equal(frames.size, 1);
  intersect([{ isIntersecting: false }]);
  assert.equal(frames.size, 0, 'a hidden tab or offscreen scene stops the frame loop');
  media.matches = true; listeners.get('reduce')();
  assert.equal(frames.size, 0);
  cardMatrix = { ...cardMatrix, e: 40 }; intersect([{ isIntersecting: true }]);
  assert.match(line.value, /^M100.00 28.00/, 'returning to a static scene refreshes both endpoints');
  cardMatrix = { ...cardMatrix, e: 45 }; observer();
  assert.match(line.value, /^M105.00 28.00/, 'a static phase change still attaches its connections');
  media.matches = false; listeners.get('reduce')();
  motionOff = true; observer();
  assert.equal(frames.size, 0);
  action.destroy();
  assert.equal(disconnected, true);
  assert.equal(intersectionDisconnected, true);
  assert.equal(listeners.size, 0);
  motionOff = false;
  intersect([{ isIntersecting: true }]); observer();
  assert.equal(frames.size, 0);
});

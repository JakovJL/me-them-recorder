import { test, before, beforeEach, afterEach } from 'node:test';
import assert from 'node:assert/strict';
import { get } from 'svelte/store';
import { mount, unmount, tick } from './svelte-client.mjs';
import { setupJsdom, loadComponents } from './svelte-components.mjs';

const dom = setupJsdom();
dom.window.pywebview = { api: {
  get_glossary_draft_prompt: async () => ({ ok: true, prompt: 'Test prompt' }),
  import_glossary_draft: async () => ({ ok: false, error: { key: 'error.draftImportFailed' }, detail: 'Invalid JSON' }),
} };
const stores = await import('../src/lib/store.js');
const { applyEvent, showToast } = await import('../src/lib/bridge.js');
const { announcements, announce, pausableTimeout } = await import('../src/lib/feedback.js');
const { applyLocale } = await import('../src/lib/i18n.svelte.js');
const { messages: translations } = await import('../src/lib/i18n/index.js');
let components;
const mounted = [];
before(async () => {
  components = await loadComponents([
    'Toasts', 'Dialog', 'ProgressBar', 'SummaryView', 'SummaryProgress', 'EmptyState', 'Expandable',
    'QuestionsView', 'ProviderKeyPrompt', 'QuestionProgress', 'LivePanel', 'UpdateDialog', 'LocalSetupDialog', 'GlossaryExternalDraftDialog',
  ].map((name) => `components/${name}.svelte`));
});
beforeEach(() => {
  applyLocale('en');
  announcements.set([]);
  stores.status.set('');
  stores.toasts.set([]);
  stores.clearMessages();
  stores.messagesOpen.set(false);
  stores.analysis.set(null); stores.analysisSaved.set(false);
  stores.analysisState.set('idle'); stores.analysisPhase.set(null); stores.analysisError.set('');
  stores.analysisProgress.set([0, 0]);
  stores.questionState.set('idle'); stores.questionError.set(''); stores.questionHistory.set([]);
  stores.liveQuestionState.set('idle'); stores.liveQuestionError.set(''); stores.liveQuestionHistory.set([]);
  stores.updateDialogOpen.set(false); stores.updateStatus.set({ state: 'idle' });
  stores.localSetup.set({ job: { state: 'idle' }, components: [] });
  stores.localSetupDialog.set({ open: false, context: 'repeat' });
  stores.transcriptDraft.set(false); stores.recState.set('idle');
});
afterEach(async () => {
  for (const instance of mounted.splice(0).reverse()) await unmount(instance);
  document.body.innerHTML = '';
});
function render(name, props = {}) {
  const instance = mount(components[name], { target: document.body, props });
  mounted.push(instance);
  return instance;
}
const event = (kind, payload) => applyEvent({ kind, payload });
const queued = () => get(announcements).map((item) => item.message.key || item.message);

test('two toasts keep distinct IDs, dismiss only one, and leave warning/error history and target intact', async () => {
  render('Toasts'); await tick();
  const status = document.querySelector('[role="status"]');
  const alert = document.querySelector('[role="alert"]');
  assert.equal(status.textContent, ''); assert.equal(alert.textContent, '');
  const opener = document.createElement('button'); opener.textContent = 'Work'; document.body.append(opener); opener.focus();
  showToast('https://example.test/' + 'a'.repeat(700), 'error', { view: 'transcript' });
  showToast('Second message', 'warn'); await tick();
  assert.equal(document.activeElement, opener, 'arrival does not steal focus');
  const [first, second] = get(stores.toasts);
  assert.notEqual(first.id, second.id);
  const buttons = document.querySelectorAll('.dismiss');
  buttons[0].focus(); buttons[0].click(); await tick();
  assert.deepEqual(get(stores.toasts).map((item) => item.id), [second.id]);
  assert.equal(document.activeElement, document.querySelector('.dismiss'));
  assert.equal(get(stores.messages).length, 2);
  assert.deepEqual(get(stores.messages)[1].target, { view: 'transcript' });
  document.querySelector('.dismiss').click(); await tick();
  assert.equal(document.activeElement, opener, 'last dismissal returns to the previous control');
});

test('the timer pauses for pointer AND focus, resumes the remainder, and keeps the session log', async (t) => {
  t.mock.timers.enable({ apis: ['setTimeout', 'Date'] });
  render('Toasts'); await tick();
  showToast('Read this slowly', 'error'); await tick();
  const toast = document.querySelector('.toast');
  t.mock.timers.tick(1000);
  toast.dispatchEvent(new Event('pointerenter'));
  document.querySelector('.dismiss').focus();
  t.mock.timers.tick(5000); await tick();
  assert.equal(get(stores.toasts).length, 1);
  toast.dispatchEvent(new Event('pointerleave'));
  t.mock.timers.tick(5000); await tick();
  assert.equal(get(stores.toasts).length, 1, 'pointer leaving does not end a keyboard pause');
  document.activeElement.blur();
  t.mock.timers.tick(2999); await tick();
  assert.equal(get(stores.toasts).length, 1);
  t.mock.timers.tick(1); await tick();
  assert.equal(get(stores.toasts).length, 0);
  assert.equal(get(stores.messages).length, 1);
});

test('destroying a paused timeout never schedules expiry again', () => {
  let scheduled = 0;
  const timer = pausableTimeout(() => assert.fail('expired'), 4000, { now: () => 0, set: () => ++scheduled, clear: () => {} });
  timer.pause('focus'); timer.destroy(); timer.resume('focus');
  assert.equal(scheduled, 1);
});

test('feedback follows nested dialogs, remains outside inert content, and never replays old text', async (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  render('Toasts'); await tick();
  const host = document.querySelector('.feedback-host');
  render('Dialog', { title: 'Parent' }); await tick();
  assert.equal(host.closest('[role="dialog"]').getAttribute('aria-modal'), 'true');
  assert.equal(host.closest('[inert]'), null);
  showToast('First error', 'error'); await tick(); t.mock.timers.tick(60);
  assert.equal(host.querySelector('[role="alert"]').textContent, 'First error');
  const child = render('Dialog', { title: 'Child' }); await tick();
  assert.match(host.closest('[role="dialog"]').textContent, /Child/);
  assert.equal(host.querySelector('[role="alert"]').textContent, '');
  await unmount(child); mounted.splice(mounted.indexOf(child), 1); await tick();
  assert.match(host.closest('[role="dialog"]').textContent, /Parent/);
  assert.equal(host.closest('[inert]'), null);
  const parent = mounted.pop(); await unmount(parent); await tick();
  assert.equal(host.parentElement, document.body);
  assert.equal(host.closest('[inert]'), null);
});

test('errors announce once in the urgent region; ordinary messages use the separate polite region', async (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  render('Toasts'); await tick();
  event('question_state', 'running');
  const failure = { key: 'error.unexpected', params: { message: 'Provider failed' } };
  event('question_error', failure); event('question_error', { ...failure });
  showToast('Copied', 'ok'); await tick();
  assert.equal(get(announcements).filter((item) => item.urgent).length, 1);
  t.mock.timers.tick(60);
  assert.match(document.querySelector('[role="alert"]').textContent, /Provider failed/);
  assert.equal(document.querySelector('[role="status"]').textContent, 'Copied');
  assert.equal(document.querySelector('.toasts').querySelector('[role="alert"], [aria-live]'), null);
  assert.equal(get(stores.messages).length, 1);
});

test('100 reasoning/content/lag/timer updates produce stage announcements, not token or clock speech', () => {
  event('analysis_state', 'running');
  event('analysis_phase', { phase: 'send', part: 1, parts: 2 });
  event('analysis_phase', { type: 'reasoning', text: 'first' });
  const id = get(announcements).at(-1).id;
  for (let i = 0; i < 100; i++) {
    event('analysis_phase', { type: 'reasoning', text: `tail ${i}` });
    event('analysis_progress', [i, 200]); event('timer', i); event('live_lag', 0.1);
  }
  assert.equal(get(announcements).at(-1).id, id);
  event('analysis_phase', { type: 'content', written: 1 });
  const writingId = get(announcements).at(-1).id;
  for (let i = 0; i < 100; i++) event('analysis_phase', { type: 'content', written: i });
  assert.equal(get(announcements).at(-1).id, writingId);
  event('status', { key: 'status.analysisReady' }); event('status', { key: 'status.analysisReady' });
  assert.deepEqual(queued(), ['status.analysisReady'], 'completion replaces pending phases exactly once');
});

test('summary/Q&A/download channels preserve concurrent terminal messages without announcing restored history', () => {
  event('analysis_state', 'running'); event('question_state', 'running');
  event('status', { key: 'status.analysisReady' }); event('status', { key: 'status.questionReady' });
  event('question_restore', [{ question: 'Saved', answer: { answer: 'Old' } }]);
  event('analysis_done', { summary: 'Saved result' });
  assert.deepEqual(queued(), ['status.analysisReady', 'status.questionReady']);
});

test('setup and update announce stages/errors once across 100 byte updates', () => {
  for (let i = 0; i < 100; i++) {
    event('local_setup', { job: { state: 'running', stage: 'runtime_download', done_bytes: i, total_bytes: 1000 }, components: [] });
    event('update', { state: 'downloading', downloaded_bytes: i, total_bytes: 1000 });
  }
  assert.deepEqual(queued(), ['localSetup.stage.runtime_download', 'update.downloading']);
  event('local_setup', { job: { state: 'running', stage: 'runtime_install' }, components: [] });
  assert.ok(queued().includes('localSetup.stage.runtime_install'));
  const failure = { job: { state: 'error', error: { key: 'error.localRuntimeUnexpected', params: { message: 'disk full' } } }, components: [] };
  event('local_setup', failure); event('local_setup', failure);
  event('update', { state: 'ready' });
  assert.deepEqual(queued(), ['error.localRuntimeUnexpected', 'feedback.updateReady']);
});

for (const name of ['UpdateDialog', 'LocalSetupDialog']) {
  test(`${name} exposes named, bounded real progress and omits unknown percentages`, async () => {
    if (name === 'UpdateDialog') { stores.updateDialogOpen.set(true); stores.updateStatus.set({ state: 'downloading' }); }
    else { stores.localSetupDialog.set({ open: true, context: 'repeat' }); stores.localSetup.set({ components: [], job: { state: 'running', stage: 'runtime_download' } }); }
    render(name); await tick();
    let bar = document.querySelector('[role="progressbar"]');
    assert.ok(bar.getAttribute('aria-label'));
    assert.equal(bar.hasAttribute('aria-valuenow'), false);
    assert.doesNotMatch(document.querySelector('.download-progress').textContent, /0%/);
    if (name === 'UpdateDialog') stores.updateStatus.set({ state: 'downloading', total_bytes: 1000, downloaded_bytes: 375 });
    else stores.localSetup.set({ components: [], job: { state: 'running', stage: 'model_download', total_bytes: 1000, done_bytes: 375 } });
    await tick();
    bar = document.querySelector('[role="progressbar"]');
    assert.equal(bar.getAttribute('aria-valuenow'), '38');
    assert.equal(bar.getAttribute('aria-valuemin'), '0'); assert.equal(bar.getAttribute('aria-valuemax'), '100');
  });
}

test('summary keeps the previous result visible after failure/cancel; its clock and prose are not live', async () => {
  stores.analysis.set({ summary: 'Previous usable result', model: 'Test' }); stores.analysisSaved.set(true);
  render('SummaryView'); await tick();
  event('analysis_state', 'running'); event('analysis_phase', { phase: 'send', parts: 1 }); await tick();
  const bar = document.querySelector('[role="progressbar"]');
  assert.equal(bar.hasAttribute('aria-valuenow'), false);
  assert.equal(document.querySelector('.summary-view').hasAttribute('aria-live'), false);
  assert.equal(document.querySelector('.clock').closest('[aria-live], [role="status"]'), null);
  event('analysis_error', { key: 'error.unexpected', params: { message: 'Failed replacement' } });
  event('analysis_state', 'error'); await tick();
  assert.match(document.querySelector('.summary-error').textContent, /Failed replacement/);
  assert.match(document.querySelector('.summary-content').textContent, /Previous usable result/);
  event('analysis_error', ''); event('analysis_state', 'running'); event('analysis_state', 'idle'); await tick();
  assert.match(document.querySelector('.summary-content').textContent, /Previous usable result/);
  assert.equal(get(stores.analysisSaved), true);
});

test('external glossary parse failure after await uses the shared alert and leaves the paste intact', async () => {
  render('Toasts'); render('GlossaryExternalDraftDialog'); await tick(); await tick();
  const paste = document.querySelectorAll('.ext-area')[1];
  paste.value = '{bad JSON'; paste.dispatchEvent(new Event('input', { bubbles: true })); await tick();
  document.querySelector('.foot .btn-primary').click(); await tick(); await tick();
  assert.equal(paste.value, '{bad JSON');
  assert.match(document.querySelector('.ext-error').textContent, /Invalid|import|JSON/i);
  assert.equal(get(announcements).filter((item) => item.urgent).length, 1);
  assert.equal(document.querySelector('.ext-error').getAttribute('role'), null);
});

test('all 15 locales provide the visible severity, dismissal and download-completion strings', () => {
  assert.equal(Object.keys(translations).length, 15);
  for (const dictionary of Object.values(translations)) {
    for (const key of ['info', 'ok', 'warn', 'error', 'dismiss', 'updateReady']) assert.ok(dictionary[`feedback.${key}`]);
  }
});

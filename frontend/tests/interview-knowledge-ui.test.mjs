import { after, test } from 'node:test';
import assert from 'node:assert/strict';
import { get } from 'svelte/store';
import { setupPywebviewMock } from './helpers.mjs';

const api = setupPywebviewMock();
const store = await import('../src/lib/store.js');
const interview = await import('../src/lib/interview.js');
const ghost = await import('../src/lib/ghost.js');
const { applyEvent } = await import('../src/lib/bridge.js');
const { locale } = await import('../src/lib/i18n.svelte.js');
const { setupJsdom, loadComponents } = await import('./svelte-components.mjs');
const { mount, unmount, tick } = await import('./svelte-client.mjs');

const COMPONENTS = [
  'components/InterviewKnowledge.svelte', 'components/InterviewSetup.svelte', 'components/InterviewProfileSwitcher.svelte', 'components/InterviewCheck.svelte', 'components/InterviewPrompts.svelte',
  'components/InterviewPanel.svelte', 'components/AnswerText.svelte', 'components/GhostPanel.svelte',
  'components/GhostAnswer.svelte', 'components/RecordingSaveStatus.svelte',
  'components/Dialog.svelte', 'components/Dropdown.svelte', 'components/GhostSettings.svelte', 'components/HotkeyInput.svelte',
];

function report(dir, problems = []) {
  return { ok: true, dir, report: {
    dir, status: dir ? 'ok' : 'disabled', index_exists: Boolean(dir), index_chars: 80,
    entries: [], summary: { ok: dir ? 2 : 0, problems: problems.length }, problems,
  } };
}

function active(knowledge) {
  return { ...interview.emptySession(), enabled: true, active: true, session_id: 'kb-session', knowledge };
}

const warning = () => ({ enabled: true, status: 'ok', summary: { ok: 2, problems: 3 }, problems: [] });
// Svelte caches its window when it first mounts. Match the desktop's one
// window lifetime instead of replacing jsdom underneath window listeners.
let sharedDom;
after(() => sharedDom?.window.close());

async function settle() {
  for (let n = 0; n < 4; n++) { await tick(); await new Promise((resolve) => setImmediate(resolve)); }
}

async function ui(name, { dir = '', session = interview.emptySession(), props = {}, recording = false } = {}) {
  const dom = sharedDom || (sharedDom = setupJsdom());
  globalThis.window.pywebview = { api };
  globalThis.ResizeObserver = class { observe() {} unobserve() {} disconnect() {} };
  locale.set('en');
  store.settings.set({
    mode: 'interview', engine: 'nemotron', live_transcription: true,
    language_values: ['en', 'ru'], interview_profile: interview.emptyProfile(),
    interview_knowledge_dir: dir, interview_ghost_default: false,
  });
  store.recState.set(recording ? 'recording' : 'idle');
  store.transcriptionState.set('idle');
  store.batch.update((value) => ({ ...value, state: 'idle' }));
  store.recordingSaves.set([]);
  store.interviewPending.set(false);
  store.interviewSession.set(session);
  store.liveTranscript.set([]);
  store.liveUnstable.set({ me: null, them: null });
  ghost.applyGhostState({ enabled: true, capture_excluded: true, background_opacity_supported: true, hotkey_errors: [], opacity: 85 });
  const calls = [];
  api.check_interview_knowledge = async () => { calls.push(['check']); return report(dir); };
  api.set_interview_knowledge_dir = async (path) => { calls.push(['set', path]); dir = path; return report(path); };
  api.choose_interview_knowledge_dir = async () => { calls.push(['choose']); dir = 'D:\\Selected folder'; return report(dir); };
  api.set_interview_profile = async (profile, enabled) => {
    calls.push(['profile', profile, enabled]);
    return { ok: true, profile, enabled, session: interview.emptySession() };
  };
  api.fit_ghost_height = async () => ({ ok: true });
  api.note_interview_ui_event = async () => ({ ok: true });
  const components = await loadComponents(COMPONENTS);
  const instance = mount(components[name], { target: document.body, props });
  await settle();
  return { dom, components, instance, calls };
}

async function close(ctx) {
  await unmount(ctx.instance);
  document.body.replaceChildren();
}

function button(text, root = document) {
  const found = [...root.querySelectorAll('button')].find((item) => item.textContent.trim() === text);
  assert.ok(found, `Button ${text} exists`);
  return found;
}

function typePath(value) {
  const input = document.querySelector('#interview-knowledge-dir');
  input.value = value;
  input.dispatchEvent(new Event('input', { bubbles: true }));
}

test('snapshot hydration and events retain the frozen Start knowledge report', () => {
  const raw = active(warning());
  assert.deepEqual(interview.normalizeInterviewSnapshot({ ok: true, session: raw }).knowledge, raw.knowledge);
  applyEvent({ kind: 'interview_session', payload: raw });
  assert.deepEqual(get(store.interviewSession).knowledge, raw.knowledge);
  assert.equal(interview.emptySession().knowledge.enabled, false);
  assert.equal(interview.normalizeInterviewSnapshot({}).knowledge.status, 'disabled');
});

test('warning counts ignore disabled/pending states and advisory-only entries', async () => {
  const { knowledgeWarningCount } = await import('../src/lib/interview-knowledge.js');
  assert.equal(knowledgeWarningCount(warning()), 3);
  for (const status of ['disabled', 'unchecked', 'checking']) {
    assert.equal(knowledgeWarningCount({ ...warning(), status }), 0);
  }
  assert.equal(knowledgeWarningCount({ ...warning(), enabled: false }), 0);
  assert.equal(knowledgeWarningCount({ enabled: true, status: 'ok', summary: { problems: 0 }, problems: [{ status: 'legacy_format' }] }), 0);
  assert.equal(knowledgeWarningCount({ enabled: true, status: 'missing_index', summary: { problems: 0 } }), 1);
});

test('empty preparation base is off and performs no check on open', async () => {
  const ctx = await ui('InterviewKnowledge');
  try {
    assert.equal(document.querySelector('#interview-knowledge-dir').value, '');
    assert.match(document.querySelector('.knowledge-summary').textContent, /off/i);
    assert.equal(document.querySelector('.knowledge-summary').getAttribute('aria-live'), 'off');
    assert.equal(button('Clear').disabled, true);
    assert.equal(button('Check').disabled, true);
    assert.deepEqual(ctx.calls, []);
  } finally { await close(ctx); }
});

test('opening a configured folder checks it and presents complete problems', async () => {
  const ctx = await ui('InterviewKnowledge', { dir: 'D:\\Knowledge' });
  try {
    assert.deepEqual(ctx.calls, [['check']]);
    assert.match(document.querySelector('.knowledge-summary').textContent, /2/);
    assert.equal(document.querySelector('.knowledge-summary').getAttribute('aria-live'), 'polite');
    api.check_interview_knowledge = async () => report('D:\\Knowledge', [
      { path: 'long.md', title: 'Long notes', status: 'too_large', chars: 16001 },
      { path: 'old.txt', title: 'Old text', status: 'not_utf8' },
    ]);
    button('Check').click();
    await settle();
    const details = document.querySelector('.knowledge-problems');
    details.open = true;
    assert.equal(details.querySelectorAll('li').length, 2);
    assert.match(details.textContent, /long\.md/);
    assert.match(details.textContent, /16,001/);
    assert.match(details.textContent, /15,000/);
    assert.match(details.textContent, /UTF-8/);
  } finally { await close(ctx); }
});

test('checking is quiet until completion and releases busy controls', async () => {
  const ctx = await ui('InterviewKnowledge', { dir: 'D:\\Knowledge' });
  try {
    let resolve;
    api.check_interview_knowledge = () => new Promise((done) => { resolve = done; });
    button('Check').click();
    await tick();
    assert.equal(document.querySelector('.knowledge-block').getAttribute('aria-busy'), 'true');
    assert.equal(document.querySelector('.knowledge-summary').getAttribute('aria-live'), 'off');
    assert.equal(button('Choose folder…').disabled, true);
    resolve(report('D:\\Knowledge'));
    await settle();
    assert.equal(document.querySelector('.knowledge-block').getAttribute('aria-busy'), 'false');
    assert.equal(document.querySelector('.knowledge-summary').getAttribute('aria-live'), 'polite');
  } finally { await close(ctx); }
});

test('choose and clear adopt only successful native replies', async () => {
  const ctx = await ui('InterviewKnowledge');
  try {
    button('Choose folder…').click();
    await settle();
    assert.equal(document.querySelector('#interview-knowledge-dir').value, 'D:\\Selected folder');
    assert.deepEqual(ctx.calls, [['choose']]);
    button('Clear').click();
    await settle();
    assert.equal(document.querySelector('#interview-knowledge-dir').value, '');
    assert.deepEqual(ctx.calls.at(-1), ['set', '']);
    assert.match(document.querySelector('.knowledge-summary').textContent, /off/i);
  } finally { await close(ctx); }
});

test('picker cancellation preserves the path and report', async () => {
  const ctx = await ui('InterviewKnowledge', { dir: 'D:\\Knowledge' });
  try {
    const previous = document.querySelector('.knowledge-summary').textContent;
    api.choose_interview_knowledge_dir = async () => ({ ok: true, cancelled: true, dir: 'D:\\Knowledge', report: null });
    button('Choose folder…').click();
    await settle();
    assert.equal(document.querySelector('#interview-knowledge-dir').value, 'D:\\Knowledge');
    assert.equal(document.querySelector('.knowledge-summary').textContent, previous);
    assert.equal(document.querySelector('.knowledge-error'), null);
  } finally { await close(ctx); }
});

test('typed paths are not saved per keystroke and survive a rejected save for retry', async () => {
  const ctx = await ui('InterviewKnowledge');
  try {
    typePath('D:\\Важные заметки');
    await tick();
    assert.deepEqual(ctx.calls, []);
    api.set_interview_knowledge_dir = async () => ({ ok: false, error: { key: 'warn.settingsSaveFailed', params: {} } });
    button('Check').click();
    await settle();
    assert.equal(document.querySelector('#interview-knowledge-dir').value, 'D:\\Важные заметки');
    assert.ok(document.querySelector('.knowledge-error'));
    api.set_interview_knowledge_dir = async (path) => report(path);
    button('Check').click();
    await settle();
    assert.equal(document.querySelector('.knowledge-error'), null);
    assert.match(document.querySelector('.knowledge-summary').textContent, /2/);
  } finally { await close(ctx); }
});

test('rejected native promise leaves an inline recovery and reusable controls', async () => {
  const ctx = await ui('InterviewKnowledge', { dir: 'D:\\Knowledge' });
  try {
    api.check_interview_knowledge = async () => { throw new Error('Unavailable'); };
    button('Check').click();
    await settle();
    assert.ok(document.querySelector('.knowledge-error'));
    assert.equal(button('Check').disabled, false);
  } finally { await close(ctx); }
});

test('late reports cannot replace a newer saved folder or an unmounted editor', async () => {
  const ctx = await ui('InterviewKnowledge', { dir: 'D:\\Old' });
  let resolve;
  api.check_interview_knowledge = () => new Promise((done) => { resolve = done; });
  button('Check').click();
  await tick();
  applyEvent({ kind: 'settings', payload: { interview_knowledge_dir: 'D:\\New' } });
  await tick();
  resolve(report('D:\\Old'));
  await settle();
  assert.equal(document.querySelector('#interview-knowledge-dir').value, 'D:\\New');
  assert.doesNotMatch(document.querySelector('.knowledge-summary').textContent, /Files ready: 2/);
  button('Check').click();
  await tick();
  await close(ctx);
  resolve(report('D:\\New'));
  await settle();
});

test('a batched folder change and revert supersedes an older successful picker reply', async () => {
  const ctx = await ui('InterviewKnowledge', { dir: 'D:\\Original' });
  try {
    let resolve;
    api.choose_interview_knowledge_dir = () => new Promise((done) => { resolve = done; });
    button('Choose folder…').click();
    await tick();
    // The picker saves first, but its file check can finish after newer
    // setters. The native poll can deliver all three settings events at once.
    for (const dir of ['D:\\Picked', 'D:\\Another', 'D:\\Original']) {
      applyEvent({ kind: 'settings', payload: { interview_knowledge_dir: dir } });
    }
    await tick();
    resolve(report('D:\\Picked'));
    await settle();
    assert.equal(get(store.settings).interview_knowledge_dir, 'D:\\Original');
    assert.equal(document.querySelector('#interview-knowledge-dir').value, 'D:\\Original');
  } finally { await close(ctx); }
});

test('index help is a keyboard disclosure with the specification example and limits', async () => {
  const ctx = await ui('InterviewKnowledge');
  try {
    const help = document.querySelector('.knowledge-help');
    assert.equal(help.open, false);
    assert.match(help.querySelector('summary').textContent, /How the index works/);
    help.open = true;
    assert.match(help.textContent, /\[.*\]\(cv\.md\)/);
    assert.match(help.textContent, /projects\/payments\.md/);
    assert.match(help.textContent, /32,000/);
    assert.match(help.textContent, /UTF-8/);
  } finally { await close(ctx); }
});

test('preparation places the block below CV and saves a typed folder before the profile', async () => {
  const ctx = await ui('InterviewSetup');
  try {
    document.querySelector('.prepare').click();
    await settle();
    assert.ok(document.querySelector('#interview-cv').compareDocumentPosition(document.querySelector('.knowledge-block')) & Node.DOCUMENT_POSITION_FOLLOWING);
    typePath('D:\\Typed path');
    document.querySelector('.prep-save').click();
    await settle();
    assert.deepEqual(ctx.calls[0], ['set', 'D:\\Typed path']);
    assert.equal(ctx.calls[1][0], 'profile');
    assert.equal(document.querySelector('.knowledge-block'), null);
  } finally { await close(ctx); }
});

test('Interview warning opens preparation during recording without switching presentation on save', async () => {
  const ctx = await ui('InterviewPanel', { session: active(warning()), recording: true });
  const switches = [];
  ghost.applyGhostState({ enabled: false });
  store.settings.update((value) => ({ ...value, interview_ghost_default: true }));
  api.set_interview_ghost_mode = async (enabled) => {
    switches.push(enabled);
    return { ok: true, state: { enabled } };
  };
  const setup = mount(ctx.components.InterviewSetup, { target: document.body, props: { dialogOnly: true } });
  try {
    await tick();
    assert.match(document.querySelector('.knowledge-warning').textContent, /3/);
    document.querySelector('.knowledge-warning button').click();
    await settle();
    assert.ok(document.querySelector('.knowledge-block'));
    assert.equal(document.querySelector('#interview-cv').disabled, false);
    assert.match(document.body.textContent, /next recording/i);
    document.querySelector('.prep-save').click();
    await settle();
    assert.deepEqual(switches, [], 'saving next-session preparation keeps the current normal view');
  } finally { await unmount(setup); await close(ctx); }
});

test('Ghost dismissal survives updates and remounts until a new session', async () => {
  store.dismissedInterviewKnowledgeSession?.set('');
  const ctx = await ui('GhostPanel', { session: active(warning()), recording: true });
  try {
    assert.match(document.querySelector('.ghost-knowledge').textContent, /3/);
    document.querySelector('.ghost-knowledge button').click();
    await tick();
    assert.equal(document.querySelector('.ghost-knowledge'), null);
    store.interviewSession.update((value) => ({ ...value, state: 'error', error: { key: 'error.interviewProviderError' } }));
    await settle();
    assert.equal(document.querySelector('.ghost-knowledge'), null);
    await unmount(ctx.instance);
    ctx.instance = mount(ctx.components.GhostPanel, { target: document.body });
    await settle();
    assert.equal(document.querySelector('.ghost-knowledge'), null);
    store.interviewSession.update((value) => ({ ...value, session_id: 'next-session' }));
    await settle();
    assert.ok(document.querySelector('.ghost-knowledge'));
    store.interviewSession.update((value) => ({ ...value, active: false }));
    await settle();
    assert.equal(document.querySelector('.ghost-knowledge'), null);
  } finally { await close(ctx); }
});

test('Ghost and Interview stay quiet for off, pending and healthy knowledge', async () => {
  store.dismissedInterviewKnowledgeSession?.set('');
  const ctx = await ui('GhostPanel', { session: active({ enabled: false, status: 'disabled' }), recording: true });
  try {
    for (const knowledge of [
      { enabled: false, status: 'disabled' },
      { enabled: true, status: 'checking', summary: { problems: 1 } },
      { enabled: true, status: 'ok', summary: { problems: 0 } },
    ]) {
      store.interviewSession.update((value) => ({ ...value, knowledge }));
      await settle();
      assert.equal(document.querySelector('.ghost-knowledge'), null);
    }
    store.interviewSession.update((value) => ({ ...value, knowledge: { enabled: true, status: 'missing_dir', summary: { problems: 0 } } }));
    await settle();
    assert.match(document.querySelector('.ghost-knowledge').textContent, /1/);
  } finally { await close(ctx); }
});

import { test } from 'node:test';
import assert from 'node:assert/strict';
import { get } from 'svelte/store';
import { setupPywebviewMock } from './helpers.mjs';

const api = setupPywebviewMock();
const store = await import('../src/lib/store.js');
const { emptyProfile, emptySession } = await import('../src/lib/interview.js');
const { confirmRequest, resolveConfirm } = await import('../src/lib/confirm.js');
const { setupJsdom, loadComponents } = await import('./svelte-components.mjs');
const { mount, unmount, tick } = await import('./svelte-client.mjs');

const entry = (id, mark, extra = {}) => ({
  id, shared: `${mark} rules`, quick: `${mark} quick`, quick_core: `${mark} core`,
  full: `${mark} full`, full_continue: `${mark} continue`, ...extra,
});
const catalog = [entry('spoken-points', 'Current'), entry('plain', 'Plain')];
const profile = { ...emptyProfile(), cv_text: 'Synthetic CV' };

async function settle() { await tick(); await new Promise((r) => setTimeout(r, 0)); await tick(); }
const field = (id) => document.querySelector(`#interview-format-${id}`);
const status = () => document.querySelector('.format-editor .status').textContent.trim();
const buttonText = (root, label) => [...document.querySelectorAll(`${root} button`)].find((x) => x.textContent.trim() === label);

function input(id, text) {
  const node = field(id);
  node.value = text;
  node.dispatchEvent(new Event('input', { bubbles: true }));
}
async function action(label) {
  const node = buttonText('.format-editor .actions', label);
  assert.ok(node, label);
  node.click();
  await settle();
}
async function chooseFormat(label) {
  document.querySelector('#interview-answer-format').click();
  await settle();
  [...document.querySelectorAll('[role="option"]')].find((x) => x.textContent.trim() === label).click();
  await settle();
}
async function chooseMode(label) {
  buttonText('.format-editor .full-mode', label).click();
  await settle();
}
async function save() {
  document.querySelector('.prep-save').click();
  await settle();
}
async function setup({ library = [], saved = {} } = {}) {
  const dom = setupJsdom();
  window.pywebview = { api };
  const { InterviewSetup } = await loadComponents([
    'components/InterviewSetup.svelte', 'components/InterviewProfileSwitcher.svelte', 'components/InterviewCheck.svelte', 'components/AnswerText.svelte', 'components/InterviewPrompts.svelte',
    'components/InterviewKnowledge.svelte', 'components/Dialog.svelte',
    'components/Dropdown.svelte', 'components/GhostSettings.svelte', 'components/HotkeyInput.svelte',
  ]);
  store.recState.set('idle'); store.transcriptionState.set('idle');
  store.batch.update((x) => ({ ...x, state: 'idle' }));
  store.settings.update((x) => ({
    ...x, mode: 'interview', engine: 'nemotron', live_transcription: true,
    interview_profile: { ...profile, ...saved }, interview_answer_presets: catalog,
    interview_answer_formats: library, interview_knowledge_dir: '', interview_ghost_default: false,
  }));
  const writes = [];
  api.set_interview_profile = async (p, enabled, formats) => {
    writes.push({ profile: p, formats });
    return { ok: true, profile: p, formats, session: { ...emptySession(), profile: p } };
  };
  const instance = mount(InterviewSetup, { target: document.body });
  await settle();
  document.querySelector('button.prepare').click();
  await settle();
  [...document.querySelectorAll('.nav-strip')].find((x) => x.textContent.includes('Quick and Full')).click();
  await settle();
  return { dom, instance, writes };
}
async function teardown(ctx) { resolveConfirm(false); await unmount(ctx.instance); ctx.dom.window.close(); }

test('the exact texts in effect are on screen with no extra step', async () => {
  const ctx = await setup();
  try {
    assert.equal(field('quick').value, 'Current core');
    assert.equal(field('full').value, 'Current continue');
    assert.equal(field('shared').value, 'Current rules');
    assert.equal(status(), 'In use');
    assert.match(document.querySelector('.nav-strip[data-prep-section="prompts"]').textContent, /Spoken points/);
  } finally { await teardown(ctx); }
});

test('choosing a format replaces Quick, Full and the common rules together', async () => {
  const ctx = await setup();
  try {
    await chooseFormat('Plain speech');
    assert.equal(field('quick').value, 'Plain core');
    assert.equal(field('full').value, 'Plain continue');
    assert.equal(field('shared').value, 'Plain rules');
    assert.equal(status(), 'Selected, not saved');
    assert.equal(get(confirmRequest), null, 'an unedited format switches without a question');
    await save();
    assert.equal(ctx.writes.length, 1);
    assert.equal(ctx.writes[0].profile.answer_format, 'plain');
    assert.equal(ctx.writes[0].profile.cv_text, 'Synthetic CV');
    assert.deepEqual(ctx.writes[0].formats, []);
  } finally { await teardown(ctx); }
});

test('the Full behavior shows the texts it uses and explains a press without Quick', async () => {
  const ctx = await setup();
  try {
    const hint = () => [...document.querySelectorAll('.format-editor .block .hint')].map((x) => x.textContent).join(' ');
    assert.match(hint(), /prepares Quick first/);
    await chooseMode('Separate answer');
    assert.equal(field('quick').value, 'Current quick');
    assert.equal(field('full').value, 'Current full');
    assert.match(document.querySelector('label[for="interview-format-full"]').textContent, /complete answer/);
    assert.match(hint(), /does not need Quick/);
    assert.equal(status(), 'Selected, not saved');
    await chooseMode('Continues Quick on a press');
    assert.equal(field('quick').value, 'Current core');
    await save();
    assert.equal(ctx.writes[0].profile.full_mode, 'manual_continue');
    assert.equal(ctx.writes[0].profile.answer_format, 'spoken-points');
  } finally { await teardown(ctx); }
});

test('editing keeps the real text, is reported, and can be undone', async () => {
  const ctx = await setup();
  try {
    assert.equal(buttonText('.format-editor .actions', 'Restore original'), undefined);
    input('quick', 'Current core, slightly changed.'); await settle();
    assert.equal(status(), 'Edited, not saved');
    await chooseFormat('Plain speech');
    assert.ok(get(confirmRequest), 'switching away asks before losing edits');
    resolveConfirm(false); await settle();
    assert.equal(field('quick').value, 'Current core, slightly changed.');
    await action('Restore original');
    assert.equal(field('quick').value, 'Current core');
    assert.equal(status(), 'In use');
  } finally { await teardown(ctx); }
});

test('saving an edited built-in format asks for a name and writes one coherent format', async () => {
  const ctx = await setup();
  try {
    input('quick', 'My Quick.'); await settle();
    input('shared', 'My rules.'); await settle();
    await save();
    assert.match(get(confirmRequest).initialValue, /Spoken points|spoken/);
    resolveConfirm(false); await settle();
    assert.equal(ctx.writes.length, 0, 'stepping back writes nothing');
    assert.ok(document.querySelector('.prep-save'), 'the dialog stays open');
    assert.equal(field('quick').value, 'My Quick.');
    await save();
    resolveConfirm('My format'); await settle();
    assert.equal(ctx.writes.length, 1);
    assert.equal(ctx.writes[0].profile.answer_format, 'user:my-format');
    assert.deepEqual(ctx.writes[0].formats, [{
      id: 'my-format', name: 'My format', shared: 'My rules.', quick: 'Current quick', quick_core: 'My Quick.',
      full: 'Current full', full_continue: 'Current continue',
    }]);
    assert.equal(get(store.settings).interview_answer_formats[0].name, 'My format');
  } finally { await teardown(ctx); }
});

test('saving your own edited format needs no name and updates it', async () => {
  const ctx = await setup({ library: [entry('mine', 'Mine', { name: 'Mine' })], saved: { answer_format: 'user:mine' } });
  try {
    assert.equal(field('quick').value, 'Mine core');
    input('full', 'Better continuation.'); await settle();
    await save();
    assert.equal(get(confirmRequest), null);
    assert.equal(ctx.writes[0].profile.answer_format, 'user:mine');
    assert.equal(ctx.writes[0].formats[0].full_continue, 'Better continuation.');
    assert.equal(ctx.writes[0].formats.length, 1);
  } finally { await teardown(ctx); }
});

test('copy, rename and delete change the list only when preparation is saved', async () => {
  const ctx = await setup();
  try {
    assert.equal(buttonText('.format-editor .actions', 'Rename'), undefined);
    await action('Make a copy');
    resolveConfirm('Copy one'); await settle();
    assert.equal(document.querySelector('#interview-answer-format .trigger-text').textContent.trim(), 'Copy one');
    assert.deepEqual(get(store.settings).interview_answer_formats, [], 'nothing is written before Save');
    await action('Rename');
    resolveConfirm('Renamed'); await settle();
    assert.equal(document.querySelector('#interview-answer-format .trigger-text').textContent.trim(), 'Renamed');
    await action('Delete');
    resolveConfirm(true); await settle();
    assert.equal(field('quick').value, 'Current core');
    assert.equal(status(), 'In use');
    await save();
    assert.deepEqual(ctx.writes[0].formats, []);
    assert.equal(ctx.writes[0].profile.answer_format, 'spoken-points');
  } finally { await teardown(ctx); }
});

test('Discard forgets edits, copies and the chosen behavior', async () => {
  const ctx = await setup();
  try {
    await chooseMode('Separate answer');
    await action('Make a copy');
    resolveConfirm('Copy one'); await settle();
    [...document.querySelectorAll('button')].find((x) => x.textContent.trim() === 'Discard changes').click();
    await settle();
    assert.equal(ctx.writes.length, 0);
    document.querySelector('button.prepare').click(); await settle();
    assert.equal(field('quick').value, 'Current core');
    assert.equal(status(), 'In use');
    assert.deepEqual(get(store.settings).interview_answer_formats, []);
  } finally { await teardown(ctx); }
});

test('too long instructions stop the save and focus their field', async () => {
  const ctx = await setup();
  try {
    input('full', 'f'.repeat(8001)); await settle();
    await save();
    assert.equal(ctx.writes.length, 0);
    assert.equal(field('full').getAttribute('aria-invalid'), 'true');
    assert.equal(document.activeElement.id, 'interview-format-full');
  } finally { await teardown(ctx); }
});

test('too long text in the other Full behavior is brought into view', async () => {
  const ctx = await setup();
  try {
    input('quick', 'q'.repeat(8001)); await settle();
    await chooseMode('Separate answer');
    assert.equal(field('quick').value, 'Current quick');
    await save();
    assert.equal(ctx.writes.length, 0);
    assert.equal(field('quick').value.length, 8001);
    assert.equal(field('quick').getAttribute('aria-invalid'), 'true');
    assert.equal(document.activeElement.id, 'interview-format-quick');
  } finally { await teardown(ctx); }
});

import { test, describe } from 'node:test';
import assert from 'node:assert/strict';
import { get } from 'svelte/store';
import { setupPywebviewMock } from './helpers.mjs';

const api = setupPywebviewMock();

const store = await import('../src/lib/store.js');
const { setupJsdom, loadComponents } = await import('./svelte-components.mjs');
const { mount, unmount, tick } = await import('./svelte-client.mjs');
const { emptyProfile, emptySession } = await import('../src/lib/interview.js');
const { confirmRequest, resolveConfirm } = await import('../src/lib/confirm.js');
const { CHECK_SAMPLE_QUESTIONS } = await import('../src/lib/interview-check.js');
const {
  activeProfileId, checkQuestionsText, profileList, storedCheckQuestions,
} = await import('../src/lib/interview-profiles.js');

const SAMPLES = CHECK_SAMPLE_QUESTIONS.join('\n');
const PROFILES = [{ id: 'main', name: '' }, { id: 'acme', name: 'Acme QA' }];

describe('profile helpers', () => {
  test('nothing saved shows the sample questions and unchanged samples store as empty', () => {
    assert.equal(checkQuestionsText(''), SAMPLES);
    assert.equal(checkQuestionsText('   '), SAMPLES);
    assert.equal(checkQuestionsText('Why us?'), 'Why us?');
    assert.equal(storedCheckQuestions(SAMPLES), '');
    assert.equal(storedCheckQuestions(`  ${SAMPLES}\n`), '');
    assert.equal(storedCheckQuestions(''), '');
    assert.equal(storedCheckQuestions('Why us?'), 'Why us?');
  });

  test('a snapshot without a list reads as the one migrated profile', () => {
    assert.deepEqual(profileList(undefined), [{ id: 'main', name: '' }]);
    assert.deepEqual(profileList([{ id: 'a', name: 5 }, { name: 'no id' }, null]), [{ id: 'a', name: '' }]);
    assert.equal(activeProfileId({ interview_profiles: PROFILES, interview_active_profile: 'acme' }), 'acme');
    assert.equal(activeProfileId({ interview_profiles: PROFILES, interview_active_profile: 'gone' }), 'main');
  });
});

const STATES = {
  main: { profile: { ...emptyProfile(), cv_text: 'Main CV' }, questions: '' },
  acme: { profile: { ...emptyProfile(), cv_text: 'Acme CV' }, questions: 'Why Acme?' },
};

function stateOf(id, profiles = PROFILES) {
  return {
    ok: true,
    interview_profiles: profiles,
    interview_active_profile: id,
    interview_profile: STATES[id].profile,
    interview_knowledge_dir: '',
    interview_check_questions: STATES[id].questions,
  };
}

async function settle() {
  for (let n = 0; n < 6; n++) { await tick(); await new Promise((r) => setImmediate(r)); }
}

async function openDialog(profiles = PROFILES) {
  const dom = setupJsdom();
  globalThis.window.pywebview = { api };
  const { InterviewSetup } = await loadComponents([
    'components/InterviewSetup.svelte', 'components/InterviewCheck.svelte', 'components/AnswerText.svelte',
    'components/InterviewPrompts.svelte', 'components/InterviewKnowledge.svelte', 'components/Dialog.svelte',
    'components/Dropdown.svelte', 'components/GhostSettings.svelte', 'components/HotkeyInput.svelte', 'components/InterviewProfileSwitcher.svelte',
  ]);
  store.recState.set('idle');
  store.transcriptionState.set('idle');
  store.batch.update((value) => ({ ...value, state: 'idle' }));
  store.interviewSession.set({ ...emptySession(), enabled: true });
  store.settings.update((value) => ({
    ...value, engine: 'nemotron', mode: 'interview', live_transcription: true,
    interview_profiles: profiles, interview_active_profile: 'main',
    interview_profile: STATES.main.profile, interview_check_questions: '', interview_knowledge_dir: '',
  }));
  const instance = mount(InterviewSetup, { target: document.body });
  await tick();
  document.querySelector('.prepare').click();
  await settle();
  return { dom, instance };
}

async function close(ctx) {
  resolveConfirm(false);
  await unmount(ctx.instance);
  ctx.dom.window.close();
  globalThis.window = { pywebview: { api } };
  for (const name of ['select_interview_profile', 'create_interview_profile', 'delete_interview_profile', 'set_interview_profile']) {
    delete api[name];
  }
}

function writeField(selector, value) {
  const field = document.querySelector(selector);
  field.value = value;
  field.dispatchEvent(new Event('input', { bubbles: true }));
}

const switcherName = () => document.querySelector('.switcher .switch .name').textContent.trim();

async function openMenu() {
  document.querySelector('.switcher .switch').click();
  await settle();
  const menu = document.querySelector('[role="menu"]');
  assert.ok(menu, 'the profile menu opens');
  return menu;
}

async function chooseProfile(label) {
  const menu = await openMenu();
  const option = [...menu.querySelectorAll('[role="menuitemradio"]')].find((row) => row.textContent.includes(label));
  assert.ok(option, `profile option ${label}`);
  option.click();
  await settle();
}

async function menuAction(action) {
  const menu = await openMenu();
  const item = menu.querySelector(`[data-profile-action="${action}"]`);
  assert.ok(item, action);
  return item;
}

function recordSelect() {
  const calls = [];
  api.select_interview_profile = async (id) => { calls.push(id); return stateOf(id); };
  return calls;
}

describe('switching preparation profiles', () => {
  test('the list names the migrated profile and switching shows the other preparation', async () => {
    const selected = recordSelect();
    const ctx = await openDialog();
    try {
      assert.equal(switcherName(), 'Main preparation');
      const menu = await openMenu();
      assert.deepEqual(
        [...menu.querySelectorAll('[role="menuitemradio"]')].map((row) => [row.textContent.trim(), row.getAttribute('aria-checked')]),
        [['Main preparation', 'true'], ['Acme QA', 'false']],
      );
      assert.equal(document.activeElement, menu.querySelector('[aria-checked="true"]'), 'focus starts on the profile on screen');
      menu.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true }));
      assert.equal(document.activeElement.textContent.trim(), 'Acme QA');
      menu.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
      await settle();
      assert.equal(document.querySelector('[role="menu"]'), null, 'Escape closes the menu');
      await chooseProfile('Acme QA');
      assert.equal(get(confirmRequest), null, 'nothing unsaved, nothing asked');
      assert.deepEqual(selected, ['acme']);
      assert.equal(document.querySelector('#interview-cv').value, 'Acme CV');
      assert.equal(document.querySelector('#interview-check-questions').value, 'Why Acme?');
      assert.equal(switcherName(), 'Acme QA');
    } finally { await close(ctx); }
  });

  test('unsaved edits: Don’t save drops them and switches', async () => {
    const selected = recordSelect();
    const ctx = await openDialog();
    try {
      writeField('#interview-cv', 'Edited but not saved');
      await chooseProfile('Acme QA');
      const request = get(confirmRequest);
      assert.equal(request.title, 'Save the changes to “Main preparation”?');
      assert.equal(request.extraLabel, 'Don’t save');
      resolveConfirm('extra');
      await settle();
      assert.deepEqual(selected, ['acme']);
      assert.equal(document.querySelector('#interview-cv').value, 'Acme CV');
    } finally { await close(ctx); }
  });

  test('unsaved edits: Cancel stays on the profile with the edits', async () => {
    const selected = recordSelect();
    const ctx = await openDialog();
    try {
      writeField('#interview-cv', 'Still editing');
      await chooseProfile('Acme QA');
      resolveConfirm(false);
      await settle();
      assert.deepEqual(selected, []);
      assert.equal(document.querySelector('#interview-cv').value, 'Still editing');
      assert.equal(switcherName(), 'Main preparation');
    } finally { await close(ctx); }
  });

  test('unsaved edits: Save writes them into the profile first, then switches', async () => {
    const order = [];
    api.set_interview_profile = async (profile, enabled, formats, questions) => {
      order.push(['save', profile.cv_text, questions]);
      return { ok: true, profile, formats, check_questions: questions, session: { ...emptySession(), enabled, profile } };
    };
    api.select_interview_profile = async (id) => { order.push(['select', id]); return stateOf(id); };
    const ctx = await openDialog();
    try {
      writeField('#interview-cv', 'Kept by Save');
      await chooseProfile('Acme QA');
      resolveConfirm(true);
      await settle();
      assert.deepEqual(order, [['save', 'Kept by Save', ''], ['select', 'acme']]);
      assert.ok(document.querySelector('.prep-layout'), 'the dialog stays open');
      assert.equal(document.querySelector('#interview-cv').value, 'Acme CV');
    } finally { await close(ctx); }
  });

  test('Save stores edited check questions and stores unchanged samples as empty', async () => {
    const sent = [];
    api.set_interview_profile = async (profile, enabled, formats, questions) => {
      sent.push(questions);
      return { ok: true, profile, formats, check_questions: questions, session: { ...emptySession(), enabled, profile } };
    };
    const ctx = await openDialog();
    try {
      assert.equal(document.querySelector('#interview-check-questions').value, SAMPLES);
      document.querySelector('.prep-save').click();
      await settle();
      document.querySelector('.prepare').click();
      await settle();
      writeField('#interview-check-questions', 'Tell me about Acme.\nWhy QA?');
      document.querySelector('.prep-save').click();
      await settle();
      assert.deepEqual(sent, ['', 'Tell me about Acme.\nWhy QA?']);
      assert.equal(get(store.settings).interview_check_questions, 'Tell me about Acme.\nWhy QA?');
    } finally { await close(ctx); }
  });

  test('Copy asks for a name and creates a copy of the saved profile', async () => {
    const created = [];
    api.create_interview_profile = async (name, copy) => {
      created.push([name, copy]);
      STATES.copy = { profile: STATES.main.profile, questions: '' };
      return stateOf('copy', [...PROFILES, { id: 'copy', name }]);
    };
    const ctx = await openDialog();
    try {
      (await menuAction('copy')).click();
      await settle();
      const request = get(confirmRequest);
      assert.equal(request.prompt, true);
      assert.equal(request.initialValue, 'Main preparation (copy)');
      resolveConfirm('Second round');
      await settle();
      assert.deepEqual(created, [['Second round', true]]);
      assert.equal(switcherName(), 'Second round');
    } finally { await close(ctx); }
  });

  test('the only profile cannot be deleted; another one is deleted after a confirmation', async () => {
    let ctx = await openDialog([{ id: 'main', name: '' }]);
    try {
      assert.equal((await menuAction('delete')).disabled, true);
    } finally { await close(ctx); }
    const deleted = [];
    api.delete_interview_profile = async (id) => {
      deleted.push(id);
      return stateOf('acme', [{ id: 'acme', name: 'Acme QA' }]);
    };
    ctx = await openDialog();
    try {
      (await menuAction('delete')).click();
      await settle();
      const request = get(confirmRequest);
      assert.equal(request.danger, true);
      assert.equal(request.title, 'Delete the profile “Main preparation”?');
      resolveConfirm(true);
      await settle();
      assert.deepEqual(deleted, ['main']);
      assert.equal(document.querySelector('#interview-cv').value, 'Acme CV');
    } finally { await close(ctx); }
  });
});

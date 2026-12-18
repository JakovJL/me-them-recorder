import { test, describe } from 'node:test';
import assert from 'node:assert/strict';
import { get } from 'svelte/store';
import { setupPywebviewMock } from './helpers.mjs';

const api = setupPywebviewMock();

const store = await import('../src/lib/store.js');
const { setupJsdom, loadComponents } = await import('./svelte-components.mjs');
const { mount, unmount, tick } = await import('./svelte-client.mjs');

const { interviewSession, interviewEdit, recState, liveTranscript, liveUnstable } = store;
const { emptyProfile, emptySession } = await import('../src/lib/interview.js');
const { applyEvent } = await import('../src/lib/bridge.js');

async function mountSetup({ live = true } = {}) {
  const dom = setupJsdom();
  globalThis.window.pywebview = { api };
  const { InterviewSetup } = await loadComponents([
    'components/InterviewSetup.svelte', 'components/InterviewProfileSwitcher.svelte', 'components/InterviewCheck.svelte', 'components/AnswerText.svelte', 'components/InterviewPrompts.svelte', 'components/InterviewKnowledge.svelte', 'components/Dialog.svelte', 'components/Dropdown.svelte',
    'components/GhostSettings.svelte', 'components/HotkeyInput.svelte',
  ]);
  recState.set('idle');
  store.transcriptionState.set('idle');
  store.batch.update((value) => ({ ...value, state: 'idle' }));
  store.settingsOpen.set(false);
  store.settings.update((value) => ({
    ...value, engine: 'nemotron', mode: 'interview', live_transcription: live,
  }));
  const instance = mount(InterviewSetup, { target: document.body });
  await tick();
  return { dom, instance };
}

describe('Interview setup card and readiness', () => {
  test('the card has no scenario checkbox and keeps preparation reachable', async () => {
    interviewSession.set({ ...emptySession(), enabled: true });
    const ctx = await mountSetup();
    try {
      assert.equal(document.querySelector('.scenario-row'), null, 'the mode is the only switch');
      assert.equal(document.querySelector('.scenario-row input'), null);
      assert.equal(document.querySelector('.scenario-label').textContent, 'Interview');
      assert.ok(document.querySelector('button.prepare'));
    } finally { await teardown(ctx); }
  });

  test('live readiness offers the live models in Speech recognition', async () => {
    interviewSession.set({ ...emptySession(), enabled: true });
    const ctx = await mountSetup({ live: false });
    try {
      assert.match(document.querySelector('.readiness').textContent, /live transcription/i);
      document.querySelector('.readiness button').click();
      await tick();
      assert.equal(get(store.settingsOpen), true);
      assert.equal(get(store.desiredSettingsSection), 'live-models');
    } finally { await teardown(ctx); }
  });
});

async function mountSetupInstances(count = 1, { profile, mode = 'interview', dialogOnlyAt = [] } = {}) {
  const dom = setupJsdom();
  globalThis.window.pywebview = { api };
  const { InterviewSetup } = await loadComponents([
    'components/InterviewSetup.svelte', 'components/InterviewProfileSwitcher.svelte', 'components/InterviewCheck.svelte', 'components/AnswerText.svelte', 'components/InterviewPrompts.svelte', 'components/InterviewKnowledge.svelte', 'components/Dialog.svelte', 'components/Dropdown.svelte',
    'components/GhostSettings.svelte',
  ]);
  recState.set('idle');
  store.transcriptionState.set('idle');
  store.batch.update((value) => ({ ...value, state: 'idle' }));
  store.settingsOpen.set(false);
  store.settings.update((value) => ({
    ...value, engine: 'nemotron', mode, live_transcription: true,
    interview_profile: { ...emptyProfile(), ...(profile || {}) },
  }));
  const targets = [];
  const instances = [];
  for (let index = 0; index < count; index += 1) {
    const target = document.createElement('div');
    document.body.appendChild(target);
    targets.push(target);
    instances.push(mount(InterviewSetup, { target, props: { dialogOnly: dialogOnlyAt.includes(index) } }));
  }
  await tick();
  return { dom, instances, targets };
}

async function settle() {
  for (let n = 0; n < 4; n++) { await tick(); await new Promise((r) => setImmediate(r)); }
}

function writeField(selector, value) {
  const field = document.querySelector(selector);
  field.value = value;
  field.dispatchEvent(new Event('input', { bubbles: true }));
}

async function chooseLanguage(label) {
  document.querySelector('#interview-language').click();
  await tick();
  const option = [...document.querySelectorAll('.list li[role="option"]')]
    .find((row) => row.textContent.includes(label));
  assert.ok(option, `language option ${label} renders`);
  option.click();
  await tick();
}

async function teardownMany(ctx) {
  for (const instance of ctx.instances || []) await unmount(instance);
  ctx.dom.window.close();
  globalThis.window = { pywebview: { api } };
  recState.set('idle');
  interviewSession.set(emptySession());
  interviewEdit.set(null);
  liveTranscript.set([]);
  liveUnstable.set({ me: null, them: null });
}

function openPreparation(target) {
  target.querySelector('.prepare').click();
}

function closePreparation() {
  document.querySelector('.backdrop').click();
}

async function requestPreparation() {
  // Svelte caches its first window across this file's jsdom documents.
  // Dispatch on the actual target used by compiled <svelte:window> listeners.
  const { $window } = await import('../node_modules/svelte/src/internal/client/dom/operations.js');
  $window.dispatchEvent(new $window.CustomEvent('interview-prepare'));
  await tick();
}

describe('BUG-033: clean preparation drafts follow saved settings', () => {
  test('another instance save refreshes a clean automatic dialog after a mode round trip', async () => {
    const written = {
      cv_text: 'Senior QA engineer with 8 years of API automation.',
      position: 'Senior QA Engineer',
      instructions: 'Answer in short bullet points.',
      language: 'es',
    };
    api.set_interview_profile = async (profile) => ({ ok: true, profile });
    const ctx = await mountSetupInstances(2, { dialogOnlyAt: [0] });
    const [, recorder] = ctx.targets;
    try {
      await requestPreparation();
      await tick();
      assert.equal(document.querySelector('#interview-cv').value, '', 'clean automatic draft starts empty');
      closePreparation();
      await tick();
      assert.equal(document.querySelector('#interview-cv'), null, 'clean draft is closed');

      openPreparation(recorder);
      await tick();
      writeField('#interview-cv', written.cv_text);
      writeField('#interview-position', written.position);
      writeField('#interview-instructions', written.instructions);
      await chooseLanguage('Español');
      document.querySelector('.prep-save').click();
      await settle();
      assert.equal(document.querySelector('#interview-cv'), null, 'second instance saved and closed');
      assert.equal(get(store.settings).interview_profile.cv_text, written.cv_text, 'save reached settings');

      store.settings.update((value) => ({ ...value, mode: 'call' }));
      await tick();
      store.settings.update((value) => ({ ...value, mode: 'interview' }));
      await requestPreparation();
      await tick();
      assert.equal(document.querySelector('#interview-cv').value, written.cv_text, 'stale empty draft refreshed');
      assert.equal(document.querySelector('#interview-position').value, written.position);
      assert.equal(document.querySelector('#interview-instructions').value, written.instructions);
      assert.equal(
        document.querySelector('#interview-language .trigger-text').textContent,
        'Español',
        'language follows the saved profile',
      );
    } finally {
      await teardownMany(ctx);
    }
  });

  test('a clean closed populated draft picks up settings saved elsewhere', async () => {
    const initial = {
      cv_text: 'First saved CV.',
      position: 'First position',
      instructions: 'First instructions.',
      language: 'en',
    };
    const updated = {
      cv_text: 'Updated saved CV.',
      position: 'Updated position',
      instructions: 'Updated instructions.',
      language: 'ru',
    };
    const ctx = await mountSetupInstances(1, { profile: initial });
    const [recorder] = ctx.targets;
    try {
      openPreparation(recorder);
      await tick();
      assert.equal(document.querySelector('#interview-cv').value, initial.cv_text);
      closePreparation();
      await tick();

      store.settings.update((value) => ({
        ...value, interview_profile: { ...emptyProfile(), ...updated },
      }));
      await tick();

      openPreparation(recorder);
      await tick();
      assert.equal(document.querySelector('#interview-cv').value, updated.cv_text, 'clean populated draft refresh');
      assert.equal(document.querySelector('#interview-position').value, updated.position);
      assert.equal(document.querySelector('#interview-instructions').value, updated.instructions);
      assert.equal(
        document.querySelector('#interview-language .trigger-text').textContent,
        'Русский',
        'saved language replaced the stale selection',
      );
    } finally {
      await teardownMany(ctx);
    }
  });

  test('unsaved edits and rejected-save text survive close/reopen and settings events', async () => {
    api.set_interview_profile = async () => ({ ok: false, error: 'refused' });
    const ctx = await mountSetupInstances(1, {
      profile: { cv_text: 'Saved CV.', position: 'Saved position', instructions: '', language: 'en' },
    });
    const [recorder] = ctx.targets;
    try {
      openPreparation(recorder);
      await tick();
      writeField('#interview-cv', 'Unsaved CV draft.');
      writeField('#interview-position', 'Unsaved position draft.');
      document.querySelector('.prep-save').click();
      await settle();
      assert.equal(document.querySelector('#interview-cv').value, 'Unsaved CV draft.', 'rejection keeps input');
      assert.match(document.querySelector('.prep-error')?.textContent || '', /refused/);

      closePreparation();
      await tick();
      store.settings.update((value) => ({
        ...value,
        interview_profile: {
          ...emptyProfile(), cv_text: 'Other CV.', position: 'Other position', language: 'es',
        },
      }));
      await tick();

      openPreparation(recorder);
      await tick();
      assert.equal(document.querySelector('#interview-cv').value, 'Unsaved CV draft.', 'edits survive reopen');
      assert.equal(document.querySelector('#interview-position').value, 'Unsaved position draft.');
      assert.equal(
        document.querySelector('#interview-language .trigger-text').textContent,
        'English',
        'incoming saved language never overwrites an edited draft',
      );
    } finally {
      await teardownMany(ctx);
    }
  });
});

function seedLive(overrides = {}) {
  interviewSession.set({
    ...emptySession(),
    enabled: true,
    session_id: 's1',
    active: true,
    question: 'How did you test the API?',
    ...overrides,
  });
  interviewEdit.set(null);
  recState.set('recording');
  liveTranscript.set([]);
  liveUnstable.set({ me: null, them: null });
}

async function mountPanel(props = {}) {
  const dom = setupJsdom();
  globalThis.window.pywebview = { api };
  const { InterviewPanel } = await loadComponents([
    'components/InterviewPanel.svelte', 'components/AnswerText.svelte',
  ]);
  const instance = mount(InterviewPanel, { target: document.body, props });
  await tick();
  return { dom, instance };
}

async function teardown(ctx) {
  if (ctx.instance) await unmount(ctx.instance);
  ctx.dom.window.close();
  globalThis.window = { pywebview: { api } };
  recState.set('idle');
  interviewSession.set(emptySession());
  interviewEdit.set(null);
  liveTranscript.set([]);
  liveUnstable.set({ me: null, them: null });
}

function getButton() {
  return [...document.querySelectorAll('button')].find((b) => b.textContent.includes('Get answer'));
}

function useConversationButton() {
  return [...document.querySelectorAll('button')].find((b) => b.textContent.includes('Use conversation'));
}

describe('InterviewPanel (compiled)', () => {
  test('completed answer stays labelled with its frozen question while editor stays blank', async () => {
    seedLive({ state: 'ready', question: 'New question?', submitted_question: 'Original question?', draft: { answer: 'Answer to original.', details: '' } });
    const ctx = await mountPanel();
    try {
      assert.equal(document.querySelector('#interview-question').value, '', 'optional editor never auto-fills from speech');
      assert.match(document.querySelector('.job-label').textContent, /Original question/);
      assert.equal(getButton().disabled, false, 'next speech keeps one-click Get enabled');
    } finally {
      await teardown(ctx);
    }
  });

  test('read-only saved suggestions still offer persistence retry', async () => {
    seedLive({ active: false, save_error: { key: 'error.interviewSaveFailed' }, history: [{ id: 'h', question: 'Q', answer: 'Saved in RAM' }] });
    recState.set('idle');
    const ctx = await mountPanel({ readonly: true });
    try {
      assert.ok([...document.querySelectorAll('button')].some(b => b.textContent.includes('Retry saving')));
      assert.equal(document.querySelector('#interview-question'), null);
    } finally {
      await teardown(ctx);
    }
  });

  test('remount restores the manually edited question with disclosure open', async () => {
    seedLive({});
    interviewEdit.set('My corrected question');
    const ctx = await mountPanel();
    try {
      assert.equal(document.querySelector('#interview-question').value, 'My corrected question');
      assert.equal(document.querySelector('details.manual-block').open, true, 'explicit edit restores open');
    } finally {
      await teardown(ctx);
    }
  });

  test('no speech shows waiting hint with Get disabled and closed blank editor', async () => {
    seedLive({ question: '' });
    const ctx = await mountPanel({});
    try {
      assert.equal(document.querySelector('#interview-question').value, '', 'blank by default');
      assert.equal(document.querySelector('details.manual-block').open, false, 'closed by default');
      assert.match(document.querySelector('.controls-hint').textContent, /Waiting for the interviewer/);
      assert.equal(getButton().disabled, true, 'no speech disables Get');
      assert.match(document.querySelector('.manual-block summary').textContent, /Clarify the question/);
    } finally {
      await teardown(ctx);
    }
  });

  test('gray interviewer draft enables Get but waits for the user click', async () => {
    seedLive({ question: '' });
    liveUnstable.set({
      me: null,
      them: { start: 0, speaker: 'them', text: 'Tell me about your API tests' },
    });
    const calls = [];
    api.ask_interview_answer = async (question) => {
      calls.push(question);
      return {
        ok: true,
        session: {
          enabled: true, session_id: 's1', active: true, state: 'running',
          question: 'Tell me about your API tests', submitted_question: '', job_id: 'j9',
        },
      };
    };
    const ctx = await mountPanel();
    try {
      assert.equal(getButton().disabled, false, 'visible gray interviewer text is ready');
      assert.deepEqual(calls, [], 'recognition updates never send automatically');
      getButton().click();
      await tick();
      await new Promise((resolve) => setImmediate(resolve));
      assert.deepEqual(calls, [''], 'the click keeps conversation mode');
    } finally {
      await teardown(ctx);
    }
  });

  test('one click with disclosure closed sends empty conversation request', async () => {
    seedLive({});
    const calls = [];
    api.ask_interview_answer = async (question) => {
      calls.push(question);
      return {
        ok: true,
        session: {
          enabled: true, session_id: 's1', active: true, state: 'running',
          question: 'How did you test the API?', submitted_question: question, job_id: 'j9',
          draft: { answer: '', details: '' }, history: [],
        },
      };
    };
    const ctx = await mountPanel({});
    try {
      assert.equal(document.querySelector('details.manual-block').open, false, 'default closed');
      assert.equal(useConversationButton(), undefined, 'default presents one primary action');
      assert.equal(document.querySelector('#interview-question').value, '', 'blank, never auto-filled');
      assert.match(document.querySelector('.controls-hint').textContent, /press Get answer/);
      const getBtn = getButton();
      assert.equal(getBtn.disabled, false, 'speech enables one-click Get');
      getBtn.click();
      await tick();
      await new Promise((resolve) => setImmediate(resolve));
      await tick();
      assert.deepEqual(calls, [''], 'blank editor sends conversation fallback');
      assert.equal(get(interviewSession).state, 'running');
    } finally {
      await teardown(ctx);
    }
  });

  test('typing an override then Get sends the manual text', async () => {
    seedLive({});
    const calls = [];
    api.ask_interview_answer = async (question) => {
      calls.push(question);
      return {
        ok: true,
        session: {
          enabled: true, session_id: 's1', active: true, state: 'running',
          question: 'How did you test the API?', submitted_question: question, job_id: 'j9',
          draft: { answer: '', details: '' }, history: [],
        },
      };
    };
    const ctx = await mountPanel({});
    try {
      const details = document.querySelector('details.manual-block');
      details.open = true;
      details.dispatchEvent(new Event('toggle', { bubbles: true }));
      await tick();
      const area = document.querySelector('#interview-question');
      area.value = 'Edited wording?';
      area.dispatchEvent(new Event('input', { bubbles: true }));
      await tick();
      assert.equal(get(interviewEdit), 'Edited wording?', 'typing freezes a manual correction');
      const getBtn = getButton();
      assert.equal(getBtn.disabled, false);
      getBtn.click();
      await tick();
      await new Promise((resolve) => setImmediate(resolve));
      await tick();
      assert.deepEqual(calls, ['Edited wording?']);
    } finally {
      await teardown(ctx);
    }
  });

  test('blank manual falls back to conversation', async () => {
    seedLive({});
    interviewEdit.set(' '.repeat(4001));
    const calls = [];
    api.ask_interview_answer = async (question) => {
      calls.push(question);
      return { ok: true, session: { enabled: true, session_id: 's1', active: true, state: 'running', job_id: 'j' } };
    };
    const ctx = await mountPanel({});
    try {
      assert.equal(getButton().disabled, false, 'whitespace-only manual does not disable when speech exists');
      getButton().click();
      await tick();
      await new Promise((resolve) => setImmediate(resolve));
      await tick();
      assert.deepEqual(calls, [''], 'blank manual sends conversation fallback');
    } finally {
      await teardown(ctx);
    }
  });

  test('long automatic turn still enables Get without auto-fill', async () => {
    seedLive({ question: 'x'.repeat(6500) });
    const ctx = await mountPanel();
    try {
      assert.equal(document.querySelector('#interview-question').value, '', 'long speech never fills editor');
      assert.equal(get(interviewEdit), null, 'no manual override created');
      assert.equal(document.querySelector('#interview-question').getAttribute('aria-invalid'), 'false');
      assert.equal(getButton().disabled, false, 'long automatic turn does not block one-click');
    } finally {
      await teardown(ctx);
    }
  });

  test('manual over 4000 blocks Get', async () => {
    seedLive({});
    interviewEdit.set('x'.repeat(4001));
    const ctx = await mountPanel();
    try {
      assert.equal(document.querySelector('#interview-question').getAttribute('aria-invalid'), 'true');
      assert.equal(getButton().disabled, true, 'oversized manual requires correction');
      assert.match(document.body.textContent, /4000/);
    } finally {
      await teardown(ctx);
    }
  });

  test('95 transcript updates trigger no automatic requests', async () => {
    seedLive({ question: '' });
    const calls = [];
    api.ask_interview_answer = async (question) => {
      calls.push(question);
      return { ok: true, session: { enabled: true, session_id: 's1', active: true, state: 'running', job_id: 'j' } };
    };
    const ctx = await mountPanel();
    try {
      let question = '';
      for (let i = 0; i < 95; i++) {
        const text = `Tell me about API automation and diagnosing failures in project ${i}.`;
        question += `${question ? ' ' : ''}${text}`;
        applyEvent({ kind: 'live_delta', payload: {
          generation: 1, stream: 'them',
          committed: [{ start: i * 4, end: i * 4 + 3, speaker: 'them', text }],
          unstable: null,
        } });
        applyEvent({ kind: 'interview_question', payload: { session_id: 's1', question } });
        await tick();
      }
      assert.equal(calls.length, 0, 'mere speech updates never call the provider');
      assert.equal(document.querySelector('#interview-question').value, '', 'speech never auto-fills');
      assert.equal(get(interviewEdit), null, 'automatic updates do not create a manual override');
      assert.equal(document.querySelector('details.manual-block').open, false, 'disclosure stays closed');
      assert.equal(getButton().disabled, false, 'long speech still enables one-click Get');
    } finally {
      await teardown(ctx);
    }
  });

  test('stale and empty backend questions fall back to committed them', async () => {
    seedLive({ question: '' });
    liveTranscript.set([
      { start: 0, end: 1, speaker: 'them', text: 'Tell me about CI.' },
      { start: 2, end: 3, speaker: 'me', text: 'I used CI.' },
    ]);
    const ctx = await mountPanel({});
    try {
      assert.equal(getButton().disabled, false, 'committed them enables Get without backend question');
      assert.equal(document.querySelector('#interview-question').value, '', 'fallback never fills editor');
      applyEvent({ kind: 'interview_question', payload: { session_id: 'other', question: 'Theirs?' } });
      await tick();
      assert.equal(get(interviewSession).question, '', 'other session never overwrites');
      assert.equal(getButton().disabled, false, 'fallback survives stale events');
      applyEvent({ kind: 'interview_question', payload: { session_id: 's1', question: '' } });
      await tick();
      assert.equal(getButton().disabled, false, 'empty backend still falls back to committed them');
    } finally {
      await teardown(ctx);
    }
  });

  test('Use conversation resets to blank closed default without filling auto', async () => {
    seedLive({ question: 'Backend question?', state: 'idle' });
    interviewEdit.set('My correction');
    const ctx = await mountPanel({});
    try {
      assert.equal(document.querySelector('#interview-question').value, 'My correction');
      const reset = useConversationButton();
      assert.ok(reset, 'Use conversation renders');
      assert.equal(reset.disabled, false);
      reset.click();
      await tick();
      assert.equal(get(interviewEdit), null, 'reset clears store');
      assert.equal(document.querySelector('#interview-question').value, '', 'reset blanks textarea, never fills auto');
      assert.equal(document.querySelector('details.manual-block').open, false, 'reset returns to closed default');
      assert.equal(getButton().disabled, false, 'speech still enables Get after reset');
    } finally {
      await teardown(ctx);
    }
  });

  test('manual survives new speech, closing, and remount', async () => {
    seedLive({ question: 'First?' });
    interviewEdit.set('My correction');
    const ctx = await mountPanel({});
    try {
      const details = document.querySelector('details.manual-block');
      assert.equal(details.open, true);
      details.open = false;
      details.dispatchEvent(new Event('toggle', { bubbles: true }));
      await tick();
      assert.equal(get(interviewEdit), 'My correction', 'closing preserves override');
      applyEvent({ kind: 'interview_question', payload: { session_id: 's1', question: 'Second?' } });
      await tick();
      assert.equal(get(interviewEdit), 'My correction', 'new speech preserves manual');
      assert.equal(document.querySelector('#interview-question').value, 'My correction');
    } finally {
      await teardown(ctx);
    }
    seedLive({ question: 'Second?' });
    interviewEdit.set('My correction');
    const ctx2 = await mountPanel({});
    try {
      assert.equal(document.querySelector('#interview-question').value, 'My correction', 'remount restores manual');
      assert.equal(document.querySelector('details.manual-block').open, true);
    } finally {
      await teardown(ctx2);
    }
  });

  test('primary controls live outside the body scroller with a stable ask slot', async () => {
    seedLive({});
    const ctx = await mountPanel({});
    try {
      const controls = document.querySelector('.interview-controls');
      const body = document.querySelector('.interview-body');
      assert.ok(controls, 'controls render');
      assert.ok(body, 'body renders');
      assert.equal(controls.contains(body), false, 'controls are not inside the scroller');
      assert.equal(body.contains(controls), false, 'body does not contain controls');
      assert.ok(controls.contains(getButton()), 'Get lives in controls');
      assert.ok(controls.contains(document.querySelector('details.manual-block')), 'optional editor lives in controls');
      assert.ok(getButton().classList.contains('ask-slot'), 'Get keeps the stable slot');
    } finally {
      await teardown(ctx);
    }
  });

  test('running shows Cancel in the same stable slot', async () => {
    seedLive({ state: 'running', job_id: 'j1' });
    let cancelled = 0;
    api.cancel_interview_answer = async () => {
      cancelled += 1;
      return { ok: true, session: { enabled: true, session_id: 's1', active: true, state: 'idle', job_id: '' } };
    };
    const ctx = await mountPanel({});
    try {
      const cancel = [...document.querySelectorAll('button')].find((b) => b.textContent.includes('Cancel'));
      assert.ok(cancel, 'Cancel renders while running');
      assert.ok(cancel.classList.contains('ask-slot'), 'Cancel shares the stable slot');
      assert.equal(document.querySelector('.interview-controls').contains(cancel), true, 'Cancel stays in controls');
      cancel.click();
      await tick();
      await new Promise((resolve) => setImmediate(resolve));
      assert.equal(cancelled, 1);
    } finally {
      await teardown(ctx);
    }
  });

  test('double press shares one bridge request', async () => {
    seedLive({});
    let calls = 0;
    let finish;
    api.ask_interview_answer = () => {
      calls += 1;
      return new Promise((resolve) => { finish = resolve; });
    };
    const ctx = await mountPanel({});
    try {
      const getBtn = getButton();
      getBtn.click();
      getBtn.click();
      await tick();
      await tick();
      assert.equal(calls, 1, 'double press admits one job');
      finish({ ok: true, session: { enabled: true, session_id: 's1', active: true, state: 'running', job_id: 'j' } });
      await new Promise((resolve) => setImmediate(resolve));
      await tick();
      assert.equal(get(interviewSession).state, 'running');
    } finally {
      await teardown(ctx);
    }
  });

  test('Ctrl+Enter sends but never mid-IME-composition', async () => {
    seedLive({});
    let calls = 0;
    api.ask_interview_answer = async () => {
      calls += 1;
      return { ok: true, session: { enabled: true, session_id: 's1', active: true, state: 'running', job_id: 'j' } };
    };
    const ctx = await mountPanel({});
    try {
      const area = document.querySelector('#interview-question');
      const composing = new KeyboardEvent('keydown', { key: 'Enter', ctrlKey: true, bubbles: true });
      Object.defineProperty(composing, 'isComposing', { value: true });
      area.dispatchEvent(composing);
      await tick();
      assert.equal(calls, 0, 'IME composition must not submit');
      area.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', ctrlKey: true, bubbles: true }));
      await tick();
      await new Promise((resolve) => setImmediate(resolve));
      assert.equal(calls, 1, 'Ctrl+Enter outside composition sends once');
    } finally {
      await teardown(ctx);
    }
  });

  test('read-only history renders suggestions without a composer', async () => {
    interviewSession.set({
      ...emptySession(),
      enabled: true,
      session_id: 's1',
      active: false,
      state: 'ready',
      draft: { answer: 'Spoken line.', details: 'Example detail.' },
      history: [{
        id: 'h1', question: 'How did you test the API?',
        answer: 'Spoken line.', details: 'Example detail.',
        model: 'm', model_name: 'M',
      }],
    });
    recState.set('idle');
    const ctx = await mountPanel({ readonly: true });
    try {
      assert.equal(document.querySelector('#interview-question'), null, 'no composer in read-only mode');
      assert.match(document.body.textContent, /How did you test the API\?/);
      assert.match(document.body.textContent, /Spoken line\./);
      assert.match(document.body.textContent, /Previous suggestions/);
    } finally {
      await teardown(ctx);
    }
  });

  test('provider errors keep Retry with a blank optional editor', async () => {
    seedLive({ state: 'error', error: { key: 'error.interviewProviderError', params: {} } });
    const ctx = await mountPanel({});
    try {
      assert.match(document.body.textContent, /Could not get a suggestion/);
      assert.ok(
        [...document.querySelectorAll('button')].some((b) => b.textContent.includes('Retry')),
        'Retry reuses the frozen snapshot',
      );
      assert.equal(
        document.querySelector('#interview-question').value,
        '',
        'failure never fills the optional editor',
      );
      assert.match(
        document.querySelector('.job-label')?.textContent || document.body.textContent,
        /How did you test the API\?|Could not get/,
        'frozen context stays reachable',
      );
    } finally {
      await teardown(ctx);
    }
  });

  test('ordinary live Q&A hides only in the interview scenario', async () => {
    const { readFile } = await import('node:fs/promises');
    const src = await readFile(
      new URL('../src/components/LivePanel.svelte', import.meta.url),
      'utf8',
    );
    assert.match(src, /ordinaryQa = !\$interviewSession\.enabled/);
    assert.match(src, /\{#if ordinaryQa && \(\$liveQuestionHistory\.length/);
    assert.match(src, /\{#if ordinaryQa\}\s*\n\s*<footer class="qa-composer-wrap">/);
  });

  test('malformed duplicate history ids render without crashing', async () => {
    interviewSession.set({
      ...emptySession(),
      enabled: true,
      session_id: 's1',
      active: false,
      state: 'ready',
      draft: { answer: 'A', details: '' },
      history: [
        { id: 'dup', question: 'Q1 first', answer: 'A1' },
        { id: 'dup', question: 'Q2 second', answer: 'A2' },
        { question: 'Q3 no id', answer: 'A3' },
      ],
    });
    recState.set('idle');
    liveTranscript.set([]);
    const ctx = await mountPanel({ readonly: true });
    try {
      assert.match(document.body.textContent, /Q1 first/);
      assert.match(document.body.textContent, /Q2 second/);
      assert.match(document.body.textContent, /Q3 no id/);
    } finally {
      await teardown(ctx);
    }
  });
});


describe('Preparation sections, the experience rule and the check', () => {
  async function openDialog() {
    const ctx = await mountSetup();
    document.querySelector('.prepare').click();
    await settle();
    return ctx;
  }

  function strip(section) {
    return document.querySelector(`.nav-strip[data-prep-section="${section}"]`);
  }

  function segButton(label) {
    return [...document.querySelectorAll('.seg-control button')]
      .find((button) => button.textContent.trim() === label);
  }

  test('sections switch without losing the draft and Save sends every field', async () => {
    interviewSession.set({ ...emptySession(), enabled: false });
    store.settings.update((value) => ({ ...value, interview_profile: emptyProfile() }));
    const saved = [];
    api.set_interview_profile = async (profile, enabled) => {
      saved.push(profile);
      return { ok: true, profile, session: { ...emptySession(), enabled, profile } };
    };
    const ctx = await openDialog();
    try {
      assert.deepEqual(
        [...document.querySelectorAll('.nav-strip')].map((item) => item.dataset.prepSection),
        ['cv', 'vacancy', 'knowledge', 'prompts', 'rules', 'language', 'providers', 'check'],
        'no answer-style section; the check comes last',
      );
      assert.equal(strip('knowledge').textContent.trim(), 'Knowledge base');
      assert.equal(strip('knowledge').querySelector('.lamp.ok, .lamp.warn'), null, 'no folder, no lamp colour');
      assert.equal(strip('check').querySelector('.lamp'), null, 'the check is an action: an icon, no lamp');
      assert.ok(strip('check').classList.contains('action'));
      assert.ok(strip('cv').querySelector('.lamp.warn'), 'an empty resume asks to be filled');
      assert.doesNotMatch(document.querySelector('#interview-cv').closest('.pane').textContent, /Optional/);
      assert.equal(document.querySelector('.knowledge-block').closest('.pane').hidden, true, 'the base has its own pane');
      assert.equal(document.querySelector('#interview-style'), null);
      assert.ok(strip('cv').classList.contains('active'), 'resume opens first');
      strip('vacancy').click();
      await tick();
      assert.ok(strip('vacancy').classList.contains('active'));
      assert.equal(document.querySelector('#interview-cv').closest('.pane').hidden, true, 'other panes stay mounted but hidden');
      writeField('#interview-position', 'Senior QA at Northwind. Requirements: Java.');
      strip('rules').click();
      await tick();
      assert.equal(segButton('Say how I do it').getAttribute('aria-pressed'), 'true', 'the honest rule is the default');
      segButton('Answer as my own experience').click();
      await tick();
      assert.equal(segButton('Answer as my own experience').getAttribute('aria-pressed'), 'true');
      assert.match(document.querySelector('.gap-rule .hint').textContent, /follow-up questions/);
      assert.ok(
        document.querySelector('#interview-instructions').compareDocumentPosition(document.querySelector('.gap-rule'))
          & Node.DOCUMENT_POSITION_FOLLOWING,
        'the rules field comes first, the experience choice below it',
      );
      assert.equal(document.querySelector('#interview-gap-label').tagName, 'H3', 'a plain heading, not a caps label');
      writeField('#interview-instructions', 'No client names.');
      strip('language').click();
      await tick();
      segButton('B1').click();
      await tick();
      document.querySelector('.prep-save').click();
      await settle();
      assert.equal(saved.length, 1);
      assert.equal(saved[0].position, 'Senior QA at Northwind. Requirements: Java.');
      assert.equal(saved[0].experience_gap, 'own');
      assert.equal(saved[0].instructions, 'No client names.');
      assert.equal(saved[0].style, '');
      assert.equal(saved[0].english_level, 'b1');
    } finally { await teardown(ctx); }
  });

  test('an invalid field opens its section instead of failing invisibly', async () => {
    store.settings.update((value) => ({ ...value, interview_profile: emptyProfile() }));
    let calls = 0;
    api.set_interview_profile = async () => { calls += 1; return { ok: true }; };
    const ctx = await openDialog();
    try {
      writeField('#interview-instructions', 'r'.repeat(10001));
      assert.ok(strip('cv').classList.contains('active'));
      document.querySelector('.prep-save').click();
      await settle();
      assert.equal(calls, 0, 'nothing is sent');
      assert.ok(strip('rules').classList.contains('active'), 'the rules section opens');
      assert.ok(strip('rules').querySelector('.lamp.danger'), 'its lamp shows the error');
      assert.match(document.body.textContent, /Personal rules are too long/);
    } finally { await teardown(ctx); }
  });

  test('the check answers sample questions with the unsaved draft', async () => {
    store.settings.update((value) => ({ ...value, interview_profile: emptyProfile() }));
    let saves = 0;
    api.set_interview_profile = async () => { saves += 1; return { ok: true }; };
    const asked = [];
    api.check_interview_preparation = async (profile, formats, question) => {
      asked.push({ profile, formats, question });
      return {
        ok: true, question, kb_files: ['team.md'],
        quick: { answer: 'We are **ten people**.', details: '', seconds: 1.2, model: 'Quick model' },
        full: asked.length === 1
          ? { answer: 'Two of us are QA engineers.', details: '', seconds: 2.5, model: 'Full model', continues: true }
          : { answer: '', details: '', seconds: 0.9, model: 'Full model', continues: true },
      };
    };
    const ctx = await openDialog();
    try {
      writeField('#interview-cv', 'Unsaved resume text');
      strip('check').click();
      await tick();
      const questions = document.querySelector('#interview-check-questions');
      assert.match(questions.value, /^Tell me about yourself\./, 'sample questions are offered');
      writeField('#interview-check-questions', '');
      document.querySelector('.check .run').click();
      await settle();
      assert.equal(asked.length, 0);
      assert.match(document.querySelector('#interview-check-problem').textContent, /at least one question/);

      writeField('#interview-check-questions', 'How big is your team?\n\nScrum or Kanban?');
      document.querySelector('.check .run').click();
      await settle();
      await settle();
      assert.deepEqual(asked.map((item) => item.question), ['How big is your team?', 'Scrum or Kanban?']);
      assert.equal(asked[0].profile.cv_text, 'Unsaved resume text');
      assert.equal(typeof asked[0].profile.format_texts.quick_core, 'string');
      const cards = [...document.querySelectorAll('.check .result')];
      assert.equal(cards.length, 2);
      assert.equal(cards[0].querySelector('.question').textContent, 'How big is your team?');
      assert.equal(cards[0].querySelector('.answer strong').textContent, 'ten people');
      assert.match(cards[0].textContent, /Quick · 4 words · 1\.2 s · Quick model/);
      assert.match(cards[0].textContent, /Full after Quick · 6 words · 2\.5 s · Full model/);
      assert.equal(document.querySelector('[role="dialog"]').classList.contains('modal-xxl'), true);
      assert.match(document.querySelector('.check .results').getAttribute('style'), /--check-answer-width: 310px/);
      assert.equal(document.querySelectorAll('.check [data-check-run="previous"]').length, 0, 'nothing to compare yet');
      assert.match(cards[0].textContent, /Two of us are QA engineers\./);
      assert.match(cards[0].textContent, /Knowledge files: team\.md/);
      assert.match(cards[1].textContent, /Full added nothing/);

      // A second check keeps the answers it replaces beside the new ones.
      writeField('#interview-check-questions', 'How big is your team?');
      document.querySelector('.check .run').click();
      await settle();
      await settle();
      const again = [...document.querySelectorAll('.check .result')];
      assert.equal(again.length, 1);
      const [now, before] = again[0].querySelectorAll('[data-check-run]');
      assert.match(now.textContent, /^\s*Now/);
      assert.match(now.textContent, /Full added nothing/, 'the new run');
      assert.match(before.textContent, /^\s*Previous run/);
      assert.match(before.textContent, /Two of us are QA engineers\./, 'the run before it');
      assert.equal(saves, 0, 'checking saves nothing');
    } finally { await teardown(ctx); }
  });

  test('one Save writes the edited providers with the rest of the preparation', async () => {
    store.settings.update((value) => ({ ...value, interview_profile: emptyProfile() }));
    const order = [];
    let refuse = true;
    api.set_interview_tier = async (...args) => {
      order.push(['tier', ...args]);
      return refuse
        ? { ok: false, error: { key: 'warn.settingsSaveFailed', params: {} } }
        : { ok: true, tier: args[0] };
    };
    api.set_interview_profile = async (profile, enabled) => {
      order.push(['profile']);
      return { ok: true, profile, session: { ...emptySession(), enabled, profile } };
    };
    const asked = [];
    api.check_interview_preparation = async (profile, formats, question, routes) => {
      asked.push(routes);
      return { ok: true, question, kb_files: [], quick: { answer: 'A', seconds: 1, model: 'M' }, full: null };
    };
    const quickModel = 'input[aria-label="Quick: Primary model"]';
    const ctx = await openDialog();
    try {
      strip('providers').click();
      await tick();
      const pane = document.querySelector('.prep-routes');
      assert.equal(
        [...pane.querySelectorAll('button')].some((button) => /^Save /.test(button.textContent.trim())), false,
        'no Save button per tier',
      );
      assert.match(pane.textContent, /saved with the rest of the preparation/);
      writeField(quickModel, 'my/quick-model');
      await tick();

      // The check answers with the providers on screen, before any save.
      strip('check').click();
      await tick();
      writeField('#interview-check-questions', 'Q?');
      document.querySelector('.check .run').click();
      await settle();
      await settle();
      assert.equal(asked.length, 1);
      assert.equal(asked[0].quick.model, 'my/quick-model');
      assert.equal(typeof asked[0].full.provider, 'string');
      assert.equal(order.length, 0, 'the check saves nothing');

      // A refused provider keeps the dialog open on its section; nothing else is written.
      document.querySelector('.prep-save').click();
      await settle();
      assert.deepEqual(order.map((item) => item[0]), ['tier']);
      assert.equal(order[0][1], 'quick');
      assert.equal(order[0][3], 'my/quick-model');
      assert.ok(strip('providers').classList.contains('active'));
      assert.match(document.querySelector('.prep-routes').textContent, /Could not save settings|settings/i);
      assert.ok(document.querySelector('[role="dialog"]'), 'the dialog stays open');

      // The unsaved provider edit outlives the dialog, like the rest of the draft.
      document.querySelector('.headless-close').click();
      await settle();
      assert.equal(document.querySelector('[role="dialog"]'), null);
      document.querySelector('.prepare').click();
      await settle();
      strip('providers').click();
      await tick();
      assert.equal(document.querySelector(quickModel).value, 'my/quick-model');
      refuse = false;
      order.length = 0;
      document.querySelector('.prep-save').click();
      await settle();
      assert.deepEqual(order.map((item) => item[0]), ['tier', 'profile'], 'only the edited tier, then the profile');
      assert.equal(document.querySelector('[role="dialog"]'), null, 'saved and closed');
    } finally { await teardown(ctx); }
  });

  test('a failed check shows the reason and stops', async () => {
    store.settings.update((value) => ({ ...value, interview_profile: emptyProfile() }));
    let calls = 0;
    api.check_interview_preparation = async () => {
      calls += 1;
      return { ok: false, error: { key: 'error.interviewCheckBusy', params: {} } };
    };
    const ctx = await openDialog();
    try {
      strip('check').click();
      await tick();
      document.querySelector('.check .run').click();
      await settle();
      await settle();
      assert.equal(calls, 1, 'the other questions are not sent');
      const cards = [...document.querySelectorAll('.check .result')];
      assert.equal(cards.length, 1);
      assert.match(cards[0].textContent, /A check is already running/);
    } finally { await teardown(ctx); }
  });
});

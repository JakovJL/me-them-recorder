import { test } from 'node:test';
import assert from 'node:assert/strict';
import { setupPywebviewMock } from './helpers.mjs';

setupPywebviewMock();

const store = await import('../src/lib/store.js');
const { emptySession } = await import('../src/lib/interview.js');
const { setupJsdom, loadComponents } = await import('./svelte-components.mjs');
const { mount, unmount, tick } = await import('./svelte-client.mjs');

const COMPONENTS = [
  'components/Recorder.svelte', 'components/MeetAutoCard.svelte',
  'components/RecordReadiness.svelte',
  'components/KnownNameInput.svelte',
  'components/ConversationDisc.svelte', 'components/TranscriptionProgress.svelte',
  'components/ProgressBar.svelte',
  'components/LivePanel.svelte',
  'components/InterviewSetup.svelte', 'components/InterviewProfileSwitcher.svelte', 'components/InterviewCheck.svelte', 'components/InterviewPrompts.svelte',
  'components/InterviewKnowledge.svelte',
  'components/GhostSettings.svelte',
  'components/InterviewPanel.svelte', 'components/AnswerText.svelte',
  'components/Dropdown.svelte',
  'components/Expandable.svelte',
  'components/GlossaryCounter.svelte',
  'components/GlossaryHubDialog.svelte',
    'components/GlossaryBudget.svelte',
  'components/GlossaryEditor.svelte',
  'components/GlossaryExternalDraftDialog.svelte',
  'components/TemplatePickerDialog.svelte',
  'components/Dialog.svelte',
];

test('the interview card lives only in Interview mode', async () => {
  const api = window.pywebview.api;
  const dom = setupJsdom();
  window.pywebview = { api };
  // jsdom's pretendToBeVisual drives rAF with timers; the Recorder loop is not
  // under test here, and a parked frame map keeps the process from lingering.
  const frames = new Map();
  let nextFrame = 0;
  const originalRaf = globalThis.requestAnimationFrame;
  const originalCaf = globalThis.cancelAnimationFrame;
  globalThis.requestAnimationFrame = (callback) => {
    frames.set(++nextFrame, callback);
    return nextFrame;
  };
  globalThis.cancelAnimationFrame = (id) => frames.delete(id);
  const { Recorder } = await loadComponents(COMPONENTS);
  store.resetRecordingUi();
  store.modelDownload.set(null);
  store.batch.update((value) => ({ ...value, state: 'idle' }));
  store.settings.update((state) => ({
    ...state, mode: 'call', engine: 'nemotron', live_transcription: true,
  }));
  store.interviewSession.set({ ...emptySession(), enabled: true });
  const instance = mount(Recorder, { target: document.body });
  await tick();
  try {
    assert.equal(document.querySelector('.interview-setup'), null, 'Call has no interview card');
    store.settings.update((state) => ({ ...state, mode: 'interview' }));
    await tick();
    assert.ok(document.querySelector('.interview-setup'), 'Interview shows its card');
    assert.equal(document.querySelector('.scenario-row input'), null, 'the card has no scenario checkbox');
    assert.ok(document.querySelector('.interview-setup button.prepare'), 'preparation stays reachable');
    store.settings.update((state) => ({ ...state, mode: 'room' }));
    await tick();
    assert.equal(document.querySelector('.interview-setup'), null, 'Room has no interview card');
  } finally {
    await unmount(instance);
    globalThis.requestAnimationFrame = originalRaf;
    globalThis.cancelAnimationFrame = originalCaf;
    store.resetRecordingUi();
    dom.window.close();
    globalThis.window = { pywebview: { api } };
  }
});

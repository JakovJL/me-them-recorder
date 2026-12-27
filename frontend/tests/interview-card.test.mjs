import { after, test } from 'node:test';
import assert from 'node:assert/strict';
import { get } from 'svelte/store';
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
  'components/GhostSettings.svelte', 'components/HotkeyInput.svelte',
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

// One jsdom window for the whole file: Svelte caches the window it first
// mounts into, so a second window would break the next mount.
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

after(() => {
  globalThis.requestAnimationFrame = originalRaf;
  globalThis.cancelAnimationFrame = originalCaf;
  dom.window.close();
  globalThis.window = { pywebview: { api } };
});

async function withRecorder(mode, session, body) {
  store.resetRecordingUi();
  store.modelDownload.set(null);
  store.batch.update((value) => ({ ...value, state: 'idle' }));
  store.settings.update((state) => ({
    ...state, mode, engine: 'nemotron', live_transcription: true,
  }));
  store.interviewSession.set(session);
  const instance = mount(Recorder, { target: document.body });
  await tick();
  try {
    await body();
  } finally {
    await unmount(instance);
    frames.clear();
    store.resetRecordingUi();
    store.recordTabDismissedInterview.set(null);
  }
}

test('leaving Ghost after Stop returns to a clean Record tab (BUG-027)', async () => {
  const ghost = await import('../src/lib/ghost.js');
  const finished = {
    ...emptySession(), enabled: true, session_id: 'meeting_1', state: 'ready',
    history: [{ id: 'h1', question: 'Q?', answer: 'Quick answer' }],
  };
  await withRecorder('interview', finished, async () => {
    const rail = () => document.querySelector('.interview-rail');
    assert.ok(rail(), 'a finished session shows before Ghost is involved');
    ghost.applyGhostState({ enabled: true });
    ghost.applyGhostState({ enabled: false });
    await tick();
    assert.equal(rail(), null, 'Stop, then Exit Ghost: the Record tab is clean');
    assert.equal(get(store.interviewSession).history.length, 1, 'the answers stay for the meeting');

    store.interviewSession.update((session) => ({ ...session, save_error: { key: 'error.interviewSaveFailed' } }));
    await tick();
    assert.ok(rail(), 'a failed save of the answers stays in sight');

    store.interviewSession.set({ ...emptySession(), enabled: true, session_id: 'meeting_2', active: true });
    await tick();
    assert.ok(rail(), 'the next recording shows its panel as usual');
  });
});

test('the interview card lives only in Interview mode', async () => {
  await withRecorder('call', { ...emptySession(), enabled: true }, async () => {
    assert.equal(document.querySelector('.interview-setup'), null, 'Call has no interview card');
    store.settings.update((state) => ({ ...state, mode: 'interview' }));
    await tick();
    assert.ok(document.querySelector('.interview-setup'), 'Interview shows its card');
    assert.equal(document.querySelector('.scenario-row input'), null, 'the card has no scenario checkbox');
    assert.ok(document.querySelector('.interview-setup button.prepare'), 'preparation stays reachable');
    store.settings.update((state) => ({ ...state, mode: 'room' }));
    await tick();
    assert.equal(document.querySelector('.interview-setup'), null, 'Room has no interview card');
  });
});

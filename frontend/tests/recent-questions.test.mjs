// Recent-questions suggestions: the ask bridge answers with the freshly
// updated ring (the backend's sidecar file is the single source of truth),
// the settings store folds it in, and QuestionsView shows the user's own
// questions instead of the stock prompts — only in the fully clean empty
// state; a conversation never grows suggestion rows.
import { test, describe, before } from 'node:test';
import assert from 'node:assert/strict';
import { get } from 'svelte/store';
import { setupPywebviewMock } from './helpers.mjs';

setupPywebviewMock({
  ask_transcript: async (question) => ({
    ok: true,
    recent_questions: [question, 'Первый вопрос?'],
  }),
});

const {
  settings, questionHistory, questionState, questionAnswerSeen, meetingTab, view,
  analysisState, analysisJobRunning, analysisProgress, questionProgress,
} = await import('../src/lib/store.js');
const { askQuestion } = await import('../src/lib/recorder.js');
const { applyEvent } = await import('../src/lib/bridge.js');
const { setupJsdom, loadComponents } = await import('./svelte-components.mjs');
const { mount, unmount, tick } = await import('./svelte-client.mjs');

// Like recorder.test.mjs: capture the mocked api, let setupJsdom install the
// real jsdom window, then re-attach the mock so bridge calls land there.
const api = globalThis.window.pywebview.api;
setupJsdom();
window.pywebview = { api };

let components;
before(async () => {
  components = await loadComponents([
    'components/QuestionsView.svelte',
    'components/EmptyState.svelte',
    'components/Expandable.svelte',
    'components/RightSidebar.svelte',
    'components/AudioPlayer.svelte',
  ]);
});

describe('recent questions', () => {
  test('askQuestion folds the returned ring into the settings store', async () => {
    await askQuestion('Второй вопрос?');
    assert.deepEqual(get(settings).recent_questions, [
      'Второй вопрос?', 'Первый вопрос?',
    ]);
  });

  test('empty state shows recent questions instead of stock suggestions', async () => {
    settings.update((s) => ({ ...s, recent_questions: ['Когда релиз?', 'Кто виноват?'] }));
    questionHistory.set([]);
    const instance = mount(components.QuestionsView, { target: document.body });
    try {
      await tick();
      const chips = [...document.querySelectorAll('.suggestions .recent')];
      assert.deepEqual(chips.map((c) => c.textContent.trim()), [
        'Когда релиз?', 'Кто виноват?',
      ]);
      assert.equal(
        document.querySelectorAll('.suggestions button').length, 2,
        'stock suggestions stay hidden while recents exist'
      );

      chips[1].click();
      await tick();
      assert.equal(
        document.querySelector('.composer textarea').value, 'Кто виноват?',
        'clicking a recent question fills the composer'
      );
    } finally {
      unmount(instance);
    }
  });

  test('conversation mode stays clean: no suggestion row above the composer', async () => {
    settings.update((s) => ({
      ...s,
      recent_questions: ['Один?', 'Два?', 'Три?', 'Четыре?'],
    }));
    questionHistory.set([{ question: 'Два?', answer: { answer: 'Да' } }]);
    const instance = mount(components.QuestionsView, { target: document.body });
    try {
      await tick();
      // The empty state stays in the DOM inside a collapsed (inert, 0-height)
      // Expandable; what must not appear is an OPEN suggestion block or the
      // (removed) compact row above the composer.
      assert.equal(document.querySelectorAll('.recent-row').length, 0);
      assert.equal(
        document.querySelectorAll('.expandable.open').length, 0,
        'recents only ever show in the fully clean empty state'
      );
    } finally {
      unmount(instance);
      questionHistory.set([]);
    }
  });

  test('no recents falls back to the stock suggestions', async () => {
    settings.update((s) => ({ ...s, recent_questions: [] }));
    questionHistory.set([]);
    const instance = mount(components.QuestionsView, { target: document.body });
    try {
      await tick();
      assert.equal(document.querySelectorAll('.suggestions .recent').length, 0);
      assert.equal(document.querySelectorAll('.suggestions button').length, 3);
    } finally {
      unmount(instance);
    }
  });

  test('the composer asks while a summary runs', async () => {
    analysisState.set('running');
    questionState.set('idle');
    questionHistory.set([]);
    const calls = [];
    const original = api.ask_transcript;
    api.ask_transcript = async (question) => {
      calls.push(question);
      return { ok: true, recent_questions: [question] };
    };
    const instance = mount(components.QuestionsView, { target: document.body });
    try {
      await tick();
      const textarea = document.querySelector('.composer textarea');
      assert.equal(textarea.disabled, false,
        'a running summary no longer freezes the composer');
      const send = document.querySelector('.composer .send');
      assert.equal(send.disabled, true, 'nothing to send yet');
      textarea.value = 'Что решили по срокам?';
      textarea.dispatchEvent(new window.Event('input', { bubbles: true }));
      await tick();
      assert.equal(send.disabled, false);
      send.click();
      await tick();
      assert.deepEqual(calls, ['Что решили по срокам?']);
    } finally {
      api.ask_transcript = original;
      unmount(instance);
      analysisState.set('idle');
    }
  });
});

describe('sidebar question plate', () => {
  test('a running question marks the answer unseen', () => {
    questionAnswerSeen.set(true);
    applyEvent({ kind: 'question_state', payload: 'running' });
    assert.equal(get(questionAnswerSeen), false);
    applyEvent({ kind: 'question_state', payload: 'idle' });
  });

  function mountSidebar() {
    return mount(components.RightSidebar, { target: document.body });
  }

  test('running: plate hides on the Questions tab, shows elsewhere', async () => {
    applyEvent({ kind: 'question_state', payload: 'running' });
    view.set('transcript');
    meetingTab.set('questions');
    const instance = mountSidebar();
    try {
      await tick();
      assert.equal(document.querySelectorAll('.background-job').length, 0,
        'the running plate is redundant while the Questions tab is open');
      meetingTab.set('summary');
      await tick();
      assert.equal(document.querySelectorAll('.background-job').length, 1);
      // Leaving the meeting through the nav keeps meetingTab at 'questions' —
      // the recorder view must still count as "away from the tab".
      view.set('recorder');
      meetingTab.set('questions');
      await tick();
      assert.equal(document.querySelectorAll('.background-job').length, 1,
        'the nav switch to the recorder leaves the Questions tab unseen');
    } finally {
      unmount(instance);
      applyEvent({ kind: 'question_state', payload: 'idle' });
    }
  });

  test('running summary: plate hides on the Summary tab, shows elsewhere', async () => {
    applyEvent({ kind: 'analysis_state', payload: 'running' });
    view.set('transcript');
    meetingTab.set('summary');
    const instance = mountSidebar();
    try {
      await tick();
      assert.equal(document.querySelectorAll('.background-job').length, 0,
        'the workspace phase card already narrates the run on its own tab');
      meetingTab.set('questions');
      await tick();
      assert.equal(document.querySelectorAll('.background-job').length, 1);
      // Leaving through the nav (recorder) counts as away from the Summary
      // tab even though meetingTab still points at it.
      view.set('recorder');
      meetingTab.set('summary');
      await tick();
      assert.equal(document.querySelectorAll('.background-job').length, 1,
        'the recorder view must still show the running-summary plate');
    } finally {
      unmount(instance);
      applyEvent({ kind: 'analysis_state', payload: 'idle' });
    }
  });

  test('running summary plate: no spinner, determinate bar with percent', async () => {
    applyEvent({ kind: 'analysis_state', payload: 'running' });
    analysisProgress.set([3, 8]);
    view.set('transcript');
    meetingTab.set('questions');
    const instance = mountSidebar();
    try {
      await tick();
      const chip = document.querySelector('.background-job');
      assert.ok(chip, 'the running-summary plate is visible away from its tab');
      assert.equal(chip.querySelectorAll('svg').length, 0,
        'the plate carries no spinner icon — the bar is the only signal');
      const bar = chip.querySelector('.progress');
      assert.ok(bar, 'the bar is always present');
      assert.equal(bar.classList.contains('indeterminate'), false,
        'a known ratio renders the determinate bar');
      assert.equal(bar.querySelector('.progress-fill').style.width, '38%');
      assert.match(chip.textContent, /· 38%/,
        'the percent stays in the text for a11y');
    } finally {
      unmount(instance);
      applyEvent({ kind: 'analysis_state', payload: 'idle' });
      analysisProgress.set([0, 0]);
    }
  });

  test('running question plate: no spinner, indeterminate bar without percent', async () => {
    applyEvent({ kind: 'question_state', payload: 'running' });
    questionProgress.set([0, 0]);
    view.set('transcript');
    meetingTab.set('summary');
    const instance = mountSidebar();
    try {
      await tick();
      const chip = document.querySelector('.background-job');
      assert.ok(chip, 'the running-question plate is visible away from its tab');
      assert.equal(chip.querySelectorAll('svg').length, 0,
        'the plate carries no spinner icon');
      const bar = chip.querySelector('.progress');
      assert.ok(bar, 'the bar is always present');
      assert.equal(bar.classList.contains('indeterminate'), true,
        'an unknown total renders the shimmer bar');
      assert.doesNotMatch(chip.textContent, /%/,
        'no percent text while the ratio is unknown');
    } finally {
      unmount(instance);
      applyEvent({ kind: 'question_state', payload: 'idle' });
      questionProgress.set([0, 0]);
    }
  });

  test('a background job for another meeting keeps the plate on the Summary tab', async () => {
    // The reported hole: load_meeting re-points analysis_state at the opened
    // meeting, so neither the phase card nor the chip showed the still-running
    // background summary. The `analysis_job` signal must keep it visible.
    analysisState.set('ready');
    applyEvent({ kind: 'analysis_job', payload: true });
    view.set('transcript');
    meetingTab.set('summary');
    const instance = mountSidebar();
    try {
      await tick();
      assert.equal(document.querySelectorAll('.background-job').length, 1,
        'no phase card here (workspace is ready) — the chip is the narration');
      applyEvent({ kind: 'analysis_job', payload: false });
      await tick();
      assert.equal(document.querySelectorAll('.background-job').length, 0,
        'the chip retires with the job');
    } finally {
      unmount(instance);
      analysisState.set('idle');
    }
  });

  test('ready away: the plate announces and jumps to the Questions tab', async () => {
    // The exact reported flow: the ask auto-selects the Questions tab, the
    // user navigates to the recorder, and the answer lands while they are
    // away from the workspace.
    applyEvent({ kind: 'question_state', payload: 'running' });
    applyEvent({ kind: 'question_state', payload: 'ready' });
    questionHistory.set([{ question: 'Q?', answer: { answer: 'A' } }]);
    view.set('recorder');
    meetingTab.set('questions');
    const instance = mountSidebar();
    try {
      await tick();
      assert.equal(get(questionState), 'ready');
      const ready = document.querySelector('button.background-job.answer-ready');
      assert.ok(ready, 'the ready plate is a clickable announcement');
      ready.click();
      await tick();
      assert.equal(get(view), 'transcript', 'clicking reopens the meeting');
      assert.equal(get(meetingTab), 'questions', 'clicking jumps to Questions');
      assert.equal(get(questionAnswerSeen), true);
      assert.equal(document.querySelectorAll('.background-job').length, 0,
        'the plate retires once the answer has been seen');
    } finally {
      unmount(instance);
      questionHistory.set([]);
      applyEvent({ kind: 'question_state', payload: 'idle' });
      questionAnswerSeen.set(true);
      view.set('recorder');
    }
  });
});

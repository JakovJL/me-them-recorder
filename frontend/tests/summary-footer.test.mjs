// Summary footer: which Custom API profile produced this summary.
//
// The bridge records `profile_name` with the result — the profile that was
// active when the run was admitted, not whichever one is active later — because
// endpoint, model, and key all live per profile. Analyses saved before profiles
// existed carry no name and must render exactly as before (model line only).
import { test, describe, before, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import { mount, unmount, tick } from './svelte-client.mjs';
import { setupJsdom, loadComponents } from './svelte-components.mjs';
import { translate } from '../src/lib/i18n/index.js';

const dom = setupJsdom();

dom.window.pywebview = {
  api: new Proxy({}, { get: () => async () => ({ ok: true }) }),
};

const {
  analysis, analysisState, analysisError, analysisPhase, analysisProgress,
  analysisSaved, questionState,
  settings, transcript, transcriptDraft, settingsOpen,
} = await import('../src/lib/store.js');

let components;
before(async () => {
  components = await loadComponents([
    'components/SummaryView.svelte',
    'components/SummaryProgress.svelte',
    'components/ProgressBar.svelte',
    'components/EmptyState.svelte',
    'components/Expandable.svelte',
  ]);
});

const RESULT = {
  summary: 'The team agreed on the release plan.',
  decisions: [],
  tasks: [],
  questions: [],
  chapters: [],
  model: 'qwen3:8b',
  model_name: 'Qwen3 8B',
  parts: 1,
};

beforeEach(() => {
  settings.update((s) => ({ ...s, ui_language: 'en', analysis_reasoning: true }));
  analysisError.set('');
  analysisPhase.set(null);
  analysisProgress.set([0, 0]);
  settingsOpen.set(false);
});

function render() {
  const instance = mount(components.SummaryView, { target: document.body, props: {} });
  return instance;
}

function unmountAll(instance) {
  unmount(instance);
  document.body.innerHTML = '';
}

async function settle() {
  for (let i = 0; i < 3; i += 1) {
    await tick();
    await new Promise((resolve) => setTimeout(resolve, 0));
  }
}

describe('the summary footer names the profile that ran it', () => {
  test('a custom run labels the chip with the recorded profile name', async () => {
    analysis.set({ ...RESULT, provider: 'custom', profile_name: 'Local GPU' });
    analysisState.set('ready');
    const instance = render();
    try {
      await settle();
      const chip = document.querySelector('.profile-chip');
      assert.ok(chip, 'the footer offers a profile chip');
      assert.equal(
        chip.textContent.trim(),
        translate('en', 'summary.profile', { name: 'Local GPU' }),
      );
      // The model line keeps its place next to the chip.
      assert.equal(
        document.querySelector('footer.model').textContent.includes(
          translate('en', 'summary.model', {
            model: 'Qwen3 8B', parts: 1, usage: '',
          }),
        ),
        true,
      );
    } finally {
      unmountAll(instance);
    }
  });

  test('no recorded profile means no chip (old saved analyses)', async () => {
    analysis.set({ ...RESULT, provider: 'openrouter' });
    analysisState.set('ready');
    const instance = render();
    try {
      await settle();
      assert.equal(document.querySelector('.profile-chip'), null);
      assert.equal(document.querySelector('footer.model') !== null, true);
    } finally {
      unmountAll(instance);
    }
  });
});

describe('a running question does not freeze the summary view', () => {
  test('refresh and save stay enabled while a question runs', async () => {
    analysis.set({ ...RESULT, provider: 'openrouter' });
    analysisState.set('ready');
    analysisSaved.set(false);
    questionState.set('running');
    const instance = render();
    try {
      await settle();
      const buttons = [...document.querySelectorAll('.actions button')];
      assert.equal(buttons.length, 3);
      assert.ok(buttons.every((button) => !button.disabled),
        'refresh and save stay available during a parallel question');
    } finally {
      unmountAll(instance);
      questionState.set('idle');
    }
  });

  test('the create button is available while a question runs', async () => {
    analysis.set(null);
    analysisState.set('idle');
    questionState.set('running');
    const instance = render();
    try {
      await settle();
      const create = document.querySelector('.create');
      assert.ok(create, 'the empty-state create button renders');
      assert.equal(create.disabled, false,
        'a running question no longer blocks starting a summary');
    } finally {
      unmountAll(instance);
      questionState.set('idle');
    }
  });
});

describe('the live card survives a remount', () => {
  test('the clock resumes from the recorded phase start', async () => {
    analysis.set(null);
    analysisState.set('running');
    analysisPhase.set({
      parts: 2, phase: 'reason', part: 1, tail: '', written: 0,
      startedAt: Date.now() - 65000,
    });
    const instance = render();
    try {
      await settle();
      const clock = document.querySelector('.clock');
      assert.ok(clock, 'the live card renders a clock');
      assert.match(clock.textContent, /^01:0\d\.\d$/,
        `the clock resumes from the stored origin, got ${clock.textContent}`);
    } finally {
      unmountAll(instance);
      analysisState.set('idle');
      analysisPhase.set(null);
    }
  });
});

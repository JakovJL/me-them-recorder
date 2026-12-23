// Summary footer: which Custom API profile produced this summary.
//
// The bridge records `profile_name` with the result — the profile that was
// active when the run was admitted, not whichever one is active later — because
// endpoint, model, and key all live per profile. Analyses saved before profiles
// existed carry no name and must render exactly as before (model line only).
import { test, describe, before, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import { get } from 'svelte/store';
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
  settings, transcript, transcriptDraft, settingsOpen, toasts, keyPresence,
} = await import('../src/lib/store.js');
const { meetingTitle } = await import('../src/lib/store.js');
const { confirmRequest, resolveConfirm } = await import('../src/lib/confirm.js');

let components;
before(async () => {
  components = await loadComponents([
    'components/SummaryView.svelte',
    'components/ProviderKeyPrompt.svelte',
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
      // Customize, reasoning, refresh, copy, save — one compact toolbar.
      assert.equal(buttons.length, 5);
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
    keyPresence.set({ groq: false, openrouter: true, cerebras: false, hf: false });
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

  test('a provider without its key asks for it before Create is pressed', async () => {
    analysis.set(null);
    analysisState.set('idle');
    settings.update((s) => ({ ...s, analysis_provider: 'openrouter' }));
    keyPresence.set({ groq: false, openrouter: false, cerebras: false, hf: false });
    const instance = render();
    try {
      await settle();
      assert.equal(document.querySelector('.create'), null, 'no button that would only fail');
      const field = document.querySelector('.key-prompt input[type="password"]');
      assert.ok(field, 'the key field is right there');
      assert.match(document.querySelector('.key-prompt .lead').textContent, /OpenRouter/);
      keyPresence.set({ groq: false, openrouter: true, cerebras: false, hf: false });
      await settle();
      assert.ok(document.querySelector('.create'), 'with the key saved, Create appears');
    } finally {
      unmountAll(instance);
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

describe('Copy summary sends the displayed result to the clipboard', () => {
  const FULL = {
    summary: 'The team agreed on the release plan.',
    decisions: [{ text: 'Ship on Friday', timestamp: 5 }],
    tasks: [{ text: 'Prepare the build', assignee: 'Alice', deadline: 'Friday' }],
    questions: [{ text: 'Who owns QA?' }],
    chapters: [{ title: 'Intro', timestamp: 0, summary: 'Where it starts' }],
    model: 'qwen3:8b',
    parts: 1,
  };

  function copyButton() {
    return [...document.querySelectorAll('.actions button')]
      .find((button) => button.getAttribute('aria-label') === translate('en', 'summary.copy'));
  }

  async function copyWith(mock) {
    const previous = dom.window.pywebview.api;
    dom.window.pywebview.api = mock;
    try {
      copyButton().click();
      await settle();
    } finally {
      dom.window.pywebview.api = previous;
    }
  }

  test('the action is disabled while a summary run is in flight', async () => {
    analysis.set(FULL);
    analysisState.set('running');
    const instance = render();
    try {
      await settle();
      const button = copyButton();
      assert.ok(button, 'the actions row offers Copy summary');
      assert.equal(button.disabled, true);
    } finally {
      unmountAll(instance);
      analysisState.set('idle');
    }
  });

  test('copies the current result with every displayed section, clock and task detail', async () => {
    const copies = [];
    analysis.set(FULL);
    analysisState.set('ready');
    toasts.set([]);
    const instance = render();
    try {
      await settle();
      await copyWith({
        copy_transcript: async (text) => { copies.push(text); return { ok: true }; },
      });
      assert.equal(copies.length, 1);
      const text = copies[0];
      assert.ok(text.startsWith(
        `${translate('en', 'summary.summary')}\nThe team agreed on the release plan.`,
      ));
      assert.ok(text.includes(
        `\n${translate('en', 'summary.decisions')}\n- [00:00:05] Ship on Friday`,
      ));
      const taskLine = `- Prepare the build (${translate('en', 'summary.assignee', { name: 'Alice' })}; ${translate('en', 'summary.deadline', { date: 'Friday' })})`;
      assert.ok(text.includes(`\n${translate('en', 'summary.tasks')}\n${taskLine}`));
      assert.ok(text.includes(
        `\n${translate('en', 'summary.questions')}\n- Who owns QA?`,
      ));
      assert.ok(text.includes(
        `\n${translate('en', 'summary.chapters')}\n- [00:00:00] Intro — Where it starts`,
      ));
      const toast = get(toasts).at(-1);
      assert.equal(toast.kind, 'info');
      assert.equal(toast.message, translate('en', 'summary.copied'));
    } finally {
      unmountAll(instance);
    }
  });

  test('a result recorded with focus sections copies those sections and skips empty ones', async () => {
    const copies = [];
    analysis.set({
      ...FULL,
      focus: { sections: ['decisions', 'questions'] },
      questions: [],
    });
    analysisState.set('ready');
    const instance = render();
    try {
      await settle();
      await copyWith({
        copy_transcript: async (text) => { copies.push(text); return { ok: true }; },
      });
      const text = copies[0];
      assert.ok(text.includes('Ship on Friday'));
      assert.equal(text.includes(translate('en', 'summary.tasks')), false);
      assert.equal(text.includes(translate('en', 'summary.questions')), false);
      assert.equal(text.includes(translate('en', 'summary.chapters')), false);
    } finally {
      unmountAll(instance);
    }
  });

  test('the press copies the result shown now, not the one at mount time', async () => {
    const copies = [];
    analysis.set({ ...RESULT, summary: 'Mount-time summary' });
    analysisState.set('ready');
    const instance = render();
    try {
      await settle();
      analysis.set({ ...RESULT, summary: 'Replaced summary' });
      await settle();
      await copyWith({
        copy_transcript: async (text) => { copies.push(text); return { ok: true }; },
      });
      assert.equal(copies.length, 1);
      assert.ok(copies[0].includes('Replaced summary'));
      assert.equal(copies[0].includes('Mount-time summary'), false);
    } finally {
      unmountAll(instance);
    }
  });

  test('a failed clipboard response reports an error and never a success', async () => {
    analysis.set(RESULT);
    analysisState.set('ready');
    toasts.set([]);
    const instance = render();
    try {
      await settle();
      await copyWith({
        copy_transcript: async () => ({
          ok: false,
          error: { key: 'error.copyFailed', params: {} },
        }),
      });
      const last = get(toasts).at(-1);
      assert.equal(last.kind, 'error');
      assert.equal(last.message, translate('en', 'summary.copyFailed', {
        error: translate('en', 'error.copyFailed', {}),
      }));
      assert.equal(
        get(toasts).some((toast) => toast.message === translate('en', 'summary.copied')),
        false,
      );
    } finally {
      unmountAll(instance);
    }
  });

  test('a rejected bridge call reports an error and never a success', async () => {
    analysis.set(RESULT);
    analysisState.set('ready');
    toasts.set([]);
    const instance = render();
    try {
      await settle();
      await copyWith({
        copy_transcript: async () => { throw new Error('bridge down'); },
      });
      const last = get(toasts).at(-1);
      assert.equal(last.kind, 'error');
      assert.ok(last.message.includes('bridge down'));
      assert.equal(
        get(toasts).some((toast) => toast.message === translate('en', 'summary.copied')),
        false,
      );
    } finally {
      unmountAll(instance);
    }
  });
});

describe('Title only names the meeting without a summary', () => {
  let calls;
  let previous;

  beforeEach(() => {
    calls = [];
    previous = dom.window.pywebview.api;
    dom.window.pywebview.api = {
      generate_meeting_title: async () => {
        calls.push('title');
        return { ok: true, applied: true, meeting_title: 'Release plan' };
      },
    };
    analysis.set(null);
    analysisState.set('idle');
    meetingTitle.set('');
    toasts.set([]);
    keyPresence.set({ groq: false, openrouter: true, cerebras: false, hf: false });
    settings.update((s) => ({ ...s, analysis_provider: 'openrouter' }));
  });

  async function pressTitleOnly() {
    const instance = render();
    await settle();
    const button = document.querySelector('.title-only');
    assert.ok(button, 'the empty state offers Title only next to Create');
    button.click();
    await settle();
    return instance;
  }

  function done(instance) {
    unmountAll(instance);
    meetingTitle.set('');
    dom.window.pywebview.api = previous;
  }

  test('an unnamed meeting is named in one press', async () => {
    const instance = await pressTitleOnly();
    try {
      assert.equal(get(confirmRequest), null);
      assert.deepEqual(calls, ['title']);
      assert.equal(
        get(toasts).at(-1).message,
        translate('en', 'summary.titleDone', { title: 'Release plan' }),
      );
    } finally {
      done(instance);
    }
  });

  for (const [answer, expected] of [[false, []], [true, ['title']]]) {
    test(`an existing title with the answer ${answer ? 'yes is replaced' : 'no is kept'}`, async () => {
      meetingTitle.set('My own name');
      const instance = await pressTitleOnly();
      try {
        assert.deepEqual(calls, [], 'nothing is sent before the answer');
        assert.ok(get(confirmRequest).message.includes('My own name'));
        assert.equal(get(confirmRequest).cancelLabel, translate('en', 'dialog.cancel'));
        resolveConfirm(answer);
        await settle();
        assert.deepEqual(calls, expected);
      } finally {
        done(instance);
      }
    });
  }

  test('a draft transcript cannot be named', async () => {
    transcriptDraft.set(true);
    const instance = render();
    try {
      await settle();
      assert.equal(document.querySelector('.title-only').disabled, true);
    } finally {
      transcriptDraft.set(false);
      done(instance);
    }
  });
});

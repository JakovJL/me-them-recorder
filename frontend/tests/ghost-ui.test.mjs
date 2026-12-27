import { describe, mock, test } from 'node:test';
import assert from 'node:assert/strict';
import { get } from 'svelte/store';
import { setupPywebviewMock } from './helpers.mjs';

const api = setupPywebviewMock();

const store = await import('../src/lib/store.js');
// Locks come from the backend admission table; mirror it from the work state.
await (await import('./helpers.mjs')).mirrorAdmission();
const ghost = await import('../src/lib/ghost.js');
const { applyEvent } = await import('../src/lib/bridge.js');
const { setupJsdom, loadComponents } = await import('./svelte-components.mjs');
const { mount, unmount, tick } = await import('./svelte-client.mjs');
const { emptySession } = await import('../src/lib/interview.js');
const { GHOST_FOLLOW_RETURN_MS } = await import('../src/lib/ghost-follow.js');

const { interviewSession, recState, liveTranscript, liveUnstable, settings } = store;

class ResizeObserverMock {
  constructor(callback) {
    this.callback = callback;
    this.targets = [];
    ResizeObserverMock.instances.push(this);
  }

  observe(target) { this.targets.push(target); }
  unobserve() {}
  disconnect() { this.targets = []; }

  trigger() { this.callback([], this); }
}
ResizeObserverMock.instances = [];

function settle() {
  return new Promise((resolve) => setImmediate(resolve));
}

function resetState(overrides = {}) {
  recState.set('idle');
  store.transcriptionState.set('idle');
  store.recordingSaves.set([]);
  liveTranscript.set([]);
  liveUnstable.set({ me: null, them: null });
  ghost.activeGhostTier.set('quick');
  interviewSession.set({ ...emptySession(), ...overrides });
  settings.update((value) => ({
    ...value,
    analysis_provider: 'openrouter',
    openrouter_model: 'openrouter/free',
    interview_full_autostart: true,
    interview_quick_provider: '',
    interview_quick_model: '',
    interview_quick_fallback_provider: '',
    interview_quick_fallback_model: '',
    interview_full_provider: '',
    interview_full_model: '',
    interview_full_fallback_provider: '',
    interview_full_fallback_model: '',
    interview_hotkey_quick_answer: 'alt+1',
    interview_hotkey_full_answer: 'alt+2',
    interview_hotkey_window: 'alt+3',
    interview_hotkey_click_through: 'alt+4',
    interview_hotkey_opacity_down: 'alt+5',
    interview_hotkey_opacity_up: 'alt+6',
    interview_hotkey_help: 'alt+9',
    ...overrides.settings,
  }));
  ghost.applyGhostState({
    enabled: true,
    capture_excluded: true,
    capture_error: '',
    hotkeys_ok: true,
    hotkey_errors: [],
    tray_hidden: false,
    click_through: false,
    visible: true,
    opacity: 85,
    background_opacity_supported: true,
  });
}

function seedAnswers() {
  recState.set('recording');
  liveTranscript.set([{ speaker: 'them', start: 0, end: 2, text: 'Tell me about contract testing.' }]);
  interviewSession.set({
    ...emptySession(),
    enabled: true,
    active: true,
    session_id: 's1',
    tiers: {
      request_id: 'r1',
      quick: {
        state: 'ready', request_id: 'r1', job_id: 'jq',
        draft: { answer: 'Quick answer visible.', details: '' },
      },
      full: {
        state: 'ready', request_id: 'r1', job_id: 'jf',
        draft: { answer: 'Full answer visible.', details: 'Full detail visible.' },
      },
    },
    history: [],
  });
}

function seedActions() {
  recState.set('recording');
  liveTranscript.set([{ speaker: 'them', start: 0, end: 2, text: 'Tell me about contract testing.' }]);
  interviewSession.set({
    ...emptySession(),
    enabled: true,
    active: true,
    session_id: 's1',
    tiers: {
      request_id: '',
      quick: { state: 'idle', request_id: '', draft: { answer: '', details: '' } },
      full: { state: 'idle', request_id: '', draft: { answer: '', details: '' } },
    },
    history: [],
  });
}

function installDom() {
  const dom = setupJsdom();
  dom.window.ResizeObserver = ResizeObserverMock;
  globalThis.ResizeObserver = ResizeObserverMock;
  // jsdom has no layout engine; return a small deterministic box so the
  // intrinsic-height fitter has a finite CSS height to report.
  dom.window.Element.prototype.getBoundingClientRect = function getRect() {
    return {
      x: 0, y: 0, top: 0, left: 0, right: 300, bottom: 40,
      width: 300, height: 40, toJSON() { return this; },
    };
  };
  const dragCalls = [];
  const fitCalls = [];
  api._jsApiCallback = (...args) => dragCalls.push(args);
  api.fit_ghost_height = async (height, ratio) => {
    fitCalls.push([height, ratio]);
    return { ok: true };
  };
  globalThis.window.pywebview = { api, _jsApiCallback: api._jsApiCallback };
  return { dom, dragCalls, fitCalls };
}

// One superset compile per load keeps the cached lucide stub exporting every
// icon the whole file uses (a later, smaller compile would rewrite the stub
// under an already-imported URL and miss exports).
const COMPONENT_SET = [
  'components/GhostPanel.svelte',
  'components/GhostAnswer.svelte', 'components/AnswerText.svelte',
  'components/RecordingSaveStatus.svelte',
  'components/InterviewSetup.svelte', 'components/InterviewProfileSwitcher.svelte', 'components/InterviewCheck.svelte', 'components/InterviewPrompts.svelte',
  'components/InterviewKnowledge.svelte',
  'components/Dialog.svelte',
  'components/Dropdown.svelte',
  'components/GhostSettings.svelte', 'components/HotkeyInput.svelte',
];

async function mountGhost() {
  const ctx = installDom();
  const { GhostPanel } = await loadComponents(COMPONENT_SET);
  const instance = mount(GhostPanel, { target: document.body });
  await tick();
  await settle();
  return { ...ctx, instance };
}

async function mountPreparation() {
  const ctx = installDom();
  const { InterviewSetup } = await loadComponents(COMPONENT_SET);
  const instance = mount(InterviewSetup, { target: document.body });
  await tick();
  return { ...ctx, instance };
}

async function teardown(ctx) {
  if (ctx.instance) await unmount(ctx.instance);
  ctx.dom.window.close();
  globalThis.window = { pywebview: { api } };
  recState.set('idle');
  store.transcriptionState.set('idle');
  store.recordingSaves.set([]);
  interviewSession.set(emptySession());
  liveTranscript.set([]);
  liveUnstable.set({ me: null, them: null });
}

function textButton(label) {
  return [...document.querySelectorAll('button')].find(
    (button) => button.textContent.trim() === label,
  );
}

describe('Ghost transport and background source saves', () => {
  test('Start works while old audio saves, and completion preserves the new capture', async () => {
    resetState();
    applyEvent({ kind: 'recording_saves', payload: [
      { stem: 'old_meeting', title: 'Previous interview', state: 'saving', error: '' },
    ] });
    const calls = [];
    api.start_recording = async () => {
      calls.push('start');
      applyEvent({ kind: 'state', payload: 'recording' });
      return { ok: true };
    };
    const ctx = await mountGhost();
    try {
      assert.match(document.querySelector('.recording-saves').textContent, /Previous interview.*Saving source audio/s);
      assert.equal(textButton('Start').disabled, false);
      textButton('Start').click();
      await settle();
      assert.deepEqual(calls, ['start']);
      assert.equal(get(recState), 'recording');
      applyEvent({ kind: 'recording_saves', payload: [] });
      await tick();
      assert.equal(document.querySelector('.recording-saves'), null);
      assert.ok(textButton('Stop'));
      assert.equal(get(recState), 'recording');
    } finally { await teardown(ctx); }
  });

  test('Start is visibly disabled during Stop and a separately running final pass', async () => {
    resetState();
    recState.set('saving');
    const ctx = await mountGhost();
    try {
      assert.equal(textButton('Start').disabled, true);
      assert.equal(textButton('Start').getAttribute('aria-busy'), 'true');
      recState.set('idle');
      store.transcriptionState.set('running');
      await tick();
      assert.equal(textButton('Start').disabled, true);
      assert.match(textButton('Start').title, /transcription/);
      store.transcriptionState.set('idle');
      await tick();
      assert.equal(textButton('Start').disabled, false);
    } finally { await teardown(ctx); }
  });

  test('an old save failure stays visible and Retry never stops the current capture', async () => {
    resetState();
    recState.set('recording');
    applyEvent({ kind: 'recording_saves', payload: [{
      stem: 'old_meeting', title: 'Previous interview', state: 'error',
      error: { key: 'error.saveFailed', params: { message: 'disk full' } },
    }] });
    let finish;
    const calls = [];
    api.retry_recording_save = async (stem) => {
      calls.push(stem);
      return new Promise((resolve) => { finish = resolve; });
    };
    const ctx = await mountGhost();
    try {
      assert.match(document.querySelector('.recording-saves').textContent, /disk full/);
      const retry = textButton('Retry saving');
      retry.click(); retry.click();
      await tick();
      assert.deepEqual(calls, ['old_meeting']);
      assert.equal(retry.disabled, true);
      finish({ ok: true, saving: true });
      applyEvent({ kind: 'recording_saves', payload: [
        { stem: 'old_meeting', title: 'Previous interview', state: 'saving', error: '' },
      ] });
      await settle();
      assert.equal(get(recState), 'recording');
      assert.ok(textButton('Stop'));
      assert.equal(textButton('Retry saving'), undefined);
    } finally { await teardown(ctx); }
  });
});

describe('GhostPanel (compiled)', () => {
  test('both view is default and shows Quick above Full with both answers', async () => {
    resetState();
    seedAnswers();
    const ctx = await mountGhost();
    try {
      const blocks = [...document.querySelectorAll('.tier-block')];
      assert.equal(blocks.length, 2, 'both tiers are mounted');
      assert.equal(blocks[0].dataset.ghostTier, 'quick', 'Quick is above Full');
      assert.equal(blocks[1].dataset.ghostTier, 'full');
      assert.match(document.body.textContent, /Quick answer visible\./);
      assert.match(document.body.textContent, /Full answer visible\./);
      assert.ok(document.querySelector('.conversation-pane'), 'conversation stays on the left');
      assert.match(document.body.textContent, /Tell me about contract testing/);
      const views = [...document.querySelectorAll('.view-btn')];
      assert.deepEqual(views.map((button) => button.textContent.trim()), ['Both', 'Quick', 'Full']);
      assert.equal(views[0].getAttribute('aria-pressed'), 'true');
    } finally {
      await teardown(ctx);
    }
  });

  test('single views render one tier at a time and keep actions reachable', async () => {
    resetState();
    seedAnswers();
    const ctx = await mountGhost();
    try {
      textButton('Quick').click();
      await tick();
      let blocks = [...document.querySelectorAll('.tier-block')];
      assert.deepEqual(blocks.map((block) => block.dataset.ghostTier), ['quick']);
      assert.match(document.body.textContent, /Quick answer visible\./);
      assert.doesNotMatch(document.body.textContent, /Full answer visible\./);

      textButton('Full').click();
      await tick();
      blocks = [...document.querySelectorAll('.tier-block')];
      assert.deepEqual(blocks.map((block) => block.dataset.ghostTier), ['full']);
      assert.match(document.body.textContent, /Full answer visible\./);
      assert.doesNotMatch(document.body.textContent, /Quick answer visible\./);
      assert.ok(document.querySelector('#ghost-tier-full .tier-state'), 'full status stays mounted');

      textButton('Both').click();
      await tick();
      assert.equal(document.querySelectorAll('.tier-block').length, 2, 'Both restores both tiers');
    } finally {
      await teardown(ctx);
    }
  });

  test('a native tier action focuses its pane without hiding the other in Both', async () => {
    resetState();
    seedAnswers();
    const ctx = await mountGhost();
    try {
      ghost.activeGhostTier.set('full');
      await tick();
      await tick();
      assert.equal(document.querySelectorAll('.tier-block').length, 2, 'Both stays visible');
      assert.equal(document.activeElement?.id, 'ghost-tier-full');
    } finally {
      await teardown(ctx);
    }
  });

  test('opacity controls are always visible, clamp and serialize requests', async () => {
    resetState();
    seedActions();
    const calls = [];
    const resolvers = [];
    api.set_ghost_opacity = (value) => {
      calls.push(value);
      return new Promise((resolve) => resolvers.push(() => resolve({ ok: true })));
    };
    const ctx = await mountGhost();
    try {
      const minus = document.querySelector('[aria-label="Decrease background opacity"]');
      const plus = document.querySelector('[aria-label="Increase background opacity"]');
      assert.ok(minus && plus, 'both step controls are visible');
      assert.match(document.querySelector('.opacity-value').textContent, /85%/);

      plus.click();
      plus.click();
      await tick();
      assert.deepEqual(calls, [90], 'the second press is queued, not sent concurrently');
      assert.match(document.querySelector('.opacity-value').textContent, /90%/);

      resolvers[0]();
      await settle();
      await tick();
      assert.deepEqual(calls, [90, 95], 'the latest queued value is sent after the first reply');
      assert.match(document.querySelector('.opacity-value').textContent, /95%/);
      resolvers[1]();
      await settle();
      await tick();
      assert.equal(get(ghost.ghostState).opacity, 95);
    } finally {
      await teardown(ctx);
    }
  });

  test('opacity refusal is shown and restores the last accepted value', async () => {
    resetState();
    seedActions();
    api.set_ghost_opacity = async () => ({
      ok: false,
      error: { key: 'ghost.opacityUnavailable', params: {} },
    });
    const ctx = await mountGhost();
    try {
      document.querySelector('[aria-label="Decrease background opacity"]').click();
      await settle();
      await tick();
      assert.equal(get(ghost.ghostState).opacity, 85, 'refusal restores the saved opacity');
      assert.match(document.querySelector('.opacity-value').textContent, /85%/);
      assert.match(document.querySelector('.ghost-status')?.textContent || '', /not supported/);
    } finally {
      await teardown(ctx);
    }
    ghost.applyGhostState({ opacity: 100 });
    const ctx2 = await mountGhost();
    try {
      assert.equal(document.querySelector('[aria-label="Increase background opacity"]').disabled, true);
      assert.equal(document.querySelector('[aria-label="Decrease background opacity"]').disabled, false);
    } finally {
      await teardown(ctx2);
    }
  });

  test('Hotkeys shows Alt+9, lists nine bindings without explanations and restores focus', async () => {
    resetState();
    seedActions();
    const ctx = await mountGhost();
    try {
      const button = document.querySelector('.ghost-hotkeys-button');
      assert.match(button.textContent, /Hotkeys[\s\S]*Alt\+9/);
      assert.ok(button, 'no icon-only mystery control');
      button.click();
      await tick();
      const popup = document.querySelector('.ghost-hotkeys');
      assert.ok(popup, 'popover opens');
      assert.equal(document.activeElement, popup, 'popover takes focus');
      const rows = [...popup.querySelectorAll('.hotkeys-list div')];
      assert.equal(rows.length, 9, 'all nine configured bindings are shown');
      assert.equal(popup.querySelectorAll('p, .info-status, .hotkeys-status').length, 0, 'shortcut sheet contains only shortcuts');
      assert.deepEqual(
        rows.map((row) => row.querySelector('dd').textContent.trim()),
        ['Alt+1', 'Alt+2', 'Alt+3', 'Alt+4', 'Alt+5', 'Alt+6', 'Alt+R', 'Alt+S', 'Alt+9'],
      );

      window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
      await tick();
      assert.equal(document.querySelector('.ghost-hotkeys'), null, 'Escape closes');
      assert.equal(document.activeElement, button, 'focus returns to the labelled button');

      button.click();
      await tick();
      document.body.dispatchEvent(new MouseEvent('mousedown', { bubbles: true }));
      await tick();
      assert.equal(document.querySelector('.ghost-hotkeys'), null, 'outside press closes');
      assert.equal(document.activeElement, button, 'outside close restores focus');
    } finally {
      await teardown(ctx);
    }
  });

  test('repeated native help events toggle the sheet, without changing answer focus', async () => {
    resetState();
    seedAnswers();
    const ctx = await mountGhost();
    try {
      const before = get(ghost.activeGhostTier);
      applyEvent({ kind: 'ghost_action', payload: { action: 'help' } });
      await tick();
      assert.ok(document.querySelector('.ghost-hotkeys'));
      applyEvent({ kind: 'ghost_action', payload: { action: 'help' } });
      await tick();
      assert.equal(document.querySelector('.ghost-hotkeys'), null);
      assert.equal(get(ghost.activeGhostTier), before);
      assert.equal(document.activeElement, document.querySelector('.ghost-hotkeys-button'));
      document.querySelector('.ghost-info-button').click();
      await tick();
      assert.ok(document.querySelector('.ghost-info .info-status'));
      assert.equal(document.querySelector('.ghost-hotkeys'), null);
      window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
      await tick();
      assert.equal(document.querySelector('.ghost-info'), null);
      assert.equal(document.activeElement, document.querySelector('.ghost-info-button'));
    } finally {
      await teardown(ctx);
    }
    const next = await mountGhost();
    try { assert.equal(document.querySelector('.ghost-hotkeys'), null, 'remount does not replay an old help event'); }
    finally { await teardown(next); }
    applyEvent({ kind: 'ghost_action', payload: { action: 'help' } });
    const pending = await mountGhost();
    try { assert.ok(document.querySelector('.ghost-hotkeys'), 'help received before mount is consumed on mount'); }
    finally { await teardown(pending); }
  });

  test('removed provider/preparation chrome keeps only real Get actions', async () => {
    resetState();
    seedActions();
    const ctx = await mountGhost();
    try {
      assert.equal(document.querySelector('.ghost-panel .dropdown'), null, 'no provider dropdown in Ghost');
      assert.equal(document.querySelector('.ghost-panel .tier-select'), null);
      assert.equal(textButton('Prepare'), undefined, 'no Preparation button in Ghost');
      assert.ok(textButton('Get quick answer'), 'Quick action remains');
      assert.ok(textButton('Get full answer'), 'Full action remains');
    } finally {
      await teardown(ctx);
    }
  });

  test('gray interviewer draft enables Ghost answers without auto-sending', async () => {
    resetState();
    seedActions();
    liveTranscript.set([]);
    liveUnstable.set({
      me: null,
      them: { start: 0, speaker: 'them', text: 'Describe your API test strategy' },
    });
    const calls = [];
    api.ask_interview_answer = async (...args) => {
      calls.push(args);
      return { ok: true, session: { ...emptySession(), enabled: true, active: true } };
    };
    const ctx = await mountGhost();
    try {
      const quick = textButton('Get quick answer');
      const full = textButton('Get full answer');
      assert.ok(quick && full);
      assert.equal(quick.disabled, false, 'gray interviewer text enables Quick');
      assert.equal(full.disabled, false, 'gray interviewer text enables Full');
      assert.deepEqual(calls, [], 'the draft never sends without a click');
      quick.click();
      await tick();
      await settle();
      assert.equal(calls.length, 1);
      assert.deepEqual(calls[0].slice(0, 2), ['', 'quick'], 'Quick sends the current conversation');
      // Trace-only context: what the press saw; the backend snapshot stays the input.
      assert.equal(calls[0][2].source, 'button');
      assert.equal(calls[0][2].visible_tail, 'Describe your API test strategy');
      assert.match(calls[0][2].action_id, /^ui-/);
    } finally {
      await teardown(ctx);
    }
  });

  test('drag uses the pywebview move callback and only from the grip or empty header', async () => {
    resetState();
    seedActions();
    const ctx = await mountGhost();
    try {
      const grip = document.querySelector('.ghost-drag-handle');
      grip.dispatchEvent(new MouseEvent('mousedown', {
        bubbles: true, button: 0, clientX: 100, clientY: 50,
      }));
      window.dispatchEvent(new MouseEvent('mousemove', {
        bubbles: true, buttons: 1, screenX: 130, screenY: 70,
      }));
      assert.deepEqual(ctx.dragCalls[0], ['pywebviewMoveWindow', [30, 20], 'move']);
      window.dispatchEvent(new MouseEvent('mouseup', { bubbles: true }));
      window.dispatchEvent(new MouseEvent('mousemove', {
        bubbles: true, buttons: 1, screenX: 200, screenY: 90,
      }));
      assert.equal(ctx.dragCalls.length, 1, 'mouseup removes the listeners');
      assert.equal(globalThis.window.pywebview._jsApiCallback, api._jsApiCallback, 'native hook stays intact');
    } finally {
      await teardown(ctx);
    }
  });

  test('fit height measures intrinsic content, not transcript scroll length', async () => {
    resetState();
    seedActions();
    const ctx = await mountGhost();
    try {
      await new Promise((resolve) => setTimeout(resolve, 40));
      assert.equal(ctx.fitCalls.length, 1, 'one initial fit request');
      const [height, ratio] = ctx.fitCalls[0];
      assert.ok(Number.isFinite(height) && height >= 180, `finite CSS height (${height})`);
      assert.equal(ratio, 1, 'devicePixelRatio is forwarded');

      liveTranscript.set(Array.from({ length: 80 }, (_, index) => ({
        speaker: 'them', start: index, end: index + 1,
        text: `Long transcript line ${index} that must never grow the window by itself.`,
      })));
      await tick();
      await new Promise((resolve) => setTimeout(resolve, 40));
      assert.equal(ctx.fitCalls.length, 1, 'transcript length does not drive native height');
    } finally {
      await teardown(ctx);
    }
  });

  test('the right-edge handle widens the native window and arrows step it', async () => {
    resetState();
    seedActions();
    const ctx = await mountGhost();
    const widths = [];
    api.resize_ghost_width = async (width, ratio) => {
      widths.push([width, ratio]);
      return { ok: true };
    };
    try {
      const handle = document.querySelector('.ghost-width-handle');
      assert.equal(handle.getAttribute('role'), 'separator');
      assert.equal(handle.getAttribute('aria-orientation'), 'vertical');
      const start = window.innerWidth;
      const fire = (type, screenX, buttons = 1) => handle.dispatchEvent(
        new window.MouseEvent(type, { bubbles: true, button: 0, buttons, screenX }),
      );
      fire('pointerdown', 500);
      fire('pointermove', 650);
      await settle();
      fire('pointermove', 700);
      fire('pointerup', 700, 0);
      await settle();
      assert.deepEqual(widths, [[start + 150, 1], [start + 200, 1]]);
      fire('pointermove', 900, 0);
      await settle();
      assert.equal(widths.length, 2, 'no resize after release');
      // A release the window never saw (hidden mid-drag): a later hover with
      // no button pressed ends the drag instead of resizing.
      fire('pointerdown', 500);
      fire('pointermove', 900, 0);
      fire('pointermove', 950, 0);
      await settle();
      assert.equal(widths.length, 2, 'hover without a button never resizes');
      handle.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true }));
      await settle();
      assert.deepEqual(widths.at(-1), [start + 40, 1]);
    } finally {
      delete api.resize_ghost_width;
      await teardown(ctx);
    }
  });
});

describe('Ghost answer ownership — BUG-036 (compiled)', () => {
  const D1 = 'First request answer.';
  const D2 = 'Second request answer.';

  function seedFinishedFirst() {
    recState.set('recording');
    liveTranscript.set([{ speaker: 'them', start: 0, end: 2, text: 'Second question?' }]);
    interviewSession.set({
      ...emptySession(),
      enabled: true, active: true, session_id: 's1',
      tiers: {
        request_id: '1',
        quick: {
          state: 'ready', request_id: '1', job_id: '0', attempt_id: 'q1',
          draft: { answer: D1, details: '' },
          draft_owner: { request_id: '1', attempt_id: 'q1' }, draft_complete: true, draft_version: 2,
        },
        full: { state: 'idle' },
      },
      history: [{ id: 'h1', tier: 'quick', request_id: 1, attempt_id: 'q1', question: 'First?', answer: D1, details: '' }],
    });
  }

  function quickCards() {
    return [...document.querySelectorAll('#ghost-tier-quick .tier-content > .answer-card')];
  }

  function setQuick(patch) {
    interviewSession.update((value) => ({
      ...value,
      tiers: { ...value.tiers, request_id: patch.request_id || value.tiers.request_id,
        quick: { ...value.tiers.quick, ...patch } },
    }));
  }

  test('Q1 → waiting Q2 → first Q2 text → final never shows Q1 as the new answer', async () => {
    resetState();
    seedFinishedFirst();
    const ctx = await mountGhost();
    try {
      setQuick({ state: 'running', request_id: '2', job_id: '3', attempt_id: 'q3' });
      await tick();
      let cards = quickCards();
      assert.equal(cards.length, 1, 'the old answer is visible exactly once');
      assert.equal(cards[0].dataset.card, 'previous');
      assert.match(cards[0].querySelector('.eyebrow').textContent, /Previous answer/);
      assert.match(cards[0].textContent, new RegExp(D1));
      assert.match(document.querySelector('#ghost-tier-quick .drafting').textContent, /\S/);

      applyEvent({ kind: 'interview_delta', payload: {
        session_id: 's1', tier: 'quick', job_id: '3', request_id: '2', attempt_id: 'q3',
        draft_version: 3, draft: { answer: 'Second request', details: '' },
      } });
      await tick();
      cards = quickCards();
      assert.deepEqual(cards.map((card) => card.dataset.card), ['current', 'previous']);
      assert.match(cards[0].textContent, /Second request/);
      assert.doesNotMatch(cards[0].textContent, new RegExp(D1));
      assert.match(cards[1].textContent, new RegExp(D1), 'the finished Q1 answer stays below');

      setQuick({ state: 'ready', job_id: '0', draft: { answer: D2, details: '' },
        draft_owner: { request_id: '2', attempt_id: 'q3' }, draft_complete: true, draft_version: 4 });
      interviewSession.update((value) => ({ ...value, history: [...value.history,
        { id: 'h2', tier: 'quick', request_id: 2, attempt_id: 'q3', question: 'Second?', answer: D2, details: '' }] }));
      await tick();
      cards = quickCards();
      assert.deepEqual(cards.map((card) => card.dataset.card), ['current']);
      assert.equal(cards[0].querySelector('.eyebrow'), null, 'a finished answer carries no incomplete label');
    } finally { await teardown(ctx); }
  });

  test('a retry of the same request labels the older text as the previous attempt', async () => {
    resetState();
    seedFinishedFirst();
    const ctx = await mountGhost();
    try {
      setQuick({ state: 'error', request_id: '1', job_id: '0', attempt_id: 'q5',
        error: { key: 'error.unexpected', params: { message: 'boom' } } });
      await tick();
      const cards = quickCards();
      assert.equal(cards.length, 1);
      assert.match(cards[0].querySelector('.eyebrow').textContent, /Previous attempt/);
    } finally { await teardown(ctx); }
  });

  test('a waiting Full says so, a refined Full is flagged, the understood question is shown', async () => {
    resetState();
    seedFinishedFirst();
    const ctx = await mountGhost();
    try {
      interviewSession.update((value) => ({
        ...value,
        tiers: { ...value.tiers, full: { state: 'running', phase: 'waiting_quick', request_id: '1', job_id: '2', attempt_id: 'f2' } },
      }));
      await tick();
      await settle();
      const full = document.querySelector('#ghost-tier-full');
      assert.match(full.querySelector('.tier-state').textContent, /Waiting for the quick answer/);
      assert.match(full.querySelector('.drafting').textContent, /Waiting for the quick answer/);
      interviewSession.update((value) => ({
        ...value,
        tiers: { ...value.tiers, full: { ...value.tiers.full, state: 'ready', phase: '', job_id: '0',
          resolved_question: 'Which metrics do you track?', revises_quick: true,
          draft: { answer: 'Corrected answer.', details: '' },
          draft_owner: { request_id: '1', attempt_id: 'f2' }, draft_complete: true } },
      }));
      await tick();
      assert.match(full.querySelector('.tier-title').textContent, /Refined answer/);
      assert.match(full.querySelector('.understood').textContent, /Understood as: Which metrics do you track\?/);
      const copied = [];
      Object.defineProperty(navigator, 'clipboard', {
        configurable: true, value: { writeText: async (text) => copied.push(text) },
      });
      full.querySelector('[data-card="current"] .answer-copy').click();
      await settle();
      assert.deepEqual(copied, ['Corrected answer.'], 'the understood question is never copied');
    } finally { await teardown(ctx); }
  });

  test('a continuing Full shows only the new text under a label and copies the whole answer', async () => {
    resetState();
    seedFinishedFirst();
    const ctx = await mountGhost();
    try {
      interviewSession.update((value) => ({
        ...value,
        tiers: { ...value.tiers, full: { state: 'ready', phase: '', request_id: '1', job_id: '0', attempt_id: 'f2',
          lead: 'I track lead time.', draft: { answer: 'For example, on the AI project it fell by half.', details: '' },
          draft_owner: { request_id: '1', attempt_id: 'f2' }, draft_complete: true } },
      }));
      await tick();
      const full = document.querySelector('#ghost-tier-full [data-card="current"]');
      assert.match(full.querySelector('.continuation').textContent, /Continues Quick/);
      assert.equal(full.querySelector('.answer-main').textContent, 'For example, on the AI project it fell by half.');
      assert.equal(full.querySelector('.answer-lead'), null, 'with both cards visible Quick is already on screen');
      assert.equal(document.querySelector('#ghost-tier-full .understood'), null,
        'the Quick card already shows the understood question');
      const copied = [];
      Object.defineProperty(navigator, 'clipboard', {
        configurable: true, value: { writeText: async (text) => copied.push(text) },
      });
      full.querySelector('.answer-copy').click();
      await settle();
      // Like the saved history: Quick, a blank line, then the continuation.
      assert.deepEqual(copied, ['I track lead time.\n\nFor example, on the AI project it fell by half.']);
    } finally { await teardown(ctx); }
  });

  test('a Full with no new story says there is nothing to add', async () => {
    resetState();
    seedFinishedFirst();
    const ctx = await mountGhost();
    try {
      interviewSession.update((value) => ({
        ...value,
        tiers: { ...value.tiers, full: { state: 'ready', phase: '', request_id: '1', job_id: '0', attempt_id: 'f2',
          lead: 'I track lead time.', resolved_question: 'Which metrics?', draft: { answer: '', details: '' },
          draft_owner: { request_id: '1', attempt_id: 'f2' }, draft_complete: true } },
      }));
      await tick();
      const full = document.querySelector('#ghost-tier-full');
      assert.match(full.querySelector('.nothing-to-add').textContent, /Nothing to add to Quick/);
      assert.equal(full.querySelector('[data-card="current"]'), null);
      assert.equal(full.querySelector('.understood'), null);
    } finally { await teardown(ctx); }
  });

  test('a cancelled partial text is marked as not finished and copies with its owner', async () => {
    resetState();
    seedFinishedFirst();
    setQuick({ state: 'ready', request_id: '2', attempt_id: 'q3', draft: { answer: 'Half an ans', details: '' },
      draft_owner: { request_id: '2', attempt_id: 'q3' }, draft_complete: false });
    const ctx = await mountGhost();
    Object.defineProperty(navigator, 'clipboard', {
      configurable: true, value: { writeText: async () => {} },
    });
    try {
      const card = document.querySelector('#ghost-tier-quick [data-card="current"]');
      assert.match(card.querySelector('.eyebrow').textContent, /Not finished/);
      assert.equal(card.dataset.attempt, 'q3');
    } finally { await teardown(ctx); }
  });
});

describe('Ghost answer clipboard and shortcut recovery (compiled)', () => {
  test('copies each tier without its question, model or the other answer', async () => {
    resetState();
    seedAnswers();
    const ctx = await mountGhost();
    const copied = [];
    Object.defineProperty(navigator, 'clipboard', {
      configurable: true, value: { writeText: async (text) => copied.push(text) },
    });
    try {
      for (const tier of ['quick', 'full']) {
        document.querySelector(`#ghost-tier-${tier} .answer-copy`).click();
        await settle();
      }
      assert.deepEqual(copied, ['Quick answer visible.', 'Full answer visible.\n\nFull detail visible.']);
      assert.equal(get(store.toasts).at(-1).message, 'Answer copied');
    } finally { await teardown(ctx); }
  });

  test('copies the previous card and nested legacy history independently', async () => {
    resetState();
    seedAnswers();
    interviewSession.update((value) => ({
      ...value,
      tiers: { ...value.tiers, quick: { ...value.tiers.quick, state: 'running' } },
      history: [
        { id: 'old', tier: 'quick', question: 'Old question', answer: { answer: '  Old answer  ', details: ' Old details ' } },
        { id: 'prior', tier: 'quick', question: 'Prior question', answer: 'Prior answer', details: 'Prior details' },
      ],
    }));
    const ctx = await mountGhost();
    const copied = [];
    Object.defineProperty(navigator, 'clipboard', {
      configurable: true, value: { writeText: async (text) => copied.push(text) },
    });
    try {
      document.querySelector('#ghost-tier-quick .previous .answer-copy').click();
      document.querySelector('#ghost-tier-quick .tier-history').open = true;
      const item = document.querySelector('#ghost-tier-quick .history-item');
      item.open = true;
      item.querySelector('.answer-copy').click();
      await settle();
      assert.deepEqual(copied, ['Prior answer\n\nPrior details', 'Old answer\n\nOld details']);
    } finally { await teardown(ctx); }
  });

  test('streaming copy freezes the text visible at the click', async () => {
    resetState();
    seedAnswers();
    const ctx = await mountGhost();
    let copied;
    let finish;
    Object.defineProperty(navigator, 'clipboard', {
      configurable: true,
      value: { writeText: (text) => { copied = text; return new Promise((resolve) => { finish = resolve; }); } },
    });
    try {
      document.querySelector('#ghost-tier-quick .answer-copy').click();
      interviewSession.update((value) => ({
        ...value, tiers: { ...value.tiers, quick: { ...value.tiers.quick, draft: { answer: 'Later chunk', details: '' } } },
      }));
      await tick();
      assert.match(document.querySelector('#ghost-tier-quick').textContent, /Later chunk/);
      finish();
      await settle();
      assert.equal(copied, 'Quick answer visible.');
    } finally { await teardown(ctx); }
  });

  test('clipboard refusal reports failure and restores the copy button focus', async () => {
    resetState();
    seedAnswers();
    store.toasts.set([]);
    const ctx = await mountGhost();
    Object.defineProperty(navigator, 'clipboard', {
      configurable: true, value: { writeText: async () => { throw new Error('Clipboard denied'); } },
    });
    document.execCommand = () => false;
    try {
      const button = document.querySelector('#ghost-tier-full .answer-copy');
      button.focus();
      button.click();
      await settle();
      assert.equal(get(store.toasts).at(-1).kind, 'error');
      assert.equal(get(store.toasts).at(-1).message, 'Could not copy the answer.');
      assert.equal(document.activeElement, button);
      assert.equal(document.querySelector('textarea'), null, 'temporary clipboard control is removed');
    } finally { await teardown(ctx); }
  });

  test('hotkey recovery prevents duplicate presses and keeps persistent errors visible', async () => {
    resetState();
    seedAnswers();
    ghost.applyGhostState({ hotkeys_ok: false, hotkey_errors: [{ key: 'ghost.hotkeyInUse', params: { key: 'alt+1' } }] });
    let calls = 0;
    let finish;
    api.retry_interview_ghost_hotkeys = () => {
      calls++;
      return new Promise((resolve) => { finish = resolve; });
    };
    const ctx = await mountGhost();
    try {
      const button = document.querySelector('.hotkey-retry');
      assert.match(document.querySelector('.ghost-status').textContent, /alt\+1 is already in use/);
      button.click();
      button.click();
      await tick();
      assert.equal(calls, 1);
      assert.equal(button.disabled, true);
      assert.equal(button.getAttribute('aria-busy'), 'true');
      finish({ ok: false, state: { hotkeys_ok: false, hotkey_errors: [{ key: 'ghost.hotkeySystemError', params: { key: 'alt+1', code: 5 } }] } });
      await settle();
      await tick();
      assert.match(document.querySelector('.ghost-status').textContent, /error 5/);
      assert.equal(button.disabled, false);
      button.click();
      finish({ ok: true, state: { hotkeys_ok: true, hotkey_errors: [] } });
      await settle();
      await tick();
      assert.equal(document.querySelector('.hotkey-retry'), null);
      assert.equal(get(settings).interview_hotkey_quick_answer, 'alt+1');
    } finally { await teardown(ctx); }
  });
});

describe('Ghost preparation routes (compiled)', () => {
  test('preparation reuses the tier editor and saves the routes with its one Save', async () => {
    resetState({ enabled: false });
    store.transcriptionState.set('idle');
    store.batch.update((value) => ({ ...value, state: 'idle' }));
    store.settingsOpen.set(false);
    settings.update((value) => ({
      ...value, engine: 'nemotron', mode: 'online', live_transcription: true,
    }));
    const calls = [];
    api.set_interview_tier = async (...args) => {
      calls.push(args);
      return { ok: true };
    };
    api.set_interview_profile = async (profile) => ({ ok: true, profile });
    const editQuickModel = async (value) => {
      const model = document.querySelector('[aria-label="Quick: Primary model"]');
      assert.ok(model, 'quick model is editable in preparation');
      model.value = value;
      model.dispatchEvent(new Event('input', { bubbles: true }));
      await tick();
    };
    const reopen = async () => {
      document.querySelector('button.prepare').click();
      await tick();
      await settle();
    };
    const ctx = await mountPreparation();
    try {
      await reopen();
      assert.ok(document.querySelector('.prep-routes .ghost-settings'), 'route editor is embedded');
      assert.match(document.body.textContent, /Answer providers/);
      assert.match(document.body.textContent, /They are saved with the rest of the preparation/);
      assert.equal(document.querySelectorAll('.prep-routes .dropdown').length, 6, 'primary, fallback and reasoning per tier');
      assert.ok(document.querySelector('[aria-label="Quick: Reasoning"]'), 'quick reasoning level is selectable in preparation');
      assert.ok(document.querySelector('[aria-label="Full: Reasoning"]'), 'full reasoning level is selectable in preparation');
      assert.doesNotMatch(document.body.textContent, /Ghost shortcuts/, 'booleans/hotkeys stay in Settings');
      assert.equal(
        [...document.querySelectorAll('.prep-routes button')].some((button) => /^Save /.test(button.textContent.trim())),
        false, 'tiers have no Save of their own in preparation',
      );

      const savedModel = document.querySelector('[aria-label="Quick: Primary model"]').value;
      await editQuickModel('dropped-model');
      textButton('Discard changes').click();
      await tick();
      await reopen();
      assert.equal(calls.length, 0, 'an edit alone writes nothing');
      assert.equal(
        document.querySelector('[aria-label="Quick: Primary model"]').value, savedModel,
        'Discard drops the provider edit with the rest of the draft',
      );

      await editQuickModel('custom-model');
      textButton('Save preparation').click();
      await settle();
      await tick();
      assert.equal(calls.length, 1, 'only the edited tier is committed');
      assert.equal(calls[0][0], 'quick');
      assert.equal(calls[0][2], 'custom-model');
      assert.equal(calls[0][5], 'off', 'the tier route carries its reasoning level');
      assert.equal(get(settings).interview_quick_model, 'custom-model');
    } finally {
      await teardown(ctx);
    }
  });
});

describe('Ghost transcript sticky bottom (compiled)', () => {
  function line(index) {
    return { speaker: 'them', start: index, end: index + 1, text: `Line ${index}` };
  }

  // jsdom has no layout: give the scroller a fixed geometry that grows with
  // every added line, and record the smooth return.
  function stubScroller(list, { complete = true } = {}) {
    const geometry = { top: 0, height: 1000, client: 200 };
    Object.defineProperty(list, 'scrollHeight', { configurable: true, get: () => geometry.height });
    Object.defineProperty(list, 'clientHeight', { configurable: true, get: () => geometry.client });
    Object.defineProperty(list, 'scrollTop', {
      configurable: true,
      get: () => geometry.top,
      set: (value) => { geometry.top = Math.max(0, Math.min(value, geometry.height - geometry.client)); },
    });
    const smooth = [];
    list.scrollTo = (options) => {
      smooth.push(options.behavior);
      // An incomplete stub leaves the animation in flight for the test to drive.
      if (complete) geometry.top = geometry.height - geometry.client;
    };
    return { geometry, smooth };
  }

  test('a scroll into history returns to the latest line after the reading pause', async () => {
    resetState();
    seedActions();
    const ctx = await mountGhost();
    try {
      const list = document.querySelector('.conversation-list');
      const { geometry, smooth } = stubScroller(list);
      liveTranscript.set([line(0), line(1)]);
      await tick();
      assert.equal(geometry.top, 800, 'follows the latest line');

      mock.timers.enable({ apis: ['setTimeout', 'Date'] });
      list.dispatchEvent(new window.WheelEvent('wheel', { deltaY: -120, bubbles: true }));
      geometry.top = 300;
      list.dispatchEvent(new window.Event('scroll'));

      geometry.height = 1100;
      liveTranscript.update((value) => [...value, line(2)]);
      await tick();
      assert.equal(geometry.top, 300, 'new text does not interrupt reading at once');

      mock.timers.tick(GHOST_FOLLOW_RETURN_MS - 1);
      assert.equal(geometry.top, 300, 'still inside the reading pause');
      mock.timers.tick(1);
      assert.equal(geometry.top, 900, 'returned to the latest line');
      assert.deepEqual(smooth, ['smooth'], 'the return animates when motion is allowed');

      geometry.height = 1200;
      liveTranscript.update((value) => [...value, line(3)]);
      await tick();
      assert.equal(geometry.top, 1000, 'follows new text again after the return');
    } finally {
      mock.timers.reset();
      await teardown(ctx);
    }
  });

  test('without new text a reader in history stays put', async () => {
    resetState();
    seedActions();
    const ctx = await mountGhost();
    try {
      const list = document.querySelector('.conversation-list');
      const { geometry } = stubScroller(list);
      liveTranscript.set([line(0), line(1)]);
      await tick();

      mock.timers.enable({ apis: ['setTimeout', 'Date'] });
      list.dispatchEvent(new window.WheelEvent('wheel', { deltaY: -120, bubbles: true }));
      geometry.top = 300;
      list.dispatchEvent(new window.Event('scroll'));
      mock.timers.tick(GHOST_FOLLOW_RETURN_MS * 3);
      assert.equal(geometry.top, 300, 'silence never yanks the reader back');
    } finally {
      mock.timers.reset();
      await teardown(ctx);
    }
  });

  test('a held pointer postpones the return; release or lost focus ends the hold', async () => {
    resetState();
    seedActions();
    const ctx = await mountGhost();
    try {
      const list = document.querySelector('.conversation-list');
      const { geometry } = stubScroller(list);
      liveTranscript.set([line(0), line(1)]);
      await tick();

      mock.timers.enable({ apis: ['setTimeout', 'Date'] });
      list.dispatchEvent(new window.Event('pointerdown', { bubbles: true }));
      geometry.top = 300;
      list.dispatchEvent(new window.Event('scroll'));
      geometry.height = 1100;
      liveTranscript.update((value) => [...value, line(2)]);
      await tick();
      mock.timers.tick(GHOST_FOLLOW_RETURN_MS * 2);
      assert.equal(geometry.top, 300, 'no return while the scrollbar is held');

      window.dispatchEvent(new window.Event('blur'));
      mock.timers.tick(GHOST_FOLLOW_RETURN_MS - 1);
      assert.equal(geometry.top, 300, 'losing focus restarts the reading pause');
      mock.timers.tick(1);
      assert.equal(geometry.top, 900, 'returned once the hold ended and the pause passed');
    } finally {
      mock.timers.reset();
      await teardown(ctx);
    }
  });

  // Shared setup: away in history with new text waiting, return just started.
  async function startReturn(list, geometry) {
    liveTranscript.set([line(0), line(1)]);
    await tick();
    mock.timers.enable({ apis: ['setTimeout', 'Date'] });
    list.dispatchEvent(new window.WheelEvent('wheel', { deltaY: -120, bubbles: true }));
    geometry.top = 300;
    list.dispatchEvent(new window.Event('scroll'));
    geometry.height = 1100;
    liveTranscript.update((value) => [...value, line(2)]);
    await tick();
    mock.timers.tick(GHOST_FOLLOW_RETURN_MS);
  }

  test('scrolling up during the smooth return hands the scroller back', async () => {
    resetState();
    seedActions();
    const ctx = await mountGhost();
    try {
      const list = document.querySelector('.conversation-list');
      const { geometry, smooth } = stubScroller(list, { complete: false });
      await startReturn(list, geometry);
      assert.deepEqual(smooth, ['smooth'], 'return started');

      geometry.top = 600;
      list.dispatchEvent(new window.Event('scroll'));
      geometry.top = 400;
      list.dispatchEvent(new window.Event('scroll'));

      geometry.height = 1200;
      liveTranscript.update((value) => [...value, line(3)]);
      await tick();
      assert.equal(geometry.top, 400, 'PageUp mid-return is not swallowed by the animation guard');
    } finally {
      mock.timers.reset();
      await teardown(ctx);
    }
  });

  test('pressing on the text mid-return stops it so a selection stays put', async () => {
    resetState();
    seedActions();
    const ctx = await mountGhost();
    try {
      const list = document.querySelector('.conversation-list');
      const { geometry, smooth } = stubScroller(list, { complete: false });
      await startReturn(list, geometry);
      geometry.top = 600;
      list.dispatchEvent(new window.Event('scroll'));

      list.querySelector('.line .text').dispatchEvent(new window.Event('pointerdown', { bubbles: true }));
      geometry.height = 1200;
      liveTranscript.update((value) => [...value, line(3)]);
      await tick();
      assert.equal(geometry.top, 600, 'new text does not drag the text under the pointer');

      window.dispatchEvent(new window.Event('pointerup'));
      mock.timers.tick(GHOST_FOLLOW_RETURN_MS);
      assert.equal(smooth.length, 2, 'returns again after the release and a reading pause');
    } finally {
      mock.timers.reset();
      await teardown(ctx);
    }
  });

  test('an interrupted return without scroll events stops following when its guard ends', async () => {
    resetState();
    seedActions();
    const ctx = await mountGhost();
    try {
      const list = document.querySelector('.conversation-list');
      const { geometry } = stubScroller(list, { complete: false });
      await startReturn(list, geometry);
      mock.timers.tick(2000);

      geometry.height = 1200;
      liveTranscript.update((value) => [...value, line(3)]);
      await tick();
      assert.equal(geometry.top, 300, 'a reader still away is not snapped to the bottom');
    } finally {
      mock.timers.reset();
      await teardown(ctx);
    }
  });
});

describe('Ghost opacity default in Settings', () => {
  // One DOM for both states: the compiled templates are cached from the first
  // jsdom document, so the states switch reactively instead of remounting.
  test('the slider is refused only while Ghost is on and transparency is unsupported', async () => {
    resetState();
    ghost.applyGhostState({ enabled: false, background_opacity_supported: false });
    const ctx = installDom();
    const { GhostSettings } = await loadComponents(COMPONENT_SET);
    ctx.instance = mount(GhostSettings, { target: document.body });
    const slider = () => document.querySelector('input[type="range"][aria-describedby="ghost-opacity-status"]');
    const status = () => document.getElementById('ghost-opacity-status');
    try {
      await tick();
      await settle();
      // Off: the OS has not been asked, so support is unknown — usable, no warning.
      assert.equal(slider().disabled, false);
      assert.ok(!status().classList.contains('warn'), 'no "not supported" claim while Ghost is off');

      ghost.applyGhostState({ enabled: true, background_opacity_supported: false });
      await tick();
      assert.equal(slider().disabled, true, 'on and refused: disabled');
      assert.ok(status().classList.contains('warn'), 'and the warning says why');

      ghost.applyGhostState({ background_opacity_supported: true });
      await tick();
      assert.equal(slider().disabled, false, 'on and supported: usable again');
    } finally {
      ghost.applyGhostState({ enabled: true, background_opacity_supported: true });
      await teardown(ctx);
    }
  });
});

import { describe, test } from 'node:test';
import assert from 'node:assert/strict';
import { get } from 'svelte/store';
import { setupPywebviewMock } from './helpers.mjs';

const api = setupPywebviewMock();

const store = await import('../src/lib/store.js');
const ghost = await import('../src/lib/ghost.js');
const { applyEvent } = await import('../src/lib/bridge.js');
const { setupJsdom, loadComponents } = await import('./svelte-components.mjs');
const { mount, unmount, tick } = await import('./svelte-client.mjs');
const { emptySession } = await import('../src/lib/interview.js');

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
  'components/GhostAnswer.svelte',
  'components/InterviewSetup.svelte',
  'components/Dialog.svelte',
  'components/Dropdown.svelte',
  'components/GhostSettings.svelte',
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
  interviewSession.set(emptySession());
  liveTranscript.set([]);
  liveUnstable.set({ me: null, them: null });
}

function textButton(label) {
  return [...document.querySelectorAll('button')].find(
    (button) => button.textContent.trim() === label,
  );
}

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
      assert.deepEqual(calls, [['', 'quick']], 'Quick sends the current conversation');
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
        bubbles: true, screenX: 130, screenY: 70,
      }));
      assert.deepEqual(ctx.dragCalls[0], ['pywebviewMoveWindow', [30, 20], 'move']);
      window.dispatchEvent(new MouseEvent('mouseup', { bubbles: true }));
      window.dispatchEvent(new MouseEvent('mousemove', {
        bubbles: true, screenX: 200, screenY: 90,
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
  test('preparation reuses the tier editor and saves each route separately', async () => {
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
    const ctx = await mountPreparation();
    try {
      document.querySelector('button.prepare').click();
      await tick();
      await settle();
      assert.ok(document.querySelector('.prep-routes .ghost-settings'), 'route editor is embedded');
      assert.match(document.body.textContent, /Answer providers/);
      assert.match(document.body.textContent, /Discarding the interview profile does not undo saved tier settings/);
      assert.equal(document.querySelectorAll('.prep-routes .dropdown').length, 4, 'primary and fallback per tier');
      assert.doesNotMatch(document.body.textContent, /Ghost shortcuts/, 'booleans/hotkeys stay in Settings');

      const model = document.querySelector('[aria-label="Quick: Primary model"]');
      assert.ok(model, 'quick model is editable in preparation');
      model.value = 'custom-model';
      model.dispatchEvent(new Event('input', { bubbles: true }));
      await tick();
      textButton('Save Quick').click();
      await settle();
      await tick();
      assert.equal(calls.length, 1, 'only the explicitly saved tier is committed');
      assert.equal(calls[0][0], 'quick');
      assert.equal(calls[0][2], 'custom-model');
      assert.equal(get(settings).interview_quick_model, 'custom-model');

      textButton('Discard changes').click();
      await tick();
      document.querySelector('button.prepare').click();
      await tick();
      await settle();
      assert.equal(
        document.querySelector('[aria-label="Quick: Primary model"]').value,
        'custom-model',
        'discarding the profile draft does not undo a saved tier route',
      );
    } finally {
      await teardown(ctx);
    }
  });
});

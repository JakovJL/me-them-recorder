import { test, describe, before, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import { get } from 'svelte/store';
import { mount, unmount, tick } from './svelte-client.mjs';
import { setupJsdom, loadComponents } from './svelte-components.mjs';

// The module calls the same live setters as Settings → Transcription, so the
// mock must answer them. Unlike helpers.setupPywebviewMock (which replaces
// globalThis.window with a bare object and would break the Dropdown's
// window.addEventListener), the mock lives on the real jsdom window.
const dom = setupJsdom();
dom.window.pywebview = {
  api: {
    set_engine: async (engine, model) => ({
      ok: true,
      engine,
      model: model || { local: 'medium', groq: 'whisper-large-v3-turbo', nemotron: 'nemotron-3.5-asr-streaming-0.6b-Q4_K_M' }[engine],
      local_engine: engine === 'groq' ? 'local' : engine,
      live_transcription: engine === 'nemotron',
      live_transcription_method: engine === 'nemotron' ? 'streaming' : 'chunked',
      model_values: [],
    }),
    set_live_transcription: async (value) => ({ ok: true, value }),
    set_live_transcription_method: async (value) => ({ ok: true, value }),
    set_live_streaming_model: async (value) => ({ ok: true, value }),
    download_live_runtime: async () => ({ ok: true }),
    download_live_model: async () => ({ ok: true }),
    cancel_live_download: async () => ({ ok: true }),
    ask_live_question: async (question) => ({ ok: true, recent_questions: [question] }),
  },
};

const { settings, settingsOpen, desiredSettingsSection, modelsState, liveLag, liveLagKnown, recState,
  liveQuestionState, liveQuestionError, liveQuestionHistory, analysisState,
  liveTranscript, currentMeeting, hasTranscript, view, transcript, analysis,
  questionHistory, meetingTab, transcriptionState, batch, storage, devices,
  interviewSession } = await import('../src/lib/store.js');
// Locks come from the backend admission table; mirror it from the work state.
await (await import('./helpers.mjs')).mirrorAdmission();

let components;
before(async () => {
  // One call: the compiled lucide stub is cached by URL, so a second
  // loadComponents would keep serving the first run's icon exports.
  components = await loadComponents([
    'components/Sidebar.svelte',
    'components/Dropdown.svelte',
    'components/LivePanel.svelte',
    'components/GlossaryRow.svelte',
    'components/SidebarSummary.svelte',
    'components/HistoryFilters.svelte',
    'components/MeetingsCalendar.svelte',
    'components/AiHelperRow.svelte',
    'components/Expandable.svelte',
    'components/GlossaryCounter.svelte',
    'components/GlossaryHubDialog.svelte',
    'components/GlossaryBudget.svelte',
    'components/GlossaryEditor.svelte',
    'components/GlossaryExternalDraftDialog.svelte',
    'components/TemplatePickerDialog.svelte',
    'components/Dialog.svelte',
  ]);
});

beforeEach(() => {
  settingsOpen.set(false);
  desiredSettingsSection.set(null);
  settings.update((s) => ({
    ...s,
    mode: 'call',
    engine: 'local',
    model: 'medium',
    local_engine: 'local',
    groq_model_values: ['whisper-large-v3-turbo'],
    live_transcription: false,
    live_transcription_method: 'chunked',
    live_streaming_model: 'nemotron-3.5-asr-streaming-0.6b-Q4_K_M',
  }));
  modelsState.update((s) => ({
    ...s,
    models: [
      { id: 'whisper-small', kind: 'whisper', size_id: 'small', name: 'Whisper small', downloaded: false, approx_bytes: 480, languages: null },
      { id: 'whisper-medium', kind: 'whisper', size_id: 'medium', name: 'Whisper medium', downloaded: true, approx_bytes: 1500, languages: null },
    ],
    live_streaming: {
      ...(s.live_streaming || {}),
      models: [{ id: 'nemotron-3.5-asr-streaming-0.6b-Q4_K_M', quant: 'Q4_K_M', downloaded: false, download_bytes: 495, languages: ['auto'] }],
      runtime: { ready: true, version: '1', error: null },
      download: null,
    },
  }));
});

function render() {
  const instance = mount(components.Sidebar, { target: document.body });
  return {
    instance,
    cleanup() {
      unmount(instance);
      document.body.innerHTML = '';
    },
  };
}

function modelRoot() {
  return document.getElementById(document.querySelector('#model').getAttribute('aria-controls'));
}

describe('BUG-009: return to the current meeting without reloading files', () => {
  test('an unsaved workspace retains transcript, summary, QA and selected tab', async () => {
    recState.set('idle');
    transcriptionState.set('idle');
    const text = [{ start: 0, end: 1, text: 'Unsaved words' }];
    const summary = { summary: 'Unsaved summary' };
    const questions = [{ question: 'Q', answer: 'Unsaved answer' }];
    currentMeeting.set({ stem: 'unsaved_meeting' });
    hasTranscript.set(true);
    transcript.set(text);
    analysis.set(summary);
    questionHistory.set(questions);
    meetingTab.set('summary');
    let loads = 0;
    dom.window.pywebview.api.load_meeting = async () => { loads += 1; throw new Error('Must not reload'); };
    const { cleanup } = render();
    try {
      for (const origin of ['recorder', 'history']) {
        view.set(origin);
        await tick();
        document.querySelector('.current-meeting').click();
        await tick();
        assert.equal(get(view), 'transcript');
        assert.equal(get(meetingTab), 'summary');
        assert.equal(get(transcript), text);
        assert.equal(get(analysis), summary);
        assert.equal(get(questionHistory), questions);
      }
      assert.equal(loads, 0);
    } finally { cleanup(); }
  });

  test('no return action exists without a current transcript', async () => {
    hasTranscript.set(false);
    currentMeeting.set({ stem: 'empty_meeting' });
    const { cleanup } = render();
    try {
      assert.equal(document.querySelector('.current-meeting'), null);
      hasTranscript.set(true);
      currentMeeting.set(null);
      await tick();
      assert.equal(document.querySelector('.current-meeting'), null);
    } finally { cleanup(); }
  });

  test('navigation stays available while saving and during a final pass', async () => {
    // Owner decision 2026-11-27: the views are never locked; a save error
    // with Retry follows the user on every view (RecoveryBanner).
    currentMeeting.set({ stem: 'meeting' });
    hasTranscript.set(true);
    view.set('recorder');
    recState.set('saving');
    const { cleanup } = render();
    try {
      assert.equal(document.querySelector('.current-meeting').disabled, false);
      document.querySelector('.current-meeting').click();
      assert.equal(get(view), 'transcript');
      view.set('recorder');
      recState.set('idle');
      transcriptionState.set('running');
      await tick();
      assert.equal(document.querySelector('.current-meeting').disabled, false);
      assert.equal(document.querySelector('.settings-toggle').disabled, false,
        'Settings always opens; its sections lock their own controls');
    } finally {
      recState.set('idle');
      transcriptionState.set('idle');
      currentMeeting.set(null);
      hasTranscript.set(false);
      cleanup();
    }
  });
});

describe('BUG-007: a running batch locks the sidebar but not navigation', () => {
  const IDLE_BATCH = {
    state: 'idle', total: 0, done: 0, failed: 0, cancelled: 0,
    current: null, current_name: '', jobs: [],
  };
  const IDLE_STORAGE = {
    bytes: 0, limit_bytes: 5 * 1024 ** 3, ratio: 0, over_limit: false, count: 0, path: '',
  };

  function setRunningBatch() {
    batch.set({
      state: 'running', total: 2, done: 1, failed: 0, cancelled: 0,
      current: 1, current_name: 'second.wav',
      jobs: [
        { name: 'first.wav', status: 'done', error: null, progress: null },
        { name: 'second.wav', status: 'running', error: null, progress: [3, 10] },
      ],
    });
  }

  test('configuration locks while Recording and History stay reachable', async () => {
    recState.set('idle');
    transcriptionState.set('idle');
    analysisState.set('idle');
    storage.set({ ...IDLE_STORAGE, count: 3 });
    currentMeeting.set({ stem: 'meeting' });
    hasTranscript.set(true);
    let engineCalls = 0;
    const originalSetEngine = dom.window.pywebview.api.set_engine;
    dom.window.pywebview.api.set_engine = async (...args) => {
      engineCalls += 1;
      return originalSetEngine(...args);
    };
    setRunningBatch();
    const { cleanup } = render();
    try {
      await tick();
      for (const id of ['model', 'language', 'mic', 'loopback']) {
        assert.equal(document.getElementById(id).disabled, true, `${id} is locked during the batch`);
      }
      assert.ok([...document.querySelectorAll('.mode-tile')].every((b) => b.disabled), 'the mode tiles join the batch lock');
      assert.ok(
        [...document.querySelectorAll('.type-seg button')].every((b) => b.disabled),
        'the Type segment joins the batch lock',
      );
      assert.ok(
        [...document.querySelectorAll('.live-seg button')].every((b) => b.disabled),
        'the live controls join the batch lock',
      );
      assert.equal(document.querySelector('.settings-toggle').disabled, false,
        'Settings always opens; its sections lock their own controls');

      // Handler guards, not just the disabled attribute: a synthetic click
      // must not reach the bridge and must not optimistically mutate stores.
      document.querySelectorAll('.type-seg button')[1].click();
      await tick();
      assert.equal(engineCalls, 0, 'no set_engine call during the batch');
      assert.equal(get(settings).engine, 'local', 'no optimistic engine switch');

      const navButtons = [...document.querySelectorAll('nav button')];
      const recordBtn = navButtons.find((b) => b.textContent.includes('Record'));
      const historyBtn = navButtons.find((b) => b.textContent.includes('History'));
      assert.equal(recordBtn.disabled, false, 'Recording stays reachable');
      assert.equal(historyBtn.disabled, false, 'History stays reachable');
      historyBtn.click();
      assert.equal(get(view), 'history');
      const returnBtn = document.querySelector('.current-meeting');
      assert.ok(returnBtn, 'the return-to-meeting action renders');
      assert.equal(returnBtn.disabled, false, 'returning to the workspace stays reachable');
      returnBtn.click();
      assert.equal(get(view), 'transcript');
    } finally {
      dom.window.pywebview.api.set_engine = originalSetEngine;
      batch.set(IDLE_BATCH);
      storage.set(IDLE_STORAGE);
      currentMeeting.set(null);
      hasTranscript.set(false);
      view.set('recorder');
      recState.set('idle');
      transcriptionState.set('idle');
      cleanup();
    }
  });

  test('the device picker cannot open or reach the bridge while the batch runs', async () => {
    const calls = [];
    const original = dom.window.pywebview.api.set_devices;
    dom.window.pywebview.api.set_devices = async (...args) => {
      calls.push(args);
      return { ok: true };
    };
    setRunningBatch();
    const before = { ...get(devices) };
    const { cleanup } = render();
    try {
      await tick();
      document.querySelector('#mic').click();
      await tick();
      assert.equal(document.querySelector('.list'), null, 'the locked picker stays closed');
      assert.deepEqual(calls, [], 'no set_devices call during the batch');
      assert.deepEqual(get(devices), before, 'no optimistic device mutation');
    } finally {
      dom.window.pywebview.api.set_devices = original;
      batch.set(IDLE_BATCH);
      cleanup();
    }
  });

  test('controls recover once the batch finishes', async () => {
    recState.set('idle');
    transcriptionState.set('idle');
    analysisState.set('idle');
    setRunningBatch();
    const { cleanup } = render();
    try {
      await tick();
      assert.equal(document.getElementById('model').disabled, true);
      batch.update((b) => ({ ...b, state: 'ready', current: null, current_name: '' }));
      await tick();
      for (const id of ['model', 'language', 'mic', 'loopback']) {
        assert.equal(document.getElementById(id).disabled, false, `${id} recovers after the batch`);
      }
      assert.ok([...document.querySelectorAll('.mode-tile')].every((b) => !b.disabled), 'the mode tiles recover too');
      assert.ok(
        [...document.querySelectorAll('.type-seg button')].every((b) => !b.disabled),
        'the Type segment recovers too',
      );
    } finally {
      batch.set(IDLE_BATCH);
      cleanup();
    }
  });
});

describe('sidebar type and model selector', () => {
  for (const state of ['recording', 'paused']) {
    test(`BUG-006: ${state} locks configuration while History remains available`, async () => {
      recState.set(state);
      transcriptionState.set('idle');
      analysisState.set('idle');
      const { cleanup } = render();
      try {
        await tick();
        for (const id of ['model', 'language', 'mic', 'loopback']) {
          assert.equal(document.getElementById(id).disabled, true, `${id} is locked`);
        }
        assert.ok([...document.querySelectorAll('.mode-tile')].every((b) => b.disabled), 'the mode tiles are locked');
        assert.ok(document.querySelector('.locked-note'), 'one line explains the lock');
        assert.equal(
          document.querySelector('.summary .sum-head').getAttribute('aria-expanded'), 'false',
          'the transcription summary stays folded behind its lock',
        );
        assert.ok([...document.querySelectorAll('.type-seg button')].every((b) => b.disabled));
        const history = [...document.querySelectorAll('nav button')]
          .find((b) => b.textContent.includes('History'));
        assert.ok(history);
        assert.equal(history.disabled, false);
        history.click();
        assert.equal(get(view), 'history');
      } finally {
        recState.set('idle');
        view.set('recorder');
        cleanup();
      }
    });
  }

  test('renders the Type segment and the model dropdown', async () => {
    const { cleanup } = render();
    const typeButtons = [...document.querySelectorAll('.type-seg button')];
    assert.deepEqual(typeButtons.map((b) => b.textContent.trim()), ['Local', 'Cloud']);
    assert.ok(document.querySelector('#model'), 'one unified model selector');
    assert.equal(document.querySelector('#engine'), null, 'no separate engine dropdown');
    cleanup();
  });

  test('switching to Cloud selects the Groq engine', async () => {
    const calls = [];
    dom.window.pywebview.api.set_engine = async (engine, model) => {
      calls.push(['set_engine', engine, model]);
      return {
        ok: true, engine: 'groq', model: 'whisper-large-v3-turbo',
        local_engine: 'local', live_transcription: false,
        live_transcription_method: 'chunked', model_values: [],
      };
    };
    const { cleanup } = render();
    document.querySelectorAll('.type-seg button')[1].click();
    await tick();
    await tick();
    assert.deepEqual(calls, [['set_engine', 'groq', undefined]]);
    assert.equal(get(settings).engine, 'groq');
    cleanup();
  });

  test('missing local models carry a download icon; downloaded ones do not', async () => {
    const { cleanup } = render();
    document.querySelector('#model').click();
    await tick();
    const rows = [...modelRoot().querySelectorAll('li[role="option"]')];
    const rowFor = (text) => rows.find((row) => row.textContent.includes(text));
    assert.ok(rowFor('Whisper small').querySelector('.opt-icon'), 'missing model badged');
    assert.equal(rowFor('Whisper medium').querySelector('.opt-icon'), null, 'downloaded model clean');
    cleanup();
  });

  test('Nemotron hides the live control and states streaming is always on', async () => {
    settings.update((s) => ({
      ...s,
      engine: 'nemotron',
      model: 'nemotron-3.5-asr-streaming-0.6b-Q4_K_M',
      live_transcription: true,
      live_transcription_method: 'streaming',
    }));
    const { cleanup } = render();
    assert.equal(document.querySelector('.live-seg'), null);
    assert.match(
      document.querySelector('.field.live .live-note').textContent,
      /always on/i,
    );
    cleanup();
  });

  test('Whisper offers Off | By chunks and chunked turns live on', async () => {
    settings.update((s) => ({
      ...s,
      engine: 'local',
      model: 'medium',
      live_transcription: false,
      live_transcription_method: 'chunked',
    }));
    const { cleanup } = render();
    const buttons = [...document.querySelectorAll('.live-seg button')];
    assert.deepEqual(buttons.map((b) => b.textContent.trim()), ['Off', 'By chunks']);
    buttons[1].click();
    await tick();
    assert.equal(get(settings).live_transcription, true);
    assert.equal(get(settings).live_transcription_method, 'chunked');
    cleanup();
  });

  test('room mode disables chunked live and shows the Call/Online hint', async () => {
    settings.update((s) => ({ ...s, mode: 'room', engine: 'local', model: 'medium' }));
    const { cleanup } = render();
    const [off, chunked] = document.querySelectorAll('.live-seg button');
    assert.equal(off.disabled, false);
    assert.equal(chunked.disabled, true);
    assert.match(document.querySelector('.live-note').textContent, /Room mode/);
    cleanup();
  });

  test('live settings link pre-selects the live block of Speech recognition', async () => {
    const { cleanup } = render();
    document.querySelector('.field.live .row-head .btn-link').click();
    await tick();
    assert.equal(get(settingsOpen), true);
    assert.equal(get(desiredSettingsSection), 'live');
    cleanup();
  });

  test('a running analysis locks no capture setting', async () => {
    // A summary or question never reads the capture settings: the engine,
    // model and language pick only shape the NEXT transcription, and since
    // stage 2 of the admission plan (2026-11-27) mode and devices do not wait
    // for the summary either.
    analysisState.set('running');
    const { cleanup } = render();
    try {
      const typeButtons = [...document.querySelectorAll('.type-seg button')];
      assert.equal(typeButtons.every((b) => !b.disabled), true,
        'the Type segment stays live during a summary');
      assert.equal(document.querySelector('#model').disabled, false,
        'the model picker stays live during a summary');
      assert.equal(document.querySelector('#language').disabled, false,
        'the language picker stays live during a summary');
      assert.ok([...document.querySelectorAll('.mode-tile')].every((b) => !b.disabled),
        'mode stays selectable during a summary');
      assert.equal(document.querySelector('#mic').disabled, false);
      assert.equal(document.querySelector('#loopback').disabled, false);
    } finally {
      cleanup();
      analysisState.set('idle');
    }
  });
});

describe('mode tiles', () => {
  const tiles = () => [...document.querySelectorAll('.mode-tile')];

  test('four tiles carry the short labels in reading order and the hint as a tooltip', async () => {
    settings.update((s) => ({ ...s, mode: 'call' }));
    const { cleanup } = render();
    try {
      await tick();
      assert.deepEqual(
        tiles().map((tile) => tile.querySelector('.mode-label').textContent),
        ['Call', 'In-person', 'Group call', 'Interview'],
      );
      const expected = {
        Call: 'Mic + system audio',
        Interview: 'Microphone and system audio with live interview suggestions. Uses the streaming Nemotron model.',
        'In-person': 'One mic records everyone — voices are labeled',
        'Group call': 'Mic + system audio — every speaker is labeled',
      };
      for (const tile of tiles()) {
        const label = tile.querySelector('.mode-label').textContent;
        assert.equal(tile.getAttribute('title'), expected[label], `${label} explains itself`);
      }
      assert.equal(document.querySelector('.mode-hint').textContent, expected.Call,
        'the hint of the selected mode reads under the tiles');
    } finally {
      cleanup();
    }
  });

  test('the selected tile is the checked radio', async () => {
    settings.update((s) => ({ ...s, mode: 'call' }));
    const { cleanup } = render();
    try {
      await tick();
      const checked = tiles().filter((tile) => tile.getAttribute('aria-checked') === 'true');
      assert.equal(checked.length, 1);
      assert.equal(checked[0].dataset.mode, 'call');
      assert.ok(checked[0].classList.contains('active'));
    } finally {
      cleanup();
    }
  });

  test('picking Interview on a non-streaming engine adopts the engine from the reply', async () => {
    settings.update((s) => ({ ...s, mode: 'call', engine: 'native', local_engine: 'native', model: 'parakeet-tdt-0.6b-v3-Q8_0' }));
    const calls = [];
    dom.window.pywebview.api.set_mode = async (mode) => {
      calls.push(mode);
      return {
        ok: true,
        mode,
        engine: 'nemotron',
        model: 'nemotron-3.5-asr-streaming-0.6b-Q4_K_M',
        local_engine: 'nemotron',
        live_transcription: true,
        live_transcription_method: 'streaming',
      };
    };
    const { cleanup } = render();
    try {
      await tick();
      tiles().find((tile) => tile.dataset.mode === 'interview').click();
      for (let i = 0; i < 5; i += 1) await tick();
      assert.deepEqual(calls, ['interview']);
      const current = get(settings);
      assert.equal(current.mode, 'interview');
      assert.equal(current.engine, 'nemotron');
      assert.equal(current.live_transcription, true);
      assert.equal(current.live_transcription_method, 'streaming');
    } finally {
      delete dom.window.pywebview.api.set_mode;
      settings.update((s) => ({ ...s, mode: 'call' }));
      cleanup();
    }
  });

  test('a hint-less option renders without the «!» affordance', async () => {
    const instance = mount(components.Dropdown, {
      target: document.body,
      props: {
        id: 'plain',
        value: 'x',
        options: [
          { value: 'x', label: 'X' },
          { value: 'y', label: 'Y', hint: 'Only when needed' },
        ],
      },
    });
    try {
      document.querySelector('#plain').click();
      await tick();
      const rows = [...document.querySelectorAll('.list li[role="option"]')];
      assert.equal(rows[0].querySelector('.opt-hint'), null);
      assert.ok(
        rows[1].querySelector('.opt-hint'),
        'the contract renders hints when passed',
      );
    } finally {
      unmount(instance);
      document.body.innerHTML = '';
    }
  });
});

describe('live drawer visibility and lag strip', () => {
  function renderPanel(mode = 'call', interviewEnabled = false) {
    // The drawer only mounts while a supported two-channel capture is live.
    settings.update((s) => ({
      ...s, mode, live_transcription: true, live_transcription_method: 'streaming',
    }));
    interviewSession.update((s) => ({ ...s, enabled: interviewEnabled }));
    recState.set('recording');
    liveLagKnown.set(false);
    liveLag.set(0);
    const instance = mount(components.LivePanel, { target: document.body });
    return {
      cleanup() {
        unmount(instance);
        recState.set('idle');
        interviewSession.update((s) => ({ ...s, enabled: false }));
        document.body.innerHTML = '';
      },
    };
  }

  test('BUG-026: Interview mode keeps live transcript visible with its scenario enabled', async () => {
    const { cleanup } = renderPanel('interview', true);
    await tick();
    assert.ok(document.querySelector('.live-drawer'));
    assert.equal(document.querySelector('.qa-composer-wrap'), null);
    cleanup();
  });

  test('shows nothing for an engine that does not measure lag', async () => {
    // The chunked worker never reports one, so a permanent "0 s behind" strip
    // would be a claim the app cannot make.
    const { cleanup } = renderPanel();
    await tick();
    assert.equal(document.querySelector('.live-lag-strip'), null);
    cleanup();
  });

  test('shows the reading while the text keeps up, without alarming', async () => {
    const { cleanup } = renderPanel();
    liveLagKnown.set(true);
    liveLag.set(0.4);
    await tick();

    const strip = document.querySelector('.live-lag-strip');
    assert.ok(strip, 'the number must be visible so it can be trusted');
    assert.match(strip.textContent, /0\.4/, 'sub-second readings need a decimal');
    assert.equal(strip.classList.contains('live-behind'), false, 'not a warning yet');
    assert.equal(
      strip.getAttribute('role'),
      null,
      'not a live region: a once-per-second announcement would flood the screen reader',
    );
    cleanup();
  });

  test('switches to a warning tone once the drawer stops being live', async () => {
    const { cleanup } = renderPanel();
    liveLagKnown.set(true);
    liveLag.set(42);
    await tick();

    const strip = document.querySelector('.live-lag-strip');
    assert.ok(strip);
    assert.match(strip.textContent, /42/);
    assert.equal(strip.classList.contains('live-behind'), true);
    cleanup();
  });

  test('falls back out of the warning tone when recognition catches up', async () => {
    const { cleanup } = renderPanel();
    liveLagKnown.set(true);
    liveLag.set(30);
    await tick();
    assert.equal(document.querySelector('.live-lag-strip').classList.contains('live-behind'), true);

    liveLag.set(0.2);
    await tick();
    const strip = document.querySelector('.live-lag-strip');
    assert.ok(strip, 'the reading stays visible');
    assert.equal(strip.classList.contains('live-behind'), false);
    cleanup();
  });
});

describe('live drawer questions', () => {
  test('BUG-014: clicking an HH:MM:SS citation reveals the matching live line', async () => {
    settings.update((s) => ({ ...s, mode: 'call', live_transcription: true }));
    recState.set('recording');
    liveTranscript.set([
      { start: 0, end: 1, text: 'Beginning', speaker: 'me' },
      { start: 135, end: 140, text: 'The cited statement', speaker: 'them' },
    ]);
    liveQuestionHistory.set([{
      question: 'Where?', answer: { answer: 'Here', evidence: [{ timestamp: '00:02:15', excerpt: 'The cited statement' }] },
    }]);
    let revealed;
    const previousScroll = dom.window.HTMLElement.prototype.scrollIntoView;
    dom.window.HTMLElement.prototype.scrollIntoView = function () { revealed = this; };
    const instance = mount(components.LivePanel, { target: document.body });
    try {
      await tick();
      const citation = document.querySelector('.qa-source');
      assert.ok(citation);
      citation.click();
      assert.equal(revealed?.dataset.start, '135');
      assert.equal(revealed?.classList.contains('evidence-highlight'), true);
    } finally {
      unmount(instance);
      dom.window.HTMLElement.prototype.scrollIntoView = previousScroll;
      liveQuestionHistory.set([]);
      document.body.innerHTML = '';
    }
  });
  function renderPanel() {
    settings.update((s) => ({
      ...s, mode: 'call', live_transcription: true, live_transcription_method: 'streaming',
    }));
    recState.set('recording');
    liveQuestionState.set('idle');
    liveQuestionError.set('');
    liveQuestionHistory.set([]);
    const instance = mount(components.LivePanel, { target: document.body });
    return {
      cleanup() {
        unmount(instance);
        recState.set('idle');
        liveQuestionState.set('idle');
        liveQuestionError.set('');
        liveQuestionHistory.set([]);
        document.body.innerHTML = '';
      },
    };
  }

  test('the retired draft note no longer renders in the drawer', async () => {
    const { cleanup } = renderPanel();
    await tick();
    assert.equal(document.querySelector('.qa-hint'), null, 'the hint element is gone');
    assert.doesNotMatch(document.body.textContent, /Draft — recognition/i,
      'the draft disclaimer must not come back through another path');
    cleanup();
  });

  test('a failed live question shows an alert card with a working Retry', async () => {
    const calls = [];
    const original = dom.window.pywebview.api.ask_live_question;
    dom.window.pywebview.api.ask_live_question = async (question) => {
      calls.push(question);
      return { ok: true, recent_questions: [question] };
    };
    const { cleanup } = renderPanel();
    try {
      await tick();
      const textarea = document.querySelector('.qa-composer textarea');
      textarea.value = 'Что решили по срокам?';
      textarea.dispatchEvent(new window.Event('input', { bubbles: true }));
      await tick();
      document.querySelector('.qa-send').click();
      await tick();
      await tick();
      assert.deepEqual(calls, ['Что решили по срокам?'], 'the ask reached the bridge');

      // The backend fails asynchronously after the ask returned.
      liveQuestionError.set({ key: 'error.unexpected', params: { message: 'boom' } });
      liveQuestionState.set('error');
      await tick();
      const card = document.querySelector('.qa-error.notice.danger');
      assert.ok(card, 'the silent failure now leaves a card in the thread');
      assert.equal(card.getAttribute('role'), null, 'the global announcer owns this error, not a second nested alert');
      assert.match(card.textContent, /boom/, 'the provider message is shown');
      const retry = card.querySelector('button');
      assert.ok(retry, 'Retry is offered for the last submitted question');
      retry.click();
      await tick();
      await tick();
      assert.deepEqual(calls, ['Что решили по срокам?', 'Что решили по срокам?'],
        'Retry re-asks the last question');
    } finally {
      dom.window.pywebview.api.ask_live_question = original;
      cleanup();
    }
  });

  test('the composer is a rounded field inside a bordered footer', async () => {
    // Variant A of the focus fix: the halo must have 12px of inset to draw
    // in, and the field (not the full-width strip) owns the border.
    const { cleanup } = renderPanel();
    await tick();
    const wrap = document.querySelector('.qa-composer-wrap');
    assert.ok(wrap && wrap.querySelector('.qa-composer.focus-halo textarea'),
      'round field with focus-halo lives inside the footer');
    cleanup();
  });
});

describe('live drawer scroll', () => {
  function renderPanel() {
    settings.update((s) => ({
      ...s, mode: 'call', live_transcription: true, live_transcription_method: 'streaming',
    }));
    recState.set('recording');
    liveTranscript.set([{ speaker: 'me', start: 0, end: 1, text: 'one' }]);
    const instance = mount(components.LivePanel, { target: document.body });
    return {
      cleanup() {
        unmount(instance);
        recState.set('idle');
        liveTranscript.set([]);
        document.body.innerHTML = '';
      },
    };
  }

  // jsdom computes no layout: pin the metrics the auto-follow math reads.
  function mockMetrics(el) {
    Object.defineProperty(el, 'scrollHeight', { configurable: true, value: 500 });
    Object.defineProperty(el, 'clientHeight', { configurable: true, value: 200 });
  }

  function addLine() {
    liveTranscript.update((items) => [
      ...items,
      { speaker: 'them', start: items.length + 1, end: items.length + 2, text: `line ${items.length + 1}` },
    ]);
  }

  test('wheel up wins the race against auto-follow', async () => {
    // The bug: updates land several times a second, and the async scroll
    // event let the next afterUpdate re-pin the list before `following`
    // flipped, so a manual scroll looked frozen.
    const { cleanup } = renderPanel();
    try {
      await tick();
      const list = document.querySelector('.live-list');
      mockMetrics(list);
      list.scrollTop = 300;
      list.dispatchEvent(new window.WheelEvent('wheel', { deltaY: -120, bubbles: true }));

      addLine();
      await tick();

      assert.equal(list.scrollTop, 300,
        'a new committed line must not re-pin the list after wheel-up');
    } finally {
      cleanup();
    }
  });

  test('scrolling back to the bottom re-arms auto-follow', async () => {
    const { cleanup } = renderPanel();
    try {
      await tick();
      const list = document.querySelector('.live-list');
      mockMetrics(list);
      list.scrollTop = 300;
      list.dispatchEvent(new window.WheelEvent('wheel', { deltaY: -120, bubbles: true }));
      addLine();
      await tick();
      assert.equal(list.scrollTop, 300);

      // Within the 24px return threshold: the scroll handler re-arms follow
      // and snaps to the newest line.
      list.scrollTop = 310;
      list.dispatchEvent(new window.Event('scroll'));
      assert.equal(list.scrollTop, 500, 'returning to the bottom snaps to the newest line');

      addLine();
      await tick();
      assert.equal(list.scrollTop, 500, 'follow stays on for later lines');
    } finally {
      cleanup();
    }
  });

  test('pointerdown on the scrollbar strip stops following immediately', async () => {
    const { cleanup } = renderPanel();
    try {
      await tick();
      const list = document.querySelector('.live-list');
      mockMetrics(list);
      list.scrollTop = 300;
      list.dispatchEvent(new window.PointerEvent('pointerdown', { pointerType: 'mouse', bubbles: true }));

      addLine();
      await tick();

      assert.equal(list.scrollTop, 300,
        'dragging the scrollbar must not be yanked back to the bottom');
    } finally {
      cleanup();
    }
  });

  test('clicking a line does not stop following', async () => {
    const { cleanup } = renderPanel();
    try {
      await tick();
      const list = document.querySelector('.live-list');
      mockMetrics(list);
      const line = list.querySelector('.line');
      line.dispatchEvent(new window.PointerEvent('pointerdown', { pointerType: 'mouse', bubbles: true }));

      addLine();
      await tick();

      assert.equal(list.scrollTop, 500,
        'selecting text is not a scroll intent: follow keeps the newest line visible');
    } finally {
      cleanup();
    }
  });
});

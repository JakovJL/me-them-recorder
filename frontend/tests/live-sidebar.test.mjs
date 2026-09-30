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
  },
};

const { settings, settingsOpen, desiredSettingsSection, modelsState, liveLag, liveLagKnown, recState } = await import('../src/lib/store.js');

let components;
before(async () => {
  // One call: the compiled lucide stub is cached by URL, so a second
  // loadComponents would keep serving the first run's icon exports.
  components = await loadComponents([
    'components/Sidebar.svelte',
    'components/Dropdown.svelte',
    'components/LivePanel.svelte',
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
  return document.querySelector('#model').closest('.dropdown');
}

describe('sidebar type and model selector', () => {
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
      document.querySelector('.module.live .live-note').textContent,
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

  test('live settings link pre-selects the Transcription section', async () => {
    const { cleanup } = render();
    document.querySelector('.module.live .row-head .btn-link').click();
    await tick();
    assert.equal(get(settingsOpen), true);
    assert.equal(get(desiredSettingsSection), 'transcription');
    cleanup();
  });
});

describe('mode dropdown: short labels with hints', () => {
  test('rows carry the short label and a «!» hint for every mode', async () => {
    const { cleanup } = render();
    document.querySelector('#mode').click();
    await tick();
    const options = [...document.querySelectorAll('.list li[role="option"]')];
    assert.deepEqual(
      options.map((o) => o.querySelector('.opt-text').textContent),
      ['Call', 'In-person', 'Group call'],
      'long parenthetical labels are gone',
    );
    const expected = {
      Call: 'Mic + system audio',
      'In-person': 'One mic records everyone — voices are labeled',
      'Group call': 'Mic + system audio — every speaker is labeled',
    };
    for (const option of options) {
      const label = option.querySelector('.opt-text').textContent;
      const bang = option.querySelector('.opt-hint');
      assert.ok(bang, `«!» present for ${label}`);
      assert.equal(bang.getAttribute('title'), expected[label]);
      const described = option.getAttribute('aria-describedby');
      assert.ok(described, `screen readers get the hint for ${label}`);
      assert.equal(document.getElementById(described).textContent, expected[label]);
    }
    cleanup();
  });

  test('the chosen row carries no right-side check', async () => {
    const { cleanup } = render();
    document.querySelector('#mode').click();
    await tick();
    const chosen = document.querySelector('.list li[role="option"].chosen');
    assert.ok(chosen, 'the selected mode row is marked');
    assert.equal(
      chosen.querySelectorAll('svg').length,
      0,
      'selection is color + weight, not a checkmark glyph',
    );
    assert.equal(document.querySelectorAll('.list svg').length, 0);
    cleanup();
  });

  test('the trigger keeps the short selected label and no «!»', async () => {
    const { cleanup } = render();
    assert.equal(document.querySelector('#mode .trigger-text').textContent, 'Call');
    assert.equal(
      document.querySelector('#mode .opt-hint'),
      null,
      'the hint affordance lives in the list only',
    );
    cleanup();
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

describe('live drawer lag strip', () => {
  function renderPanel() {
    // The drawer only mounts while a Call/Online capture is live.
    settings.update((s) => ({
      ...s, mode: 'call', live_transcription: true, live_transcription_method: 'streaming',
    }));
    recState.set('recording');
    liveLagKnown.set(false);
    liveLag.set(0);
    const instance = mount(components.LivePanel, { target: document.body });
    return {
      cleanup() {
        unmount(instance);
        recState.set('idle');
        document.body.innerHTML = '';
      },
    };
  }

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

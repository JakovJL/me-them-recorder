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
    live_transcription: false,
    live_transcription_method: 'chunked',
    live_streaming_model: 'nemotron-3.5-asr-streaming-0.6b-Q4_K_M',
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

function segButtons() {
  return [...document.querySelectorAll('.live-seg button')];
}

function modelDropdown() {
  return document.querySelector('#live-model');
}

describe('sidebar live transcription module', () => {
  test('renders Off / Chunked / Streaming with Off active by default', async () => {
    const { cleanup } = render();
    assert.deepEqual(
      segButtons().map((b) => b.textContent.trim()),
      ['Off', 'By chunks', 'Streaming'],
    );
    assert.equal(segButtons()[0].getAttribute('aria-pressed'), 'true');
    assert.equal(segButtons()[1].getAttribute('aria-pressed'), 'false');
    assert.equal(segButtons()[2].getAttribute('aria-pressed'), 'false');
    assert.equal(modelDropdown(), null, 'model picker hidden while live is off');
    cleanup();
  });

  test('Streaming turns live on and enables the model picker with an install row', async () => {
    const { cleanup } = render();
    segButtons()[2].click();
    await tick();

    assert.equal(get(settings).live_transcription, true);
    assert.equal(get(settings).live_transcription_method, 'streaming');
    assert.equal(segButtons()[2].getAttribute('aria-pressed'), 'true');
    assert.equal(segButtons()[0].getAttribute('aria-pressed'), 'false');
    // Model picker visible and enabled.
    assert.ok(modelDropdown(), 'model dropdown should be rendered');
    assert.equal(modelDropdown().disabled, false);
    // Runtime is missing in the test store → inline Download row.
    const installRows = [...document.querySelectorAll('.live-install')];
    assert.equal(installRows.length, 1, 'runtime row only (no catalog models in store)');
    assert.match(installRows[0].textContent, /Download/);
    cleanup();
  });

  test('Chunked disables the streaming model picker with the blocked note', async () => {
    const { cleanup } = render();
    segButtons()[2].click();
    await tick();
    segButtons()[1].click();
    await tick();

    assert.equal(get(settings).live_transcription, true);
    assert.equal(get(settings).live_transcription_method, 'chunked');
    assert.equal(segButtons()[1].getAttribute('aria-pressed'), 'true');
    // The picker stays visible but disabled, with an explanatory note.
    assert.equal(modelDropdown().disabled, true);
    const note = document.querySelector('.live-note.live-blocked');
    assert.ok(note, 'blocked note is shown');
    assert.match(note.textContent, /unavailable in chunked mode/);
    assert.equal(document.querySelector('.live-install'), null, 'install rows hidden in chunked mode');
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

  test('model picker stays disabled in chunked mode even when runtime is ready', async () => {
    modelsState.update((s) => ({
      ...s,
      live_streaming: {
        ...(s.live_streaming || {}),
        runtime: { ready: true, version: '1', error: null },
      },
    }));
    const { cleanup } = render();
    segButtons()[1].click();
    await tick();
    assert.equal(get(settings).live_transcription_method, 'chunked');
    assert.equal(modelDropdown().disabled, true);
    assert.equal(document.querySelector('.live-install'), null, 'no install row in chunked mode');
    cleanup();
  });

  test('room mode blocks chunked/streaming and shows the Call/Online hint', async () => {
    settings.update((s) => ({ ...s, mode: 'room' }));
    const { cleanup } = render();
    const [off, chunked, streaming] = segButtons();
    assert.equal(off.disabled, false, 'Off stays available to clean up the state');
    assert.equal(chunked.disabled, true);
    assert.equal(streaming.disabled, true);
    assert.match(document.querySelector('.live-note').textContent, /Room mode/);
    cleanup();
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

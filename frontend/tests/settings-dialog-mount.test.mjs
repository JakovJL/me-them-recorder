// Settings-dialog mount smoke test — the exact failure class that once shipped:
// two lost component declarations (`recommendedQuant` in the old ModelFamilyRow,
// `downloadLocalModel` in SettingsModelsSection) threw ReferenceError the moment
// the user opened Settings → Models, while `npm run build` stayed green (esbuild
// does not resolve identifiers) and no existing test mounted the dialog. This
// file mounts the FULL SettingsDialog — the component the app actually opens —
// and fails if the mount throws or the Models tab renders nothing. The static
// undeclared-reference guard (reference-check.test.mjs) complements this; the
// mount is ground truth.
import { test, describe, before } from 'node:test';
import assert from 'node:assert/strict';
import { get } from 'svelte/store';
import { mount, unmount, tick } from './svelte-client.mjs';
import { setupJsdom, loadComponents } from './svelte-components.mjs';

// Like tests/live-sidebar.test.mjs: the mock lives on the real jsdom window so
// the Dropdown's window.addEventListener keeps working. Every bridge method the
// dialog touches on mount answers ok; the Models tab renders from the primed
// modelsState store (the real app fills it via `models_state` events).
// A small honest inventory, shared by the bridge mock and the store priming
// (the store is filled directly: in the real app the bridge pushes a `models`
// event, which a static Proxy mock cannot replay).
const INVENTORY = {
  models: [
    { id: 'whisper-medium', kind: 'whisper', name: 'Whisper medium', size_id: 'medium', disk_bytes: 1530000000, downloaded: true },
    { id: 'whisper-large-v3-turbo', kind: 'whisper', name: 'Whisper large-v3-turbo', size_id: 'large-v3-turbo', disk_bytes: 1620000000, downloaded: false },
    { id: 'pyannote-3.1', kind: 'pyannote', name: 'pyannote 3.1', disk_bytes: 52000000, downloaded: false },
  ],
  runtime: { nvidia_gpu: true, gpu_name: 'NVIDIA GeForce RTX 3050', gpu_vram_bytes: 4 * 1024 ** 3, downloads: {} },
  // The real backend reports the streaming Nemotron quants and the offline
  // native GGUFs under live_streaming.models, never under models.
  live_streaming: {
    models: [
      { id: 'nemotron-3.5-asr-streaming-0.6b-Q4_K_M', kind: 'live', size_id: 'Q4_K_M', approx_bytes: 440000000, downloaded: true },
      { id: 'nemotron-3.5-asr-streaming-0.6b-Q8_0', kind: 'live', size_id: 'Q8_0', approx_bytes: 680000000, downloaded: false },
      { id: 'parakeet-tdt-0.6b-v3-int8', kind: 'native', size_id: 'int8', approx_bytes: 640000000, downloaded: false, streaming: false },
    ],
    runtime: { ready: true, version: 'livefix3-test' },
    download: null,
    total_bytes: 440000000,
  },
};

const dom = setupJsdom();
// jsdom has no layout, so the section anchors' scrollIntoView is a no-op here.
dom.window.HTMLElement.prototype.scrollIntoView = () => {};
dom.window.pywebview = {
  api: new Proxy({}, {
    get: (_target, prop) => async (...args) => {
      void args;
      return { ok: true };
    },
  }),
};

const { settings, modelsState, settingsOpen } = await import('../src/lib/store.js');

let components;
before(async () => {
  // One loadComponents call per process: the compiled lucide stub is cached by
  // URL, so a second call would keep serving the first run's icon exports.
  components = await loadComponents([
    'components/SettingsDialog.svelte', 'components/HotkeyInput.svelte', 'components/SettingsMeetSection.svelte',
    'components/MeetingsFolderCard.svelte', 'components/SourceRecordingsCard.svelte',
    'components/Dialog.svelte',
    'components/Expandable.svelte',
    'components/GlossaryCounter.svelte',
    'components/GlossaryHubDialog.svelte',
    'components/GlossaryBudget.svelte',
    'components/GlossaryEditor.svelte',
    'components/GlossaryExternalDraftDialog.svelte',
    'components/SettingsAiSection.svelte',
    'components/SettingsModelsSection.svelte',
    'components/GhostSettings.svelte',
    'components/ComputeCard.svelte',
    'components/ModelGroup.svelte',
    'components/ModelRow.svelte',
    'components/Dropdown.svelte',
  ]);
});

function primeStores() {
  settings.update((s) => ({
    ...s,
    mode: 'call',
    engine: 'local',
    model: 'medium',
    local_engine: 'local',
    live_transcription: false,
    live_transcription_method: 'chunked',
    live_streaming_model: 'nemotron-3.5-asr-streaming-0.6b-Q4_K_M',
    native_model: 'parakeet-tdt-0.6b-v3-int8',
  }));
  modelsState.update((s) => ({
    ...s,
    models: INVENTORY.models,
    runtime: { ...s.runtime, ...INVENTORY.runtime },
    live_streaming: { ...s.live_streaming, ...INVENTORY.live_streaming },
  }));
  settingsOpen.set(false);
}

describe('SettingsDialog mounts', () => {
  before(primeStores);

  test('opens on the Models tab without throwing and renders inventory', async () => {
    settingsOpen.set(true);
    const instance = mount(components.SettingsDialog, { target: document.body });
    try {
      await tick();
      await new Promise((resolve) => setTimeout(resolve, 100));
      const text = document.body.textContent || '';
      // The default section is 'models': the compute card shows the mocked GPU,
      // and the always-rendered groups carry their family names.
      assert.match(text, /RTX 3050/, 'compute card renders the detected GPU');
      assert.match(text, /Nemotron/i, 'Nemotron group renders even with live off');
      assert.match(text, /Whisper/i, 'Whisper group renders');
    } finally {
      settingsOpen.set(false);
      await tick();
      unmount(instance);
    }
  });

  test('nav rows keep their own class (specificity guard)', async () => {
    const src = await import('node:fs').then((fs) =>
      fs.readFileSync(new URL('../src/components/SettingsDialog.svelte', import.meta.url), 'utf8'),
    );
    // Strip rows are addressed by their own class. A bare `button` selector
    // once matched an extra control too and, being more specific, silently
    // broke its layout — keep row styling scoped to the strips.
    assert.match(src, /\.settings-nav \.nav-strip \{/);
    assert.doesNotMatch(src, /\.settings-nav button/);
    assert.doesNotMatch(src, /nav-close/, 'the close belongs to the dialog shell, not the nav');
  });

  test('horizontal settings cards keep their Yes/No control from shrinking', async () => {
    const fs = await import('node:fs');
    const ghost = fs.readFileSync(new URL('../src/components/GhostSettings.svelte', import.meta.url), 'utf8');
    // jsdom has no layout engine, so the geometry guard lives in the real
    // browser check; this keeps the non-shrinking rule from being deleted.
    assert.match(
      ghost,
      /\.settings-card\.horizontal\s*>\s*\.check-row\s*\{[^}]*flex:\s*0 0 auto/,
      'the Ghost toggles keep their intrinsic width in horizontal cards',
    );
  });

  test('the dialog close floats at the dialog corner, not a nav row', async () => {
    settingsOpen.set(true);
    const instance = mount(components.SettingsDialog, { target: document.body });
    try {
      await tick();
      const close = document.querySelector('.headless-close');
      assert.ok(close, 'the floating close renders');
      assert.equal(close.closest('.settings-nav'), null, 'close never sits inside the nav');
      const strips = document.querySelectorAll('.nav-strip');
      assert.ok(strips.length > 0, 'section strips render');
      for (const strip of strips) {
        assert.ok(!strip.classList.contains('headless-close'));
      }
    } finally {
      settingsOpen.set(false);
      await tick();
      unmount(instance);
    }
  });
  test('Speech recognition holds the model tables and the live and glossary settings', async () => {
    settingsOpen.set(true);
    const instance = mount(components.SettingsDialog, { target: document.body });
    try {
      await tick();
      await new Promise((resolve) => setTimeout(resolve, 100));
      const labels = [...document.querySelectorAll('.model-group .group-label')].map((node) => node.textContent.trim());
      assert.deepEqual(labels, ['Live text', 'Most accurate', 'Fast and light', 'Who is speaking'],
        'groups are named by the job they do, in this order');
      // One row per quant: the two Nemotron quants are two rows, and the
      // active Whisper size carries the active pill.
      assert.equal(document.querySelectorAll('#models-group-nemotron .model-row').length, 2);
      const activeRows = document.querySelectorAll('.model-row.active');
      assert.equal(activeRows.length, 1, 'exactly one model reads as active');
      assert.match(activeRows[0].textContent, /medium/i);
      // The action cell owns two fixed tracks: the primary button anchored to
      // the row's right edge and the trash to its left. A completed download
      // must insert the trash into its slot without moving the primary.
      const actionCells = document.querySelectorAll('#models-group-whisperx .row-action, #models-group-nemotron .row-action');
      assert.ok(actionCells.length > 0, 'model rows render action cells');
      for (const cell of actionCells) {
        assert.ok(cell.firstElementChild.classList.contains('row-primary'),
          'the primary action comes first so it is reached before the destructive icon');
        if (cell.classList.contains('has-delete')) {
          assert.ok(cell.querySelector(':scope > .row-delete-slot .row-delete'),
            'the trash sits in its own fixed slot');
        } else {
          assert.equal(cell.querySelector(':scope > .row-delete-slot'), null,
            'no trash slot without a downloaded model');
        }
      }
      const downloadedCell = document.querySelector('#models-group-nemotron .row-action.has-delete');
      assert.ok(downloadedCell, 'the downloaded Nemotron quant carries the trash');
      assert.ok(downloadedCell.querySelector('.row-primary .row-btn'), 'its Use button stays in the primary track');
      assert.ok(document.getElementById('settings-speech-live'), 'live-text settings live in the same tab');
      assert.ok(document.querySelector('input[aria-describedby="settings-glossary-auto-apply-desc"]'), 'glossary renders');
      assert.equal(document.querySelectorAll('.nav-strip').length, 9, 'Transcription is no longer its own tab; Meet auto-record has one');
    } finally {
      settingsOpen.set(false);
      await tick();
      unmount(instance);
    }
  });

  test('the live settings link lands in Speech recognition', async () => {
    const { desiredSettingsSection } = await import('../src/lib/store.js');
    desiredSettingsSection.set('live');
    settingsOpen.set(true);
    const instance = mount(components.SettingsDialog, { target: document.body });
    try {
      await tick();
      await new Promise((resolve) => setTimeout(resolve, 100));
      const current = document.querySelector('.nav-strip[aria-current="page"]');
      assert.match(current.textContent, /Speech recognition/);
      assert.ok(document.getElementById('settings-speech-live'));
      assert.equal(get(desiredSettingsSection), null, 'the pending section is consumed');
    } finally {
      settingsOpen.set(false);
      await tick();
      unmount(instance);
    }
  });

  test('AI helper rows say which provider is ready without opening them', async () => {
    settingsOpen.set(true);
    const instance = mount(components.SettingsDialog, { target: document.body });
    try {
      await tick();
      await new Promise((resolve) => setTimeout(resolve, 100));
      const strip = [...document.querySelectorAll('.nav-strip')].find((node) => /AI helper/.test(node.textContent));
      strip.click();
      await tick();
      await new Promise((resolve) => setTimeout(resolve, 30));
      const rows = [...document.querySelectorAll('.provider-btn')];
      const row = (label) => rows.find((node) => node.querySelector('.provider-label').textContent.trim() === label);
      // The mocked bridge stores no keys: the built-in clouds read "No key",
      // the placeholders read "Coming soon".
      assert.match(row('Groq').textContent, /no key/i);
      assert.match(row('Ollama').textContent, /Coming soon/);
    } finally {
      settingsOpen.set(false);
      await tick();
      unmount(instance);
    }
  });
});

// The sidebar no longer owns source-audio housekeeping: it only raises a
// notice once the recordings folder crosses the limit, and that notice sends
// the user to Settings → Recording. The cleanup button and the gauge live in
// Settings, so neither may reappear in the sidebar.
import { test, describe, before, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import { get } from 'svelte/store';
import { mount, unmount, tick } from './svelte-client.mjs';
import { setupJsdom, loadComponents } from './svelte-components.mjs';

// Same bridge surface as live-sidebar.test.mjs: the sidebar mounts the live
// controls and the AI-helper row, so their module-scope calls need answers.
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

const {
  settings, settingsOpen, desiredSettingsSection, modelsState, recState,
  transcriptionState, analysisState, questionState, batch, storage,
} = await import('../src/lib/store.js');

const IDLE_BATCH = {
  state: 'idle', total: 0, done: 0, failed: 0, cancelled: 0,
  current: null, current_name: '', jobs: [],
};
const IDLE_STORAGE = {
  bytes: 0, limit_bytes: 5 * 1024 ** 3, ratio: 0, over_limit: false, count: 0,
  path: 'C:/recordings',
};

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
  recState.set('idle');
  transcriptionState.set('idle');
  analysisState.set('idle');
  questionState.set('idle');
  batch.set(IDLE_BATCH);
  storage.set(IDLE_STORAGE);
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

function resetStores() {
  settingsOpen.set(false);
  desiredSettingsSection.set(null);
  recState.set('idle');
  transcriptionState.set('idle');
  analysisState.set('idle');
  questionState.set('idle');
  batch.set(IDLE_BATCH);
  storage.set(IDLE_STORAGE);
}

describe('sidebar storage notice', () => {
  test('no notice while the recordings folder is under the limit', async () => {
    const { cleanup } = render();
    try {
      await tick();
      assert.equal(document.querySelector('.storage-alert'), null);
    } finally {
      cleanup();
      resetStores();
    }
  });

  test('the notice opens Settings → Recording', async () => {
    storage.set({
      ...IDLE_STORAGE, count: 6, bytes: 6 * 1024 ** 3, ratio: 1.2,
      over_limit: true, path: 'C:/recordings',
    });
    const { cleanup } = render();
    try {
      await tick();
      const alert = document.querySelector('.storage-alert');
      assert.ok(alert, 'the over-limit notice renders');
      alert.querySelector('.btn-link').click();
      await tick();
      assert.equal(get(desiredSettingsSection), 'recording');
      assert.equal(get(settingsOpen), true);
    } finally {
      cleanup();
      resetStores();
    }
  });

  test('housekeeping stays in Settings: no cleanup button and no gauge', async () => {
    storage.set({ ...IDLE_STORAGE, count: 3, bytes: 2048, ratio: 0.1 });
    const { cleanup } = render();
    try {
      await tick();
      assert.equal(document.querySelector('.cleanup'), null);
      assert.equal(document.querySelector('.storage-track'), null);
    } finally {
      cleanup();
      resetStores();
    }
  });
});

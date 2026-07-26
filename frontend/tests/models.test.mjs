import assert from 'node:assert/strict';
import { get } from 'svelte/store';

globalThis.window = { pywebview: { api: {} } };

const { modelsState, modelDownload } = await import('../src/lib/store.js');
const { applyEvent } = await import('../src/lib/bridge.js');

applyEvent({
  kind: 'models_state',
  payload: {
    models: [{ id: 'whisper-medium', name: 'Whisper medium', downloaded: true, disk_bytes: 5 }],
    total_bytes: 5,
    cache_path: 'x',
    active_whisper: 'medium',
    has_hf_token: false,
    download: null,
  },
});
assert.equal(get(modelsState).models.length, 1, 'models_state must fill modelsState');
assert.equal(get(modelDownload), null, 'models_state download:null must clear modelDownload');

applyEvent({
  kind: 'model_download',
  payload: {
    model_id: 'whisper-large-v3', done_bytes: 10, total_bytes: 100,
    speed_bps: 5, eta_seconds: 18, state: 'running', error: null,
  },
});
assert.equal(get(modelDownload).done_bytes, 10, 'model_download must feed modelDownload');

applyEvent({
  kind: 'models_state',
  payload: {
    models: [{ id: 'whisper-large-v3', name: 'Whisper large-v3', downloaded: true, disk_bytes: 100 }],
    total_bytes: 100, cache_path: 'x', active_whisper: 'medium', has_hf_token: false, download: null,
  },
});
assert.equal(get(modelDownload), null, 'completion (download:null after running) clears modelDownload');
assert.equal(get(modelsState).download, null);

console.log('ok - models_state and model_download events drive the model stores');

import { test, describe } from 'node:test';
import assert from 'node:assert/strict';
import { get } from 'svelte/store';
import { setupPywebviewMock } from './helpers.mjs';

setupPywebviewMock();

const { modelsState, modelDownload, settings } = await import('../src/lib/store.js');
const { applyEvent } = await import('../src/lib/bridge.js');
const { selectWhisperModel } = await import('../src/lib/local-models.js');

describe('local models', () => {
  describe('applyEvent', () => {
    test('models_state fills modelsState and clears modelDownload', () => {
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
    });

    test('model_download feeds modelDownload', () => {
      applyEvent({
        kind: 'model_download',
        payload: {
          model_id: 'whisper-large-v3', done_bytes: 10, total_bytes: 100,
          speed_bps: 5, eta_seconds: 18, state: 'running', error: null,
        },
      });
      assert.equal(get(modelDownload).done_bytes, 10, 'model_download must feed modelDownload');
    });

    test('completion clears modelDownload', () => {
      applyEvent({
        kind: 'models_state',
        payload: {
          models: [{ id: 'whisper-large-v3', name: 'Whisper large-v3', downloaded: true, disk_bytes: 100 }],
          total_bytes: 100, cache_path: 'x', active_whisper: 'medium', has_hf_token: false, download: null,
        },
      });
      assert.equal(get(modelDownload), null, 'completion (download:null after running) clears modelDownload');
      assert.equal(get(modelsState).download, null);
    });
  });

  describe('selectWhisperModel', () => {
    test('cancel keeps the previous model without bridge calls', async () => {
      const calls = [];
      window.pywebview.api.set_model = async (value) => {
        calls.push(['set_model', value]);
      };
      window.pywebview.api.download_model = async (id) => {
        calls.push(['download_model', id]);
        return { ok: true };
      };
      settings.update((state) => ({ ...state, engine: 'local', model: 'small' }));
      modelsState.set({
        models: [{
          id: 'whisper-medium', size_id: 'medium', name: 'Whisper medium',
          downloaded: false, approx_bytes: 1_000,
        }],
        download: null,
      });

      window.confirm = () => false;
      await selectWhisperModel('medium');
      assert.equal(get(settings).model, 'small', 'cancel keeps the previous model');
      assert.deepEqual(calls, [], 'cancel must not call the bridge');
    });

    test('confirmed download activates the model and locks controls', async () => {
      const calls = [];
      window.pywebview.api.set_model = async (value) => {
        calls.push(['set_model', value]);
      };
      window.pywebview.api.download_model = async (id) => {
        calls.push(['download_model', id]);
        return { ok: true };
      };
      settings.update((state) => ({ ...state, engine: 'local', model: 'small' }));
      modelsState.set({
        models: [{
          id: 'whisper-medium', size_id: 'medium', name: 'Whisper medium',
          downloaded: false, approx_bytes: 1_000,
        }],
        download: null,
      });

      window.confirm = () => true;
      await selectWhisperModel('medium');
      assert.equal(get(settings).model, 'medium', 'confirmed model becomes active');
      assert.deepEqual(calls, [
        ['set_model', 'medium'],
        ['download_model', 'whisper-medium'],
      ]);
      assert.equal(
        get(modelDownload).state,
        'running',
        'accepted download must lock model/record controls before the next poll',
      );
    });
  });
});

import { test, describe } from 'node:test';
import assert from 'node:assert/strict';
import { get } from 'svelte/store';
import { setupPywebviewMock } from './helpers.mjs';

setupPywebviewMock();

const { modelsState, modelDownload, settings } = await import('../src/lib/store.js');
const { applyEvent } = await import('../src/lib/bridge.js');
const {
  modelCapabilityReadiness,
  selectWhisperModel,
  nemotronModelOptions,
  improveOptions,
  defaultImproveChoice,
} = await import('../src/lib/local-models.js');
const { confirmRequest, resolveConfirm } = await import('../src/lib/confirm.js');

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

      const pending = selectWhisperModel('medium');
      // The themed download suggestion must open instead of window.confirm.
      assert.ok(get(confirmRequest), 'undownloaded model opens the themed dialog');
      assert.equal(get(confirmRequest).title, 'Download model');
      resolveConfirm(false);
      await pending;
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

      const pending = selectWhisperModel('medium');
      resolveConfirm(true);
      await pending;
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

  describe('improveOptions', () => {
    test('improveOptions lists downloaded whisper and groq-with-key only', () => {
      const models = [
        { id: 'whisper-small', downloaded: true },
        { id: 'whisper-medium', downloaded: false },
      ];
      assert.deepEqual(improveOptions(models, false), [
        { engine: 'local', model: 'small', label: 'WhisperX · small' },
      ]);
      assert.equal(improveOptions(models, true).at(-1).engine, 'groq');
    });

    test('improveOptions never offers nemotron, pyannote, or an empty catalog', () => {
      const models = [
        { id: 'nemotron-3.5-asr-streaming-0.6b-Q4_K_M', downloaded: true },
        { id: 'pyannote-3.1', downloaded: true },
      ];
      assert.deepEqual(improveOptions(models, true), [
        { engine: 'groq', model: null, label: 'Groq' },
      ]);
      assert.deepEqual(improveOptions(null, true), [
        { engine: 'groq', model: null, label: 'Groq' },
      ]);
      assert.deepEqual(improveOptions(null, false), []);
    });
  });

  describe('defaultImproveChoice', () => {
    const choices = [
      { engine: 'local', model: 'small', label: 'WhisperX · small' },
      { engine: 'local', model: 'medium', label: 'WhisperX · medium' },
      { engine: 'groq', model: null, label: 'Groq' },
    ];

    test('nemotron settings engine resolves the whisper model via active_whisper, not the GGUF id', () => {
      assert.equal(
        defaultImproveChoice(choices, 'nemotron', 'nemotron-3.5-asr-streaming-0.6b-Q4_K_M', 'medium'),
        choices[1],
        'a nemotron user improves through local Whisper, so the default must be their configured whisper model');
    });

    test('non-nemotron engine with a matching model selects it', () => {
      assert.equal(defaultImproveChoice(choices, 'local', 'small', 'medium'), choices[0]);
      assert.equal(
        defaultImproveChoice(choices, 'groq', 'whisper-large-v3-turbo', 'medium'),
        choices[2],
        'the groq match is by engine — its choice carries no model');
    });

    test('nothing matching falls back to the first choice; an empty list to none', () => {
      assert.equal(defaultImproveChoice(choices, 'local', 'large-v3', 'medium'), choices[0]);
      assert.equal(
        defaultImproveChoice(choices, 'nemotron', 'nemotron-3.5-asr-streaming-0.6b-Q4_K_M', ''),
        choices[0],
        'an unloaded models snapshot cannot resolve the whisper model');
      assert.equal(
        defaultImproveChoice([choices[0], choices[1]], 'groq', 'whisper-large-v3-turbo', ''),
        choices[0],
        'groq settings without a key (no groq choice) default to the first local choice');
      assert.equal(defaultImproveChoice([], 'local', 'small', 'small'), null);
    });
  });

  describe('nemotronModelOptions', () => {
    test('nemotronModelOptions maps catalog quants to labels', () => {
      const options = nemotronModelOptions([
        { id: 'nemotron-3.5-asr-streaming-0.6b-Q4_K_M', quant: 'Q4_K_M' },
        { id: 'nemotron-3.5-asr-streaming-0.6b-Q8_0', quant: 'Q8_0' },
      ]);
      assert.deepEqual(options, [
        { value: 'nemotron-3.5-asr-streaming-0.6b-Q4_K_M', label: 'Nemotron 3.5 0.6B · Q4' },
        { value: 'nemotron-3.5-asr-streaming-0.6b-Q8_0', label: 'Nemotron 3.5 0.6B · Q8' },
      ]);
    });

    test('nemotronModelOptions tolerates a missing catalog', () => {
      assert.deepEqual(nemotronModelOptions(null), []);
      assert.deepEqual(nemotronModelOptions(undefined), []);
    });
  });
});

const { modelDownloadRelevant } = await import('../src/lib/local-models.js');

describe('modelDownloadRelevant', () => {
  const prewarm = { model_id: 'whisper-large-v3-turbo', state: 'prewarming' };
  const dlWhisper = { model_id: 'whisper-medium', state: 'running' };
  const dlPyannote = { model_id: 'pyannote-3.1', state: 'running' };

  test('null / idle / error never block the current flow', () => {
    assert.equal(modelDownloadRelevant(null, { engine: 'local', mode: 'call' }), false);
    assert.equal(modelDownloadRelevant({ state: 'error' }, { engine: 'local', mode: 'call' }), false);
  });

  test('prewarm blocks only on the local engine', () => {
    assert.equal(modelDownloadRelevant(prewarm, { engine: 'local', mode: 'call' }), true);
    assert.equal(modelDownloadRelevant(prewarm, { engine: 'groq', mode: 'call' }), false,
      'switching to Groq must unlock recording while a local model prewarms');
  });

  test('whisper download blocks only on the local engine', () => {
    assert.equal(modelDownloadRelevant(dlWhisper, { engine: 'local', mode: 'room' }), true);
    assert.equal(modelDownloadRelevant(dlWhisper, { engine: 'groq', mode: 'call' }), false);
    assert.equal(modelDownloadRelevant(dlWhisper, { engine: 'groq', mode: 'room' }), false);
  });

  test('pyannote download blocks only in diarized modes', () => {
    assert.equal(modelDownloadRelevant(dlPyannote, { engine: 'groq', mode: 'room' }), true);
    assert.equal(modelDownloadRelevant(dlPyannote, { engine: 'local', mode: 'room' }), true);
    assert.equal(modelDownloadRelevant(dlPyannote, { engine: 'groq', mode: 'online' }), true);
    assert.equal(modelDownloadRelevant(dlPyannote, { engine: 'local', mode: 'online' }), true);
    assert.equal(modelDownloadRelevant(dlPyannote, { engine: 'groq', mode: 'call' }), false);
    assert.equal(modelDownloadRelevant(dlPyannote, { engine: 'local', mode: 'call' }), false);
  });
});

describe('modelCapabilityReadiness', () => {
  const state = {
    active_whisper: 'medium',
    models: [
      { kind: 'whisper', size_id: 'medium', downloaded: true },
      { kind: 'pyannote', downloaded: true },
    ],
    live_streaming: {
      runtime: { ready: true },
      models: [{ id: 'nemotron-q4', downloaded: true }],
    },
  };

  test('Groq recognition is not ready without its required credential', () => {
    const flow = {
      engine: 'groq',
      live_transcription: false,
      analysis_provider: 'openrouter',
    };
    assert.equal(
      modelCapabilityReadiness(flow, state, { groq: false, openrouter: true }).recognition,
      false,
    );
    assert.equal(
      modelCapabilityReadiness(flow, state, { groq: true, openrouter: true }).recognition,
      true,
    );
  });

  test('keyless Custom API is ready when its saved endpoint and model exist', () => {
    const flow = {
      engine: 'local',
      live_transcription: true,
      live_transcription_method: 'streaming',
      live_streaming_model: 'nemotron-q4',
      analysis_provider: 'custom',
      custom_api_base_url: 'http://127.0.0.1:1234/v1',
      custom_api_model: 'local-model',
    };
    assert.deepEqual(
      modelCapabilityReadiness(flow, state, {
        groq: false, openrouter: false, custom: false,
      }),
      { recognition: true, live: true, speakers: true, ai: true },
    );
  });
});

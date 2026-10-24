import { test, describe } from 'node:test';
import assert from 'node:assert/strict';
import { get } from 'svelte/store';
import { setupPywebviewMock } from './helpers.mjs';

setupPywebviewMock();

const { modelsState, modelDownload, settings, localSetupDialog } = await import('../src/lib/store.js');
const { applyEvent } = await import('../src/lib/bridge.js');
const {
  modelCapabilityReadiness,
  selectWhisperModel,
  selectTranscriptionModel,
  nemotronModelOptions,
  whisperModelOptions,
  liveModelOptions,
  nativeModelOptions,
  groqModelOptions,
  singleLanguageBadge,
  modelEngineFor,
  improveOptions,
  defaultImproveChoice,
  mergeEngineSelection,
} = await import('../src/lib/local-models.js');
const {
  computeView,
  familyDefaultQuant,
  familyForModel,
  filterFamilies,
  languageSummary,
  missingRequirements,
  modelFamilies,
  nativeModelLabel,
  nativeNameFromId,
  nativeShortName,
  nemotronModelLabel,
  quantShort,
} = await import('../src/lib/models-view.js');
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
    const quants = [
      { id: 'nemotron-3.5-asr-streaming-0.6b-Q8_0', quant: 'Q8_0', downloaded: true },
      { id: 'nemotron-3.5-asr-streaming-0.6b-Q5_K_M', quant: 'Q5_K_M', downloaded: false },
    ];

    test('lists downloaded whisper, downloaded nemotron quants, and groq-with-key', () => {
      const models = [
        { id: 'whisper-small', downloaded: true },
        { id: 'whisper-medium', downloaded: false },
      ];
      assert.deepEqual(improveOptions(models, quants, false), [
        { engine: 'local', model: 'small', label: 'WhisperX · small' },
        { engine: 'nemotron', model: 'nemotron-3.5-asr-streaming-0.6b-Q8_0', label: 'Nemotron 3.5 · Q8' },
      ]);
      assert.equal(improveOptions(models, quants, true).at(-1).engine, 'groq');
    });

    test('never offers pyannote, missing quants, or an empty catalog', () => {
      const models = [{ id: 'pyannote-3.1', downloaded: true }];
      assert.deepEqual(improveOptions(models, quants, true), [
        { engine: 'nemotron', model: 'nemotron-3.5-asr-streaming-0.6b-Q8_0', label: 'Nemotron 3.5 · Q8' },
        { engine: 'groq', model: null, label: 'Groq' },
      ]);
      assert.deepEqual(improveOptions(null, null, true), [
        { engine: 'groq', model: null, label: 'Groq' },
      ]);
      assert.deepEqual(improveOptions(null, null, false), []);
    });

    test('tolerates the legacy two-argument call without throwing', () => {
      const models = [{ id: 'whisper-small', downloaded: true }];
      assert.deepEqual(improveOptions(models, true, false), [
        { engine: 'local', model: 'small', label: 'WhisperX · small' },
      ]);
    });

    test('improveOptions includes downloaded native models and allows diarization', () => {
      const native = [{ id: 'gigaam-v3-e2e-rnnt-Q8_0', streaming: false, downloaded: true, display_name: 'GigaAM v3 e2e-RNNT', quant: 'Q8_0' }];
      const options = improveOptions([], native, false);
      const choice = options.find((o) => o.engine === 'native');
      assert.ok(choice);
      assert.deepEqual(improveChoiceCapabilities(choice), { glossary: false, diarization: true });
    });
  });

  describe('defaultImproveChoice', () => {
    const choices = [
      { engine: 'local', model: 'small', label: 'WhisperX · small' },
      { engine: 'nemotron', model: 'nemotron-3.5-asr-streaming-0.6b-Q8_0', label: 'Nemotron 3.5 · Q8' },
      { engine: 'groq', model: null, label: 'Groq' },
    ];

    test('selects the choice matching the current engine and model', () => {
      assert.equal(defaultImproveChoice(choices, 'local', 'small'), choices[0]);
      assert.equal(
        defaultImproveChoice(choices, 'nemotron', 'nemotron-3.5-asr-streaming-0.6b-Q8_0'),
        choices[1],
      );
      assert.equal(
        defaultImproveChoice(choices, 'groq', 'whisper-large-v3-turbo'),
        choices[2],
        'the groq match is by engine — its choice carries no model',
      );
    });

    test('nothing matching falls back to the first choice; empty list to none', () => {
      assert.equal(defaultImproveChoice(choices, 'local', 'large-v3'), choices[0]);
      assert.equal(defaultImproveChoice([], 'local', 'small'), null);
    });
  });

  describe('model option builders', () => {
    test('whisperModelOptions flags downloads, progress, and single-language badges', () => {
      const options = whisperModelOptions(
        [
          {
            id: 'whisper-small', kind: 'whisper', size_id: 'small',
            name: 'Whisper small', downloaded: false, approx_bytes: 480,
            languages: ['en'],
          },
          {
            id: 'whisper-medium', kind: 'whisper', size_id: 'medium',
            name: 'Whisper medium', downloaded: true, approx_bytes: 1500,
            languages: null,
          },
          { id: 'pyannote-3.1', kind: 'pyannote', downloaded: true },
        ],
        { model_id: 'whisper-small', state: 'running', done_bytes: 240, total_bytes: 480 },
      );

      assert.deepEqual(options, [
        {
          value: 'small', label: 'Whisper small', engine: 'local',
          downloaded: false, downloading: true, percent: 50,
          downloadBytes: 480, badge: 'EN',
        },
        {
          value: 'medium', label: 'Whisper medium', engine: 'local',
          downloaded: true, downloading: false, percent: null,
          downloadBytes: 1500, badge: '',
        },
      ]);
    });

    test('liveModelOptions labels quants and follows the live download object', () => {
      const options = liveModelOptions(
        [
          {
            id: 'nemotron-3.5-asr-streaming-0.6b-Q4_K_M', quant: 'Q4_K_M',
            downloaded: true, download_bytes: 495, languages: ['auto', 'en', 'ru'],
          },
          {
            id: 'nemotron-3.5-asr-streaming-0.6b-Q8_0', quant: 'Q8_0',
            downloaded: false, download_bytes: 751, languages: ['auto'],
          },
        ],
        {
          component: 'nemotron-3.5-asr-streaming-0.6b-Q8_0', state: 'running',
          done_bytes: 100, total_bytes: 400,
        },
      );

      assert.equal(options[0].label, 'Nemotron 3.5 0.6B · Q4');
      assert.equal(options[0].downloaded, true);
      assert.equal(options[1].downloading, true);
      assert.equal(options[1].percent, 25);
      assert.equal(options[1].badge, '', 'a multi-language model must not be badged');
    });

    test('nativeModelOptions labels offline models and filters streaming ones', () => {
      const models = [
        { id: 'nemotron-3.5-asr-streaming-0.6b-Q4_K_M', streaming: true, quant: 'Q4_K_M', languages: ['auto'] },
        { id: 'parakeet-tdt-0.6b-v3-Q5_K_M', streaming: false, display_name: 'Parakeet TDT 0.6B v3', quant: 'Q5_K_M', languages: ['en', 'ru'], download_bytes: 5 },
        { id: 'gigaam-v3-e2e-rnnt-Q8_0', streaming: false, display_name: 'GigaAM v3 e2e-RNNT', quant: 'Q8_0', languages: ['ru'], download_bytes: 6 },
      ];
      const options = nativeModelOptions(models);
      assert.deepEqual(options.map((o) => o.value), ['parakeet-tdt-0.6b-v3-Q5_K_M', 'gigaam-v3-e2e-rnnt-Q8_0']);
      assert.equal(options[0].label, 'Parakeet TDT 0.6B v3 · Q5');
      assert.equal(options[0].engine, 'native');
      assert.equal(options[1].badge, 'RU');
    });

    test('liveModelOptions ignores offline entries', () => {
      const models = [
        { id: 'nemotron-3.5-asr-streaming-0.6b-Q4_K_M', streaming: true, quant: 'Q4_K_M' },
        { id: 'parakeet-tdt-0.6b-v2-Q8_0', streaming: false, display_name: 'Parakeet TDT 0.6B v2', quant: 'Q8_0' },
      ];
      assert.deepEqual(liveModelOptions(models).map((o) => o.value), ['nemotron-3.5-asr-streaming-0.6b-Q4_K_M']);
    });

    test('groqModelOptions are downloadable-free cloud entries', () => {
      assert.deepEqual(groqModelOptions(['whisper-large-v3-turbo']), [
        {
          value: 'whisper-large-v3-turbo', label: 'whisper-large-v3-turbo',
          engine: 'groq', downloaded: true, downloading: false,
          percent: null, downloadBytes: 0, badge: '',
        },
      ]);
    });

    test('modelEngineFor discriminates families by id', () => {
      const live = [{ id: 'nemotron-3.5-asr-streaming-0.6b-Q4_K_M' }];
      const groq = ['whisper-large-v3-turbo', 'whisper-large-v3'];
      assert.equal(modelEngineFor('nemotron-3.5-asr-streaming-0.6b-Q4_K_M', live, groq), 'nemotron');
      assert.equal(modelEngineFor('whisper-large-v3-turbo', live, groq), 'groq');
      assert.equal(modelEngineFor('large-v3-turbo', live, groq), 'local');
    });

    test('singleLanguageBadge only fires for exactly one language', () => {
      assert.equal(singleLanguageBadge(['en']), 'EN');
      assert.equal(singleLanguageBadge(['auto', 'en']), '');
      assert.equal(singleLanguageBadge(null), '');
    });
  });

  describe('selectTranscriptionModel', () => {
    test('switches engine and model atomically without re-selecting downloads', async () => {
      const calls = [];
      window.pywebview.api.set_engine = async (engine, model) => {
        calls.push(['set_engine', engine, model]);
        return {
          ok: true, engine, model,
          local_engine: engine === 'groq' ? 'local' : engine,
          live_transcription: engine === 'nemotron',
          live_transcription_method: engine === 'nemotron' ? 'streaming' : 'chunked',
        };
      };
      settings.update((state) => ({ ...state, engine: 'local', model: 'medium', local_engine: 'local' }));

      await selectTranscriptionModel({
        value: 'nemotron-3.5-asr-streaming-0.6b-Q4_K_M',
        engine: 'nemotron', downloaded: true,
      });

      assert.deepEqual(calls, [
        ['set_engine', 'nemotron', 'nemotron-3.5-asr-streaming-0.6b-Q4_K_M'],
      ]);
      assert.equal(get(settings).engine, 'nemotron');
      assert.equal(get(settings).live_transcription, true);
      assert.equal(get(settings).live_transcription_method, 'streaming');
    });

    test('a cancelled download keeps the previous selection', async () => {
      const calls = [];
      window.pywebview.api.set_engine = async (engine, model) => {
        calls.push(['set_engine', engine, model]);
        return { ok: true, engine, model };
      };
      settings.update((state) => ({
        ...state, engine: 'local', model: 'medium', local_engine: 'local',
        live_transcription: false, live_transcription_method: 'chunked',
      }));

      const pending = selectTranscriptionModel({
        value: 'small', engine: 'local', downloaded: false,
        label: 'Whisper small', downloadBytes: 480,
      });
      assert.ok(get(confirmRequest), 'undownloaded model opens the themed dialog');
      resolveConfirm(false);
      const result = await pending;

      assert.equal(result.cancelled, true);
      assert.deepEqual(calls, [], 'cancel must not call the bridge');
      assert.equal(get(settings).engine, 'local');
      assert.equal(get(settings).model, 'medium');
      assert.equal(get(settings).live_transcription, false);
    });

    test('a needed local setup opens the dialog and leaves settings alone', async () => {
      const calls = [];
      window.pywebview.api.set_engine = async (engine, model) => {
        calls.push(['set_engine', engine, model]);
        return {
          ok: false,
          needs_local_setup: true,
          local_setup: { engine: 'nemotron', mode: 'call', ready: false, components: [] },
        };
      };
      settings.update((state) => ({
        ...state, engine: 'local', model: 'medium', local_engine: 'local',
        live_transcription: false, live_transcription_method: 'chunked',
      }));
      localSetupDialog.set({ open: false, context: 'initial', targetEngine: 'local', targetMode: 'call' });

      const result = await selectTranscriptionModel({
        value: 'nemotron-3.5-asr-streaming-0.6b-Q4_K_M',
        engine: 'nemotron', downloaded: true,
      });

      assert.equal(result.setup, true);
      assert.equal(get(localSetupDialog).open, true);
      assert.equal(get(localSetupDialog).context, 'selection');
      assert.equal(get(settings).engine, 'local', 'setup does not activate the engine');
      assert.equal(get(settings).model, 'medium');
    });

    test('a failed quant download rolls back every coupled key', async () => {
      const calls = [];
      window.pywebview.api.set_engine = async (engine, model) => {
        calls.push(['set_engine', engine, model]);
        return {
          ok: true, engine, model,
          local_engine: engine === 'groq' ? 'local' : engine,
          live_transcription: engine === 'nemotron',
          live_transcription_method: engine === 'nemotron' ? 'streaming' : 'chunked',
        };
      };
      window.pywebview.api.download_live_model = async (id) => {
        calls.push(['download_live_model', id]);
        return { ok: false, error: { key: 'error.downloadFailed', params: {} } };
      };
      settings.update((state) => ({
        ...state, engine: 'local', model: 'medium', local_engine: 'local',
        live_transcription: false, live_transcription_method: 'chunked',
      }));

      const pending = selectTranscriptionModel({
        value: 'nemotron-3.5-asr-streaming-0.6b-Q4_K_M',
        engine: 'nemotron', downloaded: false,
        label: 'Nemotron 3.5 0.6B · Q4', downloadBytes: 495,
      });
      resolveConfirm(true);
      const result = await pending;

      assert.equal(result.ok, false);
      assert.deepEqual(calls, [
        ['set_engine', 'nemotron', 'nemotron-3.5-asr-streaming-0.6b-Q4_K_M'],
        ['download_live_model', 'nemotron-3.5-asr-streaming-0.6b-Q4_K_M'],
        ['set_engine', 'local', 'medium'],
      ]);
      const state = get(settings);
      assert.equal(state.engine, 'local');
      assert.equal(state.model, 'medium');
      assert.equal(state.local_engine, 'local');
      assert.equal(state.live_transcription, false);
      assert.equal(state.live_transcription_method, 'chunked');
    });

    test('a failed download resolves even when the revert call rejects', async () => {
      let setEngineCalls = 0;
      window.pywebview.api.set_engine = async (engine, model) => {
        setEngineCalls += 1;
        if (setEngineCalls > 1) throw new Error('bridge gone');
        return {
          ok: true, engine, model,
          local_engine: engine, live_transcription: engine === 'nemotron',
          live_transcription_method: engine === 'nemotron' ? 'streaming' : 'chunked',
        };
      };
      window.pywebview.api.download_live_model = async () => ({
        ok: false, error: { key: 'error.downloadFailed', params: {} },
      });
      settings.update((state) => ({
        ...state, engine: 'local', model: 'medium', local_engine: 'local',
        live_transcription: false, live_transcription_method: 'chunked',
      }));

      const pending = selectTranscriptionModel({
        value: 'nemotron-3.5-asr-streaming-0.6b-Q4_K_M',
        engine: 'nemotron', downloaded: false,
        label: 'Nemotron 3.5 0.6B · Q4', downloadBytes: 495,
      });
      resolveConfirm(true);
      const result = await pending;

      assert.equal(result.ok, false);
      assert.equal(get(settings).engine, 'local');
      assert.equal(get(settings).model, 'medium');
      assert.equal(get(settings).local_engine, 'local');
      assert.equal(get(settings).live_transcription, false);
      assert.equal(get(settings).live_transcription_method, 'chunked');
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

describe('models view', () => {
  const streaming = [
    { id: 'nemotron-3.5-asr-streaming-0.6b-Q4_K_M', family: 'nemotron-3.5-asr-streaming-0.6b', quant: 'Q4_K_M', downloaded: true, download_bytes: 495, languages: ['auto', 'en'] },
    { id: 'nemotron-3.5-asr-streaming-0.6b-Q5_K_M', family: 'nemotron-3.5-asr-streaming-0.6b', quant: 'Q5_K_M', downloaded: false, download_bytes: 559, languages: ['auto', 'en'] },
    { id: 'nemotron-3.5-asr-streaming-0.6b-Q8_0', family: 'nemotron-3.5-asr-streaming-0.6b', quant: 'Q8_0', downloaded: false, download_bytes: 751, languages: ['auto', 'en'] },
  ];
  const offline = [
    { id: 'parakeet-tdt-0.6b-v3-Q5_K_M', display_name: 'Parakeet TDT 0.6B v3', quant: 'Q5_K_M', downloaded: true, download_bytes: 548, languages: ['en', 'ru'] },
    { id: 'parakeet-tdt-0.6b-v3-Q8_0', display_name: 'Parakeet TDT 0.6B v3', quant: 'Q8_0', downloaded: false, download_bytes: 739, languages: ['en', 'ru'] },
    { id: 'gigaam-v3-e2e-rnnt-Q8_0', display_name: 'GigaAM v3 e2e-RNNT', quant: 'Q8_0', downloaded: false, download_bytes: 273, languages: ['ru'] },
  ];

  test('one family per model with its quants in catalog order', () => {
    const families = modelFamilies(streaming, { streaming: true });
    assert.equal(families.length, 1);
    assert.equal(families[0].label, 'Nemotron 3.5 0.6B');
    assert.equal(families[0].engine, 'nemotron');
    assert.deepEqual(families[0].quants.map((q) => q.short), ['Q4', 'Q5', 'Q8']);
    assert.equal(families[0].quants[0].downloaded, true);
    assert.equal(families[0].quants[1].downloadBytes, 559);
  });

  test('offline families group by display name, never by family prefix', () => {
    const families = modelFamilies(offline, { streaming: false });
    assert.deepEqual(
      families.map((f) => f.label),
      ['Parakeet TDT 0.6B v3', 'GigaAM v3 e2e-RNNT'],
    );
    assert.deepEqual(families[1].quants.map((q) => q.short), ['Q8']);
    assert.equal(families[0].engine, 'native');
  });

  test('family download progress follows the live download object', () => {
    const families = modelFamilies(streaming, {
      streaming: true,
      download: {
        component: 'nemotron-3.5-asr-streaming-0.6b-Q8_0',
        state: 'running',
        done_bytes: 200,
        total_bytes: 800,
      },
    });
    assert.equal(families[0].quants[2].downloading, true);
    assert.equal(families[0].quants[2].percent, 25);
    assert.equal(families[0].quants[0].downloading, false);
  });

  test('familyForModel locates the active quant family or nothing', () => {
    const families = modelFamilies(streaming, { streaming: true });
    assert.equal(
      familyForModel(families, 'nemotron-3.5-asr-streaming-0.6b-Q8_0'),
      families[0],
    );
    assert.equal(familyForModel(families, 'parakeet-tdt-0.6b-v3-Q5_K_M'), null);
    assert.equal(familyForModel(families, ''), null);
  });

  test('familyDefaultQuant prefers what is already on disk', () => {
    const [family] = modelFamilies(streaming, { streaming: true });
    assert.equal(familyDefaultQuant(family).short, 'Q4');
    assert.equal(familyDefaultQuant(null), null);
  });

  test('quantShort and languageSummary drive the row badges', () => {
    assert.equal(quantShort('Q4_K_M'), 'Q4');
    assert.equal(quantShort('Q8_0'), 'Q8');
    assert.equal(quantShort(''), '');
    assert.equal(languageSummary(['en']), 'EN');
    assert.equal(languageSummary(['ru']), 'RU');
    assert.equal(languageSummary(['en', 'ru']), 'multilingual');
    assert.equal(languageSummary(['auto']), '');
    assert.equal(languageSummary(null), '');
  });

  test('native names decode from an id when no catalog entry is at hand', () => {
    assert.equal(nativeNameFromId('parakeet-tdt-0.6b-v2-Q5_K_M'), 'Parakeet TDT 0.6B v2');
    assert.equal(nativeNameFromId('parakeet-tdt_ctc-110m-Q8_0'), 'Parakeet 110M');
    assert.equal(nativeNameFromId('some-future-model-Q8_0'), 'some-future-model-Q8_0');
    assert.equal(nativeModelLabel({ id: 'gigaam-v3-e2e-rnnt-Q8_0', quant: 'Q8_0' }), 'GigaAM v3 e2e-RNNT · Q8');
    assert.equal(nemotronModelLabel({ id: 'nemotron-3.5-asr-streaming-0.6b-Q4_K_M', quant: 'Q4_K_M' }), 'Nemotron 3.5 0.6B · Q4');
  });

  test('Settings rows use compact native names and keep unknown ids unshortened', () => {
    assert.equal(nativeShortName('parakeet-tdt-0.6b-v3-Q8_0'), 'Parakeet v3');
    assert.equal(nativeShortName('parakeet-tdt-0.6b-v2-Q5_K_M'), 'Parakeet v2');
    assert.equal(nativeShortName('gigaam-v3-e2e-rnnt-Q8_0'), 'GigaAM v3');
    assert.equal(nativeShortName('some-future-model-Q8_0'), null);
  });

  test('computeView reports what the chosen device enables', () => {
    const cuda = computeView(
      { nvidia_gpu: true, device: 'cuda', installed: true, gpu_name: 'NVIDIA GeForce RTX 3050', gpu_vram_bytes: 4096 },
      { local_device: 'auto' },
    );
    assert.equal(cuda.device, 'cuda');
    assert.equal(cuda.adapterName, 'NVIDIA GeForce RTX 3050');
    assert.equal(cuda.vramBytes, 4096);
    assert.equal(cuda.runtimeReady, true);
    assert.deepEqual(cuda.modes, { call: true, room: true, online: true });

    const cpu = computeView(
      { nvidia_gpu: false, device: 'cpu', installed: true, gpu_name: '', gpu_vram_bytes: null },
      { local_device: 'cpu' },
    );
    assert.equal(cpu.device, 'cpu');
    assert.equal(cpu.adapterName, '');
    assert.deepEqual(cpu.modes, { call: true, room: false, online: false });

    const missing = computeView({}, {});
    assert.equal(missing.device, 'cpu');
    assert.equal(missing.runtimeReady, false);
    assert.equal(missing.devicePreference, 'auto');
  });

  test('an installed CPU runtime removes Room and Online even on a GPU machine', () => {
    const view = computeView(
      { nvidia_gpu: true, device: 'cuda', installed: true, active_device: 'cpu' },
      { local_device: 'auto' },
    );
    assert.deepEqual(view.modes, { call: true, room: false, online: false });
    assert.equal(view.installedDevice, 'cpu');
  });

  test('filterFamilies narrows to one group without reordering', () => {
    const all = [
      ...modelFamilies(streaming, { streaming: true }),
      ...modelFamilies(offline, { streaming: false }),
    ];
    assert.equal(filterFamilies(all, 'all').length, 3);
    assert.deepEqual(
      filterFamilies(all, 'native').map((f) => f.label),
      ['Parakeet TDT 0.6B v3', 'GigaAM v3 e2e-RNNT'],
    );
    assert.deepEqual(filterFamilies(all, 'nemotron').map((f) => f.label), ['Nemotron 3.5 0.6B']);
    assert.deepEqual(filterFamilies(all, 'speakers'), []);
    assert.equal(filterFamilies(all, null).length, 3);
  });

  test('missingRequirements lists only what is actually absent', () => {
    const reasons = missingRequirements({
      settings: { engine: 'local', analysis_provider: 'openrouter', live_transcription: false },
      state: {
        models: [
          { kind: 'whisper', size_id: 'medium', name: 'Whisper medium', downloaded: true },
          { kind: 'pyannote', downloaded: false },
        ],
        active_whisper: 'medium',
        live_streaming: {
          models: [{ id: 'nemotron-3.5-asr-streaming-0.6b-Q4_K_M', downloaded: false }],
          runtime: { ready: false },
        },
      },
      credentials: { openrouter: true },
    });
    assert.deepEqual(reasons.map((r) => r.reasonKey), ['settings.modelsReasonSpeakersMissing']);
  });

  test('missingRequirements names a missing local model and reports a missing runtime once', () => {
    const reasons = missingRequirements({
      settings: { engine: 'nemotron', analysis_provider: 'custom', live_transcription: true, live_transcription_method: 'streaming' },
      state: {
        models: [],
        live_streaming: {
          models: [{ id: 'nemotron-3.5-asr-streaming-0.6b-Q4_K_M', downloaded: false }],
          runtime: { ready: false },
        },
      },
      credentials: {},
    });
    assert.deepEqual(
      reasons.map((r) => r.reasonKey),
      [
        'settings.modelsReasonRuntimeMissing',
        'settings.modelsReasonStreamingMissing',
        'settings.modelsReasonSpeakersMissing',
        'settings.modelsReasonAiProvider',
      ],
    );
  });

  test('missingRequirements sends a cloud user with no models to the inventory', () => {
    const reasons = missingRequirements({
      settings: { engine: 'groq', analysis_provider: 'custom' },
      state: { models: [], live_streaming: { models: [], runtime: { ready: false } } },
      credentials: { groq: true },
    });
    assert.deepEqual(
      reasons.map((r) => r.reasonKey),
      ['settings.modelsReasonNothingInstalled', 'settings.modelsReasonSpeakersMissing', 'settings.modelsReasonAiProvider'],
    );
  });
});

describe('mergeEngineSelection', () => {
  const state = {
    engine: 'local',
    model: 'medium',
    local_engine: 'local',
    live_transcription: false,
    live_transcription_method: 'chunked',
    native_model: 'parakeet-tdt-0.6b-v3-Q4_K_M',
    theme: 'dark',
  };

  test('a native result records the picked model as native_model', () => {
    const merged = mergeEngineSelection(state, {
      engine: 'native',
      model: 'gigaam-v3-e2e-rnnt-Q8_0',
      local_engine: 'native',
      live_transcription: false,
      live_transcription_method: 'chunked',
    });
    assert.equal(merged.engine, 'native');
    assert.equal(merged.model, 'gigaam-v3-e2e-rnnt-Q8_0');
    assert.equal(merged.native_model, 'gigaam-v3-e2e-rnnt-Q8_0');
    assert.equal(merged.local_engine, 'native');
  });

  test('a nemotron result keeps the remembered native model', () => {
    const merged = mergeEngineSelection(state, {
      engine: 'nemotron',
      model: 'nemotron-3.5-asr-streaming-0.6b-Q4_K_M',
      local_engine: 'nemotron',
      live_transcription: true,
      live_transcription_method: 'streaming',
    });
    assert.equal(merged.native_model, 'parakeet-tdt-0.6b-v3-Q4_K_M');
    assert.equal(merged.engine, 'nemotron');
    assert.equal(merged.live_transcription, true);
    assert.equal(merged.live_transcription_method, 'streaming');
  });

  test('coupled live fields fall back to the current state when absent', () => {
    const merged = mergeEngineSelection(state, {
      engine: 'groq',
      model: 'whisper-large-v3',
    });
    assert.deepEqual(merged, {
      ...state,
      engine: 'groq',
      model: 'whisper-large-v3',
    });
  });

  test('a non-streaming pick made in Interview carries the Call mode it fell back to', () => {
    const merged = mergeEngineSelection({ ...state, engine: 'nemotron', mode: 'interview' }, {
      engine: 'native',
      model: 'parakeet-tdt-0.6b-v3-Q8_0',
      mode: 'call',
    });
    assert.equal(merged.mode, 'call');
  });
});

const { modelDownloadRelevant, modelSelectionLocked } = await import('../src/lib/local-models.js');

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

  test('a live quant download blocks only on the nemotron engine', () => {
    const dlQuant = {
      model_id: 'nemotron-3.5-asr-streaming-0.6b-Q8_0',
      state: 'running',
    };
    assert.equal(modelDownloadRelevant(dlQuant, { engine: 'nemotron', mode: 'call' }), true);
    assert.equal(modelDownloadRelevant(dlQuant, { engine: 'local', mode: 'call' }), false);
    assert.equal(modelDownloadRelevant(dlQuant, { engine: 'groq', mode: 'call' }), false);
    assert.equal(
      modelDownloadRelevant(
        { component: 'nemotron-3.5-asr-streaming-0.6b-Q8_0', state: 'running' },
        { engine: 'nemotron', mode: 'call' },
      ),
      true,
      'the live download tuple reports the quant as component, not model_id',
    );
  });
});

describe('modelSelectionLocked', () => {
  const prewarm = { model_id: 'whisper-large-v3-turbo', state: 'prewarming' };
  const download = { model_id: 'whisper-medium', state: 'running' };

  test('a prewarm never locks the model selector', () => {
    assert.equal(modelSelectionLocked(prewarm, { engine: 'local', mode: 'call' }), false,
      'the backend re-warms the newly chosen size when the current load lands');
  });

  test('a relevant running download still locks the model selector', () => {
    assert.equal(modelSelectionLocked(download, { engine: 'local', mode: 'call' }), true);
    assert.equal(modelSelectionLocked(download, { engine: 'groq', mode: 'call' }), false,
      'an irrelevant download never locks the picker');
    assert.equal(modelSelectionLocked(null, { engine: 'local', mode: 'call' }), false);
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

const { improveChoiceCapabilities } = await import('../src/lib/local-models.js');

describe('improveChoiceCapabilities', () => {
  test('Nemotron disables glossary and diarization; others keep both', () => {
    assert.deepEqual(improveChoiceCapabilities({ engine: 'nemotron' }), {
      glossary: false, diarization: false,
    });
    assert.deepEqual(improveChoiceCapabilities({ engine: 'local' }), {
      glossary: true, diarization: true,
    });
    assert.deepEqual(improveChoiceCapabilities({ engine: 'groq' }), {
      glossary: true, diarization: true,
    });
    assert.deepEqual(improveChoiceCapabilities(null), {
      glossary: true, diarization: true,
    });
  });
});

const tabContract = await (async () => {
  const { readFileSync } = await import('node:fs');
  const { fileURLToPath } = await import('node:url');
  return readFileSync(
    fileURLToPath(new URL('../src/components/SettingsModelsSection.svelte', import.meta.url)),
    'utf8',
  );
})();

describe('models tab source contract', () => {
  const source = tabContract;

  test('the inventory is never gated by the live toggle', () => {
    assert.doesNotMatch(source, /live_transcription\s*\|\|\s*nativeEngine/);
    assert.doesNotMatch(source, /liveDisabledInModels/);
    assert.doesNotMatch(source, /\{\#if \$settings\.live_transcription\s*\|\|/);
  });

  test('the status strip and its anchor jumps are gone', () => {
    assert.doesNotMatch(source, /status-strip/);
    assert.doesNotMatch(source, /scrollToGroup/);
    assert.doesNotMatch(source, /statusRecognition/);
    assert.doesNotMatch(source, /statusAI/);
  });

  test('no raw paths or protocol strings render by default', () => {
    assert.doesNotMatch(source, /protocol 1/);
    assert.match(source, /modelsAdvancedDisk/);
    assert.doesNotMatch(source, /cache_path/);
  });

  test('every group renders through the shared row component', () => {
    assert.match(source, /import ModelRow from '\.\/ModelRow\.svelte'/);
    assert.match(source, /import ComputeCard from '\.\/ComputeCard\.svelte'/);
    assert.match(source, /import ModelGroup from '\.\/ModelGroup\.svelte'/);
    assert.match(source, /selectTranscriptionModel\(/);
  });
});

const { recommendQuant } = await import('../src/lib/models-view.js');

describe('recommendQuant', () => {
  // Nemotron streaming quants, ~real sizes in bytes.
  const quants = [
    { id: 'q4', short: 'Q4', quant: 'Q4_K_M', downloadBytes: 495 * 1024**2, downloaded: true },
    { id: 'q5', short: 'Q5', quant: 'Q5_K_M', downloadBytes: 559 * 1024**2, downloaded: false },
    { id: 'q8', short: 'Q8', quant: 'Q8_0', downloadBytes: 751 * 1024**2, downloaded: false },
  ];

  test('the largest quant whose working set fits the VRAM wins', () => {
    // 4 GiB card: the working set of the largest fitting quant wins —
    // workingSet = downloadBytes * 1.25, so Q8 (751 MB → ~0.92 GiB) fits.
    const pick = recommendQuant(quants, 4 * 1024**3);
    assert.equal(pick.id, 'q8');
  });

  test('a bigger downloadBytes family member never beats a larger working set', () => {
    const family = [
      { id: 'a', short: 'A', downloadBytes: 600 * 1024**2 },
      { id: 'b', short: 'B', downloadBytes: 500 * 1024**2, downloaded: true },
    ];
    assert.equal(recommendQuant(family, 5 * 1024**3).id, 'a');
  });

  test('an undownloaded quant can be the recommendation', () => {
    const family = quants.map((q) => ({ ...q, downloaded: false }));
    assert.equal(recommendQuant(family, 4 * 1024**3).id, 'q8');
  });

  test('nothing fits a tiny card, so nobody is recommended', () => {
    assert.equal(recommendQuant(quants, 300 * 1024**2), null);
  });

  test('no VRAM information means no recommendation', () => {
    assert.equal(recommendQuant(quants, null), null);
    assert.equal(recommendQuant(quants, 0), null);
  });

  test('empty or broken input degrades to no recommendation', () => {
    assert.equal(recommendQuant([], 4 * 1024**3), null);
    assert.equal(recommendQuant(null, 4 * 1024**3), null);
  });

  test('a CPU-only machine gets no quant recommendation', () => {
    assert.equal(recommendQuant(quants, null, { device: 'cpu' }), null);
  });

  test('the recommendation never overrides what is already active', () => {
    // Not this function's job to know the active id, but the section only
    // shows the star when the recommended quant is not already active.
    const pick = recommendQuant(quants, 4 * 1024**3, { activeId: 'q8' });
    assert.equal(pick.id, 'q8');
  });
});

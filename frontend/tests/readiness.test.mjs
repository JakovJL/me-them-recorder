import { test, describe } from 'node:test';
import assert from 'node:assert/strict';
import {
  NEMOTRON_DEFAULT_QUANT, credentialArgs, isProviderSetupError, providerHasKey,
  recommendPath, recordReadiness, setupProgress, settingsSectionForError,
} from '../src/lib/readiness.js';

// Onboarding without a wizard: what the record disc and the row under it
// show before Start, decided from the host's preflight.

const nemotronTarget = {
  engine: 'nemotron', mode: 'call', model: NEMOTRON_DEFAULT_QUANT, install: 'setup',
  components: [
    { id: 'live-runtime', download_bytes: 81_000_000, disk_bytes: 81_000_000 },
    { id: NEMOTRON_DEFAULT_QUANT, download_bytes: 495_831_520, disk_bytes: 495_831_520 },
  ],
  download_bytes: 576_831_520,
  disk_bytes: 576_831_520,
};

describe('recommendPath', () => {
  test('a language Nemotron knows gets Nemotron, any other gets Whisper small', () => {
    assert.equal(recommendPath({ uiLanguage: 'ru' }).engine, 'nemotron');
    assert.equal(recommendPath({ uiLanguage: 'zh' }).engine, 'nemotron');
    assert.equal(recommendPath({ uiLanguage: 'en-US' }).engine, 'nemotron');
    const korean = recommendPath({ uiLanguage: 'ko' });
    assert.deepEqual([korean.engine, korean.model], ['local', 'small']);
    assert.equal(recommendPath({ uiLanguage: 'uk' }).engine, 'local');
  });

  test('an explicit transcription language beats the interface language', () => {
    assert.equal(recommendPath({ language: 'pl', uiLanguage: 'en' }).engine, 'local');
    assert.equal(recommendPath({ language: 'de', uiLanguage: 'ko' }).engine, 'nemotron');
    assert.equal(recommendPath({ language: 'auto', uiLanguage: 'ko' }).engine, 'local');
  });

  test('Interview always streams, Room always runs the Whisper pipeline', () => {
    assert.equal(recommendPath({ mode: 'interview', uiLanguage: 'ko' }).engine, 'nemotron');
    assert.equal(recommendPath({ mode: 'room', uiLanguage: 'ru' }).engine, 'local');
  });

  test('the live catalogue decides the Nemotron languages when it is known', () => {
    const liveModels = [{ id: NEMOTRON_DEFAULT_QUANT, languages: ['auto', 'en'] }];
    assert.equal(recommendPath({ uiLanguage: 'ru', liveModels }).engine, 'local');
    assert.equal(recommendPath({ uiLanguage: 'en', liveModels }).engine, 'nemotron');
  });
});

describe('setupProgress', () => {
  test('components already behind the job count in full', () => {
    const components = [{ id: 'a', download_bytes: 100 }, { id: 'b', download_bytes: 300 }];
    assert.equal(setupProgress(components, { state: 'running', component: 'a', done_bytes: 50, total_bytes: 100 }), 13);
    assert.equal(setupProgress(components, { state: 'running', component: 'b', done_bytes: 150, total_bytes: 300 }), 63);
    assert.equal(setupProgress(components, { state: 'running', stage: 'starting', component: '' }), 0);
    assert.equal(setupProgress(components, { state: 'complete' }), null);
    assert.equal(setupProgress([], { state: 'running', component: 'a' }), null);
  });
});

describe('recordReadiness', () => {
  test('no preflight yet keeps the old disc', () => {
    assert.deepEqual(recordReadiness({}), { state: 'unknown' });
  });

  test('ready means Start records', () => {
    assert.deepEqual(recordReadiness({ preflight: { ready: true } }), { state: 'ready' });
  });

  test('a missing install offers one download with its size and parts', () => {
    const state = recordReadiness({ preflight: { ready: false, reason: 'setup', target: nemotronTarget } });
    assert.equal(state.state, 'needs_download');
    assert.equal(state.kind, 'nemotron');
    assert.equal(state.bytes, 576_831_520);
    assert.equal(state.components.length, 2);
    assert.equal(state.error, null);
  });

  test('a failed setup job keeps the offer and says why', () => {
    const error = { key: 'error.localRuntimeUnexpected' };
    const state = recordReadiness({
      preflight: { ready: false, reason: 'setup', target: nemotronTarget },
      setupJob: { state: 'error', error },
    });
    assert.equal(state.state, 'needs_download');
    assert.deepEqual(state.error, error);
  });

  test('a running setup shows overall progress, even before the host says ready', () => {
    const state = recordReadiness({
      preflight: { ready: false, reason: 'setup', target: nemotronTarget },
      setupJob: { state: 'running', component: NEMOTRON_DEFAULT_QUANT, done_bytes: 0, total_bytes: 495_831_520 },
    });
    assert.equal(state.state, 'downloading');
    assert.equal(state.source, 'setup');
    assert.equal(state.pct, 14);
  });

  test('a running model download for the target is progress too', () => {
    const state = recordReadiness({
      preflight: { ready: false, reason: 'model', target: { ...nemotronTarget, install: 'model' } },
      modelDownload: { state: 'running', done_bytes: 50, total_bytes: 200 },
    });
    assert.deepEqual([state.state, state.pct, state.source], ['downloading', 25, 'model']);
  });

  test('Groq without a key asks for the key and keeps the local path as fallback', () => {
    const state = recordReadiness({ preflight: { ready: false, reason: 'key', target: nemotronTarget } });
    assert.equal(state.state, 'needs_key');
    assert.equal(state.fallback, nemotronTarget);
  });

  test('a mode the machine cannot record in is blocked, not offered a download', () => {
    const state = recordReadiness({ preflight: { ready: false, reason: 'blocked', blocked: 'room_gpu' } });
    assert.equal(state.state, 'blocked');
    assert.equal(state.reason, 'room_gpu');
  });

  test('nothing the row could install leaves Start to explain itself', () => {
    const target = { ...nemotronTarget, install: 'none', components: [] };
    assert.deepEqual(recordReadiness({ preflight: { ready: false, reason: 'model', target } }), { state: 'unknown' });
  });
});

describe('provider keys at the point of need', () => {
  test('a provider is usable with its key; custom needs a server and a model', () => {
    assert.equal(providerHasKey('openrouter', { openrouter: true }), true);
    assert.equal(providerHasKey('openrouter', {}), false);
    assert.equal(providerHasKey('cerebras', { cerebras: false }), false);
    assert.equal(providerHasKey('custom', {}, { custom_api_base_url: 'http://x/v1', custom_api_model: 'm' }), true);
    assert.equal(providerHasKey('custom', {}, { custom_api_base_url: 'http://x/v1' }), false);
  });

  test('a key is saved through the right save_credentials argument', () => {
    assert.deepEqual(credentialArgs('groq', ' g '), ['g', '']);
    assert.deepEqual(credentialArgs('hf', 'h'), ['', 'h']);
    assert.deepEqual(credentialArgs('openrouter', 'o'), ['', '', 'o']);
    assert.deepEqual(credentialArgs('cerebras', 'c'), ['', '', '', 'c']);
    assert.equal(credentialArgs('custom', 'x'), null);
  });

  test('errors point at the Settings section that fixes them', () => {
    assert.equal(settingsSectionForError('error.noOpenrouterKey'), 'keys');
    assert.equal(settingsSectionForError('error.noCerebrasKey'), 'keys');
    assert.equal(settingsSectionForError('error.customApiNotConfigured'), 'ai');
    assert.equal(isProviderSetupError('error.noGroqAnalysisKey'), true);
    assert.equal(isProviderSetupError('error.customApiNotConfigured'), true);
    assert.equal(isProviderSetupError('error.unexpected'), false);
  });
});

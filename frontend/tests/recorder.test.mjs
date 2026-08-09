import { test, describe, beforeEach, afterEach } from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { get } from 'svelte/store';
import { setupPywebviewMock } from './helpers.mjs';

setupPywebviewMock();

const {
  recState, settings, modelsState, settingsOpen, meetingGlossary, themName,
  roomMaxSpeakers, analysisFocus,
} = await import('../src/lib/store.js');
const { start, stop, analyze } = await import('../src/lib/recorder.js');
const { applyEvent } = await import('../src/lib/bridge.js');

describe('recorder', () => {
  let originalSetTimeout;
  beforeEach(() => {
    originalSetTimeout = globalThis.setTimeout;
    globalThis.setTimeout = () => 0;
  });
  afterEach(() => {
    globalThis.setTimeout = originalSetTimeout;
  });

  test('analyze sends the current summary focus with the request', async () => {
    let captured;
    window.pywebview.api.analyze_transcript = (focus) => {
      captured = focus;
      return { ok: true };
    };
    analysisFocus.set({
      sections: ['tasks'],
      emphasis: 'detailed',
      instructions: 'подчеркни дедлайны',
    });

    await analyze();

    assert.deepEqual(captured, {
      sections: ['tasks'],
      emphasis: 'detailed',
      instructions: 'подчеркни дедлайны',
    });
  });

  test('stop updates the controls before the bridge call resolves', async () => {
    let finishStop;
    window.pywebview.api.stop_recording = () => new Promise((resolve) => {
      finishStop = resolve;
    });
    recState.set('recording');
    const pending = stop();
    assert.equal(
      get(recState),
      'saving',
      'Stop must update the controls before the bridge call resolves',
    );
    finishStop({ ok: true });
    await pending;
    assert.equal(get(recState), 'saving');
  });

  test('a rejected stop restores the previous recording state', async () => {
    window.pywebview.api.stop_recording = async () => ({
      ok: false,
      error: { key: 'error.noActiveRecording', params: {} },
    });
    recState.set('paused');
    await stop();
    assert.equal(
      get(recState),
      'paused',
      'A rejected Stop must restore the previous recording state',
    );
  });

  test('missing whisper downloads directly instead of opening settings', async () => {
    const modelCalls = [];
    window.confirm = () => true;
    window.pywebview.api.start_recording = async () => ({
      ok: false,
      error: {
        key: 'error.localModelNotDownloaded',
        params: { name: 'Whisper medium' },
      },
    });
    window.pywebview.api.set_model = async (value) => {
      modelCalls.push(['set_model', value]);
    };
    window.pywebview.api.download_model = async (id) => {
      modelCalls.push(['download_model', id]);
      return { ok: true };
    };
    recState.set('idle');
    settingsOpen.set(false);
    settings.update((state) => ({ ...state, engine: 'local', model: 'medium' }));
    modelsState.set({
      models: [{
        id: 'whisper-medium', name: 'Whisper medium', downloaded: false,
        approx_bytes: 1_000,
      }],
      download: null,
    });

    await start();

    assert.deepEqual(modelCalls, [
      ['set_model', 'medium'],
      ['download_model', 'whisper-medium'],
    ]);
    assert.equal(
      get(settingsOpen),
      false,
      'missing Whisper should download directly instead of opening Settings',
    );
  });

  test('meeting context replaces stale per-meeting glossary and name', () => {
    meetingGlossary.set(['old term']);
    themName.set('Old person');

    applyEvent({
      kind: 'meeting_context',
      payload: { meeting_glossary: [], them_name: '' },
    });

    assert.deepEqual(get(meetingGlossary), []);
    assert.equal(get(themName), '');
  });

  test('Room start passes the selected maximum speaker count', async () => {
    const calls = [];
    window.pywebview.api.start_recording = async (maxSpeakers) => {
      calls.push(maxSpeakers);
      return { ok: true };
    };
    recState.set('idle');
    settings.update((state) => ({ ...state, mode: 'room', engine: 'groq' }));
    roomMaxSpeakers.set(3);

    await start();

    assert.deepEqual(calls, [3]);
  });

  test('Online room start passes the selected maximum speaker count', async () => {
    const calls = [];
    window.pywebview.api.start_recording = async (maxSpeakers) => {
      calls.push(maxSpeakers);
      return { ok: true };
    };
    recState.set('idle');
    settings.update((state) => ({ ...state, mode: 'online', engine: 'groq' }));
    roomMaxSpeakers.set(10);

    await start();

    assert.deepEqual(calls, [10]);
  });

  test('oversized recorder content remains reachable in a short window', async () => {
    const source = await readFile(
      new URL('../src/components/Recorder.svelte', import.meta.url),
      'utf8',
    );

    assert.match(source, /\.recorder\s*\{[\s\S]*?justify-content:\s*safe center;/);
    assert.match(source, /\.recorder\s*\{[\s\S]*?overflow-y:\s*auto;/);
  });
});

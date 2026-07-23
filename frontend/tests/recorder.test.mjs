import assert from 'node:assert/strict';
import { get } from 'svelte/store';

globalThis.window = {
  pywebview: {
    api: {},
  },
};

const { recState } = await import('../src/lib/store.js');
const { stop } = await import('../src/lib/recorder.js');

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

const originalSetTimeout = globalThis.setTimeout;
globalThis.setTimeout = () => 0;
try {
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
} finally {
  globalThis.setTimeout = originalSetTimeout;
}

console.log('ok - Stop switches to saving immediately and rolls back on rejection');

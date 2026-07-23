import assert from 'node:assert/strict';
import { get } from 'svelte/store';

globalThis.window = { pywebview: { api: {} } };

const { transcriptionProgress } = await import('../src/lib/store.js');
const { applyEvent } = await import('../src/lib/bridge.js');

// A progress event decomposes [done, total] into the store (the same numbers the
// localized status string already carries), so the right panel can draw a bar.
applyEvent({ kind: 'progress', payload: [3, 10] });
assert.deepEqual(
  get(transcriptionProgress), [3, 10],
  'progress event must set transcriptionProgress to [done, total]',
);

// Starting a new transcription resets the bar to empty.
applyEvent({ kind: 'transcription_state', payload: 'running' });
assert.deepEqual(
  get(transcriptionProgress), [0, 0],
  'transcription_state running must reset the bar',
);

// Returning to idle also resets it (no stale 100% hanging into the ready stage).
applyEvent({ kind: 'progress', payload: [10, 10] });
applyEvent({ kind: 'transcription_state', payload: 'idle' });
assert.deepEqual(
  get(transcriptionProgress), [0, 0],
  'transcription_state idle must reset the bar',
);

console.log('ok - transcriptionProgress tracks the progress event and resets with state');

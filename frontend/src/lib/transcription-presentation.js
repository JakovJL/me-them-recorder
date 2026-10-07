import { writable, derived } from 'svelte/store';
import { transcriptionState, recState, batch } from './store.js';

// These subscriptions live with the app, rather than a mounted screen. In
// particular, optimistic import admission precedes the backend's running event.
export const transcriptionSession = writable(null);
export const batchTranscriptionSession = writable(null);
let normalSession = null;
let batchSession = null;
let batchIndex = null;
let serial = 0;

function createSession() {
    const random =
        globalThis.crypto?.getRandomValues?.(new Uint32Array(1))[0] ??
        Math.floor(Math.random() * 4294967296);
    return { seed: (random ^ ++serial) >>> 0, seconds: 0, startedAt: Date.now() };
}

derived([transcriptionState, recState], ([state, capture]) =>
    postTranscriptionRunning(state, capture),
).subscribe((running) => {
    if (running && !normalSession) {
        normalSession = createSession();
        transcriptionSession.set(normalSession);
    } else if (!running && normalSession) {
        normalSession = null;
        transcriptionSession.set(null);
    }
});

batch.subscribe((queue) => {
    const index = queue.state === 'running' ? queue.current : null;
    if (index === null || index === undefined) {
        if (batchSession) batchTranscriptionSession.set(null);
        batchSession = null;
        batchIndex = null;
    } else if (!batchSession || index !== batchIndex) {
        batchIndex = index;
        batchSession = createSession();
        batchTranscriptionSession.set(batchSession);
    }
});

export function postTranscriptionRunning(state, captureState) {
    return (
        state === 'running' &&
        !['recording', 'paused', 'saving', 'save_error'].includes(captureState)
    );
}

export function transcriptionSceneOwnsProgress(view, tab, state, captureState) {
    return (
        postTranscriptionRunning(state, captureState) &&
        (view === 'recorder' || (view === 'transcript' && tab === 'transcript'))
    );
}

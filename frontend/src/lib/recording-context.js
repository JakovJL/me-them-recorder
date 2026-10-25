import { get } from 'svelte/store';
import { call, showToast } from './bridge.js';
import { recordingContext } from './store.js';

// Independent next-capture metadata (BUG-053).
//
// The backend owns the authoritative snapshot: an opaque owner, a generation
// that rises on every draft <-> recording transition, and a per-owner revision
// that must rise with local edits. This module is the only writer of that
// snapshot from the Recorder form. It keeps the raw field values the user is
// typing while accepting the trimmed acknowledgement, so trailing spaces used
// to separate words are never eaten by an echo.
//
// The workspace stores (meetingTitle/themName) are a different channel and are
// never touched here.

const FORM_FIELDS = ['meeting_title', 'them_name'];

function emptyForm() {
  return { meeting_title: '', them_name: '' };
}

function normalizeRaw(value) {
  return {
    meeting_title: typeof value?.meeting_title === 'string' ? value.meeting_title : '',
    them_name: typeof value?.them_name === 'string' ? value.them_name : '',
  };
}

function normalized(form) {
  return {
    meeting_title: String(form.meeting_title || '').trim(),
    them_name: String(form.them_name || '').trim(),
  };
}

function sameNormalized(left, right) {
  const a = normalized(left);
  const b = normalized(right);
  return a.meeting_title === b.meeting_title && a.them_name === b.them_name;
}

function normalizeSnapshot(snapshot) {
  if (!snapshot || typeof snapshot !== 'object') return null;
  const { owner, generation, revision, phase } = snapshot;
  if (typeof owner !== 'string' || !owner) return null;
  if (!Number.isInteger(generation) || generation < 0) return null;
  if (!Number.isInteger(revision) || revision < 0) return null;
  return {
    owner,
    generation,
    revision,
    phase: phase === 'recording' ? 'recording' : 'draft',
    meeting_title: typeof snapshot.meeting_title === 'string' ? snapshot.meeting_title : '',
    them_name: typeof snapshot.them_name === 'string' ? snapshot.them_name : '',
  };
}

function bridgeMethod(name) {
  const api = typeof window !== 'undefined' ? window.pywebview?.api : null;
  return typeof api?.[name] === 'function' ? api[name] : null;
}

function hasWriteBridge() {
  return Boolean(bridgeMethod('set_recording_context'));
}

function rawFromStore() {
  return normalizeRaw(get(recordingContext));
}

let base = null;
let form = emptyForm();
let syncCounter = 0;
let lastObserved = emptyForm();
let lastRequest = null;
let lastRequestedRevision = -1;
let applying = false;
let stopSync = null;
let queue = Promise.resolve();

function publish() {
  applying = true;
  try {
    recordingContext.set({
      owner: base?.owner || '',
      generation: base?.generation || 0,
      revision: base?.revision || 0,
      phase: base?.phase || 'draft',
      meeting_title: form.meeting_title,
      them_name: form.them_name,
      initialized: Boolean(base),
      sync: syncCounter,
    });
  } finally {
    applying = false;
  }
  lastObserved = { ...form };
}

function adoptSnapshot(snapshot) {
  base = { ...snapshot };
  form = {
    meeting_title: snapshot.meeting_title,
    them_name: snapshot.them_name,
  };
  lastRequest = null;
  lastRequestedRevision = snapshot.revision;
  syncCounter += 1;
  publish();
}

function updateBase(snapshot) {
  base = { ...snapshot };
  lastRequestedRevision = Math.max(lastRequestedRevision, snapshot.revision);
  publish();
}

function nextRevision() {
  const known = Math.max(
    base?.revision ?? 0,
    lastRequestedRevision,
    lastRequest?.revision ?? -1,
  );
  lastRequestedRevision = known + 1;
  return lastRequestedRevision;
}

function buildRequest() {
  return {
    owner: base.owner,
    generation: base.generation,
    revision: nextRevision(),
    phase: base.phase,
    meeting_title: form.meeting_title,
    them_name: form.them_name,
  };
}

// Reconcile an authoritative snapshot that arrived outside a write ack
// (initial state, transition event, or a stale response). Older owners and
// older revisions are dropped; a newer generation replaces the draft
// wholesale; a newer revision of the same owner updates metadata but never
// overwrites local input the user has not persisted yet.
export function applyRecordingContext(snapshot) {
  const next = normalizeSnapshot(snapshot);
  if (!next) return false;
  if (!base) {
    adoptSnapshot(next);
    return true;
  }
  if (next.generation < base.generation) return false;
  if (next.generation === base.generation) {
    if (next.owner !== base.owner) return false;
    if (next.revision < base.revision) return false;
    if (next.revision === base.revision) {
      if (!sameNormalized(next, base)) return false;
      if (next.phase !== base.phase) {
        base = { ...base, phase: next.phase };
        publish();
      }
      return false;
    }
    const local = rawFromStore();
    const dirty = !sameNormalized(local, base);
    base = { ...next };
    lastRequestedRevision = Math.max(lastRequestedRevision, next.revision);
    if (!dirty) {
      form = {
        meeting_title: next.meeting_title,
        them_name: next.them_name,
      };
      syncCounter += 1;
    }
    publish();
    return true;
  }
  adoptSnapshot(next);
  return true;
}

function reconcileStale(snapshot) {
  const next = normalizeSnapshot(snapshot);
  if (!next) return;
  if (!base || next.generation > base.generation) {
    adoptSnapshot(next);
    return;
  }
  if (next.generation !== base.generation || next.owner !== base.owner) return;
  if (next.revision < base.revision) return;
  const local = rawFromStore();
  const dirty = !sameNormalized(local, base);
  base = { ...next };
  lastRequestedRevision = Math.max(lastRequestedRevision, next.revision);
  if (!dirty) {
    form = {
      meeting_title: next.meeting_title,
      them_name: next.them_name,
    };
    syncCounter += 1;
  }
  publish();
}

function reportError(error) {
  if (error) showToast(error, 'error');
}

async function ensureInitialized() {
  if (base) return true;
  if (!bridgeMethod('get_recording_context')) return false;
  try {
    const snapshot = await call('get_recording_context');
    const next = normalizeSnapshot(snapshot);
    if (!next) return false;
    applyRecordingContext(next);
    return Boolean(base);
  } catch {
    return false;
  }
}

async function sendOnce() {
  if (!base) {
    const initialized = await ensureInitialized();
    if (!initialized) {
      if (!sameNormalized(form, emptyForm())) {
        reportError({ key: 'error.noDataToSave' });
      }
      return false;
    }
  }
  if (sameNormalized(form, base)) return true;
  const request = buildRequest();
  lastRequest = request;
  let result;
  try {
    result = await call('set_recording_context', request);
  } catch (error) {
    reportError({ key: 'error.unexpected', params: { message: String(error?.message || error) } });
    return false;
  }
  if (result?.ok && result.recording_context) {
    const ack = normalizeSnapshot(result.recording_context);
    if (ack && ack.generation === base.generation && ack.owner === base.owner
        && ack.revision >= base.revision) {
      updateBase(ack);
    } else if (ack && ack.generation > base.generation) {
      applyRecordingContext(ack);
    }
    return true;
  }
  if (result?.stale && result.recording_context) {
    reconcileStale(result.recording_context);
    return false;
  }
  if (result?.recording_context) reconcileStale(result.recording_context);
  reportError(result?.error);
  return false;
}

function enqueue(task) {
  const run = queue.then(task, task);
  queue = run.catch(() => {});
  return run;
}

export function startRecordingContextSync() {
  if (stopSync) return stopSync;
  lastObserved = rawFromStore();
  const unsubscribe = recordingContext.subscribe((value) => {
    if (applying) return;
    const raw = normalizeRaw(value);
    if (FORM_FIELDS.every((field) => raw[field] === lastObserved[field])) return;
    lastObserved = { ...raw };
    form = { ...raw };
    if (!hasWriteBridge()) return;
    enqueue(async () => {
      if (!base) {
        const initialized = await ensureInitialized();
        if (!initialized) return;
      }
      await sendOnce();
    });
  });
  if (!base && bridgeMethod('get_recording_context')) {
    enqueue(() => ensureInitialized());
  }
  stopSync = () => {
    unsubscribe();
    stopSync = null;
  };
  return stopSync;
}

// Await the latest input before admitting a capture or a single-file import.
// Every queued task re-reads the live store values, so a Start that follows an
// immediate hotkey keystroke still carries the last character. Returns false
// when the backend rejected any part, leaving the entered values in place.
export function flushRecordingContext() {
  return enqueue(async () => {
    if (!hasWriteBridge()) return true;
    form = rawFromStore();
    if (!base) {
      const initialized = await ensureInitialized();
      if (!initialized) {
        if (!sameNormalized(form, emptyForm())) {
          reportError({ key: 'error.noDataToSave' });
          return false;
        }
        return true;
      }
    }
    for (let attempt = 0; attempt < 8; attempt += 1) {
      form = rawFromStore();
      if (sameNormalized(form, base)) return true;
      const ok = await sendOnce();
      if (!ok) return false;
    }
    form = rawFromStore();
    return sameNormalized(form, base);
  });
}

export function hasActiveRecordingContext() {
  return Boolean(base && base.phase === 'recording');
}

// Whether this bridge can persist the independent draft at all. Legacy
// sessions/mocks without the additive methods keep their synchronous paths.
export function isRecordingContextAvailable() {
  return hasWriteBridge()
    && (Boolean(base) || Boolean(bridgeMethod('get_recording_context')));
}

export function canStopWithRecordingContext() {
  return hasActiveRecordingContext()
    && Boolean(bridgeMethod('stop_recording_with_context'));
}

// Stop commits the latest active-owner form and freezes the capture in the
// same bridge call, so no separate awaited flush can race capture teardown.
// Returns {usedContext:false} when no recording context is known (legacy
// sessions/tests still use the plain stop_recording path).
export async function stopRecordingWithContext() {
  if (!base || base.phase !== 'recording'
      || !hasWriteBridge() || !bridgeMethod('stop_recording_with_context')) {
    return { usedContext: false, result: null };
  }
  form = rawFromStore();
  const request = buildRequest();
  lastRequest = request;
  try {
    const result = await call('stop_recording_with_context', request);
    if (result?.recording_context) reconcileStale(result.recording_context);
    return { usedContext: true, result };
  } catch (error) {
    return {
      usedContext: true,
      result: {
        ok: false,
        error: { key: 'error.unexpected', params: { message: String(error?.message || error) } },
      },
    };
  }
}

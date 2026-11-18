// Actions of the readiness row under the record disc: install the offered
// transcription path, save a Groq key, cancel a running setup, and ask the
// host again whether Start would work. The pressed button is the consent
// for the download (TRN-004); nothing here downloads on its own.
import { get } from 'svelte/store';
import { call, showToast } from './bridge.js';
import { keyPresence, openSettingsAt, recordReadiness, settings } from './store.js';
import { ghostState, setGhostMode } from './ghost.js';
import { settingsSectionForError } from './readiness.js';

let refreshTimer = null;
let refreshSerial = 0;

/** Ask the host for a fresh preflight; replies older than the newest are dropped. */
export function refreshReadiness(delay = 200) {
  clearTimeout(refreshTimer);
  refreshTimer = setTimeout(async () => {
    refreshTimer = null;
    const serial = ++refreshSerial;
    let next = null;
    try {
      next = await call('get_record_readiness');
    } catch {
      return; // an older host without the preflight: the disc keeps its old behaviour
    }
    if (serial === refreshSerial && next && typeof next === 'object') recordReadiness.set(next);
  }, delay);
}

/**
 * Install what the preflight's target needs. Whisper first persists the
 * promised model through `set_engine`, because the setup plan prices and
 * downloads the selected model, not the one the button names.
 */
export async function installTarget(target) {
  if (!target) return { ok: false };
  const mode = target.mode || get(settings).mode || 'call';
  if (target.engine === 'local' && target.model) {
    const switched = await call('set_engine', 'local', target.model);
    if (switched && switched.ok !== false && !switched.needs_local_setup) {
      settings.update((s) => ({ ...s, engine: 'local', model: target.model }));
    }
  }
  if (target.install === 'model') {
    const started = await call('download_model', `whisper-${target.model || 'small'}`);
    if (started && started.ok === false && started.error) showToast(started.error, 'error');
    refreshReadiness(0);
    return started || { ok: false };
  }
  const started = await call('download_local_setup', target.engine || 'local', mode);
  if (started && started.ok === false && started.error) showToast(started.error, 'error');
  refreshReadiness(0);
  return started || { ok: false };
}

/** Save and verify a Groq key, then make Groq the engine. */
export async function saveGroqKey(key) {
  const result = await call('save_credentials', String(key || '').trim(), '');
  if (!result || result.ok === false) return { ok: false, error: result?.error || null };
  if (result.groq && result.groq.ok === false) return { ok: false, error: result.groq.message || null };
  keyPresence.update((keys) => ({ ...keys, groq: true }));
  const switched = await call('set_engine', 'groq');
  if (switched && switched.ok === false) return { ok: false, error: switched.error || null };
  settings.update((s) => ({ ...s, engine: 'groq' }));
  refreshReadiness(0);
  return { ok: true };
}

/**
 * Open the Settings section that fixes a provider error. Ghost is a small
 * capture-excluded window with no room for Settings, so it is left first;
 * the recording itself goes on.
 */
export async function openProviderSettings(errorKey) {
  if (get(ghostState).enabled) await setGhostMode(false);
  openSettingsAt(settingsSectionForError(errorKey));
}

export async function cancelSetup(source) {
  if (source === 'model') await call('cancel_model_download');
  else if (source === 'live') await call('cancel_live_download');
  else await call('cancel_local_setup');
  refreshReadiness(0);
}

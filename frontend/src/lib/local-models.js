import { get } from 'svelte/store';

import { call, showToast } from './bridge.js';
import { formatBytes } from './format.js';
import { tNow as t } from './i18n.svelte.js';
import { modelDownload, modelsState, settings } from './store.js';

export function whisperModelEntry(value) {
  return (get(modelsState).models || []).find(
    (model) => model.id === `whisper-${value}`,
  ) || null;
}

export async function selectWhisperModel(value) {
  const current = get(settings);
  const previous = current.model;
  const entry = current.engine === 'local' ? whisperModelEntry(value) : null;
  const needsDownload = !!entry && !entry.downloaded;

  if (needsDownload) {
    const confirmed = window.confirm(
      t('sidebar.confirmModelDownload', {
        name: entry.name,
        size: formatBytes(entry.approx_bytes, t),
      }),
    );
    if (!confirmed) return { ok: false, handled: true, cancelled: true };
  }

  settings.update((state) => ({ ...state, model: value }));
  try {
    await call('set_model', value);
    if (!needsDownload) return { ok: true, handled: true, downloading: false };

    // Mirror the intent before awaiting the bridge: a tiny/instant test
    // download may finish and publish its clearing event before the bridge
    // promise resolves. Setting this afterwards would resurrect stale state.
    modelDownload.set({
      model_id: entry.id,
      state: 'running',
      done_bytes: 0,
      total_bytes: entry.approx_bytes,
      speed_bps: 0,
      eta_seconds: 0,
      error: null,
    });
    const result = await call('download_model', entry.id);
    if (result.ok) {
      return { ok: true, handled: true, downloading: true };
    }

    modelDownload.set(null);
    settings.update((state) => ({ ...state, model: previous }));
    await call('set_model', previous);
    showToast(result.error, 'error');
    return { ok: false, handled: true, cancelled: false };
  } catch (error) {
    modelDownload.set(null);
    settings.update((state) => ({ ...state, model: previous }));
    try {
      await call('set_model', previous);
    } catch {
      // The original bridge failure is the useful error to show.
    }
    showToast(
      t('error.unexpected', { message: error?.message || error }),
      'error',
    );
    return { ok: false, handled: true, cancelled: false };
  }
}

export async function offerActiveWhisperDownload() {
  const current = get(settings);
  if (current.engine !== 'local') return { handled: false };
  const entry = whisperModelEntry(current.model);
  if (!entry || entry.downloaded) return { handled: false };
  return selectWhisperModel(current.model);
}

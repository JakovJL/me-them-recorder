import { get } from 'svelte/store';

import { call, showToast } from './bridge.js';
import { confirmDialog } from './confirm.js';
import { formatBytes } from './format.js';
import { tNow as t } from './i18n.svelte.js';
import { modelDownload, modelsState, settings } from './store.js';

export function whisperModelEntry(value) {
  return (get(modelsState).models || []).find(
    (model) => model.id === `whisper-${value}`,
  ) || null;
}

// Options for the Model dropdown on the Nemotron engine: the quant catalog
// (live-streaming GGUF models) is the engine's model list, so the plain Model
// field and the streaming picker share one label format. Pure on purpose so
// the label mapping is unit-testable without stores.
export function nemotronModelOptions(models) {
  return (models || []).map((model) => ({
    value: model.id,
    label: `Nemotron 3.5 0.6B · ${String(model.quant || '').replace('_K_M', '').replace('_0', '')}`,
  }));
}

// Options for the Improve dialog's engine/model picker: every downloaded
// Whisper model is a valid one-off improve engine, and Groq joins the list only
// when its key is saved. Nemotron is never offered — the backend refuses it as
// an improve engine because its offline replay already produced the final text.
// Pure on purpose so the choice list is unit-testable without stores.
export function improveOptions(models, hasGroqKey) {
  const options = (models || [])
    .filter((m) => m.id?.startsWith('whisper-') && m.downloaded)
    .map((m) => ({
      engine: 'local',
      model: m.id.replace('whisper-', ''),
      label: `WhisperX · ${m.id.replace('whisper-', '')}`,
    }));
  if (hasGroqKey) options.push({ engine: 'groq', model: null, label: 'Groq' });
  return options;
}

// The Improve dialog's default pick: the choice matching the engine this pass
// would actually use. A nemotron settings engine improves through local
// Whisper (the backend refuses nemotron for improve and defaults to the
// settings whisper_model), and for such a user the settings ``model`` holds
// the engine's live GGUF id — so the local match resolves through
// ``activeWhisper`` (the models snapshot's mirror of whisper_model) instead.
// Returns the first choice when nothing matches and null for an empty list.
// Pure on purpose so the default selection is unit-testable without stores.
export function defaultImproveChoice(choices, engine, model, activeWhisper = '') {
  const list = choices || [];
  if (list.length === 0) return null;
  const effectiveEngine = engine === 'nemotron' ? 'local' : engine;
  const wanted = engine === 'nemotron' ? activeWhisper : model;
  const match = list.find(
    (choice) => choice.engine === effectiveEngine
      && (effectiveEngine === 'groq' || choice.model === wanted),
  );
  return match || list[0];
}

export async function selectWhisperModel(value) {
  const current = get(settings);
  const previous = current.model;
  const entry = current.engine === 'local' ? whisperModelEntry(value) : null;
  const needsDownload = !!entry && !entry.downloaded;

  if (needsDownload) {
    const confirmed = await confirmDialog({
      title: t('dialog.titleDownloadModel'),
      message: t('sidebar.confirmModelDownload', {
        name: entry.name,
        size: formatBytes(entry.approx_bytes, t),
      }),
      confirmLabel: t('dialog.download'),
      cancelLabel: t('dialog.cancel'),
    });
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

// Whether an active model download/prewarm should block recording and model
// controls for the *currently selected* flow. A Whisper download or prewarm
// only matters on the Local engine; a pyannote download only matters in
// Room/Online mode (every engine needs it for diarization there). This lets the
// user flip to Groq/Call and record immediately while a local model keeps warming in the
// background. Pure on purpose so it is unit-testable without stores.
export function modelDownloadRelevant(download, flowSettings) {
  if (!download) return false;
  const state = download.state;
  if (state !== 'running' && state !== 'prewarming') return false;
  const engine = flowSettings?.engine;
  const mode = flowSettings?.mode;
  if (state === 'prewarming') return engine === 'local';
  const id = download.model_id || '';
  if (id.startsWith('whisper-')) return engine === 'local';
  if (id.startsWith('pyannote')) return ['room', 'online'].includes(mode);
  return false;
}

// Readiness behind the four compact status items in Settings → Models.
// Keep it pure so credentials and optional key semantics cannot drift between
// the visual strip and focused tests. In particular, Groq transcription needs
// a key, while a Custom API may intentionally be an unauthenticated localhost
// endpoint and is ready once its saved URL/model pair exists.
export function modelCapabilityReadiness(flowSettings, state, credentials = {}) {
  const models = state?.models || [];
  const activeWhisper = models.find(
    (model) => model.kind === 'whisper'
      && model.size_id === state?.active_whisper,
  );
  const live = state?.live_streaming || {};
  const liveModelReady = (live.models || []).some(
    (model) => model.id === flowSettings?.live_streaming_model
      && model.downloaded,
  );
  const analysisProvider = flowSettings?.analysis_provider;

  return {
    recognition: flowSettings?.engine === 'groq'
      ? Boolean(credentials.groq)
      : Boolean(activeWhisper?.downloaded),
    live: !flowSettings?.live_transcription
      || flowSettings?.live_transcription_method !== 'streaming'
      || Boolean(live.runtime?.ready && liveModelReady),
    speakers: models.some(
      (model) => model.kind === 'pyannote' && model.downloaded,
    ),
    ai: analysisProvider === 'openrouter'
      ? Boolean(credentials.openrouter)
      : analysisProvider === 'custom'
        ? Boolean(
          flowSettings?.custom_api_base_url
          && flowSettings?.custom_api_model,
        )
        : false,
  };
}

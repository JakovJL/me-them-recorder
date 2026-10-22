import { get } from 'svelte/store';

import { call, showToast } from './bridge.js';
import { confirmDialog } from './confirm.js';
import { formatBytes, intlLocale } from './format.js';
import { tNow as t, locale } from './i18n.svelte.js';
import { modelDownload, modelsState, settings, showLocalSetup } from './store.js';
import { nativeModelLabel, nemotronModelLabel } from './models-view.js';

// Re-exported so existing importers (the models tab) keep one entry point for
// model naming; the implementations live in models-view.js.
export { nativeModelLabel };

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
  return (models || [])
    .filter((model) => model.streaming !== false)
    .map((model) => ({
      value: model.id,
      label: nemotronModelLabel(model),
    }));
}

// Which engine a model choice belongs to. Live quant ids come from the
// catalog snapshot, Groq ids from the Cloud list; the native offline catalog
// is a separate id set; everything else is a local Whisper size.
export function modelEngineFor(value, liveModels = [], groqValues = [], nativeModels = []) {
  if ((nativeModels || []).some((model) => model.id === value)) return 'native';
  if ((liveModels || []).some((model) => model.id === value)) return 'nemotron';
  if ((groqValues || []).includes(value)) return 'groq';
  return 'local';
}

// A model that declares exactly one language gets a short badge; a null or
// multi-language list stays unbadged. The lone "auto" marker is language
// detection, not a single-language commitment, so it stays unbadged too.
export function singleLanguageBadge(languages) {
  return Array.isArray(languages) && languages.length === 1 && languages[0] !== 'auto'
    ? languages[0].toUpperCase()
    : '';
}

// Shared download-progress shape for the unified Model selector: the active
// download tuple is matched by model id for Whisper and by component id for
// live quants.
function downloadMeta(download, matchId, matchKey) {
  const active = download && download[matchKey] === matchId && download.state === 'running';
  return {
    downloading: Boolean(active),
    percent: active && download.total_bytes
      ? Math.round((download.done_bytes / download.total_bytes) * 100)
      : null,
  };
}

// The three option families of the unified Model dropdown. Each option carries
// everything the selector renders — value, label, owning engine, download
// state/percent/size, and a single-language badge — so the component stays
// presentation-only. Pure on purpose so the mapping is unit-testable.
export function whisperModelOptions(models, download = null) {
  return (models || [])
    .filter((model) => model.kind === 'whisper')
    .map((model) => {
      const { downloading, percent } = downloadMeta(download, model.id, 'model_id');
      return {
        value: model.size_id,
        label: model.name,
        engine: 'local',
        downloaded: Boolean(model.downloaded),
        downloading,
        percent,
        downloadBytes: model.approx_bytes || 0,
        badge: singleLanguageBadge(model.languages),
      };
    });
}

export function liveModelOptions(models, download = null) {
  return (models || [])
    .filter((model) => model.streaming !== false)
    .map((model) => {
      const { downloading, percent } = downloadMeta(download, model.id, 'component');
      return {
        value: model.id,
        label: nemotronModelLabel(model),
        engine: 'nemotron',
        downloaded: Boolean(model.downloaded),
        downloading,
        percent,
        downloadBytes: model.download_bytes || 0,
        badge: singleLanguageBadge(model.languages),
      };
    });
}

// The catalog snapshot mixes streaming Nemotron quants and offline native
// GGUFs; only the offline entries (streaming === false) belong to the native
// engine's Model group.
export function nativeModelOptions(models, download = null) {
  return (models || [])
    .filter((model) => model.streaming === false)
    .map((model) => {
      const { downloading, percent } = downloadMeta(download, model.id, 'component');
      return {
        value: model.id,
        label: nativeModelLabel(model),
        engine: 'native',
        downloaded: Boolean(model.downloaded),
        downloading,
        percent,
        downloadBytes: model.download_bytes || 0,
        badge: singleLanguageBadge(model.languages),
      };
    });
}

export function groqModelOptions(values) {
  return (values || []).map((id) => ({
    value: id,
    label: id,
    engine: 'groq',
    downloaded: true,
    downloading: false,
    percent: null,
    downloadBytes: 0,
    badge: '',
  }));
}

// Options for the Improve dialog's engine/model picker: every downloaded
// Whisper size and every downloaded Nemotron quant is a valid one-off improve
// engine, and Groq joins the list only when its key is saved. Purely built
// from catalog snapshots, so the choice list is unit-testable without stores.
export function improveOptions(models, liveModels, hasGroqKey) {
  const options = (models || [])
    .filter((m) => m.id?.startsWith('whisper-') && m.downloaded)
    .map((m) => ({
      engine: 'local',
      model: m.id.replace('whisper-', ''),
      label: `WhisperX · ${m.id.replace('whisper-', '')}`,
    }));
  const quants = Array.isArray(liveModels) ? liveModels : [];
  for (const quant of quants) {
    if (quant.streaming === false || !quant.downloaded) continue;
    options.push({
      engine: 'nemotron',
      model: quant.id,
      label: `Nemotron 3.5 · ${String(quant.quant || '').replace('_K_M', '').replace('_0', '')}`,
    });
  }
  for (const model of quants) {
    if (model.streaming !== false || !model.downloaded) continue;
    options.push({
      engine: 'native',
      model: model.id,
      label: nativeModelLabel(model),
    });
  }
  if (hasGroqKey) options.push({ engine: 'groq', model: null, label: 'Groq' });
  return options;
}

// The Improve dialog's default pick: the choice matching the engine/model this
// pass would actually use, falling back to the first choice (and null for an
// empty list). Groq matches by engine alone because its choice carries no
// model id. Pure on purpose so the default selection is unit-testable.
export function defaultImproveChoice(choices, engine, model) {
  const list = choices || [];
  const match = list.find(
    (choice) => choice.engine === engine
      && (engine === 'groq' || choice.model === model),
  );
  return match || list[0] || null;
}

// The Improve dialog disables the features an offline replay cannot honour:
// the Nemotron replay takes neither a glossary nor diarization; the native
// engine ignores glossary prompts but still supports pyannote diarization.
export function improveChoiceCapabilities(choice) {
  const nemotron = choice?.engine === 'nemotron';
  const native = choice?.engine === 'native';
  return { glossary: !nemotron && !native, diarization: !nemotron };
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
        size: formatBytes(entry.approx_bytes, t, intlLocale(get(locale))),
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

const WHISPER_ID_PREFIX = 'whisper-';

// The one place a `set_engine` result is folded into the settings store: the
// picked engine/model plus the coupled fields (the remembered local engine
// and the live coupling). A native pick also becomes the remembered
// `native_model` (the backend deliberately does not echo it), so Settings
// keeps highlighting the model the sidebar actually selected; other engines
// leave that memory alone. Pure on purpose so the merge is unit-testable.
export function mergeEngineSelection(state, result) {
  return {
    ...state,
    engine: result.engine,
    model: result.model,
    local_engine: result.local_engine ?? state.local_engine,
    live_transcription: result.live_transcription ?? state.live_transcription,
    live_transcription_method:
      result.live_transcription_method ?? state.live_transcription_method,
    native_model: result.engine === 'native' ? result.model : state.native_model,
    // The engine result's `model` is the engine's own model value — for
    // Nemotron that is the live quant id. The Models tab chip highlight
    // reads this field; without the merge the highlight stays glued to the
    // previous quant while the backend has already switched.
    ...(result.engine === 'nemotron' ? { live_streaming_model: result.model } : {}),
    // A non-streaming pick made in Interview returns the Call mode it fell
    // back to (Interview needs the streaming transcript).
    ...(result.mode !== undefined ? { mode: result.mode } : {}),
  };
}

function applyEngineResult(result) {
  settings.update((state) => mergeEngineSelection(state, result));
}

async function revertSelection(previous) {
  settings.update((state) => ({ ...state, ...previous }));
  try {
    await call('set_engine', previous.engine, previous.model);
  } catch {
    // The original download/bridge error is the useful one to show.
  }
}

// The unified Model selector's commit path: switch engine and model in one
// backend call, confirm then start the download for a missing offline model,
// and roll the whole selection back if that download fails. Returns a small
// outcome object so the component only maps it to UI feedback.
export async function selectTranscriptionModel(option) {
  const current = get(settings);
  const previous = {
    engine: current.engine,
    model: current.model,
    local_engine: current.local_engine,
    live_transcription: current.live_transcription,
    live_transcription_method: current.live_transcription_method,
    native_model: current.native_model,
  };
  const needsDownload = option.engine !== 'groq' && !option.downloaded;

  if (needsDownload) {
    const confirmed = await confirmDialog({
      title: t('dialog.titleDownloadModel'),
      message: t('sidebar.confirmModelDownload', {
        name: option.label,
        size: formatBytes(option.downloadBytes, t, intlLocale(get(locale))),
      }),
      confirmLabel: t('dialog.download'),
      cancelLabel: t('dialog.cancel'),
    });
    if (!confirmed) return { ok: false, handled: true, cancelled: true };
  }

  const result = await call('set_engine', option.engine, option.value);
  if (result?.needs_local_setup) {
    showLocalSetup(result.local_setup, 'selection');
    return { ok: false, handled: true, setup: true };
  }
  if (result?.ok === false) {
    showToast(result.error, 'error');
    return { ok: false, handled: true };
  }
  applyEngineResult(result);

  if (!needsDownload) return { ok: true, handled: true, downloading: false };

  try {
    const downloadCall = option.engine === 'nemotron' || option.engine === 'native'
      ? call('download_live_model', option.value)
      : call('download_model', `${WHISPER_ID_PREFIX}${option.value}`);
    const downloaded = await downloadCall;
    if (downloaded.ok) return { ok: true, handled: true, downloading: true };
    await revertSelection(previous);
    showToast(downloaded.error, 'error');
    return { ok: false, handled: true };
  } catch (error) {
    await revertSelection(previous);
    showToast(t('error.unexpected', { message: error?.message || error }), 'error');
    return { ok: false, handled: true };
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
// only matters on the Local engine, a Nemotron quant only on the Nemotron
// engine, and a pyannote download only in Room/Online mode (every engine needs
// it for diarization there). This lets the user flip to Groq/Call and record
// immediately while a local model keeps warming in the background. Pure on
// purpose so it is unit-testable without stores.
export function modelDownloadRelevant(download, flowSettings) {
  if (!download) return false;
  const state = download.state;
  if (state !== 'running' && state !== 'prewarming') return false;
  const engine = flowSettings?.engine;
  const mode = flowSettings?.mode;
  if (state === 'prewarming') return engine === 'local';
  const id = download.model_id || download.component || '';
  if (id.startsWith('nemotron-3.5-asr-streaming')) return engine === 'nemotron';
  if (id.startsWith('parakeet-') || id.startsWith('gigaam-')) return engine === 'native';
  if (id.startsWith('whisper-')) return engine === 'local';
  if (id.startsWith('pyannote')) return ['room', 'online'].includes(mode);
  return false;
}

// Whether the Model selector must stay locked for the current flow. A running
// download holds the download lock and rejects a competing selection, so it
// locks the picker; a prewarm does not — the backend re-warms the newly chosen
// size when the current load lands (models.py ``next_size``) and a
// local-to-local switch never releases the pooled engine, so the user may
// switch models while one is still loading into memory.
export function modelSelectionLocked(download, flowSettings) {
  return Boolean(download)
    && download.state === 'running'
    && modelDownloadRelevant(download, flowSettings);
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
  const nativeReady = (live.models || []).some(
    (model) => model.streaming === false
      && model.id === flowSettings?.native_model
      && model.downloaded,
  );
  const analysisProvider = flowSettings?.analysis_provider;

  return {
    recognition: flowSettings?.engine === 'groq'
      ? Boolean(credentials.groq)
      : flowSettings?.engine === 'native'
        ? nativeReady
        : Boolean(activeWhisper?.downloaded),
    live: !flowSettings?.live_transcription
      || flowSettings?.live_transcription_method !== 'streaming'
      || Boolean(live.runtime?.ready && liveModelReady),
    speakers: models.some(
      (model) => model.kind === 'pyannote' && model.downloaded,
    ),
    ai: analysisProvider === 'openrouter'
      ? Boolean(credentials.openrouter)
      : analysisProvider === 'groq'
        ? Boolean(credentials.groq)
        : analysisProvider === 'cerebras'
          ? Boolean(credentials.cerebras)
          : analysisProvider === 'custom'
            ? Boolean(
              flowSettings?.custom_api_base_url
              && flowSettings?.custom_api_model,
            )
            : false,
  };
}

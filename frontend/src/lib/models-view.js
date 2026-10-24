// Pure model-view helpers: naming, quant families, and hardware capability.
//
// Everything here is free of store/Svelte imports on purpose, so the Settings
// models tab, the history model chips, and the sidebar option builders all
// decode model ids and names the same way — the previous build carried four
// independent copies of the ``· Q4`` label logic, which is how a rename drifts.

const NEMOTRON_FAMILY_LABEL = 'Nemotron 3.5 0.6B';

// The offline native catalog's display names, keyed by id prefix. The catalog
// snapshot is not always available where a name is needed (history rows), so
// the prefixes live here next to the label builder they feed.
// The third column is the compact name a Settings table row shows (the full
// name stays in the row's tooltip).
const NATIVE_NAME_PREFIXES = [
  ['gigaam-v3-e2e-rnnt', 'GigaAM v3 e2e-RNNT', 'GigaAM v3'],
  ['parakeet-tdt_ctc-110m', 'Parakeet 110M', 'Parakeet 110M'],
  ['parakeet-tdt-0.6b-v3', 'Parakeet TDT 0.6B v3', 'Parakeet v3'],
  ['parakeet-tdt-0.6b-v2', 'Parakeet TDT 0.6B v2', 'Parakeet v2'],
];

/** ``Q4_K_M`` → ``Q4`` (the short quant used in every label and chip). */
export function quantShort(quant) {
  return String(quant || '').replace('_K_M', '').replace('_0', '');
}

/** ``nemotron-3.5-asr-streaming-0.6b-Q8_0`` → ``Q8``. */
export function quantFromModelId(modelId) {
  const tail = String(modelId || '').split('-').pop() || '';
  return quantShort(tail);
}

/** Catalog display name for an offline native model id, or the id itself. */
export function nativeNameFromId(modelId) {
  const id = String(modelId || '');
  const match = NATIVE_NAME_PREFIXES.find(([prefix]) => id.startsWith(prefix));
  return match ? match[1] : id;
}

/** Compact row name for an offline native model id, or null when unknown. */
export function nativeShortName(modelId) {
  const id = String(modelId || '');
  const match = NATIVE_NAME_PREFIXES.find(([prefix]) => id.startsWith(prefix));
  return match ? match[2] : null;
}

/** The Nemotron family name — one family, three quants. */
export function nemotronFamilyLabel() {
  return NEMOTRON_FAMILY_LABEL;
}

/** ``{display_name, quant}`` → ``Parakeet TDT 0.6B v3 · Q5``. */
export function nativeModelLabel(model) {
  const id = String(model?.id || '');
  const name = model?.display_name || nativeNameFromId(id);
  const short = quantShort(model?.quant) || quantFromModelId(id);
  if (!name) return id;
  return short ? `${name} · ${short}` : name;
}

/** ``{quant}`` → ``Nemotron 3.5 0.6B · Q5``. */
export function nemotronModelLabel(model) {
  const short = quantShort(model?.quant) || quantFromModelId(model?.id);
  return short ? `${NEMOTRON_FAMILY_LABEL} · ${short}` : NEMOTRON_FAMILY_LABEL;
}

/**
 * Row badge for a model's language list: a lone language becomes its own code
 * (``EN``, ``RU``), a broader list reads as ``multilingual``, and an unknown or
 * detection-only list (``auto``) stays unbadged.
 */
export function languageSummary(languages) {
  if (!Array.isArray(languages) || languages.length === 0) return '';
  if (languages.length === 1) {
    return languages[0] === 'auto' ? '' : String(languages[0]).toUpperCase();
  }
  return 'multilingual';
}

/** The family key a catalog entry belongs to (streaming: family, else name). */
export function familyKey(model, streaming) {
  return streaming
    ? String(model?.family || model?.id || '')
    : String(model?.display_name || model?.id || '');
}

/**
 * Group catalog entries into quant families — one row per model instead of one
 * row per quantization. ``models`` is expected to be an already-split list
 * (streaming quants or offline GGUFs); the ``streaming`` flag only decides the
 * family key, the engine, and the group, never membership.
 *
 * Returns ``[{ key, label, engine, group, quants: [...] }]`` in catalog order.
 */
export function modelFamilies(models, { streaming = false, download = null } = {}) {
  const families = [];
  const byKey = new Map();
  for (const model of models || []) {
    const key = familyKey(model, streaming);
    let family = byKey.get(key);
    if (!family) {
      family = {
        key,
        label: streaming ? NEMOTRON_FAMILY_LABEL : (model.display_name || nativeNameFromId(model.id)),
        engine: streaming ? 'nemotron' : 'native',
        group: streaming ? 'nemotron' : 'native',
        quants: [],
      };
      byKey.set(key, family);
      families.push(family);
    }
    family.quants.push(quantEntry(model, download));
  }
  return families;
}

function quantEntry(model, download) {
  const active = download
    && download.component === model.id
    && download.state === 'running';
  return {
    id: model.id,
    quant: model.quant || '',
    short: quantShort(model.quant) || quantFromModelId(model.id),
    downloaded: Boolean(model.downloaded),
    downloading: Boolean(active),
    percent: active && download.total_bytes
      ? Math.round((download.done_bytes / download.total_bytes) * 100)
      : null,
    downloadBytes: model.download_bytes || 0,
    languages: model.languages || null,
    speed: model.speed ?? null,
    accuracy: model.accuracy ?? null,
  };
}

/** The family owning ``modelId``, or null when no family lists it. */
export function familyForModel(families, modelId) {
  if (!modelId) return null;
  return (families || []).find(
    (family) => family.quants.some((quant) => quant.id === modelId),
  ) || null;
}

/** The default quant of a family: the downloaded one, else the smallest. */
export function familyDefaultQuant(family) {
  const quants = family?.quants || [];
  return (quants.find((quant) => quant.downloaded) || quants[0] || null);
}

// A GGUF quant's working set is bigger than its download: weights stay
// resident while activations, the KV cache, and the decoder overhead ride on
// top. One conservative factor keeps the grading honest on small cards.
const QUANT_WORKING_SET_FACTOR = 1.25;

/**
 * Which quant of a family best fits the detected GPU: the largest working set
 * (≈ download size × the residency factor) that still fits the VRAM. Quality
 * rises with quantization, so "the biggest one that fits" is the honest
 * recommendation — an undownloaded quant can win, because the point is to
 * point the user at the best next download. Returns null when grading is
 * impossible: unknown VRAM, a CPU device, or an empty family.
 */
export function recommendQuant(quants, vramBytes, { device = null } = {}) {
  const list = Array.isArray(quants) ? quants : [];
  const budget = Number(vramBytes);
  if (!budget || budget <= 0) return null;
  if (device === 'cpu') return null;
  let best = null;
  let bestSet = 0;
  for (const quant of list) {
    const workingSet = (quant.downloadBytes || 0) * QUANT_WORKING_SET_FACTOR;
    if (workingSet <= 0 || workingSet > budget) continue;
    if (workingSet > bestSet) {
      best = quant;
      bestSet = workingSet;
    }
  }
  return best;
}

/**
 * What the selected compute device makes available.
 *
 * ``device`` is the runtime's resolved device (the backend already folds the
 * Auto/NVIDIA/CPU preference into it). Room and Online room need a CUDA
 * runtime, so a CPU variant makes them unavailable — the same rule the sidebar
 * uses (``roomBlockedByDevice``). ``runtimeReady`` says whether local inference
 * is installed at all; a missing runtime is a separate line in the UI, never a
 * silent "not available" on the modes.
 */
export function computeView(runtime, settings) {
  const info = runtime || {};
  const device = info.device || (info.nvidia_gpu ? 'cuda' : 'cpu');
  const cpuRuntime = info.active_device === 'cpu'
    || (info.active_device == null && device === 'cpu');
  return {
    device,
    devicePreference: settings?.local_device || 'auto',
    adapterName: info.gpu_name || '',
    vramBytes: info.gpu_vram_bytes ?? null,
    runtimeReady: Boolean(info.installed),
    installedDevice: info.active_device || null,
    modes: { call: true, room: !cpuRuntime, online: !cpuRuntime },
  };
}

/** Whether a group passes the tab's filter chips. */
export function filterMatches(filter, group) {
  return !filter || filter === 'all' || filter === group;
}

/** Apply the filter chips to a list of quant families. */
export function filterFamilies(families, filter) {
  return (families || []).filter((family) => filterMatches(filter, family.group));
}

function liveModelEntry(state, modelId) {
  return (state?.live_streaming?.models || []).find((model) => model.id === modelId);
}

/**
 * The reasons the tab's "needs attention" card lists, in the order they block a
 * first run. Each entry carries an i18n key and its params plus the group (or
 * section) the user should be sent to. An empty list means everything needed is
 * already in place, so the card is not rendered at all.
 */
export function missingRequirements({ settings: flow = {}, state = null, credentials = {} } = {}) {
  const reasons = [];
  const models = state?.models || [];
  const streaming = state?.live_streaming || {};
  const liveModels = streaming.models || [];
  const whisper = models.find(
    (model) => model.kind === 'whisper' && model.size_id === state?.active_whisper,
  ) || null;
  const installedWhisper = models.find(
    (model) => model.kind === 'whisper' && model.downloaded,
  ) || null;
  const nativeEntry = liveModelEntry(state, flow.native_model);
  const streamingEntry = liveModelEntry(state, flow.live_streaming_model);
  const anyNativeDownloaded = liveModels.some(
    (model) => model.streaming === false && model.downloaded,
  );
  const anyStreamingDownloaded = liveModels.some(
    (model) => model.streaming !== false && model.downloaded,
  );
  const engine = flow.engine || 'local';

  if (engine === 'groq') {
    if (!credentials.groq) {
      reasons.push({ groupKey: 'keys', reasonKey: 'settings.modelsReasonGroqKey', params: {} });
    }
  } else if (engine === 'nemotron') {
    if (!streaming.runtime?.ready) {
      reasons.push({ groupKey: 'nemotron', reasonKey: 'settings.modelsReasonRuntimeMissing', params: {} });
    }
    if (!streamingEntry?.downloaded) {
      reasons.push({ groupKey: 'nemotron', reasonKey: 'settings.modelsReasonStreamingMissing', params: {} });
    }
  } else if (engine === 'native') {
    if (!nativeEntry?.downloaded) {
      reasons.push({
        groupKey: 'native',
        reasonKey: 'settings.modelsReasonRecognitionMissing',
        params: { name: nativeEntry ? nativeModelLabel(nativeEntry) : nativeNameFromId(flow.native_model) },
      });
    }
  } else if (!whisper?.downloaded) {
    reasons.push({
      groupKey: 'whisperx',
      reasonKey: 'settings.modelsReasonRecognitionMissing',
      params: { name: whisper?.name || flow.whisper_model || '' },
    });
  }

  if (flow.live_transcription && flow.live_transcription_method === 'streaming') {
    if (!streaming.runtime?.ready) {
      reasons.push({ groupKey: 'nemotron', reasonKey: 'settings.modelsReasonRuntimeMissing', params: {} });
    } else if (!streamingEntry?.downloaded) {
      reasons.push({ groupKey: 'nemotron', reasonKey: 'settings.modelsReasonStreamingMissing', params: {} });
    }
  }

  if (!installedWhisper && !anyNativeDownloaded && !anyStreamingDownloaded && reasons.length === 0) {
    reasons.push({ groupKey: 'whisperx', reasonKey: 'settings.modelsReasonNothingInstalled', params: {} });
  }

  const speakersReady = models.some((model) => model.kind === 'pyannote' && model.downloaded);
  if (!speakersReady) {
    reasons.push({ groupKey: 'speakers', reasonKey: 'settings.modelsReasonSpeakersMissing', params: {} });
  }

  if (!analysisReady(flow, credentials)) {
    reasons.push({ groupKey: 'ai', reasonKey: 'settings.modelsReasonAiProvider', params: {} });
  }

  return dedupeReasons(reasons);
}

/** Whether the analysis provider the summaries would use is usable. */
function analysisReady(flow, credentials) {
  switch (flow.analysis_provider) {
    case 'openrouter':
      return Boolean(credentials.openrouter);
    case 'groq':
      return Boolean(credentials.groq);
    case 'cerebras':
      return Boolean(credentials.cerebras);
    case 'custom':
      return Boolean(flow.custom_api_base_url && flow.custom_api_model);
    default:
      return false;
  }
}

/** Drop an identical reason a second time (e.g. a missing runtime twice). */
function dedupeReasons(reasons) {
  const seen = new Set();
  return reasons.filter((reason) => {
    const key = `${reason.groupKey}:${reason.reasonKey}`;
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

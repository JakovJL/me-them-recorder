// Record readiness: can the next Start record and transcribe, and if not,
// what one action makes it possible. Pure and node-testable; the backend's
// `get_record_readiness()` preflight is the input, the record disc and the
// readiness row under it are the output. Nothing here talks to the bridge.

// Languages the Nemotron streaming model decodes (live_model_manager
// `_LANGUAGES`); the live catalog in the models snapshot overrides it.
export const NEMOTRON_LANGUAGES = Object.freeze(['en', 'es', 'de', 'fr', 'pt', 'ru', 'ja', 'zh']);
export const NEMOTRON_DEFAULT_QUANT = 'nemotron-3.5-asr-streaming-0.6b-Q4_K_M';
export const FIRST_WHISPER_MODEL = 'small';

function nemotronLanguages(liveModels) {
  const entry = (liveModels || []).find((model) => model && model.id === NEMOTRON_DEFAULT_QUANT)
    || (liveModels || []).find((model) => model && String(model.id || '').startsWith('nemotron'));
  const listed = Array.isArray(entry?.languages) ? entry.languages.filter((code) => code && code !== 'auto') : [];
  return listed.length ? listed : NEMOTRON_LANGUAGES;
}

/**
 * The first transcription path to offer a new user.
 *
 * An explicit transcription language is the strongest signal; with `auto`
 * the interface language stands in (a fresh install seeds it from Windows).
 * Interview runs only on the streaming engine and Room's final pass is the
 * Whisper + pyannote pipeline, so those modes decide by themselves.
 */
export function recommendPath({ language = 'auto', uiLanguage = 'en', mode = 'call', liveModels = [] } = {}) {
  if (mode === 'interview') return { engine: 'nemotron', model: NEMOTRON_DEFAULT_QUANT, mode };
  if (mode === 'room') return { engine: 'local', model: FIRST_WHISPER_MODEL, mode };
  const spoken = language && language !== 'auto' ? language : uiLanguage;
  const code = String(spoken || 'en').toLowerCase().split(/[-_]/)[0];
  return nemotronLanguages(liveModels).includes(code)
    ? { engine: 'nemotron', model: NEMOTRON_DEFAULT_QUANT, mode }
    : { engine: 'local', model: FIRST_WHISPER_MODEL, mode };
}

/**
 * Overall share of a local-setup job, 0..100, or null while it cannot be
 * told. The job reports bytes of the component in flight only, so the
 * components already behind it count in full.
 */
export function setupProgress(components, job) {
  if (!job || job.state !== 'running') return null;
  const list = Array.isArray(components) ? components : [];
  const total = list.reduce((sum, item) => sum + (Number(item.download_bytes) || 0), 0);
  if (!total) return null;
  const index = list.findIndex((item) => item.id === job.component);
  if (index < 0) return job.stage === 'starting' ? 0 : null;
  const before = list.slice(0, index).reduce((sum, item) => sum + (Number(item.download_bytes) || 0), 0);
  const own = Number(list[index].download_bytes) || 0;
  const share = job.total_bytes > 0 ? Math.min(1, (Number(job.done_bytes) || 0) / job.total_bytes) : 0;
  return Math.max(0, Math.min(100, Math.round(((before + own * share) / total) * 100)));
}

function modelProgress(download) {
  if (!download || download.state !== 'running') return undefined;
  return download.total_bytes > 0
    ? Math.min(100, Math.round((download.done_bytes / download.total_bytes) * 100))
    : null;
}

/**
 * What the record disc shows before Start.
 *
 * - `unknown`: no preflight yet (older hosts) — the disc behaves as before.
 * - `ready`: Start records.
 * - `downloading`: a setup or model download for the target is running.
 * - `needs_download`: one consented download makes Start work.
 * - `needs_key`: Groq is selected and no key is saved.
 * - `blocked`: this machine cannot record in the selected mode.
 */
export function recordReadiness({ preflight = null, setupJob = null, modelDownload = null, liveDownload = null } = {}) {
  if (!preflight || typeof preflight !== 'object') return { state: 'unknown' };
  const target = preflight.target || null;
  const components = target?.components || [];
  if (setupJob?.state === 'running') {
    return { state: 'downloading', pct: setupProgress(components, setupJob), source: 'setup', target };
  }
  if (preflight.ready) return { state: 'ready' };
  const live = modelProgress(liveDownload);
  if (live !== undefined) return { state: 'downloading', pct: live, source: 'live', target };
  const model = modelProgress(modelDownload);
  if (model !== undefined) return { state: 'downloading', pct: model, source: 'model', target };
  if (preflight.reason === 'key') return { state: 'needs_key', provider: 'groq', fallback: target };
  if (preflight.reason === 'blocked') {
    return { state: 'blocked', reason: preflight.blocked || 'room_gpu', error: preflight.error || null };
  }
  // Nothing the row could install (a token is missing, say): Start keeps
  // explaining it the way it always did.
  if (!target || !['setup', 'model'].includes(target.install)) return { state: 'unknown' };
  const failed = setupJob?.state === 'error' ? setupJob.error || null : null;
  return {
    state: 'needs_download',
    kind: target.engine === 'nemotron' ? 'nemotron' : 'whisper',
    bytes: Number(target.download_bytes) || 0,
    diskBytes: Number(target.disk_bytes) || 0,
    components,
    target,
    error: failed,
  };
}

// --- Provider keys at the point of need --------------------------------

export const PROVIDER_NAMES = Object.freeze({
  openrouter: 'OpenRouter', groq: 'Groq', cerebras: 'Cerebras', custom: 'Custom',
});

/** Whether an analysis provider can be asked right now (key or server set). */
export function providerHasKey(provider, keys = {}, settings = {}) {
  if (provider === 'custom') return Boolean(settings.custom_api_base_url && settings.custom_api_model);
  if (provider === 'openrouter' || provider === 'groq' || provider === 'cerebras') return Boolean(keys[provider]);
  return true;
}

/** `save_credentials` positional arguments that set one provider's key. */
export function credentialArgs(provider, key) {
  const value = String(key || '').trim();
  if (provider === 'groq') return [value, ''];
  if (provider === 'hf') return ['', value];
  if (provider === 'openrouter') return ['', '', value];
  if (provider === 'cerebras') return ['', '', '', value];
  return null;
}

// Which Settings section fixes an error: keys live under "API keys", the
// provider choice and custom servers under "AI models".
const KEY_ERRORS = new Set([
  'error.noOpenrouterKey', 'error.noGroqAnalysisKey', 'error.noCerebrasKey', 'error.groqKeyMissing',
]);
export function settingsSectionForError(key) {
  return KEY_ERRORS.has(key) ? 'keys' : 'ai';
}

/** A provider refusal that a key or a server setting fixes. */
export function isProviderSetupError(key) {
  return KEY_ERRORS.has(key) || key === 'error.customApiNotConfigured';
}

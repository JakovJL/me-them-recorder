// Pure helpers for the transcription status UI (right sidebar stage card and
// the titlebar status line). Kept free of Svelte/store imports so they are
// unit-testable in isolation, mirroring calendar.js.
//
// The backend (transcribe/pipeline.py) reserves 1000 progress units per phase,
// so a payload like (1001, 2002) means "phase 1 of 2, one unit in". Call mode
// transcribes the mic first, then system audio; room/online add a separate
// "diarizing" stage on top that reports no granular progress of its own.

/** Decode a (done, total) progress pair into phase + overall percent. */
export function decodeTranscriptionProgress(done, total) {
  const d = Math.max(0, Number(done) || 0);
  const t = Math.max(0, Number(total) || 0);
  // ceil-based: done=1000 with total=2000 is still the end of phase 0, not
  // the first unit of phase 1 (floor would flip the label one unit early).
  const phase = d > 0 ? Math.ceil(d / 1000) - 1 : 0;
  const phaseTotal = Math.max(1, Math.floor(t / 1000));
  // One bar for the whole pipeline. Phases share the 0-100 range
  // proportionally to their unit counts, so the bar reaches 100% exactly
  // once — at the end of the last phase — instead of spiking to 100% at
  // every phase boundary. (Sample-count units once made each track's end
  // read as ~100%; engines now report small span/chunk/segment counts.)
  const percent = t > 0 ? Math.min(100, Math.round((d / t) * 100)) : 0;
  return { phase, phaseTotal, percent, known: t > 0 };
}

/**
 * i18n key (without the ``rightbar.`` prefix) describing what is happening:
 * - loading_model stage → cold model is loading (tens of seconds on CPU),
 *   shown as indeterminate progress;
 * - diarizing stage → speaker separation, shown as indeterminate progress;
 * - two+ phases → the pipeline's own "mic then system audio" order;
 * - otherwise the plain transcribing label.
 */
export function transcriptionLabelKey(stage, phase, phaseTotal) {
  if (stage === 'loading_model') return 'loadingModel';
  if (stage === 'diarizing') return 'diarizing';
  if (phaseTotal > 1) return phase === 0 ? 'transcribingMic' : 'transcribingSystem';
  return 'transcribing';
}

/**
 * Which post-Stop radio (if any) SettingsDialog highlights for the stored
 * value. Explicit choices highlight themselves. The ``auto`` sentinel is
 * resolved the way the backend resolves it for the Stop flow — streaming
 * keeps the quick transcript, chunked asks — EXCEPT on the nemotron and
 * native engines, whose ``auto`` runs an offline final (a better draft, not a
 * visible radio): highlight nothing there instead of mislabeling it "keep
 * quick". Returns '' when no radio matches.
 */
export function effectivePostStopChoice(postStop, liveMethod, engine) {
  if (postStop !== 'auto') return postStop || '';
  if (engine === 'nemotron' || engine === 'native') return '';
  return liveMethod === 'streaming' ? 'keep_quick' : 'ask';
}

const NEMOTRON_FAMILY = 'Nemotron 3.5 0.6B';

/** ``nemotron-3.5-asr-streaming-0.6b-Q4_K_M`` → ``Q4`` (mirrors the sidebar
 * picker's label format so both name the same run the same way). */
function nemotronQuant(modelId) {
  const quant = String(modelId || '').split('-').pop() || '';
  return quant.replace('_K_M', '').replace('_0', '');
}

/** Map an offline native model id back to its catalog display name. The
 * catalog snapshot is not available here (this module stays store-free), so
 * the family prefixes are hardcoded exactly like the id prefixes above. */
function nativeModelLabel(modelId) {
  const id = String(modelId || '');
  if (id.startsWith('gigaam-v3-e2e-rnnt')) return 'GigaAM v3 e2e-RNNT';
  if (id.startsWith('parakeet-tdt_ctc-110m')) return 'Parakeet 110M';
  if (id.startsWith('parakeet-tdt-0.6b-v3')) return 'Parakeet TDT 0.6B v3';
  if (id.startsWith('parakeet-tdt-0.6b-v2')) return 'Parakeet TDT 0.6B v2';
  return id;
}

/**
 * Name the engine + model that produced a transcript, for the history card.
 *
 * ``engine`` is written by the current build. Meetings saved before it exists
 * still have ``method`` and ``model_id``, and those are enough to name the
 * engine honestly: only the Nemotron offline replay reports ``method ==
 * "offline"``, and Groq is the only engine whose ids carry a ``whisper-``
 * prefix (the local ids are bare sizes like ``large-v3-turbo``).
 *
 * Returns '' when nothing can be named, so the caller renders no chip rather
 * than a placeholder.
 */
export function transcriptionModelLabel(transcription) {
  const modelId = String(transcription?.model_id || '');
  const engine = String(transcription?.engine || '')
    || legacyEngine(transcription)
    || (modelId ? 'local' : '');
  if (!engine) return '';
  if (engine === 'nemotron') {
    const quant = nemotronQuant(modelId);
    return quant ? `${NEMOTRON_FAMILY} · ${quant}` : NEMOTRON_FAMILY;
  }
  if (engine === 'native') {
    const quant = nemotronQuant(modelId);
    const name = nativeModelLabel(modelId);
    return quant ? `${name} · ${quant}` : name;
  }
  if (engine === 'groq') return modelId ? `Groq · ${modelId}` : 'Groq';
  if (engine === 'local') return modelId ? `WhisperX · ${modelId}` : 'WhisperX';
  return modelId;
}

/** Derive the engine for a meeting saved before the ``engine`` field existed. */
function legacyEngine(transcription) {
  const modelId = String(transcription?.model_id || '');
  if (modelId.startsWith('parakeet-') || modelId.startsWith('gigaam-')) return 'native';
  if (String(transcription?.method || '') === 'offline') return 'nemotron';
  if (modelId.startsWith('nemotron-')) return 'nemotron';
  if (modelId.startsWith('whisper-')) return 'groq';
  return '';
}

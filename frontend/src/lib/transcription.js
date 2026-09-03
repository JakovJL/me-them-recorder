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
 * keeps the quick transcript, chunked asks — EXCEPT on the nemotron engine,
 * whose ``auto`` runs the offline final (a better draft, not a visible
 * radio): highlight nothing there instead of mislabeling it "keep quick".
 * Returns '' when no radio matches.
 */
export function effectivePostStopChoice(postStop, liveMethod, engine) {
  if (postStop !== 'auto') return postStop || '';
  if (engine === 'nemotron') return '';
  return liveMethod === 'streaming' ? 'keep_quick' : 'ask';
}

<script>
  import { onDestroy } from 'svelte';
  import { AlertTriangle, Clock, Download, Loader2, X } from 'lucide-svelte';
  import { t, nt, msg } from '../lib/i18n.svelte.js';
  import { call, showToast } from '../lib/bridge.js';
  import {
    modelDownload, modelsState, settings, transcriptionState, transcriptionProgress,
    transcriptionStage, recState, view, meetingTab, workspaceSplit,
    recordReadiness, localSetup, deferredPasses, transcriptionStalled,
  } from '../lib/store.js';
  import { recordReadiness as deriveReadiness } from '../lib/readiness.js';
  import { modelDownloadRelevant } from '../lib/local-models.js';
  import { decodeTranscriptionProgress, transcriptionLabelKey } from '../lib/transcription.js';
  import { postTranscriptionRunning, transcriptionSceneOwnsProgress } from '../lib/transcription-presentation.js';
  import { backgroundJobs } from '../lib/background-jobs.js';
  import BackgroundJobs from './BackgroundJobs.svelte';

  // One titlebar home for everything that runs in the background: model and
  // live-runtime downloads, a model prewarm, a final transcription pass the
  // current screen does not show, final passes deferred until after a
  // recording (REC-006), and summary/question jobs. A failed
  // download keeps an actionable entry here until it is retried or
  // dismissed — a toast is gone in four seconds.

  $: modelDl = $modelDownload;
  $: modelDlName = ($modelsState.models || []).find((m) => m.id === (modelDl ? modelDl.model_id : ''))?.name || '';
  // Live-catalog downloads (Nemotron quants, native GGUFs, the Live Runtime)
  // ride their own channel and never touch ``$modelDownload``. The snapshot
  // names its target in ``component`` (a quant id or 'runtime') in every
  // state, so the error state is renderable too.
  $: liveStreaming = $modelsState.live_streaming || { models: [], download: null };
  $: liveDl = liveStreaming.download || null;
  $: liveDlName = liveDl
    ? (liveDl.component === 'runtime'
        ? $t('rightbar.liveRuntimeName')
        : (liveStreaming.models.find((m) => m.id === liveDl.component)?.display_name || liveDl.component))
    : '';

  function pctOf(download) {
    // null = ratio unknown (no total yet): the bar runs the shared
    // indeterminate shimmer instead of a stuck 0%.
    return download && download.total_bytes
      ? Math.min(100, Math.round((download.done_bytes / download.total_bytes) * 100))
      : null;
  }

  // A final pass the visible screen already narrates (recorder lens, the
  // transcript tab's scene) needs no second entry.
  $: transcribingAway = postTranscriptionRunning($transcriptionState, $recState)
    && !transcriptionSceneOwnsProgress($view, $workspaceSplit ? 'transcript' : $meetingTab, $transcriptionState, $recState);
  // Likewise the download that makes recording possible: on the recorder the
  // record disc narrates it (progress on its ring, Cancel in the row under
  // it), so its running entry is left out here; other screens keep it.
  $: discOwnsDownload = $view === 'recorder' && deriveReadiness({
    preflight: $recordReadiness,
    setupJob: $localSetup?.job,
    modelDownload: modelDl,
    liveDownload: liveDl,
  }).state === 'downloading';
  $: stalled = $transcriptionStalled.stalled && $transcriptionState === 'running';
  $: decoded = decodeTranscriptionProgress($transcriptionProgress[0], $transcriptionProgress[1]);
  $: transcribingLabel = transcriptionLabelKey($transcriptionStage, decoded.phase, decoded.phaseTotal);
  $: transcribingIndeterminate = $transcriptionStage === 'diarizing'
    || $transcriptionStage === 'loading_model'
    || !decoded.known;

  $: items = [
    ...(modelDl && modelDl.state === 'running' && !discOwnsDownload ? [{
      id: 'model', icon: 'download',
      label: modelDlName ? $t('rightbar.modelDownloading', { name: modelDlName }) : $t('rightbar.downloadingGeneric'),
      pct: pctOf(modelDl), cancel: () => call('cancel_model_download'),
    }] : []),
    ...(modelDl && modelDl.state === 'error' ? [{
      id: 'model-error', error: true,
      label: $t('rightbar.modelDownloadError', { name: modelDlName }),
      detail: $msg(modelDl.error, 'error.modelDownloadFailed'),
      retry: () => retryModelDownload(modelDl.model_id),
    }] : []),
    ...(modelDl && modelDl.state === 'prewarming' && modelDownloadRelevant(modelDl, $settings) ? [{
      id: 'prewarm', icon: 'spin',
      label: $t('rightbar.modelPrewarming', { name: modelDlName }),
    }] : []),
    ...(liveDl && liveDl.state === 'running' && !discOwnsDownload ? [{
      id: 'live', icon: 'download',
      label: liveDlName ? $t('rightbar.modelDownloading', { name: liveDlName }) : $t('rightbar.downloadingGeneric'),
      pct: pctOf(liveDl), cancel: () => call('cancel_live_download'),
    }] : []),
    ...(liveDl && liveDl.state === 'error' ? [{
      id: 'live-error', error: true,
      label: liveDlName ? $t('rightbar.modelDownloadError', { name: liveDlName }) : $t('rightbar.downloadErrorGeneric'),
      detail: $msg(liveDl.error, 'error.liveDownloadFailed'),
      retry: retryLiveDownload,
      // A cancel also clears a live error on the backend, so the ✕ doubles
      // as its dismiss.
      cancel: () => call('cancel_live_download'),
    }] : []),
    // A pass that has sent nothing for minutes is reported on every screen,
    // with Cancel (the meeting keeps the text it had before the pass).
    ...(stalled ? [{
      id: 'transcription-stalled', error: true,
      label: $t('activity.transcriptionStalled', { minutes: Math.max(1, Math.floor($transcriptionStalled.seconds / 60)) }),
      detail: $t('activity.transcriptionStalledHint'),
      cancel: cancelTranscription,
    }] : []),
    ...(transcribingAway && !stalled ? [{
      id: 'transcription', icon: 'spin',
      label: $t('rightbar.' + transcribingLabel),
      pct: transcribingIndeterminate ? null : decoded.percent,
      cancel: cancelTranscription,
    }] : []),
    // Interrupted final passes: the running one with its progress, then
    // the queue. Cancel leaves the meeting with its quick text. A pass queued
    // by opening another meeting (REC-007), or by a Stop that left the end of
    // the text behind, waits for no recording.
    ...$deferredPasses.map((pass) => ({
      id: `deferred-${pass.id}`,
      icon: pass.state === 'queued' ? 'queued' : 'spin',
      label: $t(pass.state !== 'queued' ? 'activity.deferredRunning'
        : pass.cause === 'open' ? 'activity.deferredQueuedOpen'
          : pass.cause === 'tail' ? 'activity.deferredQueuedTail' : 'activity.deferredQueued', {
        name: pass.title || pass.stem,
      }),
      pct: pass.state === 'running' ? (Number.isFinite(pass.progress) ? pass.progress : null) : undefined,
      cancel: pass.state === 'stopping' ? null : () => cancelDeferred(pass.stem),
    })),
  ];
  $: total = items.length + $backgroundJobs.count;
  $: hasError = items.some((item) => item.error);
  $: single = items.length === 1 && $backgroundJobs.count === 0 ? items[0] : null;
  $: pillLabel = single
    ? single.label
    : total === 1
      ? $t($backgroundJobs.summary ? 'rightbar.analysisInSummary'
        : $backgroundJobs.question ? 'rightbar.answerInQuestions' : 'rightbar.answerReady')
      : $nt('activity.tasks', total, { count: total });
  $: pillPct = single && single.pct !== undefined ? single.pct : undefined;

  let open = false;
  let root;
  $: if (total === 0) open = false;

  function onDocumentPointer(event) {
    if (open && root && !root.contains(event.target)) open = false;
  }
  // Escape is handled on the widget and marked handled, so the shell's
  // window-level Escape (leave full screen) does not fire with it.
  function onKeydown(event) {
    if (open && event.key === 'Escape') {
      event.preventDefault();
      open = false;
      root?.querySelector('.activity-pill')?.focus();
    }
  }
  if (typeof document !== 'undefined') {
    document.addEventListener('pointerdown', onDocumentPointer, true);
  }
  onDestroy(() => {
    if (typeof document !== 'undefined') document.removeEventListener('pointerdown', onDocumentPointer, true);
  });

  async function retryModelDownload(modelId) {
    const result = await call('download_model', modelId);
    if (result && result.ok === false) showToast($msg(result.error), 'error');
  }
  async function retryLiveDownload() {
    if (!liveDl) return;
    const result = liveDl.component === 'runtime'
      ? await call('download_live_runtime')
      : await call('download_live_model', liveDl.component);
    if (result && result.ok === false) showToast($msg(result.error), 'error');
  }
  async function cancelDeferred(stem) {
    const result = await call('cancel_deferred_pass', stem);
    if (result && result.ok === false && result.error) showToast($msg(result.error), 'error');
  }
  async function cancelTranscription() {
    const result = await call('cancel_transcription');
    if (result && result.ok === false && result.error) showToast($msg(result.error), 'error');
  }
</script>

{#if total > 0}
  <div class="activity" bind:this={root} on:mousedown|stopPropagation on:keydown={onKeydown} role="presentation">
    <button
      class="activity-pill"
      class:error={hasError}
      type="button"
      aria-expanded={open}
      aria-haspopup="true"
      title={pillLabel}
      on:click={() => (open = !open)}
    >
      {#if hasError}
        <AlertTriangle size={11} />
      {:else}
        <span class="ring" class:spinning={pillPct === undefined || pillPct === null}
          style={pillPct !== undefined && pillPct !== null ? `--p: ${pillPct}%` : ''} aria-hidden="true"></span>
      {/if}
      <span class="pill-text">{pillLabel}</span>
      {#if pillPct !== undefined && pillPct !== null}<span class="pill-pct">{pillPct}%</span>{/if}
    </button>
    {#if open}
      <div class="activity-pop mount-fade" role="region" aria-label={$t('activity.title')}>
        {#each items as item (item.id)}
          <div class="activity-item" class:error={item.error} data-activity={item.id}>
            <div class="item-head">
              <span class="item-icon" aria-hidden="true">
                {#if item.error}<AlertTriangle size={13} />
                {:else if item.icon === 'download'}<Download size={13} />
                {:else if item.icon === 'queued'}<Clock size={13} />
                {:else}<Loader2 class="spin" size={13} />{/if}
              </span>
              <span class="item-label" title={item.label}>{item.label}</span>
              {#if item.pct !== undefined && item.pct !== null}<span class="item-pct">{item.pct}%</span>{/if}
              {#if item.retry}
                <button class="btn btn-danger btn-sm" type="button" on:click={item.retry}>{$t('recorder.retry')}</button>
              {/if}
              {#if item.cancel}
                <button
                  class="item-cancel"
                  type="button"
                  on:click={item.cancel}
                  aria-label={$t('settings.localModelsCancel')}
                  title={$t('settings.localModelsCancel')}
                ><X size={13} /></button>
              {/if}
            </div>
            {#if item.detail}<small class="hint danger">{item.detail}</small>{/if}
            {#if item.pct !== undefined}
              <div class="progress progress-sm" class:indeterminate={item.pct === null} class:progress-unknown={item.pct === null} role="progressbar"
                aria-label={item.label} aria-valuemin="0" aria-valuemax="100" aria-valuenow={item.pct ?? undefined}
              ><span class="progress-fill" style="width: {item.pct ?? 0}%"></span></div>
            {/if}
          </div>
        {/each}
        <BackgroundJobs onNavigate={() => (open = false)} />
      </div>
    {/if}
  </div>
{/if}

<style>
  .activity { position: relative; flex: 0 1 auto; min-width: 0; margin-right: 8px; }
  .activity-pill {
    display: inline-flex; align-items: center; gap: 6px; max-width: 260px; height: 22px; padding: 0 9px;
    border: 1px solid var(--accent-border-soft); border-radius: var(--radius-full);
    background: rgba(var(--accent-rgb), 0.08); color: var(--text);
    font-size: var(--font-size-caption);
  }
  .activity-pill:hover, .activity-pill[aria-expanded="true"] { border-color: var(--accent); }
  .activity-pill.error {
    border-color: color-mix(in srgb, var(--danger-text) 45%, var(--border));
    background: color-mix(in srgb, var(--danger-text) 10%, transparent);
    color: var(--danger-text);
  }
  .pill-text { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .pill-pct { flex: 0 0 auto; font-family: var(--font-mono); color: var(--accent-ink); font-variant-numeric: tabular-nums; }
  /* A small lamp ring: the filled arc is the known ratio; without one it
     turns, like the shared indeterminate shimmer. */
  .ring {
    flex: 0 0 11px; width: 11px; height: 11px; border-radius: 50%;
    background: conic-gradient(var(--accent) 0 var(--p, 30%), var(--border) var(--p, 30%) 100%);
    -webkit-mask: radial-gradient(circle, transparent 3px, #000 3.5px);
    mask: radial-gradient(circle, transparent 3px, #000 3.5px);
  }
  .ring.spinning { animation: ring-spin 1s linear infinite; }
  @keyframes ring-spin { to { transform: rotate(360deg); } }
  @media (prefers-reduced-motion: reduce) { .ring.spinning { animation: none; } }
  :global(.motion-off) .ring.spinning { animation: none; }

  .activity-pop {
    position: absolute; top: calc(100% + 6px); right: 0; z-index: 70;
    width: 320px; max-height: min(420px, 70vh); overflow-y: auto;
    padding: 6px; display: flex; flex-direction: column; gap: 6px;
    border: 1px solid var(--border); border-radius: var(--radius-md);
    background: var(--bg-elev); box-shadow: 0 12px 30px rgba(0, 0, 0, 0.45);
    cursor: default;
  }
  .activity-item { padding: 8px 9px; display: flex; flex-direction: column; gap: 6px; border-radius: var(--radius-sm); background: var(--surface-subtle); }
  .activity-item.error { background: color-mix(in srgb, var(--danger-border) 10%, transparent); }
  .item-head { display: flex; align-items: center; gap: 8px; min-width: 0; font-size: var(--font-size-caption); }
  .item-icon { flex: 0 0 auto; display: inline-flex; color: var(--accent-ink); }
  .activity-item.error .item-icon, .activity-item.error .item-label { color: var(--danger-text); }
  .item-label { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-weight: var(--font-weight-medium); color: var(--text); }
  .item-pct { flex: 0 0 auto; font-family: var(--font-mono); color: var(--accent-ink); font-variant-numeric: tabular-nums; }
  .item-cancel {
    flex: 0 0 auto; display: inline-flex; align-items: center; justify-content: center; width: 20px; height: 20px; padding: 0;
    border: 1px solid var(--border); border-radius: var(--radius-sm); background: transparent; color: var(--text-dim);
  }
  .item-cancel:hover { color: var(--danger-text); border-color: var(--danger-border); }
</style>

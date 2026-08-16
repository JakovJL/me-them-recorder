<script>
  import {
    AlertTriangle, CheckCircle2, FileAudio, FolderOpen, Loader2, Mic, Save,
  } from 'lucide-svelte';
  import { get } from 'svelte/store';
  import { t, msg } from '../lib/i18n.svelte.js';
  import { formatDuration, formatBytes } from '../lib/format.js';
  import { call, showToast } from '../lib/bridge.js';
  import {
    recState, hasWav, hasTranscript, transcript, transcriptDraft, transcriptMode,
    transcriptSaveState, transcriptionState, transcriptionError, transcriptionProgress,
    transcriptionStage, channelHealth, recordingElapsed, currentMeeting, analysisState,
    analysisProgress, questionState, questionProgress, modelsState, modelDownload, settings,
    meetingTitle, themName, meetingMetaLoaded, meetingMetaMode,
    appBoot,
  } from '../lib/store.js';
  import { transcribe, retrySave, save, openFolder } from '../lib/recorder.js';
  import { decodeTranscriptionProgress, transcriptionLabelKey } from '../lib/transcription.js';
  import { modelDownloadRelevant } from '../lib/local-models.js';
  import { BOOT_STEPS, bootStepStates, bootComplete } from '../lib/boot.js';

  $: recording = $recState === 'recording';
  $: paused = $recState === 'paused';
  $: saving = $recState === 'saving';
  $: saveError = $recState === 'save_error';
  $: transcribing = $transcriptionState === 'running';
  $: transcribeError = $transcriptionState === 'error';
  $: ready = $hasTranscript && !transcribing && !transcribeError;
  $: wavReady = $hasWav && !$hasTranscript && !transcribing && !transcribeError;
  $: analyzing = $analysisState === 'running';
  $: asking = $questionState === 'running';
  // The background-job chip shows the same (done, total) progress the tabs
  // do, so an analysis running under the Transcript tab is not a mystery.
  // A single-request analysis (total <= 1) has no meaningful percent — it
  // would read as a stuck 0% for the whole model call.
  $: bgProgress = analyzing ? $analysisProgress : $questionProgress;
  $: bgPct = bgProgress[1] > 1 ? Math.min(100, Math.round((bgProgress[0] / bgProgress[1]) * 100)) : null;
  $: savingTranscript = $transcriptSaveState === 'saving';
  $: transcriptSaved = $transcriptSaveState === 'saved';
  // The honest boot card: each lamp is a real milestone of bridge.init(),
  // so it shows exactly while the app is starting and never as decoration.
  $: booting = !bootComplete($appBoot);
  $: bootSteps = bootStepStates($appBoot);

  $: modelDl = $modelDownload;
  // A download/prewarm only owns this stage when it is relevant to the selected
  // engine/mode, so switching to Groq/Call drops the "Loading …" stage and frees
  // recording even while a local model keeps warming in the background.
  $: downloadingModel = !!modelDl && modelDl.state === 'running'
    && modelDownloadRelevant(modelDl, $settings);
  $: prewarmingModel = !!modelDl && modelDl.state === 'prewarming'
    && modelDownloadRelevant(modelDl, $settings);
  $: modelDlError = !!modelDl && modelDl.state === 'error';
  $: modelDlPct = modelDl && modelDl.total_bytes
    ? Math.min(100, Math.round((modelDl.done_bytes / modelDl.total_bytes) * 100))
    : 0;
  $: modelDlName = ($modelsState.models || []).find((m) => m.id === (modelDl ? modelDl.model_id : ''))?.name || '';

  // Meeting context (title + them name) is editable while idle, recording, or
  // paused and freezes at Stop: the fields hide during saving and the final
  // transcription pass. With a saved meeting open (``meetingMetaLoaded``) the
  // fields edit that meeting's persisted values instead of pending context.
  $: metaLocked = saving || saveError || transcribing;
  // The "their name" field only makes sense for Call: pending context follows
  // the selected mode, a loaded meeting its own capture mode.
  $: showThemField = $meetingMetaLoaded
    ? $meetingMetaMode === 'call'
    : $settings.mode === 'call';

  let lastThemSent = '';
  let themTimer;
  async function sendThemName(value) {
    try {
      const result = await call('set_them_name', value);
      // Apply a response only while the field still holds the value we sent:
      // a newer keystroke supersedes it, and the stale result could revert
      // the field (or the workspace labels) to an older name.
      const current = get(themName) === value;
      if (result?.ok) {
        // A renamed "them" on a loaded Call meeting rewrites the transcript;
        // apply the returned segments so the workspace labels update live.
        if (current && Array.isArray(result.segments)) transcript.set(result.segments);
        // ``them_name`` is authoritative on the backend: it restores the field
        // when there is no "them" identity to rename (one-sided call), and is
        // a no-op otherwise (the field already holds the confirmed value).
        if (current && typeof result?.them_name === 'string') themName.set(result.them_name);
        return;
      }
      // Loaded-meeting writes are authoritative on the backend; restore the
      // field when the persist failed so it cannot drift from disk.
      if (current && typeof result?.them_name === 'string') themName.set(result.them_name);
      if (result?.error) showToast($msg(result.error), 'error');
    } catch { /* bridge not ready */ }
  }
  $: if ($themName !== lastThemSent) {
    lastThemSent = $themName;
    const value = $themName || '';
    // Editing a loaded meeting rewrites transcript files on every change, so
    // wait for the user to pause typing before persisting.
    if ($meetingMetaLoaded) {
      clearTimeout(themTimer);
      themTimer = setTimeout(() => { sendThemName(value); }, 350);
    } else {
      sendThemName(value);
    }
  }
  let lastTitleSent = '';
  let titleTimer;
  async function sendMeetingTitle(value) {
    try {
      const result = await call('set_meeting_title', value);
      if (result?.ok) return;
      // Only restore while the field still holds the failed value, so a stale
      // response cannot clobber a newer keystroke.
      if (
        get(meetingTitle) === value
        && typeof result?.meeting_title === 'string'
      ) {
        meetingTitle.set(result.meeting_title);
      }
      if (result?.error) showToast($msg(result.error), 'error');
    } catch { /* bridge not ready */ }
  }
  $: if ($meetingTitle !== lastTitleSent) {
    lastTitleSent = $meetingTitle;
    const value = $meetingTitle || '';
    if ($meetingMetaLoaded) {
      clearTimeout(titleTimer);
      titleTimer = setTimeout(() => { sendMeetingTitle(value); }, 350);
    } else {
      sendMeetingTitle(value);
    }
  }

  $: stage = recording ? 'recording'
    : paused ? 'paused'
    : saving ? 'saving'
    : saveError ? 'saveError'
    : downloadingModel ? 'modelDownload'
    : modelDlError ? 'modelDownloadError'
    : prewarmingModel ? 'modelPrewarm'
    : transcribing ? 'transcribing'
    : transcribeError ? 'error'
    : ready ? 'ready'
    : wavReady ? 'wav'
    : booting ? 'boot'
    : 'empty';

  // Never render a raw i18n key: only known capture modes are translated, any
  // stale/unknown value (e.g. legacy "saved") falls back to the channel mode.
  const KNOWN_MODES = ['call', 'room', 'online'];
  $: resultMode = KNOWN_MODES.includes($transcriptMode)
    ? $transcriptMode
    : ($channelHealth?.mode || 'call');
  $: resultMeta = $t('rightbar.resultMeta', {
    count: $transcript.length,
    mode: $t('mode.' + resultMode),
    // While re-transcribing, an opened saved meeting still carries the old
    // duration. Do not present it as the duration of the in-flight operation;
    // the final done event supplies the duration of the new segments.
    duration: formatDuration(transcribing ? 0 : ($currentMeeting?.duration ?? $recordingElapsed)),
  });
  // The backend phase-encodes (done, total) — raw counts read as noise like
  // "1/1000" — so decode the phase and show an overall percent instead.
  $: decoded = decodeTranscriptionProgress($transcriptionProgress[0], $transcriptionProgress[1]);
  $: transcribingLabel = transcriptionLabelKey($transcriptionStage, decoded.phase, decoded.phaseTotal);
  // Unknown totals (just started), the diarizing stage, and a cold model
  // load (no granular progress exists for any of them) render an
  // indeterminate shimmer, not a stuck empty bar.
  $: transcribingIndeterminate = $transcriptionStage === 'diarizing'
    || $transcriptionStage === 'loading_model'
    || !decoded.known;

  async function cancelModelDownload() {
    await call('cancel_model_download');
  }

  async function cancelTranscription() {
    const result = await call('cancel_transcription');
    if (result && result.ok === false && result.error) {
      showToast($msg(result.error), 'error');
    }
  }

  async function retryModelDownload(modelId) {
    const r = await call('download_model', modelId);
    if (!r.ok) showToast($msg(r.error), 'error');
  }
</script>

<aside class="right">
  {#if !metaLocked}
    <section class="meeting-meta">
      <span class="meta-label">{$t('rightbar.meetingDetails')}</span>
      <input
        class="input meta-input"
        bind:value={$meetingTitle}
        placeholder={$t('recorder.titlePlaceholder')}
        aria-label={$t('recorder.titlePlaceholder')}
        maxlength="120"
      />
      {#if showThemField}
        <input
          class="input meta-input"
          bind:value={$themName}
          placeholder={$t('recorder.themNamePlaceholder')}
          aria-label={$t('recorder.themNamePlaceholder')}
          maxlength="60"
        />
      {/if}
    </section>
  {/if}
  <section class="stage-card" aria-live="polite">
    {#key stage}
      <div class="stage-body">
        {#if recording || paused}
          <span class="action-icon live"><span class="dot" class:paused></span></span>
          <span class="button-copy">
            <strong>{$t(paused ? 'rightbar.recordingPaused' : 'rightbar.recordingOn')}</strong>
          </span>
        {:else if saving}
          <span class="action-icon"><Loader2 class="spin" size={18} /></span>
          <span class="button-copy"><strong>{$t('rightbar.saving')}</strong></span>
        {:else if saveError}
          <span class="action-icon danger"><AlertTriangle size={18} /></span>
          <span class="button-copy grow">
            <strong>{$t('status.saveError')}</strong>
            <button class="btn btn-danger btn-sm retry" on:click={retrySave}>{$t('recorder.retry')}</button>
          </span>
        {:else if downloadingModel}
          <span class="action-icon"><Loader2 class="spin" size={18} /></span>
          <span class="button-copy grow">
            <strong>{$t('rightbar.modelDownloading', { name: modelDlName })}</strong>
            <div class="meter"><span style="width: {modelDlPct}%"></span></div>
            <small>{$t('rightbar.modelDownloadProgress', { percent: modelDlPct, done: formatBytes(modelDl.done_bytes, $t), total: formatBytes(modelDl.total_bytes, $t), speed: `${formatBytes(Math.round(modelDl.speed_bps), $t)}${$t('unit.perSecond')}` })}</small>
            <button class="btn btn-danger btn-sm retry" on:click={cancelModelDownload}>{$t('settings.localModelsCancel')}</button>
          </span>
        {:else if modelDlError}
          <span class="action-icon danger"><AlertTriangle size={18} /></span>
          <span class="button-copy grow">
            <strong>{$t('rightbar.modelDownloadError', { name: modelDlName })}</strong>
            <small>{$msg(modelDl.error, 'error.modelDownloadFailed')}</small>
            <button class="btn btn-danger btn-sm retry" on:click={() => retryModelDownload(modelDl.model_id)}>{$t('recorder.retry')}</button>
          </span>
        {:else if prewarmingModel}
          <span class="action-icon"><Loader2 class="spin" size={18} /></span>
          <span class="button-copy grow">
            <strong>{$t('rightbar.modelPrewarming', { name: modelDlName })}</strong>
          </span>
        {:else if transcribing}
          <span class="action-icon"><Loader2 class="spin" size={18} /></span>
          <span class="button-copy grow">
            <strong>{$t('rightbar.' + transcribingLabel)}</strong>
            <div class="meter" class:indeterminate={transcribingIndeterminate}><span style="width: {decoded.percent}%"></span></div>
            {#if !transcribingIndeterminate}<small>{decoded.percent}%</small>{/if}
            <button class="btn btn-danger btn-sm retry" on:click={cancelTranscription}>{$t('rightbar.cancelTranscription')}</button>
          </span>
        {:else if transcribeError}
          <span class="action-icon danger"><AlertTriangle size={18} /></span>
          <span class="button-copy grow">
            <strong>{$t('status.transcriptionError')}</strong>
            <small>{$msg($transcriptionError, 'recorder.unknownError')}</small>
            <button class="retry" on:click={transcribe}>{$t('recorder.retry')}</button>
          </span>
        {:else if ready}
          <div class="result-meta">{resultMeta}</div>
          <button
            class="action-row primary"
            on:click={save}
            disabled={$transcriptDraft || savingTranscript}
            aria-busy={savingTranscript}
          >
            <span class="action-icon" class:success={transcriptSaved}>
              {#if savingTranscript}<Loader2 class="spin" size={18} />{:else if transcriptSaved}<CheckCircle2 size={18} />{:else}<Save size={18} />{/if}
            </span>
            <span class="button-copy">
              <strong>{$t(savingTranscript ? 'rightbar.savingTranscript' : transcriptSaved ? 'rightbar.transcriptSaved' : 'rightbar.saveTranscript')}</strong>
              <small>{$t($transcriptDraft ? 'rightbar.draftSaveBlocked' : transcriptSaved ? 'rightbar.resaveHint' : 'rightbar.saveFormatHintAlt')}</small>
            </span>
          </button>
          <button class="action-row secondary" on:click={transcribe} disabled={!$hasWav}>
            <span class="button-copy">
              <strong>{$t('rightbar.transcribeAgain')}</strong>
              <small>{$t('rightbar.transcribeAgainHint')}</small>
            </span>
          </button>
          <button class="btn btn-ghost folder" on:click={openFolder}>
            <FolderOpen size={16} /><span>{$t('rightbar.openFolder')}</span>
          </button>
        {:else if wavReady}
          <button class="action-row primary wav-ready" on:click={transcribe}>
            <span class="action-icon"><FileAudio size={18} /></span>
            <span class="button-copy">
              <strong>{$t('rightbar.transcribe')}</strong>
              <small>{$t('rightbar.wavReady')}</small>
            </span>
          </button>
        {:else if booting}
          <span class="action-icon"><Loader2 class="spin" size={18} /></span>
          <span class="button-copy grow boot-copy">
            <strong>{$t('rightbar.bootTitle')}</strong>
            <span class="boot-steps">
              {#each BOOT_STEPS as key, index (key)}
                <span class="boot-step {bootSteps[index]}">
                  {#if bootSteps[index] === 'done'}
                    <CheckCircle2 size={12} />
                  {:else if bootSteps[index] === 'active'}
                    <Loader2 class="spin" size={12} />
                  {:else}
                    <span class="boot-lamp"></span>
                  {/if}
                  {$t('rightbar.bootStep.' + key)}
                </span>
              {/each}
            </span>
          </span>
        {:else}
          <span class="action-icon idle"><Mic size={18} /></span>
          <span class="button-copy">
            <strong>{$t('rightbar.idleTitle')}</strong>
            <small>{$t('rightbar.idleHint')} · {$t('mode.' + ($channelHealth?.mode || 'call'))}</small>
          </span>
        {/if}
      </div>
    {/key}
  </section>

  {#if analyzing || asking}
    <div class="background-job">
      <Loader2 class="spin" size={15} />
      <span class="bg-copy">
        <span class="bg-text">{$t(analyzing ? 'rightbar.analysisInSummary' : 'rightbar.answerInQuestions')} {#if bgPct !== null}· {bgPct}%{/if}</span>
        {#if bgPct === null}
          <!-- A single-request job (total <= 1) has no meaningful percent; the
               same indeterminate shimmer as the transcription card keeps it
               visibly working instead of reading as a stuck 0%. -->
          <span class="meter indeterminate bg-meter"><span></span></span>
        {/if}
      </span>
    </div>
  {/if}
</aside>

<style>
  .right {
    width: 258px; flex: 0 0 258px; padding: 14px;
    display: flex; flex-direction: column; gap: 11px; overflow-y: auto;
    border-left: 1px solid var(--border);
    background: linear-gradient(180deg, var(--bg-elev), var(--panel-gradient-end));
  }
  .stage-card {
    padding: 12px; border: 1px solid var(--border); border-radius: var(--radius-md);
    background: var(--card-bg); box-shadow: var(--shadow-soft);
  }
  .meeting-meta {
    display: flex; flex-direction: column; gap: 6px;
    padding: 10px 12px; border: 1px solid var(--border); border-radius: var(--radius-md);
    background: var(--card-bg); box-shadow: var(--shadow-soft);
  }
  .meta-label { font-size: var(--font-size-caption); color: var(--text-dim); font-weight: var(--font-weight-semibold); }
  .meta-input { width: 100%; box-sizing: border-box; }
  .stage-body { display: flex; align-items: center; gap: 9px; animation: stageIn 0.16s ease; }
  .stage-body:has(.result-meta) { flex-direction: column; align-items: stretch; gap: 8px; }
  @keyframes stageIn { from { opacity: 0; transform: translateY(4px); } to { opacity: 1; transform: none; } }
  /* Honest boot card: each lamp is a real bridge.init() milestone. */
  .boot-copy { display: flex; flex-direction: column; align-items: flex-start; gap: 7px; }
  .boot-steps { display: flex; flex-direction: column; gap: 4px; }
  .boot-step {
    display: inline-flex; align-items: center; gap: 6px;
    font-size: 11px; line-height: 1.35; color: var(--text-dim);
  }
  .boot-step :global(svg) { flex: 0 0 auto; }
  .boot-step.done { color: var(--success-text); }
  .boot-step.active { color: var(--accent); }
  .boot-lamp {
    width: 12px; height: 12px; flex: 0 0 auto;
    border-radius: 50%;
    border: 1.5px solid currentColor; opacity: 0.55;
  }

  .action-icon {
    width: 33px; height: 33px; flex: 0 0 33px; display: grid; place-items: center;
    border-radius: var(--radius-sm); background: rgba(var(--accent-rgb), 0.17); color: var(--accent-ink);
  }
  .action-icon.idle { background: rgba(var(--track-rgb), 0.12); color: var(--text-dim); }
  .action-icon.danger { background: color-mix(in srgb, var(--danger-border) 22%, transparent); color: var(--danger-text); }
  .action-icon.success { background: color-mix(in srgb, var(--success-text) 14%, transparent); color: var(--success-text); }
  .action-icon.live { background: rgba(var(--record-rgb), 0.16); }
  .action-icon.live .dot { width: 12px; height: 12px; border-radius: 50%; background: var(--record-color); }
  .action-icon.live .dot.paused { background: var(--pause-color); }

  .button-copy { min-width: 0; flex: 1; display: flex; flex-direction: column; gap: 3px; }
  .button-copy.grow { gap: 5px; }
  .button-copy strong { font-size: var(--font-size-body); line-height: var(--line-height-tight); font-weight: var(--font-weight-semibold); color: var(--text); }
  .button-copy small { color: var(--text-dim); font-size: var(--font-size-caption); line-height: 1.4; }

  .meter { height: 6px; overflow: hidden; border-radius: var(--radius-full); background: rgba(var(--track-rgb), 0.16); }
  .meter > span { display: block; height: 100%; border-radius: inherit; background: var(--accent); transition: width 0.12s linear; }
  .meter.indeterminate > span {
    width: 40% !important;
    animation: indeterminate 1.1s ease-in-out infinite;
  }
  @keyframes indeterminate {
    from { transform: translateX(-130%); }
    to { transform: translateX(330%); }
  }
  @media (prefers-reduced-motion: reduce) {
    .meter.indeterminate > span { animation: none; width: 35% !important; }
  }

  .result-meta { color: var(--text-dim); font-size: var(--font-size-caption); font-family: var(--font-mono); font-variant-numeric: tabular-nums; }
  .result-meta::first-line { color: var(--text); font-weight: var(--font-weight-semibold); }

  .action-row {
    width: 100%; min-height: 48px; padding: 8px; display: flex; align-items: center; gap: 9px;
    text-align: left; border: 1px solid transparent; border-radius: var(--radius-md); background: transparent; color: var(--text);
  }
  .action-row.primary { border-color: var(--border); background: var(--bg-elev-2); }
  .action-row.primary:hover:not(:disabled) { border-color: var(--accent); }
  .action-row.wav-ready { border-color: transparent; background: transparent; }
  .action-row.wav-ready:hover:not(:disabled) { border-color: transparent; background: var(--surface-subtle); }
  .action-row.wav-ready:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  .action-row.secondary { min-height: 38px; color: var(--text-dim); }
  .action-row.secondary:hover:not(:disabled) { color: var(--text); background: var(--surface-subtle); }
  .action-row:disabled { opacity: 0.5; cursor: not-allowed; }

  .retry { align-self: flex-start; margin-top: 2px; }

  .folder { width: 100%; min-height: 36px; padding: 0 9px; justify-content: flex-start; color: var(--text-dim); text-align: left; }
  .folder:hover { border-color: var(--accent); color: var(--text); }

  .background-job { margin-top: auto; padding: 9px 10px; display: flex; align-items: flex-start; gap: 7px; border: 1px solid rgba(var(--accent-rgb), 0.25); border-radius: var(--radius-sm); background: rgba(var(--accent-rgb), 0.08); color: var(--text-dim); font-size: var(--font-size-caption); line-height: 1.4; }
  .background-job .bg-copy { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 5px; }
  .background-job .bg-meter { width: 100%; }
  @media (max-height: 700px) { .right { gap: 8px; padding-top: 12px; } .stage-card { padding: 9px; } }
</style>

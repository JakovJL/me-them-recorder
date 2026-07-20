<script>
  import {
    CheckCircle2, FileAudio, FolderOpen, Loader2,
    Mic, Pause, Play, Save, Square,
  } from 'lucide-svelte';
  import { t } from '../lib/i18n.svelte.js';
  import {
    recState, hasWav, hasTranscript, transcriptSaveState, transcriptionState,
    analysisState, questionState,
  } from '../lib/store.js';
  import {
    start, stop, pause, transcribe, save, openFolder,
  } from '../lib/recorder.js';

  $: recording = $recState === 'recording';
  $: paused = $recState === 'paused';
  $: saving = $recState === 'saving';
  $: controllable = recording || paused;
  $: active = controllable || saving;
  $: transcribing = $transcriptionState === 'running';
  $: analyzing = $analysisState === 'running';
  $: asking = $questionState === 'running';
  $: savingTranscript = $transcriptSaveState === 'saving';
  $: transcriptSaved = $transcriptSaveState === 'saved';
  $: processing = transcribing || analyzing || asking;
</script>

<aside class="right">
  <section class="control-card record-card">
    <div class="section-title"><span>1</span><strong>{$t('rightbar.recording')}</strong></div>
    <button
      class="record-main"
      class:active={recording}
      class:paused
      class:saving
      on:click={start}
      disabled={active || processing}
    >
      <span class="button-icon"><Mic size={20} /></span>
      <span class="button-copy">
        <strong>{$t(recording ? 'rightbar.recordingOn' : paused ? 'rightbar.recordingPaused' : saving ? 'rightbar.saving' : 'rightbar.startRecording')}</strong>
        <small>{$t(controllable ? 'rightbar.useButtons' : saving ? 'rightbar.creatingWav' : processing ? 'rightbar.processing' : 'rightbar.micAndSystem')}</small>
      </span>
    </button>

    <div class="record-actions">
      <button class:resume={paused} on:click={pause} disabled={!controllable}>
        {#if paused}<Play size={15} />{$t('rightbar.resume')}{:else}<Pause size={15} />{$t('rightbar.pause')}{/if}
      </button>
      <button class="stop" on:click={stop} disabled={!controllable}><Square size={14} />{$t('rightbar.stop')}</button>
    </div>
  </section>

  <section class="control-card">
    <div class="section-title"><span>2</span><strong>{$t('rightbar.processingTitle')}</strong></div>
    <button
      class="action-row"
      on:click={transcribe}
      disabled={!$hasWav || active || processing}
    >
      <span class="action-icon">
        {#if transcribing}<Loader2 class="spin" size={18} />{:else}<FileAudio size={18} />{/if}
      </span>
      <span class="button-copy">
        <strong>{$t(transcribing ? 'rightbar.transcribing' : $hasTranscript ? 'rightbar.transcribeAgain' : 'rightbar.transcribe')}</strong>
        <small>{$t(transcribing ? 'rightbar.transcribeHint' : 'rightbar.useLastWav')}</small>
      </span>
      {#if $hasWav && !transcribing}<span class="available">WAV</span>{/if}
    </button>
  </section>

  <section class="control-card results-card">
    <div class="section-title"><span>3</span><strong>{$t('rightbar.results')}</strong></div>
    <button
      class="action-row"
      on:click={save}
      disabled={!$hasTranscript || active || transcribing || savingTranscript}
      aria-busy={savingTranscript}
    >
      <span class="action-icon" class:success={transcriptSaved}>
        {#if savingTranscript}<Loader2 class="spin" size={18} />{:else if transcriptSaved}<CheckCircle2 size={18} />{:else}<Save size={18} />{/if}
      </span>
      <span class="button-copy">
        <strong>{$t(savingTranscript ? 'rightbar.savingTranscript' : transcriptSaved ? 'rightbar.transcriptSaved' : 'rightbar.saveTranscript')}</strong>
        <small>{$t(transcriptSaved ? 'rightbar.resaveHint' : 'rightbar.saveFormatHint')}</small>
      </span>
    </button>
    <button class="folder" on:click={openFolder}>
      <FolderOpen size={16} />
      <span>{$t('rightbar.openFolder')}</span>
    </button>
  </section>

  {#if analyzing || asking}
    <div class="background-job">
      <Loader2 class="spin" size={15} />
      <span>{$t(analyzing ? 'rightbar.analysisInSummary' : 'rightbar.answerInQuestions')}</span>
    </div>
  {/if}
</aside>

<style>
  .right {
    width: 258px;
    flex: 0 0 258px;
    padding: 14px;
    display: flex;
    flex-direction: column;
    gap: 11px;
    overflow-y: auto;
    border-left: 1px solid var(--border);
    background: linear-gradient(180deg, var(--bg-elev), var(--panel-gradient-end));
  }
  .control-card { padding: 12px; border: 1px solid var(--border); border-radius: 12px; background: var(--card-bg); box-shadow: var(--shadow-soft); }
  .section-title { margin-bottom: 10px; display: flex; align-items: center; gap: 7px; color: var(--text-dim); font-size: var(--font-size-caption); text-transform: uppercase; letter-spacing: 0.04em; }
  .section-title > span { width: 20px; height: 20px; display: grid; place-items: center; border-radius: 7px; background: rgba(99, 102, 241, 0.12); color: var(--accent-hover); font-size: var(--font-size-caption); }
  .section-title strong { font-weight: var(--font-weight-bold); }
  button { color: var(--text); }
  button:disabled { opacity: 0.42; cursor: default; }
  .record-main { width: 100%; min-height: 64px; padding: 10px; display: flex; align-items: center; gap: 10px; text-align: left; border: 1px solid rgba(99, 102, 241, 0.38); background: linear-gradient(135deg, rgba(99, 102, 241, 0.23), rgba(99, 102, 241, 0.1)); }
  .record-main:hover:not(:disabled) { border-color: var(--accent-hover); transform: translateY(-1px); }
  .record-main.active:disabled { opacity: 1; border-color: rgba(231, 76, 60, 0.35); background: rgba(192, 57, 43, 0.1); }
  .record-main.paused:disabled { border-color: rgba(224, 164, 88, 0.35); background: rgba(224, 164, 88, 0.08); }
  .record-main.saving:disabled { opacity: 1; border-color: rgba(99, 102, 241, 0.38); background: rgba(99, 102, 241, 0.1); }
  .button-icon, .action-icon { width: 36px; height: 36px; flex: 0 0 36px; display: grid; place-items: center; border-radius: 10px; background: rgba(99, 102, 241, 0.17); color: var(--accent-hover); }
  .record-main.active .button-icon { background: rgba(231, 76, 60, 0.17); color: var(--danger-text); }
  .record-main.paused .button-icon { background: rgba(224, 164, 88, 0.15); color: var(--warning-text); }
  .record-main.saving .button-icon { animation: pulse 1.2s ease-in-out infinite; }
  .button-copy { min-width: 0; flex: 1; display: flex; flex-direction: column; gap: 3px; }
  .button-copy strong { font-size: var(--font-size-body); line-height: var(--line-height-tight); font-weight: var(--font-weight-semibold); }
  .button-copy small { color: var(--text-dim); font-size: var(--font-size-caption); line-height: 1.4; }
  .record-actions { margin-top: 8px; display: grid; grid-template-columns: 1fr 1fr; gap: 7px; }
  .record-actions button { min-height: 34px; display: flex; align-items: center; justify-content: center; gap: 6px; border: 1px solid var(--border); background: var(--bg-elev-2); font-size: var(--font-size-control); }
  .record-actions button:hover:not(:disabled) { border-color: var(--accent); }
  .record-actions button.resume { color: var(--warning-text); border-color: rgba(224, 164, 88, 0.35); }
  .record-actions button.stop:not(:disabled) { color: var(--danger-text); border-color: rgba(231, 76, 60, 0.3); background: rgba(192, 57, 43, 0.08); }
  .action-row { width: 100%; min-height: 58px; padding: 8px; display: flex; align-items: center; gap: 9px; text-align: left; border: 1px solid transparent; background: transparent; }
  .action-row:hover:not(:disabled) { border-color: var(--border); background: var(--surface-subtle); }
  .action-icon { width: 33px; height: 33px; flex-basis: 33px; border-radius: 9px; }
  .action-icon.success { background: rgba(76, 175, 120, 0.12); color: var(--success-text); }
  .available { padding: 3px 5px; border-radius: 5px; background: rgba(76, 175, 120, 0.11); color: var(--success-text); font-size: var(--font-size-micro); font-weight: var(--font-weight-bold); }
  .folder { width: 100%; min-height: 36px; padding: 0 9px; display: flex; align-items: center; gap: 8px; border: 1px solid var(--border); background: var(--bg-elev-2); color: var(--text-dim); font-size: var(--font-size-control); text-align: left; }
  .folder:hover { border-color: var(--accent); color: var(--text); }
  .background-job { margin-top: auto; padding: 9px 10px; display: flex; align-items: flex-start; gap: 7px; border: 1px solid rgba(99, 102, 241, 0.25); border-radius: 9px; background: rgba(99, 102, 241, 0.08); color: var(--text-dim); font-size: var(--font-size-caption); line-height: 1.4; }
  :global(.spin) { animation: spin 1s linear infinite; }
  @keyframes spin { to { transform: rotate(360deg); } }
  @keyframes pulse { 50% { opacity: 0.5; } }
  @media (max-height: 700px) {
    .right { gap: 8px; padding-top: 12px; }
    .control-card { padding: 9px; }
    .section-title { margin-bottom: 7px; }
  }
</style>

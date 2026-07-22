<script>
  import {
    CheckCircle2, FileAudio, FolderOpen, Loader2, Save,
  } from 'lucide-svelte';
  import { t } from '../lib/i18n.svelte.js';
  import {
    recState, hasWav, hasTranscript, transcriptDraft, transcriptSaveState, transcriptionState,
    analysisState, questionState,
  } from '../lib/store.js';
  import {
    transcribe, save, openFolder,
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
      disabled={!$hasTranscript || $transcriptDraft || active || transcribing || savingTranscript}
      aria-busy={savingTranscript}
    >
      <span class="action-icon" class:success={transcriptSaved}>
        {#if savingTranscript}<Loader2 class="spin" size={18} />{:else if transcriptSaved}<CheckCircle2 size={18} />{:else}<Save size={18} />{/if}
      </span>
      <span class="button-copy">
        <strong>{$t(savingTranscript ? 'rightbar.savingTranscript' : transcriptSaved ? 'rightbar.transcriptSaved' : 'rightbar.saveTranscript')}</strong>
        <small>{$t($transcriptDraft ? 'rightbar.draftSaveBlocked' : transcriptSaved ? 'rightbar.resaveHint' : 'rightbar.saveFormatHint')}</small>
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
  .action-icon { width: 36px; height: 36px; flex: 0 0 36px; display: grid; place-items: center; border-radius: 10px; background: rgba(99, 102, 241, 0.17); color: var(--accent-hover); }
  .button-copy { min-width: 0; flex: 1; display: flex; flex-direction: column; gap: 3px; }
  .button-copy strong { font-size: var(--font-size-body); line-height: var(--line-height-tight); font-weight: var(--font-weight-semibold); }
  .button-copy small { color: var(--text-dim); font-size: var(--font-size-caption); line-height: 1.4; }
  .action-row { width: 100%; min-height: 58px; padding: 8px; display: flex; align-items: center; gap: 9px; text-align: left; border: 1px solid transparent; background: transparent; }
  .action-row:hover:not(:disabled) { border-color: var(--border); background: var(--surface-subtle); }
  .action-icon { width: 33px; height: 33px; flex-basis: 33px; border-radius: 9px; }
  .action-icon.success { background: rgba(76, 175, 120, 0.12); color: var(--success-text); }
  .available { padding: 3px 5px; border-radius: 5px; background: rgba(76, 175, 120, 0.11); color: var(--success-text); font-size: var(--font-size-micro); font-weight: var(--font-weight-bold); }
  .folder { width: 100%; min-height: 36px; padding: 0 9px; display: flex; align-items: center; gap: 8px; border: 1px solid var(--border); background: var(--bg-elev-2); color: var(--text-dim); font-size: var(--font-size-control); text-align: left; }
  .folder:hover { border-color: var(--accent); color: var(--text); }
  .background-job { margin-top: auto; padding: 9px 10px; display: flex; align-items: flex-start; gap: 7px; border: 1px solid rgba(99, 102, 241, 0.25); border-radius: 9px; background: rgba(99, 102, 241, 0.08); color: var(--text-dim); font-size: var(--font-size-caption); line-height: 1.4; }
  @media (max-height: 700px) {
    .right { gap: 8px; padding-top: 12px; }
    .control-card { padding: 9px; }
    .section-title { margin-bottom: 7px; }
  }
</style>

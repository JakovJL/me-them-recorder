<script>
  import { FileText, FolderOpen, MessageCircle, Sparkles } from 'lucide-svelte';
  import {
    meetingTab, transcript, analysis, analysisState,
    questionHistory, questionState, currentMeeting,
  } from '../lib/store.js';
  import { t, msg, locale } from '../lib/i18n.svelte.js';
  import { formatDateTime } from '../lib/format.js';
  import { call, showToast } from '../lib/bridge.js';
  import { openFolder } from '../lib/recorder.js';
  import TranscriptView from './TranscriptView.svelte';
  import SummaryView from './SummaryView.svelte';
  import QuestionsView from './QuestionsView.svelte';

  $: transcriptCount = $transcript.length;
  $: questionCount = $questionHistory.length;

  $: subtitleDate = $currentMeeting?.saved_at
    ? `${formatDateTime($currentMeeting.saved_at, $locale)} · `
    : '';

  let exporting = false;

  async function exportMeeting() {
    if (exporting || !$currentMeeting?.stem || !$transcript.length) return;
    exporting = true;
    try {
      const result = await call('export_meeting', $currentMeeting.stem);
      if (result?.ok) {
        showToast($t('workspace.exportSuccess', { name: result.path }), 'ok');
      } else {
        showToast($t('workspace.exportFailed', { error: $msg(result?.error) }), 'error');
      }
    } catch (error) {
      showToast($t('workspace.exportFailed', { error: error?.message || error }), 'error');
    } finally {
      exporting = false;
    }
  }
</script>

<section class="workspace">
  <header class="workspace-head">
    <div>
      <h2>{$t('workspace.title')}</h2>
      <p>{$t('workspace.subtitle', { date: subtitleDate, count: transcriptCount })}</p>
    </div>
    {#if $currentMeeting?.stem && $transcript.length > 0}
      <div class="workspace-actions">
        <button class="export-btn" on:click={exportMeeting} disabled={exporting}>
          {$t('workspace.export')}
        </button>
        <button
          class="folder-btn"
          type="button"
          aria-label={$t('rightbar.openFolder')}
          title={$t('rightbar.openFolder')}
          on:click={openFolder}
        >
          <FolderOpen size={16} />
        </button>
      </div>
    {/if}
  </header>

  <div class="tabs" role="tablist" aria-label={$t('workspace.title')}>
    <button
      class:active={$meetingTab === 'transcript'}
      aria-selected={$meetingTab === 'transcript'}
      role="tab"
      on:click={() => meetingTab.set('transcript')}
    >
      <FileText size={16} />
      {$t('workspace.transcript')}
    </button>
    <button
      class:active={$meetingTab === 'summary'}
      aria-selected={$meetingTab === 'summary'}
      role="tab"
      on:click={() => meetingTab.set('summary')}
    >
      <Sparkles size={16} />
      {$t('workspace.summary')}
      {#if $analysisState === 'running'}
        <span class="activity" title={$t('workspace.summaryCreating')}></span>
      {:else if $analysis}
        <span class="ready" title={$t('workspace.summaryReady')}>✓</span>
      {/if}
    </button>
    <button
      class:active={$meetingTab === 'questions'}
      aria-selected={$meetingTab === 'questions'}
      role="tab"
      on:click={() => meetingTab.set('questions')}
    >
      <MessageCircle size={16} />
      {$t('workspace.questions')}
      {#if questionCount > 0}<span class="count">{questionCount}</span>{/if}
      {#if $questionState === 'running'}<span class="activity" title={$t('workspace.searchingAnswer')}></span>{/if}
    </button>
  </div>

  <div class="panel card">
    <div class="pane" class:active={$meetingTab === 'transcript'} role="tabpanel">
      <TranscriptView />
    </div>
    <div class="pane" class:active={$meetingTab === 'summary'} role="tabpanel">
      <SummaryView />
    </div>
    <div class="pane" class:active={$meetingTab === 'questions'} role="tabpanel">
      <QuestionsView />
    </div>
  </div>
</section>

<style>
  .workspace {
    flex: 1;
    min-width: 0;
    min-height: 0;
    padding: 18px;
    display: flex;
    flex-direction: column;
  }
  .workspace-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin: 0 2px 12px; }
  .workspace-actions { display: inline-flex; align-items: center; gap: 6px; }
  h2 { margin: 0; font-size: var(--font-size-page-title); }
  p { margin: 3px 0 0; color: var(--text-dim); font-size: var(--font-size-control); }
  .export-btn { min-height: 32px; padding: 0 11px; border: 1px solid var(--border); border-radius: 8px; background: var(--bg-elev-2); color: var(--text); font-size: var(--font-size-control); }
  .export-btn:hover:not(:disabled) { border-color: var(--accent); color: var(--accent-hover); }
  .folder-btn { width: 32px; height: 32px; display: inline-flex; align-items: center; justify-content: center; border: 1px solid var(--border); border-radius: 8px; background: var(--bg-elev-2); color: var(--text-dim); }
  .folder-btn:hover { border-color: var(--accent); color: var(--accent-hover); }
  .tabs { display: flex; gap: 4px; margin: 0 4px -1px; position: relative; z-index: 1; }
  .tabs button {
    min-height: 41px;
    padding: 0 14px;
    display: inline-flex;
    align-items: center;
    gap: 7px;
    border: 1px solid transparent;
    border-bottom: none;
    border-radius: 10px 10px 0 0;
    background: transparent;
    color: var(--text-dim);
    font-size: var(--font-size-body);
    font-weight: var(--font-weight-semibold);
  }
  .tabs button:hover { color: var(--text); background: rgba(99, 102, 241, 0.07); }
  .tabs button.active { color: var(--text); background: var(--bg-elev); border-color: var(--border); }
  .count, .ready {
    min-width: 18px;
    height: 18px;
    padding: 0 5px;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    border-radius: 999px;
    background: var(--bg-elev-2);
    color: var(--text-dim);
    font-size: var(--font-size-micro);
  }
  .ready { color: var(--success-text); }
  .activity { width: 7px; height: 7px; border-radius: 50%; background: var(--accent); animation: pulse 1.15s ease-in-out infinite; }
  .panel { flex: 1; min-height: 0; overflow: hidden; }
  .pane { display: none; width: 100%; height: 100%; min-height: 0; }
  .pane.active { display: flex; }
  @keyframes pulse { 50% { opacity: 0.35; transform: scale(0.8); } }
</style>

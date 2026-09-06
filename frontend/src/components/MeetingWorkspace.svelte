<script>
  import { BarChart3, FileText, FolderOpen, MessageCircle, Sparkles } from 'lucide-svelte';
  import {
    meetingTab, transcript, analysis, analysisState,
    questionHistory, questionState, currentMeeting, meetings, meetingTitle,
  } from '../lib/store.js';
  import { t, msg, locale } from '../lib/i18n.svelte.js';
  import { formatDateTime } from '../lib/format.js';
  import { call, showToast } from '../lib/bridge.js';
  import { openFolder } from '../lib/recorder.js';
  import TranscriptView from './TranscriptView.svelte';
  import SummaryView from './SummaryView.svelte';
  import QuestionsView from './QuestionsView.svelte';
  import ParticipationView from './ParticipationView.svelte';

  $: questionCount = $questionHistory.length;

  // The workspace title names the open meeting exactly like history does:
  // the explicit title wins, otherwise the saved date/time becomes the name.
  // The live ``meetingTitle`` store is the same field the right sidebar edits
  // (pending context, or the persisted title of a loaded meeting); the
  // ``meetings`` lookup covers an auto-saved fresh meeting whose title was
  // consumed on save. An unsaved quick transcript without a typed name has
  // no title at all — the header stays a single line with only the actions.
  $: headMeeting = $meetings.find((m) => m.stem === $currentMeeting?.stem) || null;
  $: headName = $meetingTitle
    || headMeeting?.title
    || (headMeeting?.saved_at ? formatDateTime(headMeeting.saved_at, $locale) : '');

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
    {#if headName}
      <h2 class="head-name" title={headName}>{headName}</h2>
    {/if}
    {#if $currentMeeting?.stem && $transcript.length > 0}
      <div class="workspace-actions">
        <button class="btn btn-ghost export-btn" on:click={exportMeeting} disabled={exporting}>
          {$t('workspace.export')}
        </button>
        <button
          class="btn btn-icon btn-ghost folder-btn"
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
    <button
      class:active={$meetingTab === 'participation'}
      aria-selected={$meetingTab === 'participation'}
      role="tab"
      on:click={() => meetingTab.set('participation')}
    >
      <BarChart3 size={16} />
      {$t('workspace.participation')}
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
    <div class="pane" class:active={$meetingTab === 'participation'} role="tabpanel">
      <ParticipationView />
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
  .workspace-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin: 0 2px 12px; min-height: 28px; }
  .workspace-actions { display: inline-flex; align-items: center; gap: 6px; flex-shrink: 0; }
  .head-name { margin: 0; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: var(--font-size-page-title); line-height: 1.25; }
  .export-btn:hover:not(:disabled) { color: var(--accent-ink); }
  .folder-btn { color: var(--text-dim); }
  .folder-btn:hover { color: var(--accent-ink); }
  .tabs { display: flex; gap: 4px; margin: 0 4px -1px; position: relative; z-index: 1; }
  .tabs button {
    min-height: 41px;
    padding: 0 14px;
    display: inline-flex;
    align-items: center;
    gap: 7px;
    border: 1px solid transparent;
    border-bottom: none;
    border-radius: var(--radius-md) 10px 0 0;
    background: transparent;
    color: var(--text-dim);
    font-size: var(--font-size-body);
    font-weight: var(--font-weight-semibold);
  }
  .tabs button:hover { color: var(--text); background: rgba(var(--accent-rgb), 0.07); }
  .tabs button.active { color: var(--text); background: var(--bg-elev); border-color: var(--border); }
  .count, .ready {
    min-width: 18px;
    height: 18px;
    padding: 0 5px;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    border-radius: var(--radius-full);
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

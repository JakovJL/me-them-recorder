<script>
  import { FolderOpen } from 'lucide-svelte';
  import {
    meetingTab, transcript, analysis,
    questionHistory, currentMeeting, meetings, meetingTitle,
    interviewSession,
  } from '../lib/store.js';
  import { t, msg, locale } from '../lib/i18n.svelte.js';
  import { formatDateTime } from '../lib/format.js';
  import { call, showToast } from '../lib/bridge.js';
  import { openFolder } from '../lib/recorder.js';
  import TranscriptView from './TranscriptView.svelte';
  import SummaryView from './SummaryView.svelte';
  import QuestionsView from './QuestionsView.svelte';
  import ParticipationView from './ParticipationView.svelte';
  import InterviewPanel from './InterviewPanel.svelte';

  $: questionCount = $questionHistory.length;
  // The Interview tab exists only for a restored/completed interview session
  // with saved suggestions — a plain meeting never grows this tab, and a
  // stale session is cleared on meeting load (bridge `meeting_loaded`).
  $: interviewCount = ($interviewSession.history || []).length;
  $: interviewTab = interviewCount > 0;
  // A plain meeting restore clears the stale session while the tab is open:
  // fall back to the transcript instead of stranding an empty tab.
  $: if (!interviewTab && $meetingTab === 'interview') meetingTab.set('transcript');
  // Readiness for the participation tab mirrors the sibling tabs' label-color
  // signal: there is something to break down once speaker data exists.
  $: participationReady = $transcript.some((segment) => segment && (
    segment.speaker_id || (segment.speaker && segment.speaker !== 'unknown')));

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

  // APG tabs: one tab stop (the active tab), Arrow/Home/End move focus and
  // activate — automatic activation is safe here because every pane stays
  // mounted, so switching never loses scroll/search/selection.
  function onTablistKeydown(event) {
    if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
    const current = event.target.closest('[role="tab"]');
    if (!current) return;
    const tabs = [...event.currentTarget.querySelectorAll('[role="tab"]')];
    const index = tabs.indexOf(current);
    let next;
    if (event.key === 'Home') next = 0;
    else if (event.key === 'End') next = tabs.length - 1;
    else next = (index + (event.key === 'ArrowRight' ? 1 : -1) + tabs.length) % tabs.length;
    event.preventDefault();
    meetingTab.set(tabs[next].dataset.tab);
    tabs[next].focus();
  }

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

  <div class="tabs" role="tablist" aria-label={$t('workspace.title')} on:keydown={onTablistKeydown}>
    <button
      class:active={$meetingTab === 'transcript'}
      id="workspace-tab-transcript"
      data-tab="transcript"
      aria-selected={$meetingTab === 'transcript'}
      aria-controls="workspace-panel-transcript"
      tabindex={$meetingTab === 'transcript' ? 0 : -1}
      role="tab"
      on:click={() => meetingTab.set('transcript')}
    >
      {$t('workspace.transcript')}
    </button>
    <button
      class:active={$meetingTab === 'summary'}
      class:ready={!!$analysis}
      id="workspace-tab-summary"
      data-tab="summary"
      aria-selected={$meetingTab === 'summary'}
      aria-controls="workspace-panel-summary"
      tabindex={$meetingTab === 'summary' ? 0 : -1}
      role="tab"
      title={$analysis ? $t('workspace.summaryReady') : undefined}
      on:click={() => meetingTab.set('summary')}
    >
      {$t('workspace.summary')}
    </button>
    <button
      class:active={$meetingTab === 'questions'}
      class:ready={questionCount > 0}
      id="workspace-tab-questions"
      data-tab="questions"
      aria-selected={$meetingTab === 'questions'}
      aria-controls="workspace-panel-questions"
      tabindex={$meetingTab === 'questions' ? 0 : -1}
      role="tab"
      on:click={() => meetingTab.set('questions')}
    >
      {$t('workspace.questions')}
    </button>
    {#if interviewTab}
      <button
        class:active={$meetingTab === 'interview'}
        class:ready={interviewCount > 0}
        id="workspace-tab-interview"
        data-tab="interview"
        aria-selected={$meetingTab === 'interview'}
        aria-controls="workspace-panel-interview"
        tabindex={$meetingTab === 'interview' ? 0 : -1}
        role="tab"
        on:click={() => meetingTab.set('interview')}
      >
        {$t('interview.tab')}
      </button>
    {/if}
    <button
      class:active={$meetingTab === 'participation'}
      class:ready={participationReady}
      id="workspace-tab-participation"
      data-tab="participation"
      aria-selected={$meetingTab === 'participation'}
      aria-controls="workspace-panel-participation"
      tabindex={$meetingTab === 'participation' ? 0 : -1}
      role="tab"
      title={participationReady ? $t('workspace.participationReady') : undefined}
      on:click={() => meetingTab.set('participation')}
    >
      {$t('workspace.participation')}
    </button>
  </div>

  <div class="panel">
    <div class="pane mount-fade" class:active={$meetingTab === 'transcript'} id="workspace-panel-transcript" aria-labelledby="workspace-tab-transcript" role="tabpanel">
      <TranscriptView />
    </div>
    <div class="pane mount-fade" class:active={$meetingTab === 'summary'} id="workspace-panel-summary" aria-labelledby="workspace-tab-summary" role="tabpanel">
      <SummaryView />
    </div>
    <div class="pane mount-fade" class:active={$meetingTab === 'questions'} id="workspace-panel-questions" aria-labelledby="workspace-tab-questions" role="tabpanel">
      <QuestionsView />
    </div>
    {#if interviewTab}
      <div class="pane mount-fade interview-pane" class:active={$meetingTab === 'interview'} id="workspace-panel-interview" aria-labelledby="workspace-tab-interview" role="tabpanel">
        <InterviewPanel readonly />
      </div>
    {/if}
    <div class="pane mount-fade" class:active={$meetingTab === 'participation'} id="workspace-panel-participation" aria-labelledby="workspace-tab-participation" role="tabpanel">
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
  .head-name { margin: 0; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: var(--font-size-page-title); letter-spacing: var(--tracking-head); line-height: 1.25; }
  .export-btn:hover:not(:disabled) { color: var(--accent-ink); }
  .export-btn:active:not(:disabled) { color: var(--accent-ink); background: rgba(var(--accent-rgb), 0.1); }
  .folder-btn { color: var(--text-dim); }
  .folder-btn:hover { color: var(--accent-ink); }
  .folder-btn:active { color: var(--accent-ink); background: rgba(var(--accent-rgb), 0.1); }
  .tabs { display: flex; gap: 4px; margin: 0 4px -1px; position: relative; z-index: 1;
    /* Long localized tab labels: the strip scrolls horizontally in narrow
       windows instead of clipping. Deliberately NOT flex-wrap: a wrapped row
       would park the open-bottom active plate away from the pane edge and
       break the tab-to-panel continuity. */
    overflow-x: auto; scrollbar-width: thin; }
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
  .tabs button:active:not(.active) { background: rgba(var(--accent-rgb), 0.14); }
  .tabs button.active { color: var(--text); background: var(--bg-elev); border-color: var(--border); }
  /* Readiness lives in the label color, not a badge: a pill inflates its tab
     and shifts the whole row every time an analysis or answers arrive. */
  .tabs button.ready:not(.active) { color: var(--success-text); }
  .panel { flex: 1; min-height: 0; overflow: hidden; }
  .pane { display: none; width: 100%; height: 100%; min-height: 0; }
  .pane.active { display: flex; }
  /* Read-only interview history reads like the Questions view: padded pane,
     the panel's own body scroller owns overflow. */
  .interview-pane.active { padding: 18px 18px 12px; overflow-y: auto; }
</style>

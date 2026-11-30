<script>
  import { onDestroy } from 'svelte';
  import { meetingTab, transcript, analysis, questionHistory, interviewSession, workspaceSplit } from '../lib/store.js';
  import { t } from '../lib/i18n.svelte.js';
  import MeetingHeader from './MeetingHeader.svelte';
  import AudioPlayer from './AudioPlayer.svelte';
  import TranscriptView from './TranscriptView.svelte';
  import SummaryView from './SummaryView.svelte';
  import QuestionsView from './QuestionsView.svelte';
  import ParticipationView from './ParticipationView.svelte';
  import InterviewPanel from './InterviewPanel.svelte';

  // Meeting canvas: from this workspace width on, the transcript stays on
  // screen and the analysis tabs move into a side rail beside it, so checking
  // a decision, a task or an answer against the words never hides either one.
  // Narrower windows keep the single tab strip. Every pane stays mounted in
  // both layouts (pure CSS placement), so a resize never loses scroll,
  // search or a half-typed question.
  const SPLIT_MIN_WIDTH = 820;
  let width = 0;
  $: split = width >= SPLIT_MIN_WIDTH;
  $: workspaceSplit.set(split);
  onDestroy(() => workspaceSplit.set(false));

  $: questionCount = $questionHistory.length;
  // The Interview tab exists only for a restored/completed interview session
  // with saved suggestions — a plain meeting never grows this tab, and a
  // stale session is cleared on meeting load (bridge `meeting_loaded`).
  $: interviewCount = ($interviewSession.history || []).length;
  $: interviewTab = interviewCount > 0;
  // A plain meeting restore clears the stale session while the tab is open:
  // fall back to the transcript instead of stranding an empty tab.
  $: if (!interviewTab && $meetingTab === 'interview') meetingTab.set('transcript');
  // Readiness for the participation tab mirrors the sibling tabs' ready-dot
  // signal: there is something to break down once speaker data exists.
  $: participationReady = $transcript.some((segment) => segment && (
    segment.speaker_id || (segment.speaker && segment.speaker !== 'unknown')));

  // The rail remembers its last tab. In the split layout "transcript" is not
  // a rail tab (the transcript is always visible), so a request for it — a
  // meeting load, a jump from History — keeps the rail where it was.
  let railTab = 'summary';
  $: if ($meetingTab !== 'transcript') railTab = $meetingTab;
  $: if (split && $meetingTab === 'transcript') meetingTab.set(railTab);
  $: shown = split && $meetingTab === 'transcript' ? railTab : $meetingTab;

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
</script>

<section class="workspace" bind:clientWidth={width}>
  <MeetingHeader />

  <div class="body" class:split>
    <!-- The tab strip is the header of the card it switches: inside the
         panel in the narrow layout, the top of the rail card in the split
         one (the panel dissolves into the grid there). -->
    <div class="panel">
      <div class="tabs" role="tablist" aria-label={$t('workspace.title')} on:keydown={onTablistKeydown}>
        {#if !split}
          <button
            class:active={shown === 'transcript'}
            id="workspace-tab-transcript"
            data-tab="transcript"
            aria-selected={shown === 'transcript'}
            aria-controls="workspace-panel-transcript"
            tabindex={shown === 'transcript' ? 0 : -1}
            role="tab"
            on:click={() => meetingTab.set('transcript')}
          >
            {$t('workspace.transcript')}
          </button>
        {/if}
        <button
          class:active={shown === 'summary'}
          class:ready={!!$analysis}
          id="workspace-tab-summary"
          data-tab="summary"
          aria-selected={shown === 'summary'}
          aria-controls="workspace-panel-summary"
          tabindex={shown === 'summary' ? 0 : -1}
          role="tab"
          title={$analysis ? $t('workspace.summaryReady') : undefined}
          on:click={() => meetingTab.set('summary')}
        >
          {$t('workspace.summary')}
        </button>
        <button
          class:active={shown === 'questions'}
          class:ready={questionCount > 0}
          id="workspace-tab-questions"
          data-tab="questions"
          aria-selected={shown === 'questions'}
          aria-controls="workspace-panel-questions"
          tabindex={shown === 'questions' ? 0 : -1}
          role="tab"
          on:click={() => meetingTab.set('questions')}
        >
          {$t('workspace.questions')}
        </button>
        {#if interviewTab}
          <button
            class:active={shown === 'interview'}
            class:ready={interviewCount > 0}
            id="workspace-tab-interview"
            data-tab="interview"
            aria-selected={shown === 'interview'}
            aria-controls="workspace-panel-interview"
            tabindex={shown === 'interview' ? 0 : -1}
            role="tab"
            on:click={() => meetingTab.set('interview')}
          >
            {$t('interview.tab')}
          </button>
        {/if}
        <button
          class:active={shown === 'participation'}
          class:ready={participationReady}
          id="workspace-tab-participation"
          data-tab="participation"
          aria-selected={shown === 'participation'}
          aria-controls="workspace-panel-participation"
          tabindex={shown === 'participation' ? 0 : -1}
          role="tab"
          title={participationReady ? $t('workspace.participationReady') : undefined}
          on:click={() => meetingTab.set('participation')}
        >
          {$t('workspace.participation')}
        </button>
      </div>

      <div
        class="pane mount-fade transcript-pane"
        class:active={split || shown === 'transcript'}
        id="workspace-panel-transcript"
        aria-labelledby={split ? undefined : 'workspace-tab-transcript'}
        aria-label={split ? $t('workspace.transcript') : undefined}
        role={split ? 'region' : 'tabpanel'}
      >
        <TranscriptView />
      </div>
      <div class="pane mount-fade rail-pane" class:active={shown === 'summary'} id="workspace-panel-summary" aria-labelledby="workspace-tab-summary" role="tabpanel">
        <SummaryView />
      </div>
      <div class="pane mount-fade rail-pane" class:active={shown === 'questions'} id="workspace-panel-questions" aria-labelledby="workspace-tab-questions" role="tabpanel">
        <QuestionsView />
      </div>
      {#if interviewTab}
        <div class="pane mount-fade rail-pane interview-pane" class:active={shown === 'interview'} id="workspace-panel-interview" aria-labelledby="workspace-tab-interview" role="tabpanel">
          <InterviewPanel readonly />
        </div>
      {/if}
      <div class="pane mount-fade rail-pane" class:active={shown === 'participation'} id="workspace-panel-participation" aria-labelledby="workspace-tab-participation" role="tabpanel">
        <ParticipationView />
      </div>
    </div>
  </div>
  <AudioPlayer />
</section>

<style>
  .workspace {
    flex: 1;
    min-width: 0;
    min-height: 0;
    padding: 18px;
    display: flex;
    flex-direction: column;
    /* The rail's width: a third of the workspace, never cramped, never so
       wide that the transcript loses its reading column. */
    --rail-width: clamp(330px, 36%, 500px);
    /* One header height for both cards: the transcript toolbar and the
       rail's tab strip share it, so their hairlines run as one line. */
    --pane-head: 52px;
    --pane-line: color-mix(in srgb, var(--border) 70%, transparent);
  }
  .body { flex: 1; min-height: 0; display: flex; flex-direction: column; }
  .tabs { display: flex; gap: 2px; margin: 0; position: relative; z-index: 1;
    flex: 0 0 auto; min-height: var(--pane-head); padding: 0 8px;
    border-bottom: 1px solid var(--pane-line);
    /* Long localized tab labels: the strip scrolls horizontally in narrow
       windows instead of clipping. Deliberately NOT flex-wrap: the header
       keeps one height so its hairline lines up with the transcript's. */
    overflow-x: auto; overflow-y: hidden; scrollbar-width: thin; }
  .tabs button {
    position: relative;
    align-self: stretch;
    padding: 0 12px;
    display: inline-flex;
    align-items: center;
    gap: 7px;
    border: 0;
    border-radius: 0;
    background: transparent;
    color: var(--text-dim);
    font-size: var(--font-size-body);
    font-weight: var(--font-weight-semibold);
    white-space: nowrap;
    transition: color var(--dur-fast) ease, box-shadow var(--dur-fast) ease;
  }
  .tabs button:hover { color: var(--text); }
  .tabs button:active:not(.active) { color: var(--accent-ink); }
  /* The open tab is underlined with the lamp: one quiet mark, no plates. */
  .tabs button.active { color: var(--text); box-shadow: inset 0 -2px 0 var(--accent); }
  .tabs button:focus-visible { outline-offset: -4px; border-radius: var(--radius-sm); }
  /* Readiness is a small dot beside the label: drawn out of flow, so an
     arriving analysis never widens its tab or shifts the row. */
  .tabs button.ready::after {
    content: ''; position: absolute; top: calc(50% - 10px); right: 4px;
    width: 6px; height: 6px; border-radius: var(--radius-full);
    background: var(--success-text);
  }
  .panel { flex: 1; min-height: 0; overflow: hidden; display: flex; flex-direction: column; }
  .pane { display: none; width: 100%; min-height: 0; }
  .pane.active { display: flex; flex: 1 1 auto; }
  /* Read-only interview history reads like the Questions view: padded pane,
     the panel's own body scroller owns overflow. */
  .interview-pane.active { padding: 18px 18px 12px; overflow-y: auto; }

  /* Split canvas: transcript on the left through the full height, the tab
     strip and its panes in the rail on the right. The panel dissolves into
     the grid (display: contents) so the same mounted panes are placed by
     CSS alone; the strip and the open pane draw one rail card between them. */
  .body.split {
    display: grid;
    grid-template-columns: minmax(0, 1fr) var(--rail-width);
    grid-template-rows: auto minmax(0, 1fr);
    column-gap: 16px;
  }
  .split .panel { display: contents; }
  .split .tabs {
    grid-column: 2; grid-row: 1;
    min-height: calc(var(--pane-head) + 1px);
    border: 1px solid var(--border); border-bottom-color: var(--pane-line);
    border-radius: var(--radius-lg) var(--radius-lg) 0 0;
    background: var(--bg-elev);
  }
  .split .transcript-pane {
    grid-column: 1; grid-row: 1 / span 2;
    border: 1px solid var(--border); border-radius: var(--radius-lg);
    background: var(--bg-elev); overflow: hidden;
  }
  .split .rail-pane {
    grid-column: 2; grid-row: 2;
    border: 1px solid var(--border); border-top: 0;
    border-radius: 0 0 var(--radius-lg) var(--radius-lg);
    background: var(--bg-elev); overflow: hidden;
  }
</style>

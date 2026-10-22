<script>
  import { CheckCircle2, X } from 'lucide-svelte';
  import { t } from '../lib/i18n.svelte.js';
  import {
    analysisState, analysisJobRunning, analysisProgress,
    questionState, questionJobRunning, questionProgress, questionAnswerSeen,
    meetingTab, view,
  } from '../lib/store.js';
  import { cancelAnalysis, cancelQuestion } from '../lib/recorder.js';

  // Background generation chips shared by the right sidebar and History
  // (where the sidebar is hidden). A running job is always narrated either by
  // its tab's own progress card or by this chip — and the chip always offers
  // Cancel, so a job for another meeting, one that outlived a recording
  // start, or one running while History is open stays stoppable (BUG-038).
  export let placement = 'sidebar';

  $: analyzing = $analysisState === 'running';
  $: asking = $questionState === 'running';
  // Leaving through the nav (recorder/history) keeps meetingTab pointing at
  // the tab, which must not count as "watching it".
  $: onQuestionsTab = $view === 'transcript' && $meetingTab === 'questions';
  $: onSummaryTab = $view === 'transcript' && $meetingTab === 'summary';
  $: if (onQuestionsTab && $questionState === 'ready') {
    questionAnswerSeen.set(true);
  }
  $: questionReadyAway = $questionState === 'ready' && !$questionAnswerSeen
    && !onQuestionsTab;
  // `load_meeting` re-points the workspace states at the opened meeting, so
  // a tab's own card covers the chip only while that tab tracks the run; a
  // job for another meeting keeps its chip even on its tab.
  $: summaryCardCovers = onSummaryTab && analyzing;
  $: questionCardCovers = onQuestionsTab && asking;
  $: summaryChipVisible = (analyzing || $analysisJobRunning) && !summaryCardCovers;
  $: questionChipVisible = (asking || $questionJobRunning) && !questionCardCovers;
  // The two jobs run in parallel (separate slots), so both chips — and both
  // Cancels — can be visible at once. Each reads its own job's progress; a
  // single-request job (total <= 1) has no meaningful percent.
  $: summaryPct = pctOf($analysisProgress);
  $: questionPct = pctOf($questionProgress);
  $: anyChip = summaryChipVisible || questionChipVisible || questionReadyAway;
  function pctOf([done, total]) {
    return total > 1 ? Math.min(100, Math.round((done / total) * 100)) : null;
  }

  function openQuestions() {
    questionAnswerSeen.set(true);
    meetingTab.set('questions');
    view.set('transcript');
  }
</script>

{#if anyChip}
<div class="background-jobs" class:in-header={placement === 'header'}>
{#if summaryChipVisible}
  <div class="hint background-job mount-fade" data-job="summary">
    <span class="bg-copy">
      <span class="bg-text">{$t('rightbar.analysisInSummary')} {#if summaryPct !== null}· {summaryPct}%{/if}</span>
      <!-- The bar is the chip's only processing signal: determinate when a
           ratio is known, the shared indeterminate shimmer otherwise. -->
      <span class="progress bg-meter" class:indeterminate={summaryPct === null} role="progressbar" aria-label={$t('status.analyzing')} aria-valuemin="0" aria-valuemax="100" aria-valuenow={summaryPct ?? undefined}><span class="progress-fill" style="width: {summaryPct ?? 0}%"></span></span>
    </span>
    <button class="btn btn-icon danger bg-cancel" type="button" on:click={cancelAnalysis}
      aria-label={$t('rightbar.cancelSummary')} title={$t('rightbar.cancelSummary')}><X size={14} /></button>
  </div>
{/if}
{#if questionChipVisible}
  <div class="hint background-job mount-fade" data-job="question">
    <span class="bg-copy">
      <span class="bg-text">{$t('rightbar.answerInQuestions')} {#if questionPct !== null}· {questionPct}%{/if}</span>
      <span class="progress bg-meter" class:indeterminate={questionPct === null} role="progressbar" aria-label={$t('status.searchingAnswer')} aria-valuemin="0" aria-valuemax="100" aria-valuenow={questionPct ?? undefined}><span class="progress-fill" style="width: {questionPct ?? 0}%"></span></span>
    </span>
    <button class="btn btn-icon danger bg-cancel" type="button" on:click={cancelQuestion}
      aria-label={$t('rightbar.cancelAnswer')} title={$t('rightbar.cancelAnswer')}><X size={14} /></button>
  </div>
{:else if questionReadyAway}
  <button class="hint background-job answer-ready mount-fade" on:click={openQuestions}>
    <CheckCircle2 size={15} />
    <span class="bg-copy">
      <span class="bg-text">{$t('rightbar.answerReady')}</span>
    </span>
  </button>
{/if}
</div>
{/if}

<style>
  /* In the sidebar the stack sits at the bottom; in the History header it is
     a compact column beside the title. */
  .background-jobs { margin-top: auto; display: flex; flex-direction: column; gap: 6px; }
  .background-jobs.in-header { margin-top: 0; width: min(320px, 46%); flex: none; }
  .background-job { padding: 9px 10px; display: flex; align-items: flex-start; gap: 7px; border: 1px solid rgba(var(--accent-rgb), 0.25); border-radius: var(--radius-sm); background: rgba(var(--accent-rgb), 0.08); }
  /* The ready announcement is a button: it invites the click that opens the
     Questions tab, so it answers hover and press like any action row. */
  button.background-job { width: 100%; font: inherit; color: inherit; text-align: left; cursor: pointer; }
  .background-job.answer-ready { border-color: rgba(var(--accent-rgb), 0.55); color: var(--accent-ink); }
  .background-job.answer-ready:hover { background: rgba(var(--accent-rgb), 0.14); }
  .background-job.answer-ready:active { background: var(--hover-pressed); }
  .background-job .bg-copy { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 5px; }
  .background-job .bg-meter { width: 100%; }
  .bg-cancel { width: 26px; height: 26px; flex: 0 0 26px; margin: -4px -5px -4px 0; }
</style>

<script>
  import { CheckCircle2, X } from 'lucide-svelte';
  import { t } from '../lib/i18n.svelte.js';
  import { questionState, questionAnswerSeen, meetingTab, view } from '../lib/store.js';
  import { backgroundJobs } from '../lib/background-jobs.js';
  import { cancelAnalysis, cancelQuestion } from '../lib/recorder.js';

  // Background generation entries inside the titlebar activity popover. The
  // visibility rules live in ``backgroundJobs`` so the pill counts exactly
  // what this list renders.
  export let onNavigate = () => {};

  $: if ($backgroundJobs.onQuestionsTab && $questionState === 'ready') {
    questionAnswerSeen.set(true);
  }
  $: summaryChipVisible = $backgroundJobs.summary;
  $: questionChipVisible = $backgroundJobs.question;
  $: questionReadyAway = $backgroundJobs.readyAway;
  $: summaryPct = $backgroundJobs.summaryPct;
  $: questionPct = $backgroundJobs.questionPct;
  $: anyChip = $backgroundJobs.count > 0;

  function openQuestions() {
    questionAnswerSeen.set(true);
    meetingTab.set('questions');
    view.set('transcript');
    onNavigate();
  }
</script>

{#if anyChip}
<div class="background-jobs">
{#if summaryChipVisible}
  <div class="hint background-job mount-fade" data-job="summary">
    <span class="bg-copy">
      <span class="bg-text">{$t('rightbar.analysisInSummary')} {#if summaryPct !== null}· {summaryPct}%{/if}</span>
      <!-- The bar is the chip's only processing signal: determinate when a
           ratio is known, the shared indeterminate shimmer otherwise. -->
      <span class="progress bg-meter" class:indeterminate={summaryPct === null} class:progress-unknown={summaryPct === null} role="progressbar" aria-label={$t('status.analyzing')} aria-valuemin="0" aria-valuemax="100" aria-valuenow={summaryPct ?? undefined}><span class="progress-fill" style="width: {summaryPct ?? 0}%"></span></span>
    </span>
    <button class="btn btn-icon danger bg-cancel" type="button" on:click={cancelAnalysis}
      aria-label={$t('rightbar.cancelSummary')} title={$t('rightbar.cancelSummary')}><X size={14} /></button>
  </div>
{/if}
{#if questionChipVisible}
  <div class="hint background-job mount-fade" data-job="question">
    <span class="bg-copy">
      <span class="bg-text">{$t('rightbar.answerInQuestions')} {#if questionPct !== null}· {questionPct}%{/if}</span>
      <span class="progress bg-meter" class:indeterminate={questionPct === null} class:progress-unknown={questionPct === null} role="progressbar" aria-label={$t('status.searchingAnswer')} aria-valuemin="0" aria-valuemax="100" aria-valuenow={questionPct ?? undefined}><span class="progress-fill" style="width: {questionPct ?? 0}%"></span></span>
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
  .background-jobs { display: flex; flex-direction: column; gap: 6px; }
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

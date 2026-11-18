<script>
import {
  recState, liveTranscript, liveUnstable,
  interviewSession, interviewEdit, interviewPending,
} from '../lib/store.js';
import { call } from '../lib/bridge.js';
import { knowledgeWarningCount } from '../lib/interview-knowledge.js';
import {
  INTERVIEW_LIMITS, INTERVIEW_DEMO_STRIP, resetManualEdit,
  askInterviewAnswer, retryInterviewAnswer, cancelInterviewAnswer,
  saveInterviewSession, latestLiveThemBlock,
} from '../lib/interview.js';
  import { displayModel } from '../lib/format.js';
  import AnswerText from './AnswerText.svelte';
  import { t, nt, msg, locale } from '../lib/i18n.svelte.js';
  import { isProviderSetupError } from '../lib/readiness.js';
  import { openProviderSettings } from '../lib/setup-path.js';

  // Interview answer panel: one-click conversation answers, optional clarification,
  // and the suggestion history. Used live on the recorder and read-only in
  // the workspace tab after Stop / history restore.
  export let readonly = false;

  // DEV-only demo strip (browser mock states). A plain boolean imported
  // from lib/interview.js — true only under `vite dev`; the production
  // bundle and Node tests both see false, so the strip never ships behavior.
  const DEMO = INTERVIEW_DEMO_STRIP;
  const DEMO_KINDS = ['empty', 'running', 'delta', 'error', 'ready', 'cancel', 'retry', 'savefail'];

  $: session = $interviewSession;
  $: knowledgeIssues = session.active ? knowledgeWarningCount(session.knowledge) : 0;
  $: capturing = $recState === 'recording' || $recState === 'paused';
  // After Stop the generation is cancelled and history is viewable: the panel
  // turns read-only even on the recorder. Only a live session accepts jobs.
  $: interactive = !readonly && session.active && capturing;
  $: running = session.state === 'running';
  $: failed = session.state === 'error';
  $: manual = $interviewEdit !== null;
  // The latest interviewer text owns readiness, including the gray live tail.
  // The optional manual
  // editor never auto-fills from speech and never gates a long automatic turn.
  $: autoQuestion = latestLiveThemBlock($liveTranscript, $liveUnstable)
    || session.question;
  $: hasSpeech = Boolean(autoQuestion.trim());
  // The optional clarification starts blank and only holds explicitly typed
  // text. Speech, snapshots, errors, and stale deltas never touch the store,
  // so a typed correction survives new lines until "Use conversation" resets.
  let editText = '';
  $: editText = $interviewEdit ?? '';
  $: overLimit = Boolean(editText.trim()) && editText.length > INTERVIEW_LIMITS.question;
  $: hasManual = Boolean(editText.trim());
  $: canAsk = interactive && !running && !$interviewPending && !overLimit && (hasSpeech || hasManual);
  // Native disclosure state: closed by default, open when restoring an
  // explicit manual edit. Closing never clears the store — only the reset
  // action returns to conversation mode.
  let manualOpen = $interviewEdit !== null;
  $: draftAnswer = session.draft?.answer || '';
  $: draftDetails = session.draft?.details || '';
  $: showResult = running ? Boolean(draftAnswer || draftDetails) : Boolean(session.state === 'ready' && (draftAnswer || draftDetails));
  $: history = Array.isArray(session.history) ? session.history : [];
  $: completedEntry = session.state === 'ready' ? history.at(-1) : null;

  function usageLabel(usage) {
    if (!usage || typeof usage.total_tokens !== 'number' || !Number.isFinite(usage.total_tokens)) return '';
    const tokens = new Intl.NumberFormat($locale).format(usage.total_tokens);
    let label = $nt('summary.token', usage.total_tokens, { tokens });
    if (typeof usage.cost_usd === 'number' && Number.isFinite(usage.cost_usd) && usage.cost_usd >= 0) {
      label += ' · $' + usage.cost_usd.toFixed(usage.cost_usd < 0.01 ? 3 : 2);
    }
    return label;
  }

  function onEditInput(event) {
    editText = event.target.value;
    interviewEdit.set(editText);
  }

  function useLatestTurn() {
    // Return to conversation mode: drop the explicit clarification and close
    // the optional editor. The textarea goes blank (never filled with an
    // automatic question) via the reactive editText; readiness still follows
    // the committed speech underneath.
    resetManualEdit();
    manualOpen = false;
  }

  async function onGetAnswer() {
    if (!canAsk) return;
    await askInterviewAnswer(editText.trim() ? editText : '');
  }

  async function onRetry() {
    if (!interactive || running || $interviewPending) return;
    // Retry reuses the frozen snapshot (same question, profile, conversation)
    // — a distinct path from a new Get answer on fresh speech.
    await retryInterviewAnswer();
  }

  function onCancel() {
    // Cancelling releases the local job without deleting history: completed
    // suggestions stay, the late answer of the cancelled task is ignored.
    cancelInterviewAnswer();
  }

  async function onRetrySave() {
    if ($interviewPending) return;
    await saveInterviewSession();
  }

  function questionKeydown(event) {
    // Enter stays a newline; Ctrl/Cmd+Enter sends (IME-safe: never while
    // composing, so Japanese/Chinese input is not hijacked mid-conversion).
    if (event.key === 'Enter' && (event.ctrlKey || event.metaKey) && !event.isComposing) {
      event.preventDefault();
      onGetAnswer();
    }
  }

  function entryAnswer(entry) {
    if (typeof entry?.answer === 'string') return entry.answer;
    if (entry?.answer && typeof entry.answer.answer === 'string') return entry.answer.answer;
    return '';
  }

  function entryDetails(entry) {
    if (typeof entry?.details === 'string') return entry.details;
    if (entry?.answer && typeof entry.answer.details === 'string') return entry.answer.details;
    return '';
  }

  function entryKey(entry, index) {
    // Backend-order index is always part of the key: history is append-only
    // so the index is stable, and duplicate or missing ids in a malformed
    // sidecar can no longer throw each_key_duplicate and break the workspace.
    return `${entry?.id || entry?.question || 'q'}@${index}`;
  }

  async function demoState(kind) {
    await call('__interview_demo', kind);
  }

  function openKnowledgePreparation() {
    window.dispatchEvent(new CustomEvent('interview-prepare', { detail: { section: 'cv' } }));
  }
</script>

<section class="interview" aria-label={$t('interview.scenario')}>
  <div class="interview-head">
    <span class="eyebrow accent">{$t('interview.scenario')}</span>
    {#if (running || failed || showResult) && session.submitted_question}
      <span class="hint job-label" title={session.submitted_question}>
        {$t('interview.submittedLabel', { question: session.submitted_question })}
      </span>
    {/if}
  </div>

  {#if knowledgeIssues}
    <div class="knowledge-warning" role="note">
      <span>{$nt('knowledge.warning', knowledgeIssues, { count: knowledgeIssues })}</span>
      <button class="btn btn-ghost btn-sm" type="button" on:click={openKnowledgePreparation}>{$t('interview.prepare')}</button>
    </div>
  {/if}

  {#if interactive}
    <div class="interview-controls">
      <p class="hint controls-hint">{$t(hasSpeech ? 'interview.transcriptHint' : 'interview.waitTranscript')}</p>
      <div class="interview-actions">
        {#if manual}
        <button
          class="btn btn-ghost btn-sm"
          type="button"
          on:click={useLatestTurn}
          disabled={!manual}
          title={$t('interview.useLatest')}
        >
          {$t('interview.useLatest')}
        </button>
        {/if}
        {#if running}
          <button class="btn btn-danger btn-sm ask-slot" type="button" on:click={onCancel}>
            {$t('interview.cancel')}
          </button>
        {:else}
          <button class="btn btn-primary btn-sm ask-slot" type="button" on:click={onGetAnswer} disabled={!canAsk}>
            {$t('interview.getAnswer')}
          </button>
        {/if}
      </div>
      <details class="manual-block" bind:open={manualOpen}>
        <summary>{$t('interview.manualQuestion')}</summary>
        <div class="field">
          <textarea
            id="interview-question"
            data-interview-question="true"
            class="question-input focus-halo"
            bind:value={editText}
            on:input={onEditInput}
            on:keydown={questionKeydown}
            rows="3"
            maxlength={INTERVIEW_LIMITS.question + 500}
            placeholder={$t('interview.questionPlaceholder')}
            aria-invalid={overLimit}
            aria-describedby={overLimit ? 'interview-question-error' : undefined}
          ></textarea>
          {#if overLimit}
            <p class="hint danger" id="interview-question-error" role="alert">{$msg({ key: 'error.interviewQuestionTooLong', params: {} })}</p>
          {:else}
            <p class="hint">{$t('interview.manualHint')}</p>
          {/if}
        </div>
      </details>
      {#if overLimit && !manualOpen}
        <p class="hint danger" role="alert">{$msg({ key: 'error.interviewQuestionTooLong', params: {} })}</p>
      {/if}
      {#if running && !draftAnswer && !draftDetails}
        <div class="hint drafting" role="status">
          <span class="typing" aria-hidden="true"><span></span><span></span><span></span></span>
          {$t('interview.asking')}
        </div>
      {/if}
    </div>
  {/if}

  <div class="interview-body">
    {#if showResult}
      <article class="answer-card panel" aria-live="off">
        <div class="eyebrow accent">{$t('interview.answerLabel')}</div>
        {#if draftAnswer}
          <div class="answer-main"><AnswerText text={draftAnswer} /></div>
        {/if}
        {#if draftDetails}
          <details class="answer-details">
            <summary>{$t('interview.detailsLabel')}</summary>
            <div class="details-text"><AnswerText text={draftDetails} /></div>
          </details>
        {/if}
        {#if completedEntry}
          <p class="hint history-model">
            {$t('interview.historyModel', { model: displayModel(completedEntry.model_name, completedEntry.model, $t, 'questions.notFound') })}
            {#if usageLabel(completedEntry.usage)} · {usageLabel(completedEntry.usage)}{/if}
          </p>
        {/if}
      </article>
    {/if}

    {#if failed}
      <div class="notice danger interview-error" role="alert">
        <div>
          <strong>{$t('interview.errorTitle')}</strong>
          <span>{$msg(session.error)}</span>
        </div>
        <div class="error-actions">
          {#if interactive && isProviderSetupError(session.error?.key)}
            <button class="btn btn-ghost btn-sm" type="button" on:click={() => openProviderSettings(session.error.key)}>
              {$t('keys.enterKey')}
            </button>
          {/if}
          {#if interactive}
            <button class="btn btn-ghost btn-sm" type="button" on:click={onRetry} disabled={running || $interviewPending}>
              {$t('interview.retry')}
            </button>
          {/if}
        </div>
      </div>
    {/if}

    {#if session.save_error}
      <div class="notice warn interview-error" role="alert">
        <div>
          <strong>{$t('interview.saveErrorTitle')}</strong>
          <span>{$msg(session.save_error)}</span>
        </div>
        <div class="error-actions">
          <button class="btn btn-ghost btn-sm" type="button" on:click={onRetrySave} disabled={$interviewPending}>
            {$t('interview.retrySave')}
          </button>
        </div>
      </div>
    {/if}

    {#if history.length}
      <div class="history-block">
        <div class="eyebrow">{$t('interview.historyTitle')}</div>
        <ul class="history-list">
          {#each history as entry, index (entryKey(entry, index))}
            <li>
              <details class="history-item panel">
                <summary class="history-question">{entry.resolved_question || entry.question || ''}</summary>
                <div class="history-body">
                  {#if entryAnswer(entry)}
                    <div class="history-answer"><AnswerText text={entryAnswer(entry)} /></div>
                  {/if}
                  {#if entryDetails(entry)}
                    <details class="answer-details">
                      <summary>{$t('interview.detailsLabel')}</summary>
                      <div class="details-text"><AnswerText text={entryDetails(entry)} /></div>
                    </details>
                  {/if}
                  <p class="hint history-model">
                    {$t('interview.historyModel', {
                      model: displayModel(entry.model_name, entry.model, $t, 'questions.notFound'),
                    })}
                    {#if usageLabel(entry.usage)} · {usageLabel(entry.usage)}{/if}
                  </p>
                </div>
              </details>
            </li>
          {/each}
        </ul>
      </div>
    {:else if !interactive && !showResult && !failed}
      <p class="hint">{$t(readonly ? 'interview.readonlyHint' : 'interview.emptyHistory')}</p>
    {/if}

    {#if !interactive && session.active}
      <p class="hint frozen">{$t('interview.frozenNote')}</p>
    {/if}

    {#if DEMO}
      <div class="demo-strip" aria-label={$t('interview.demoTitle')}>
        <span class="hint">{$t('interview.demoTitle')}</span>
        <div class="demo-buttons">
          {#each DEMO_KINDS as kind}
            <button class="btn btn-ghost btn-sm" type="button" on:click={() => demoState(kind)}>
              {kind}
            </button>
          {/each}
        </div>
      </div>
    {/if}
  </div>
</section>

<style>
  .knowledge-warning { display: flex; align-items: center; flex-wrap: wrap; gap: 6px 10px; flex: 0 0 auto; padding: 7px 12px; border-bottom: 1px solid var(--border); color: var(--text-dim); font-size: var(--font-size-caption); }
  .knowledge-warning span { flex: 1; }
  .interview {
    width: 100%;
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: 10px;
    min-height: 0;
  }
  .interview-head {
    flex: 0 0 auto;
    display: flex;
    align-items: baseline;
    gap: 10px;
    padding: 9px 2px;
  }
  .job-label {
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  /* Primary controls stay outside the scroller: the hint plus Get/Cancel and
     the optional clarification never scroll away while answers and history
     do. Both the head and the controls are nonshrinking; only the body
     scrolls once the bounded interview-live-row grid limits the panel. */
  .interview-controls {
    flex: 0 0 auto;
    display: flex;
    flex-direction: column;
    gap: 10px;
    padding: 12px;
    border: 1px solid var(--border);
    border-radius: var(--radius-md);
    background: var(--card-bg);
  }
  .controls-hint { margin: 0; }
  .manual-block summary {
    cursor: pointer;
    color: var(--accent-ink);
    font-size: var(--font-size-control);
    font-weight: var(--font-weight-semibold);
  }
  .manual-block summary:focus-visible {
    outline: 2px solid var(--accent);
    outline-offset: 2px;
    border-radius: var(--radius-sm);
  }
  .manual-block .field { margin-top: 8px; }
  /* The body owns its scroll: streaming drafts update text in place and never
     steal the user's scroll or selection. It takes the remaining panel height
     (the head and controls never shrink) and scrolls internally once the
     bounded interview-live-row grid limits the panel. */
  .interview-body {
    flex: 1 1 auto;
    min-height: 0;
    overflow-y: auto;
    display: flex;
    flex-direction: column;
    gap: 10px;
    padding: 12px;
    border: 1px solid var(--border);
    border-radius: var(--radius-md);
    background: var(--card-bg);
    user-select: text;
    -webkit-user-select: text;
  }
  .field { display: flex; flex-direction: column; gap: 6px; }
  .question-input {
    width: 100%;
    box-sizing: border-box;
    min-height: 58px;
    max-height: 130px;
    resize: none;
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    background: var(--bg-elev-2);
    color: var(--text);
    font: inherit;
    font-size: var(--font-size-body);
    line-height: var(--line-height-body);
    padding: 8px 10px;
  }
  .question-input[aria-invalid="true"] { border-color: var(--danger-border); }
  .interview-actions {
    display: flex;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
  }
  /* One stable primary slot: Get answer and Cancel share the same geometry
     so the row never shifts when the job starts. */
  .ask-slot { min-width: 132px; }
  .drafting { display: flex; align-items: center; gap: 8px; }
  .typing { display: inline-flex; gap: 3px; }
  .typing span {
    width: 5px; height: 5px; border-radius: var(--radius-full);
    background: var(--text-dim);
    animation: blink 1.1s infinite ease-in-out;
  }
  .typing span:nth-child(2) { animation-delay: 0.18s; }
  .typing span:nth-child(3) { animation-delay: 0.36s; }
  @keyframes blink { 0%, 100% { opacity: 0.25; } 50% { opacity: 1; } }
  /* The suggestion is the moment: first-person text at the subheading step
     (bold key phrases, bullet lines), details one disclosure below. */
  .answer-card { padding: 12px; }
  .answer-main {
    margin: 6px 0 0;
    overflow-wrap: anywhere;
    font-size: var(--font-size-subheading);
    letter-spacing: var(--tracking-head);
    line-height: var(--line-height-body);
  }
  .answer-details { margin-top: 8px; }
  .answer-details summary {
    cursor: pointer;
    color: var(--accent-ink);
    font-size: var(--font-size-control);
    font-weight: var(--font-weight-semibold);
  }
  .answer-details summary:focus-visible {
    outline: 2px solid var(--accent);
    outline-offset: 2px;
    border-radius: var(--radius-sm);
  }
  .details-text {
    margin: 6px 0 0;
    overflow-wrap: anywhere;
    font-size: var(--font-size-body);
    line-height: var(--line-height-body);
  }
  .interview-error {
    padding: 10px 11px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    flex-wrap: wrap;
    gap: 10px;
    font-size: var(--font-size-control);
    overflow-wrap: anywhere;
  }
  .interview-error div { min-width: 0; flex: 1 1 180px; display: flex; flex-direction: column; gap: 2px; }
  .error-actions { display: flex; gap: 8px; flex: 0 0 auto; }
  .history-block { display: flex; flex-direction: column; gap: 6px; min-height: 0; }
  .history-list {
    margin: 0;
    padding: 0;
    list-style: none;
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  .history-item { padding: 0; }
  .history-question {
    cursor: pointer;
    padding: 8px 10px;
    font-size: var(--font-size-control);
    font-weight: var(--font-weight-semibold);
    overflow-wrap: anywhere;
  }
  .history-question:focus-visible {
    outline: 2px solid var(--accent);
    outline-offset: -2px;
    border-radius: var(--radius-sm);
  }
  .history-body { padding: 0 10px 10px; display: flex; flex-direction: column; }
  .history-answer {
    margin: 0;
    overflow-wrap: anywhere;
    font-size: var(--font-size-body);
    line-height: var(--line-height-body);
  }
  .history-model { margin: 8px 0 0; }
  .frozen { margin: 0; }
  .demo-strip {
    border-top: 1px dashed var(--border);
    padding-top: 8px;
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  .demo-buttons { display: flex; flex-wrap: wrap; gap: 6px; }
  @media (prefers-reduced-motion: reduce) {
    .typing span { animation: none; opacity: 0.7; }
  }
  :global(.motion-off) .typing span { animation: none; opacity: 0.7; }
</style>

<script>
  import { onDestroy } from 'svelte';
  import { ArrowUp, Clock3, MessageCircle } from 'lucide-svelte';
  import {
    questionState, questionError, questionProgress, questionHistory, questionCompletion,
    questionDraft, transcriptDraft, settings, themName, currentMeeting, keyPresence, resultsOnOldText,
  } from '../lib/store.js';
  import { providerHasKey } from '../lib/readiness.js';
  import ProviderKeyPrompt from './ProviderKeyPrompt.svelte';
  import { speakerLabel } from '../lib/speaker.js';
  import { askQuestion, cancelQuestion } from '../lib/recorder.js';
  import { goToTranscript, itemTimestamp } from '../lib/meeting.js';
  import { momentHover } from '../lib/audio.js';
  import { timestampSeconds } from '../lib/format.js';
  import { t, msg } from '../lib/i18n.svelte.js';
  import { displayModel } from '../lib/format.js';
  import EmptyState from './EmptyState.svelte';
  import Expandable from './Expandable.svelte';
  import QuestionProgress from './QuestionProgress.svelte';

  const suggestionKeys = [
    'questions.sugDecisions',
    'questions.sugTasks',
    'questions.sugDeadlines',
  ];

  let questionText = '';
  let lastSubmitted = '';
  let questionInput;
  let loadingRow;
  let showSubmitted = false;

  $: asking = $questionState === 'running';
  // The finished entry may arrive a poll before the state leaves 'running':
  // the pending card yields to it at once so the answer is never shown twice.
  $: pending = asking && !$questionCompletion;
  $: streaming = $questionDraft !== '';
  // Keyboard focus on the search scene's Cancel survives the swap to the
  // streamed card: the removed button would otherwise drop focus to <body>.
  let pendingFocus = false;
  let streamCancel;
  $: if (!pending) pendingFocus = false;
  $: if (streamCancel && pendingFocus && (!document.activeElement || document.activeElement === document.body)) streamCancel.focus();
  let completedItem = null;
  let completedStreamed = false;
  let completionTimer;
  $: revealAnswer($questionCompletion, $questionState, $currentMeeting?.stem);
  $: revealRequest(asking, loadingRow, showSubmitted);
  function revealRequest(running, row, requested) {
    if (!running || !row || !requested) return;
    showSubmitted = false;
    // Only a user's new submission reveals its card; progress never scrolls
    // someone away from earlier answers they chose to read.
    queueMicrotask(() => { if (row.isConnected) row.scrollIntoView?.({ block: 'nearest', behavior: 'auto' }); });
  }
  function revealAnswer(marker, state, stem) {
    clearTimeout(completionTimer);
    const remaining = marker ? marker.at + 2000 - Date.now() : 0;
    completedItem = state === 'ready' && marker?.stem === stem && remaining > 0
      && !marker.entry.answer?.not_found ? marker.entry : null;
    completedStreamed = !!(completedItem && marker.streamed);
    // Wall-clock expiry consumes hidden/off completions as well as visible ones.
    if (completedItem) completionTimer = setTimeout(() => { completedItem = null; }, remaining);
  }
  onDestroy(() => { clearTimeout(completionTimer); momentHover.set(null); });
  function settleAnswer(item) {
    // Keyboard interaction makes the source fully visible and stationary.
    if (item === completedItem) questionCompletion.set(null);
  }
  $: recents = ($settings.recent_questions || []).filter(
    (q) => typeof q === 'string' && q.trim()
  );

  async function submitQuestion(value = questionText) {
    const clean = value.trim();
    if (!clean || asking || $transcriptDraft) return;
    lastSubmitted = clean;
    showSubmitted = true;
    if (await askQuestion(clean)) questionText = '';
    else showSubmitted = false;
  }

  function questionKeydown(event) {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault();
      submitQuestion();
    }
  }

  function useSuggestion(value) {
    questionText = value;
    questionInput?.focus();
  }
</script>

<section class="questions-view">
  {#if $resultsOnOldText}
    <!-- Improve is replacing the text (TRN-007). -->
    <p class="notice warn old-text-note" role="status">{$t('improve.resultsOnOldText')}</p>
  {/if}
  <div class="conversation">
    <Expandable open={$questionHistory.length === 0 && !asking && !$questionError} stretch>
      <EmptyState fill title={$t('questions.welcome')} description={$t($transcriptDraft ? 'questions.draftDesc' : 'questions.welcomeDesc')}>
        {#if !providerHasKey($settings.analysis_provider, $keyPresence, $settings) && !$transcriptDraft}
          <ProviderKeyPrompt provider={$settings.analysis_provider} purpose={$t('keys.forQuestions')} />
        {/if}
        <div class="suggestions">
          {#if recents.length}
            <div class="suggestions-head">{$t('questions.recentLabel')}</div>
            {#each recents as recent}
              <button class="btn btn-ghost recent" on:click={() => useSuggestion(recent)} disabled={$transcriptDraft} title={recent}>
                <Clock3 size={12} /><span class="recent-text">{recent}</span>
              </button>
            {/each}
          {:else}
            {#each suggestionKeys as suggestionKey}
              <button class="btn btn-ghost" on:click={() => useSuggestion($t(suggestionKey))} disabled={$transcriptDraft}>{$t(suggestionKey)}</button>
            {/each}
          {/if}
        </div>
      </EmptyState>
    </Expandable>

    {#each $questionHistory as item}
      <article class="exchange">
        <div class="user-row"><div class="user-bubble">{item.question}</div></div>
        <div class="assistant-row">
          <div class="assistant-mark"><MessageCircle size={15} /></div>
          <div class="answer-card panel" class:fresh={item === completedItem && !completedStreamed} class:settled={item === completedItem && completedStreamed} class:not-found={item.answer.not_found}>
            {#if item.draft}<span class="draft-badge">{$t('questions.draftBadge')}</span>{/if}
            {#if $resultsOnOldText}<span class="draft-badge old-text">{$t('improve.previousTextBadge')}</span>{/if}
            <div class="eyebrow accent answer-label">{$t('questions.answerLabel')}</div>
            <div class="answer-text">{item.answer.answer}</div>
            {#if item.answer.evidence?.length}
              <div class="evidence">
                <div class="evidence-title">{$t('questions.evidenceTitle')}</div>
                {#each item.answer.evidence as source}
                  <button class="source" on:focus={() => settleAnswer(item)} on:click={() => goToTranscript(source)} on:mouseenter={() => momentHover.set(timestampSeconds(itemTimestamp(source)))} on:mouseleave={() => momentHover.set(null)} title={$t('common.openInTranscript')}>
                    <span class="source-time"><Clock3 size={12} />{itemTimestamp(source)}</span>
                    <span class="source-text">{#if source.speaker}<strong>{speakerLabel(source, $settings.me_name, $themName)}:</strong>{/if} «{source.excerpt}»</span>
                  </button>
                {/each}
              </div>
            {/if}
            <div class="hint model">{$t('questions.model', {
              model: displayModel(item.answer.model_name, item.answer.model, $t, 'questions.notFound'),
              parts: item.answer.parts,
            })}</div>
          </div>
        </div>
      </article>
    {/each}

    {#if pending}
      <div class="pending-exchange" class:exchange={streaming && lastSubmitted} on:focusin={() => { pendingFocus = true; }} on:focusout={(event) => { if (event.relatedTarget) pendingFocus = false; }}>
        {#if streaming && lastSubmitted}<div class="user-row"><div class="user-bubble">{lastSubmitted}</div></div>{/if}
        <div class="assistant-row loading-answer" bind:this={loadingRow}>
          <div class="assistant-mark"><MessageCircle size={15} /></div>
          <div class="answer-card panel" class:streaming-card={streaming}>
            {#if streaming}
              <!-- Streamed preview: deliberately not a live region, so a
                   screen reader is not flooded; the finished answer is
                   announced once ("Answer ready"). Evidence and the final
                   wording arrive with question_done. -->
              <div class="stream-head">
                <div class="eyebrow accent answer-label">{$t('questions.answerLabel')}</div>
                <span class="writing-mark">{$t('questions.writing')}</span>
              </div>
              <div class="answer-text" aria-busy="true">{$questionDraft}</div>
              <div class="stream-foot">
                <button type="button" class="btn btn-ghost btn-sm cancel-stream" bind:this={streamCancel} on:click={cancelQuestion}>{$t('questions.cancel')}</button>
              </div>
            {:else}
              <QuestionProgress progress={$questionProgress} onCancel={cancelQuestion} />
            {/if}
          </div>
        </div>
      </div>
    {/if}

    <Expandable open={!!$questionError}>
      <div class="question-error notice danger">
        <div><strong>{$t('questions.failed')}</strong><span>{$msg($questionError)}</span></div>
        {#if lastSubmitted}<button class="btn btn-ghost btn-sm" on:click={() => submitQuestion(lastSubmitted)} disabled={asking}>{$t('questions.retry')}</button>{/if}
      </div>
    </Expandable>
  </div>

  <footer class="composer-wrap">
    <div class="composer focus-halo">
      <textarea
        bind:this={questionInput}
        bind:value={questionText}
        on:keydown={questionKeydown}
        maxlength="2000"
        rows="2"
        placeholder={$t('questions.placeholder')}
        aria-label={$t('questions.placeholder')}
        disabled={asking || $transcriptDraft}
      ></textarea>
      <button class="btn btn-primary send" on:click={() => submitQuestion()} disabled={asking || $transcriptDraft || !questionText.trim()} aria-label={$t('questions.send')}><ArrowUp size={18} /></button>
    </div>
    <div class="hint questions-hint">{$t($transcriptDraft ? 'questions.draftHint' : 'questions.hint')}</div>
  </footer>
</section>

<style>
  .questions-view { flex: 1; min-width: 0; min-height: 0; padding: 18px 18px 12px; display: flex; flex-direction: column; }
  .conversation { flex: 1; min-height: 0; margin: 0 -3px 0; padding: 0 10px 10px 3px; overflow-y: auto; user-select: text; }
  .suggestions { max-width: 620px; margin-top: 18px; display: flex; justify-content: center; align-items: center; gap: 7px; flex-wrap: wrap; }
  .suggestions-head { flex-basis: 100%; color: var(--text-dim); font-size: var(--font-size-caption); font-weight: var(--font-weight-semibold); }
  .suggestions button { padding: 8px 11px; color: var(--text-dim); }
  .suggestions button:hover { color: var(--text); }
  .suggestions button:active { color: var(--accent-ink); }
  .recent { display: inline-flex; align-items: center; gap: 6px; }
  .recent-text { max-width: 380px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .exchange { margin-bottom: 17px; }
  .user-row { display: flex; justify-content: flex-end; }
  .user-bubble { max-width: min(620px, 82%); padding: 9px 12px; overflow-wrap: anywhere; border-radius: var(--radius-md) var(--radius-md) 3px var(--radius-md); background: var(--accent); color: var(--on-accent); font-size: var(--font-size-body); line-height: var(--line-height-body); }
  .assistant-row { max-width: min(720px, 92%); margin-top: 9px; display: flex; align-items: flex-start; gap: 8px; }
  .assistant-mark { width: 28px; height: 28px; flex: 0 0 28px; display: grid; place-items: center; border-radius: var(--radius-sm); background: rgba(var(--accent-rgb), 0.14); color: var(--accent-ink); }
  .answer-card { min-width: 0; flex: 1; padding: 12px; border-radius: var(--radius-sm) 12px 12px 12px; }
  .answer-card.not-found .answer-text { color: var(--text-dim); }
  .answer-card.fresh { position: relative; transform-origin: 20% 0; animation: answer-unfold 1800ms cubic-bezier(0.22, 0.68, 0.26, 1) both; }
  .answer-card.fresh::before { content: ''; position: absolute; top: -1px; left: 12px; right: 12px; height: 2px; background: var(--accent-ink); transform-origin: left; pointer-events: none; animation: answer-streak 1200ms ease-out both; }
  .fresh .answer-text { animation: answer-text-arrive 950ms cubic-bezier(0.22, 0.68, 0.26, 1) both; }
  .fresh .evidence { animation: answer-text-arrive 950ms cubic-bezier(0.22, 0.68, 0.26, 1) 240ms both; }
  .fresh .model { animation: answer-text-arrive 950ms cubic-bezier(0.22, 0.68, 0.26, 1) 420ms both; }
  /* A streamed answer is already on screen: only what is new (evidence and
     the model line) eases in under the unchanged text. */
  .settled .evidence { animation: answer-text-arrive 700ms cubic-bezier(0.22, 0.68, 0.26, 1) both; }
  .settled .model { animation: answer-text-arrive 700ms cubic-bezier(0.22, 0.68, 0.26, 1) 160ms both; }
  .stream-head { display: flex; align-items: baseline; justify-content: space-between; gap: 10px; flex-wrap: wrap; }
  .writing-mark { color: var(--text-dim); font-size: var(--font-size-caption); animation: writing-pulse 1.6s ease-in-out infinite; }
  .stream-foot { margin-top: 9px; display: flex; justify-content: flex-end; }
  .cancel-stream { color: var(--text-dim); }
  .cancel-stream:hover { color: var(--text); }
  @keyframes writing-pulse { 0%, 100% { opacity: 0.55; } 50% { opacity: 1; } }
  @keyframes answer-unfold { from { opacity: 0.2; transform: perspective(900px) rotateX(-10deg) translateY(22px) scale(0.96); } to { opacity: 1; transform: perspective(900px) rotateX(0) translateY(0) scale(1); } }
  @keyframes answer-text-arrive { from { opacity: 0; transform: translateY(10px); clip-path: inset(0 0 100% 0); } to { opacity: 1; transform: translateY(0); clip-path: inset(0); } }
  @keyframes answer-streak { 0% { opacity: 0; transform: scaleX(0); } 30% { opacity: 0.75; } 80% { transform: scaleX(1); } 100% { opacity: 0; transform: scaleX(1); } }
  @media (prefers-reduced-motion: reduce) {
    .answer-card.fresh, .fresh .answer-text, .fresh .evidence, .fresh .model { animation: none !important; }
    .answer-card.fresh::before { display: none; }
    .settled .evidence, .settled .model, .writing-mark { animation: none !important; }
  }
  :global(.motion-off) .answer-card.fresh, :global(.motion-off) .fresh .answer-text, :global(.motion-off) .fresh .evidence, :global(.motion-off) .fresh .model { animation: none !important; }
  :global(.motion-off) .settled .evidence, :global(.motion-off) .settled .model, :global(.motion-off) .writing-mark { animation: none !important; }
  :global(.motion-off) .answer-card.fresh::before { display: none; }
  .old-text-note { margin: 0 0 10px; }
  .draft-badge { display: inline-block; margin-bottom: 6px; padding: 3px 8px; border: 1px solid rgba(var(--accent-rgb), 0.4); border-radius: var(--radius-full); color: var(--accent-ink); background: rgba(var(--accent-rgb), 0.1); font-size: var(--font-size-micro); font-weight: var(--font-weight-semibold); }
  .draft-badge.old-text { border-color: color-mix(in srgb, var(--warning-text) 45%, transparent); color: var(--warning-text); background: color-mix(in srgb, var(--warning-text) 12%, transparent); }
  .answer-text { margin-top: 6px; white-space: pre-wrap; overflow-wrap: anywhere; font-size: var(--font-size-body); line-height: var(--line-height-body); }
  .evidence { margin-top: 11px; padding-top: 10px; border-top: 1px solid var(--border); }
  .evidence-title { margin-bottom: 6px; color: var(--text-dim); font-size: var(--font-size-caption); font-weight: var(--font-weight-semibold); }
  .source { width: 100%; margin-top: 5px; padding: 7px 8px; display: flex; align-items: flex-start; gap: 8px; border: 1px solid transparent; border-radius: var(--radius-sm); background: var(--surface-subtle); color: var(--text); text-align: left; }
  .source:hover { border-color: var(--accent-border-soft); background: rgba(var(--accent-rgb), 0.08); }
  .source:active { background: rgba(var(--accent-rgb), 0.16); }
  .source-time { flex: 0 0 auto; display: inline-flex; align-items: center; gap: 4px; color: var(--accent-ink); font-size: var(--font-size-caption); font-variant-numeric: tabular-nums; }
  .source-text { min-width: 0; color: var(--text-dim); font-size: var(--font-size-control); line-height: var(--line-height-body); }
  .source-text strong { color: var(--text); }
  .model { margin-top: 9px; }
  .question-error { margin: 10px 0; padding: 10px 11px; display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 12px; font-size: var(--font-size-control); overflow-wrap: anywhere; }
  .question-error div { min-width: 0; flex: 1 1 180px; display: flex; flex-direction: column; gap: 2px; }
  .question-error button { padding: 7px 9px; }
  .composer-wrap { flex: 0 0 auto; padding-top: 11px; border-top: 1px solid var(--border); }
  .composer { display: flex; align-items: flex-end; gap: 8px; padding: 7px 7px 7px 11px; border: 1px solid var(--border); border-radius: var(--radius-md); background: var(--bg-elev-2); }
  .composer textarea { min-height: 38px; max-height: 110px; flex: 1; resize: none; border: none; outline: none; background: transparent; color: var(--text); font: inherit; font-size: var(--font-size-body); line-height: var(--line-height-body); }
  .send { width: 34px; height: 34px; flex: 0 0 34px; display: grid; place-items: center; }
  .send:disabled { opacity: 0.42; cursor: default; }
  .questions-hint { margin-top: 5px; text-align: right; }
</style>

<script>
  import { ArrowUp, Clock3, MessageCircle } from 'lucide-svelte';
  import {
    questionState, questionError, questionProgress, questionHistory,
    transcriptDraft, settings, themName,
  } from '../lib/store.js';
  import { speakerLabel } from '../lib/speaker.js';
  import { askQuestion, cancelQuestion } from '../lib/recorder.js';
  import { goToTranscript, itemTimestamp } from '../lib/meeting.js';
  import { t, msg } from '../lib/i18n.svelte.js';
  import { displayModel } from '../lib/format.js';
  import EmptyState from './EmptyState.svelte';
  import Expandable from './Expandable.svelte';

  const suggestionKeys = [
    'questions.sugDecisions',
    'questions.sugTasks',
    'questions.sugDeadlines',
  ];

  let questionText = '';
  let lastSubmitted = '';
  let questionInput;

  $: asking = $questionState === 'running';
  $: recents = ($settings.recent_questions || []).filter(
    (q) => typeof q === 'string' && q.trim()
  );

  async function submitQuestion(value = questionText) {
    const clean = value.trim();
    if (!clean || asking || $transcriptDraft) return;
    lastSubmitted = clean;
    if (await askQuestion(clean)) questionText = '';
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
  <div class="conversation">
    <Expandable open={$questionHistory.length === 0 && !asking && !$questionError} stretch>
      <EmptyState fill title={$t('questions.welcome')} description={$t($transcriptDraft ? 'questions.draftDesc' : 'questions.welcomeDesc')}>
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
          <div class="answer-card panel mount-fade" class:not-found={item.answer.not_found}>
            {#if item.draft}<span class="draft-badge">{$t('questions.draftBadge')}</span>{/if}
            <div class="eyebrow accent answer-label">{$t('questions.answerLabel')}</div>
            <div class="answer-text">{item.answer.answer}</div>
            {#if item.answer.evidence?.length}
              <div class="evidence">
                <div class="evidence-title">{$t('questions.evidenceTitle')}</div>
                {#each item.answer.evidence as source}
                  <button class="source" on:click={() => goToTranscript(source)} title={$t('common.openInTranscript')}>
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

    {#if asking}
      <div class="assistant-row loading-answer">
        <div class="assistant-mark"><MessageCircle size={15} /></div>
        <div class="answer-card panel">
          <div class="eyebrow accent answer-label">{$t('questions.searching')}</div>
          <div class="typing"><span></span><span></span><span></span></div>
          {#if $questionProgress[1] > 0}<div class="question-progress" role="progressbar" aria-label={$t('questions.searching')} aria-valuemin="0" aria-valuemax={$questionProgress[1]} aria-valuenow={Math.min($questionProgress[1], Math.max(0, $questionProgress[0]))}>{$t('questions.processed', { done: $questionProgress[0], total: $questionProgress[1] })}</div>{/if}
          <button class="btn btn-danger btn-sm cancel-question" on:click={cancelQuestion} title={$t('questions.cancel')}>{$t('questions.cancel')}</button>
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
  .user-bubble { max-width: min(620px, 82%); padding: 9px 12px; border-radius: var(--radius-md) var(--radius-md) 3px var(--radius-md); background: var(--accent); color: var(--on-accent); font-size: var(--font-size-body); line-height: var(--line-height-body); }
  .assistant-row { max-width: min(720px, 92%); margin-top: 9px; display: flex; align-items: flex-start; gap: 8px; }
  .assistant-mark { width: 28px; height: 28px; flex: 0 0 28px; display: grid; place-items: center; border-radius: var(--radius-sm); background: rgba(var(--accent-rgb), 0.14); color: var(--accent-ink); }
  .answer-card { min-width: 0; flex: 1; padding: 12px; border-radius: var(--radius-sm) 12px 12px 12px; }
  .answer-card.not-found .answer-text { color: var(--text-dim); }
  .draft-badge { display: inline-block; margin-bottom: 6px; padding: 3px 8px; border: 1px solid rgba(var(--accent-rgb), 0.4); border-radius: 999px; color: var(--accent-ink); background: rgba(var(--accent-rgb), 0.1); font-size: var(--font-size-micro); font-weight: var(--font-weight-semibold); }
  .answer-text { margin-top: 6px; white-space: pre-wrap; font-size: var(--font-size-body); line-height: var(--line-height-body); }
  .evidence { margin-top: 11px; padding-top: 10px; border-top: 1px solid var(--border); }
  .evidence-title { margin-bottom: 6px; color: var(--text-dim); font-size: var(--font-size-caption); font-weight: var(--font-weight-semibold); }
  .source { width: 100%; margin-top: 5px; padding: 7px 8px; display: flex; align-items: flex-start; gap: 8px; border: 1px solid transparent; border-radius: var(--radius-sm); background: var(--surface-subtle); color: var(--text); text-align: left; }
  .source:hover { border-color: var(--accent-border-soft); background: rgba(var(--accent-rgb), 0.08); }
  .source:active { background: rgba(var(--accent-rgb), 0.16); }
  .source-time { flex: 0 0 auto; display: inline-flex; align-items: center; gap: 4px; color: var(--accent-ink); font-size: var(--font-size-caption); font-variant-numeric: tabular-nums; }
  .source-text { min-width: 0; color: var(--text-dim); font-size: var(--font-size-control); line-height: var(--line-height-body); }
  .source-text strong { color: var(--text); }
  .model { margin-top: 9px; }
  .question-progress { color: var(--text-dim); font-size: var(--font-size-caption); }
  .cancel-question { align-self: flex-start; margin-top: 8px; }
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

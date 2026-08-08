<script>
  import { ArrowUp, Clock3, MessageCircle, RotateCcw, X } from 'lucide-svelte';
  import {
    questionState, questionError, questionProgress, questionHistory, analysisState,
    transcriptDraft, settings, themName,
  } from '../lib/store.js';
  import { speakerLabel } from '../lib/speaker.js';
  import { askQuestion, cancelQuestion } from '../lib/recorder.js';
  import { goToTranscript, itemTimestamp } from '../lib/meeting.js';
  import { t, msg } from '../lib/i18n.svelte.js';
  import { displayModel } from '../lib/format.js';

  const suggestionKeys = [
    'questions.sugDecisions',
    'questions.sugTasks',
    'questions.sugDeadlines',
  ];

  let questionText = '';
  let lastSubmitted = '';
  let questionInput;

  $: asking = $questionState === 'running';
  $: analyzing = $analysisState === 'running';

  async function submitQuestion(value = questionText) {
    const clean = value.trim();
    if (!clean || asking || analyzing || $transcriptDraft) return;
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

<section class="questions-view" aria-live="polite">
  <div class="conversation">
    {#if $questionHistory.length === 0 && !asking && !$questionError}
      <div class="welcome">
        <span class="welcome-icon"><MessageCircle size={28} /></span>
        <h4>{$t('questions.welcome')}</h4>
        <p>{$t($transcriptDraft ? 'questions.draftDesc' : 'questions.welcomeDesc')}</p>
        <div class="suggestions">
          {#each suggestionKeys as suggestionKey}
            <button on:click={() => useSuggestion($t(suggestionKey))} disabled={$transcriptDraft}>{$t(suggestionKey)}</button>
          {/each}
        </div>
      </div>
    {/if}

    {#each $questionHistory as item}
      <article class="exchange">
        <div class="user-row"><div class="user-bubble">{item.question}</div></div>
        <div class="assistant-row">
          <div class="assistant-mark"><MessageCircle size={15} /></div>
          <div class="answer-card" class:not-found={item.answer.not_found}>
            <div class="answer-label">{$t('questions.answerLabel')}</div>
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
            <div class="model">{$t('questions.model', {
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
        <div class="answer-card">
          <div class="answer-label">{$t('questions.searching')}</div>
          <div class="typing"><span></span><span></span><span></span></div>
          {#if $questionProgress[1]}<div class="question-progress">{$t('questions.processed', { done: $questionProgress[0], total: $questionProgress[1] })}</div>{/if}
          <button class="cancel-question" on:click={cancelQuestion} title={$t('questions.cancel')}><X size={13} />{$t('questions.cancel')}</button>
        </div>
      </div>
    {/if}

    {#if $questionError}
      <div class="question-error" role="alert">
        <div><strong>{$t('questions.failed')}</strong><span>{$msg($questionError)}</span></div>
        {#if lastSubmitted}<button on:click={() => submitQuestion(lastSubmitted)} disabled={asking}><RotateCcw size={14} />{$t('questions.retry')}</button>{/if}
      </div>
    {/if}
  </div>

  <footer class="composer-wrap">
    <div class="composer">
      <textarea
        bind:this={questionInput}
        bind:value={questionText}
        on:keydown={questionKeydown}
        maxlength="2000"
        rows="2"
        placeholder={$t('questions.placeholder')}
        disabled={asking || analyzing || $transcriptDraft}
      ></textarea>
      <button class="send" on:click={() => submitQuestion()} disabled={asking || analyzing || $transcriptDraft || !questionText.trim()} aria-label={$t('questions.send')}><ArrowUp size={18} /></button>
    </div>
    <div class="hint">{$t($transcriptDraft ? 'questions.draftHint' : 'questions.hint')}</div>
  </footer>
</section>

<style>
  .questions-view { flex: 1; min-width: 0; min-height: 0; padding: 18px 18px 12px; display: flex; flex-direction: column; }
  .conversation { flex: 1; min-height: 0; margin: 0 -3px 0; padding: 0 10px 10px 3px; overflow-y: auto; user-select: text; }
  .welcome { min-height: 100%; display: flex; flex-direction: column; align-items: center; justify-content: center; text-align: center; }
  .welcome-icon { width: 54px; height: 54px; display: grid; place-items: center; border-radius: 17px; background: rgba(99, 102, 241, 0.14); color: var(--accent-hover); }
  .welcome h4 { margin: 15px 0 6px; font-size: var(--font-size-heading); line-height: var(--line-height-tight); }
  .welcome p { max-width: 430px; margin: 0; color: var(--text-dim); font-size: var(--font-size-control); line-height: var(--line-height-body); }
  .suggestions { max-width: 620px; margin-top: 18px; display: flex; justify-content: center; gap: 7px; flex-wrap: wrap; }
  .suggestions button { padding: 8px 11px; border: 1px solid var(--border); background: var(--bg-elev-2); color: var(--text-dim); font-size: var(--font-size-control); }
  .suggestions button:hover { border-color: var(--accent); color: var(--text); }
  .exchange { margin-bottom: 17px; }
  .user-row { display: flex; justify-content: flex-end; }
  .user-bubble { max-width: min(620px, 82%); padding: 9px 12px; border-radius: 13px 13px 3px 13px; background: var(--accent); color: #fff; font-size: var(--font-size-body); line-height: var(--line-height-body); }
  .assistant-row { max-width: min(720px, 92%); margin-top: 9px; display: flex; align-items: flex-start; gap: 8px; }
  .assistant-mark { width: 28px; height: 28px; flex: 0 0 28px; display: grid; place-items: center; border-radius: 9px; background: rgba(99, 102, 241, 0.14); color: var(--accent-hover); }
  .answer-card { min-width: 0; flex: 1; padding: 12px; border: 1px solid var(--border); border-radius: 4px 12px 12px 12px; background: var(--bg-elev-2); }
  .answer-card.not-found .answer-text { color: var(--text-dim); }
  .answer-label { color: var(--accent-hover); font-size: var(--font-size-caption); font-weight: var(--font-weight-semibold); text-transform: uppercase; letter-spacing: 0.04em; }
  .answer-text { margin-top: 6px; white-space: pre-wrap; font-size: var(--font-size-body); line-height: var(--line-height-body); }
  .evidence { margin-top: 11px; padding-top: 10px; border-top: 1px solid var(--border); }
  .evidence-title { margin-bottom: 6px; color: var(--text-dim); font-size: var(--font-size-caption); font-weight: var(--font-weight-semibold); }
  .source { width: 100%; margin-top: 5px; padding: 7px 8px; display: flex; align-items: flex-start; gap: 8px; border: 1px solid transparent; border-radius: 8px; background: var(--surface-subtle); color: var(--text); text-align: left; }
  .source:hover { border-color: rgba(99, 102, 241, 0.35); background: rgba(99, 102, 241, 0.08); }
  .source-time { flex: 0 0 auto; display: inline-flex; align-items: center; gap: 4px; color: var(--accent-hover); font-size: var(--font-size-caption); font-variant-numeric: tabular-nums; }
  .source-text { min-width: 0; color: var(--text-dim); font-size: var(--font-size-control); line-height: var(--line-height-body); }
  .source-text strong { color: var(--text); }
  .model { margin-top: 9px; color: var(--text-dim); font-size: var(--font-size-micro); }
  .typing { height: 25px; display: flex; align-items: center; gap: 4px; }
  .typing span { width: 6px; height: 6px; border-radius: 50%; background: var(--text-dim); animation: typing 1s infinite ease-in-out; }
  .typing span:nth-child(2) { animation-delay: 0.15s; }
  .typing span:nth-child(3) { animation-delay: 0.3s; }
  .question-progress { color: var(--text-dim); font-size: var(--font-size-caption); }
  .cancel-question { align-self: flex-start; margin-top: 8px; padding: 4px 9px; min-height: 26px; display: inline-flex; align-items: center; gap: 4px; border: 1px solid var(--danger-border); border-radius: 7px; color: var(--danger-text); background: color-mix(in srgb, var(--danger-border) 10%, var(--bg-elev-2)); font-size: var(--font-size-caption); }
  .cancel-question:hover:not(:disabled) { background: color-mix(in srgb, var(--danger-border) 20%, var(--bg-elev-2)); }
  .question-error { margin: 10px 0; padding: 10px 11px; display: flex; align-items: center; justify-content: space-between; gap: 12px; border: 1px solid var(--danger-border); border-radius: 9px; background: color-mix(in srgb, var(--danger-border) 10%, transparent); color: var(--danger-text); font-size: var(--font-size-control); }
  .question-error div { display: flex; flex-direction: column; gap: 2px; }
  .question-error button { padding: 7px 9px; display: inline-flex; align-items: center; gap: 5px; background: var(--bg-elev-2); color: var(--text); white-space: nowrap; }
  .composer-wrap { flex: 0 0 auto; padding-top: 11px; border-top: 1px solid var(--border); }
  .composer { display: flex; align-items: flex-end; gap: 8px; padding: 7px 7px 7px 11px; border: 1px solid var(--border); border-radius: 11px; background: var(--bg-elev-2); }
  .composer:focus-within { border-color: var(--accent); }
  .composer textarea { min-height: 38px; max-height: 110px; flex: 1; resize: none; border: none; outline: none; background: transparent; color: var(--text); font: inherit; font-size: var(--font-size-body); line-height: var(--line-height-body); }
  .send { width: 34px; height: 34px; flex: 0 0 34px; display: grid; place-items: center; border-radius: 9px; background: var(--accent); color: #fff; }
  .send:disabled { opacity: 0.42; cursor: default; }
  .hint { margin-top: 5px; color: var(--text-dim); font-size: var(--font-size-caption); text-align: right; }
  @keyframes typing { 0%, 60%, 100% { transform: translateY(0); opacity: 0.45; } 30% { transform: translateY(-3px); opacity: 1; } }
</style>

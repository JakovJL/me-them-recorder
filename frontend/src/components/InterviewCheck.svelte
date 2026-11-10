<script>
  import { onDestroy } from 'svelte';
  import { t, msg } from '../lib/i18n.svelte.js';
  import {
    CHECK_SAMPLE_QUESTIONS, MAX_CHECK_QUESTIONS,
    checkQuestions, checkProblem, checkProfile, runCheck, cancelInterviewCheck,
  } from '../lib/interview-check.js';
  import AnswerText from './AnswerText.svelte';

  // Trial answers for the preparation exactly as it is in the dialog, saved
  // or not: the sample questions go through the real Quick and Full requests.
  export let profile;
  export let disabled = false;
  export let capturing = false;

  let questionsText = CHECK_SAMPLE_QUESTIONS.join('\n');
  let results = [];
  let running = false;
  let stopped = false;
  let outcome = '';
  let problem = '';

  $: total = results.length;
  $: current = results.findIndex((item) => item.state === 'running') + 1;

  function update(index, patch) {
    results = results.map((item, at) => (at === index ? { ...item, ...patch } : item));
  }

  async function run() {
    if (running || disabled || capturing) return;
    const questions = checkQuestions(questionsText);
    problem = checkProblem(questions);
    if (problem) return;
    running = true;
    stopped = false;
    outcome = '';
    results = questions.map((question) => ({ question, state: 'waiting' }));
    try {
      outcome = await runCheck({
        profile: checkProfile(profile),
        formats: Array.isArray(profile?.answer_formats) ? profile.answer_formats : [],
        questions,
        onUpdate: update,
        isStopped: () => stopped,
      });
    } finally {
      // Questions that were never answered leave no empty cards behind.
      results = results.filter((item) => item.state === 'done' || item.state === 'error');
      running = false;
    }
  }

  function stop() {
    if (!running) return;
    stopped = true;
    cancelInterviewCheck();
  }

  function meta(tier, part) {
    const seconds = $t('interview.check.seconds', { seconds: part.seconds });
    return [tier, seconds, part.model].filter(Boolean).join(' · ');
  }

  onDestroy(stop);
</script>

<div class="check">
  <header class="head">
    <h3 class="title">{$t('interview.check.title')}</h3>
    <p class="hint">{$t('interview.check.hint')}</p>
  </header>

  <div class="block">
    <div class="box-head">
      <label class="label" for="interview-check-questions">{$t('interview.check.questions')}</label>
      <small class="hint">{$t('interview.check.limit', { max: MAX_CHECK_QUESTIONS })}</small>
    </div>
    <textarea
      id="interview-check-questions"
      class="input editor focus-halo"
      bind:value={questionsText}
      disabled={running}
      spellcheck="false"
      aria-invalid={Boolean(problem)}
      aria-describedby={problem ? 'interview-check-problem' : 'interview-check-note'}
    ></textarea>
    {#if problem}<p class="hint danger" id="interview-check-problem" role="alert">{$msg(problem)}</p>{/if}
  </div>

  <div class="actions">
    {#if running}
      <button class="btn btn-ghost btn-sm" type="button" on:click={stop}>{$t('interview.check.stop')}</button>
      <span class="hint" role="status">{$t('interview.check.running', { current: current || 1, total })}</span>
    {:else}
      <button class="btn btn-primary btn-sm run" type="button" on:click={run} disabled={disabled || capturing}>
        {$t('interview.check.run')}
      </button>
      {#if outcome === 'stopped'}<span class="hint" role="status">{$t('interview.check.stopped')}</span>{/if}
    {/if}
  </div>
  <p class="hint note" id="interview-check-note">
    {$t(capturing ? 'interview.check.recording' : 'interview.check.sendNote')}
  </p>

  <div class="results" aria-live="polite">
    {#each results as item, index (index)}
      <article class="result" data-check-state={item.state}>
        <h4 class="question">{item.question}</h4>
        {#if item.state === 'waiting'}
          <p class="hint">{$t('interview.check.waiting')}</p>
        {:else if item.state === 'running'}
          <p class="hint">{$t('interview.check.preparing')}</p>
        {:else if item.state === 'error'}
          <p class="hint danger" role="alert">{$msg(item.error)}</p>
        {:else}
          <section class="tier">
            {#if item.quick?.error}
              <span class="eyebrow">Quick</span>
              <p class="hint danger" role="alert">{$msg(item.quick.error)}</p>
            {:else if item.quick}
              <span class="eyebrow">{meta('Quick', item.quick)}</span>
              <div class="answer"><AnswerText text={item.quick.answer} /></div>
            {/if}
          </section>
          {#if item.full}
            <section class="tier">
              {#if item.full.error}
                <span class="eyebrow">Full</span>
                <p class="hint danger" role="alert">{$msg(item.full.error)}</p>
              {:else}
                <span class="eyebrow">
                  {meta($t(item.full.continues ? 'interview.check.fullAfter' : 'interview.check.fullAlone'), item.full)}
                </span>
                {#if item.full.answer}
                  <div class="answer"><AnswerText text={item.full.answer} /></div>
                {:else}
                  <p class="hint">{$t('interview.check.fullEmpty')}</p>
                {/if}
              {/if}
            </section>
          {/if}
          {#if item.kb_files?.length}
            <p class="hint files">{$t('interview.check.files', { files: item.kb_files.join(', ') })}</p>
          {/if}
        {/if}
      </article>
    {/each}
  </div>
</div>

<style>
  .check { display: flex; flex-direction: column; gap: 12px; padding: 0 2px 12px 0; }
  .head { padding-right: 40px; }
  .title { margin: 0 0 4px; font-size: var(--font-size-body); font-weight: var(--font-weight-semibold); color: var(--text); }
  .head .hint, .block .hint, .note { margin: 0; }
  .block { display: flex; flex-direction: column; gap: 5px; min-width: 0; }
  .box-head { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; }
  .label { font-size: var(--font-size-control); color: var(--text-dim); }
  .editor {
    display: block; width: 100%; box-sizing: border-box; height: 104px; min-height: 64px; resize: vertical;
    border: 1px solid var(--border); border-radius: var(--radius-sm);
    background: var(--bg-elev-2); color: var(--text);
    font: inherit; font-size: var(--font-size-control); line-height: var(--line-height-body);
    padding: 8px 10px;
  }
  .editor[aria-invalid="true"] { border-color: var(--danger-border); }
  .danger { color: var(--danger-text); }
  .actions { display: flex; align-items: center; gap: 12px; min-height: 30px; }
  .run { min-width: 120px; }
  .results { display: flex; flex-direction: column; gap: 12px; }
  .result {
    display: flex; flex-direction: column; gap: 8px; padding: 10px 12px;
    border: 1px solid var(--border); border-radius: var(--radius-md); background: var(--card-bg);
  }
  .question { margin: 0; font-size: var(--font-size-body); font-weight: var(--font-weight-semibold); color: var(--text); }
  .tier { display: flex; flex-direction: column; gap: 4px; min-width: 0; }
  .tier .hint, .files { margin: 0; }
  .answer {
    color: var(--text); font-size: var(--font-size-body); line-height: var(--line-height-body);
    user-select: text; overflow-wrap: anywhere;
  }
</style>

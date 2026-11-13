<script>
  import { onDestroy } from 'svelte';
  import { t, msg } from '../lib/i18n.svelte.js';
  import { settings } from '../lib/store.js';
  import { autosize } from '../lib/autosize.js';
  import {
    CHECK_SAMPLE_QUESTIONS, MAX_CHECK_QUESTIONS,
    answerWordCount, checkQuestions, checkProblem, checkProfile, ghostAnswerWidth, previousAnswers,
    runCheck, cancelInterviewCheck,
  } from '../lib/interview-check.js';
  import { MAX_CHECK_QUESTIONS_CHARS } from '../lib/interview-profiles.js';
  import AnswerText from './AnswerText.svelte';

  // Trial answers for the preparation exactly as it is in the dialog, saved
  // or not: the sample questions go through the real Quick and Full requests.
  export let profile;
  // Both tiers' providers as they are in the dialog, saved or not.
  export let routes = null;
  export let disabled = false;
  export let capturing = false;
  // The questions belong to the preparation profile and are saved with it.
  export let questionsText = CHECK_SAMPLE_QUESTIONS.join('\n');
  let results = [];
  // The last finished answers by question: each new answer is shown next to
  // the one it replaces, so a changed prompt can be judged by its effect.
  let previous = {};
  let running = false;
  let stopped = false;
  let outcome = '';
  let problem = '';

  $: total = results.length;
  $: current = results.findIndex((item) => item.state === 'running') + 1;
  // Answers wrap as they will in the Ghost window.
  $: answerWidth = ghostAnswerWidth(
    $settings.interview_ghost_window?.w,
    typeof window === 'undefined' ? 1 : window.devicePixelRatio,
  );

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
    const finished = previousAnswers(results);
    if (Object.keys(finished).length) previous = finished;
    results = questions.map((question) => ({ question, state: 'waiting' }));
    try {
      outcome = await runCheck({
        profile: checkProfile(profile),
        formats: Array.isArray(profile?.answer_formats) ? profile.answer_formats : [],
        routes,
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
    const words = part.answer ? $t('interview.check.words', { count: answerWordCount(part.answer) }) : '';
    const seconds = $t('interview.check.seconds', { seconds: part.seconds });
    return [tier, words, seconds, part.model].filter(Boolean).join(' · ');
  }

  // The new answers, then the previous run's answers to the same question.
  function runs(item, before) {
    const now = { id: 'now', label: before ? 'interview.check.now' : '', quick: item.quick, full: item.full };
    return before ? [now, { id: 'previous', label: 'interview.check.previous', ...before }] : [now];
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
      disabled={running || disabled}
      maxlength={MAX_CHECK_QUESTIONS_CHARS}
      spellcheck="false"
      use:autosize={questionsText}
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

  {#if results.some((item) => item.state === 'done')}
    <p class="hint note">{$t('interview.check.ghostWidth')}</p>
  {/if}
  <div class="results" aria-live="polite" style={`--check-answer-width: ${answerWidth}px`}>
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
          <div class="runs">
            {#each runs(item, previous[item.question]) as part (part.id)}
              <div class="attempt" data-check-run={part.id}>
                {#if part.label}<span class="run-label">{$t(part.label)}</span>{/if}
                <section class="tier">
                  {#if part.quick?.error}
                    <span class="eyebrow">Quick</span>
                    <p class="hint danger" role="alert">{$msg(part.quick.error)}</p>
                  {:else if part.quick}
                    <span class="eyebrow">{meta('Quick', part.quick)}</span>
                    <div class="answer"><AnswerText text={part.quick.answer} /></div>
                  {/if}
                </section>
                {#if part.full}
                  <section class="tier">
                    {#if part.full.error}
                      <span class="eyebrow">Full</span>
                      <p class="hint danger" role="alert">{$msg(part.full.error)}</p>
                    {:else}
                      <span class="eyebrow">
                        {meta($t(part.full.continues ? 'interview.check.fullAfter' : 'interview.check.fullAlone'), part.full)}
                      </span>
                      {#if part.full.answer}
                        <div class="answer"><AnswerText text={part.full.answer} /></div>
                      {:else}
                        <p class="hint">{$t('interview.check.fullEmpty')}</p>
                      {/if}
                    {/if}
                  </section>
                {/if}
              </div>
            {/each}
          </div>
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
    display: block; width: 100%; box-sizing: border-box; min-height: 64px; resize: none;
    field-sizing: content; overflow: hidden; flex: none;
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
  /* One column per run, as wide as the answer text in the Ghost window; the
     previous run sits beside the new one and wraps below when it cannot. */
  .runs { display: flex; flex-wrap: wrap; align-items: flex-start; gap: 14px 32px; }
  .attempt {
    display: flex; flex-direction: column; gap: 10px; min-width: 0;
    flex: 0 1 var(--check-answer-width); max-width: 100%;
  }
  .run-label { font-size: var(--font-size-control); font-weight: var(--font-weight-semibold); color: var(--text); }
  .attempt[data-check-run="previous"] .run-label,
  .attempt[data-check-run="previous"] .answer { color: var(--text-dim); }
  .tier { display: flex; flex-direction: column; gap: 4px; min-width: 0; }
  .tier .hint, .files { margin: 0; }
  /* The Ghost answer type, so length and breaks read as during the interview. */
  .answer {
    color: var(--text); font-size: var(--font-size-subheading); letter-spacing: var(--tracking-head);
    line-height: var(--line-height-body); user-select: text; -webkit-user-select: text; overflow-wrap: anywhere;
  }
</style>

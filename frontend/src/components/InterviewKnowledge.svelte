<script>
  import { onMount } from 'svelte';
  import { settings, interviewKnowledgeRevision } from '../lib/store.js';
  import { chooseInterviewKnowledgeDir, setInterviewKnowledgeDir, checkInterviewKnowledge } from '../lib/bridge.js';
  import { KNOWLEDGE_LIMITS, knowledgeStatusKey } from '../lib/interview-knowledge.js';
  import { t, msg, locale } from '../lib/i18n.svelte.js';

  export let disabled = false;

  let observedDir = String($settings.interview_knowledge_dir || '');
  let observedRevision = $interviewKnowledgeRevision;
  let savedDir = observedDir;
  let path = savedDir;
  let pathEl;
  let report = null;
  let reportDir = '';
  let error = '';
  let busy = false;
  let announce = false;
  let operation = 0;
  let pending = null;
  let disposed = false;

  // Successful native replies can precede the settings poll. Track the last
  // observed value so unrelated settings events cannot revert that reply.
  function syncSaved(value, revision) {
    if (value === observedDir && revision === observedRevision) return;
    const clean = path === savedDir;
    observedDir = value;
    observedRevision = revision;
    savedDir = value;
    if (clean) path = value;
    if (reportDir !== value) { report = null; announce = false; }
  }
  $: syncSaved(String($settings.interview_knowledge_dir || ''), $interviewKnowledgeRevision);
  $: visibleReport = report && reportDir === path ? report : null;
  $: problems = Array.isArray(visibleReport?.problems) ? visibleReport.problems : [];
  $: number = new Intl.NumberFormat($locale);
  $: limits = {
    indexLimit: number.format(KNOWLEDGE_LIMITS.index), fileLimit: number.format(KNOWLEDGE_LIMITS.file),
    entriesLimit: number.format(KNOWLEDGE_LIMITS.entries), filesLimit: number.format(KNOWLEDGE_LIMITS.files),
  };
  $: summary = busy ? $t('knowledge.checking') : !path ? $t('knowledge.off')
    : !visibleReport ? $t('knowledge.unchecked') : visibleReport.status === 'ok'
      ? $t('knowledge.summary', { ready: number.format(visibleReport.summary?.ok || 0), count: number.format(visibleReport.summary?.problems || 0) })
      : $t(knowledgeStatusKey(visibleReport.status), { max: limits.indexLimit });

  function problemText(problem) {
    return $t(knowledgeStatusKey(problem.status), {
      chars: number.format(problem.chars || 0), count: number.format(problem.count || 0),
      max: problem.status === 'index_too_large' ? limits.indexLimit : limits.fileLimit,
      maxEntries: limits.entriesLimit,
    });
  }

  function run(action) {
    if (busy) return pending;
    const request = ++operation;
    const initialRevision = observedRevision;
    busy = true;
    error = '';
    announce = false;
    pending = (async () => {
      try {
        const reply = await action();
        if (disposed || request !== operation) return { ...reply, stale: true };
        if (!reply?.ok) {
          error = reply?.error || { key: 'knowledge.failed', params: {} };
          announce = true;
          return reply || { ok: false };
        }
        if (reply.cancelled) return reply;
        const target = typeof reply.dir === 'string' ? reply.dir : savedDir;
        // A settings event from another editor supersedes this old report.
        if (observedRevision !== initialRevision && observedDir !== target) return { ...reply, stale: true };
        savedDir = target;
        path = target;
        reportDir = target;
        report = reply.report || null;
        announce = true;
        return reply;
      } catch {
        if (!disposed && request === operation) {
          error = { key: 'knowledge.failed', params: {} };
          announce = true;
        }
        return { ok: false };
      } finally {
        if (!disposed && request === operation) busy = false;
      }
    })();
    return pending;
  }

  export async function savePath() {
    if (busy) {
      const reply = await pending;
      if (!reply?.ok || reply.stale) return { ok: false };
    }
    if (disposed) return { ok: false };
    if (path === savedDir) return { ok: true };
    const target = path;
    return run(() => setInterviewKnowledgeDir(target));
  }

  export function focusPath() { pathEl?.focus(); }

  // A typed folder that Save has not written yet (preparation profiles ask
  // before switching away from it).
  export function isDirty() { return path !== savedDir; }

  // Drop the typed folder and show the saved one.
  export function reset() {
    path = savedDir;
    error = '';
    announce = false;
  }

  // Check the saved folder unless its report is already on screen.
  export function recheck() {
    if (savedDir && reportDir !== savedDir && !busy) run(checkInterviewKnowledge);
  }

  function check() {
    if (path !== savedDir) return savePath();
    return run(checkInterviewKnowledge);
  }

  onMount(() => {
    if (savedDir) run(checkInterviewKnowledge);
    return () => { disposed = true; operation += 1; };
  });
</script>

<section class="knowledge-block" aria-labelledby="interview-knowledge-title" aria-busy={busy}>
  <h3 id="interview-knowledge-title">{$t('knowledge.title')}</h3>
  <label class="hint" for="interview-knowledge-dir">{$t('knowledge.path')}</label>
  <input
    id="interview-knowledge-dir" class="input focus-halo" type="text" bind:this={pathEl} bind:value={path}
    placeholder={$t('knowledge.pathPlaceholder')} title={path} disabled={disabled || busy}
    aria-describedby="interview-knowledge-hint" aria-invalid={Boolean(error)}
    on:input={() => { error = ''; announce = false; }}
  />
  <div class="knowledge-actions">
    <button class="btn btn-ghost btn-sm" type="button" disabled={disabled || busy} on:click={() => run(chooseInterviewKnowledgeDir)}>{$t('knowledge.choose')}</button>
    <button class="btn btn-ghost btn-sm" type="button" disabled={disabled || busy || (!path && !savedDir)} on:click={() => run(() => setInterviewKnowledgeDir(''))}>{$t('knowledge.clear')}</button>
    <button class="btn btn-ghost btn-sm" type="button" disabled={disabled || busy || (!path && !savedDir)} on:click={check}>{$t('knowledge.check')}</button>
  </div>
  <p class="knowledge-summary hint" aria-live={announce ? 'polite' : 'off'} aria-atomic="true">{summary}</p>
  {#if error}<p class="knowledge-error hint danger" role="alert">{$msg(error)}</p>{/if}
  {#if problems.length}
    <details class="knowledge-problems">
      <summary>{$t('knowledge.details', { count: number.format(problems.length) })}</summary>
      <ul>
        {#each problems as problem, index (`${problem.path || ''}@${index}`)}
          <li>
            {#if problem.title}<strong>{problem.title}</strong>{/if}
            {#if problem.path}<code>{problem.path}</code>{/if}
            <span>{problemText(problem)}</span>
          </li>
        {/each}
      </ul>
    </details>
  {/if}
  <p class="hint" id="interview-knowledge-hint">{$t('knowledge.hint')}</p>
  <details class="knowledge-help">
    <summary>{$t('knowledge.howIndex')}</summary>
    <p>{$t('knowledge.helpIntro')}</p>
    <pre><code>{$t('knowledge.example')}</code></pre>
    <p>{$t('knowledge.helpLimits', limits)}</p>
    <p>{$t('knowledge.helpCharacters')}</p>
  </details>
</section>

<style>
  /* Its own preparation section; the title clears the dialog's close button. */
  .knowledge-block { display: flex; flex-direction: column; gap: 8px; padding: 0 0 20px; }
  h3 { margin: 0 0 2px; padding-right: 40px; font-size: var(--font-size-body); font-weight: var(--font-weight-semibold); }
  p { margin: 0; }
  input { width: 100%; min-width: 0; box-sizing: border-box; }
  .knowledge-actions { display: flex; flex-wrap: wrap; gap: 6px; }
  .knowledge-summary { min-height: 1.4em; }
  summary { cursor: pointer; color: var(--accent-ink); font-size: var(--font-size-control); }
  summary:focus-visible { outline: 2px solid var(--accent); outline-offset: 3px; border-radius: var(--radius-sm); }
  ul { padding-left: 18px; margin: 10px 0 0; display: grid; gap: 10px; }
  li { font-size: var(--font-size-control); overflow-wrap: anywhere; }
  li strong, li code, li span { display: block; }
  li code { color: var(--text-dim); }
  li span { margin-top: 3px; }
  .knowledge-help p { margin-top: 10px; font-size: var(--font-size-control); line-height: var(--line-height-body); }
  pre { margin: 10px 0; padding: 10px 12px; background: var(--bg-elev-2); border-radius: var(--radius-sm); white-space: pre-wrap; overflow-wrap: anywhere; font-size: var(--font-size-control); }
  code { font-family: var(--font-mono); }
</style>

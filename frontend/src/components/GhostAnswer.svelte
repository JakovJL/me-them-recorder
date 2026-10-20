<script>
  import { createEventDispatcher } from 'svelte';
  import { Copy, Loader2 } from 'lucide-svelte';
  import { displayModel } from '../lib/format.js';
  import { t, msg } from '../lib/i18n.svelte.js';
  import { copyText } from '../lib/clipboard.js';
  import { showToast } from '../lib/bridge.js';

  const dispatch = createEventDispatcher();

  function dispatchAction(action) {
    dispatch(action);
  }

  // One independently controlled answer tier. The parent owns request/job
  // semantics and passes the normalized slot; this view only renders the
  // status, actions, current draft, previous answer and that tier's history.
  export let tier = 'quick';
  export let title = '';
  export let slot;
  export let history = [];
  export let interactive = false;
  export let busy = false;
  export let actionError = '';
  export let canAsk = false;
  export let autostart = true;
  export let hasWork = false;
  export let focused = false;

  $: priorEntry = history.length ? history[history.length - 1] : null;
  $: draftAnswer = slot.draft?.answer || '';
  $: draftDetails = slot.draft?.details || '';
  $: hasDraft = Boolean(draftAnswer || draftDetails);
  $: draftText = joinAnswer(draftAnswer, draftDetails);
  $: priorText = priorEntry ? joinAnswer(entryAnswer(priorEntry), entryDetails(priorEntry)) : '';
  // A completed answer stays visible while the next generation runs (or
  // fails); only a finished replacement takes its place.
  $: showPrior = Boolean(priorEntry)
    && (slot.state === 'running' || slot.state === 'error' || !hasDraft);

  function joinAnswer(answer, details) {
    return [answer, details].map((part) => String(part || '').trim()).filter(Boolean).join('\n\n');
  }

  async function copyAnswer(text) {
    const copied = await copyText(text);
    showToast($t(copied ? 'ghost.answerCopied' : 'ghost.copyFailed'), copied ? 'ok' : 'error');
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

  function entryModel(entry) {
    return displayModel(entry?.model_name, entry?.model, $t, 'questions.notFound');
  }

  function entryKey(entry, index) {
    return `${entry?.id || entry?.request_id || entry?.question || 'q'}@${index}`;
  }
</script>

<section
  id={`ghost-tier-${tier}`}
  class="tier-block"
  class:focused
  data-ghost-tier={tier}
  tabindex="-1"
  aria-label={title}
>
  <header class="tier-head">
    <div class="tier-title">
      <span class="tier-name">{title}</span>
      {#if slot.fallback_used}<span class="flag warn">{$t('ghost.fallbackActive')}</span>{/if}
      <span class="tier-state" role="status">
        {#if slot.state === 'running'}
          <Loader2 class="spin" size={12} /> {$t('interview.asking')}
        {:else if slot.state === 'error'}
          <span class="danger-text">{$t('interview.errorTitle')}</span>
        {/if}
      </span>
    </div>
  </header>

  <div class="tier-actions">
    {#if tier === 'quick'}
      {#if slot.state === 'running'}
        <button class="btn btn-ghost btn-sm" type="button" on:click={() => dispatchAction('ask')} disabled={!canAsk}>
          {$t('ghost.askAgain')}
        </button>
        <button class="btn btn-danger btn-sm" type="button" on:click={() => dispatchAction('cancel')}>
          {$t('interview.cancel')}
        </button>
      {:else}
        <button class="btn btn-primary btn-sm" type="button" on:click={() => dispatchAction('ask')} disabled={!canAsk}>
          {$t(slot.state === 'ready' ? 'ghost.askAgain' : 'ghost.getQuick')}
        </button>
        {#if slot.state === 'error'}
          <button class="btn btn-ghost btn-sm" type="button" on:click={() => dispatchAction('retry')} disabled={busy}>
            {$t('interview.retry')}
          </button>
        {/if}
      {/if}
    {:else if autostart && !hasWork}
      <button class="btn btn-primary btn-sm" type="button" on:click={() => dispatchAction('ask')} disabled={!canAsk}>
        {$t('ghost.getFull')}
      </button>
    {:else if slot.state === 'running'}
      <button class="btn btn-danger btn-sm" type="button" on:click={() => dispatchAction('cancel')}>
        {$t('interview.cancel')}
      </button>
    {:else if slot.state === 'error'}
      <button class="btn btn-ghost btn-sm" type="button" on:click={() => dispatchAction('retry')} disabled={busy}>
        {$t('interview.retry')}
      </button>
    {:else if slot.state === 'ready'}
      {#if !autostart}
        <button class="btn btn-primary btn-sm" type="button" on:click={() => dispatchAction('ask')} disabled={!canAsk}>
          {$t('ghost.askAgain')}
        </button>
      {/if}
    {:else if autostart && hasWork}
      <span class="hint">{$t('ghost.fullAutoNote')}</span>
    {:else}
      <button class="btn btn-primary btn-sm" type="button" on:click={() => dispatchAction('ask')} disabled={!canAsk}>
        {$t('ghost.getFull')}
      </button>
    {/if}
  </div>

  <div class="tier-content">
    {#if hasDraft}
      <article class="answer-card" aria-live="off">
        {#if draftText}
          <button
            class="answer-copy"
            type="button"
            aria-label={$t('ghost.copyAnswer')}
            title={$t('ghost.copyAnswer')}
            on:click={() => copyAnswer(draftText)}
          ><Copy size={13} /></button>
        {/if}
        {#if draftAnswer}<p class="answer-main">{draftAnswer}</p>{/if}
        {#if draftDetails}
          <details class="answer-details">
            <summary>{$t('interview.detailsLabel')}</summary>
            <p>{draftDetails}</p>
          </details>
        {/if}
      </article>
    {/if}

    {#if showPrior && priorEntry}
      <article class="answer-card previous" aria-live="off">
        <div class="eyebrow">{$t('ghost.previousAnswer')}</div>
        {#if priorText}
          <button
            class="answer-copy"
            type="button"
            aria-label={$t('ghost.copyAnswer')}
            title={$t('ghost.copyAnswer')}
            on:click={() => copyAnswer(priorText)}
          ><Copy size={13} /></button>
        {/if}
        {#if entryAnswer(priorEntry)}<p class="answer-main">{entryAnswer(priorEntry)}</p>{/if}
        {#if entryDetails(priorEntry)}
          <details class="answer-details">
            <summary>{$t('interview.detailsLabel')}</summary>
            <p>{entryDetails(priorEntry)}</p>
          </details>
        {/if}
        <p class="hint history-model">{$t('interview.historyModel', { model: entryModel(priorEntry) })}</p>
      </article>
    {/if}

    {#if slot.state === 'running' && !hasDraft}
      <div class="hint drafting" role="status">
        <span class="typing" aria-hidden="true"><span></span><span></span><span></span></span>
        {$t('interview.asking')}
      </div>
    {/if}

    {#if slot.state === 'error' || actionError}
      <div class="notice danger tier-error" role="alert">
        <div>
          <strong>{$t('interview.errorTitle')}</strong>
          <span>{$msg(slot.error || actionError)}</span>
        </div>
        {#if slot.state === 'error' && interactive}
          <button class="btn btn-ghost btn-sm" type="button" on:click={() => dispatchAction('retry')} disabled={busy}>
            {$t('interview.retry')}
          </button>
        {/if}
      </div>
    {/if}

    {#if history.length}
      <details class="tier-history">
        <summary>{$t('interview.historyTitle')} ({history.length})</summary>
        <ul class="history-list">
          {#each history as entry, index (entryKey(entry, index))}
            <li>
              <details class="history-item">
                <summary>{entry.question || ''}</summary>
                <div class="history-body">
                  {#if joinAnswer(entryAnswer(entry), entryDetails(entry))}
                    <button
                      class="answer-copy"
                      type="button"
                      aria-label={$t('ghost.copyAnswer')}
                      title={$t('ghost.copyAnswer')}
                      on:click={() => copyAnswer(joinAnswer(entryAnswer(entry), entryDetails(entry)))}
                    ><Copy size={13} /></button>
                  {/if}
                  {#if entryAnswer(entry)}<p class="history-answer">{entryAnswer(entry)}</p>{/if}
                  {#if entryDetails(entry)}
                    <details class="answer-details">
                      <summary>{$t('interview.detailsLabel')}</summary>
                      <p>{entryDetails(entry)}</p>
                    </details>
                  {/if}
                  <p class="hint history-model">{$t('interview.historyModel', { model: entryModel(entry) })}</p>
                </div>
              </details>
            </li>
          {/each}
        </ul>
      </details>
    {/if}
  </div>
</section>

<style>
  .tier-block {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto;
    gap: 6px;
    min-width: 0;
    padding: 6px 0;
    border-bottom: 1px solid var(--border);
    background: transparent;
  }
  .tier-block:focus { outline: none; }
  .tier-block:focus-visible {
    outline: 2px solid var(--accent);
    outline-offset: -2px;
  }
  .tier-block.focused { border-color: var(--accent-border-mid); }

  .tier-head {
    display: flex;
    flex-direction: column;
    gap: 3px;
    min-width: 0;
  }
  .tier-title {
    display: flex;
    align-items: baseline;
    gap: 8px;
    flex-wrap: wrap;
    min-width: 0;
  }
  .tier-name {
    color: var(--text);
    font-size: var(--font-size-control);
    font-weight: var(--font-weight-semibold);
  }
  .tier-state {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    color: var(--text-dim);
    font-size: var(--font-size-caption);
  }
  .tier-meta {
    display: flex;
    flex-wrap: wrap;
    gap: 2px 10px;
    min-width: 0;
    color: var(--text-dim);
    font-size: var(--font-size-caption);
  }
  .danger-text { color: var(--danger-text); }
  .job-line {
    min-width: 0;
    max-width: 100%;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .flag {
    display: inline-flex;
    align-items: center;
    gap: 5px;
  }
  .flag.warn { color: var(--warning-text); }

  .tier-actions {
    display: flex;
    align-items: center;
    gap: 6px;
    flex-wrap: wrap;
  }
  .tier-actions:empty { display: none; }
  .tier-actions .hint { margin: 0; }

  .tier-content {
    grid-column: 1 / -1;
    display: flex;
    flex-direction: column;
    gap: 8px;
    min-width: 0;
  }
  .tier-content:empty { display: none; }

  .answer-card {
    position: relative;
    padding: 0 26px 0 0;
    background: transparent;
  }
  .answer-card.previous { background: transparent; }
  .answer-copy {
    position: absolute;
    top: 0;
    right: 0;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 24px;
    height: 24px;
    padding: 0;
    border: 1px solid transparent;
    border-radius: var(--radius-sm);
    background: transparent;
    color: var(--text-dim);
    cursor: pointer;
  }
  .answer-copy:hover { color: var(--text); background: var(--surface-subtle); }
  .answer-copy:focus-visible {
    outline: 2px solid var(--accent);
    outline-offset: 1px;
  }
  .answer-main {
    margin: 0;
    white-space: pre-wrap;
    overflow-wrap: anywhere;
    font-size: var(--font-size-subheading);
    letter-spacing: var(--tracking-head);
    line-height: var(--line-height-body);
    user-select: text;
    -webkit-user-select: text;
  }
  .answer-details { margin-top: 8px; }
  .answer-details summary,
  .tier-history > summary,
  .history-item > summary {
    cursor: pointer;
    color: var(--accent-ink);
    font-size: var(--font-size-control);
    font-weight: var(--font-weight-semibold);
  }
  .answer-details summary:focus-visible,
  .tier-history > summary:focus-visible,
  .history-item > summary:focus-visible {
    outline: 2px solid var(--accent);
    outline-offset: 2px;
    border-radius: var(--radius-sm);
  }
  .answer-details p,
  .history-answer {
    margin: 6px 0 0;
    white-space: pre-wrap;
    overflow-wrap: anywhere;
    font-size: var(--font-size-body);
    line-height: var(--line-height-body);
    user-select: text;
    -webkit-user-select: text;
  }
  .history-model { margin: 8px 0 0; }

  .drafting { display: flex; align-items: center; gap: 8px; }
  .typing { display: inline-flex; gap: 3px; }
  .typing span {
    width: 5px;
    height: 5px;
    border-radius: var(--radius-full);
    background: var(--text-dim);
    animation: blink 1.1s infinite ease-in-out;
  }
  .typing span:nth-child(2) { animation-delay: 0.18s; }
  .typing span:nth-child(3) { animation-delay: 0.36s; }
  @keyframes blink {
    0%, 100% { opacity: 0.25; }
    50% { opacity: 1; }
  }

  .tier-error {
    padding: 9px 10px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    flex-wrap: wrap;
    gap: 8px;
    font-size: var(--font-size-control);
    overflow-wrap: anywhere;
  }
  .tier-error div {
    min-width: 0;
    flex: 1 1 160px;
    display: flex;
    flex-direction: column;
    gap: 2px;
  }

  .tier-history { padding-top: 2px; }
  .history-list {
    margin: 6px 0 0;
    padding: 0;
    list-style: none;
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  .history-item {
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    padding: 7px 9px;
  }
  .history-item > summary { color: var(--text); }
  .history-body { position: relative; padding: 4px 26px 0 0; }

  @media (prefers-reduced-motion: reduce) {
    .typing span { animation: none; opacity: 0.7; }
  }
  :global(.motion-off) .typing span { animation: none; opacity: 0.7; }
</style>

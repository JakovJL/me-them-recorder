<script>
  import { createEventDispatcher } from 'svelte';
  import { Copy, Loader2 } from 'lucide-svelte';
  import { displayModel } from '../lib/format.js';
  import { t, msg } from '../lib/i18n.svelte.js';
  import { copyText } from '../lib/clipboard.js';
  import { showToast } from '../lib/bridge.js';
  import { isProviderSetupError } from '../lib/readiness.js';
  import { openProviderSettings } from '../lib/setup-path.js';
  import { ghostDraftView, ghostPriorCollapsed } from '../lib/ghost.js';
  import { answerPlainText } from '../lib/answer-markup.js';
  import AnswerText from './AnswerText.svelte';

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
  export let fullHint = '';
  export let hasWork = false;
  export let focused = false;
  // Full only: show the Quick text it continues above the continuation (the
  // Full-only view; with both cards visible Quick is already on screen).
  export let showLead = false;

  // Draft ownership (BUG-036): only the current attempt's own text is the
  // main answer. An older text stays visible exactly once, labelled as the
  // previous answer (earlier request) or the previous attempt (retry).
  $: draftView = ghostDraftView(slot);
  $: draftAnswer = slot.draft?.answer || '';
  $: draftDetails = slot.draft?.details || '';
  $: hasDraft = draftView.current;
  $: draftLead = slot.lead || '';
  $: draftText = joinAnswer(joinSpoken(draftLead, draftAnswer), draftDetails);
  $: priorEntry = lastEntryBefore(history, slot.attempt_id);
  // The stale slot text, when present, IS the previous answer: no second
  // history card repeats it. Otherwise the last finished answer stays below
  // while the next generation runs (or fails), or when nothing new exists.
  $: priorSource = draftView.stale
    ? { answer: joinSpoken(draftLead, draftAnswer), details: draftDetails, owner: slot.draft_owner, incomplete: draftView.incomplete, label: draftView.staleKind === 'attempt' ? 'ghost.previousAttempt' : 'ghost.previousAnswer', entry: null }
    : priorEntry && (slot.state === 'running' || slot.state === 'error' || !hasDraft)
      ? { answer: entryAnswer(priorEntry), details: entryDetails(priorEntry), owner: { request_id: String(priorEntry.request_id ?? ''), attempt_id: String(priorEntry.attempt_id ?? '') }, incomplete: false, label: 'ghost.previousAnswer', entry: priorEntry }
      : null;
  $: priorText = priorSource ? joinAnswer(priorSource.answer, priorSource.details) : '';
  // Until this attempt streams its own first text the previous answer stays
  // folded (the pane keeps its height, see GhostPanel), so an older answer,
  // including the Quick lead of an older Full, never reads as the new one.
  $: priorFolded = ghostPriorCollapsed(slot);
  // The reader's own toggle must survive the stream's frequent re-renders, so
  // the open state is a bound variable that resets only when `priorFolded`
  // itself flips (an `open={...}` attribute would be re-applied every update).
  let priorOpen = true;
  $: priorOpen = !priorFolded;
  $: waitingQuick = slot.state === 'running' && slot.phase === 'waiting_quick';
  // A finished continuation with no new story: say so instead of an empty card.
  $: nothingToAdd = slot.state === 'ready' && Boolean(slot.lead) && slot.draft_complete
    && !draftAnswer.trim() && !draftDetails.trim()
    && slot.draft_owner?.attempt_id === slot.attempt_id;
  // A continuing Full answers Quick's question; with both cards visible the
  // Quick card already shows it.
  $: showUnderstood = Boolean(slot.resolved_question) && (!slot.lead || showLead);

  function lastEntryBefore(entries, attemptId) {
    for (let index = entries.length - 1; index >= 0; index -= 1) {
      const entry = entries[index];
      if (!attemptId || String(entry?.attempt_id ?? '') !== String(attemptId)) return entry;
    }
    return null;
  }

  // A continuation is spoken right after its Quick lead; a blank line keeps
  // the lead's bullet list from swallowing the story (as the saved history).
  function joinSpoken(lead, answer) {
    return [lead, answer].map((part) => String(part || '').trim()).filter(Boolean).join('\n\n');
  }

  function joinAnswer(answer, details) {
    return [answer, details].map((part) => String(part || '').trim()).filter(Boolean).join('\n\n');
  }

  async function copyAnswer(markup, owner, card) {
    const text = answerPlainText(markup);
    const copied = await copyText(text);
    showToast($t(copied ? 'ghost.answerCopied' : 'ghost.copyFailed'), copied ? 'ok' : 'error');
    dispatch('copied', { tier, card, copied, owner: { ...(owner || {}) }, chars: text.length });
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
      {#if hasDraft && slot.revises_quick}<span class="flag">{$t('ghost.refinedAnswer')}</span>{/if}
      <span class="tier-state" role="status">
        {#if slot.state === 'running'}<Loader2 class="spin" size={12} />{/if}
        {#if slot.state === 'running'}
          {$t(waitingQuick ? 'ghost.waitingQuick' : 'interview.asking')}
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
      <span class="hint">{fullHint || $t('ghost.fullAutoNote')}</span>
    {:else}
      <button class="btn btn-primary btn-sm" type="button" on:click={() => dispatchAction('ask')} disabled={!canAsk}>
        {$t('ghost.getFull')}
      </button>
    {/if}
  </div>

  <div class="tier-content">
    {#if showUnderstood && (slot.state === 'running' || hasDraft)}
      <!-- The question this attempt understood (streams before its answer),
           so a misheard question is visible at once. Never copied. -->
      <p class="hint understood"><span class="understood-label">{$t('ghost.understoodAs')}:</span> {slot.resolved_question}</p>
    {/if}
    {#if hasDraft}
      <article class="answer-card" aria-live="off" data-card="current" data-attempt={slot.draft_owner?.attempt_id || ''}>
        {#if draftView.incomplete}<div class="eyebrow">{$t('ghost.incompleteAnswer')}</div>{/if}
        {#if draftText}
          <button
            class="answer-copy"
            type="button"
            aria-label={$t('ghost.copyAnswer')}
            title={$t('ghost.copyAnswer')}
            on:click={() => copyAnswer(draftText, slot.draft_owner, 'current')}
          ><Copy size={13} /></button>
        {/if}
        {#if draftLead && showLead}<div class="answer-lead"><AnswerText text={draftLead} /></div>{/if}
        {#if draftLead && draftAnswer}<div class="eyebrow continuation">{$t('ghost.continuation')}</div>{/if}
        {#if draftAnswer}<div class="answer-main"><AnswerText text={draftAnswer} /></div>{/if}
        {#if draftDetails}
          <details class="answer-details">
            <summary>{$t('interview.detailsLabel')}</summary>
            <div class="details-text"><AnswerText text={draftDetails} /></div>
          </details>
        {/if}
      </article>
    {/if}

    {#if nothingToAdd}
      <p class="hint nothing-to-add">{$t('ghost.nothingToAdd')}</p>
    {/if}

    {#if slot.state === 'running' && !hasDraft}
      <div class="hint drafting" role="status">
        <span class="typing" aria-hidden="true"><span></span><span></span><span></span></span>
        {$t(waitingQuick ? 'ghost.waitingQuick' : 'interview.asking')}
      </div>
    {/if}

    {#if priorSource}
      <details class="answer-card previous" bind:open={priorOpen} data-card="previous" data-folded={priorFolded ? 'true' : 'false'} data-attempt={priorSource.owner?.attempt_id || ''}>
        <summary class="eyebrow prior-summary">{$t(priorSource.label)}{#if priorSource.incomplete} · {$t('ghost.incompleteAnswer')}{/if}</summary>
        {#if priorText}
          <button
            class="answer-copy"
            type="button"
            aria-label={$t('ghost.copyAnswer')}
            title={$t('ghost.copyAnswer')}
            on:click={() => copyAnswer(priorText, priorSource.owner, 'previous')}
          ><Copy size={13} /></button>
        {/if}
        {#if priorSource.answer}<div class="answer-main"><AnswerText text={priorSource.answer} /></div>{/if}
        {#if priorSource.details}
          <details class="answer-details">
            <summary>{$t('interview.detailsLabel')}</summary>
            <div class="details-text"><AnswerText text={priorSource.details} /></div>
          </details>
        {/if}
        {#if priorSource.entry}
          <p class="hint history-model">{$t('interview.historyModel', { model: entryModel(priorSource.entry) })}</p>
        {/if}
      </details>
    {/if}

    {#if slot.state === 'error' || actionError}
      <div class="notice danger tier-error" role="alert">
        <div>
          <strong>{$t('interview.errorTitle')}</strong>
          <span>{$msg(slot.error || actionError)}</span>
        </div>
        {#if slot.state === 'error' && interactive}
          {#if isProviderSetupError(slot.error?.key)}
            <button class="btn btn-ghost btn-sm" type="button" on:click={() => openProviderSettings(slot.error.key)}>
              {$t('keys.enterKey')}
            </button>
          {/if}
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
                <summary>{entry.resolved_question || entry.question || ''}</summary>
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
                  {#if entryAnswer(entry)}<div class="history-answer"><AnswerText text={entryAnswer(entry)} /></div>{/if}
                  {#if entryDetails(entry)}
                    <details class="answer-details">
                      <summary>{$t('interview.detailsLabel')}</summary>
                      <div class="details-text"><AnswerText text={entryDetails(entry)} /></div>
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
  .prior-summary {
    cursor: pointer;
    margin-bottom: 4px;
  }
  .prior-summary:focus-visible {
    outline: 2px solid var(--accent);
    outline-offset: 2px;
    border-radius: var(--radius-sm);
  }
  .answer-card.previous:not([open]) .prior-summary { margin-bottom: 0; }
  .understood { margin: 0 0 6px; overflow-wrap: anywhere; }
  .understood-label { font-weight: var(--font-weight-semibold); }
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
    overflow-wrap: anywhere;
    font-size: var(--font-size-subheading);
    letter-spacing: var(--tracking-head);
    line-height: var(--line-height-body);
    user-select: text;
    -webkit-user-select: text;
  }
  .answer-lead {
    margin: 0 0 8px;
    overflow-wrap: anywhere;
    color: var(--text-dim);
    line-height: var(--line-height-body);
    user-select: text;
    -webkit-user-select: text;
  }
  .continuation { margin-bottom: 2px; }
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
  .details-text,
  .history-answer {
    margin: 6px 0 0;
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

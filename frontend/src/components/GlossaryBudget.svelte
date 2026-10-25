<script>
  import { AlertTriangle, BookOpen, Sparkles } from 'lucide-svelte';
  import { t } from '../lib/i18n.svelte.js';
  import {
    MAX_PROMPT_CHARS,
    MAX_TERMS,
    glossaryBudget,
  } from '../lib/glossary.js';

  // The meeting dialog's budget: the same honest glossaryBudget the inline
  // counter reads, laid out as two gauges so the 250-term and 1024-character
  // limits (and the terms that will not reach the model) are legible at a
  // glance. The compact counter stays on the recorder row and in the hub.
  export let entries = [];

  $: budget = glossaryBudget(entries);
  $: termsPct = Math.min(100, Math.round((budget.terms / MAX_TERMS) * 100));
  $: promptPct = Math.min(100, Math.round((budget.promptChars / MAX_PROMPT_CHARS) * 100));
  $: termsOver = budget.terms > MAX_TERMS;
  $: promptOver = budget.truncated;
</script>

<div class="glossary-budget" class:warn={termsOver || promptOver}>
  <div class="budget-card">
    <span class="budget-head">
      <BookOpen size={13} aria-hidden="true" />
      <span>{$t('glossary.counterTerms', { terms: budget.terms })}</span>
    </span>
    <div class="progress progress-sm">
      <span class="progress-fill budget-fill" class:warn={termsOver} style={`width:${termsPct}%`}></span>
    </div>
    {#if budget.included.length < budget.terms}
      <span class="budget-sub">
        {$t('glossary.counterBudget', { count: budget.included.length, total: budget.terms })}
      </span>
    {/if}
  </div>

  <div class="budget-card">
    <span class="budget-head">
      <Sparkles size={13} aria-hidden="true" />
      <span>{$t('glossary.budgetPrompt', { chars: budget.promptChars })}</span>
    </span>
    <div class="progress progress-sm">
      <span class="progress-fill budget-fill" class:warn={promptOver} style={`width:${promptPct}%`}></span>
    </div>
    {#if promptOver}
      <span class="budget-sub warn budget-warning" title={$t('glossary.counterTruncated')}>
        <AlertTriangle size={12} aria-hidden="true" />
        {$t('glossary.counterExcluded', { count: budget.excluded.length })}
      </span>
    {/if}
  </div>
</div>

<style>
  .glossary-budget {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 10px;
  }
  .budget-card {
    display: flex;
    flex-direction: column;
    gap: 7px;
    min-width: 0;
    padding: 10px 12px;
    border: 1px solid var(--border);
    border-radius: var(--radius-md);
    background: var(--surface-subtle);
  }
  .budget-head {
    display: flex;
    align-items: center;
    gap: 7px;
    min-width: 0;
    color: var(--text);
    font-size: var(--font-size-caption);
    font-variant-numeric: tabular-nums;
  }
  .budget-head :global(svg) { flex: none; color: var(--text-dim); }
  .budget-head span {
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .budget-sub {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    color: var(--text-dim);
    font-size: var(--font-size-micro);
    font-variant-numeric: tabular-nums;
  }
  .budget-sub.warn { color: var(--warning-text); }
  .budget-sub :global(svg) { flex: none; }
  .budget-fill { min-width: 4px; }
  .glossary-budget.warn .budget-head { color: var(--warning-text); }
  .glossary-budget.warn .budget-head :global(svg) { color: var(--warning-text); }
  .progress-fill.warn { background: var(--warning-text); }
  @media (max-width: 560px) {
    .glossary-budget { grid-template-columns: minmax(0, 1fr); }
  }
</style>

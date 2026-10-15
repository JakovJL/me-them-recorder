<script>
  import { t } from '../lib/i18n.svelte.js';
  import { entryExcluded, glossaryBudget, normalizeTemplateEntries } from '../lib/glossary.js';

  // Honest budget readout for any glossary editing surface: the flat term
  // count is uncapped (312/250 is a valid warning state) and the character
  // count simulates the backend prompt. Entries beyond the budget are still
  // saved and still rewritten by Apply; entries excluded from the prompt are
  // counted separately and never hidden.
  export let entries = [];
  // Tight surfaces (the recorder panel) render one line: terms + how many
  // reach the model. The prompt fraction always measures the already-
  // truncated prompt, so inline it reads as "fits" — it moves to the title
  // tooltip together with the long truncation note.
  export let compact = false;

  $: budget = glossaryBudget(entries);
  // Count over the normalized list so the number agrees with the budget's
  // deduplicated view of the same data.
  $: excludedCount = normalizeTemplateEntries(entries).filter(entryExcluded).length;
  $: tooltip = compact
    ? [
        $t('glossary.counterPrompt', { chars: budget.promptChars }),
        budget.truncated ? $t('glossary.counterTruncated') : '',
      ]
        .filter(Boolean)
        .join(' · ')
    : '';
</script>

<span class="hint glossary-counter" class:warn={budget.truncated} title={tooltip || null}>
  {#if compact}
    {$t('glossary.counterTerms', { terms: budget.terms })}{#if budget.terms} ·
      {$t('glossary.counterBudget', { count: budget.included.length, total: budget.terms })}{/if}{#if excludedCount} ·
      {$t('glossary.counterExcluded', { count: excludedCount })}{/if}
  {:else}
    {$t('glossary.counterTerms', { terms: budget.terms })} ·
    {$t('glossary.counterPrompt', { chars: budget.promptChars })}{#if budget.terms} ·
      {$t('glossary.counterBudget', { count: budget.included.length, total: budget.terms })}{/if}{#if excludedCount} ·
      {$t('glossary.counterExcluded', { count: excludedCount })}{/if}{#if budget.truncated} ·
      {$t('glossary.counterTruncated')}{/if}
  {/if}
</span>

<style>
  .glossary-counter { display: inline; font-variant-numeric: tabular-nums; }
</style>

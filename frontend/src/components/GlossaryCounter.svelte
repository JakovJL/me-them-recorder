<script>
  import { t } from '../lib/i18n.svelte.js';
  import { glossaryPromptStats } from '../lib/glossary.js';

  // Honest budget readout for any glossary editing surface: the flat term
  // count is uncapped (312/250 is a valid warning state) and the character
  // count simulates the backend prompt. Entries beyond the budget are still
  // saved and still rewritten by Apply.
  export let entries = [];

  $: stats = glossaryPromptStats(entries);
</script>

<span class="hint glossary-counter" class:warn={stats.truncated}>
  {$t('glossary.counterTerms', { terms: stats.terms })} ·
  {$t('glossary.counterPrompt', { chars: stats.promptChars })}{#if stats.truncated} ·
  {$t('glossary.counterTruncated')}{/if}
</span>

<style>
  .glossary-counter { display: inline; }
</style>

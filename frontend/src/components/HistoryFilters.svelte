<script>
  import { Search, X } from 'lucide-svelte';
  import { meetings } from '../lib/store.js';
  import { t } from '../lib/i18n.svelte.js';
  import { formatDuration } from '../lib/format.js';
  import {
    historyQuery, historyDate, historyFlags, historyPerson,
    historyPeople, historyFlagCounts, historyTotals,
  } from '../lib/history-filters.js';
  import MeetingsCalendar from './MeetingsCalendar.svelte';

  // The sidebar while History is open: the archive's own filters instead of
  // the recording rack. Every control edits the shared history-filters
  // stores; HistoryView lists what passes them.
  $: people = historyPeople($meetings);
  $: flagCounts = historyFlagCounts($meetings);
  $: totals = historyTotals($meetings);
  const FLAGS = [
    { key: 'summary', labelKey: 'history.filterSummary' },
    { key: 'qa', labelKey: 'history.filterQa' },
    { key: 'drafts', labelKey: 'history.filterDrafts' },
  ];

  function toggleFlag(key) {
    historyFlags.update((flags) => ({ ...flags, [key]: !flags[key] }));
  }

  function selectDay(key) {
    historyDate.update((current) => (current === key ? null : key));
  }

  function togglePerson(name) {
    historyPerson.update((current) => (current === name ? '' : name));
  }
</script>

<div class="history-filters">
  <div class="group">
    <label class="eyebrow" for="history-search">{$t('history.filterSearch')}</label>
    <div class="search focus-halo" class:filled={$historyQuery}>
      <Search size={14} aria-hidden="true" />
      <input
        id="history-search"
        type="search"
        bind:value={$historyQuery}
        placeholder={$t('history.searchPlaceholder')}
        autocomplete="off"
      />
      {#if $historyQuery}
        <button class="clear" type="button" on:click={() => historyQuery.set('')}
          aria-label={$t('history.clearSearch')} title={$t('history.clearSearch')}><X size={13} /></button>
      {/if}
    </div>
  </div>

  <MeetingsCalendar embedded selectedDate={$historyDate} on:select={(e) => selectDay(e.detail)} />

  <div class="group">
    <span class="eyebrow">{$t('history.filterShow')}</span>
    <div class="chips">
      {#each FLAGS as flag (flag.key)}
        <button
          class="chip"
          class:active={$historyFlags[flag.key]}
          type="button"
          aria-pressed={$historyFlags[flag.key]}
          disabled={!flagCounts[flag.key] && !$historyFlags[flag.key]}
          on:click={() => toggleFlag(flag.key)}
        >{$t(flag.labelKey)} <span class="n">{flagCounts[flag.key]}</span></button>
      {/each}
    </div>
  </div>

  {#if people.length}
    <div class="group">
      <span class="eyebrow">{$t('history.filterPeople')}</span>
      <div class="chips">
        {#each people as person (person.name)}
          <button
            class="chip"
            class:active={$historyPerson === person.name}
            type="button"
            aria-pressed={$historyPerson === person.name}
            on:click={() => togglePerson(person.name)}
          >{person.name} <span class="n">{person.count}</span></button>
        {/each}
      </div>
    </div>
  {/if}

  {#if totals.count}
    <p class="stat">
      <span>{$t('history.archiveTotal')}</span>
      <b>{$t('history.archiveTotalValue', { count: totals.count, duration: formatDuration(totals.seconds) })}</b>
    </p>
  {/if}
</div>

<style>
  .history-filters { display: flex; flex-direction: column; gap: 14px; min-width: 0; }
  .group { display: flex; flex-direction: column; gap: 7px; min-width: 0; }
  .search {
    height: 32px; display: flex; align-items: center; gap: 8px; padding: 0 6px 0 10px;
    border: 1px solid var(--border); border-radius: var(--radius-sm); background: var(--bg-elev-2);
    color: var(--text-dim);
  }
  .search.filled { border-color: var(--accent-border-mid); }
  .search input {
    flex: 1; min-width: 0; height: 100%; padding: 0; border: 0; background: transparent;
    color: var(--text); font: inherit; font-size: var(--font-size-control); outline: none;
  }
  .search input::-webkit-search-cancel-button { display: none; }
  .clear {
    flex: 0 0 22px; width: 22px; height: 22px; padding: 0; display: grid; place-items: center;
    border: 0; border-radius: var(--radius-sm); background: transparent; color: var(--text-dim);
  }
  .clear:hover { color: var(--text); background: var(--hover-quiet); }
  .chips { display: flex; flex-wrap: wrap; gap: 5px; }
  .chip {
    min-height: 24px; display: inline-flex; align-items: center; gap: 5px; padding: 0 9px;
    border: 1px solid var(--border); border-radius: var(--radius-full); background: transparent;
    color: var(--text-dim); font-size: var(--font-size-caption);
  }
  .chip:hover:not(:disabled) { color: var(--text); border-color: var(--accent-border-mid); }
  .chip.active { border-color: var(--accent); background: rgba(var(--accent-rgb), 0.12); color: var(--accent-ink); }
  .chip:disabled { opacity: 0.45; }
  .n { font-family: var(--font-mono); font-size: var(--font-size-micro); opacity: 0.8; }
  .stat {
    margin: 0; padding: 0 2px; display: flex; justify-content: space-between; gap: 8px;
    color: var(--text-dim); font-size: var(--font-size-caption);
  }
  .stat b { color: var(--text); font-weight: var(--font-weight-medium); font-family: var(--font-mono); font-variant-numeric: tabular-nums; }
</style>

<script>
  import { createEventDispatcher } from 'svelte';
  import { Calendar, ChevronLeft, ChevronRight } from 'lucide-svelte';
  import { t, nt, locale } from '../lib/i18n.svelte.js';
  import { meetings } from '../lib/store.js';
  import {
    dateLabel, dayHeat, dayKey, meetingsByDay, monthGrid, monthLabel, shiftMonth, weekdayLabels,
  } from '../lib/calendar.js';

  // YYYY-MM-DD day selected in the parent HistoryView, or null for "all days".
  export let selectedDate = null;

  const dispatch = createEventDispatcher();

  let open = false;
  // Visible month (first day of month). Reset to the current month whenever
  // the panel opens, per the "show the current month right away" requirement.
  let cursor = (() => {
    const now = new Date();
    return { year: now.getFullYear(), month: now.getMonth() };
  })();

  $: counts = meetingsByDay($meetings);
  $: grid = monthGrid(cursor.year, cursor.month);
  $: todayKey = dayKey(new Date());
  $: weekdays = weekdayLabels($locale);

  function toggle() {
    open = !open;
    if (open) {
      const now = new Date();
      cursor = { year: now.getFullYear(), month: now.getMonth() };
    }
  }

  function shift(delta) {
    cursor = shiftMonth(cursor.year, cursor.month, delta);
  }

  function goToday() {
    const now = new Date();
    cursor = { year: now.getFullYear(), month: now.getMonth() };
  }

  function selectDay(key) {
    dispatch('select', key);
  }
</script>

<section class="calendar-section">
  <button
    class="btn btn-ghost calendar-toggle"
    class:open={open}
    class:has-filter={selectedDate}
    on:click={toggle}
    aria-expanded={open}
    aria-controls="meetings-calendar-panel"
  >
    <Calendar size={15} />
    <span>{$t('history.calendar')}</span>
    {#if selectedDate}<span class="filter-dot" aria-hidden="true"></span>{/if}
  </button>

  {#if open}
    <div id="meetings-calendar-panel" class="calendar-panel card">
      <header class="cal-head">
        <button
          class="btn btn-icon btn-sm nav"
          on:click={() => shift(-1)}
          aria-label={$t('history.calendarPrevMonth')}
          title={$t('history.calendarPrevMonth')}
        ><ChevronLeft size={15} /></button>
        <strong>{monthLabel(cursor.year, cursor.month, $locale)}</strong>
        <button
          class="btn btn-icon btn-sm nav"
          on:click={() => shift(1)}
          aria-label={$t('history.calendarNextMonth')}
          title={$t('history.calendarNextMonth')}
        ><ChevronRight size={15} /></button>
        <button class="btn btn-sm btn-ghost today" on:click={goToday}>{$t('history.calendarToday')}</button>
      </header>
      <div class="cal-weekdays" aria-hidden="true">
        {#each weekdays as label}<span>{label}</span>{/each}
      </div>
      <div class="cal-grid" role="grid" aria-label={monthLabel(cursor.year, cursor.month, $locale)}>
        {#each grid as cell, i (cell.key || `blank-${i}`)}
          {#if cell.key}
            {@const count = counts[cell.key] || 0}
            {@const heat = dayHeat(count)}
            <button
              class="day"
              class:heat-1={heat === 1}
              class:heat-2={heat === 2}
              class:heat-3={heat === 3}
              class:heat-4={heat === 4}
              class:today={cell.key === todayKey}
              class:selected={cell.key === selectedDate}
              role="gridcell"
              aria-label={$nt('history.calendarDayMeetings', count, {
                date: dateLabel(cell.key, $locale),
                count,
              })}
              title={$nt('history.calendarDayMeetings', count, {
                date: dateLabel(cell.key, $locale),
                count,
              })}
              on:click={() => selectDay(cell.key)}
            >{cell.day}</button>
          {:else}
            <span class="day blank" role="gridcell" aria-hidden="true"></span>
          {/if}
        {/each}
      </div>
    </div>
  {/if}
</section>

<style>
  .calendar-section { margin: 16px 0 0; display: flex; flex-direction: column; }

  .calendar-toggle { align-self: flex-start; }
  .calendar-toggle:hover:not(:disabled), .calendar-toggle.open { border-color: var(--accent); }
  .calendar-toggle.has-filter { color: var(--accent-hover); border-color: rgba(99, 102, 241, 0.55); }
  .filter-dot {
    width: 7px; height: 7px; border-radius: 50%;
    background: var(--accent-hover);
  }

  .calendar-panel {
    /* Golden heat ramp for the day numbers (dark theme). The light theme
       override below swaps in darker golds that stay readable on white. */
    --heat-1: #c9a24b;
    --heat-2: #dfb257;
    --heat-3: #efc05e;
    --heat-4: #ffd97a;
    width: min(340px, 100%);
    margin-top: 10px;
    padding: 10px;
    animation: panelIn 0.16s ease;
  }
  :global(:root[data-theme="light"]) .calendar-panel {
    --heat-1: #8f6c1e;
    --heat-2: #a67c22;
    --heat-3: #bf8f26;
    --heat-4: #d19f2c;
  }
  @keyframes panelIn { from { opacity: 0; transform: translateY(-4px); } to { opacity: 1; transform: none; } }

  .cal-head { display: flex; align-items: center; gap: 4px; margin-bottom: 8px; }
  .cal-head strong { flex: 1; text-align: center; font-size: var(--font-size-body); font-weight: var(--font-weight-semibold); }
  .nav { color: var(--text-dim); }
  .nav:hover { color: var(--text); }
  .today { color: var(--text-dim); }
  .today:hover { color: var(--text); }

  .cal-weekdays, .cal-grid { display: grid; grid-template-columns: repeat(7, 1fr); gap: 3px; }
  .cal-weekdays { margin-bottom: 4px; }
  .cal-weekdays span { text-align: center; color: var(--text-dim); font-size: var(--font-size-caption); }

  .day {
    min-width: 0;
    aspect-ratio: 1;
    display: grid;
    place-items: center;
    border-radius: var(--radius-sm);
    background: transparent;
    color: var(--text);
    font-size: var(--font-size-control);
    font-variant-numeric: tabular-nums;
  }
  .day.blank { cursor: default; }
  .day:hover:not(.blank) { background: var(--surface-subtle); }
  .day.today { box-shadow: inset 0 0 0 1px var(--accent); }
  .day.selected { box-shadow: inset 0 0 0 2px var(--accent-hover); background: color-mix(in srgb, var(--accent) 10%, transparent); }
  /* Heat lives on the number only: the more meetings in a day, the warmer and
     brighter the digit, with a soft glow on the busiest days. The cell
     background stays neutral, so busy days read as golden numbers instead of
     yellow blocks. */
  .day.heat-1 { color: var(--heat-1); }
  .day.heat-2 { color: var(--heat-2); }
  .day.heat-3 { color: var(--heat-3); font-weight: var(--font-weight-medium); }
  .day.heat-4 { color: var(--heat-4); font-weight: var(--font-weight-semibold); text-shadow: 0 0 7px color-mix(in srgb, var(--heat-4) 55%, transparent); }
  @media (prefers-reduced-motion: reduce) { .calendar-panel { animation: none; } }
</style>

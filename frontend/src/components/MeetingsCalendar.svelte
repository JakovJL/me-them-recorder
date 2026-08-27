<script>
  import { createEventDispatcher } from 'svelte';
  import { Calendar, ChevronLeft, ChevronRight } from 'lucide-svelte';
  import { t, nt, locale } from '../lib/i18n.svelte.js';
  import { meetings } from '../lib/store.js';
  import Expandable from './Expandable.svelte';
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
  // Re-keyed on month change so the grid replays the quiet .mount-fade
  // entrance (killed by motion-off / prefers-reduced-motion).
  $: monthKey = `${cursor.year}-${cursor.month}`;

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

  <Expandable open={open}>
    <div id="meetings-calendar-panel" class="calendar-panel">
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
      {#key monthKey}
        <div class="cal-mount mount-fade">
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
      {/key}
    </div>
  </Expandable>
</section>

<style>
  .calendar-section { margin: 16px 0 0; display: flex; flex-direction: column; }

  .calendar-toggle { align-self: flex-start; }
  .calendar-toggle:hover:not(:disabled), .calendar-toggle.open { border-color: var(--accent); }
  .calendar-toggle.has-filter { color: var(--accent-ink); border-color: rgba(var(--accent-rgb), 0.55); }
  .filter-dot {
    width: 7px; height: 7px; border-radius: 50%;
    background: var(--accent);
  }

  .calendar-panel {
    /* Heat digits follow the ACTIVE style's accent-as-text ink — indigo in
       the indigo themes, amber in the studio console — instead of a fixed
       gold ramp that fought the indigo palette. Weak steps mix the ink
       toward text-dim; the top step is the full ink carried by weight, glow
       and cell tint, so both themes keep AA-readable digits. */
    --heat-1: color-mix(in srgb, var(--accent-ink) 45%, var(--text-dim));
    --heat-2: color-mix(in srgb, var(--accent-ink) 70%, var(--text-dim));
    --heat-3: var(--accent-ink);
    --heat-4: var(--accent-ink);
    width: min(340px, 100%);
    /* Centered in the column: at full window width the plate otherwise hugs
       the left edge and strands ~400px of empty space to its right. */
    margin: 10px auto 0;
    padding: 12px;
    /* The same engraved module face as the sidebar racks: card fill, hairline
       top highlight, soft shadow — the calendar reads as a desk plate rather
       than a floating web picker. */
    background: var(--card-bg);
    border: 1px solid var(--border);
    border-radius: var(--radius-md);
    box-shadow: var(--shadow-soft), inset 0 1px 0 rgba(var(--track-rgb), 0.05);
  }
  .cal-head { display: flex; align-items: center; gap: 4px; margin-bottom: 8px; }
  .cal-head strong {
    flex: 1; text-align: center;
    /* The month is a mono date readout, like the recorder timecode. */
    font-family: var(--font-mono);
    font-size: var(--font-size-body);
    font-weight: var(--font-weight-semibold);
    letter-spacing: 0.06em;
    text-transform: uppercase;
  }
  .nav { color: var(--text-dim); }
  .nav:hover { color: var(--text); }
  .today {
    color: var(--text-dim);
    font-family: var(--font-mono);
    font-size: var(--font-size-micro);
    font-weight: var(--font-weight-medium);
    letter-spacing: var(--tracking-label);
    text-transform: uppercase;
  }
  .today:hover { color: var(--accent-ink); }

  .cal-weekdays, .cal-grid { display: grid; grid-template-columns: repeat(7, 1fr); gap: 3px; }
  .cal-weekdays { margin-bottom: 4px; }
  /* Silk-screen weekday initials: mono, uppercase, tracked — the label voice
     of the desk. */
  .cal-weekdays span {
    text-align: center;
    font-family: var(--font-mono);
    font-size: var(--font-size-micro);
    font-weight: var(--font-weight-medium);
    letter-spacing: var(--tracking-label);
    text-transform: uppercase;
    color: var(--text-dim);
  }

  .day {
    min-width: 0;
    aspect-ratio: 1;
    display: grid;
    place-items: center;
    border-radius: var(--radius-sm);
    background: transparent;
    color: var(--text);
    /* Day numerals in the timecode face: the grid reads as a date plate. */
    font-family: var(--font-mono);
    font-size: var(--font-size-control);
    font-variant-numeric: tabular-nums;
  }
  .day.blank { cursor: default; }
  .day:hover:not(.blank) { background: var(--surface-subtle); }
  .day.today { box-shadow: inset 0 0 0 1px var(--accent); }
  .day.selected { box-shadow: inset 0 0 0 2px var(--accent); background: color-mix(in srgb, var(--accent) 10%, transparent); }
  /* Heat lives on the number first: the more meetings in a day, the warmer and
     brighter the digit. A faint cell tint of the same gold adds a second,
     luminance-independent cue (the digit color alone was easy to misread),
     kept weak enough that busy days stay golden numbers, not yellow blocks. */
  .day.heat-1 { color: var(--heat-1); background: color-mix(in srgb, var(--heat-1) 8%, transparent); }
  .day.heat-2 { color: var(--heat-2); background: color-mix(in srgb, var(--heat-2) 14%, transparent); }
  .day.heat-3 { color: var(--heat-3); font-weight: var(--font-weight-medium); background: color-mix(in srgb, var(--heat-3) 22%, transparent); }
  .day.heat-4 { color: var(--heat-4); font-weight: var(--font-weight-semibold); text-shadow: 0 0 7px color-mix(in srgb, var(--heat-4) 55%, transparent); background: color-mix(in srgb, var(--heat-4) 30%, transparent); }
</style>

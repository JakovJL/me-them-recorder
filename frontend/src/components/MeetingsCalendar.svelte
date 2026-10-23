<script>
  import { createEventDispatcher, onMount, tick } from 'svelte';
  import { Calendar, ChevronLeft, ChevronRight } from 'lucide-svelte';
  import { t, nt, locale } from '../lib/i18n.svelte.js';
  import { meetings } from '../lib/store.js';
  import Expandable from './Expandable.svelte';
  import {
    dateLabel, dayHeat, dayKey, meetingsByDay, monthWeeks, monthLabel, shiftMonth, weekdayLabels, watchTodayKey,
  } from '../lib/calendar.js';

  // YYYY-MM-DD day selected in the parent HistoryView, or null for "all days".
  export let selectedDate = null;
  // Embedded in the History sidebar: always open, no toggle or filter row,
  // and the plate fills the narrow column.
  export let embedded = false;

  const dispatch = createEventDispatcher();

  let open = embedded;
  // Visible month (first day of month). Reset to the current month whenever
  // the panel opens, per the "show the current month right away" requirement.
  let cursor = (() => {
    const now = new Date();
    return { year: now.getFullYear(), month: now.getMonth() };
  })();
  // Day to focus after the next month render (arrow navigation that crossed
  // a month edge): the {#key} remount destroys the focused button, so the
  // focus request waits for the fresh DOM. Cleared once consumed.
  let pendingFocusKey = null;
  let gridEl = null;
  // "Today" follows the wall clock: refreshed on mount, at each local
  // midnight, and when the window becomes visible again (sleeping machines
  // skip timers).
  let todayKey = dayKey(new Date());

  $: counts = meetingsByDay($meetings);
  $: weeks = monthWeeks(cursor.year, cursor.month);
  $: weekdays = weekdayLabels($locale);
  // Re-keyed on month change so the grid replays the quiet .mount-fade
  // entrance (killed by motion-off / prefers-reduced-motion).
  $: monthKey = `${cursor.year}-${cursor.month}`;
  // Roving tabindex anchor: the selected day when visible, else today, else
  // the first of the month — exactly one day button per grid is tabbable.
  $: dayCells = weeks.flat().filter((cell) => cell.key);
  $: rovingKey = dayCells.some((c) => c.key === selectedDate)
    ? selectedDate
    : dayCells.some((c) => c.key === todayKey)
      ? todayKey
      : dayCells[0]?.key || null;
  // Focus hand-off after a month remount (see pendingFocusKey).
  $: if (pendingFocusKey) {
    const key = pendingFocusKey;
    pendingFocusKey = null;
    focusDayNow(key);
  }

  onMount(() => watchTodayKey((key) => (todayKey = key)));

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

  async function focusDayNow(key) {
    await tick();
    gridEl?.querySelector(`[data-day="${key}"]`)?.focus();
  }

  // APG calendar keys on the day buttons: arrows step a day / a week, Home /
  // End jump to the week's first / last day. Crossing a month edge switches
  // the month and moves focus to the same date in the fresh grid; the month
  // nav buttons keep focus on themselves.
  function onGridKeydown(event) {
    const button = event.target.closest?.('.day:not(.blank)');
    if (!button) return;
    const [year, month, day] = button.dataset.day.split('-').map(Number);
    const date = new Date(year, month - 1, day);
    let target = null;
    switch (event.key) {
      case 'ArrowLeft': target = new Date(year, month - 1, day - 1); break;
      case 'ArrowRight': target = new Date(year, month - 1, day + 1); break;
      case 'ArrowUp': target = new Date(year, month - 1, day - 7); break;
      case 'ArrowDown': target = new Date(year, month - 1, day + 7); break;
      case 'Home': target = new Date(year, month - 1, day - ((date.getDay() + 6) % 7)); break;
      case 'End': target = new Date(year, month - 1, day - ((date.getDay() + 6) % 7) + 6); break;
      default: return;
    }
    event.preventDefault();
    const key = dayKey(target);
    if (target.getFullYear() !== cursor.year || target.getMonth() !== cursor.month) {
      pendingFocusKey = key;
      cursor = { year: target.getFullYear(), month: target.getMonth() };
    } else {
      focusDayNow(key);
    }
  }
</script>

<section class="calendar-section" class:embedded>
  {#if !embedded}
  <div class="calendar-controls">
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
      {#if selectedDate}<span class="lamp accent" aria-hidden="true"></span>{/if}
    </button>
    <slot name="filters" />
  </div>
  {/if}

  <Expandable open={open || embedded}>
    <div id="meetings-calendar-panel" class="calendar-panel panel">
      <header class="cal-head">
        <button
          class="btn btn-icon btn-sm nav"
          on:click={() => shift(-1)}
          aria-label={$t('history.calendarPrevMonth')}
          title={$t('history.calendarPrevMonth')}
        ><ChevronLeft size={15} /></button>
        <!-- aria-live: a month switched from the nav buttons (focus stays on
             them) is still announced to assistive tech. -->
        <strong aria-live="polite">{monthLabel(cursor.year, cursor.month, $locale)}</strong>
        <button
          class="btn btn-icon btn-sm nav"
          on:click={() => shift(1)}
          aria-label={$t('history.calendarNextMonth')}
          title={$t('history.calendarNextMonth')}
        ><ChevronRight size={15} /></button>
        <button class="btn btn-sm btn-ghost today eyebrow" on:click={goToday}>{$t('history.calendarToday')}</button>
      </header>
      {#key monthKey}
        <div class="cal-mount mount-fade">
          <div class="cal-weekdays" aria-hidden="true">
            {#each weekdays as label}<span class="eyebrow">{label}</span>{/each}
          </div>
          <div
            class="cal-grid"
            role="grid"
            aria-label={monthLabel(cursor.year, cursor.month, $locale)}
            bind:this={gridEl}
            on:keydown={onGridKeydown}
          >
            {#each weeks as week}
              <div class="cal-row" role="row">
                {#each week as cell}
                  {#if cell.key}
                    {@const count = counts[cell.key] || 0}
                    {@const heat = dayHeat(count)}
                    <div
                      class="cal-cell"
                      role="gridcell"
                      aria-selected={cell.key === selectedDate || undefined}
                      aria-current={cell.key === todayKey ? 'date' : undefined}
                    >
                      <button
                        class="day"
                        class:heat-1={heat === 1}
                        class:heat-2={heat === 2}
                        class:heat-3={heat === 3}
                        class:heat-4={heat === 4}
                        class:today={cell.key === todayKey}
                        class:selected={cell.key === selectedDate}
                        data-day={cell.key}
                        tabindex={cell.key === rovingKey ? 0 : -1}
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
                    </div>
                  {:else}
                    <div class="cal-cell" role="gridcell"><span class="day blank" aria-hidden="true"></span></div>
                  {/if}
                {/each}
              </div>
            {/each}
          </div>
        </div>
      {/key}
    </div>
  </Expandable>
</section>

<style>
  .calendar-section { margin: 16px 0 0; display: flex; flex-direction: column; }
  .calendar-section.embedded { margin: 0; }
  .calendar-section.embedded .calendar-panel { width: 100%; margin: 0; padding: 9px; box-sizing: border-box; }
  .calendar-section.embedded .cal-head strong { font-size: var(--font-size-control); }

  /* The calendar toggle and the History recency filter share one row; the
     filter wraps under the toggle on narrow panes. */
  .calendar-controls { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }

  .calendar-toggle { align-self: flex-start; }
  .calendar-toggle:hover:not(:disabled), .calendar-toggle.open { border-color: var(--accent); }
  .calendar-toggle:active:not(:disabled) { background: var(--hover-quiet); }
  .calendar-toggle.has-filter { color: var(--accent-ink); border-color: var(--accent-border-mid); }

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
  .nav:active { color: var(--accent-ink); }
  .today:hover { color: var(--accent-ink); }

  .cal-weekdays, .cal-grid { display: grid; grid-template-columns: repeat(7, 1fr); gap: 3px; }
  .cal-weekdays { margin-bottom: 4px; }
  /* One role="row" per calendar week; rows lay out through the parent grid. */
  .cal-row { display: contents; }
  /* Silk-screen weekday initials: mono, uppercase, tracked — the label voice
     of the desk. */
  .cal-weekdays span {
    text-align: center;
  }

  .cal-cell { min-width: 0; aspect-ratio: 1; display: grid; }

  .day {
    width: 100%;
    height: 100%;
    min-width: 0;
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
  .day:not(.blank):hover { background: var(--surface-subtle); }
  .day:not(.blank):active { background: var(--surface-chip); }
  /* Roving focus ring in the same accent inset the selected day uses. */
  .day:not(.blank):focus-visible { box-shadow: inset 0 0 0 2px var(--accent-ink); outline: none; }
  /* "Today" is the wall-clock marker; .selected is the user's active filter. */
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

<script>
  import { onMount } from 'svelte';
  import {
    AudioLines, BookOpen, Briefcase, Calendar as CalendarIcon, ChevronRight, Clock3, Coffee, Copy, FileText, MessageCircle, Mic, NotebookText, Pencil, RefreshCw, Search, Sparkles, Trash2, Users,
  } from 'lucide-svelte';
  import MeetingsCalendar from './MeetingsCalendar.svelte';
  import EmptyState from './EmptyState.svelte';
  import ConfirmDialog from './ConfirmDialog.svelte';
  import { meetingDay, dateLabel } from '../lib/calendar.js';
  import { meetingVisual } from '../lib/meeting-visual.js';

  // Glyph pool for the per-meeting history chip; the hue lives in CSS
  // (.mv-0 … .mv-9). Indexes come from the stable stem hash in
  // lib/meeting-visual.js, so each meeting keeps its look across visits.
  const MEETING_GLYPHS = [FileText, NotebookText, Mic, Users, Briefcase, Coffee, AudioLines, BookOpen];
  import {
    meetings, recState, settings, transcriptionState, analysisState, questionState,
  } from '../lib/store.js';
  import { call, showToast } from '../lib/bridge.js';
  import { t, msg, locale } from '../lib/i18n.svelte.js';
  import { formatDateTime, formatDuration } from '../lib/format.js';

  let search = '';
  let refreshing = false;
  let opening = '';
  // Native window.confirm / window.prompt draw outside the app's CSS theme, so
  // delete and rename go through themed ConfirmDialog instances instead. The
  // target meeting is kept in state; null closes the dialog.
  let deleteTarget = null;
  let renameTarget = null;
  let metaBusy = false;
  // YYYY-MM-DD chosen in the calendar panel; null shows all meetings. Combined
  // with the text search as AND (search runs inside the selected day).
  let selectedDate = null;

  // Opening a meeting stays available while an analysis/Q&A runs in the
  // background (the job saves its result for the meeting it belongs to);
  // deleting still waits for every job to finish.
  $: busy = ['recording', 'paused', 'saving', 'save_error'].includes($recState)
    || $transcriptionState === 'running';
  $: locked = busy || $analysisState === 'running' || $questionState === 'running';
  $: query = search.trim().toLocaleLowerCase();
  $: dayMeetings = selectedDate
    ? $meetings.filter((meeting) => meetingDay(meeting) === selectedDate)
    : $meetings;
  $: filtered = dayMeetings.filter((meeting) => {
    if (!query) return true;
    const haystack = [
      meeting.stem || '',
      meeting.title || '',
      meeting.excerpt || '',
      meeting.saved_at || '',
      formatDateTime(meeting.saved_at, $locale),
      ...(meeting.speakers || []),
    ].join(' ').toLocaleLowerCase();
    return haystack.includes(query);
  });

  // Clicking the already-selected day toggles the filter back off.
  function onSelectDay(key) {
    selectedDate = selectedDate === key ? null : key;
  }

  async function refreshMeetings() {
    refreshing = true;
    try {
      const result = await call('list_meetings');
      if (result.ok) meetings.set(result.meetings || []);
      else showToast($t('history.refreshFailed', { error: $msg(result.error) }), 'error');
    } catch (error) {
      showToast($t('history.refreshFailed', { error: error?.message || error }), 'error');
    } finally {
      refreshing = false;
    }
  }

  async function openMeeting(meeting) {
    if (busy || opening) return;
    opening = meeting.stem;
    try {
      const result = await call('load_meeting', meeting.stem);
      if (!result.ok) showToast($t('history.openFailed', { error: $msg(result.error) }), 'error');
    } catch (error) {
      showToast($t('history.openFailed', { error: error?.message || error }), 'error');
    } finally {
      opening = '';
    }
  }

  function deleteMeeting(meeting, event) {
    event.stopPropagation();
    if (locked) return;
    deleteTarget = meeting;
  }

  async function confirmDelete() {
    if (!deleteTarget || metaBusy) return;
    const meeting = deleteTarget;
    metaBusy = true;
    try {
      const result = await call('delete_meeting', meeting.stem);
      if (result.ok) {
        meetings.update((list) => list.filter((m) => m.stem !== meeting.stem));
        showToast($t('history.deleted'), 'ok');
        deleteTarget = null;
      } else {
        showToast($t('history.deleteFailed', { error: $msg(result.error) }), 'error');
      }
    } catch (error) {
      showToast($t('history.deleteFailed', { error: error?.message || error }), 'error');
    } finally {
      metaBusy = false;
    }
  }

  async function copyMeeting(meeting, event) {
    event.stopPropagation();
    try {
      const result = await call('copy_saved_meeting', meeting.stem);
      showToast(
        result?.ok
          ? $t('transcript.copied')
          : $t('transcript.copyFailed', { error: $msg(result?.error) }),
        result?.ok ? 'info' : 'error',
      );
    } catch (error) {
      showToast($t('transcript.copyError', { error: error?.message || error }), 'error');
    }
  }

  function renameMeeting(meeting, event) {
    event.stopPropagation();
    if (locked) return;
    renameTarget = meeting;
  }

  async function confirmRename(value) {
    if (!renameTarget || metaBusy) return;
    const meeting = renameTarget;
    metaBusy = true;
    try {
      const result = await call('rename_meeting', meeting.stem, value);
      if (result.ok) {
        meetings.update((list) => list.map((m) => m.stem === meeting.stem ? { ...m, title: result.title } : m));
        renameTarget = null;
      } else {
        showToast($t('history.renameFailed', { error: $msg(result.error) }), 'error');
      }
    } catch (error) {
      showToast($t('history.renameFailed', { error: error?.message || error }), 'error');
    } finally {
      metaBusy = false;
    }
  }

  onMount(refreshMeetings);

  function meetingLabel(meeting) {
    return meeting.title || formatDateTime(meeting.saved_at, $locale) || meeting.stem;
  }
</script>

<section class="history-view">
  <header>
    <div>
      <h2>{$t('history.title')}</h2>
    </div>
    <button class="btn btn-ghost" on:click={refreshMeetings} disabled={refreshing} aria-label={$t('history.refresh')}>
      <RefreshCw size={16} class={refreshing ? 'spin' : ''} />{$t('history.refresh')}
    </button>
  </header>

  <MeetingsCalendar {selectedDate} on:select={(e) => onSelectDay(e.detail)} />

  <div class="toolbar">
    <Search size={16} />
    <input bind:value={search} placeholder={$t('history.searchPlaceholder')} aria-label={$t('history.searchPlaceholder')} />
    <span>{$t('history.savedCount', { count: $meetings.length })}</span>
  </div>

  {#if selectedDate}
    <div class="date-filter">
      <span class="date-filter-label"><CalendarIcon size={13} />{$t('history.calendarFilter', { date: dateLabel(selectedDate, $locale) })}</span>
      <button class="btn btn-ghost btn-sm date-filter-clear" on:click={() => (selectedDate = null)}>{$t('history.calendarClear')}</button>
    </div>
  {/if}

  {#if !$meetings.length && !refreshing}
    <EmptyState variant="card" title={$t('history.emptyTitle')} description={$t('history.emptyDesc')}>
      <span slot="icon"><FileText size={28} /></span>
    </EmptyState>
  {:else if selectedDate && !dayMeetings.length}
    <EmptyState variant="card" title={$t('history.calendarNoMeetingsDay')}>
      <span slot="icon"><CalendarIcon size={26} /></span>
    </EmptyState>
  {:else if !filtered.length}
    <EmptyState variant="card" title={$t('history.noResultsTitle')} description={$t('history.noResultsDesc')}>
      <span slot="icon"><Search size={26} /></span>
    </EmptyState>
  {:else}
    <div class="meeting-list">
      {#each filtered as meeting (meeting.stem)}
        {@const visual = meetingVisual(meeting.stem)}
        {@const MeetingGlyph = MEETING_GLYPHS[visual.glyph]}
        <div
          class="meeting card"
          role="button"
          tabindex="0"
          on:click={() => openMeeting(meeting)}
          on:keydown={(e) => {
            if (e.currentTarget !== e.target) return;
            if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); openMeeting(meeting); }
          }}
          aria-disabled={busy || Boolean(opening)}
          aria-label={$t('history.openAria', {
            date: formatDateTime(meeting.saved_at, $locale) || $t('history.unknownDate'),
          })}
        >
          {#if $settings.history_icon_variety !== false}
            <span class="file-icon mv-{visual.hue}"><svelte:component this={MeetingGlyph} size={20} /></span>
          {:else}
            <span class="file-icon"><FileText size={20} /></span>
          {/if}
          <span class="meeting-copy">
            <strong>{meeting.title || formatDateTime(meeting.saved_at, $locale) || $t('history.unknownDate')}</strong>
            <span class="meta">
              <span><Clock3 size={13} />{formatDuration(meeting.duration)}</span>
              <span>{$t('history.segments', { count: meeting.segment_count })}</span>
              {#if meeting.has_analysis}<span class="summary"><Sparkles size={12} />{$t('history.hasSummary')}</span>{/if}
              {#if meeting.has_qa}<span class="summary"><MessageCircle size={12} />{$t('history.hasQa')}</span>{/if}
            </span>
            <span class="excerpt">{meeting.excerpt || $t('history.noExcerpt')}</span>
          </span>
          <span class="open-state">
            {#if opening === meeting.stem}<RefreshCw size={17} class="spin" />{:else}<ChevronRight size={19} />{/if}
          </span>
          <button
            class="btn btn-icon copy-btn"
            on:click={(e) => copyMeeting(meeting, e)}
            aria-label={$t('history.copyAll')}
            title={$t('history.copyAll')}
          ><Copy size={14} /></button>
          <button
            class="btn btn-icon rename-btn"
            on:click={(e) => renameMeeting(meeting, e)}
            disabled={locked}
            aria-label={$t('history.rename')}
            title={$t('history.rename')}
          ><Pencil size={14} /></button>
          <button
            class="btn btn-icon delete-btn"
            on:click={(e) => deleteMeeting(meeting, e)}
            disabled={locked}
            aria-label={$t('history.delete')}
            title={$t('history.delete')}
          ><Trash2 size={15} /></button>
        </div>
      {/each}
    </div>
  {/if}
</section>

<ConfirmDialog
  open={Boolean(deleteTarget)}
  title={$t('history.delete')}
  message={deleteTarget ? $t('history.confirmDelete', { name: meetingLabel(deleteTarget) }) : ''}
  confirmLabel={$t('history.delete')}
  cancelLabel={$t('history.cancel')}
  danger
  busy={metaBusy}
  onConfirm={confirmDelete}
  onCancel={() => (deleteTarget = null)}
/>

<ConfirmDialog
  open={Boolean(renameTarget)}
  title={$t('history.rename')}
  message={$t('history.renamePrompt')}
  confirmLabel={$t('history.rename')}
  cancelLabel={$t('history.cancel')}
  prompt
  placeholder={renameTarget ? meetingLabel(renameTarget) : ''}
  initialValue={renameTarget ? (renameTarget.title || '') : ''}
  maxlength="120"
  busy={metaBusy}
  onConfirm={confirmRename}
  onCancel={() => (renameTarget = null)}
/>

<style>
  .history-view { flex: 1; min-width: 0; min-height: 0; padding: 22px; display: flex; flex-direction: column; }
  header { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; }
  h2 { margin: 0; font-size: var(--font-size-page-title); }

  .toolbar { height: 42px; margin: 18px 0 12px; padding: 0 12px; display: flex; align-items: center; gap: 9px; border: 1px solid var(--border); border-radius: var(--radius-md); background: var(--bg-elev); color: var(--text-dim); }
  .toolbar input { min-width: 0; flex: 1; border: none; outline: none; background: transparent; color: var(--text); }
  .toolbar > span { font-size: var(--font-size-caption); white-space: nowrap; }
  .date-filter {
    height: 36px; margin: -4px 0 12px; padding: 0 6px 0 12px;
    display: flex; align-items: center; justify-content: space-between; gap: 9px;
    border: 1px solid var(--border); border-radius: var(--radius-md); background: var(--bg-elev);
  }
  .date-filter-label { display: inline-flex; align-items: center; gap: 7px; color: var(--text); font-size: var(--font-size-control); }
  .date-filter-clear { color: var(--text-dim); }
  .date-filter-clear:hover { color: var(--text); }
  .meeting-list { min-height: 0; padding: 2px 5px 6px 2px; display: flex; flex-direction: column; gap: 9px; overflow-y: auto; }
  .meeting { width: 100%; padding: 14px; display: flex; align-items: center; gap: 13px; color: var(--text); text-align: left; box-shadow: var(--shadow-soft); }
  .meeting:hover:not(:disabled) { border-color: rgba(var(--accent-rgb), 0.55); transform: translateY(-1px); }
  .file-icon { width: 42px; height: 42px; flex: 0 0 42px; display: grid; place-items: center; border-radius: var(--radius-md); background: rgba(var(--accent-rgb), 0.13); color: var(--accent-ink); }
  /* Per-meeting hues (stable stem hash, lib/meeting-visual.js): 400-series
     tints on dark, 600-series on light — decorative, sized for both themes. */
  .file-icon.mv-0 { background: rgba(96, 165, 250, 0.16); color: rgb(96, 165, 250); }
  .file-icon.mv-1 { background: rgba(74, 222, 128, 0.16); color: rgb(74, 222, 128); }
  .file-icon.mv-2 { background: rgba(251, 191, 36, 0.16); color: rgb(251, 191, 36); }
  .file-icon.mv-3 { background: rgba(251, 146, 60, 0.16); color: rgb(251, 146, 60); }
  .file-icon.mv-4 { background: rgba(192, 132, 252, 0.16); color: rgb(192, 132, 252); }
  .file-icon.mv-5 { background: rgba(244, 114, 182, 0.16); color: rgb(244, 114, 182); }
  .file-icon.mv-6 { background: rgba(45, 212, 191, 0.16); color: rgb(45, 212, 191); }
  .file-icon.mv-7 { background: rgba(129, 140, 248, 0.16); color: rgb(129, 140, 248); }
  .file-icon.mv-8 { background: rgba(251, 113, 133, 0.16); color: rgb(251, 113, 133); }
  .file-icon.mv-9 { background: rgba(56, 189, 248, 0.16); color: rgb(56, 189, 248); }
  :global([data-theme='light']) .file-icon.mv-0 { background: rgba(37, 99, 235, 0.12); color: rgb(37, 99, 235); }
  :global([data-theme='light']) .file-icon.mv-1 { background: rgba(22, 163, 74, 0.12); color: rgb(22, 163, 74); }
  :global([data-theme='light']) .file-icon.mv-2 { background: rgba(217, 119, 6, 0.12); color: rgb(217, 119, 6); }
  :global([data-theme='light']) .file-icon.mv-3 { background: rgba(234, 88, 12, 0.12); color: rgb(234, 88, 12); }
  :global([data-theme='light']) .file-icon.mv-4 { background: rgba(124, 58, 237, 0.12); color: rgb(124, 58, 237); }
  :global([data-theme='light']) .file-icon.mv-5 { background: rgba(219, 39, 119, 0.12); color: rgb(219, 39, 119); }
  :global([data-theme='light']) .file-icon.mv-6 { background: rgba(13, 148, 136, 0.12); color: rgb(13, 148, 136); }
  :global([data-theme='light']) .file-icon.mv-7 { background: rgba(79, 70, 229, 0.12); color: rgb(79, 70, 229); }
  :global([data-theme='light']) .file-icon.mv-8 { background: rgba(225, 29, 72, 0.12); color: rgb(225, 29, 72); }
  :global([data-theme='light']) .file-icon.mv-9 { background: rgba(8, 145, 178, 0.12); color: rgb(8, 145, 178); }
  .meeting-copy { min-width: 0; flex: 1; display: flex; flex-direction: column; gap: 5px; }
  .meeting-copy strong { font-size: var(--font-size-subheading); line-height: var(--line-height-tight); }
  .meta { display: flex; align-items: center; gap: 11px; color: var(--text-dim); font-size: var(--font-size-caption); }
  .meta span { display: inline-flex; align-items: center; gap: 4px; }
  .meta .summary { color: var(--accent-ink); }
  .excerpt { overflow: hidden; color: var(--text-dim); font-size: var(--font-size-control); line-height: 1.45; text-overflow: ellipsis; white-space: nowrap; }
  .open-state { color: var(--text-dim); }
  .copy-btn, .rename-btn, .delete-btn { color: var(--text-dim); transition: opacity 0.15s, color 0.15s, background 0.15s; }
  .rename-btn, .delete-btn { opacity: 0; }
  .meeting:hover .rename-btn, .meeting:hover .delete-btn,
  .rename-btn:focus-visible, .delete-btn:focus-visible { opacity: 1; }
  .copy-btn:hover:not(:disabled), .rename-btn:hover:not(:disabled) { color: var(--accent-ink); background: rgba(var(--accent-rgb), 0.1); }
  .delete-btn:hover:not(:disabled) { color: var(--danger-text); background: color-mix(in srgb, var(--danger-border) 14%, transparent); }
</style>

<script>
  import { onMount } from 'svelte';
  import {
    AudioLines, BookOpen, Briefcase, Calendar as CalendarIcon, ChevronRight, Clock3, Coffee, Copy, Cpu, FileText, MessageCircle, Mic, NotebookText, Pencil, PencilLine, RefreshCw, Search, Sparkles, Trash2, Users,
  } from 'lucide-svelte';
  import MeetingsCalendar from './MeetingsCalendar.svelte';
  import EmptyState from './EmptyState.svelte';
  import ConfirmDialog from './ConfirmDialog.svelte';
  import BackgroundJobs from './BackgroundJobs.svelte';
  import { meetingDay, meetingInPeriod, dateLabel, meetingRecencyGroups, periodStartKey } from '../lib/calendar.js';

  // The summary model's icon ids (analysis "icon" field, mirroring
  // analysis.core.ICON_IDS) map onto glyphs for the meeting chip. A meeting
  // without a generated summary keeps the default FileText look.
  const GLYPH_BY_ID = {
    doc: FileText, notebook: NotebookText, mic: Mic, people: Users,
    work: Briefcase, coffee: Coffee, audio: AudioLines, book: BookOpen,
  };
  import {
    meetings, recState, transcriptionState, analysisState, questionState, batch,
  } from '../lib/store.js';
  import { call, showToast } from '../lib/bridge.js';
  import { t, msg, locale } from '../lib/i18n.svelte.js';
  import { formatDateTime, formatDuration, intlLocale, localeLower } from '../lib/format.js';
  import { transcriptionModelLabel } from '../lib/transcription.js';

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
  // Rolling recency window ("all" | "week" | "month" | "quarter"). Composes
  // with the calendar day and the search as AND; session-only by design.
  // Every entry into History starts on the last week: the view remounts per
  // {#key $view}, so an old, long history never renders in full unless the
  // user asks for it. The window then widens itself to "all" whenever a
  // filter needs older meetings (a picked calendar day or a missed search),
  // so the default never becomes a dead end.
  let selectedPeriod = 'week';
  const PERIOD_OPTIONS = [
    { value: 'all', labelKey: 'history.periodAll' },
    { value: 'week', labelKey: 'history.periodWeek' },
    { value: 'month', labelKey: 'history.periodMonth' },
    { value: 'quarter', labelKey: 'history.period3Months' },
  ];

  // Opening a meeting stays available while an analysis/Q&A runs in the
  // background (the job saves its result for the meeting it belongs to);
  // deleting still waits for every job to finish. A running batch joins
  // `busy`: opening would replace the workspace while the queue drives
  // the engine pool and output, so conflicting row actions are disabled;
  // copy, search, the calendar and plain browsing
  // stay usable.
  $: busy = ['recording', 'paused', 'saving', 'save_error'].includes($recState)
    || $transcriptionState === 'running'
    || $batch.state === 'running';
  $: locked = busy || $analysisState === 'running' || $questionState === 'running';
  // Query and haystack fold with the interface locale (tr İ/ı rules): both
  // depend on $locale, so a language switch re-folds both sides.
  $: query = localeLower(search.trim(), $locale);
  $: periodMeetings = selectedPeriod === 'all'
    ? $meetings
    : $meetings.filter((meeting) => meetingInPeriod(meeting, selectedPeriod));
  $: dayMeetings = selectedDate
    ? periodMeetings.filter((meeting) => meetingDay(meeting) === selectedDate)
    : periodMeetings;
  $: searchHaystacks = new Map($meetings.map((meeting) => [
    meeting,
    [
      meeting.stem || '',
      meeting.title || '',
      meeting.excerpt || '',
      meeting.saved_at || '',
      formatDateTime(meeting.saved_at, $locale),
      // The engine/model that produced the transcript is searchable too, so
      // "which meetings did Nemotron transcribe" is answerable.
      transcriptionModelLabel(meeting.transcription),
      ...(meeting.speakers || []),
    ].join(' ').toLocaleLowerCase(intlLocale($locale)),
  ]));
  $: filtered = dayMeetings.filter((meeting) => !query || searchHaystacks.get(meeting).includes(query));
  // The list renders as recency groups (Today / Yesterday / This week / …);
  // labels live in calendar.js so the partition stays unit-testable.
  $: grouped = meetingRecencyGroups(filtered);

  // A search that would truncate — matching something outside the active
  // window — widens the window to "all" first: search means the whole
  // ledger, and a silently partial result reads as a bug. Plain queries
  // only: an empty week with no search is the honest default the user
  // asked to see. Runs in the input handler on purpose — a reactive
  // statement writing selectedPeriod from filtered-derived state compiles
  // as a cyclical dependency in Svelte 5.
  function onSearchInput(event) {
    search = event.target.value;
    const q = localeLower(search.trim(), $locale);
    if (
      q && periodStartKey(selectedPeriod, new Date())
      && $meetings.some(
        (m) => !periodMeetings.includes(m) && searchHaystacks.get(m).includes(q)
      )
    ) {
      selectedPeriod = 'all';
    }
  }

  // Clicking the already-selected day toggles the filter back off. A day the
  // active window cannot contain widens the window to "all": the heat plate
  // promised meetings on that day, so an empty result would be a dead end.
  function onSelectDay(key) {
    if (selectedDate !== key) {
      const start = periodStartKey(selectedPeriod, new Date());
      if (start && key < start) selectedPeriod = 'all';
    }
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

  function deleteMeeting(meeting) {
    if (locked) return;
    deleteTarget = meeting;
  }

  async function confirmDelete() {
    // The dialog can already be open when a batch starts (the row buttons
    // were live when it opened), so the lock is re-checked at confirmation
    // time, not only when the dialog was launched.
    if (!deleteTarget || metaBusy || locked) return;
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

  async function copyMeeting(meeting) {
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

  function renameMeeting(meeting) {
    if (locked) return;
    renameTarget = meeting;
  }

  async function confirmRename(value) {
    // Same re-check as delete: a batch admitted while the prompt was open
    // must not let the rename through behind the disabled row buttons.
    if (!renameTarget || metaBusy || locked) return;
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
    <!-- The right sidebar is hidden here; a running summary/question stays
         visible and cancellable (BUG-038). -->
    <BackgroundJobs placement="header" />
  </header>

  <MeetingsCalendar {selectedDate} on:select={(e) => onSelectDay(e.detail)}>
    <div
      slot="filters"
      class="seg-control period-seg"
      role="group"
      aria-label={$t('history.periodFilter')}
    >
      {#each PERIOD_OPTIONS as option (option.value)}
        <button
          class:active={selectedPeriod === option.value}
          aria-pressed={selectedPeriod === option.value}
          on:click={() => (selectedPeriod = option.value)}
        >{$t(option.labelKey)}</button>
      {/each}
    </div>
  </MeetingsCalendar>

  <div class="toolbar panel focus-halo">
    <Search size={16} />
    <input value={search} on:input={onSearchInput} placeholder={$t('history.searchPlaceholder')} aria-label={$t('history.searchPlaceholder')} />
    <span>{$t('history.savedCount', { count: $meetings.length })}</span>
  </div>

  {#if selectedDate}
    <div class="date-filter panel">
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
  {:else if selectedPeriod !== 'all' && !dayMeetings.length}
    <EmptyState variant="card" title={$t('history.periodNoMeetings')}>
      <span slot="icon"><CalendarIcon size={26} /></span>
    </EmptyState>
  {:else if !filtered.length}
    <EmptyState variant="card" title={$t('history.noResultsTitle')} description={$t('history.noResultsDesc')}>
      <span slot="icon"><Search size={26} /></span>
    </EmptyState>
  {:else}
    <div class="meeting-list">
      {#each grouped as group (group.key)}
        <div class="day-head" role="heading" aria-level="3">
          <span class="eyebrow strong">{$t(group.labelKey)}</span>
          <span class="day-count">{group.items.length}</span>
        </div>
        {#each group.items as meeting (meeting.stem)}
        {@const glyph = GLYPH_BY_ID[meeting.analysis_icon] || FileText}
        {@const modelLabel = transcriptionModelLabel(meeting.transcription)}
        {@const metaId = `meeting-meta-${meeting.stem}`}
        {@const titleId = `meeting-title-${meeting.stem}`}
        {@const name = meeting.title || formatDateTime(meeting.saved_at, $locale) || $t('history.unknownDate')}
        <div class="meeting panel">
          <button
            class="meeting-open focus-halo"
            type="button"
            on:click={() => openMeeting(meeting)}
            disabled={busy || opening === meeting.stem}
            aria-labelledby={titleId}
            aria-describedby={metaId}
          >
            <span class="file-icon"><svelte:component this={glyph} size={20} /></span>
            <span class="meeting-copy">
              <strong id={titleId}>{name}</strong>
              <span class="hint meta" id={metaId}>
                <span><Clock3 size={13} />{formatDuration(meeting.duration)}</span>
                <span>{$t('history.segments', { count: meeting.segment_count })}</span>
                {#if modelLabel}
                  <span class="model" title={$t('sidebar.model')} aria-label={$t('sidebar.model')}>
                    <Cpu size={13} />{modelLabel}
                  </span>
                {/if}
                {#if meeting.draft}<span class="draft" title={$t('history.draftBadge')}><PencilLine size={12} />{$t('history.draftBadge')}</span>{/if}
                {#if meeting.has_analysis}<span class="summary"><Sparkles size={12} />{$t('history.hasSummary')}</span>{/if}
                {#if meeting.has_qa}<span class="summary"><MessageCircle size={12} />{$t('history.hasQa')}</span>{/if}
              </span>
              <span class="excerpt">{meeting.excerpt || $t('history.noExcerpt')}</span>
            </span>
            <span class="open-state">
              {#if opening === meeting.stem}<RefreshCw size={19} class="spin" />{:else}<ChevronRight size={21} />{/if}
            </span>
          </button>
          <button
            class="btn btn-icon copy-btn"
            on:click={() => copyMeeting(meeting)}
            aria-label={$t('history.copyAll')}
            title={$t('history.copyAll')}
          ><Copy size={16} /></button>
          <button
            class="btn btn-icon rename-btn"
            on:click={() => renameMeeting(meeting)}
            disabled={locked}
            aria-label={$t('history.rename')}
            title={$t('history.rename')}
          ><Pencil size={16} /></button>
          <button
            class="btn btn-icon delete-btn"
            on:click={() => deleteMeeting(meeting)}
            disabled={locked}
            aria-label={$t('history.delete')}
            title={$t('history.delete')}
          ><Trash2 size={16} /></button>
        </div>
        {/each}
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
  header { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; flex-shrink: 0; }
  h2 { margin: 0; font-size: var(--font-size-page-title); letter-spacing: var(--tracking-head); }

  /* flex:none on the fixed chrome: the list's natural height varies wildly
     with the active filter (144 meetings vs 6), and a default flex-shrink
     item squeezes the toolbar from 42px down to its 24px content minimum —
     the search box visibly breathed between period switches. */
  .toolbar { height: 42px; margin: 18px 0 12px; padding: 0 12px; display: flex; align-items: center; gap: 9px; color: var(--text-dim); flex: none; }
  .toolbar input { min-width: 0; flex: 1; border: none; outline: none; background: transparent; color: var(--text); }
  .toolbar > span { font-size: var(--font-size-caption); white-space: nowrap; }
  .date-filter {
    height: 36px; margin: -4px 0 12px; padding: 0 6px 0 12px;
    display: flex; align-items: center; justify-content: space-between; gap: 9px; flex: none;
  }
  .date-filter-label { display: inline-flex; align-items: center; gap: 7px; color: var(--text); font-size: var(--font-size-control); }
  .date-filter-clear { color: var(--text-dim); }
  .date-filter-clear:hover { color: var(--text); }
  .date-filter-clear:active { color: var(--accent-ink); }
  .meeting-list { min-height: 0; padding: 2px 5px 6px 2px; display: flex; flex-direction: column; gap: 9px; overflow-y: auto; }
  /* Recency group head (Today / Yesterday / …): a mono silk-screen label with
     the group count, in flow with the ledger. Deliberately NOT sticky — a
     pinned plate over bordered cards slices a passing card mid-air on every
     group boundary (the tail floats between the plate and the toolbar edge),
     and no head arrangement covers that zone completely. */
  .day-head {
    display: flex;
    align-items: baseline;
    gap: 8px;
    margin: 0 -2px;
    padding: 11px 2px 7px;
    background: var(--bg);
    border-bottom: 1px solid var(--border);
  }
  .day-head:first-child { padding-top: 4px; }
  .day-count { color: var(--text-dim); font-family: var(--font-mono); font-size: var(--font-size-micro); font-variant-numeric: tabular-nums; }
  /* The card is a plain container: the whole text area is one native "open"
     button (Enter/Space come from the platform, exactly one activation),
     copy/rename/delete are SIBLING buttons — never nested interactives. */
  .meeting { width: 100%; display: flex; align-items: center; gap: 6px; padding-right: 10px; color: var(--text); }
  .meeting:hover { border-color: var(--accent-border-mid); transform: translateY(-1px); }
  .meeting-open {
    flex: 1; min-width: 0;
    display: flex; align-items: center; gap: 13px;
    padding: 14px;
    border: none; background: transparent;
    color: inherit; font: inherit; text-align: left;
    border-radius: var(--radius-md);
    cursor: pointer;
  }
  .meeting-open:disabled { cursor: default; }
  .file-icon { width: 42px; height: 42px; flex: 0 0 42px; display: grid; place-items: center; border-radius: var(--radius-md); background: rgba(var(--accent-rgb), 0.13); color: var(--accent-ink); }
  .meeting-copy { min-width: 0; flex: 1; display: flex; flex-direction: column; gap: 5px; }
  .meeting-copy strong { font-size: var(--font-size-subheading); letter-spacing: var(--tracking-head); line-height: var(--line-height-tight); }
  .meta { display: flex; align-items: center; gap: 11px; }
  .meta span { display: inline-flex; align-items: center; gap: 4px; }
  .meta .summary { color: var(--accent-ink); }
  /* A draft still owes its final pass: the badge is the honest "retry
     pending" marker, styled as a quiet warning rather than a chip. */
  .meta .draft { color: var(--warning-text); }
  /* Which engine/model produced this transcript. Quieter than the summary/QA
     chips: it is reference information, not a call to action. */
  .meta .model { color: var(--text-dim); font-family: var(--font-mono); }
  .excerpt { overflow: hidden; color: var(--text-dim); font-size: var(--font-size-control); line-height: 1.45; text-overflow: ellipsis; white-space: nowrap; }
  .open-state { color: var(--text-dim); }
  /* Copy/rename/delete are always visible and clickable: a hover-only reveal
     made them vanish wherever the host delivers no hover (the translucent Qt
     window, touch). At rest they stay quiet; the hovered or focused row
     brings them to full strength. */
  /* Row action buttons run one size up from the global 32px icon control:
     in a list of meetings they were the hardest targets to hit, so history
     gets 36px buttons with 16px glyphs (a local override, other screens keep
     the shared density). `.btn-icon` sets `flex: 0 0 32px`, so the basis is
     overridden too — width alone left them 32px wide. */
  .copy-btn, .rename-btn, .delete-btn {
    width: 36px;
    height: 36px;
    flex: 0 0 36px;
    color: var(--text-dim);
    opacity: 0.6;
    transition: opacity var(--dur-fast), color var(--dur-fast), background var(--dur-fast);
  }
  .meeting:hover .copy-btn, .meeting:hover .rename-btn, .meeting:hover .delete-btn,
  .meeting:focus-within .copy-btn, .meeting:focus-within .rename-btn, .meeting:focus-within .delete-btn {
    opacity: 1;
  }
  /* A batch locks rename/delete: keep that visibly weaker than the quiet
     rest state, hovered or not. */
  .meeting .rename-btn:disabled, .meeting .delete-btn:disabled { opacity: 0.3; }
  .copy-btn:hover:not(:disabled), .rename-btn:hover:not(:disabled) { color: var(--accent-ink); background: rgba(var(--accent-rgb), 0.1); }
  .copy-btn:active:not(:disabled), .rename-btn:active:not(:disabled) { background: rgba(var(--accent-rgb), 0.18); }
  .delete-btn:hover:not(:disabled) { color: var(--danger-text); background: color-mix(in srgb, var(--danger-border) 14%, transparent); }
  .delete-btn:active:not(:disabled) { background: color-mix(in srgb, var(--danger-border) 24%, transparent); }
</style>

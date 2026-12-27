<script>
  import MeetingDisc from './MeetingDisc.svelte';
  import { printHasSpeech } from '../lib/meeting-print.js';
  import { onDestroy, onMount } from 'svelte';
  import {
    AudioLines, BookOpen, Briefcase, Clock, Coffee, Copy, Download, FileText, FolderOpen, MessageCircle, Mic,
    MoreHorizontal, NotebookText, Pencil, PencilLine, Search, Sparkles, Trash2, Users, X,
  } from 'lucide-svelte';
  import EmptyState from './EmptyState.svelte';
  import ConfirmDialog from './ConfirmDialog.svelte';
  import { meetingRecencyGroups, meetingRecencyBucket, dateLabel } from '../lib/calendar.js';
  import {
    meetings, deferredPasses, view,
  } from '../lib/store.js';
  import { can, refusal } from '../lib/admission.js';
  import { call, showToast } from '../lib/bridge.js';
  import { openFolder } from '../lib/recorder.js';
  import { t, nt, msg, locale } from '../lib/i18n.svelte.js';
  import { formatDateTime, formatDuration, intlLocale, localeLower, _hhmmss } from '../lib/format.js';
  import { transcriptionModelLabel } from '../lib/transcription.js';
  import { focusTranscriptWhenOpen, goToTranscript } from '../lib/meeting.js';
  import {
    historyQuery, historyDate, historyFlags, historyPerson, historyHits,
    filterHistory, historyTotals, hasActiveHistoryFilters, resetHistoryFilters, startHistorySearch,
  } from '../lib/history-filters.js';

  // The summary model's icon ids (analysis "icon" field, mirroring
  // analysis.core.ICON_IDS) map onto glyphs for the meeting chip. A meeting
  // without a generated summary keeps the default FileText look.
  const GLYPH_BY_ID = {
    doc: FileText, notebook: NotebookText, mic: Mic, people: Users,
    work: Briefcase, coffee: Coffee, audio: AudioLines, book: BookOpen,
  };
  const KNOWN_MODES = ['call', 'room', 'online'];
  // Meetings whose interrupted final pass finishes later: after a new
  // recording (REC-006) or, when another meeting was opened, in the
  // background right away (REC-007). stem -> {state, cause}.
  $: deferredByStem = Object.fromEntries($deferredPasses.map((pass) => [pass.stem, pass]));
  const DEFERRED_HINTS = { open: 'history.deferredHintOpen', tail: 'history.deferredHintTail' };
  function deferredBadge(pass) {
    return pass.state === 'queued' && !['open', 'tail'].includes(pass.cause) ? 'history.deferredBadge' : 'history.deferredRunningBadge';
  }

  let refreshing = false;
  let opening = '';
  // Native window.confirm / window.prompt draw outside the app's CSS theme, so
  // delete and rename go through themed ConfirmDialog instances instead. The
  // target meeting is kept in state; null closes the dialog.
  let deleteTarget = null;
  let renameTarget = null;
  let metaBusy = false;
  // The row whose action menu is open, by stem.
  let menuStem = '';

  // Row actions follow the backend admission table (`lib/admission.js`):
  // opening waits for capture, saving, Improve and other passes that rewrite
  // the open meeting (an analysis/Q&A keeps running for its own meeting; the
  // previous meeting's post-Stop pass moves to the background, REC-007);
  // rename and delete wait only for work on that same meeting; copy, export,
  // search, the filters and plain browsing are never locked. A lock says why
  // above the list instead of silently greying the rows.
  $: openLocked = !$can('load_meeting');
  $: openRefusal = $refusal('load_meeting');
  $: exportLocked = !$can('export_meeting');

  // Query and haystack fold with the interface locale (tr İ/ı rules): both
  // depend on $locale, so a language switch re-folds both sides.
  $: fold = (text) => localeLower(text, $locale);
  $: haystacks = new Map($meetings.map((meeting) => [
    meeting,
    [
      meeting.stem || '',
      meeting.title || '',
      meeting.excerpt || '',
      meeting.summary_excerpt || '',
      meeting.saved_at || '',
      formatDateTime(meeting.saved_at, $locale),
      // The engine/model that produced the transcript is searchable too, so
      // "which meetings did Nemotron transcribe" is answerable.
      transcriptionModelLabel(meeting.transcription),
      ...(meeting.speakers || []),
    ].join(' ').toLocaleLowerCase(intlLocale($locale)),
  ]));
  $: trimmedQuery = $historyQuery.trim();
  // Backend full-text hits apply only to the query they answered.
  $: hits = $historyHits.query && $historyHits.query === trimmedQuery ? $historyHits.byStem : new Map();
  $: filterState = { query: $historyQuery, date: $historyDate, flags: $historyFlags, person: $historyPerson };
  $: filtered = filterHistory($meetings, filterState, {
    haystack: (meeting) => haystacks.get(meeting) || '',
    fold,
    hits,
  });
  $: grouped = meetingRecencyGroups(filtered).map((group) => ({ ...group, totals: historyTotals(group.items) }));
  $: totals = historyTotals(filtered);
  $: filtersActive = hasActiveHistoryFilters(filterState);
  $: activeChips = [
    ...(trimmedQuery ? [{ key: 'query', label: `«${trimmedQuery}»`, clear: () => historyQuery.set('') }] : []),
    ...($historyDate ? [{ key: 'date', label: dateLabel($historyDate, $locale), clear: () => historyDate.set(null) }] : []),
    ...['summary', 'qa', 'drafts'].filter((key) => $historyFlags[key]).map((key) => ({
      key,
      label: $t({ summary: 'history.filterSummary', qa: 'history.filterQa', drafts: 'history.filterDrafts' }[key]),
      clear: () => historyFlags.update((flags) => ({ ...flags, [key]: false })),
    })),
    ...($historyPerson ? [{
      key: 'person',
      label: $t('workspace.withName', { name: $historyPerson }),
      clear: () => historyPerson.set(''),
    }] : []),
  ];

  let stopSearch = () => {};
  onMount(() => {
    // Every entry into History starts from the whole archive.
    resetHistoryFilters();
    stopSearch = startHistorySearch();
    refreshMeetings();
  });
  onDestroy(() => stopSearch());

  function participantsLabel(meeting) {
    const names = meeting.participants || [];
    if (!names.length) return '';
    const shown = names.slice(0, 2).join(', ');
    const rest = names.length - 2;
    return $t('workspace.withName', { name: rest > 0 ? `${shown} +${rest}` : shown });
  }

  function timeLabel(meeting) {
    if (!meeting.saved_at) return '';
    const date = new Date(meeting.saved_at);
    if (Number.isNaN(date.getTime())) return '';
    const bucket = meetingRecencyBucket(meeting);
    const options = bucket === 'today' || bucket === 'yesterday'
      ? { hour: '2-digit', minute: '2-digit' }
      : { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' };
    return new Intl.DateTimeFormat(intlLocale($locale), options).format(date);
  }

  function hitParts(hit) {
    const snippet = String(hit.snippet || '');
    const start = Math.max(0, Number(hit.match_start) || 0);
    const end = Math.min(snippet.length, start + (Number(hit.match_length) || 0));
    return {
      before: (hit.clipped_start ? '…' : '') + snippet.slice(0, start),
      match: snippet.slice(start, end),
      after: snippet.slice(end) + (hit.clipped_end ? '…' : ''),
    };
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

  async function openMeeting(meeting, hit = null) {
    if (openLocked || opening) return;
    opening = meeting.stem;
    // A search hit opens the meeting at the moment the words were said.
    const cancelFocus = hit ? focusTranscriptWhenOpen(meeting.stem, hit.start) : () => {};
    try {
      const result = await call('load_meeting', meeting.stem);
      if (!result.ok) {
        cancelFocus();
        showToast($t('history.openFailed', { error: $msg(result.error) }), 'error');
      } else if (result.current) {
        // The meeting its post-Stop pass is still writing: it is already the
        // open one, so show it (and the progress) instead of reloading.
        cancelFocus();
        view.set('transcript');
        if (hit) goToTranscript(_hhmmss(hit.start));
      }
    } catch (error) {
      cancelFocus();
      showToast($t('history.openFailed', { error: error?.message || error }), 'error');
    } finally {
      opening = '';
    }
  }

  function toggleMenu(meeting) {
    menuStem = menuStem === meeting.stem ? '' : meeting.stem;
  }

  function closeMenuOutside(event) {
    if (menuStem && !event.target.closest?.('.row-menu')) menuStem = '';
  }

  function onMenuKeydown(event) {
    if (event.key === 'Escape' && menuStem) {
      event.preventDefault();
      event.stopPropagation();
      const stem = menuStem;
      menuStem = '';
      [...document.querySelectorAll('[data-menu-for]')]
        .find((button) => button.dataset.menuFor === stem)?.focus();
    }
  }

  function deleteMeeting(meeting) {
    menuStem = '';
    if (!$can('delete_meeting', meeting.stem)) return;
    deleteTarget = meeting;
  }

  async function confirmDelete() {
    // The dialog can already be open when a batch starts (the row buttons
    // were live when it opened), so the lock is re-checked at confirmation
    // time, not only when the dialog was launched.
    if (!deleteTarget || metaBusy || !$can('delete_meeting', deleteTarget.stem)) return;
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
    menuStem = '';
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

  async function exportMeeting(meeting) {
    menuStem = '';
    try {
      const result = await call('export_meeting', meeting.stem);
      if (result?.ok) showToast($t('workspace.exportSuccess', { name: result.path }), 'ok');
      else showToast($t('workspace.exportFailed', { error: $msg(result?.error) }), 'error');
    } catch (error) {
      showToast($t('workspace.exportFailed', { error: error?.message || error }), 'error');
    }
  }

  function showFolder() {
    menuStem = '';
    openFolder();
  }

  function renameMeeting(meeting) {
    menuStem = '';
    if (!$can('rename_meeting', meeting.stem)) return;
    renameTarget = meeting;
  }

  async function confirmRename(value) {
    // Same re-check as delete: a batch admitted while the prompt was open
    // must not let the rename through behind the disabled row buttons.
    if (!renameTarget || metaBusy || !$can('rename_meeting', renameTarget.stem)) return;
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

  function meetingLabel(meeting) {
    return meeting.title || formatDateTime(meeting.saved_at, $locale) || meeting.stem;
  }
</script>

<svelte:window on:pointerdown={closeMenuOutside} />

<section class="history-view">
  <header>
    <h2>{$t('history.title')}</h2>
    {#if totals.count}
      <span class="head-sub">{$t('history.listTotal', { count: totals.count, duration: formatDuration(totals.seconds) })}</span>
    {/if}
  </header>
  {#if openLocked && openRefusal && $meetings.length}
    <p class="hint open-lock" role="status">{$t('history.openLocked')} {$t(openRefusal.reason)}</p>
  {/if}

  {#if filtersActive}
    <div class="active-filters" role="group" aria-label={$t('history.activeFilters')}>
      {#each activeChips as chip (chip.key)}
        <button class="filter-chip" type="button" on:click={chip.clear} title={$t('history.removeFilter')}>
          <span>{chip.label}</span><X size={12} aria-hidden="true" />
        </button>
      {/each}
      <button class="btn-link" type="button" on:click={resetHistoryFilters}>{$t('history.resetFilters')}</button>
    </div>
  {/if}

  {#if !$meetings.length && !refreshing}
    <EmptyState variant="card" title={$t('history.emptyTitle')} description={$t('history.emptyDesc')}>
      <span slot="icon"><FileText size={28} /></span>
    </EmptyState>
  {:else if !filtered.length && $meetings.length}
    <EmptyState variant="card" title={$t('history.noResultsTitle')} description={$t('history.noResultsDesc')}>
      <span slot="icon"><Search size={26} /></span>
    </EmptyState>
  {:else}
    <div class="meeting-list">
      {#each grouped as group (group.key)}
        <div class="day-head" role="heading" aria-level="3">
          <span class="eyebrow strong">{$t(group.labelKey)}</span>
          <span class="day-count">{group.items.length} · {formatDuration(group.totals.seconds)}</span>
        </div>
        {#each group.items as meeting (meeting.stem)}
        {@const glyph = GLYPH_BY_ID[meeting.analysis_icon] || FileText}
        {@const modelLabel = transcriptionModelLabel(meeting.transcription)}
        {@const metaId = `meeting-meta-${meeting.stem}`}
        {@const titleId = `meeting-title-${meeting.stem}`}
        {@const name = meeting.title || formatDateTime(meeting.saved_at, $locale) || $t('history.unknownDate')}
        {@const hit = hits.get(meeting.stem) || null}
        {@const withLabel = participantsLabel(meeting)}
        <div class="meeting" class:menu-open={menuStem === meeting.stem}>
          <button
            class="meeting-open focus-halo"
            type="button"
            on:click={() => openMeeting(meeting, hit)}
            disabled={openLocked || opening === meeting.stem}
            aria-labelledby={titleId}
            aria-describedby={metaId}
          >
            {#if printHasSpeech(meeting.print)}
              <MeetingDisc print={meeting.print} size={44} plain={!meeting.has_analysis}><svelte:component this={glyph} size={13} /></MeetingDisc>
            {:else}
              <span class="file-icon" class:plain={!meeting.has_analysis}><svelte:component this={glyph} size={17} /></span>
            {/if}
            <span class="meeting-copy">
              <strong id={titleId}>{name}</strong>
              <span class="hint meta" id={metaId}>
                {#if withLabel}<span class="with">{withLabel}</span>{/if}
                {#if KNOWN_MODES.includes(meeting.mode)}<span>{$t('mode.' + meeting.mode)}</span>{/if}
                {#if modelLabel}<span class="model" title={$t('sidebar.model')}>{modelLabel}</span>{/if}
              </span>
              {#if hit}
                {@const parts = hitParts(hit)}
                <span class="excerpt hit">{parts.before}<mark>{parts.match}</mark>{parts.after}</span>
              {:else if meeting.summary_excerpt}
                <span class="excerpt summary"><Sparkles size={12} aria-hidden="true" />{meeting.summary_excerpt}</span>
              {:else}
                <span class="excerpt">{meeting.excerpt ? `«${meeting.excerpt}»` : $t('history.noExcerpt')}</span>
              {/if}
            </span>
            <span class="side">
              <span class="time">{timeLabel(meeting)} · {formatDuration(meeting.duration)}</span>
              <span class="badges">
                {#if hit}
                  <span class="bdg hit-time" title={$nt('history.matches', hit.count, { count: hit.count })}>{_hhmmss(hit.start)}</span>
                {/if}
                {#if deferredByStem[meeting.stem]}
                  <!-- Its final pass was deferred by a new recording (REC-006)
                       or by opening another meeting (REC-007), or the end of
                       its text is still being added. -->
                  <span class="bdg draft" title={$t(DEFERRED_HINTS[deferredByStem[meeting.stem].cause] || 'history.deferredHint')}><Clock size={11} />{$t(deferredBadge(deferredByStem[meeting.stem]))}</span>
                {:else if meeting.draft}<span class="bdg draft" title={$t('history.draftBadge')}><PencilLine size={11} />{$t('history.draftBadge')}</span>{/if}
                {#if meeting.has_qa}<span class="bdg" title={$t('history.hasQa')}><MessageCircle size={11} />{$t('history.hasQa')}</span>{/if}
                {#if meeting.has_interview}<span class="bdg" title={$t('history.hasInterview')}>{$t('history.hasInterview')}</span>{/if}
              </span>
            </span>
          </button>
          <div class="row-menu" on:keydown={onMenuKeydown} role="presentation">
            <button
              class="btn btn-icon more-btn"
              type="button"
              data-menu-for={meeting.stem}
              aria-haspopup="menu"
              aria-expanded={menuStem === meeting.stem}
              aria-label={$t('history.actions', { name })}
              title={$t('workspace.moreActions')}
              on:click={() => toggleMenu(meeting)}
            ><MoreHorizontal size={16} /></button>
            {#if menuStem === meeting.stem}
              <div class="menu mount-fade" role="menu">
                <button class="menu-item copy-btn" role="menuitem" type="button" on:click={() => copyMeeting(meeting)}>
                  <Copy size={14} aria-hidden="true" />{$t('history.copyAll')}
                </button>
                <button class="menu-item rename-btn" role="menuitem" type="button" disabled={!$can('rename_meeting', meeting.stem)} on:click={() => renameMeeting(meeting)}>
                  <Pencil size={14} aria-hidden="true" />{$t('history.rename')}
                </button>
                <button class="menu-item export-btn" role="menuitem" type="button" disabled={exportLocked} on:click={() => exportMeeting(meeting)}>
                  <Download size={14} aria-hidden="true" />{$t('workspace.export')}
                </button>
                <button class="menu-item folder-btn" role="menuitem" type="button" on:click={showFolder}>
                  <FolderOpen size={14} aria-hidden="true" />{$t('rightbar.openFolder')}
                </button>
                <span class="menu-sep" role="separator"></span>
                <button class="menu-item delete-btn danger" role="menuitem" type="button" disabled={!$can('delete_meeting', meeting.stem)} on:click={() => deleteMeeting(meeting)}>
                  <Trash2 size={14} aria-hidden="true" />{$t('history.delete')}
                </button>
              </div>
            {/if}
          </div>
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
  .history-view { flex: 1; min-width: 0; min-height: 0; padding: 20px 22px 0; display: flex; flex-direction: column; gap: 10px; }
  header { display: flex; align-items: baseline; gap: 12px; flex-shrink: 0; }
  h2 { margin: 0; font-size: var(--font-size-page-title); letter-spacing: var(--tracking-head); }
  .open-lock { margin: 6px 0 0; }
  .head-sub { color: var(--text-dim); font-size: var(--font-size-control); font-family: var(--font-mono); font-variant-numeric: tabular-nums; }
  .active-filters { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; flex: none; }
  .filter-chip {
    min-height: 24px; display: inline-flex; align-items: center; gap: 6px; padding: 0 7px 0 10px;
    border: 0; border-radius: var(--radius-full);
    background: rgba(var(--accent-rgb), 0.12); color: var(--accent-ink); font-size: var(--font-size-caption);
  }
  .filter-chip:hover { background: rgba(var(--accent-rgb), 0.2); }
  .meeting-list { min-height: 0; padding: 0 4px 16px 0; display: flex; flex-direction: column; gap: 2px; overflow-y: auto; }
  /* Recency group head (Today / Yesterday / …) with its count and total
     length, in flow with the list — not sticky (a pinned plate slices a
     passing row on every group boundary). */
  .day-head { display: flex; align-items: baseline; gap: 8px; padding: 12px 2px 5px; }
  .day-head:first-child { padding-top: 2px; }
  .day-count { color: var(--text-dim); font-family: var(--font-mono); font-size: var(--font-size-micro); font-variant-numeric: tabular-nums; }
  /* The row is a plain container: the text area is one native "open" button
     (Enter/Space come from the platform, exactly one activation) and the
     action menu is a SIBLING control — never nested interactives. */
  .meeting {
    position: relative; width: 100%; display: flex; align-items: center; gap: 4px; padding-right: 8px;
    border: 1px solid transparent; border-radius: var(--radius-md); color: var(--text);
  }
  .meeting:hover, .meeting:focus-within, .meeting.menu-open { background: var(--hover-quiet); border-color: var(--border); }
  .meeting-open {
    flex: 1; min-width: 0;
    display: grid; grid-template-columns: 34px minmax(0, 1fr) auto; align-items: start; gap: 12px;
    padding: 10px 6px 10px 12px;
    border: none; background: transparent;
    color: inherit; font: inherit; text-align: left;
    border-radius: var(--radius-md);
    cursor: pointer;
  }
  .meeting-open:disabled { cursor: default; }
  .file-icon { width: 34px; height: 34px; display: grid; place-items: center; border-radius: var(--radius-md); background: rgba(var(--accent-rgb), 0.12); color: var(--accent-ink); }
  .file-icon.plain { background: var(--surface-subtle); color: var(--text-dim); }
  .meeting-copy { min-width: 0; display: flex; flex-direction: column; gap: 3px; }
  .meeting-copy strong { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: var(--font-size-body); font-weight: var(--font-weight-semibold); letter-spacing: var(--tracking-head); line-height: var(--line-height-tight); }
  .meta { display: flex; align-items: center; gap: 0; min-width: 0; overflow: hidden; white-space: nowrap; }
  .meta span + span::before { content: '·'; margin: 0 7px; color: var(--text-dim); }
  .meta .with { color: var(--them-color); }
  /* Which engine/model produced this transcript: reference information. */
  .meta .model { font-family: var(--font-mono); }
  .excerpt { overflow: hidden; color: var(--text-dim); font-size: var(--font-size-control); line-height: 1.45; text-overflow: ellipsis; white-space: nowrap; }
  .excerpt.summary { color: color-mix(in srgb, var(--text) 82%, var(--text-dim)); }
  .excerpt.summary :global(svg) { color: var(--accent-ink); vertical-align: -2px; margin-right: 5px; }
  .excerpt mark { padding: 0 2px; border-radius: 3px; background: rgba(var(--accent-rgb), 0.3); color: var(--text); }
  .side { display: flex; flex-direction: column; align-items: flex-end; gap: 6px; }
  .time { color: var(--text-dim); font-family: var(--font-mono); font-size: var(--font-size-caption); font-variant-numeric: tabular-nums; white-space: nowrap; }
  .badges { display: flex; gap: 4px; }
  .bdg { height: 18px; display: inline-flex; align-items: center; gap: 4px; padding: 0 6px; border-radius: 4px; background: var(--surface-chip); color: var(--text-dim); font-size: var(--font-size-micro); white-space: nowrap; }
  .bdg.hit-time { font-family: var(--font-mono); color: var(--accent-ink); background: rgba(var(--accent-rgb), 0.12); }
  /* A draft still owes its final pass: the honest "retry pending" marker. */
  .bdg.draft { color: var(--warning-text); background: color-mix(in srgb, var(--warning-text) 12%, transparent); }
  .row-menu { position: relative; flex: 0 0 auto; }
  /* The menu button is always visible and clickable: a hover-only reveal
     vanished wherever the host delivers no hover (the translucent Qt window,
     touch). At rest it stays quiet; the hovered or focused row brings it to
     full strength. 36px target, one size up from the shared icon control. */
  .more-btn { width: 36px; height: 36px; flex: 0 0 36px; color: var(--text-dim); opacity: 0.55; transition: opacity var(--dur-fast), color var(--dur-fast), background var(--dur-fast); }
  .meeting:hover .more-btn, .meeting:focus-within .more-btn, .more-btn[aria-expanded="true"] { opacity: 1; }
  .more-btn:hover, .more-btn[aria-expanded="true"] { color: var(--accent-ink); background: rgba(var(--accent-rgb), 0.1); }
  .menu {
    position: absolute; top: calc(100% + 4px); right: 0; z-index: 20; width: 220px; padding: 5px;
    display: flex; flex-direction: column; gap: 1px;
    border: 1px solid var(--border); border-radius: var(--radius-md);
    background: var(--bg-elev); box-shadow: 0 12px 30px rgba(0, 0, 0, 0.45);
  }
  .menu-item {
    display: flex; align-items: center; gap: 9px; width: 100%; padding: 7px 9px;
    border: 0; border-radius: var(--radius-sm); background: transparent;
    color: var(--text); font-size: var(--font-size-control); text-align: left;
  }
  .menu-item :global(svg) { flex: 0 0 auto; color: var(--text-dim); }
  .menu-item:hover:not(:disabled), .menu-item:focus-visible { background: var(--hover-quiet); outline: none; }
  .menu-item:disabled { opacity: 0.45; }
  .menu-item.danger, .menu-item.danger :global(svg) { color: var(--danger-text); }
  .menu-sep { height: 1px; margin: 4px 0; background: var(--border); }
</style>

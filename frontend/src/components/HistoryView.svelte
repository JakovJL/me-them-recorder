<script>
  import { onMount } from 'svelte';
  import {
    ChevronRight, Clock3, Copy, FileText, Pencil, RefreshCw, Search, Sparkles, Trash2,
  } from 'lucide-svelte';
  import {
    meetings, recState, transcriptionState, analysisState, questionState,
  } from '../lib/store.js';
  import { call, showToast } from '../lib/bridge.js';
  import { t, msg, locale } from '../lib/i18n.svelte.js';
  import { formatDateTime, formatDuration } from '../lib/format.js';

  let search = '';
  let refreshing = false;
  let opening = '';

  // Opening a meeting stays available while an analysis/Q&A runs in the
  // background (the job saves its result for the meeting it belongs to);
  // deleting still waits for every job to finish.
  $: busy = ['recording', 'paused', 'saving'].includes($recState)
    || $transcriptionState === 'running';
  $: locked = busy || $analysisState === 'running' || $questionState === 'running';
  $: query = search.trim().toLocaleLowerCase();
  $: filtered = $meetings.filter((meeting) => {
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

  async function deleteMeeting(meeting, event) {
    event.stopPropagation();
    if (locked) return;
    const label = meeting.title || formatDateTime(meeting.saved_at, $locale) || meeting.stem;
    if (!window.confirm($t('history.confirmDelete', { name: label }))) return;
    try {
      const result = await call('delete_meeting', meeting.stem);
      if (result.ok) {
        meetings.update((list) => list.filter((m) => m.stem !== meeting.stem));
        showToast($t('history.deleted'), 'ok');
      } else {
        showToast($t('history.deleteFailed', { error: $msg(result.error) }), 'error');
      }
    } catch (error) {
      showToast($t('history.deleteFailed', { error: error?.message || error }), 'error');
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

  async function renameMeeting(meeting, event) {
    event.stopPropagation();
    if (locked) return;
    const title = window.prompt($t('history.renamePrompt'), meeting.title || '');
    if (title === null) return;
    try {
      const result = await call('rename_meeting', meeting.stem, title);
      if (result.ok) {
        meetings.update((list) => list.map((m) => m.stem === meeting.stem ? { ...m, title: result.title } : m));
      } else {
        showToast($t('history.deleteFailed', { error: $msg(result.error) }), 'error');
      }
    } catch (error) {
      showToast($t('history.deleteFailed', { error: error?.message || error }), 'error');
    }
  }

  onMount(refreshMeetings);
</script>

<section class="history-view">
  <header>
    <div>
      <h2>{$t('history.title')}</h2>
      <p>{$t('history.subtitle')}</p>
    </div>
    <button class="refresh" on:click={refreshMeetings} disabled={refreshing} aria-label={$t('history.refresh')}>
      <RefreshCw size={16} class={refreshing ? 'spin' : ''} />{$t('history.refresh')}
    </button>
  </header>

  <div class="toolbar">
    <Search size={16} />
    <input bind:value={search} placeholder={$t('history.searchPlaceholder')} aria-label={$t('history.searchPlaceholder')} />
    <span>{$t('history.savedCount', { count: $meetings.length })}</span>
  </div>

  {#if !$meetings.length && !refreshing}
    <div class="empty card">
      <span><FileText size={28} /></span>
      <h3>{$t('history.emptyTitle')}</h3>
      <p>{$t('history.emptyDesc')}</p>
    </div>
  {:else if !filtered.length}
    <div class="empty card">
      <span><Search size={26} /></span>
      <h3>{$t('history.noResultsTitle')}</h3>
      <p>{$t('history.noResultsDesc')}</p>
    </div>
  {:else}
    <div class="meeting-list">
      {#each filtered as meeting (meeting.stem)}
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
          <span class="file-icon"><FileText size={20} /></span>
          <span class="meeting-copy">
            <strong>{meeting.title || formatDateTime(meeting.saved_at, $locale) || $t('history.unknownDate')}</strong>
            <span class="meta">
              <span><Clock3 size={13} />{formatDuration(meeting.duration)}</span>
              <span>{$t('history.segments', { count: meeting.segment_count })}</span>
              {#if meeting.has_analysis}<span class="summary"><Sparkles size={12} />{$t('history.hasSummary')}</span>{/if}
            </span>
            <span class="excerpt">{meeting.excerpt || $t('history.noExcerpt')}</span>
          </span>
          <span class="open-state">
            {#if opening === meeting.stem}<RefreshCw size={17} class="spin" />{:else}<ChevronRight size={19} />{/if}
          </span>
          <button
            class="copy-btn"
            on:click={(e) => copyMeeting(meeting, e)}
            aria-label={$t('transcript.copy')}
            title={$t('transcript.copy')}
          ><Copy size={14} /></button>
          <button
            class="rename-btn"
            on:click={(e) => renameMeeting(meeting, e)}
            disabled={locked}
            aria-label={$t('history.rename')}
            title={$t('history.rename')}
          ><Pencil size={14} /></button>
          <button
            class="delete-btn"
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

<style>
  .history-view { flex: 1; min-width: 0; min-height: 0; padding: 22px; display: flex; flex-direction: column; }
  header { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; }
  h2 { margin: 0; font-size: var(--font-size-page-title); }
  header p { margin: 4px 0 0; color: var(--text-dim); font-size: var(--font-size-control); }
  .refresh { min-height: 34px; padding: 0 11px; display: flex; align-items: center; gap: 7px; border: 1px solid var(--border); background: var(--bg-elev-2); color: var(--text); font-size: var(--font-size-control); }
  .toolbar { height: 42px; margin: 18px 0 12px; padding: 0 12px; display: flex; align-items: center; gap: 9px; border: 1px solid var(--border); border-radius: 10px; background: var(--bg-elev); color: var(--text-dim); }
  .toolbar input { min-width: 0; flex: 1; border: none; outline: none; background: transparent; color: var(--text); }
  .toolbar > span { font-size: var(--font-size-caption); white-space: nowrap; }
  .meeting-list { min-height: 0; padding: 2px 5px 6px 2px; display: flex; flex-direction: column; gap: 9px; overflow-y: auto; }
  .meeting { width: 100%; padding: 14px; display: flex; align-items: center; gap: 13px; color: var(--text); text-align: left; box-shadow: var(--shadow-soft); }
  .meeting:hover:not(:disabled) { border-color: rgba(99, 102, 241, 0.55); transform: translateY(-1px); }
  .file-icon { width: 42px; height: 42px; flex: 0 0 42px; display: grid; place-items: center; border-radius: 11px; background: rgba(99, 102, 241, 0.13); color: var(--accent-hover); }
  .meeting-copy { min-width: 0; flex: 1; display: flex; flex-direction: column; gap: 5px; }
  .meeting-copy strong { font-size: var(--font-size-subheading); line-height: var(--line-height-tight); }
  .meta { display: flex; align-items: center; gap: 11px; color: var(--text-dim); font-size: var(--font-size-caption); }
  .meta span { display: inline-flex; align-items: center; gap: 4px; }
  .meta .summary { color: var(--accent-hover); }
  .excerpt { overflow: hidden; color: var(--text-dim); font-size: var(--font-size-control); line-height: 1.45; text-overflow: ellipsis; white-space: nowrap; }
  .open-state { color: var(--text-dim); }
  .copy-btn, .rename-btn, .delete-btn { width: 32px; height: 32px; flex: 0 0 32px; display: grid; place-items: center; border-radius: 8px; background: transparent; color: var(--text-dim); transition: opacity 0.15s, color 0.15s, background 0.15s; }
  .rename-btn, .delete-btn { opacity: 0; }
  .meeting:hover .rename-btn, .meeting:hover .delete-btn,
  .rename-btn:focus-visible, .delete-btn:focus-visible { opacity: 1; }
  .copy-btn:hover:not(:disabled), .rename-btn:hover:not(:disabled) { color: var(--accent-hover); background: rgba(99, 102, 241, 0.1); }
  .delete-btn:hover:not(:disabled) { color: var(--danger-text); background: color-mix(in srgb, var(--danger-border) 14%, transparent); }
  .empty { width: min(480px, 92%); margin: auto; padding: 30px; display: flex; flex-direction: column; align-items: center; text-align: center; box-shadow: var(--shadow-soft); }
  .empty > span { width: 54px; height: 54px; display: grid; place-items: center; border-radius: 15px; background: rgba(99, 102, 241, 0.13); color: var(--accent-hover); }
  .empty h3 { margin: 15px 0 6px; font-size: var(--font-size-heading); }
  .empty p { margin: 0; color: var(--text-dim); font-size: var(--font-size-body); }
</style>

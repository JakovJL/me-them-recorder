<script>
  import { onMount } from 'svelte';
  import {
    ChevronRight, Clock3, FileText, RefreshCw, Search, Sparkles,
  } from 'lucide-svelte';
  import {
    meetings, recState, transcriptionState, analysisState, questionState,
  } from '../lib/store.js';
  import { call, showToast } from '../lib/bridge.js';
  import { t, msg, locale } from '../lib/i18n.svelte.js';

  let search = '';
  let refreshing = false;
  let opening = '';

  $: locked = ['recording', 'paused', 'saving'].includes($recState)
    || $transcriptionState === 'running'
    || $analysisState === 'running'
    || $questionState === 'running';
  $: query = search.trim().toLocaleLowerCase();
  $: filtered = $meetings.filter((meeting) => !query
    || meeting.stem.toLocaleLowerCase().includes(query)
    || (meeting.excerpt || '').toLocaleLowerCase().includes(query));

  function formatDate(value, activeLocale) {
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return '';
    return new Intl.DateTimeFormat(activeLocale === 'ru' ? 'ru-RU' : 'en-US', {
      day: 'numeric', month: 'long', year: 'numeric',
      hour: '2-digit', minute: '2-digit',
    }).format(date);
  }

  function formatDuration(value) {
    const seconds = Math.max(0, Math.round(Number(value) || 0));
    const hours = Math.floor(seconds / 3600);
    const minutes = Math.floor((seconds % 3600) / 60);
    const rest = seconds % 60;
    return hours
      ? `${hours}:${String(minutes).padStart(2, '0')}:${String(rest).padStart(2, '0')}`
      : `${minutes}:${String(rest).padStart(2, '0')}`;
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
    if (locked || opening) return;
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
        <button
          class="meeting card"
          on:click={() => openMeeting(meeting)}
          disabled={locked || Boolean(opening)}
          aria-label={$t('history.openAria', {
            date: formatDate(meeting.saved_at, $locale) || $t('history.unknownDate'),
          })}
        >
          <span class="file-icon"><FileText size={20} /></span>
          <span class="meeting-copy">
            <strong>{formatDate(meeting.saved_at, $locale) || $t('history.unknownDate')}</strong>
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
        </button>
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
  button:disabled { opacity: 0.5; cursor: default; }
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
  .empty { width: min(480px, 92%); margin: auto; padding: 30px; display: flex; flex-direction: column; align-items: center; text-align: center; box-shadow: var(--shadow-soft); }
  .empty > span { width: 54px; height: 54px; display: grid; place-items: center; border-radius: 15px; background: rgba(99, 102, 241, 0.13); color: var(--accent-hover); }
  .empty h3 { margin: 15px 0 6px; font-size: var(--font-size-heading); }
  .empty p { margin: 0; color: var(--text-dim); font-size: var(--font-size-body); }
  :global(.spin) { animation: spin 1s linear infinite; }
  @keyframes spin { to { transform: rotate(360deg); } }
</style>

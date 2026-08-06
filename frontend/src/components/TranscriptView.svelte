<script>
  import { Copy, Plus, Search, UsersRound } from 'lucide-svelte';
  import { onDestroy, tick } from 'svelte';
  import {
    transcript, analysis, captureWarning, transcriptMode, transcriptFocus,
    transcriptDraft, transcriptionState, settings, themName,
    resetRecordingUi,
  } from '../lib/store.js';
  import { speakerLabel } from '../lib/speaker.js';
  import { _hhmmss } from '../lib/format.js';
  import { buildTranscriptText } from '../lib/clipboard.js';
  import { itemTimestamp } from '../lib/meeting.js';
  import { call, showToast } from '../lib/bridge.js';
  import RemapDialog from './RemapDialog.svelte';
  import { t, msg } from '../lib/i18n.svelte.js';

  let remapOpen = false;
  let search = '';
  let highlighted = '';
  let highlightTimer;

  $: query = search.trim().toLocaleLowerCase();
  $: filtered = query
    ? $transcript.filter((segment) => (
      `${segment.speaker || ''} ${segment.text || ''} ${_hhmmss(segment.start)}`
        .toLocaleLowerCase()
        .includes(query)
    ))
    : $transcript;
  $: if ($transcriptFocus) revealTimestamp($transcriptFocus);

  // --- Inline Decision/Task Highlights -----------------------------------
  // Match transcript segments to analysis items by exact HH:MM:SS string,
  // the same key the rest of the cross-view navigation already uses.
  $: decisionTimestamps = new Set(
    ($analysis?.decisions || [])
      .map((item) => itemTimestamp(item))
      .filter(Boolean),
  );
  $: taskTimestamps = new Set(
    ($analysis?.tasks || [])
      .map((item) => itemTimestamp(item))
      .filter(Boolean),
  );

  function lineAnnotation(segment) {
    const ts = _hhmmss(segment.start);
    if (decisionTimestamps.has(ts)) return 'decision';
    if (taskTimestamps.has(ts)) return 'task';
    return '';
  }

  onDestroy(() => clearTimeout(highlightTimer));

  function speakerClass(speaker) {
    return speaker === 'me' ? 'me' : speaker === 'them' ? 'them' : 'unknown';
  }

  async function revealTimestamp(timestamp) {
    transcriptFocus.set(null);
    search = '';
    await tick();
    const target = Array.from(document.querySelectorAll('[data-transcript-timestamp]'))
      .find((node) => node.dataset.transcriptTimestamp === timestamp);
    if (!target) return;
    target.scrollIntoView({ behavior: 'smooth', block: 'center' });
    highlighted = timestamp;
    clearTimeout(highlightTimer);
    highlightTimer = setTimeout(() => (highlighted = ''), 2600);
  }

  async function copyTranscript() {
    if ($transcript.length === 0) return;
    const text = buildTranscriptText($transcript, {
      withTimestamp: true,
      meName: $settings.me_name,
      themName: $themName,
    });
    try {
      const result = await call('copy_transcript', text);
      showToast(
        result?.ok
          ? $t('transcript.copied')
          : $t('transcript.copyFailed', {
            error: $msg(result?.error, 'recorder.unknownError'),
          }),
        result?.ok ? 'info' : 'error',
      );
    } catch (error) {
      showToast($t('transcript.copyError', { error }), 'error');
    }
  }
</script>

<section class="transcript-view">
  <div class="actions">
    <button class="subtle" on:click={resetRecordingUi}><Plus size={15} />{$t('transcript.newRecording')}</button>
    <button class="primary" on:click={copyTranscript} disabled={$transcript.length === 0}><Copy size={15} />{$t('transcript.copy')}</button>
    {#if $transcriptMode === 'room'}
      <button
        class="subtle"
        on:click={() => (remapOpen = true)}
        disabled={$transcript.length === 0}
      ><UsersRound size={15} />{$t('transcript.whoIsWho')}</button>
    {/if}
  </div>

  {#if $captureWarning}<div class="capture-warning" role="alert">{$msg($captureWarning)}</div>{/if}
  {#if $transcriptDraft}
    <span class="draft-badge" title={$t('workspace.draftTooltip')}>
      {$t('workspace.draft')}
    </span>
  {/if}
  {#if $transcriptDraft}
    <div class="draft-notice" class:error={$transcriptionState === 'error'} role="status">
      <strong>{$t($transcriptionState === 'running' ? 'transcript.draftFinalizingTitle' : 'transcript.draftFailedTitle')}</strong>
      <span>{$t($transcriptionState === 'running' ? 'transcript.draftFinalizingDesc' : 'transcript.draftFailedDesc')}</span>
    </div>
  {/if}

  <div class="toolbar">
    <label class="search">
      <Search size={15} />
      <input bind:value={search} placeholder={$t('transcript.searchPlaceholder')} aria-label={$t('transcript.searchAria')} />
      {#if query}<span>{$t('transcript.ofCount', { found: filtered.length, total: $transcript.length })}</span>{/if}
    </label>
  </div>

  <div class="transcript-body">
    {#each filtered as segment}
      <article
        class="line {speakerClass(segment.speaker)}"
        class:highlighted={highlighted === _hhmmss(segment.start)}
        class:decision={lineAnnotation(segment) === 'decision'}
        class:task={lineAnnotation(segment) === 'task'}
        data-transcript-timestamp={_hhmmss(segment.start)}
      >
        <span class="timestamp">[{_hhmmss(segment.start)}]</span>
        <span class="speaker">{speakerLabel(segment, $settings.me_name, $themName)}:</span>
        <span class="text">{segment.text}</span>
      </article>
    {:else}
      <div class="empty">{query ? $t('transcript.emptySearch') : $t('transcript.empty')}</div>
    {/each}
  </div>
</section>

<RemapDialog open={remapOpen} />

<style>
  .transcript-view { flex: 1; min-width: 0; min-height: 0; padding: 18px; display: flex; flex-direction: column; }
  .actions { display: flex; align-items: center; justify-content: flex-end; gap: 7px; flex-wrap: wrap; }
  button { min-height: 32px; padding: 0 10px; display: inline-flex; align-items: center; gap: 6px; font-size: var(--font-size-control); }
  .primary { background: var(--accent); color: #fff; }
  .primary:hover:not(:disabled) { background: var(--accent-hover); }
  .subtle { background: var(--bg-elev-2); color: var(--text); border: 1px solid var(--border); }
  .capture-warning { margin-top: 12px; padding: 9px 11px; border: 1px solid var(--danger-border); border-radius: 8px; background: color-mix(in srgb, var(--danger-border) 12%, transparent); color: var(--danger-text); font-size: var(--font-size-control); }
  .draft-badge { align-self: flex-start; margin-top: 12px; padding: 2px 8px; border: 1px solid var(--warn-border, #f59e0b40); border-radius: 4px; background: var(--warn-bg, #f59e0b20); color: var(--warn-fg, #f59e0b); font-size: 0.75rem; font-weight: 600; }
  .draft-notice { margin-top: 12px; padding: 10px 12px; display: flex; flex-direction: column; gap: 3px; border: 1px solid color-mix(in srgb, var(--accent) 45%, var(--border)); border-radius: 8px; background: color-mix(in srgb, var(--accent) 10%, transparent); font-size: var(--font-size-control); }
  .draft-notice span { color: var(--text-dim); }
  .draft-notice.error { border-color: var(--danger-border); background: color-mix(in srgb, var(--danger-border) 10%, transparent); }
  .draft-notice.error strong { color: var(--danger-text); }
  .toolbar { margin: 14px 0 12px; display: flex; align-items: center; }
  .search { width: min(440px, 100%); height: 36px; padding: 0 10px; display: flex; align-items: center; gap: 8px; border: 1px solid var(--border); border-radius: 9px; background: var(--bg-elev-2); color: var(--text-dim); }
  .search:focus-within { border-color: var(--accent); }
  .search input { min-width: 0; flex: 1; border: none; outline: none; background: transparent; color: var(--text); font: inherit; font-size: var(--font-size-control); }
  .search span { font-size: var(--font-size-caption); white-space: nowrap; }

  .transcript-body { flex: 1; min-width: 0; min-height: 0; overflow-y: auto; padding-right: 7px; display: flex; flex-direction: column; gap: 5px; -webkit-user-select: text; -moz-user-select: text; user-select: text; cursor: text; }
  .line { padding: 7px 9px; display: grid; grid-template-columns: 72px max-content 1fr; gap: 7px; border-radius: 8px; font-size: var(--font-size-body); line-height: var(--line-height-body); transition: background 0.2s, box-shadow 0.2s; }
  .line:hover { background: var(--surface-subtle); }
  .line.highlighted { background: rgba(99, 102, 241, 0.18); box-shadow: inset 3px 0 var(--accent) !important; }
  .line.decision { box-shadow: inset 3px 0 var(--decision-color); background: rgba(129, 140, 248, 0.06); }
  .line.task { box-shadow: inset 3px 0 var(--task-color); background: rgba(103, 196, 138, 0.06); }
  .timestamp { color: var(--text-dim); font-variant-numeric: tabular-nums; }
  .speaker { font-weight: var(--font-weight-semibold); }
  .me .speaker { color: var(--me-color); }
  .them .speaker { color: var(--them-color); }
  .text { min-width: 0; overflow-wrap: anywhere; }
  .empty { margin: auto; color: var(--text-dim); font-size: var(--font-size-body); }
  @media (max-width: 980px) {
    .actions { justify-content: flex-start; }
    .line { grid-template-columns: 72px max-content 1fr; }
  }
  @media (prefers-reduced-motion: reduce) {
    .line { transition: none; }
  }
</style>

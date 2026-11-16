<script>
  import { onDestroy } from 'svelte';
  import { call, setFullscreen } from '../lib/bridge.js';
  import { startWindowDrag, stopWindowDrag } from '../lib/window-drag.js';
  import { settings, status, updateDialogOpen, updateStatus, recState, messages, messagesOpen, messagesUnread, fullscreen, view, batch, logsOpen } from '../lib/store.js';
  import { t, msg } from '../lib/i18n.svelte.js';
  import { AlertTriangle, Download, Maximize2, Minimize2, ScrollText } from 'lucide-svelte';
  import ActivityCenter from './ActivityCenter.svelte';

  // A running batch keeps a compact action in the titlebar on every view:
  // the queue card (and its Cancel) lives on the recorder, so leaving that
  // view used to erase every trace of the running import (BUG-007). The
  // action only navigates — it never touches the queue or the backend.
  $: batchRunning = $batch.state === 'running';
  $: batchCompleted = $batch.done + $batch.failed + $batch.cancelled;
  // Honest queue position, never an invented percent: the current file's
  // 1-based index while the backend names one, otherwise the number of
  // finished files (done + failed + cancelled) — both bounded by the queue.
  $: batchPosition = $batch.total
    ? Math.min($batch.total, Number.isInteger($batch.current) ? $batch.current + 1 : batchCompleted)
    : 0;
  $: batchTooltip = ($batch.current_name
    ? $t('batch.transcribing', { name: $batch.current_name })
    : $t('batch.progressTitle'))
    + ` · ${$t('batch.progress', { done: batchPosition, total: $batch.total })}`;

  // Tally lamp: like a camera's REC light, it stays lit for the whole
  // session wherever the user navigates (history, workspace, settings).
  // On the recorder screen itself the central transport (red Stop, timer,
  // Pause) is the one recording signal; a second REC chip there was a third
  // duplicate next to the sidebar plate, so the tally stays for the other
  // views only.
  $: tallyOn = ['recording', 'paused', 'saving'].includes($recState)
    && $view !== 'recorder';
  // Rendered only while actually lit: an unlit "REC" chip read as a brand
  // sticker in idle and diluted the one indicator that must never be ignored.
  // No lamp means not recording.
  // While actively recording the red transport, the timer and the tally lamp
  // already say it — a "Recording…" breadcrumb would be a fifth repetition.
  // The status line still carries pause, saving, transcription and errors.
  $: recording = $recState === 'recording';

  // Pressing the titlebar moves the window (lib/window-drag.js binds the
  // listeners on each press, so the titlebar rebuilt after Ghost mode keeps
  // dragging). Buttons stop propagation so their clicks don't start a drag.
  // Full screen fills the work area, so the window stays put there.
  // Minimize/close go through the Python bridge, because pywebview does not
  // expose window control to JS.
  function onTitlebarMousedown(event) {
    if ($fullscreen) return;
    startWindowDrag(event);
  }

  onDestroy(stopWindowDrag);

  function minimize() {
    call('minimize_window');
  }

  function toggleFullscreen() {
    setFullscreen(!$fullscreen);
  }

  function close() {
    call('close_window');
  }
</script>

<div class="titlebar" role="presentation" on:mousedown={onTitlebarMousedown}>
  <div class="identity">
    <span class="title">Me/Them Recorder</span>
    <span class="version">v{$settings.version}</span>
    <!-- Session log: always visible next to the version — the support path
         when something went wrong (open, Copy, send). -->
    <button
      class="logs"
      on:mousedown|stopPropagation
      on:click={() => logsOpen.set(true)}
      title={$t('logs.open')}
      aria-label={$t('logs.open')}
    >
      <ScrollText size={11} />
    </button>
    {#if tallyOn}
      <span class="tally on" title={$t('topbar.rec')} aria-hidden="true">
        <span class="lamp danger"></span><span class="tally-text">REC</span>
      </span>
    {/if}
    {#if batchRunning}
      <!-- Persistent batch progress on every view: a native button (separate
           from the titlebar drag region), returning to the recorder where
           the queue card and its Cancel live. Queue position only — no
           percent, no live-region announcement. -->
      <button
        class="batch"
        on:mousedown|stopPropagation
        on:click={() => view.set('recorder')}
        title={batchTooltip}
        aria-label={`${$t('sidebar.recording')}: ${$t('batch.progressTitle')} · ${$t('batch.progress', { done: batchPosition, total: $batch.total })}`}
      >
        <span class="batch-title">{$t('batch.progressTitle')}</span>
        {#if $batch.current_name}<span class="batch-name">{$batch.current_name}</span>{/if}
        <span class="batch-count">{$t('batch.progress', { done: batchPosition, total: $batch.total })}</span>
      </button>
    {/if}
    {#if ['available', 'downloading', 'ready', 'error'].includes($updateStatus.state) && $updateStatus.available_version}
      <button class="update" on:mousedown|stopPropagation on:click={() => updateDialogOpen.set(true)} title={$t('update.open')}>
        <Download size={11} /> v{$updateStatus.available_version}
      </button>
    {/if}
    {#if $messages.length > 0}
      <!-- Durable counterpart of the 4-second toast: the lamp that stays lit
           after the toast is gone. The dot is the "something happened that you
           have not read" signal; the count keeps it honest. -->
      <button
        class="log"
        class:unread={$messagesUnread > 0}
        on:mousedown|stopPropagation
        on:click={() => messagesOpen.set(true)}
        title={$t('messages.open')}
        aria-label={$t('messages.open')}
      >
        <AlertTriangle size={11} />
        {#if $messagesUnread > 0}<span class="lamp warn" aria-hidden="true"></span>{/if}
        <span class="log-count">{$messages.length}</span>
      </button>
    {/if}
  </div>
  {#if $status && !recording}
    <span class="status" class:indeterminate={$status.indeterminate}>{$msg($status)}</span>
  {/if}
  <ActivityCenter />
  <div class="btns">
    <button class="tb" on:mousedown|stopPropagation on:click={minimize} title={$t('topbar.minimize')} aria-label={$t('topbar.minimize')}>–</button>
    <button
      class="tb"
      on:mousedown|stopPropagation
      on:click={toggleFullscreen}
      title={$fullscreen ? $t('topbar.exitFullscreen') : $t('topbar.fullscreen')}
      aria-label={$fullscreen ? $t('topbar.exitFullscreen') : $t('topbar.fullscreen')}
      aria-pressed={$fullscreen}
    >
      {#if $fullscreen}<Minimize2 size={13} />{:else}<Maximize2 size={13} />{/if}
    </button>
    <button class="tb close" on:mousedown|stopPropagation on:click={close} title={$t('topbar.close')} aria-label={$t('topbar.close')}>✕</button>
  </div>
</div>

<style>
  .titlebar {
    height: 34px;
    flex: 0 0 34px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 0 10px;
    background: var(--bar-bg);
    border-bottom: 1px solid var(--border);
    user-select: none;
  }
  .identity { display: flex; align-items: center; gap: 7px; min-width: 0; overflow: hidden; }
  .title {
    flex: 0 0 auto;
    white-space: nowrap;
    font-size: var(--font-size-body);
    font-weight: var(--font-weight-semibold);
    color: var(--text);
  }
  .version { color: var(--text-dim); font-size: var(--font-size-micro); font-family: var(--font-mono); }
  /* Session-log chip: always visible beside the version; quiet like the
     other titlebar chips, accent-bordered on hover. */
  .logs { display: inline-flex; align-items: center; padding: 3px 7px; border: 1px solid var(--border); border-radius: var(--radius-full); color: var(--text-dim); background: var(--surface-subtle); }
  .logs:hover { color: var(--text); border-color: var(--accent); }
  /* Tally lamp — the always-on recording indicator: record-red like a
     broadcast monitor, shown only while a session is live. */
  .tally {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    padding: 2px 6px;
    border-radius: var(--radius-full);
    background: var(--surface-subtle);
    color: var(--text-dim);
    font-size: var(--font-size-micro);
    line-height: 1;
  }
  .tally-text { font-family: var(--font-mono); font-weight: var(--font-weight-semibold); letter-spacing: 0.08em; }
  .tally.on { background: rgba(var(--record-rgb), 0.14); color: var(--danger-text); }
  .update { display: inline-flex; align-items: center; gap: 3px; padding: 3px 7px; border: 1px solid color-mix(in srgb, var(--accent) 45%, var(--border)); border-radius: var(--radius-full); color: var(--accent-ink); background: color-mix(in srgb, var(--accent) 12%, transparent); font-size: var(--font-size-micro); font-family: var(--font-mono); }
  .update:hover { background: color-mix(in srgb, var(--accent) 20%, transparent); }
  /* Quiet batch progress action. The current filename is the part that truncates;
     label and counts stay fixed, so a long name can never push the window
     controls (or the status line) out of the 900px-wide shell. */
  .batch { display: inline-flex; align-items: center; gap: 4px; padding: 3px 7px; border: 1px solid var(--border); border-radius: var(--radius-sm); color: var(--text-dim); background: var(--surface-subtle); font-size: var(--font-size-micro); font-family: var(--font-mono); min-width: 0; flex: 0 1 auto; }
  .batch:hover { color: var(--text); border-color: var(--accent); }
  .batch-title { flex: 0 0 auto; }
  .batch-name { flex: 0 1 auto; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .batch-count { flex: 0 0 auto; font-weight: var(--font-weight-semibold); font-variant-numeric: tabular-nums; }
  /* Message-log chip: quiet when everything has been read, warning-toned while
     unread entries wait; the lamp carries the same warning tone. */
  .log { position: relative; display: inline-flex; align-items: center; gap: 4px; padding: 3px 7px; border: 1px solid var(--border); border-radius: var(--radius-full); color: var(--text-dim); background: var(--surface-subtle); font-size: var(--font-size-micro); font-family: var(--font-mono); }
  .log:hover { color: var(--text); border-color: var(--accent); }
  .log.unread { border-color: color-mix(in srgb, var(--warning-text) 45%, var(--border)); color: var(--warning-text); background: color-mix(in srgb, var(--warning-text) 10%, transparent); }
  .log-count { font-weight: var(--font-weight-semibold); }
  /* Transient status breadcrumb (backend + bridge publish into the ``status``
     store): finalizing transcript, saved segments, transcription progress.
     Subtle by design — the activity pill and the screens carry the
     prominent state; this is the at-a-glance line. */
  .status {
    flex: 1;
    min-width: 0;
    margin: 0 12px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    text-align: center;
    color: var(--text-dim);
    font-size: var(--font-size-caption);
  }
  /* Indeterminate jobs (single-request analysis/Q&A) have no percent to
     count up to; a gentle pulse keeps the label visibly alive instead of
     reading as a stuck message. */
  .status.indeterminate { animation: statusPulse 1.3s ease-in-out infinite; }
  @keyframes statusPulse {
    0%, 100% { opacity: 1; }
    50% { opacity: 0.4; }
  }
  @media (prefers-reduced-motion: reduce) {
    .status.indeterminate { animation: none; }
  }
  .btns { display: flex; flex: 0 0 auto; gap: 4px; }
  .tb {
    width: 30px;
    height: 24px;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    background: transparent;
    color: var(--text-dim);
    font-size: var(--font-size-subheading);
    line-height: 1;
    border-radius: var(--radius-sm);
  }
  .tb:hover { background: var(--hover-strong); color: var(--text); }
  .tb:active { background: var(--hover-pressed); color: var(--text); }
  .tb.close:hover { background: var(--record-deep); color: var(--on-danger); }
</style>

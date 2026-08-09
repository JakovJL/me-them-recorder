<script>
  import { call } from '../lib/bridge.js';
  import { settings, status, updateDialogOpen, updateStatus } from '../lib/store.js';
  import { t, msg } from '../lib/i18n.svelte.js';
  import logoUrl from '../assets/logo.svg';
  import { Download } from 'lucide-svelte';

  // Window drag is handled natively by pywebview: the titlebar carries the
  // `.pywebview-drag-region` class and `easy_drag=False` makes only that
  // region draggable (see webview/js/events.py). Buttons stop propagation so
  // their clicks don't start a drag. Minimize/close go through the Python
  // bridge, because pywebview does not expose window control to JS.
  function minimize() {
    call('minimize_window');
  }

  function close() {
    call('close_window');
  }
</script>

<div class="titlebar pywebview-drag-region">
  <div class="identity">
    <img src={logoUrl} alt="" class="logo" />
    <span class="title">Me/Them Recorder</span>
    <span class="version">v{$settings.version}</span>
    {#if ['available', 'downloading', 'ready', 'error'].includes($updateStatus.state) && $updateStatus.available_version}
      <button class="update" on:mousedown|stopPropagation on:click={() => updateDialogOpen.set(true)} title={$t('update.open')}>
        <Download size={11} /> v{$updateStatus.available_version}
      </button>
    {/if}
  </div>
  {#if $status}
    <span class="status" class:indeterminate={$status.indeterminate}>{$msg($status)}</span>
  {/if}
  <div class="btns">
    <button class="tb" on:mousedown|stopPropagation on:click={minimize} title={$t('topbar.minimize')} aria-label={$t('topbar.minimize')}>–</button>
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
    background: var(--bg-elev);
    border-bottom: 1px solid var(--border);
    user-select: none;
  }
  .identity { display: flex; align-items: center; gap: 7px; min-width: 0; overflow: hidden; }
  .logo { width: 20px; height: 20px; border-radius: var(--radius-sm); }
  .title {
    font-size: var(--font-size-body);
    font-weight: var(--font-weight-semibold);
    color: var(--text);
  }
  .version { color: var(--text-dim); font-size: var(--font-size-micro); }
  .update { display: inline-flex; align-items: center; gap: 3px; padding: 3px 7px; border: 1px solid color-mix(in srgb, var(--accent) 45%, var(--border)); border-radius: var(--radius-full); color: var(--accent-hover); background: color-mix(in srgb, var(--accent) 12%, transparent); font-size: var(--font-size-micro); }
  .update:hover { background: color-mix(in srgb, var(--accent) 20%, transparent); }
  /* Transient status breadcrumb (backend + bridge publish into the ``status``
     store): finalizing transcript, saved segments, transcription progress.
     Subtle by design — the stage card in the right sidebar carries the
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
  .btns { display: flex; gap: 4px; }
  .tb {
    width: 30px;
    height: 24px;
    background: transparent;
    color: var(--text-dim);
    font-size: var(--font-size-subheading);
    line-height: 1;
    border-radius: var(--radius-sm);
  }
  .tb:hover { background: var(--bg-elev-2); color: var(--text); }
  .tb.close:hover { background: #c0392b; color: #fff; }
</style>

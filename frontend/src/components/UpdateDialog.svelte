<script>
  import { call, showToast } from '../lib/bridge.js';
  import { updateDialogOpen, updateStatus } from '../lib/store.js';
  import { locale, msg, t } from '../lib/i18n.svelte.js';
  import { formatBytes, formatDateTime } from '../lib/format.js';
  import { AlertTriangle, Download, Loader, RotateCcw, ShieldCheck } from 'lucide-svelte';
  import Dialog from './Dialog.svelte';
  import ProgressBar from './ProgressBar.svelte';
  import { progressPercent } from '../lib/feedback.js';

  $: state = $updateStatus.state;
  $: total = Number($updateStatus.total_bytes || $updateStatus.size || 0);
  $: done = Number($updateStatus.downloaded_bytes || 0);
  $: progress = progressPercent(done, total);

  function close() {
    if (state !== 'downloading' && !$updateStatus.installing) updateDialogOpen.set(false);
  }

  async function run(method) {
    const result = await call(method);
    if (result && result.ok === false) showToast($msg(result.error), 'error');
  }
</script>

{#if $updateDialogOpen}
  <Dialog
    title={$t('update.title')}
    subtitle={$t('update.versionTransition', {
      current: $updateStatus.current_version,
      next: $updateStatus.available_version,
    })}
    onClose={close}
    zIndex={140}
    closeDisabled={state === 'downloading' || $updateStatus.installing}
    closeAriaLabel={$t('update.later')}
    backdropAriaLabel={$t('update.later')}
  >
    <svelte:fragment slot="icon"><Download size={21} /></svelte:fragment>

      <div class="meta">
        {#if $updateStatus.published_at}<span class="status-pill">{formatDateTime($updateStatus.published_at, $locale)}</span>{/if}
        {#if total}<span class="status-pill">{formatBytes(total, $t, $locale)}</span>{/if}
      </div>

      <div class="notes panel">
        <strong>{$t('update.whatsNew')}</strong>
        <div>{$updateStatus.notes || $t('update.noNotes')}</div>
      </div>

      <div class="security notice success" role="note">
        <ShieldCheck size={17} />
        <span>{$t('update.checksumNotice')}</span>
      </div>
      <div class="warning notice warn" role="note">
        <AlertTriangle size={17} />
        <span>{$t('update.smartScreenNotice')}</span>
      </div>

      {#if state === 'downloading'}
        <div class="download-progress">
          <div><span>{$t('update.downloading')}</span>{#if progress !== null}<strong>{Math.round(progress)}%</strong>{/if}</div>
          <div class="track"><ProgressBar label={$t('update.downloading')} {done} {total} large /></div>
          <small>{formatBytes(done, $t, $locale)}{#if total > 0} / {formatBytes(total, $t, $locale)}{/if}</small>
        </div>
      {/if}

      {#if $updateStatus.error}
        <div class="error notice danger"><AlertTriangle size={17} aria-hidden="true" /><span>{$msg($updateStatus.error)}</span></div>
      {/if}

    <svelte:fragment slot="footer">
      {#if state === 'downloading'}
        <button class="btn btn-ghost" on:click={() => run('cancel_update_download')}>{$t('update.cancel')}</button>
      {:else if state === 'ready'}
        <button class="btn btn-ghost" on:click={close} disabled={$updateStatus.installing}>{$t('update.later')}</button>
        <button class="btn btn-primary" on:click={() => run('install_update')} disabled={$updateStatus.installing}>
          {#if $updateStatus.installing}<span class="spin"><Loader size={16} /></span>{:else}<RotateCcw size={16} />{/if}
          {$updateStatus.installing ? $t('update.verifying') : $t('update.installRestart')}
        </button>
      {:else}
        <button class="btn btn-ghost" on:click={close}>{$t('update.later')}</button>
        <button class="btn btn-primary" on:click={() => run('download_update')}><Download size={16} /> {$t('update.download')}</button>
      {/if}
    </svelte:fragment>
  </Dialog>
{/if}

<style>
  .meta { display: flex; gap: 8px; margin: 16px 0 10px; color: var(--text-dim); font-size: var(--font-size-caption); }
  .notes { padding: 14px; }
  .notes strong { display: block; margin-bottom: 8px; }
  .notes div { max-height: 180px; overflow: auto; overflow-wrap: anywhere; color: var(--text-dim); white-space: pre-wrap; user-select: text; }
  .security, .warning { display: flex; align-items: flex-start; gap: 9px; margin-top: 10px; padding: 10px 12px; font-size: var(--font-size-control); }
  .download-progress { margin-top: 16px; }
  .download-progress > div:first-child { display: flex; justify-content: space-between; gap: 12px; }
  .download-progress strong { flex-shrink: 0; font-variant-numeric: tabular-nums; }
  .track { margin: 7px 0 5px; }
  .download-progress small { color: var(--text-dim); }
  .error { margin-top: 12px; padding: 10px 12px; display: flex; align-items: flex-start; gap: 8px; overflow-wrap: anywhere; user-select: text; }
  .error :global(svg) { flex-shrink: 0; margin-top: 2px; }
</style>

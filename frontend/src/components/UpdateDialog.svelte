<script>
  import { call, showToast } from '../lib/bridge.js';
  import { updateDialogOpen, updateStatus } from '../lib/store.js';
  import { locale, msg, t } from '../lib/i18n.svelte.js';
  import { formatBytes, formatDateTime } from '../lib/format.js';
  import { AlertTriangle, Download, Loader, RotateCcw, ShieldCheck } from 'lucide-svelte';
  import Dialog from './Dialog.svelte';

  $: state = $updateStatus.state;
  $: total = Number($updateStatus.total_bytes || $updateStatus.size || 0);
  $: done = Number($updateStatus.downloaded_bytes || 0);
  $: progress = total > 0 ? Math.min(100, Math.max(0, done / total * 100)) : 0;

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
        {#if $updateStatus.published_at}<span>{formatDateTime($updateStatus.published_at, $locale)}</span>{/if}
        {#if total}<span>{formatBytes(total, $t)}</span>{/if}
      </div>

      <div class="notes">
        <strong>{$t('update.whatsNew')}</strong>
        <div>{$updateStatus.notes || $t('update.noNotes')}</div>
      </div>

      <div class="security" role="note">
        <ShieldCheck size={17} />
        <span>{$t('update.checksumNotice')}</span>
      </div>
      <div class="warning" role="note">
        <AlertTriangle size={17} />
        <span>{$t('update.smartScreenNotice')}</span>
      </div>

      {#if state === 'downloading'}
        <div class="download-progress">
          <div><span>{$t('update.downloading')}</span><strong>{Math.round(progress)}%</strong></div>
          <div class="track"><div class="fill" style={`width:${progress}%`}></div></div>
          <small>{formatBytes(done, $t)} / {formatBytes(total, $t)}</small>
        </div>
      {/if}

      {#if $updateStatus.error}
        <div class="error">{$msg($updateStatus.error)}</div>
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
  .meta span { padding: 3px 8px; border-radius: var(--radius-full); background: var(--surface-chip); }
  .notes { padding: 14px; border: 1px solid var(--border); border-radius: var(--radius-md); background: var(--surface-subtle); }
  .notes strong { display: block; margin-bottom: 8px; }
  .notes div { max-height: 180px; overflow: auto; color: var(--text-dim); white-space: pre-wrap; user-select: text; }
  .security, .warning { display: flex; align-items: flex-start; gap: 9px; margin-top: 10px; padding: 10px 12px; border-radius: var(--radius-md); font-size: var(--font-size-control); }
  .security { color: var(--success-text); background: color-mix(in srgb, var(--success-text) 10%, transparent); }
  .warning { color: var(--warning-text); background: color-mix(in srgb, var(--warning-text) 10%, transparent); }
  .download-progress { margin-top: 16px; }
  .download-progress > div:first-child { display: flex; justify-content: space-between; }
  .track { height: 7px; margin: 7px 0 5px; overflow: hidden; border-radius: var(--radius-full); background: var(--bg-elev-2); }
  .fill { height: 100%; border-radius: inherit; background: var(--accent); transition: width .2s ease; }
  .download-progress small { color: var(--text-dim); }
  .error { margin-top: 12px; padding: 10px; border: 1px solid var(--danger-border); border-radius: var(--radius-sm); color: var(--danger-text); }
</style>

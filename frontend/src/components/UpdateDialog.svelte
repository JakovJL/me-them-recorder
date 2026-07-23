<script>
  import { call, showToast } from '../lib/bridge.js';
  import { updateDialogOpen, updateStatus } from '../lib/store.js';
  import { locale, msg, t } from '../lib/i18n.svelte.js';
  import { formatBytes, formatDateTime } from '../lib/format.js';
  import { AlertTriangle, Download, Loader, RotateCcw, ShieldCheck, X } from 'lucide-svelte';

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

  function handleKeydown(event) {
    if (event.key === 'Escape') close();
  }
</script>

<svelte:window on:keydown={handleKeydown} />

{#if $updateDialogOpen}
  <div class="overlay">
    <button class="backdrop" on:click={close} aria-label={$t('update.later')}></button>
    <div class="modal" role="dialog" aria-modal="true" aria-labelledby="update-title">
      <header>
        <div class="icon"><Download size={21} /></div>
        <div>
          <h2 id="update-title">{$t('update.title')}</h2>
          <p>{$t('update.versionTransition', {
            current: $updateStatus.current_version,
            next: $updateStatus.available_version,
          })}</p>
        </div>
        <button class="close" on:click={close} disabled={state === 'downloading' || $updateStatus.installing} aria-label={$t('update.later')}><X size={18} /></button>
      </header>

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

      <footer>
        {#if state === 'downloading'}
          <button class="secondary" on:click={() => run('cancel_update_download')}>{$t('update.cancel')}</button>
        {:else if state === 'ready'}
          <button class="secondary" on:click={close} disabled={$updateStatus.installing}>{$t('update.later')}</button>
          <button class="primary" on:click={() => run('install_update')} disabled={$updateStatus.installing}>
            {#if $updateStatus.installing}<span class="spin"><Loader size={16} /></span>{:else}<RotateCcw size={16} />{/if}
            {$updateStatus.installing ? $t('update.verifying') : $t('update.installRestart')}
          </button>
        {:else}
          <button class="secondary" on:click={close}>{$t('update.later')}</button>
          <button class="primary" on:click={() => run('download_update')}><Download size={16} /> {$t('update.download')}</button>
        {/if}
      </footer>
    </div>
  </div>
{/if}

<style>
  .overlay { position: fixed; inset: 0; z-index: 140; display: grid; place-items: center; }
  .backdrop { position: absolute; inset: 0; width: 100%; height: 100%; border-radius: 0; background: rgba(0,0,0,.62); }
  .modal { position: relative; width: min(560px, calc(100vw - 40px)); max-height: calc(100vh - 48px); overflow: auto; padding: 22px; border: 1px solid var(--border); border-radius: 16px; background: var(--bg-elev); box-shadow: var(--shadow); }
  header { display: flex; align-items: flex-start; gap: 12px; }
  .icon { display: grid; place-items: center; width: 40px; height: 40px; flex: 0 0 40px; border-radius: 12px; color: var(--accent-hover); background: color-mix(in srgb, var(--accent) 15%, transparent); }
  h2 { margin: 0; color: var(--text); font-size: var(--font-size-heading); }
  header p { margin: 3px 0 0; color: var(--text-dim); }
  .close { margin-left: auto; padding: 6px; color: var(--text-dim); background: transparent; }
  .close:hover { color: var(--text); background: var(--bg-elev-2); }
  .meta { display: flex; gap: 8px; margin: 16px 0 10px; color: var(--text-dim); font-size: var(--font-size-caption); }
  .meta span { padding: 3px 8px; border-radius: 999px; background: var(--surface-chip); }
  .notes { padding: 14px; border: 1px solid var(--border); border-radius: 12px; background: var(--surface-subtle); }
  .notes strong { display: block; margin-bottom: 8px; }
  .notes div { max-height: 180px; overflow: auto; color: var(--text-dim); white-space: pre-wrap; user-select: text; }
  .security, .warning { display: flex; align-items: flex-start; gap: 9px; margin-top: 10px; padding: 10px 12px; border-radius: 10px; font-size: var(--font-size-control); }
  .security { color: var(--success-text); background: color-mix(in srgb, var(--success-text) 10%, transparent); }
  .warning { color: var(--warning-text); background: color-mix(in srgb, var(--warning-text) 10%, transparent); }
  .download-progress { margin-top: 16px; }
  .download-progress > div:first-child { display: flex; justify-content: space-between; }
  .track { height: 7px; margin: 7px 0 5px; overflow: hidden; border-radius: 999px; background: var(--bg-elev-2); }
  .fill { height: 100%; border-radius: inherit; background: var(--accent); transition: width .2s ease; }
  .download-progress small { color: var(--text-dim); }
  .error { margin-top: 12px; padding: 10px; border: 1px solid var(--danger-border); border-radius: 9px; color: var(--danger-text); }
  footer { display: flex; justify-content: flex-end; gap: 9px; margin-top: 18px; }
  footer button { display: inline-flex; align-items: center; gap: 7px; padding: 9px 14px; }
  .secondary { color: var(--text); background: var(--bg-elev-2); }
  .primary { color: #fff; background: var(--accent-active); }
</style>

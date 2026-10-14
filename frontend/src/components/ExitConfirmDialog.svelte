<script>
  import { exitConfirmOpen } from '../lib/store.js';
  import { call } from '../lib/bridge.js';
  import { t } from '../lib/i18n.svelte.js';
  import { Clock3, LogOut } from 'lucide-svelte';
  import Dialog from './Dialog.svelte';

  let busy = false;
  async function choose(method) {
    if (busy) return;
    busy = true;
    if (method === 'exit_now') exitConfirmOpen.set(false);
    try {
      await call(method);
    } catch (error) {
      exitConfirmOpen.set(true);
    } finally {
      busy = false;
    }
  }

  function cancel() {
    if (busy) return;
    exitConfirmOpen.set(false);
    call('cancel_exit_confirm');
  }

</script>

{#if $exitConfirmOpen}
  <Dialog
    title={$t('exitConfirm.title')}
    subtitle={$t('exitConfirm.description')}
    onClose={cancel}
    zIndex={160}
    closeDisabled={busy}
    closeAriaLabel={$t('exitConfirm.keepWorking')}
    backdropAriaLabel={$t('exitConfirm.keepWorking')}
    initialFocus="[data-keep-working]"
  >
    <svelte:fragment slot="icon"><Clock3 size={21} /></svelte:fragment>
    <div class="notice warn">{$t('exitConfirm.notice')}</div>
    <svelte:fragment slot="footer">
      <button data-keep-working class="btn btn-ghost" on:click={cancel} disabled={busy}>{$t('exitConfirm.keepWorking')}</button>
      <button class="btn danger" on:click={() => choose('exit_now')} disabled={busy}><LogOut size={16} />{$t('exitConfirm.exitNow')}</button>
      <button class="btn btn-primary" on:click={() => choose('exit_wait_and_save')} disabled={busy}>
        <Clock3 size={16} />{$t('exitConfirm.waitAndSave')}
      </button>
    </svelte:fragment>
  </Dialog>
{/if}

<style>
  .notice { margin-top: 16px; padding: 12px 14px; }
  .danger { color: var(--on-danger); background: var(--danger-fill); }
  .danger:hover:not(:disabled) { background: var(--record-deep); }
</style>

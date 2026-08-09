<script>
  import { tick } from 'svelte';
  import { exitConfirmOpen } from '../lib/store.js';
  import { call } from '../lib/bridge.js';
  import { t } from '../lib/i18n.svelte.js';
  import { Clock3, LogOut } from 'lucide-svelte';
  import Dialog from './Dialog.svelte';
  import { firstActionableIndex, focusCycleIndex, restoreFocus } from '../lib/focus-trap.js';

  let busy = false;
  let modal;
  let keepWorkingButton;
  let opener = null;
  let dialogWasOpen = false;

  $: if ($exitConfirmOpen && !dialogWasOpen) {
    dialogWasOpen = true;
    opener = document.activeElement;
    tick().then(() => {
      if (!$exitConfirmOpen || !modal) return;
      const controls = actionableControls();
      const index = firstActionableIndex(controls);
      (keepWorkingButton || controls[index])?.focus();
    });
  }

  $: if (!$exitConfirmOpen && dialogWasOpen) {
    dialogWasOpen = false;
    restoreFocus(opener);
    opener = null;
  }

  function actionableControls() {
    return modal
      ? [...modal.querySelectorAll('button:not([disabled])')]
      : [];
  }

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

  // Escape-to-close is owned by the Dialog shell (calls cancel); this handler
  // only cycles focus through the modal's controls.
  function handleKeydown(event) {
    if (event.key !== 'Tab') return;
    const controls = actionableControls();
    if (!controls.length) return;
    const next = focusCycleIndex(
      controls.indexOf(document.activeElement),
      controls.length,
      event.shiftKey,
    );
    event.preventDefault();
    controls[next].focus();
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
    bind:modalEl={modal}
    onModalKeydown={handleKeydown}
    modalTabindex={-1}
  >
    <svelte:fragment slot="icon"><Clock3 size={21} /></svelte:fragment>
    <div class="notice">{$t('exitConfirm.notice')}</div>
    <svelte:fragment slot="footer">
      <button bind:this={keepWorkingButton} class="btn btn-ghost" on:click={cancel} disabled={busy}>{$t('exitConfirm.keepWorking')}</button>
      <button class="btn danger" on:click={() => choose('exit_now')} disabled={busy}><LogOut size={16} />{$t('exitConfirm.exitNow')}</button>
      <button class="btn btn-primary" on:click={() => choose('exit_wait_and_save')} disabled={busy}>
        <Clock3 size={16} />{$t('exitConfirm.waitAndSave')}
      </button>
    </svelte:fragment>
  </Dialog>
{/if}

<style>
  .notice { margin-top: 16px; padding: 12px 14px; border-radius: var(--radius-md); color: var(--warning-text); background: color-mix(in srgb, var(--warning-text) 10%, transparent); }
  .danger { color: #fff; background: var(--danger-fill); }
  .danger:hover:not(:disabled) { background: var(--record-deep); }
</style>

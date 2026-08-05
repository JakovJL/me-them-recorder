<script>
  import { tick } from 'svelte';
  import { exitConfirmOpen } from '../lib/store.js';
  import { call } from '../lib/bridge.js';
  import { t } from '../lib/i18n.svelte.js';
  import { Clock3, LogOut, X } from 'lucide-svelte';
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

  function handleKeydown(event) {
    if (event.key === 'Escape') {
      event.preventDefault();
      cancel();
      return;
    }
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
  <div class="overlay">
    <button class="backdrop" on:click={cancel} aria-label={$t('exitConfirm.keepWorking')}></button>
    <div
      class="modal"
      bind:this={modal}
      role="dialog"
      aria-modal="true"
      tabindex="-1"
      aria-labelledby="exit-confirm-title"
      on:keydown={handleKeydown}
    >
      <header>
        <div class="icon"><Clock3 size={21} /></div>
        <div>
          <h2 id="exit-confirm-title">{$t('exitConfirm.title')}</h2>
          <p>{$t('exitConfirm.description')}</p>
        </div>
        <button class="close" on:click={cancel} disabled={busy} aria-label={$t('exitConfirm.keepWorking')}><X size={18} /></button>
      </header>
      <div class="notice">{$t('exitConfirm.notice')}</div>
      <footer>
        <button bind:this={keepWorkingButton} class="secondary" on:click={cancel} disabled={busy}>{$t('exitConfirm.keepWorking')}</button>
        <button class="danger" on:click={() => choose('exit_now')} disabled={busy}><LogOut size={16} />{$t('exitConfirm.exitNow')}</button>
        <button class="primary" on:click={() => choose('exit_wait_and_save')} disabled={busy}>
          <Clock3 size={16} />{$t('exitConfirm.waitAndSave')}
        </button>
      </footer>
    </div>
  </div>
{/if}

<style>
  .overlay { position: fixed; inset: 0; z-index: 160; display: grid; place-items: center; }
  .backdrop { position: absolute; inset: 0; width: 100%; height: 100%; border-radius: 0; background: rgba(0,0,0,.62); }
  .modal { position: relative; width: min(560px, calc(100vw - 40px)); padding: 22px; border: 1px solid var(--border); border-radius: 16px; background: var(--bg-elev); box-shadow: var(--shadow); }
  header { display: flex; align-items: flex-start; gap: 12px; }
  .icon { display: grid; place-items: center; width: 40px; height: 40px; flex: 0 0 40px; border-radius: 12px; color: var(--warning-text); background: color-mix(in srgb, var(--warning-text) 15%, transparent); }
  h2 { margin: 0; color: var(--text); font-size: var(--font-size-heading); }
  header p { margin: 5px 0 0; color: var(--text-dim); }
  .close { margin-left: auto; padding: 6px; color: var(--text-dim); background: transparent; }
  .close:hover { color: var(--text); background: var(--bg-elev-2); }
  .notice { margin-top: 16px; padding: 12px 14px; border-radius: 10px; color: var(--warning-text); background: color-mix(in srgb, var(--warning-text) 10%, transparent); }
  footer { display: flex; justify-content: flex-end; flex-wrap: wrap; gap: 9px; margin-top: 18px; }
  footer button { display: inline-flex; align-items: center; gap: 7px; padding: 9px 14px; }
  .secondary { color: var(--text); background: var(--bg-elev-2); }
  .danger { color: #fff; background: var(--danger-text); }
  .primary { color: #fff; background: var(--accent-active); }
</style>

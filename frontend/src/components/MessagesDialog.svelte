<script>
  import { tick } from 'svelte';
  import { AlertTriangle, AlertCircle, Bell, Trash2 } from 'lucide-svelte';
  import { t, msg, locale } from '../lib/i18n.svelte.js';
  import { formatDateTime } from '../lib/format.js';
  import {
    messages, messagesOpen, markMessagesRead, clearMessages,
    view, meetingTab, recState, transcriptionState,
  } from '../lib/store.js';
  import { firstActionableIndex, focusCycleIndex, restoreFocus } from '../lib/focus-trap.js';
  import Dialog from './Dialog.svelte';

  let modal;
  let opener = null;
  let wasOpen = false;

  // Same lock the left sidebar applies to navigation: while a capture or a
  // transcription is in flight the user must not be pulled away from it, so a
  // log entry's jump target stays inert (the row still reads clearly).
  $: navLocked = ['recording', 'paused', 'saving', 'save_error'].includes($recState)
    || $transcriptionState === 'running';

  // Reading the log clears the badge. Opening the dialog is the read action, so
  // an entry that arrives afterwards raises the count again.
  $: if ($messagesOpen) markMessagesRead();

  // The shared Dialog shell owns Escape; focus management is the caller's job
  // (same contract as ConfirmDialog / ExitConfirmDialog).
  $: if ($messagesOpen && !wasOpen) {
    wasOpen = true;
    opener = document.activeElement;
    tick().then(() => {
      if (!$messagesOpen || !modal) return;
      const controls = actionableControls();
      const index = firstActionableIndex(controls);
      controls[index]?.focus();
    });
  }

  $: if (!$messagesOpen && wasOpen) {
    wasOpen = false;
    restoreFocus(opener);
    opener = null;
  }

  function actionableControls() {
    return modal
      ? [...modal.querySelectorAll('button:not([disabled])')]
      : [];
  }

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

  function close() {
    messagesOpen.set(false);
  }

  function openEntry(entry) {
    if (navLocked || !entry?.target) return;
    if (entry.target.meetingTab) meetingTab.set(entry.target.meetingTab);
    if (entry.target.view) view.set(entry.target.view);
    close();
  }
</script>

{#if $messagesOpen}
  <Dialog
    title={$t('messages.title')}
    subtitle={$t('messages.hint')}
    onClose={close}
    zIndex={130}
    size="lg"
    closeAriaLabel={$t('messages.close')}
    backdropAriaLabel={$t('messages.close')}
    bind:modalEl={modal}
    onModalKeydown={handleKeydown}
    modalTabindex={-1}
  >
    <svelte:fragment slot="icon"><Bell size={21} /></svelte:fragment>

    {#if $messages.length === 0}
      <p class="empty">{$t('messages.empty')}</p>
    {:else}
      <ul class="log">
        {#each $messages as entry (entry.id)}
          <li>
            {#if entry.target && !navLocked}
              <button class="row" on:click={() => openEntry(entry)}>
                <span class="icon" class:error={entry.kind === 'error'}>
                  {#if entry.kind === 'error'}<AlertCircle size={16} />{:else}<AlertTriangle size={16} />{/if}
                </span>
                <span class="copy">{$msg(entry.message)}</span>
                <span class="at">{formatDateTime(new Date(entry.at), $locale)}</span>
              </button>
            {:else}
              <div class="row static">
                <span class="icon" class:error={entry.kind === 'error'}>
                  {#if entry.kind === 'error'}<AlertCircle size={16} />{:else}<AlertTriangle size={16} />{/if}
                </span>
                <span class="copy">{$msg(entry.message)}</span>
                <span class="at">{formatDateTime(new Date(entry.at), $locale)}</span>
              </div>
            {/if}
          </li>
        {/each}
      </ul>
    {/if}

    <svelte:fragment slot="footer">
      <button class="btn btn-ghost" on:click={close}>{$t('messages.close')}</button>
      <button class="btn btn-ghost" on:click={clearMessages} disabled={$messages.length === 0}>
        <Trash2 size={15} />{$t('messages.clear')}
      </button>
    </svelte:fragment>
  </Dialog>
{/if}

<style>
  .empty { margin: 18px 0 6px; color: var(--text-dim); }
  .log { list-style: none; margin: 16px 0 4px; padding: 0; max-height: 46vh; overflow: auto; display: flex; flex-direction: column; gap: 6px; }
  .row {
    width: 100%; display: flex; align-items: flex-start; gap: 9px;
    padding: 9px 10px; text-align: left;
    border: 1px solid var(--border); border-radius: var(--radius-sm);
    background: var(--surface-subtle); color: var(--text);
  }
  button.row:hover { border-color: var(--accent); cursor: pointer; }
  .row.static { cursor: default; }
  .icon { flex: 0 0 auto; color: var(--warning-text); }
  .icon.error { color: var(--danger-text); }
  .copy { flex: 1; min-width: 0; overflow-wrap: anywhere; white-space: pre-wrap; }
  .at { flex: 0 0 auto; color: var(--text-dim); font-size: var(--font-size-caption); font-family: var(--font-mono); }
</style>

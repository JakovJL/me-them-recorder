<script>
  import { tick } from 'svelte';
  import Dialog from './Dialog.svelte';
  import { firstActionableIndex, focusCycleIndex, restoreFocus } from '../lib/focus-trap.js';

  // Themed replacement for window.confirm / window.prompt. Renders through the
  // shared Dialog shell (CSS variables, so it follows the studio/indigo visual
  // style and the dark/light theme) with a message, an optional single-line
  // input (prompt mode, e.g. rename), and Cancel / Confirm footer buttons.
  // Owns focus trapping and Escape-to-close, like the other app dialogs.
  export let open = false;
  export let title = '';
  export let message = '';
  export let confirmLabel = '';
  export let cancelLabel = '';
  // Red confirm button (destructive actions such as delete).
  export let danger = false;
  // Show a text input; the confirmed value is the trimmed input text.
  export let prompt = false;
  export let placeholder = '';
  export let initialValue = '';
  export let maxlength = 120;
  export let busy = false;
  // Above every app dialog (Settings 100, Update 140, Local setup/exit 160),
  // so a confirm triggered from inside another modal still sits on top.
  export let zIndex = 180;
  // onConfirm(value: string) — value is '' in confirm mode.
  export let onConfirm = null;
  export let onCancel = null;

  let value = initialValue;
  let modal;
  let inputEl;
  let opener = null;
  let wasOpen = false;

  $: if (open && !wasOpen) {
    wasOpen = true;
    value = initialValue;
    opener = document.activeElement;
    tick().then(() => {
      if (!open || !modal) return;
      if (prompt && inputEl) {
        inputEl.focus();
      } else {
        const controls = actionableControls();
        const index = firstActionableIndex(controls);
        (controls[index] || controls[controls.length - 1])?.focus();
      }
    });
  }

  $: if (!open && wasOpen) {
    wasOpen = false;
    restoreFocus(opener);
    opener = null;
  }

  function actionableControls() {
    return modal
      ? [...modal.querySelectorAll('button:not([disabled])')]
      : [];
  }

  // Escape-to-close is owned by the Dialog shell (calls cancel, which respects
  // ``busy``); this handler only cycles focus. Enter on a focused button fires
  // the native click, and the input owns its own Enter-to-confirm, so no
  // global Enter handling is needed here.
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

  function confirm() {
    if (busy) return;
    onConfirm?.(prompt ? value.trim() : '');
  }

  function cancel() {
    if (busy) return;
    onCancel?.();
  }
</script>

{#if open}
  <Dialog
    {title}
    onClose={cancel}
    {zIndex}
    closeDisabled={busy}
    closeAriaLabel={cancelLabel}
    backdropClickable={!busy}
    bind:modalEl={modal}
    onModalKeydown={handleKeydown}
    modalTabindex={-1}
  >
    {#if message}<div class="message">{message}</div>{/if}
    {#if prompt}
      <input
        class="input dialog-input"
        bind:this={inputEl}
        bind:value={value}
        {placeholder}
        {maxlength}
        disabled={busy}
        on:keydown={(e) => {
          if (e.key === 'Enter') {
            e.preventDefault();
            confirm();
          }
        }}
      />
    {/if}
    <svelte:fragment slot="footer">
      <button class="btn btn-ghost" on:click={cancel} disabled={busy}>{cancelLabel}</button>
      <button class={danger ? 'btn btn-danger' : 'btn btn-primary'} on:click={confirm} disabled={busy}>{confirmLabel}</button>
    </svelte:fragment>
  </Dialog>
{/if}

<style>
  .message {
    margin-top: 14px;
    color: var(--text);
    font-size: var(--font-size-control);
    line-height: var(--line-height-body);
    white-space: pre-line;
  }
  .dialog-input { margin-top: 14px; }
</style>

<script>
  import Dialog from './Dialog.svelte';

  // Themed replacement for window.confirm / window.prompt. Renders through the
  // shared Dialog shell (CSS variables, so it follows the studio/indigo visual
  // style and the dark/light theme) with a message, an optional single-line
  // input (prompt mode, e.g. rename), and Cancel / Confirm footer buttons.
  // The shell owns focus; prompts start at the input, confirmations at Cancel.
  export let open = false;
  export let title = '';
  export let message = '';
  export let confirmLabel = '';
  export let cancelLabel = '';
  // Red confirm button (destructive actions such as delete).
  export let danger = false;
  // Optional middle answer (e.g. "Don't save" between Cancel and Save).
  export let extraLabel = '';
  export let onExtra = null;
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
  let wasOpen = false;

  $: if (open && !wasOpen) {
    wasOpen = true;
    value = initialValue;
  }

  $: if (!open && wasOpen) {
    wasOpen = false;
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
    initialFocus={prompt ? '.dialog-input' : '[data-dialog-cancel]'}
  >
    {#if message}<div class="message">{message}</div>{/if}
    {#if prompt}
      <input
        class="input dialog-input"
        aria-label={title}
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
      <button data-dialog-cancel class="btn btn-ghost" on:click={cancel} disabled={busy}>{cancelLabel}</button>
      {#if extraLabel}
        <button data-dialog-extra class="btn btn-ghost" on:click={() => { if (!busy) onExtra?.(); }} disabled={busy}>{extraLabel}</button>
      {/if}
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
    overflow-wrap: anywhere;
  }
  .dialog-input { margin-top: 14px; }
</style>

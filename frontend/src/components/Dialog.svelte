<script context="module">
  // Topmost-dialog guard: with nested modals (e.g. the glossary hub opening
  // a draft sub-dialog), Escape must close only the dialog on top of the
  // stack — a per-instance window handler would fire for every mounted
  // dialog at once.
  const escapeStack = [];
  let escapeSeq = 0;
</script>

<script>
  import { onDestroy } from 'svelte';
  import { X } from 'lucide-svelte';

  // Shared modal shell: overlay + backdrop + header (icon/title/subtitle/close)
  // + body slot + optional footer slot. Owns Escape-to-close and exposes the
  // modal element via bind:modalEl so callers can run focus traps on it.
  export let title = '';
  export let subtitle = '';
  export let onClose = null;
  // 'md' (560px) | 'lg' (610px) | 'wide' (720px) | 'xl' (780px, fixed-height
  // two-pane layout)
  export let size = 'md';
  export let zIndex = 100;
  export let closeHidden = false;
  export let closeDisabled = false;
  export let backdropClickable = true;
  export let headBordered = false;
  export let closeAriaLabel = '';
  export let backdropAriaLabel = '';
  export let modalEl = undefined;
  // Optional keydown handler forwarded to the modal element (focus traps).
  export let onModalKeydown = null;
  // Set to -1 when the modal itself must be programmatically focusable.
  export let modalTabindex = null;

  const titleId = `dialog-title-${Math.random().toString(36).slice(2, 8)}`;

  const escapeToken = ++escapeSeq;
  escapeStack.push(escapeToken);
  onDestroy(() => {
    const index = escapeStack.indexOf(escapeToken);
    if (index >= 0) escapeStack.splice(index, 1);
  });

  function onKeydown(event) {
    if (event.key !== 'Escape' || !onClose) return;
    if (escapeStack[escapeStack.length - 1] !== escapeToken) return;
    event.preventDefault();
    onClose();
  }
</script>

<svelte:window on:keydown={onKeydown} />

<div class="overlay" style={`z-index: ${zIndex}`}>
  {#if backdropClickable}
    <button class="backdrop" on:click={onClose} aria-label={backdropAriaLabel}></button>
  {:else}
    <div class="backdrop" aria-hidden="true"></div>
  {/if}
  <div
    class="modal modal-{size} mount-fade"
    class:head-bordered={headBordered}
    bind:this={modalEl}
    role="dialog"
    aria-modal="true"
    aria-labelledby={title ? titleId : undefined}
    on:keydown={onModalKeydown}
    tabindex={modalTabindex}
  >
    <header class="head">
      {#if $$slots.icon}<span class="head-icon"><slot name="icon" /></span>{/if}
      {#if title || subtitle}
        <div class="head-copy">
          <h2 id={titleId}>{title}</h2>
          {#if subtitle}<p>{subtitle}</p>{/if}
        </div>
      {/if}
      {#if !closeHidden && onClose}
        <button class="btn btn-icon close" on:click={onClose} disabled={closeDisabled} aria-label={closeAriaLabel}><X size={18} /></button>
      {/if}
    </header>
    <div class="body"><slot /></div>
    {#if $$slots.footer}
      <footer class="foot"><slot name="footer" /></footer>
    {/if}
  </div>
</div>

<style>
  .overlay { position: fixed; inset: 0; display: grid; place-items: center; }
  /* The veil fades in with the panel's mount fade above it; entry only (a
     close animation would need a deferred unmount). */
  .backdrop { position: absolute; inset: 0; width: 100%; height: 100%; border-radius: 0; background: rgba(0, 0, 0, 0.62); animation: dialog-backdrop 0.14s ease-out; }
  @keyframes dialog-backdrop {
    from { opacity: 0; }
    to { opacity: 1; }
  }
  @media (prefers-reduced-motion: reduce) {
    .backdrop { animation: none; }
  }
  .modal {
    position: relative;
    width: min(560px, calc(100vw - 40px));
    max-height: calc(100vh - 48px);
    overflow: auto;
    padding: 22px;
    border: 1px solid var(--border);
    border-radius: var(--radius-lg);
    background: var(--bg-elev);
    box-shadow: var(--shadow);
  }
  .modal-lg { width: min(610px, calc(100vw - 40px)); }
  .modal-wide { width: min(720px, calc(100vw - 40px)); }
  .modal-xl {
    width: 780px; max-width: 94vw; height: min(620px, 90vh);
    padding: 0; overflow: hidden;
    display: flex; flex-direction: column;
    box-shadow: var(--shadow-soft);
  }
  .head { display: flex; align-items: flex-start; gap: 12px; }
  .modal-xl .head { padding: 17px 20px; }
  .head-bordered { padding-bottom: 15px; border-bottom: 1px solid var(--border); }
  .head-icon {
    display: grid; place-items: center;
    width: 42px; height: 42px; flex: 0 0 42px;
    border-radius: var(--radius-md);
    color: var(--accent-ink);
    background: color-mix(in srgb, var(--accent) 15%, transparent);
  }
  .head-copy { flex: 1; min-width: 0; }
  h2 { margin: 0; color: var(--text); font-size: var(--font-size-heading); letter-spacing: var(--tracking-head); line-height: var(--line-height-tight); }
  .head p { margin: 4px 0 0; color: var(--text-dim); }
  .close { margin-left: auto; align-self: flex-start; }
  .body { display: flex; flex-direction: column; }
  .modal-xl .body { flex: 1; min-height: 0; }
  .foot { display: flex; justify-content: flex-end; flex-wrap: wrap; gap: 9px; margin-top: 18px; }
  /* A slot that renders nothing (conditional footer content) must not add a gap. */
  .foot:empty { display: none; }
  .foot button { padding: 9px 14px; }
  @media (max-width: 640px) {
    .modal, .modal-lg, .modal-wide { width: calc(100vw - 24px); padding: 18px; }
    .foot { flex-direction: column-reverse; }
  }
</style>

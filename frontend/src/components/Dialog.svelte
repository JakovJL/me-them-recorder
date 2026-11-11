<script>
  import { onMount } from 'svelte';
  import { X } from 'lucide-svelte';
  import { t } from '../lib/i18n.svelte.js';
  import { nextDialogOrder, registerModal } from '../lib/focus-trap.js';

  // Shared modal shell: overlay + backdrop + header (icon/title/subtitle/close)
  // + body slot + optional footer slot. Owns focus and dismissal as one stack.
  // ``headless`` drops the visible header (some panels, e.g. Settings, carry
  // their own section chrome and close control): the accessible title stays as
  // a visually hidden heading, and the consumer owns the close affordance.
  export let title = '';
  export let subtitle = '';
  export let onClose = null;
  // 'md' (560px) | 'lg' (610px) | 'wide' (720px) | 'xl' (780px, fixed-height
  // two-pane layout) | 'xxl' (the xl layout filling most of the app window,
  // for long texts that are edited and read in place)
  export let size = 'md';
  export let zIndex = 100;
  export let closeHidden = false;
  export let closeDisabled = false;
  export let backdropClickable = true;
  export let headBordered = false;
  export let headless = false;
  export let closeAriaLabel = '';
  export let backdropAriaLabel = '';
  export let modalEl = undefined;
  // Optional extra key handling; Tab and Escape belong to the shared stack.
  export let onModalKeydown = null;
  export let modalTabindex = -1;
  // Modal-local selector or getter returning a preferred focus target.
  export let initialFocus = null;
  export let returnFocus = null;

  const order = nextDialogOrder();
  const titleId = `dialog-title-${order}`;
  const descriptionId = `dialog-description-${order}`;
  const opener = typeof document === 'undefined' ? null : document.activeElement;
  let layer;

  onMount(() => registerModal(layer, modalEl, {
    order, zIndex, opener,
    initialFocus: () => typeof initialFocus === 'function' ? initialFocus() : initialFocus,
    returnFocus: () => typeof returnFocus === 'function' ? returnFocus() : returnFocus,
    close: requestClose,
  }));

  function requestClose() {
    if (!closeDisabled) onClose?.();
  }
</script>

<div class="overlay" bind:this={layer} style={`z-index: ${zIndex}`}>
  {#if backdropClickable}
    <button type="button" class="backdrop" on:click={requestClose} aria-hidden="true" tabindex="-1"></button>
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
    aria-describedby={subtitle && !headless ? descriptionId : undefined}
    on:keydown={onModalKeydown}
    tabindex={modalTabindex ?? -1}
  >
    {#if headless}
      {#if title}<h2 id={titleId} class="sr-only">{title}</h2>{/if}
      {#if !closeHidden && onClose}
        <!-- Headerless panels still get a dismissal affordance: the close
             floats in the dialog's top-right corner, above the scrolling
             body (conventional for a title-less modal). -->
        <button type="button" class="btn btn-icon headless-close" on:click={requestClose} disabled={closeDisabled} aria-label={closeAriaLabel || backdropAriaLabel || $t('dialog.cancel')}><X size={18} /></button>
      {/if}
    {:else}
    <header class="head">
      {#if $$slots.icon}<span class="head-icon"><slot name="icon" /></span>{/if}
      {#if title || subtitle}
        <div class="head-copy">
          <h2 id={titleId}>{title}</h2>
          {#if subtitle}<p id={descriptionId}>{subtitle}</p>{/if}
        </div>
      {/if}
      {#if !closeHidden && onClose}
        <button type="button" class="btn btn-icon close" on:click={requestClose} disabled={closeDisabled} aria-label={closeAriaLabel || backdropAriaLabel || $t('dialog.cancel')}><X size={18} /></button>
      {/if}
    </header>
    {/if}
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
    overscroll-behavior: contain;
    padding: 22px;
    border: 1px solid var(--border);
    border-radius: var(--radius-lg);
    background: var(--bg-elev);
    box-shadow: var(--shadow);
  }
  .modal-lg { width: min(610px, calc(100vw - 40px)); }
  .modal-wide { width: min(720px, calc(100vw - 40px)); }
  .modal-xl, .modal-xxl {
    width: 780px; max-width: 94vw; height: min(620px, 90vh);
    padding: 0; overflow: hidden;
    display: flex; flex-direction: column;
    box-shadow: var(--shadow-soft);
  }
  .modal-xxl { width: 1180px; height: min(860px, 92vh); }
  .head { display: flex; align-items: flex-start; gap: 12px; }
  :is(.modal-xl, .modal-xxl) .head { padding: 17px 20px; }
  /* Title-less panels: the close floats over the top-right corner and stays
     put while the body scrolls (direct child of the modal, not of .body). */
  .headless-close { position: absolute; top: 10px; right: 10px; z-index: 3; }
  :is(.modal-xl, .modal-xxl) .foot { padding: 0 20px 17px; }
  .head-bordered { padding-bottom: 15px; border-bottom: 1px solid var(--border); }
  .head-icon {
    display: grid; place-items: center;
    width: 42px; height: 42px; flex: 0 0 42px;
    border-radius: var(--radius-md);
    color: var(--accent-ink);
    background: color-mix(in srgb, var(--accent) 15%, transparent);
  }
  .head-copy { flex: 1; min-width: 0; overflow-wrap: anywhere; }
  h2 { margin: 0; color: var(--text); font-size: var(--font-size-heading); letter-spacing: var(--tracking-head); line-height: var(--line-height-tight); }
  .head p { margin: 4px 0 0; color: var(--text-dim); }
  .close { margin-left: auto; align-self: flex-start; }
  .body { display: flex; flex-direction: column; min-width: 0; overscroll-behavior: contain; }
  :is(.modal-xl, .modal-xxl) .body { flex: 1; min-height: 0; }
  .foot { display: flex; justify-content: flex-end; flex-wrap: wrap; gap: 9px; margin-top: 18px; }
  /* A slot that renders nothing (conditional footer content) must not add a gap. */
  .foot:empty { display: none; }
  .foot button { padding: 9px 14px; }
  @media (max-width: 640px) {
    .modal, .modal-lg, .modal-wide { width: calc(100vw - 24px); padding: 18px; }
    .foot { flex-direction: column-reverse; }
  }
</style>

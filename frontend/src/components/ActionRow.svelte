<script>
  // Row-style action button: icon (optional) + title + optional subtitle.
  // Used by the right sidebar's stage card for primary/secondary actions.
  export let variant = 'primary'; // 'primary' | 'secondary' | 'wav'
  export let disabled = false;
  export let ariaBusy = false;
  // Extra class for the icon badge (e.g. 'success' for a saved state).
  export let iconClass = '';
</script>

<button
  class="action-row {variant}"
  class:wav-ready={variant === 'wav'}
  on:click
  disabled={disabled}
  aria-busy={ariaBusy}
>
  {#if $$slots.icon}<span class="action-icon" class:success={iconClass === 'success'}><slot name="icon" /></span>{/if}
  <span class="button-copy">
    <strong><slot name="title" /></strong>
    {#if $$slots.subtitle}<small><slot name="subtitle" /></small>{/if}
  </span>
</button>

<style>
  .action-row {
    width: 100%;
    min-height: 48px;
    padding: 8px;
    display: flex;
    align-items: center;
    gap: 9px;
    text-align: left;
    border: 1px solid transparent;
    border-radius: var(--radius-md);
    background: transparent;
    color: var(--text);
  }
  .action-row.primary { border-color: var(--border); background: var(--bg-elev-2); }
  .action-row.primary:hover:not(:disabled) { border-color: var(--accent); }
  .action-row.wav-ready { border-color: transparent; background: transparent; }
  .action-row.wav-ready:hover:not(:disabled) { border-color: transparent; background: var(--surface-subtle); }
  .action-row.wav-ready:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  .action-row.secondary { min-height: 38px; color: var(--text-dim); }
  .action-row.secondary:hover:not(:disabled) { color: var(--text); background: var(--surface-subtle); }
  .action-row:disabled { opacity: 0.5; cursor: not-allowed; }

  .action-icon {
    width: 33px; height: 33px; flex: 0 0 33px;
    display: grid; place-items: center;
    border-radius: var(--radius-sm);
    background: rgba(var(--accent-rgb), 0.17);
    color: var(--accent-ink);
  }
  .action-icon.success { background: color-mix(in srgb, var(--success-text) 14%, transparent); color: var(--success-text); }

  .button-copy { min-width: 0; flex: 1; display: flex; flex-direction: column; gap: 3px; }
  .button-copy strong { font-size: var(--font-size-body); line-height: var(--line-height-tight); font-weight: var(--font-weight-semibold); color: var(--text); }
  .button-copy small { color: var(--text-dim); font-size: var(--font-size-caption); line-height: 1.4; }
</style>

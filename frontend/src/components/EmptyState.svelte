<script>
  // Shared empty-state: tinted icon + title + description + optional extra
  // content/actions in the default slot.
  export let title = '';
  export let description = '';
  // 'plain' (transparent, margin-auto centered) | 'card' (bordered card)
  export let variant = 'plain';
  // Stretch to fill the parent and center vertically (QuestionsView welcome).
  export let fill = false;
  // 'tinted' (indigo box) | 'plain' (no box, caller styles the icon itself) | 'danger' (red circle)
  export let iconVariant = 'tinted';
  // Optional CSS width (e.g. 'min(560px, 94%)') for the plain variant.
  export let width = '';
</script>

<div
  class="empty-state"
  class:card={variant === 'card'}
  class:fill
  class:plain-icon={iconVariant === 'plain'}
  class:danger-icon={iconVariant === 'danger'}
  style={width ? `width: ${width}` : ''}
>
  {#if $$slots.icon}<span class="empty-icon"><slot name="icon" /></span>{/if}
  {#if title}<h3>{title}</h3>{/if}
  {#if description}<p>{description}</p>{/if}
  {#if $$slots.default}<div class="empty-extra"><slot /></div>{/if}
</div>

<style>
  .empty-state { margin: auto; display: flex; flex-direction: column; align-items: center; text-align: center; }
  .empty-state.fill { min-height: 100%; margin: 0; justify-content: center; }
  .empty-state.card {
    width: min(480px, 92%);
    padding: 30px;
    border: 1px solid var(--border);
    border-radius: var(--radius-md);
    background: var(--bg-elev);
    box-shadow: var(--shadow-soft);
  }
  .empty-icon {
    width: 54px; height: 54px;
    display: grid; place-items: center;
    border-radius: var(--radius-lg);
    background: rgba(var(--accent-rgb), 0.14);
    color: var(--accent-ink);
  }
  .empty-state.plain-icon .empty-icon { background: transparent; }
  .empty-state.danger-icon .empty-icon {
    width: 46px; height: 46px; border-radius: 50%;
    background: color-mix(in srgb, var(--danger-border) 14%, transparent);
    color: var(--danger-text);
    font-size: var(--font-size-page-title); font-weight: var(--font-weight-bold);
  }
  h3 { margin: 15px 0 6px; font-size: var(--font-size-heading); line-height: var(--line-height-tight); }
  p { margin: 0; color: var(--text-dim); font-size: var(--font-size-body); line-height: var(--line-height-body); }
  .empty-extra { width: 100%; display: flex; flex-direction: column; align-items: center; }
</style>

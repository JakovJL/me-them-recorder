<script>
  import { createEventDispatcher } from 'svelte';
  import { ChevronDown, Lock } from 'lucide-svelte';
  import Expandable from './Expandable.svelte';

  // A sidebar setting group that is set once and read often: collapsed, it is
  // one summary line (title + optional badge, a dim second line); expanded,
  // the controls slot in below. ``locked`` keeps it closed with a lock glyph
  // while a recording owns those settings.
  export let id;
  export let open = false;
  export let title = '';
  export let sub = '';
  export let badge = '';
  export let openTitle = '';
  export let locked = false;
  export let warn = false;

  const dispatch = createEventDispatcher();
  $: expanded = open && !locked;

  function toggle() {
    if (locked) return;
    open = !open;
    dispatch('toggle', open);
  }
</script>

<div class="summary" class:open={expanded} class:locked class:warn>
  <button
    class="sum-head"
    type="button"
    aria-expanded={expanded}
    aria-controls={id}
    aria-disabled={locked}
    on:click={toggle}
  >
    <span class="sum-main">
      <span class="sum-title">
        <slot name="icon" />
        <span class="sum-title-text">{expanded && openTitle ? openTitle : title}</span>
        {#if badge && !expanded}<span class="badge">{badge}</span>{/if}
      </span>
      {#if sub && !expanded}<span class="sum-sub" title={sub}>{sub}</span>{/if}
    </span>
    <span class="chev" aria-hidden="true">
      {#if locked}<Lock size={12} />{:else}<ChevronDown size={15} />{/if}
    </span>
  </button>
  <Expandable open={expanded}>
    <div class="sum-body" {id}>
      <slot />
    </div>
  </Expandable>
</div>

<style>
  .summary {
    border: 1px solid var(--border);
    border-radius: var(--radius-md);
    background: var(--card-bg);
    transition: border-color var(--dur-fast) ease;
  }
  .summary.warn { border-color: color-mix(in srgb, var(--warning-text) 45%, var(--border)); }
  .sum-head {
    width: 100%; display: flex; align-items: center; gap: 9px; padding: 9px 10px 9px 11px;
    border: 0; border-radius: var(--radius-md); background: transparent; color: var(--text); text-align: left;
  }
  .sum-head:hover:not([aria-disabled="true"]) { background: var(--hover-quiet); }
  .summary.locked .sum-head { cursor: default; }
  .sum-main { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 3px; }
  .sum-title {
    display: flex; align-items: center; gap: 7px; min-width: 0;
    font-size: var(--font-size-body); font-weight: var(--font-weight-semibold);
  }
  .sum-title :global(svg) { flex: 0 0 auto; color: var(--accent-ink); }
  .sum-title-text { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .badge {
    flex: 0 0 auto; padding: 2px 5px; border-radius: 4px;
    background: var(--surface-chip); color: var(--text-dim);
    font-family: var(--font-mono); font-size: var(--font-size-micro); font-weight: var(--font-weight-medium);
    letter-spacing: var(--tracking-label);
  }
  .sum-sub {
    min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
    color: var(--text-dim); font-size: var(--font-size-caption);
  }
  .summary.warn .sum-sub { color: var(--warning-text); }
  .chev {
    flex: 0 0 26px; width: 26px; height: 26px; display: grid; place-items: center;
    border-radius: var(--radius-sm); color: var(--text-dim);
    transition: transform var(--dur-fast) ease;
  }
  .summary.open .chev { transform: rotate(180deg); }
  .sum-body {
    border-top: 1px solid var(--border);
    padding: 10px 11px 11px;
    display: flex; flex-direction: column; gap: 8px;
  }
</style>

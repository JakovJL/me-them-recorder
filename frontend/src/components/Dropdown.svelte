<script>
  import { createEventDispatcher, onMount, onDestroy } from 'svelte';
  import { ChevronDown, Check } from 'lucide-svelte';

  export let value = '';
  export let options = [];
  export let disabled = false;
  export let id = '';
  export let ariaLabel = '';

  const dispatch = createEventDispatcher();

  $: items = options.flatMap((o) => {
    if (o && typeof o === 'object' && Array.isArray(o.options)) {
      const group = String(o.label ?? '');
      return [
        { value: `__group__${group}`, label: group, disabled: true, header: true },
        ...o.options.map((child) =>
          typeof child === 'string'
            ? { value: child, label: child, disabled: false }
            : { value: child.value, label: child.label, disabled: Boolean(child.disabled) }
        ),
      ];
    }
    return typeof o === 'string'
      ? [{ value: o, label: o, disabled: false }]
      : [{ value: o.value, label: o.label, disabled: Boolean(o.disabled) }];
  });
  $: selected = items.find((o) => o.value === value) || null;

  let open = false;
  let rootEl;
  let activeIndex = -1;

  function toggle() {
    if (disabled) return;
    open = !open;
    if (open) {
      activeIndex = items.findIndex((o) => o.value === value);
      if (activeIndex < 0 || items[activeIndex]?.disabled) {
        activeIndex = firstEnabledIndex();
      }
    }
  }

  function close() {
    open = false;
  }

  function firstEnabledIndex(start = 0) {
    if (!items.length) return -1;
    for (let offset = 0; offset < items.length; offset += 1) {
      const index = (start + offset) % items.length;
      if (!items[index].disabled) return index;
    }
    return -1;
  }

  function moveActive(direction) {
    if (!items.length) return;
    let index = activeIndex;
    for (let offset = 0; offset < items.length; offset += 1) {
      index = (index + direction + items.length) % items.length;
      if (!items[index].disabled) {
        activeIndex = index;
        return;
      }
    }
  }

  function choose(item) {
    if (item.disabled) return;
    if (item.value !== value) dispatch('change', item.value);
    close();
  }

  function onKeydown(e) {
    if (!open) {
      if (e.key === 'ArrowDown' || e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        toggle();
      }
      return;
    }
    if (e.key === 'Escape') {
      e.preventDefault();
      close();
      return;
    }
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      moveActive(1);
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      moveActive(-1);
    } else if (e.key === 'Enter') {
      e.preventDefault();
      if (activeIndex >= 0 && activeIndex < items.length) choose(items[activeIndex]);
    }
  }

  function onWindowClick(e) {
    if (open && rootEl && !rootEl.contains(e.target)) close();
  }

  onMount(() => window.addEventListener('mousedown', onWindowClick));
  onDestroy(() => window.removeEventListener('mousedown', onWindowClick));
</script>

<div class="dropdown" class:open class:disabled bind:this={rootEl}>
  <button
    type="button"
    {id}
    class="trigger"
    {disabled}
    aria-haspopup="listbox"
    aria-expanded={open}
    aria-label={ariaLabel || undefined}
    /* Truncated selected labels (long device names) stay readable on hover. */
    title={selected?.label || undefined}
    on:click={toggle}
    on:keydown={onKeydown}
  >
    <span class="trigger-label" class:placeholder={!selected}>
      {selected ? selected.label : '—'}
    </span>
    <span class="chevron" class:rotated={open}><ChevronDown size={15} /></span>
  </button>

  {#if open}
    <ul class="list" role="listbox" aria-activedescendant={id ? `${id}-opt-${activeIndex}` : undefined}>
      {#each items as item, i}
        {#if item.header}
          <li class="opt-group" role="presentation">{item.label}</li>
        {:else}
          <li
            id={id ? `${id}-opt-${i}` : undefined}
            role="option"
            aria-selected={item.value === value}
            class:active={i === activeIndex}
            class:chosen={item.value === value}
            class:option-disabled={item.disabled}
            aria-disabled={item.disabled ? 'true' : undefined}
            on:mouseenter={() => { if (!item.disabled) activeIndex = i; }}
            on:click={() => choose(item)}
          >
            <span class="opt-label">{item.label}</span>
            {#if item.value === value}<Check size={14} class="opt-check" />{/if}
          </li>
        {/if}
      {/each}
    </ul>
  {/if}
</div>

<style>
  .dropdown { position: relative; }

  .trigger {
    width: 100%;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    background: var(--bg-elev-2);
    color: var(--text);
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    padding: 8px;
    font-size: var(--font-size-control);
    text-align: left;
    transition: border-color 0.15s ease, background 0.15s ease, box-shadow 0.15s ease;
  }
  .trigger:hover:not(:disabled) { border-color: var(--accent); }
  .trigger:focus-visible { outline: none; border-color: var(--accent); box-shadow: 0 0 0 3px rgba(var(--accent-rgb), 0.25); }
  .open .trigger { border-color: var(--accent); }

  .trigger-label { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .trigger-label.placeholder { color: var(--text-dim); }

  .chevron { display: inline-flex; flex: 0 0 auto; color: var(--text-dim); transition: transform 0.18s ease; }
  .chevron.rotated { transform: rotate(180deg); }

  .list {
    position: absolute;
    z-index: 30;
    top: calc(100% + 4px);
    left: 0;
    right: 0;
    margin: 0;
    padding: 4px;
    list-style: none;
    background: var(--bg-elev);
    border: 1px solid var(--border);
    border-radius: var(--radius-md);
    box-shadow: var(--shadow);
    max-height: 240px;
    overflow-y: auto;
    transform-origin: top center;
    animation: pop 0.14s ease-out;
  }

  .list li {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    padding: 7px 8px;
    border-radius: var(--radius-sm);
    font-size: var(--font-size-control);
    color: var(--text);
    cursor: pointer;
    transition: background 0.12s ease;
  }
  .list li.active { background: var(--surface-chip); }
  .list li.chosen { color: var(--accent); font-weight: var(--font-weight-semibold); }
  .list li.opt-group { padding: 7px 8px 3px; color: var(--text-dim); font-size: var(--font-size-micro); font-weight: var(--font-weight-semibold); text-transform: uppercase; letter-spacing: 0.06em; cursor: default; }
  .list li.option-disabled { color: var(--text-dim); opacity: 0.45; cursor: not-allowed; }
  .list li.option-disabled.active { background: transparent; }

  .opt-label { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .opt-check { flex: 0 0 auto; color: var(--accent); }

  @keyframes pop {
    from { opacity: 0; transform: translateY(-4px) scale(0.98); }
    to { opacity: 1; transform: translateY(0) scale(1); }
  }

  @media (prefers-reduced-motion: reduce) {
    .list { animation: none; }
    .chevron { transition: none; }
  }
</style>

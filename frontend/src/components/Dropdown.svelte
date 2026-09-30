<script>
  import { createEventDispatcher, onMount, onDestroy } from 'svelte';
  import { ChevronDown, Download, Loader2 } from 'lucide-svelte';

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
            : {
                value: child.value, label: child.label,
                disabled: Boolean(child.disabled),
                icon: child.icon || '', badge: child.badge || '',
                percent: child.percent ?? null, hint: child.hint || '',
              }
        ),
      ];
    }
    return typeof o === 'string'
      ? [{ value: o, label: o, disabled: false }]
      : [{
          value: o.value, label: o.label, disabled: Boolean(o.disabled),
          icon: o.icon || '', badge: o.badge || '', percent: o.percent ?? null,
          hint: o.hint || '',
        }];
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
    class="trigger focus-halo"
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
      {#if selected?.icon === 'download'}<span class="opt-icon"><Download size={13} /></span>{/if}
      {#if selected?.icon === 'spinner'}<span class="opt-icon spin"><Loader2 size={13} /></span>{/if}
      <span class="trigger-text">{selected ? selected.label : '—'}</span>
      {#if selected?.percent != null}<span class="opt-percent">{selected.percent}%</span>{/if}
    </span>
    <span class="trigger-tail">
      {#if selected?.badge}<span class="opt-badge">{selected.badge}</span>{/if}
      <span class="chevron" class:rotated={open}><ChevronDown size={15} /></span>
    </span>
  </button>

  {#if open}
    <ul class="list" role="listbox" aria-activedescendant={id ? `${id}-opt-${activeIndex}` : undefined}>
      {#each items as item, i}
        {#if item.header}
          <li class="eyebrow strong opt-group" role="presentation">{item.label}</li>
        {:else}
          <li
            id={id ? `${id}-opt-${i}` : undefined}
            role="option"
            aria-selected={item.value === value}
            aria-describedby={item.hint && id ? `${id}-hint-${i}` : undefined}
            class:active={i === activeIndex}
            class:chosen={item.value === value}
            class:option-disabled={item.disabled}
            aria-disabled={item.disabled ? 'true' : undefined}
            on:mouseenter={() => { if (!item.disabled) activeIndex = i; }}
            on:click={() => choose(item)}
          >
            <span class="opt-label">
              {#if item.icon === 'download'}<span class="opt-icon"><Download size={13} /></span>{/if}
              {#if item.icon === 'spinner'}<span class="opt-icon spin"><Loader2 size={13} /></span>{/if}
              {#if !item.icon}<span class="opt-icon-space" aria-hidden="true"></span>{/if}
              <span class="opt-text">{item.label}</span>
            </span>
            {#if item.hint}
              <span class="opt-hint-text" id={id ? `${id}-hint-${i}` : undefined}>{item.hint}</span>
            {/if}
            <span class="opt-tail">
              {#if item.badge}<span class="opt-badge">{item.badge}</span>{/if}
              {#if item.percent != null}<span class="opt-percent">{item.percent}%</span>{/if}
              {#if item.hint}
                <span class="opt-hint" title={item.hint} aria-hidden="true">!</span>
              {/if}
            </span>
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
    transition: border-color var(--dur-fast) ease, background var(--dur-fast) ease, box-shadow var(--dur-fast) ease;
  }
  .trigger:hover:not(:disabled) { border-color: var(--accent); }
  .open .trigger { border-color: var(--accent); }

  .trigger-label { display: flex; align-items: center; gap: 6px; min-width: 0; }
  .trigger-label.placeholder { color: var(--text-dim); }
  .trigger-text { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .trigger-tail { display: inline-flex; align-items: center; gap: 6px; flex: 0 0 auto; }

  .chevron { display: inline-flex; flex: 0 0 auto; color: var(--text-dim); transition: transform var(--dur-fast) ease; }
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
    transition: background var(--dur-fast) ease;
  }
  .list li.active { background: var(--surface-chip); }
  .list li.chosen { color: var(--accent); font-weight: var(--font-weight-semibold); }
  .list li.opt-group { padding: 7px 8px 3px; cursor: default; }
  .list li.option-disabled { color: var(--text-dim); opacity: 0.45; cursor: not-allowed; }
  .list li.option-disabled.active { background: transparent; }

  .opt-label { display: flex; align-items: center; gap: 6px; min-width: 0; }
  .opt-text { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .opt-tail { display: inline-flex; align-items: center; gap: 6px; flex: 0 0 auto; }
  .opt-icon { color: var(--text-dim); flex: 0 0 auto; }
  .opt-icon.spin { animation: opt-spin 1s linear infinite; }
  .opt-icon-space { width: 13px; flex: 0 0 auto; }
  .opt-badge { font-size: var(--font-size-micro); font-family: var(--font-mono); border: 1px solid var(--border); border-radius: var(--radius-sm); padding: 0 4px; color: var(--text-dim); }
  .opt-percent { font-family: var(--font-mono); font-size: var(--font-size-micro); color: var(--text-dim); }
  /* The «!» affordance: a hover tooltip plus a clipped text twin the option's
     aria-describedby points at, so keyboard and screen-reader users get the
     same explanation. */
  .opt-hint {
    flex: 0 0 auto; width: 14px; height: 14px; display: grid; place-items: center;
    border: 1px solid var(--border); border-radius: var(--radius-full);
    font-size: var(--font-size-micro); font-weight: var(--font-weight-semibold);
    line-height: 1; color: var(--text-dim); cursor: help;
  }
  .opt-hint-text {
    position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px;
    overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; border: 0;
  }

  @keyframes pop {
    from { opacity: 0; transform: translateY(-4px) scale(0.98); }
    to { opacity: 1; transform: translateY(0) scale(1); }
  }

  @keyframes opt-spin { to { transform: rotate(360deg); } }

  @media (prefers-reduced-motion: reduce) {
    .list { animation: none; }
    .chevron { transition: none; }
    .opt-icon.spin { animation: none; }
  }
</style>

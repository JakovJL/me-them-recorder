<script context="module">
  let sequence = 0;
</script>

<script>
  import { createEventDispatcher, tick } from 'svelte';
  import { ChevronDown, Download, Loader2 } from 'lucide-svelte';
  import { floatingPopup } from '../lib/popup.js';

  export let value = '';
  export let options = [];
  export let disabled = false;
  export let id = '';
  export let ariaLabel = '';

  const dispatch = createEventDispatcher();
  const generatedId = `dropdown-${++sequence}`;
  $: triggerId = id || generatedId;
  $: listId = `${triggerId}-list`;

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
  let triggerEl;
  let listEl;
  let activeIndex = -1;
  let typed = '';
  let typedAt = 0;
  $: if (open && disabled) close();
  $: if (open && (!items[activeIndex] || items[activeIndex].disabled)) activeIndex = firstEnabledIndex();
  $: if (open) revealActive(activeIndex);

  async function toggle() {
    if (disabled) return;
    if (open) { close(); return; }
    typed = '';
    activeIndex = items.findIndex((o) => o.value === value && !o.disabled);
    if (activeIndex < 0) activeIndex = firstEnabledIndex();
    open = true;
    await tick();
    if (open) listEl?.focus({ preventScroll: true });
  }

  async function revealActive(index) {
    await tick();
    const option = listEl?.querySelector(`[id="${triggerId}-opt-${index}"]`);
    if (!option) return;
    if (option.offsetTop < listEl.scrollTop) listEl.scrollTop = option.offsetTop;
    else if (option.offsetTop + option.offsetHeight > listEl.scrollTop + listEl.clientHeight) {
      listEl.scrollTop = option.offsetTop + option.offsetHeight - listEl.clientHeight;
    }
  }

  function close(restore = true) {
    open = false;
    if (restore) triggerEl?.focus({ preventScroll: true });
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
    // Restore before dispatch: a change can synchronously open a confirmation.
    close();
    if (item.value !== value) dispatch('change', item.value);
  }

  function onKeydown(e) {
    if (!open) {
      // Enter/Space are the button's native click, exactly once.
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        toggle();
      }
      return;
    }
    if (e.key === 'Escape') {
      e.preventDefault();
      e.stopPropagation();
      close();
      return;
    }
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      moveActive(1);
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      moveActive(-1);
    } else if (e.key === 'Home' || e.key === 'End') {
      e.preventDefault();
      activeIndex = e.key === 'Home' ? firstEnabledIndex() : items.findLastIndex((item) => !item.disabled);
    } else if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      if (activeIndex >= 0 && activeIndex < items.length) choose(items[activeIndex]);
    } else if (e.key === 'Tab') {
      // Restore the anchor synchronously; native Tab (or Dialog) then advances
      // from the trigger. Do not steal focus from the next control.
      close();
    } else if (e.key.length === 1 && !e.ctrlKey && !e.altKey && !e.metaKey && !e.isComposing) {
      e.preventDefault();
      const now = Date.now();
      typed = now - typedAt < 700 ? typed + e.key : e.key;
      typedAt = now;
      const query = [...typed].every((letter) => letter === typed[0]) ? typed[0] : typed;
      const language = document.documentElement.lang || 'en';
      for (let offset = query.length > 1 ? 0 : 1; offset <= items.length; offset++) {
        const index = (Math.max(activeIndex, 0) + offset) % items.length;
        if (!items[index]?.disabled && String(items[index]?.label).toLocaleLowerCase(language).startsWith(query.toLocaleLowerCase(language))) {
          activeIndex = index;
          break;
        }
      }
    }
  }

  function onWindowClick(e) {
    if (open && rootEl && !rootEl.contains(e.target) && !listEl?.contains(e.target)) close(e.type === 'mousedown');
  }
</script>

<svelte:window on:mousedown={onWindowClick} on:focusin={onWindowClick} />

<div class="dropdown" class:open class:disabled bind:this={rootEl}>
  <button
    type="button"
    id={triggerId}
    bind:this={triggerEl}
    class="trigger focus-halo"
    {disabled}
    aria-haspopup="listbox"
    aria-expanded={open}
    aria-controls={open ? listId : undefined}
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
    <ul class="list" id={listId} bind:this={listEl} use:floatingPopup={{ anchor: triggerEl, minWidth: 240 }}
      role="listbox" tabindex="-1" aria-labelledby={triggerId} on:keydown={onKeydown}
      aria-activedescendant={activeIndex >= 0 ? `${triggerId}-opt-${activeIndex}` : undefined}>
      {#each items as item, i}
        {#if item.header}
          <li class="eyebrow strong opt-group" role="presentation">{item.label}</li>
        {:else}
          <!-- Keyboard focus and all option keys belong to the listbox. -->
          <!-- svelte-ignore a11y_click_events_have_key_events -->
          <li
            id={`${triggerId}-opt-${i}`}
            role="option"
            aria-selected={item.value === value}
            aria-describedby={item.hint ? `${triggerId}-hint-${i}` : undefined}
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
              <span class="opt-hint-text" id={`${triggerId}-hint-${i}`}>{item.hint}</span>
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
    position: fixed;
    z-index: 30;
    inset: auto;
    margin: 0;
    padding: 4px;
    list-style: none;
    background: var(--bg-elev);
    border: 1px solid var(--border);
    border-radius: var(--radius-md);
    box-shadow: var(--shadow);
    max-height: 240px;
    overflow-y: auto;
    overscroll-behavior: contain;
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
  .list li.active { background: var(--surface-chip); outline: 2px solid var(--accent-ink); outline-offset: -2px; }
  .list li.chosen { color: var(--accent-ink); font-weight: var(--font-weight-semibold); }
  .list li.opt-group { padding: 7px 8px 3px; cursor: default; }
  .list li.option-disabled { color: var(--text-dim); opacity: 0.45; cursor: not-allowed; }
  .list li.option-disabled.active { background: transparent; }

  .opt-label { display: flex; align-items: center; gap: 6px; min-width: 0; }
  .opt-text { overflow-wrap: anywhere; }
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

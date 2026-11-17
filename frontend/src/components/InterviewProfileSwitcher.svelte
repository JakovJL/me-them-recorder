<script context="module">
  let sequence = 0;
</script>

<script>
  import { createEventDispatcher, tick } from 'svelte';
  import { Check, ChevronsUpDown, Copy, Pencil, Plus, Trash2 } from 'lucide-svelte';
  import { t } from '../lib/i18n.svelte.js';
  import { floatingPopup } from '../lib/popup.js';
  import { profileLabel } from '../lib/interview-profiles.js';

  // The preparation profile switcher at the top of the dialog's nav: one
  // button naming the profile on screen; its menu lists the profiles and,
  // below a rule, what can be done with the one on screen. The parent owns
  // every action (it asks about unsaved edits first).
  export let profiles = [];
  export let active = '';
  export let disabled = false;

  const dispatch = createEventDispatcher();
  const menuId = `profile-menu-${++sequence}`;
  let open = false;
  let triggerEl;
  let menuEl;
  let rootEl;

  $: activeEntry = profiles.find((entry) => entry.id === active) || profiles[0];
  $: activeName = profileLabel(activeEntry, $t);
  $: canDelete = profiles.length > 1;
  $: if (open && disabled) close(false);

  function items() {
    return [...(menuEl?.querySelectorAll('[role^="menuitem"]:not(:disabled)') || [])];
  }

  async function toggle() {
    if (disabled) return;
    if (open) { close(); return; }
    open = true;
    await tick();
    (menuEl?.querySelector('[aria-checked="true"]') || items()[0])?.focus({ preventScroll: true });
  }

  function close(restore = true) {
    open = false;
    if (restore) triggerEl?.focus({ preventScroll: true });
  }

  // Close first: the action may open a confirmation that takes focus.
  function run(event, detail) {
    close();
    dispatch(event, detail);
  }

  function onTriggerKeydown(e) {
    if (!open && (e.key === 'ArrowDown' || e.key === 'ArrowUp')) {
      e.preventDefault();
      toggle();
    }
  }

  function onMenuKeydown(e) {
    const list = items();
    const at = list.indexOf(document.activeElement);
    if (e.key === 'Escape') {
      e.preventDefault();
      e.stopPropagation();
      close();
    } else if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      const step = e.key === 'ArrowDown' ? 1 : -1;
      list[(at + step + list.length) % list.length]?.focus();
    } else if (e.key === 'Home' || e.key === 'End') {
      e.preventDefault();
      (e.key === 'Home' ? list[0] : list[list.length - 1])?.focus();
    } else if (e.key === 'Tab') {
      close();
    }
  }

  function onWindowPointer(e) {
    if (open && !rootEl?.contains(e.target) && !menuEl?.contains(e.target)) close(false);
  }
</script>

<svelte:window on:mousedown={onWindowPointer} />

<div class="switcher" bind:this={rootEl}>
  <button
    type="button"
    class="switch focus-halo"
    class:open
    bind:this={triggerEl}
    {disabled}
    aria-haspopup="menu"
    aria-expanded={open}
    aria-controls={open ? menuId : undefined}
    title={activeName}
    on:click={toggle}
    on:keydown={onTriggerKeydown}
  >
    <span class="copy">
      <span class="eyebrow caption">{$t('interview.profiles.label')}</span>
      <span class="name">{activeName}</span>
    </span>
    <span class="chevrons" aria-hidden="true"><ChevronsUpDown size={15} /></span>
  </button>

  {#if open}
    <div
      class="menu"
      id={menuId}
      role="menu"
      tabindex="-1"
      aria-label={$t('interview.profiles.label')}
      bind:this={menuEl}
      use:floatingPopup={{ anchor: triggerEl, minWidth: 248, maxHeight: 420 }}
      on:keydown={onMenuKeydown}
    >
      <div class="profiles" role="group">
        {#each profiles as entry (entry.id)}
          <button
            type="button"
            class="item profile"
            class:current={entry.id === active}
            role="menuitemradio"
            aria-checked={entry.id === active}
            data-profile-id={entry.id}
            title={profileLabel(entry, $t)}
            on:click={() => run('select', entry.id)}
          >
            <span class="mark" aria-hidden="true">{#if entry.id === active}<Check size={14} />{/if}</span>
            <span class="label">{profileLabel(entry, $t)}</span>
          </button>
        {/each}
      </div>
      <div class="rule" role="separator"></div>
      <button type="button" class="item" role="menuitem" data-profile-action="new" on:click={() => run('create', false)}>
        <span class="mark" aria-hidden="true"><Plus size={14} /></span>
        <span class="label">{$t('interview.profiles.new')}</span>
      </button>
      <button type="button" class="item" role="menuitem" data-profile-action="copy" on:click={() => run('create', true)}>
        <span class="mark" aria-hidden="true"><Copy size={14} /></span>
        <span class="label">{$t('interview.profiles.copy')}</span>
      </button>
      <button type="button" class="item" role="menuitem" data-profile-action="rename" on:click={() => run('rename')}>
        <span class="mark" aria-hidden="true"><Pencil size={14} /></span>
        <span class="label">{$t('interview.profiles.rename')}</span>
      </button>
      <button type="button" class="item danger" role="menuitem" data-profile-action="delete" disabled={!canDelete}
        title={canDelete ? undefined : $t('error.interviewProfileLast')} on:click={() => run('delete')}>
        <span class="mark" aria-hidden="true"><Trash2 size={14} /></span>
        <span class="label">{$t('interview.profiles.delete')}</span>
      </button>
    </div>
  {/if}
</div>

<style>
  .switcher { position: relative; flex: none; }
  .switch {
    display: flex; align-items: center; gap: 8px; width: 100%;
    padding: 7px 8px 7px 10px; box-sizing: border-box;
    border: 1px solid var(--border); border-radius: var(--radius-sm);
    background: var(--bg-elev); color: var(--text); text-align: left;
    transition: border-color var(--dur-fast) ease, background var(--dur-fast) ease;
  }
  .switch:hover:not(:disabled), .switch.open { border-color: var(--accent); }
  .switch:disabled { opacity: 0.6; }
  .copy { display: flex; flex-direction: column; gap: 2px; flex: 1; min-width: 0; }
  .caption { color: var(--text-dim); line-height: 1.2; }
  .name {
    overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
    font-size: var(--font-size-body); font-weight: var(--font-weight-semibold); line-height: var(--line-height-tight);
  }
  .chevrons { display: inline-flex; flex: none; color: var(--text-dim); }
  .switch:hover:not(:disabled) .chevrons, .switch.open .chevrons { color: var(--accent-ink); }

  .menu {
    position: fixed; z-index: 30; inset: auto; margin: 0; padding: 4px;
    display: flex; flex-direction: column; gap: 1px;
    background: var(--bg-elev); color: var(--text);
    border: 1px solid var(--border); border-radius: var(--radius-md);
    box-shadow: var(--shadow); overflow-y: auto; overscroll-behavior: contain;
    transform-origin: top center; animation: pop 0.14s ease-out;
  }
  .profiles { display: flex; flex-direction: column; gap: 1px; }
  .item {
    display: flex; align-items: center; gap: 8px; width: 100%; min-height: 32px;
    padding: 6px 8px; box-sizing: border-box; border: 0; border-radius: var(--radius-sm);
    background: transparent; color: var(--text); font: inherit; font-size: var(--font-size-control); text-align: left;
    cursor: pointer; transition: background var(--dur-fast) ease;
  }
  .item:hover:not(:disabled), .item:focus-visible { background: var(--surface-chip); outline: none; }
  .item:focus-visible { box-shadow: inset 0 0 0 2px var(--accent-ink); }
  .item:disabled { opacity: 0.45; cursor: not-allowed; }
  .mark { display: inline-grid; place-items: center; width: 16px; flex: none; color: var(--text-dim); }
  .label { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .profile.current { color: var(--accent-ink); font-weight: var(--font-weight-semibold); }
  .profile.current .mark { color: var(--accent-ink); }
  .item.danger:not(:disabled):hover, .item.danger:focus-visible { color: var(--danger-text); }
  .item.danger:not(:disabled):hover .mark, .item.danger:focus-visible .mark { color: var(--danger-text); }
  .rule { height: 1px; margin: 4px 6px; background: var(--border); }

  @keyframes pop {
    from { opacity: 0; transform: translateY(-3px) scale(0.98); }
    to { opacity: 1; transform: none; }
  }
  @media (prefers-reduced-motion: reduce) {
    .menu { animation: none; }
  }
</style>

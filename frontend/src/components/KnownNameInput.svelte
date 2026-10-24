<script>
  import { createEventDispatcher, tick } from 'svelte';
  import { meetings } from '../lib/store.js';
  import { historyPeople, personKey } from '../lib/history-filters.js';

  // A name field that offers the people the user already talked to: focus
  // or a click opens the list (most frequent first, filtered by what is
  // typed), and one click on a name fills it. Typing a new name still works
  // as before; the list is a shortcut, never a restriction.
  export let value = '';
  export let placeholder = '';
  export let ariaLabel = '';
  export let maxlength = 60;
  export let disabled = false;
  export let inputClass = '';
  export let id = 'known-name';
  export let input = null;

  const dispatch = createEventDispatcher();
  const MAX_SHOWN = 8;
  let open = false;
  let active = -1;

  $: people = historyPeople($meetings);
  $: typed = personKey(value);
  // An exact match still lists everyone else, so a filled field can switch
  // to another known name with two clicks.
  $: matches = people
    .filter((person) => !typed || person.key === typed || person.key.includes(typed))
    .slice(0, MAX_SHOWN);
  $: options = matches.length === 1 && matches[0].key === typed
    ? people.filter((person) => person.key !== typed).slice(0, MAX_SHOWN)
    : matches;
  $: expanded = open && !disabled && options.length > 0;
  $: if (active >= options.length) active = options.length - 1;

  function show() {
    if (disabled) return;
    open = true;
    active = -1;
  }

  async function pick(person) {
    value = person.name;
    open = false;
    active = -1;
    await tick();
    dispatch('pick', person.name);
  }

  function onKeydown(event) {
    if (!expanded) {
      if (event.key === 'ArrowDown' && !disabled && options.length) {
        event.preventDefault();
        open = true;
        active = 0;
      }
      return;
    }
    if (event.key === 'ArrowDown') {
      event.preventDefault();
      active = (active + 1) % options.length;
    } else if (event.key === 'ArrowUp') {
      event.preventDefault();
      active = active <= 0 ? options.length - 1 : active - 1;
    } else if (event.key === 'Enter' && active >= 0) {
      event.preventDefault();
      pick(options[active]);
    } else if (event.key === 'Escape') {
      // Marked handled so a parent editor does not also cancel the edit.
      event.preventDefault();
      open = false;
      active = -1;
    }
  }
</script>

<div class="known-name">
  <input
    {id}
    class={inputClass}
    bind:this={input}
    bind:value
    {placeholder}
    aria-label={ariaLabel}
    {maxlength}
    {disabled}
    autocomplete="off"
    role="combobox"
    aria-autocomplete="list"
    aria-expanded={expanded}
    aria-controls={`${id}-list`}
    aria-activedescendant={expanded && active >= 0 ? `${id}-opt-${active}` : undefined}
    on:focus={show}
    on:click={show}
    on:input={() => { open = true; active = -1; }}
    on:keydown={onKeydown}
    on:keydown
    on:blur={() => { open = false; }}
    on:blur
  />
  {#if expanded}
    <ul class="known-list mount-fade" id={`${id}-list`} role="listbox" aria-label={ariaLabel}>
      {#each options as person, index (person.key)}
        <!-- mousedown, not click: the input keeps focus, so its blur never
             closes the list before the pick lands. -->
        <li
          id={`${id}-opt-${index}`}
          role="option"
          aria-selected={index === active}
          class:active={index === active}
          on:mousedown|preventDefault={() => pick(person)}
        >
          <span class="known-name-text">{person.name}</span>
          <span class="known-count">{person.count}</span>
        </li>
      {/each}
    </ul>
  {/if}
</div>

<style>
  .known-name { position: relative; min-width: 0; display: flex; }
  .known-name input { flex: 1; min-width: 0; }
  .known-list {
    position: absolute; top: calc(100% + 4px); left: 0; z-index: 30;
    min-width: 100%; max-width: 280px; max-height: 260px; overflow-y: auto;
    margin: 0; padding: 4px; list-style: none; box-sizing: border-box;
    border: 1px solid var(--border); border-radius: var(--radius-md);
    background: var(--bg-elev); box-shadow: 0 12px 30px rgba(0, 0, 0, 0.45);
  }
  .known-list li {
    display: flex; align-items: center; gap: 10px; padding: 7px 9px;
    border-radius: var(--radius-sm); color: var(--text); font-size: var(--font-size-control);
    cursor: pointer;
  }
  .known-list li:hover, .known-list li.active { background: var(--hover-quiet); }
  .known-list li.active { color: var(--accent-ink); }
  .known-name-text { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .known-count { flex: 0 0 auto; color: var(--text-dim); font-family: var(--font-mono); font-size: var(--font-size-micro); }
</style>

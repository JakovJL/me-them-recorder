<script>
  import { createEventDispatcher } from 'svelte';
  import { X } from 'lucide-svelte';
  import { t } from '../lib/i18n.svelte.js';
  import { normalizeGlossary } from '../lib/glossary.js';

  export let values = [];
  export let placeholder = '';
  export let ariaLabel = '';
  export let disabled = false;

  const dispatch = createEventDispatcher();
  let input = '';

  function emit(next) {
    dispatch('change', next);
  }

  function add(raw) {
    const term = (raw || '').trim();
    input = '';
    if (!term) return;
    emit(normalizeGlossary([...values, term]));
  }

  function remove(index) {
    const next = values.slice();
    next.splice(index, 1);
    emit(next);
  }

  function onKeydown(event) {
    if (event.key === 'Enter' || event.key === ',') {
      event.preventDefault();
      add(input);
    } else if (event.key === 'Backspace' && !input && values.length) {
      remove(values.length - 1);
    }
  }
</script>

<div class="chip-input" class:disabled>
  {#each values as term, index (term)}
    <span class="chip">
      <span class="chip-text">{term}</span>
      <button
        type="button"
        class="chip-remove"
        on:click={() => remove(index)}
        disabled={disabled}
        aria-label={$t('glossary.remove', { value: term })}
      ><X size={12} /></button>
    </span>
  {/each}
  <input
    class="chip-field"
    type="text"
    bind:value={input}
    on:keydown={onKeydown}
    on:blur={() => add(input)}
    placeholder={values.length ? '' : placeholder}
    aria-label={ariaLabel}
    disabled={disabled}
  />
</div>

<style>
  .chip-input {
    display: flex; flex-wrap: wrap; align-items: center; gap: 6px;
    padding: 7px 9px; min-height: 38px;
    background: var(--bg-elev-2); border: 1px solid var(--border); border-radius: var(--radius-sm);
  }
  .chip-input:focus-within { border-color: var(--accent); }
  .chip-input.disabled { opacity: 0.6; }
  .chip {
    display: inline-flex; align-items: center; gap: 4px;
    padding: 3px 4px 3px 9px; border-radius: var(--radius-full);
    background: var(--surface-chip); color: var(--text);
    font-size: var(--font-size-control);
  }
  .chip-text { max-width: 22ch; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .chip-remove {
    display: inline-flex; align-items: center; justify-content: center;
    width: 16px; height: 16px; border-radius: 50%;
    color: var(--text-dim); background: transparent;
  }
  .chip-remove:hover:not(:disabled) { color: var(--text); background: rgba(var(--track-rgb), 0.18); }
  .chip-field {
    flex: 1; min-width: 8ch; height: 24px; padding: 0;
    color: var(--text); background: transparent; border: 0; outline: none;
    font-size: var(--font-size-control);
  }
  .chip-field::placeholder { color: var(--text-dim); }
</style>

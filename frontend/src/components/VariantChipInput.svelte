<script>
  import { createEventDispatcher } from 'svelte';
  import { Check, Pencil, X } from 'lucide-svelte';
  import { t } from '../lib/i18n.svelte.js';
  import {
    entryTerm,
    entryVariants,
    normalizeTemplateEntries,
  } from '../lib/glossary.js';

  // ``values`` is a mixed list of plain strings (no variants) and
  // { term, variants } objects — the same shape templates and glossaries use
  // on disk. The chip shows the canonical term; clicking the pencil expands
  // an inline editor for the canonical and the comma-separated alternatives.
  export let values = [];
  export let placeholder = '';
  export let ariaLabel = '';
  export let disabled = false;

  const dispatch = createEventDispatcher();
  let input = '';
  let editing = -1;
  let draftTerm = '';
  let draftVariants = '';

  function emit(next) {
    dispatch('change', normalizeTemplateEntries(next));
  }

  function add(raw) {
    const term = (raw || '').trim();
    input = '';
    if (!term) return;
    emit([...values, term]);
  }

  function remove(index) {
    const next = values.slice();
    next.splice(index, 1);
    if (editing === index) editing = -1;
    emit(next);
  }

  function startEdit(index) {
    if (disabled) return;
    editing = index;
    draftTerm = entryTerm(values[index]);
    draftVariants = entryVariants(values[index]).join(', ');
  }

  function cancelEdit() {
    editing = -1;
  }

  function commitEdit() {
    const term = draftTerm.replace(/\s+/g, ' ').trim();
    const variants = draftVariants
      .split(',')
      .map((v) => v.replace(/\s+/g, ' ').trim())
      .filter(Boolean);
    if (!term) {
      cancelEdit();
      return;
    }
    const next = values.slice();
    next[editing] = variants.length ? { term, variants } : term;
    editing = -1;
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

<div class="variant-chip-input" class:disabled>
  {#each values as entry, index (entryTerm(entry).toLowerCase())}
    {#if editing === index}
      <div class="entry-editor">
        <div class="editor-field">
          <span class="editor-label">{$t('glossary.term')}</span>
          <input
            class="chip-field"
            type="text"
            bind:value={draftTerm}
            aria-label={$t('glossary.term')}
            disabled={disabled}
          />
        </div>
        <div class="editor-field">
          <span class="editor-label">{$t('glossary.alternativesLabel')}</span>
          <input
            class="chip-field"
            type="text"
            bind:value={draftVariants}
            placeholder={$t('glossary.alternativesPlaceholder')}
            aria-label={$t('glossary.alternativesLabel')}
            disabled={disabled}
          />
        </div>
        <div class="editor-actions">
          <button
            type="button"
            class="icon"
            on:click={commitEdit}
            disabled={disabled}
            aria-label={$t('glossary.save')}
            title={$t('glossary.save')}
          ><Check size={14} /></button>
          <button
            type="button"
            class="icon"
            on:click={cancelEdit}
            disabled={disabled}
            aria-label={$t('dialog.cancel')}
            title={$t('dialog.cancel')}
          ><X size={14} /></button>
        </div>
      </div>
    {:else}
      <span class="chip">
        <span class="chip-text" title={entryTerm(entry)}>{entryTerm(entry)}</span>
        {#if entryVariants(entry).length}
          <span
            class="chip-variants"
            title={$t('templates.variantsCount', { count: entryVariants(entry).length })}
          >{entryVariants(entry).length}</span>
        {/if}
        <button
          type="button"
          class="chip-action"
          on:click={() => startEdit(index)}
          disabled={disabled}
          aria-label={$t('glossary.editSpellings', { value: entryTerm(entry) })}
          title={$t('glossary.editSpellings', { value: entryTerm(entry) })}
        ><Pencil size={11} /></button>
        <button
          type="button"
          class="chip-remove"
          on:click={() => remove(index)}
          disabled={disabled}
          aria-label={$t('glossary.remove', { value: entryTerm(entry) })}
        ><X size={12} /></button>
      </span>
    {/if}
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
  .variant-chip-input {
    display: flex; flex-wrap: wrap; align-items: center; gap: 6px;
    padding: 7px 9px; min-height: 38px;
    background: var(--bg-elev-2); border: 1px solid var(--border); border-radius: var(--radius-sm);
  }
  .variant-chip-input:focus-within { border-color: var(--accent); }
  .variant-chip-input.disabled { opacity: 0.6; }
  .chip {
    display: inline-flex; align-items: center; gap: 4px;
    padding: 3px 4px 3px 9px; border-radius: var(--radius-full);
    background: var(--surface-chip); color: var(--text);
    font-size: var(--font-size-control);
  }
  .chip-text { max-width: 22ch; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .chip-variants {
    display: inline-flex; align-items: center; justify-content: center;
    min-width: 16px; height: 16px; padding: 0 4px;
    border-radius: var(--radius-full); font-size: 10px;
    background: rgba(var(--track-rgb), 0.22); color: var(--text-dim);
  }
  .chip-action, .chip-remove {
    display: inline-flex; align-items: center; justify-content: center;
    width: 16px; height: 16px; border-radius: 50%;
    color: var(--text-dim); background: transparent;
  }
  .chip-action:hover:not(:disabled), .chip-remove:hover:not(:disabled) {
    color: var(--text); background: rgba(var(--track-rgb), 0.18);
  }
  .chip-field {
    flex: 1; min-width: 8ch; height: 24px; padding: 0;
    color: var(--text); background: transparent; border: 0; outline: none;
    font-size: var(--font-size-control);
  }
  .chip-field::placeholder { color: var(--text-dim); }
  .entry-editor {
    display: flex; flex-wrap: wrap; align-items: flex-end; gap: 8px;
    flex-basis: 100%; padding: 6px 8px;
    background: var(--bg-elev-1); border: 1px solid var(--border); border-radius: var(--radius-sm);
  }
  .editor-field { display: flex; flex-direction: column; gap: 2px; flex: 1; min-width: 12ch; }
  .editor-field .chip-field { height: 22px; }
  .editor-label { font-size: 10px; color: var(--text-dim); text-transform: uppercase; letter-spacing: 0.04em; }
  .editor-actions { display: inline-flex; gap: 4px; }
  .editor-actions .icon {
    display: inline-flex; align-items: center; justify-content: center;
    width: 22px; height: 22px; border-radius: var(--radius-sm);
    color: var(--text-dim);
  }
  .editor-actions .icon:hover:not(:disabled) { color: var(--accent); background: rgba(var(--track-rgb), 0.18); }
</style>

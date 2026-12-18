<script>
  import Dialog from './Dialog.svelte';
  import { Layers3 } from 'lucide-svelte';
  import { t } from '../lib/i18n.svelte.js';
  import { openSettingsAt } from '../lib/store.js';

  // Modal listing the stored glossary templates; clicking one selects it and
  // the caller decides what happens next (fill the meeting chips, preview the
  // post-apply, or re-transcribe). Reused by the Recorder idle screen and the
  // transcript view instead of a dropdown, so the choice is always visible.
  export let open = false;
  export let title = '';
  export let subtitle = '';
  export let templates = [];
  export let onSelect = null;
  export let onClose = null;

  // Up to five terms/variants as an inline preview of what the template holds.
  function preview(template) {
    const terms = Array.isArray(template?.terms) ? template.terms : [];
    const flat = [];
    for (const entry of terms) {
      if (typeof entry === 'string') {
        flat.push(entry);
      } else if (entry && typeof entry === 'object' && typeof entry.term === 'string') {
        flat.push(entry.term);
        if (Array.isArray(entry.variants)) flat.push(...entry.variants);
      }
      if (flat.length >= 5) break;
    }
    return flat.join(', ');
  }

  // Empty list: the way out is a button, not a menu path to read and follow.
  // Templates are created in the glossary hub inside Settings → Speech
  // recognition; close this picker first so Settings is the only modal.
  function openGlossarySettings() {
    onClose?.();
    openSettingsAt('glossary');
  }
</script>

{#if open}
  <Dialog
    {title}
    {subtitle}
    onClose={onClose}
    closeAriaLabel={$t('dialog.cancel')}
  >
    {#if templates.length === 0}
      <p class="empty">{$t('templates.pickEmpty')}</p>
      <div class="empty-actions">
        <button type="button" class="btn btn-ghost" on:click={openGlossarySettings}>
          <Layers3 size={15} />{$t('glossary.manage')}
        </button>
      </div>
    {:else}
      <ul class="template-list">
        {#each templates as template (template.name)}
          <li>
            <button
              type="button"
              class="template-option"
              on:click={() => onSelect?.(template)}
            >
              <strong>{template.name}</strong>
              <span class="term-preview">{preview(template) || $t('templates.termsCount', { count: 0 })}</span>
            </button>
          </li>
        {/each}
      </ul>
    {/if}
  </Dialog>
{/if}

<style>
  .empty-actions { display: flex; margin-top: 12px; }
  .template-list {
    margin: 14px 0 0; padding: 0; list-style: none;
    display: flex; flex-direction: column; gap: 8px;
    max-height: 46vh; overflow-y: auto; overscroll-behavior: contain;
  }
  .template-option {
    width: 100%; display: flex; flex-direction: column; gap: 4px;
    text-align: left; padding: 11px 12px;
    border: 1px solid var(--border); border-radius: var(--radius-md);
    background: var(--surface-subtle); color: var(--text);
    cursor: pointer; transition: border-color var(--dur-fast) ease;
  }
  .template-option:hover { border-color: var(--accent); }
  .template-option:active { background: var(--hover-quiet); }
  .template-option strong { font-size: var(--font-size-body); }
  .term-preview {
    color: var(--text-dim); font-size: var(--font-size-caption);
    overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  }
  .empty { margin: 14px 0 0; color: var(--text-dim); font-size: var(--font-size-control); }
</style>

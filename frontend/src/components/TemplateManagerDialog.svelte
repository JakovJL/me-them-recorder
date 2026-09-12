<script>
  import Dialog from './Dialog.svelte';
  import VariantChipInput from './VariantChipInput.svelte';
  import GlossaryCounter from './GlossaryCounter.svelte';
  import { Plus, Trash2 } from 'lucide-svelte';
  import { t, msg } from '../lib/i18n.svelte.js';
  import { call, showToast } from '../lib/bridge.js';
  import { confirmDialog } from '../lib/confirm.js';
  import {
    glossaryTemplates, recState, transcriptionState, analysisState, questionState,
  } from '../lib/store.js';

  // Modal hosting the whole template manager: list, create, rename, delete,
  // and edit terms (canonical + variants). Kept out of the Transcription
  // panel so the settings screen stays compact — the panel only shows a
  // "Manage templates…" button that opens this dialog.
  export let open = false;
  export let onClose = null;

  // Mirrors SettingsDialog: configuration is locked while a recording or a
  // transcription is running, so edits would be rejected by the API anyway.
  $: modelsLocked = $recState !== 'idle'
    || $transcriptionState === 'running'
    || $analysisState === 'running'
    || $questionState === 'running';

  function templateTermsHint(template) {
    const terms = Array.isArray(template?.terms) ? template.terms : [];
    let variantCount = 0;
    for (const entry of terms) {
      if (entry && typeof entry === 'object' && Array.isArray(entry.variants)) {
        variantCount += entry.variants.length;
      }
    }
    const parts = [$t('templates.termsCount', { count: terms.length })];
    if (variantCount) parts.push($t('templates.variantsCount', { count: variantCount }));
    return parts.join(' · ');
  }

  async function createTemplate() {
    const name = await confirmDialog({
      title: $t('templates.createTitle'),
      message: $t('templates.createMessage'),
      confirmLabel: $t('templates.create'),
      cancelLabel: $t('dialog.cancel'),
      prompt: true,
      placeholder: $t('templates.namePlaceholder'),
      maxlength: 64,
    });
    if (!name) return;
    const result = await call('save_glossary_template', name, []);
    if (!result?.ok) {
      showToast($msg(result.error), 'error');
      return;
    }
    showToast($t('templates.created'), 'ok');
  }

  async function renameTemplate(template, event) {
    const newName = (event.currentTarget.value || '').trim();
    if (!newName || newName === template.name) {
      event.currentTarget.value = template.name;
      return;
    }
    const result = await call('rename_glossary_template', template.name, newName);
    if (!result?.ok) {
      event.currentTarget.value = template.name;
      showToast($msg(result.error), 'error');
    }
  }

  async function updateTemplateTerms(template, values) {
    // The variant chip input emits the full structured list (canonical +
    // variants per entry); the backend normalizes and serializes it.
    const result = await call('save_glossary_template', template.name, values);
    if (!result?.ok) showToast($msg(result.error), 'error');
  }

  async function deleteTemplate(template) {
    const confirmed = await confirmDialog({
      title: $t('templates.deleteTitle'),
      message: $t('templates.deleteMessage', { name: template.name }),
      confirmLabel: $t('dialog.delete'),
      cancelLabel: $t('dialog.cancel'),
      danger: true,
    });
    if (!confirmed) return;
    const result = await call('delete_glossary_template', template.name);
    if (!result?.ok) {
      showToast($msg(result.error), 'error');
      return;
    }
    showToast($t('templates.deleted'), 'info');
  }
</script>

{#if open}
  <Dialog
    title={$t('templates.title')}
    subtitle={$t('templates.desc')}
    size="wide"
    onClose={onClose}
    closeAriaLabel={$t('dialog.cancel')}
  >
    <div class="template-actions">
      <button class="btn btn-ghost" on:click={createTemplate} disabled={modelsLocked}>
        <Plus size={15} />{$t('templates.create')}
      </button>
    </div>
    {#if $glossaryTemplates.length === 0}
      <p class="hint templates-empty">{$t('templates.empty')}</p>
    {:else}
      <div class="template-list">
        {#each $glossaryTemplates as template (template.name)}
          <div class="template-card panel">
            <div class="template-row">
              <input
                class="input text-input template-name"
                value={template.name}
                on:change={(e) => renameTemplate(template, e)}
                aria-label={$t('templates.nameLabel')}
                maxlength="64"
                disabled={modelsLocked}
              />
              <button
                class="icon danger"
                on:click={() => deleteTemplate(template)}
                aria-label={$t('templates.delete')}
                title={$t('templates.delete')}
                disabled={modelsLocked}
              ><Trash2 size={15} /></button>
            </div>
            <VariantChipInput
              values={template.terms}
              placeholder={$t('glossary.placeholder')}
              ariaLabel={$t('templates.termsLabel', { name: template.name })}
              disabled={modelsLocked}
              on:change={(e) => updateTemplateTerms(template, e.detail)}
            />
            <GlossaryCounter entries={template.terms} />
            <span class="hint">{templateTermsHint(template)}</span>
          </div>
        {/each}
      </div>
    {/if}
  </Dialog>
{/if}

<style>
  .template-actions { margin-top: 4px; }
  .template-list {
    margin-top: 10px;
    display: flex; flex-direction: column; gap: 10px;
    max-height: 50vh; overflow-y: auto; padding-right: 2px;
  }
  .template-card {
    display: flex; flex-direction: column; gap: 8px;
    padding: 10px 12px;
  }
  .template-row { display: flex; align-items: center; gap: 8px; }
  .template-name { flex: 1; }
  .templates-empty { margin: 10px 0 0; }
</style>

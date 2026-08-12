<script>
  import { Sparkles } from 'lucide-svelte';
  import Dialog from './Dialog.svelte';
  import { t } from '../lib/i18n.svelte.js';

  export let open = false;
  export let engine = 'local';
  export let model = '';
  export let language = 'auto';
  export let mode = 'call';
  export let templates = [];
  export let diarizationAvailable = false;
  export let onImprove = null;
  export let onClose = null;

  let glossaryMode = 'meeting';
  let templateName = '';
  let withDiarization = true;
  let wasOpen = false;

  $: if (open && !wasOpen) {
    glossaryMode = 'meeting';
    templateName = templates[0]?.name || '';
    withDiarization = mode !== 'call' && diarizationAvailable;
  }
  $: wasOpen = open;
  $: canSubmit = glossaryMode !== 'template' || Boolean(templateName);

  function submit() {
    if (!canSubmit) return;
    onImprove?.({ glossaryMode, templateName, withDiarization });
  }
</script>

{#if open}
  <Dialog
    title={$t('improve.title')}
    subtitle={$t('improve.subtitle')}
    onClose={onClose}
    closeAriaLabel={$t('dialog.cancel')}
  >
    <div class="improve-body">
      <div class="engine-card">
        <strong>{$t('improve.finalEngine')}</strong>
        <span>{engine === 'groq' ? $t('engine.groq') : $t('engine.local')} · {model || '—'} · {language}</span>
      </div>

      {#if engine === 'groq'}
        <div class="cloud-note" role="note">
          <strong>{$t('improve.cloudTitle')}</strong>
          <span>{$t('improve.cloudDesc')}</span>
        </div>
      {/if}

      <fieldset>
        <legend>{$t('improve.glossary')}</legend>
        <label><input type="radio" bind:group={glossaryMode} value="none" /> {$t('improve.glossaryNone')}</label>
        <label><input type="radio" bind:group={glossaryMode} value="meeting" /> {$t('improve.glossaryMeeting')}</label>
        <label><input type="radio" bind:group={glossaryMode} value="template" /> {$t('improve.glossaryTemplate')}</label>
        {#if glossaryMode === 'template'}
          <select class="input" bind:value={templateName} aria-label={$t('improve.glossaryTemplate')}>
            {#if templates.length === 0}<option value="">{$t('templates.empty')}</option>{/if}
            {#each templates as template (template.name)}
              <option value={template.name}>{template.name}</option>
            {/each}
          </select>
        {/if}
      </fieldset>

      {#if mode !== 'call'}
        <label class="diarization-option" class:disabled={!diarizationAvailable}>
          <input type="checkbox" bind:checked={withDiarization} disabled={!diarizationAvailable} />
          <span>
            <strong>{$t('improve.diarization')}</strong>
            <small>{$t(diarizationAvailable ? 'improve.diarizationDesc' : 'improve.diarizationUnavailable')}</small>
          </span>
        </label>
      {/if}
    </div>

    <svelte:fragment slot="footer">
      <button class="btn btn-ghost" on:click={onClose}>{$t('dialog.cancel')}</button>
      <button class="btn btn-primary" on:click={submit} disabled={!canSubmit}>
        <Sparkles size={15} />{$t('improve.start')}
      </button>
    </svelte:fragment>
  </Dialog>
{/if}

<style>
  .improve-body { margin-top: 16px; display: flex; flex-direction: column; gap: 13px; }
  .engine-card, .cloud-note { padding: 11px 12px; display: flex; flex-direction: column; gap: 3px; border: 1px solid var(--border); border-radius: var(--radius-md); background: var(--surface-subtle); }
  .engine-card span, .cloud-note span, .diarization-option small { color: var(--text-dim); font-size: var(--font-size-caption); }
  .cloud-note { border-color: color-mix(in srgb, var(--warning-text) 45%, var(--border)); background: color-mix(in srgb, var(--warning-text) 9%, transparent); }
  fieldset { margin: 0; padding: 11px 12px; display: flex; flex-direction: column; gap: 9px; border: 1px solid var(--border); border-radius: var(--radius-md); }
  legend { padding: 0 5px; font-weight: 650; }
  fieldset label { display: flex; align-items: center; gap: 8px; }
  fieldset .input { margin-top: 2px; }
  .diarization-option { padding: 10px 12px; display: flex; align-items: flex-start; gap: 9px; border: 1px solid var(--border); border-radius: var(--radius-md); }
  .diarization-option span { display: flex; flex-direction: column; gap: 2px; }
  .diarization-option.disabled { opacity: 0.66; }
</style>

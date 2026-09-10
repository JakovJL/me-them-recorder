<script>
  import { Sparkles } from 'lucide-svelte';
  import Dialog from './Dialog.svelte';
  import Dropdown from './Dropdown.svelte';
  import { t } from '../lib/i18n.svelte.js';
  import { defaultImproveChoice } from '../lib/local-models.js';

  export let open = false;
  export let engine = 'local';
  export let model = '';
  export let language = 'auto';
  export let mode = 'call';
  export let templates = [];
  export let diarizationAvailable = false;
  // One-off improve engines (downloaded Whisper sizes + Groq with a key) from
  // improveOptions(); empty means nothing usable is installed, the picker is
  // hidden, and the pass falls back to the backend's configured engine.
  export let improveChoices = [];
  // The models snapshot's whisper_model. A nemotron settings engine improves
  // through local Whisper, and its settings ``model`` then holds the live GGUF
  // id — defaultImproveChoice resolves the local default through this instead.
  export let activeWhisper = '';
  export let onImprove = null;
  export let onClose = null;

  let glossaryMode = 'meeting';
  let templateName = '';
  let withDiarization = true;
  // The picker's one-off engine/model. Null means "no explicit choice": the
  // bridge call omits the override and the backend uses its configured engine
  // (a nemotron settings engine improves through local Whisper there).
  let selectedEngine = null;
  let selectedModel = null;
  let wasOpen = false;

  $: if (open && !wasOpen) {
    glossaryMode = 'meeting';
    templateName = templates[0]?.name || '';
    withDiarization = mode !== 'call' && diarizationAvailable;
    // Default to the choice matching the current effective engine/model (a
    // nemotron settings engine resolves through activeWhisper), else the
    // first offered choice; null only when nothing is offered at all.
    const fallback = defaultImproveChoice(improveChoices, engine, model, activeWhisper);
    selectedEngine = fallback?.engine ?? null;
    selectedModel = fallback?.model ?? null;
  }
  $: wasOpen = open;
  $: canSubmit = glossaryMode !== 'template' || Boolean(templateName);
  // The engine-card reflects the engine this pass will actually use: the
  // picked choice when the picker is offered, otherwise the settings-derived
  // effective engine (never "Nemotron", which the backend refuses for improve).
  $: cardEngine = selectedEngine ?? (engine === 'nemotron' ? 'local' : engine);
  $: cardModel = selectedEngine === 'groq'
    ? (engine === 'groq' ? model : null)
    : (selectedEngine === 'local'
      ? selectedModel
      : (engine === 'nemotron' ? activeWhisper : model));

  function submit() {
    if (!canSubmit) return;
    onImprove?.({ glossaryMode, templateName, withDiarization, engine: selectedEngine, model: selectedModel });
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
        <span>{cardEngine === 'groq' ? $t('engine.groq') : $t('engine.local')} · {cardModel || '—'} · {language}</span>
      </div>

      {#if improveChoices.length > 0}
        <fieldset>
          <legend>{$t('improve.engine')}</legend>
          {#each improveChoices as choice (`${choice.engine}:${choice.model ?? ''}`)}
            <label>
              <input
                type="radio"
                name="improve-engine"
                checked={selectedEngine === choice.engine && (selectedModel ?? null) === (choice.model ?? null)}
                on:change={() => { selectedEngine = choice.engine; selectedModel = choice.model; }}
              />
              {choice.label}
            </label>
          {/each}
        </fieldset>
      {/if}

      {#if cardEngine === 'groq'}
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
          <Dropdown
            value={templateName}
            options={templates.length
              ? templates.map((template) => ({ value: template.name, label: template.name }))
              : [{ value: '', label: $t('templates.empty') }]}
            ariaLabel={$t('improve.glossaryTemplate')}
            on:change={(e) => (templateName = e.detail)}
          />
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

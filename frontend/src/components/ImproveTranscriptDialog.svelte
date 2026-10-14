<script>
  import { Wand2 } from 'lucide-svelte';
  import Dialog from './Dialog.svelte';
  import Dropdown from './Dropdown.svelte';
  import { t } from '../lib/i18n.svelte.js';
  import { defaultImproveChoice, improveChoiceCapabilities } from '../lib/local-models.js';

  export let open = false;
  export let engine = 'local';
  export let model = '';
  export let language = 'auto';
  export let mode = 'call';
  export let templates = [];
  export let diarizationAvailable = false;
  // One-off improve engines (downloaded Whisper sizes, downloaded Nemotron
  // quants, and Groq with a key) from improveOptions(); empty means nothing
  // usable is installed, the picker is hidden, and the pass falls back to the
  // backend's configured engine.
  export let improveChoices = [];
  export let onImprove = null;
  export let onClose = null;
  // The workspace transcript is an offline decode (quality "final"): the
  // dialog carries the one-line provenance hint the removed persistent card
  // used to show, so the explanation lives at the moment of decision.
  export let finalQuality = false;

  let glossaryMode = 'meeting';
  let templateName = '';
  let withDiarization = true;
  // The picker's one-off engine/model. Null means "no explicit choice": the
  // bridge call omits the override and the backend uses its configured engine
  // (a nemotron settings engine replays its current quant there).
  let selectedEngine = null;
  let selectedModel = null;
  let wasOpen = false;

  $: if (open && !wasOpen) {
    glossaryMode = 'meeting';
    templateName = templates[0]?.name || '';
    withDiarization = mode !== 'call' && diarizationAvailable;
    // Default to the choice matching the current effective engine/model, else
    // the first offered choice; null only when nothing is offered at all.
    const fallback = defaultImproveChoice(improveChoices, engine, model);
    selectedEngine = fallback?.engine ?? null;
    selectedModel = fallback?.model ?? null;
    if ((fallback?.engine ?? engine) === 'nemotron') {
      glossaryMode = 'none';
      withDiarization = false;
    }
  }
  $: wasOpen = open;
  $: canSubmit = glossaryMode !== 'template' || Boolean(templateName);
  // The engine-card reflects the engine this pass will actually use: the
  // picked choice when the picker is offered, otherwise the settings engine.
  $: cardEngine = selectedEngine ?? engine;
  $: cardModel = selectedEngine === 'groq'
    ? (engine === 'groq' ? model : null)
    : (selectedEngine ? selectedModel : model);
  // A native choice's own label already names the Parakeet/GigaAM family and
  // model, so the engine card shows that label instead of a generic engine
  // name and without repeating the raw model id.
  $: nativeChoice = cardEngine === 'native'
    ? improveChoices.find(
        (choice) => choice.engine === 'native' && choice.model === selectedModel,
      ) || null
    : null;
  $: cardEngineLabel = cardEngine === 'groq'
    ? $t('engine.groq')
    : cardEngine === 'nemotron'
      ? $t('engine.nemotron')
      : cardEngine === 'native'
        ? (nativeChoice?.label || $t('engine.native'))
        : $t('engine.local');
  // Nemotron's offline replay honours neither the glossary nor diarization:
  // gate those controls and explain why instead of silently ignoring them.
  $: capabilities = improveChoiceCapabilities({ engine: selectedEngine ?? engine });

  function selectChoice(choice) {
    selectedEngine = choice.engine;
    selectedModel = choice.model;
    if (choice.engine === 'nemotron') {
      glossaryMode = 'none';
      withDiarization = false;
    }
  }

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
      {#if finalQuality}<p class="hint">{$t('improve.finalDraftHint')}</p>{/if}
      <div class="engine-card panel">
        <strong>{$t('improve.finalEngine')}</strong>
        <span class="hint">{cardEngineLabel}{nativeChoice ? '' : ` · ${cardModel || '—'}`} · {language}</span>
      </div>

      {#if improveChoices.length > 0}
        <fieldset>
          <legend>{$t('improve.engine')}</legend>
          {#each improveChoices as choice (`${choice.engine}:${choice.model ?? ''}`)}
            <label class="check-row">
              <input
                type="radio"
                name="improve-engine"
                checked={selectedEngine === choice.engine && (selectedModel ?? null) === (choice.model ?? null)}
                on:change={() => selectChoice(choice)}
              />
              {choice.label}
            </label>
          {/each}
        </fieldset>
      {/if}

      {#if cardEngine === 'groq'}
        <div class="cloud-note notice warn" role="note">
          <strong>{$t('improve.cloudTitle')}</strong>
          <span class="hint">{$t('improve.cloudDesc')}</span>
        </div>
      {/if}

      <fieldset disabled={!capabilities.glossary}>
        <legend>{$t('improve.glossary')}</legend>
        <label class="check-row"><input type="radio" bind:group={glossaryMode} value="none" /> {$t('improve.glossaryNone')}</label>
        <label class="check-row"><input type="radio" bind:group={glossaryMode} value="meeting" /> {$t('improve.glossaryMeeting')}</label>
        <label class="check-row"><input type="radio" bind:group={glossaryMode} value="template" /> {$t('improve.glossaryTemplate')}</label>
        {#if !capabilities.glossary}
          <p class="hint">{$t(cardEngine === 'native' ? 'improve.nativeGlossaryNote' : 'improve.nemotronGlossaryNote')}</p>
        {/if}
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
        <label class="diarization-option check-row multi panel" class:disabled={!diarizationAvailable || !capabilities.diarization}>
          <input type="checkbox" bind:checked={withDiarization} disabled={!diarizationAvailable || !capabilities.diarization} />
          <span>
            <strong>{$t('improve.diarization')}</strong>
            <small class="hint">{$t(diarizationAvailable ? 'improve.diarizationDesc' : 'improve.diarizationUnavailable')}</small>
            {#if !capabilities.diarization}<small class="hint">{$t('improve.nemotronDiarizationNote')}</small>{/if}
          </span>
        </label>
      {/if}
    </div>

    <svelte:fragment slot="footer">
      <button class="btn btn-ghost" on:click={onClose}>{$t('dialog.cancel')}</button>
      <button class="btn btn-primary" on:click={submit} disabled={!canSubmit}>
        <Wand2 size={15} />{$t('improve.start')}
      </button>
    </svelte:fragment>
  </Dialog>
{/if}

<style>
  .improve-body { margin-top: 16px; display: flex; flex-direction: column; gap: 13px; }
  .engine-card, .cloud-note { padding: 11px 12px; display: flex; flex-direction: column; gap: 3px; }
  .engine-card strong, .cloud-note strong { font-size: var(--font-size-control); }
  fieldset { margin: 0; padding: 11px 12px; display: flex; flex-direction: column; gap: 9px; border: 1px solid var(--border); border-radius: var(--radius-md); }
  legend { padding: 0 5px; font-weight: var(--font-weight-semibold); }
  fieldset .input { margin-top: 2px; }
  .diarization-option { padding: 10px 12px; }
  .diarization-option.disabled { opacity: 0.66; }
</style>

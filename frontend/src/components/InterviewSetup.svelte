<script>
  import {
    settings, recState, transcriptionState, batch,
    interviewSession, interviewPending,
    settingsOpen, desiredSettingsSection, showLocalSetup,
  } from '../lib/store.js';
  import { call, showToast } from '../lib/bridge.js';
  import {
    INTERVIEW_LIMITS, emptyProfile, validateProfile, setInterviewProfile,
    interviewConfigLocked, interviewReadiness,
  } from '../lib/interview.js';
  import { t, msg } from '../lib/i18n.svelte.js';
  import Dialog from './Dialog.svelte';
  import Dropdown from './Dropdown.svelte';
  import GhostSettings from './GhostSettings.svelte';
  import { setGhostMode } from '../lib/ghost.js';

  export let dialogOnly = false;

  function onPrepareRequest() {
    if (dialogOnly) openDialog();
  }

  // Compact scenario row for the idle recorder: the Interview toggle plus the
  // preparation dialog. Toggling never mutates mode, live transcription,
  // provider, engine, or downloads — it only flips the scenario flag.
  $: locked = interviewConfigLocked($recState, $transcriptionState, $batch.state);
  $: readiness = interviewReadiness({
    mode: $settings.mode,
    live: $settings.live_transcription,
    engine: $settings.engine,
  });
  $: languageOptions = [
    { value: 'auto', label: $t('interview.languageAuto') },
    ...($settings.language_values || [])
      .filter((value) => value !== 'auto')
      .map((value) => ({ value, label: $t(`language.${value}`) })),
  ];

  let dialogOpen = false;
  // Explicit preparation draft: initialized from the saved profile on first
  // open, preserved across failure/close/reopen until saved or explicitly
  // discarded. Never autosaved per keystroke.
  let draft = null;
  // Saved profile this draft was seeded from. A draft still equal to its
  // baseline carries no user edits, so it may follow later saved preparation
  // (another mounted setup instance, or delayed settings hydration).
  let draftBaseline = null;
  let fieldErrors = {};
  let saveError = '';
  let saving = false;
  let changingMode = false;

  function savedProfile() {
    return { ...emptyProfile(), ...$settings.interview_profile };
  }

  function sameProfile(left, right) {
    return Boolean(left && right)
      && String(left.cv_text ?? '') === String(right.cv_text ?? '')
      && String(left.position ?? '') === String(right.position ?? '')
      && String(left.instructions ?? '') === String(right.instructions ?? '')
      && String(left.language || 'auto') === String(right.language || 'auto');
  }

  function syncDraftFromSaved(profile) {
    if (!draft || !draftBaseline || !sameProfile(draft, draftBaseline)) return;
    const saved = { ...emptyProfile(), ...(profile || {}) };
    if (sameProfile(draft, saved)) {
      draftBaseline = { ...saved };
      return;
    }
    draft = { ...saved };
    draftBaseline = { ...saved };
  }

  // Delayed settings hydration and saves from another setup instance arrive
  // as a new saved profile. Clean drafts follow it; edited drafts never do.
  $: syncDraftFromSaved($settings.interview_profile);

  function openDialog() {
    if (locked) return;
    const saved = savedProfile();
    if (!draft) {
      draft = { ...saved };
      draftBaseline = { ...saved };
    } else {
      syncDraftFromSaved(saved);
    }
    fieldErrors = {};
    saveError = '';
    dialogOpen = true;
  }

  function discardDraft() {
    draft = savedProfile();
    draftBaseline = { ...draft };
    fieldErrors = {};
    saveError = '';
    dialogOpen = false;
  }

  async function toggleScenario(event) {
    const checkbox = event.currentTarget;
    const enabled = checkbox.checked;
    try {
      if (locked || $interviewPending || changingMode) return;
      await setInterviewProfile({ ...emptyProfile(), ...$settings.interview_profile }, enabled);
    } finally {
      // A rejected request can leave the store value unchanged, so Svelte
      // need not reassign this user-toggled DOM property on its own.
      checkbox.checked = $interviewSession.enabled;
    }
  }

  async function selectCallMode() {
    if (locked || $interviewPending || changingMode) return;
    changingMode = true;
    try {
      const reply = await call('set_mode', 'call');
      if (reply?.needs_local_setup) {
        showLocalSetup(reply.local_setup, 'selection');
      } else if (reply?.ok) {
        settings.update((current) => ({ ...current, mode: 'call' }));
      } else {
        showToast(reply?.error || $t('recorder.unknownError'), 'error');
      }
    } catch (error) {
      showToast($t('error.unexpected', { message: error?.message || String(error) }), 'error');
    } finally {
      changingMode = false;
    }
  }

  async function saveDraft() {
    if (saving || !draft) return;
    const problems = validateProfile(draft, $settings.language_values || []);
    fieldErrors = Object.fromEntries(problems.map((p) => [p.field, p.error]));
    if (problems.length) {
      const first = document.querySelector('[data-interview-invalid="true"]');
      first?.focus?.();
      return;
    }
    saving = true;
    saveError = '';
    try {
      const reply = await setInterviewProfile(
        {
          cv_text: draft.cv_text ?? '',
          position: draft.position ?? '',
          instructions: draft.instructions ?? '',
          language: draft.language ?? 'auto',
        },
        $settings.mode === 'interview' || $interviewSession.enabled,
      );
      if (reply?.ok) {
        draft = savedProfile();
        draftBaseline = { ...draft };
        dialogOpen = false;
        showToast($t('interview.saved'), 'ok');
        if (dialogOnly && $settings.mode === 'interview' && $settings.interview_ghost_default !== false) {
          await setGhostMode(true);
        }
      } else {
        // Values stay in the dialog; the backend message renders inline and
        // the session snapshot (already applied by the wrapper) keeps the
        // last saved profile intact.
        saveError = reply?.error || { key: 'error.interviewProfileInvalid', params: {} };
      }
    } finally {
      saving = false;
    }
  }

  function openTranscriptionSettings() {
    desiredSettingsSection.set('transcription');
    settingsOpen.set(true);
  }

  function count(value) {
    return String(value ?? '').length;
  }
</script>

<svelte:window on:interview-prepare={onPrepareRequest} />

<!-- Nemotron-only scenario: the whole row is hidden on every other engine
     (readiness "engine"), so Start is never blocked there either. -->
{#if !dialogOnly && readiness?.reason !== 'engine'}
<div class="interview-setup">
  <div class="scenario-head">
    <label class="check-row multi scenario-row">
      <input
        type="checkbox"
        checked={$interviewSession.enabled}
        disabled={locked || $interviewPending || changingMode}
        on:change={toggleScenario}
        aria-describedby={locked ? 'interview-scenario-hint' : undefined}
      />
      <span>
        <span class="scenario-label">{$t('interview.scenario')}</span>
        {#if locked}
          <small class="hint" id="interview-scenario-hint">{$t('interview.configLocked')}</small>
        {/if}
      </span>
    </label>
    <button class="btn btn-ghost btn-sm prepare" type="button" on:click={openDialog} disabled={locked || $interviewPending}>
      {$t('interview.prepare')}
    </button>
    {#if $settings.mode === 'interview'}
      <button class="btn btn-ghost btn-sm" type="button" on:click={() => setGhostMode(true)}>{$t('ghost.enter')}</button>
    {/if}
  </div>
  {#if $interviewSession.enabled}
    {#if readiness && !locked}
      <div class="notice warn readiness" role="note">
        <span>
          {$t(readiness.reason === 'call'
            ? 'interview.requireCall'
            : 'interview.requireLive')}
        </span>
        <button class="btn btn-ghost btn-sm" type="button"
          on:click={readiness.reason === 'call' ? selectCallMode : openTranscriptionSettings}
          disabled={changingMode || $interviewPending}
        >
          {$t(readiness.reason === 'call' ? 'mode.call' : 'interview.openTranscriptionSettings')}
        </button>
      </div>
    {/if}
  {/if}
</div>
{/if}

{#if dialogOpen && draft}
  <Dialog
    title={$t('interview.preparationTitle')}
    subtitle={$t('interview.preparationSubtitle')}
    size="wide"
    onClose={() => (dialogOpen = false)}
  >
    <div class="prep-fields">
      <div class="field">
        <label class="eyebrow" for="interview-cv">{$t('interview.cvLabel')}</label>
        <textarea
          id="interview-cv"
          class="input prep-cv focus-halo"
          bind:value={draft.cv_text}
          rows="8"
          maxlength={INTERVIEW_LIMITS.cv + 1000}
          aria-invalid={Boolean(fieldErrors.cv_text)}
          aria-describedby={fieldErrors.cv_text ? 'interview-cv-error' : 'interview-cv-hint'}
          data-interview-invalid={Boolean(fieldErrors.cv_text)}
        ></textarea>
        <div class="field-meta">
          <small class="hint" id="interview-cv-hint">{$t('interview.cvHint')}</small>
          <small class="hint counter" aria-hidden="true">{$t('interview.charCount', { used: count(draft.cv_text), max: INTERVIEW_LIMITS.cv })}</small>
        </div>
        {#if fieldErrors.cv_text}
          <p class="hint danger" id="interview-cv-error" role="alert">{$msg(fieldErrors.cv_text)}</p>
        {/if}
      </div>
      <div class="field">
        <label class="eyebrow" for="interview-position">{$t('interview.positionLabel')}</label>
        <input
          id="interview-position"
          class="input text-input focus-halo"
          type="text"
          bind:value={draft.position}
          maxlength={INTERVIEW_LIMITS.position + 200}
          aria-invalid={Boolean(fieldErrors.position)}
          aria-describedby={fieldErrors.position ? 'interview-position-error' : undefined}
          data-interview-invalid={Boolean(fieldErrors.position)}
        />
        <div class="field-meta">
          <span></span>
          <small class="hint counter" aria-hidden="true">{$t('interview.charCount', { used: count(draft.position), max: INTERVIEW_LIMITS.position })}</small>
        </div>
        {#if fieldErrors.position}
          <p class="hint danger" id="interview-position-error" role="alert">{$msg(fieldErrors.position)}</p>
        {/if}
      </div>
      <div class="field">
        <label class="eyebrow" for="interview-instructions">{$t('interview.instructionsLabel')}</label>
        <textarea
          id="interview-instructions"
          class="input focus-halo"
          bind:value={draft.instructions}
          rows="3"
          maxlength={INTERVIEW_LIMITS.instructions + 500}
          aria-invalid={Boolean(fieldErrors.instructions)}
          aria-describedby={fieldErrors.instructions ? 'interview-instructions-error' : 'interview-instructions-hint'}
          data-interview-invalid={Boolean(fieldErrors.instructions)}
        ></textarea>
        <div class="field-meta">
          <small class="hint" id="interview-instructions-hint">{$t('interview.instructionsHint')}</small>
          <small class="hint counter" aria-hidden="true">{$t('interview.charCount', { used: count(draft.instructions), max: INTERVIEW_LIMITS.instructions })}</small>
        </div>
        {#if fieldErrors.instructions}
          <p class="hint danger" id="interview-instructions-error" role="alert">{$msg(fieldErrors.instructions)}</p>
        {/if}
      </div>
      <div class="field">
        <span class="eyebrow" id="interview-language-label">{$t('interview.languageLabel')}</span>
        <Dropdown
          value={draft.language || 'auto'}
          options={languageOptions}
          ariaLabel={$t('interview.languageLabel')}
          on:change={(e) => (draft.language = e.detail)}
        />
        {#if fieldErrors.language}
          <p class="hint danger" role="alert">{$msg(fieldErrors.language)}</p>
        {/if}
      </div>
      <p class="hint prep-notes">{$t('interview.localNote')} {$t('interview.sendNote')}</p>
      <div class="prep-routes">
        <GhostSettings routesOnly locked={saving} />
      </div>
      {#if saveError}
        <div class="notice danger prep-error" role="alert">
          <span>{$msg(saveError)}</span>
        </div>
      {/if}
    </div>
    <svelte:fragment slot="footer">
      <button class="btn btn-ghost" type="button" on:click={discardDraft} disabled={saving}>
        {$t('interview.discard')}
      </button>
      <button class="btn btn-primary prep-save" type="button" on:click={saveDraft} disabled={saving}>
        {$t('interview.save')}
      </button>
    </svelte:fragment>
  </Dialog>
{/if}

<style>
  .interview-setup {
    /* Same column discipline as the glossary row and the import CTA below:
       one shared center-column width so the idle stack reads as one form. */
    width: min(480px, 86%);
    padding: 10px 12px;
    display: flex;
    flex-direction: column;
    gap: 8px;
    border: 1px solid var(--border);
    border-radius: var(--radius-md);
    background: var(--card-bg);
  }
  .scenario-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    min-width: 0;
  }
  .scenario-head .scenario-row { min-width: 0; flex: 1; }
  .scenario-row { cursor: pointer; }
  .scenario-row input:disabled { cursor: default; }
  .scenario-label { font-weight: var(--font-weight-semibold); }
  .readiness {
    padding: 9px 10px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    flex-wrap: wrap;
    gap: 8px;
    font-size: var(--font-size-control);
  }
  .readiness span { min-width: 0; flex: 1 1 200px; }
  .prep-fields { display: flex; flex-direction: column; gap: 14px; }
  .field { display: flex; flex-direction: column; gap: 6px; }
  .field textarea,
  .field input.text-input {
    width: 100%;
    box-sizing: border-box;
    resize: none;
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    background: var(--bg-elev-2);
    color: var(--text);
    font: inherit;
    font-size: var(--font-size-body);
    line-height: var(--line-height-body);
    padding: 8px 10px;
  }
  .prep-cv { min-height: 150px; }
  .field [aria-invalid="true"] { border-color: var(--danger-border); }
  .field-meta { display: flex; justify-content: space-between; gap: 8px; }
  .counter { font-family: var(--font-mono); font-variant-numeric: tabular-nums; white-space: nowrap; }
  .prep-notes { margin: 0; }
  .prep-routes {
    padding-top: 14px;
    border-top: 1px solid var(--border);
  }
  .prep-error { padding: 9px 10px; font-size: var(--font-size-control); }
  .prep-save { min-width: 150px; }
</style>

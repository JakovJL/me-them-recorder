<script>
  import { tick } from 'svelte';
  import {
    settings, recState, transcriptionState, batch,
    interviewPending,
    settingsOpen, desiredSettingsSection,
  } from '../lib/store.js';
  import { showToast } from '../lib/bridge.js';
  import {
    INTERVIEW_LIMITS, ENGLISH_LEVELS, emptyProfile, validateProfile, setInterviewProfile,
    interviewConfigLocked, interviewReadiness,
  } from '../lib/interview.js';
  import {
    BUILTIN_STYLE_TEMPLATES, PREP_SECTIONS, MAX_STYLE_TEMPLATES, MAX_STYLE_TEMPLATE_NAME,
    templateText, styleModified, isUserTemplate, userTemplateKey, sectionForField,
    sectionLamp, compactCount, newTemplateId, templateNameError, saveStyleTemplates,
  } from '../lib/interview-style.js';
  import { confirmDialog } from '../lib/confirm.js';
  import { t, msg } from '../lib/i18n.svelte.js';
  import Dialog from './Dialog.svelte';
  import Dropdown from './Dropdown.svelte';
  import GhostSettings from './GhostSettings.svelte';
  import InterviewKnowledge from './InterviewKnowledge.svelte';
  import InterviewPrompts from './InterviewPrompts.svelte';
  import { draftFormatFields, isUserFormat, findFormat, revealFormatField } from '../lib/interview-prompts.js';
  import { setGhostMode } from '../lib/ghost.js';

  export let dialogOnly = false;

  function onPrepareRequest(event) {
    if (dialogOnly) openDialog(event?.detail?.section);
  }

  // Compact scenario row for the idle recorder in the Interview mode: the
  // mode itself is the switch, so the row only opens preparation and Ghost.
  $: locked = interviewConfigLocked($recState, $transcriptionState, $batch.state);
  $: capturing = $recState === 'recording' || $recState === 'paused';
  $: canPrepare = !locked || capturing;
  $: readiness = interviewReadiness({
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
  let knowledgeEditor;
  let formatsEditor;

  function profileDraft(profile) {
    const value = profile || {};
    return {
      ...emptyProfile(), ...value,
      ...draftFormatFields(value, $settings.interview_answer_presets || [], $settings.interview_answer_formats || []),
    };
  }

  function savedProfile() {
    return profileDraft($settings.interview_profile);
  }

  function sameProfile(left, right) {
    return Boolean(left && right)
      && String(left.cv_text ?? '') === String(right.cv_text ?? '')
      && String(left.position ?? '') === String(right.position ?? '')
      && String(left.style ?? '') === String(right.style ?? '')
      && String(left.style_template ?? '') === String(right.style_template ?? '')
      && String(left.instructions ?? '') === String(right.instructions ?? '')
      && String(left.answer_format ?? '') === String(right.answer_format ?? '')
      && String(left.full_mode ?? '') === String(right.full_mode ?? '')
      && JSON.stringify(left.format_texts ?? {}) === JSON.stringify(right.format_texts ?? {})
      && JSON.stringify(left.answer_formats ?? []) === JSON.stringify(right.answer_formats ?? [])
      && String(left.language || 'auto') === String(right.language || 'auto')
      && String(left.english_level || 'normal') === String(right.english_level || 'normal');
  }

  // Two-pane dialog (alpha.351): one section editor at a time, every pane
  // stays mounted (hidden) so the draft and field ids survive switching.
  let section = 'cv';
  $: sectionIndex = Math.max(0, PREP_SECTIONS.indexOf(section));
  $: userTemplates = Array.isArray($settings.interview_style_templates)
    ? $settings.interview_style_templates
    : [];
  $: lamps = Object.fromEntries(PREP_SECTIONS.map((key) => [
    key, draft ? sectionLamp(key, draft, { errors: fieldErrors, userTemplates }) : '',
  ]));
  $: metas = draft ? {
    cv: count(draft.cv_text) ? compactCount(count(draft.cv_text)) : $t('interview.sectionEmpty'),
    vacancy: count(draft.position) ? compactCount(count(draft.position)) : $t('interview.sectionEmpty'),
    style: '',
    prompts: formatLabel(draft),
    rules: count(draft.instructions) ? compactCount(count(draft.instructions)) : '',
    // The level shows only when it simplifies answers, so the label fits.
    language: `${(draft.language || 'auto') === 'auto'
      ? $t('interview.languageAutoShort')
      : String(draft.language).toUpperCase()}${(draft.english_level || 'normal') === 'normal'
      ? ''
      : ` · ${$t(`interview.englishLevel.${draft.english_level}`)}`}`,
    providers: '',
  } : {};
  $: modified = draft ? styleModified(draft.style, draft.style_template, userTemplates) : false;
  $: ownSelected = draft ? isUserTemplate(draft.style_template, userTemplates) : false;
  $: userTemplateOptions = [
    { value: '', label: $t('interview.styleMine'), disabled: true },
    ...userTemplates.map((item) => ({ value: userTemplateKey(item.id), label: item.name })),
  ];

  function formatLabel(value) {
    const key = value?.answer_format;
    if (!isUserFormat(key)) return $t(`interview.prompts.${key}`);
    return findFormat(key, [], value?.answer_formats || [])?.name ?? '';
  }

  async function pickTemplate(key) {
    if (!draft || saving) return;
    const text = templateText(key, userTemplates);
    if (text === null) return;
    const current = String(draft.style ?? '');
    const untouched = Boolean(draft.style_template)
      && !styleModified(current, draft.style_template, userTemplates);
    if (current.trim() && !untouched && current !== text) {
      const confirmed = await confirmDialog({
        title: $t('interview.styleReplaceTitle'),
        message: $t('interview.styleReplaceBody'),
        confirmLabel: $t('interview.styleReplaceConfirm'),
      });
      if (confirmed !== true) return;
    }
    draft = { ...draft, style: text, style_template: key };
  }

  function revertStyle() {
    const text = draft ? templateText(draft.style_template, userTemplates) : null;
    if (text !== null) draft = { ...draft, style: text };
  }

  async function askTemplateName(title, initialValue = '', exceptId = '') {
    const name = await confirmDialog({
      prompt: true,
      title,
      placeholder: $t('interview.styleNameLabel'),
      initialValue,
      confirmLabel: $t('interview.styleNameSave'),
      cancelLabel: $t('interview.styleNameCancel'),
      maxlength: MAX_STYLE_TEMPLATE_NAME,
    });
    if (typeof name !== 'string') return null;
    const error = templateNameError(name, userTemplates, exceptId);
    if (error) {
      showToast($t(error, { max: MAX_STYLE_TEMPLATE_NAME }), 'error');
      return null;
    }
    return name.trim();
  }

  async function saveAsTemplate() {
    if (!draft) return;
    if (userTemplates.length >= MAX_STYLE_TEMPLATES) {
      showToast($t('interview.styleLimit', { max: MAX_STYLE_TEMPLATES }), 'error');
      return;
    }
    const name = await askTemplateName($t('interview.styleSaveAs'));
    if (!name) return;
    const id = newTemplateId(name, userTemplates);
    const reply = await saveStyleTemplates([
      ...userTemplates, { id, name, text: String(draft.style ?? '') },
    ]);
    if (reply?.ok) draft = { ...draft, style_template: userTemplateKey(id) };
  }

  async function updateTemplate() {
    if (!draft || !ownSelected) return;
    await saveStyleTemplates(userTemplates.map((item) => (
      userTemplateKey(item.id) === draft.style_template
        ? { ...item, text: String(draft.style ?? '') }
        : item
    )));
  }

  async function renameTemplate() {
    const current = userTemplates.find((item) => userTemplateKey(item.id) === draft?.style_template);
    if (!current) return;
    const name = await askTemplateName($t('interview.styleRename'), current.name, current.id);
    if (!name || name === current.name) return;
    await saveStyleTemplates(userTemplates.map((item) => (
      item.id === current.id ? { ...item, name } : item
    )));
  }

  async function deleteTemplate() {
    const current = userTemplates.find((item) => userTemplateKey(item.id) === draft?.style_template);
    if (!current) return;
    const confirmed = await confirmDialog({
      title: $t('interview.styleDeleteTitle', { name: current.name }),
      message: $t('interview.styleDeleteBody'),
      confirmLabel: $t('interview.styleDelete'),
      danger: true,
    });
    if (confirmed !== true) return;
    const reply = await saveStyleTemplates(userTemplates.filter((item) => item.id !== current.id));
    // The style text stays in the draft; only the template link goes away.
    if (reply?.ok && draft) draft = { ...draft, style_template: '' };
  }

  function syncDraftFromSaved(profile) {
    if (!draft || !draftBaseline || !sameProfile(draft, draftBaseline)) return;
    const saved = profileDraft(profile);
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

  function openDialog(targetSection) {
    if (!canPrepare) return;
    if (typeof targetSection === 'string' && PREP_SECTIONS.includes(targetSection)) section = targetSection;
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
    if (saving) return;
    draft = savedProfile();
    draftBaseline = { ...draft };
    fieldErrors = {};
    saveError = '';
    dialogOpen = false;
  }

  async function saveDraft() {
    if (saving || !draft) return;
    const problems = validateProfile(draft, $settings.language_values || []);
    fieldErrors = Object.fromEntries(problems.map((p) => [p.field, p.error]));
    if (problems.length) {
      // Open the section that owns the first invalid field, then focus it.
      section = sectionForField(problems[0].field);
      draft = revealFormatField(draft, problems[0].field);
      await tick();
      const first = document.querySelector('[data-interview-invalid="true"]');
      first?.focus?.();
      return;
    }
    saving = true;
    saveError = '';
    try {
      // First: stepping back from naming a format must leave nothing written.
      const formats = await formatsEditor.commitForSave();
      if (!formats) {
        section = 'prompts';
        return;
      }
      const folderReply = await knowledgeEditor?.savePath();
      if (folderReply?.ok === false || folderReply?.stale) {
        section = 'cv';
        await tick();
        knowledgeEditor?.focusPath();
        return;
      }
      const reply = await setInterviewProfile(
        {
          cv_text: draft.cv_text ?? '',
          position: draft.position ?? '',
          style: draft.style ?? '',
          style_template: draft.style_template ?? '',
          instructions: draft.instructions ?? '',
          language: draft.language ?? 'auto',
          english_level: ENGLISH_LEVELS.includes(draft.english_level) ? draft.english_level : 'normal',
          answer_format: formats.key,
          full_mode: draft.full_mode,
        },
        $settings.mode === 'interview',
        formats.library,
      );
      if (reply?.ok) {
        draft = savedProfile();
        draftBaseline = { ...draft };
        dialogOpen = false;
        showToast($t('interview.saved'), 'ok');
        if (dialogOnly && !capturing && $settings.mode === 'interview' && $settings.interview_ghost_default !== false) {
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
    desiredSettingsSection.set('live-models');
    settingsOpen.set(true);
  }

  function count(value) {
    return String(value ?? '').length;
  }
</script>

<svelte:window on:interview-prepare={onPrepareRequest} />

<!-- The Interview mode owns this card; other engines hide it entirely
     (readiness "engine"), so Start is never blocked there either. -->
{#if !dialogOnly && readiness?.reason !== 'engine'}
<div class="interview-setup">
  <div class="scenario-head">
    <div class="scenario-title">
      <span class="scenario-label">{$t('interview.scenario')}</span>
      {#if locked}
        <small class="hint" id="interview-scenario-hint">{$t(capturing ? 'knowledge.nextSession' : 'interview.configLocked')}</small>
      {/if}
    </div>
    <button
      class="btn btn-ghost btn-sm prepare"
      type="button"
      on:click={openDialog}
      disabled={!canPrepare || $interviewPending}
      aria-describedby={locked ? 'interview-scenario-hint' : undefined}
    >
      {$t('interview.prepare')}
    </button>
    <button class="btn btn-ghost btn-sm" type="button" on:click={() => setGhostMode(true)}>
      {$t('ghost.enter')}
    </button>
  </div>
  {#if readiness && !locked}
    <div class="notice warn readiness" role="note">
      <span>{$t('interview.requireLive')}</span>
      <button class="btn btn-ghost btn-sm" type="button" on:click={openTranscriptionSettings}>
        {$t('interview.openTranscriptionSettings')}
      </button>
    </div>
  {/if}
</div>
{/if}

{#if dialogOpen && draft}
  <Dialog
    size="xl"
    headless
    title={$t('interview.preparationTitle')}
    onClose={() => (dialogOpen = false)}
    closeDisabled={saving}
    backdropClickable={!saving}
  >
    <div class="prep-layout">
      <nav class="prep-nav" aria-label={$t('interview.preparationTitle')}>
        <h2 class="prep-title">{$t('interview.prepShortTitle')}</h2>
        <div class="prep-strips" style="--nav-active: {sectionIndex}">
          {#each PREP_SECTIONS as key (key)}
            <button
              class="nav-strip"
              class:active={section === key}
              class:stacked={key === 'prompts'}
              type="button"
              data-prep-section={key}
              aria-current={section === key ? 'page' : undefined}
              on:click={() => (section = key)}
            >
              <i class="lamp {lamps[key]}" aria-hidden="true"></i>
              <span class="eyebrow">{$t(`interview.section.${key}`)}</span>
              {#if metas[key]}
                <span class="meta" class:empty={lamps[key] === 'warn'} title={metas[key]}>{metas[key]}</span>
              {/if}
            </button>
          {/each}
        </div>
        <p class="hint prep-note">{$t('interview.preparationSubtitle')}</p>
      </nav>

      <div class="prep-content prep-fields">
        <section class="pane cv-pane" hidden={section !== 'cv'}>
          <header class="pane-head">
            <label class="pane-title" for="interview-cv">{$t('interview.cvLabel')}</label>
            <p class="hint">{$t('interview.cvHint')}</p>
            {#if capturing}<p class="hint next-preparation" role="note">{$t('knowledge.nextSession')}</p>{/if}
          </header>
          <textarea
            id="interview-cv"
            class="input editor focus-halo"
            bind:value={draft.cv_text}
            maxlength={INTERVIEW_LIMITS.cv + 1000}
            aria-invalid={Boolean(fieldErrors.cv_text)}
            aria-describedby={fieldErrors.cv_text ? 'interview-cv-error' : undefined}
            data-interview-invalid={Boolean(fieldErrors.cv_text)}
          ></textarea>
          <div class="pane-meta">
            {#if fieldErrors.cv_text}
              <p class="hint danger" id="interview-cv-error" role="alert">{$msg(fieldErrors.cv_text)}</p>
            {:else}<span></span>{/if}
            <small class="hint counter" aria-hidden="true">{$t('interview.charCount', { used: count(draft.cv_text), max: INTERVIEW_LIMITS.cv })}</small>
          </div>
          <InterviewKnowledge bind:this={knowledgeEditor} disabled={saving} />
        </section>

        <section class="pane" hidden={section !== 'vacancy'}>
          <header class="pane-head">
            <label class="pane-title" for="interview-position">{$t('interview.positionLabel')}</label>
            <p class="hint" id="interview-position-hint">{$t('interview.positionHint')}</p>
          </header>
          <textarea
            id="interview-position"
            class="input editor focus-halo"
            bind:value={draft.position}
            placeholder={$t('interview.positionPlaceholder')}
            maxlength={INTERVIEW_LIMITS.position + 500}
            aria-invalid={Boolean(fieldErrors.position)}
            aria-describedby={fieldErrors.position ? 'interview-position-error' : 'interview-position-hint'}
            data-interview-invalid={Boolean(fieldErrors.position)}
          ></textarea>
          <div class="pane-meta">
            {#if fieldErrors.position}
              <p class="hint danger" id="interview-position-error" role="alert">{$msg(fieldErrors.position)}</p>
            {:else}<span></span>{/if}
            <small class="hint counter" aria-hidden="true">{$t('interview.charCount', { used: count(draft.position), max: INTERVIEW_LIMITS.position })}</small>
          </div>
        </section>

        <section class="pane" hidden={section !== 'style'}>
          <header class="pane-head">
            <label class="pane-title" for="interview-style">{$t('interview.styleLabel')}</label>
            <p class="hint" id="interview-style-hint">{$t('interview.styleHint')}</p>
          </header>
          <div class="template-row">
            <div class="seg-control templates" role="group" aria-label={$t('interview.styleTemplateGroup')}>
              {#each BUILTIN_STYLE_TEMPLATES as template (template.id)}
                <button
                  type="button"
                  aria-pressed={draft.style_template === template.id}
                  disabled={saving}
                  on:click={() => pickTemplate(template.id)}
                >{$t(`interview.styleTemplate.${template.id}`)}</button>
              {/each}
            </div>
            {#if userTemplates.length}
              <div class="own-templates">
                <Dropdown
                  value={ownSelected ? draft.style_template : ''}
                  options={userTemplateOptions}
                  ariaLabel={$t('interview.styleMine')}
                  disabled={saving}
                  on:change={(e) => pickTemplate(e.detail)}
                />
              </div>
            {/if}
          </div>
          <textarea
            id="interview-style"
            class="input editor focus-halo"
            bind:value={draft.style}
            placeholder={$t('interview.stylePlaceholder')}
            maxlength={INTERVIEW_LIMITS.style + 500}
            aria-invalid={Boolean(fieldErrors.style)}
            aria-describedby={fieldErrors.style ? 'interview-style-error' : 'interview-style-hint'}
            data-interview-invalid={Boolean(fieldErrors.style)}
          ></textarea>
          <div class="pane-meta">
            {#if fieldErrors.style}
              <p class="hint danger" id="interview-style-error" role="alert">{$msg(fieldErrors.style)}</p>
            {:else}
              <span class="style-actions">
                {#if modified}
                  <span class="changed"><i class="lamp accent" aria-hidden="true"></i>{$t('interview.styleChanged')}</span>
                  <button class="link" type="button" on:click={revertStyle}>{$t('interview.styleRevert')}</button>
                  {#if ownSelected}
                    <button class="link" type="button" on:click={updateTemplate}>{$t('interview.styleUpdate')}</button>
                  {/if}
                {/if}
                {#if String(draft.style ?? '').trim() && (modified || !draft.style_template)}
                  <button class="link" type="button" on:click={saveAsTemplate}>{$t('interview.styleSaveAs')}</button>
                {/if}
                {#if ownSelected && !modified}
                  <button class="link" type="button" on:click={renameTemplate}>{$t('interview.styleRename')}</button>
                  <button class="link" type="button" on:click={deleteTemplate}>{$t('interview.styleDelete')}</button>
                {/if}
              </span>
            {/if}
            <small class="hint counter" aria-hidden="true">{$t('interview.charCount', { used: count(draft.style), max: INTERVIEW_LIMITS.style })}</small>
          </div>
        </section>

        <section class="pane prompts-pane" hidden={section !== 'prompts'}>
          <InterviewPrompts bind:this={formatsEditor} bind:profile={draft} errors={fieldErrors} disabled={saving} {capturing} />
        </section>

        <section class="pane" hidden={section !== 'rules'}>
          <header class="pane-head">
            <label class="pane-title" for="interview-instructions">{$t('interview.instructionsLabel')}</label>
            <p class="hint" id="interview-instructions-hint">{$t('interview.instructionsHint')}</p>
          </header>
          <textarea
            id="interview-instructions"
            class="input editor focus-halo"
            bind:value={draft.instructions}
            maxlength={INTERVIEW_LIMITS.instructions + 500}
            aria-invalid={Boolean(fieldErrors.instructions)}
            aria-describedby={fieldErrors.instructions ? 'interview-instructions-error' : 'interview-instructions-hint'}
            data-interview-invalid={Boolean(fieldErrors.instructions)}
          ></textarea>
          <div class="pane-meta">
            {#if fieldErrors.instructions}
              <p class="hint danger" id="interview-instructions-error" role="alert">{$msg(fieldErrors.instructions)}</p>
            {:else}<span></span>{/if}
            <small class="hint counter" aria-hidden="true">{$t('interview.charCount', { used: count(draft.instructions), max: INTERVIEW_LIMITS.instructions })}</small>
          </div>
        </section>

        <section class="pane" hidden={section !== 'language'}>
          <header class="pane-head">
            <h3 class="pane-title">{$t('interview.languagePaneTitle')}</h3>
            <p class="hint">{$t('interview.languagePaneHint')}</p>
          </header>
          <div class="pref-stack">
            <div class="pref">
              <span class="eyebrow" id="interview-language-label">{$t('interview.languageLabel')}</span>
              <Dropdown
                value={draft.language || 'auto'}
                options={languageOptions}
                id="interview-language" ariaLabel={$t('interview.languageLabel')}
                on:change={(e) => (draft.language = e.detail)}
              />
              {#if fieldErrors.language}
                <p class="hint danger" role="alert">{$msg(fieldErrors.language)}</p>
              {/if}
            </div>
            <div class="pref">
              <span class="eyebrow" id="interview-english-level-label">{$t('interview.englishLevelLabel')}</span>
              <div class="seg-control english-level" role="group" aria-labelledby="interview-english-level-label">
                {#each ENGLISH_LEVELS as level (level)}
                  <button
                    type="button"
                    aria-pressed={(draft.english_level || 'normal') === level}
                    on:click={() => (draft.english_level = level)}
                  >{$t(`interview.englishLevel.${level}`)}</button>
                {/each}
              </div>
              <small class="hint">{$t(`interview.englishLevelHint.${draft.english_level || 'normal'}`)}</small>
            </div>
          </div>
        </section>

        <section class="pane providers prep-routes" hidden={section !== 'providers'}>
          <GhostSettings routesOnly locked={saving} />
        </section>

        {#if saveError}
          <div class="notice danger prep-error" role="alert">
            <span>{$msg(saveError)}</span>
          </div>
        {/if}
      </div>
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
  .scenario-head .scenario-title {
    min-width: 0;
    flex: 1;
    display: flex;
    flex-direction: column;
    gap: 2px;
  }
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
  /* Preparation dialog (alpha.351): the Settings shell — xl, fixed height,
     channel-strip nav on the left, one section editor on the right. */
  .prep-layout { display: grid; grid-template-columns: 208px minmax(0, 1fr); flex: 1; min-height: 0; }
  .prep-nav {
    display: flex; flex-direction: column; gap: 10px; min-height: 0;
    padding: 14px 12px 12px;
    background: var(--bg-elev-2); border-right: 1px solid var(--border);
    box-shadow: inset 0 1px 0 rgba(var(--track-rgb), 0.08);
  }
  .prep-title {
    margin: 4px 4px 6px; color: var(--text);
    font-size: var(--font-size-heading); letter-spacing: var(--tracking-head); line-height: var(--line-height-tight);
  }
  /* Same sliding accent plate as the Settings nav (38px row + 4px gap). */
  .prep-strips { position: relative; display: flex; flex-direction: column; gap: 4px; }
  .prep-strips::before {
    content: ''; position: absolute; left: 0; right: 0; top: 0; height: 38px;
    border-radius: var(--radius-sm); background: var(--accent);
    box-shadow: 0 6px 18px rgba(var(--accent-rgb), 0.32);
    transform: translateY(calc(var(--nav-active, 0) * 42px));
    transition: transform 0.28s cubic-bezier(0.22, 0.8, 0.24, 1);
    pointer-events: none;
  }
  @media (prefers-reduced-motion: reduce) {
    .prep-strips::before { transition: none; }
  }
  :global([data-theme="light"]) .prep-strips::before { box-shadow: none; }
  .nav-strip {
    position: relative; z-index: 1;
    display: flex; align-items: center; gap: 10px; width: 100%;
    min-height: 38px; padding: 0 10px 0 12px;
    color: var(--text-dim); background: transparent; text-align: left; border-radius: var(--radius-sm);
    transition: background var(--dur-fast) ease, color var(--dur-fast) ease;
  }
  .nav-strip:hover { background: var(--surface-chip); color: var(--text); }
  .nav-strip.active, .nav-strip.active:hover { color: var(--on-accent); background: transparent; }
  .nav-strip .eyebrow { flex: 1; min-width: 0; overflow: hidden; color: inherit; text-overflow: ellipsis; white-space: nowrap; }
  .nav-strip .meta {
    color: inherit; opacity: 0.7; white-space: nowrap;
    font-family: var(--font-mono); font-size: 11px; font-variant-numeric: tabular-nums;
    flex: 0 1 auto; min-width: 0; overflow: hidden; text-overflow: ellipsis;
  }
  /* The format name is too long to share one line with the section label. */
  .nav-strip.stacked { display: grid; grid-template-columns: auto minmax(0, 1fr); column-gap: 10px; align-content: center; }
  .nav-strip.stacked .lamp { grid-row: 1 / span 2; }
  .nav-strip.stacked .meta { grid-column: 2; line-height: 1.2; }
  .nav-strip .meta.empty { color: var(--warning-text); opacity: 1; }
  .nav-strip.active .meta.empty { color: inherit; }
  .nav-strip.active .lamp { background: var(--on-accent); opacity: 0.75; box-shadow: none; }
  .prep-note { margin: auto 4px 0; }

  .prep-content { display: flex; flex-direction: column; gap: 10px; min-width: 0; min-height: 0; padding: 20px 22px 0; }
  .pane { display: flex; flex-direction: column; gap: 10px; flex: 1; min-height: 0; }
  .pane[hidden] { display: none; }
  .cv-pane { overflow-y: auto; padding-right: 2px; }
  .prompts-pane { overflow-y: auto; }
  .cv-pane .editor { flex: 1 0 180px; min-height: 180px; }
  .next-preparation { margin-top: 6px !important; color: var(--warning-text); }
  /* The headless close floats in the top-right corner of the modal. */
  .pane-head { padding-right: 40px; }
  .pane-title {
    display: block; margin: 0 0 4px; color: var(--text);
    font-size: var(--font-size-body); font-weight: var(--font-weight-semibold);
  }
  .pane-head .hint { margin: 0; }
  .editor {
    flex: 1; min-height: 0; width: 100%; box-sizing: border-box; resize: none;
    border: 1px solid var(--border); border-radius: var(--radius-sm);
    background: var(--bg-elev-2); color: var(--text);
    font: inherit; font-size: var(--font-size-body); line-height: var(--line-height-body);
    padding: 10px 12px;
  }
  .editor[aria-invalid="true"] { border-color: var(--danger-border); }
  .pane-meta { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; min-height: 18px; }
  .pane-meta .danger { margin: 0; }
  .counter { font-family: var(--font-mono); font-variant-numeric: tabular-nums; white-space: nowrap; }
  .template-row { display: flex; align-items: center; gap: 8px; min-width: 0; }
  .seg-control.templates { display: flex; flex: 1; min-width: 0; }
  .own-templates { flex: 0 0 170px; min-width: 0; }
  .style-actions { display: inline-flex; align-items: center; gap: 10px; flex-wrap: wrap; font-size: var(--font-size-control); }
  .changed { display: inline-flex; align-items: center; gap: 6px; color: var(--accent-ink); }
  .link {
    display: inline-flex; align-items: center; padding: 0; border: 0; background: none;
    color: var(--accent-ink); font: inherit; text-decoration: underline; cursor: pointer;
  }
  .pref-stack { display: flex; flex-direction: column; gap: 18px; max-width: 420px; }
  .pref { display: flex; flex-direction: column; gap: 7px; }
  .seg-control.english-level { display: flex; }
  .pane.providers { overflow-y: auto; padding-right: 32px; }
  .prep-error { padding: 9px 10px; font-size: var(--font-size-control); }
  .prep-save { min-width: 150px; }
</style>

<script>
  import { tick } from 'svelte';
  import { Copy, Pencil, Play, Plus, Trash2 } from 'lucide-svelte';
  import {
    settings, recState, transcriptionState, batch,
    interviewPending,
    settingsOpen, desiredSettingsSection,
  } from '../lib/store.js';
  import { showToast } from '../lib/bridge.js';
  import {
    INTERVIEW_LIMITS, ENGLISH_LEVELS, EXPERIENCE_GAPS, emptyProfile, validateProfile, setInterviewProfile,
    interviewConfigLocked, interviewReadiness,
  } from '../lib/interview.js';
  import { PREP_SECTIONS, sectionForField, sectionLamp, compactCount } from '../lib/interview-prep.js';
  import { t, msg } from '../lib/i18n.svelte.js';
  import Dialog from './Dialog.svelte';
  import Dropdown from './Dropdown.svelte';
  import GhostSettings from './GhostSettings.svelte';
  import InterviewCheck from './InterviewCheck.svelte';
  import InterviewKnowledge from './InterviewKnowledge.svelte';
  import InterviewPrompts from './InterviewPrompts.svelte';
  import { draftFormatFields, isUserFormat, findFormat, revealFormatField } from '../lib/interview-prompts.js';
  import { setGhostMode } from '../lib/ghost.js';
  import { confirmDialog } from '../lib/confirm.js';
  import {
    MAX_PROFILES, MAX_PROFILE_NAME, activeProfileId, checkQuestionsText, profileLabel, profileList,
    storedCheckQuestions, selectInterviewProfile, createInterviewProfile, renameInterviewProfile,
    deleteInterviewProfile,
  } from '../lib/interview-profiles.js';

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
  let routesEditor;
  // Unsaved provider edits and both tiers as on screen (see GhostSettings):
  // kept here so they outlive the dialog like the rest of the draft.
  let routeEdits = null;
  let routes = null;

  function profileDraft(profile, questions = $settings.interview_check_questions) {
    const value = profile || {};
    return {
      ...emptyProfile(), ...value,
      ...draftFormatFields(value, $settings.interview_answer_presets || [], $settings.interview_answer_formats || []),
      check_questions: checkQuestionsText(questions),
    };
  }

  function savedProfile() {
    return profileDraft($settings.interview_profile);
  }

  function sameProfile(left, right) {
    return Boolean(left && right)
      && String(left.cv_text ?? '') === String(right.cv_text ?? '')
      && String(left.position ?? '') === String(right.position ?? '')
      && String(left.instructions ?? '') === String(right.instructions ?? '')
      && String(left.experience_gap || 'approach') === String(right.experience_gap || 'approach')
      && String(left.answer_format ?? '') === String(right.answer_format ?? '')
      && String(left.full_mode ?? '') === String(right.full_mode ?? '')
      && JSON.stringify(left.format_texts ?? {}) === JSON.stringify(right.format_texts ?? {})
      && JSON.stringify(left.answer_formats ?? []) === JSON.stringify(right.answer_formats ?? [])
      && String(left.language || 'auto') === String(right.language || 'auto')
      && String(left.english_level || 'normal') === String(right.english_level || 'normal')
      && String(left.check_questions ?? '') === String(right.check_questions ?? '');
  }

  // Two-pane dialog (alpha.351): one section editor at a time, every pane
  // stays mounted (hidden) so the draft and field ids survive switching.
  let section = 'cv';
  $: sectionIndex = Math.max(0, PREP_SECTIONS.indexOf(section));
  $: lamps = Object.fromEntries(PREP_SECTIONS.map((key) => [
    key, draft ? sectionLamp(key, draft, {
      errors: fieldErrors, knowledge: Boolean(String($settings.interview_knowledge_dir || '').trim()),
    }) : '',
  ]));
  $: gap = EXPERIENCE_GAPS.includes(draft?.experience_gap) ? draft.experience_gap : EXPERIENCE_GAPS[0];
  $: metas = draft ? {
    cv: count(draft.cv_text) ? compactCount(count(draft.cv_text)) : $t('interview.sectionEmpty'),
    vacancy: count(draft.position) ? compactCount(count(draft.position)) : $t('interview.sectionEmpty'),
    prompts: formatLabel(draft),
    rules: count(draft.instructions) ? compactCount(count(draft.instructions)) : '',
    // The level shows only when it simplifies answers, so the label fits.
    language: `${(draft.language || 'auto') === 'auto'
      ? $t('interview.languageAutoShort')
      : String(draft.language).toUpperCase()}${(draft.english_level || 'normal') === 'normal'
      ? ''
      : ` · ${$t(`interview.englishLevel.${draft.english_level}`)}`}`,
    knowledge: '',
    providers: '',
    check: '',
  } : {};
  // The knowledge base keeps the name its own block already carries.
  function sectionLabel(key) {
    return key === 'knowledge' ? 'knowledge.title' : `interview.section.${key}`;
  }
  function formatLabel(value) {
    const key = value?.answer_format;
    if (!isUserFormat(key)) return $t(`interview.prompts.${key}`);
    return findFormat(key, [], value?.answer_formats || [])?.name ?? '';
  }

  function syncDraftFromSaved(profile, questions = $settings.interview_check_questions) {
    if (!draft || !draftBaseline || !sameProfile(draft, draftBaseline)) return;
    const saved = profileDraft(profile, questions);
    if (sameProfile(draft, saved)) {
      draftBaseline = { ...saved };
      return;
    }
    draft = { ...saved };
    draftBaseline = { ...saved };
  }

  // Delayed settings hydration and saves from another setup instance arrive
  // as a new saved profile. Clean drafts follow it; edited drafts never do.
  $: syncDraftFromSaved($settings.interview_profile, $settings.interview_check_questions);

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
    routeEdits = null;
    fieldErrors = {};
    saveError = '';
    dialogOpen = false;
  }

  // ``close: false`` keeps the dialog open (saving before a profile switch).
  // True when everything was written.
  async function saveDraft({ close = true } = {}) {
    if (saving || !draft) return false;
    const problems = validateProfile(draft, $settings.language_values || []);
    fieldErrors = Object.fromEntries(problems.map((p) => [p.field, p.error]));
    if (problems.length) {
      // Open the section that owns the first invalid field, then focus it.
      section = sectionForField(problems[0].field);
      draft = revealFormatField(draft, problems[0].field);
      await tick();
      const first = document.querySelector('[data-interview-invalid="true"]');
      first?.focus?.();
      return false;
    }
    saving = true;
    saveError = '';
    try {
      // First: stepping back from naming a format must leave nothing written.
      const formats = await formatsEditor.commitForSave();
      if (!formats) {
        section = 'prompts';
        return false;
      }
      const folderReply = await knowledgeEditor?.savePath();
      if (folderReply?.ok === false || folderReply?.stale) {
        section = 'knowledge';
        await tick();
        knowledgeEditor?.focusPath();
        return false;
      }
      // The edited providers are written by the same Save; a refused tier
      // shows its reason in the Providers section.
      const routesReply = await routesEditor?.saveRoutes();
      if (routesReply?.ok === false) {
        section = 'providers';
        return false;
      }
      const reply = await setInterviewProfile(
        {
          cv_text: draft.cv_text ?? '',
          position: draft.position ?? '',
          // The former answer-style text lives in the personal rules; a
          // style that could not be moved there on load keeps being sent.
          style: draft.style ?? '',
          style_template: draft.style_template ?? '',
          instructions: draft.instructions ?? '',
          experience_gap: gap,
          language: draft.language ?? 'auto',
          english_level: ENGLISH_LEVELS.includes(draft.english_level) ? draft.english_level : 'normal',
          answer_format: formats.key,
          full_mode: draft.full_mode,
        },
        $settings.mode === 'interview',
        formats.library,
        storedCheckQuestions(draft.check_questions),
      );
      if (reply?.ok) {
        draft = savedProfile();
        draftBaseline = { ...draft };
        showToast($t('interview.saved'), 'ok');
        if (!close) return true;
        dialogOpen = false;
        if (dialogOnly && !capturing && $settings.mode === 'interview' && $settings.interview_ghost_default !== false) {
          await setGhostMode(true);
        }
        return true;
      } else {
        // Values stay in the dialog; the backend message renders inline and
        // the session snapshot (already applied by the wrapper) keeps the
        // last saved profile intact.
        saveError = reply?.error || { key: 'error.interviewProfileInvalid', params: {} };
        return false;
      }
    } finally {
      saving = false;
    }
  }

  // Preparation profiles: the actions always concern the profile on screen.
  $: profiles = profileList($settings.interview_profiles);
  $: activeProfile = activeProfileId($settings, profiles);
  $: activeEntry = profiles.find((entry) => entry.id === activeProfile) || profiles[0];
  $: activeName = profileLabel(activeEntry, $t);
  $: profileOptions = profiles.map((entry) => ({ value: entry.id, label: profileLabel(entry, $t) }));
  let profileBusy = false;

  function hasUnsavedEdits() {
    return Boolean(draft && draftBaseline && !sameProfile(draft, draftBaseline))
      || Boolean(knowledgeEditor?.isDirty?.());
  }

  function showSaved() {
    draft = savedProfile();
    draftBaseline = { ...draft };
    fieldErrors = {};
    saveError = '';
  }

  // Unsaved edits belong to the profile on screen: Save writes them into it,
  // the middle answer drops them, Cancel stays. False means stay.
  async function settleEdits() {
    if (!hasUnsavedEdits()) return true;
    const choice = await confirmDialog({
      title: $t('interview.profiles.unsavedTitle', { name: activeName }),
      message: $t('interview.profiles.unsavedBody'),
      confirmLabel: $t('interview.save'),
      extraLabel: $t('interview.profiles.dontSave'),
      cancelLabel: $t('interview.styleNameCancel'),
    });
    if (choice === 'extra') {
      knowledgeEditor?.reset?.();
      showSaved();
      return true;
    }
    return choice === true ? saveDraft({ close: false }) : false;
  }

  async function profileAction(action, { reload = true } = {}) {
    profileBusy = true;
    try {
      const reply = await action();
      if (!reply?.ok) {
        showToast(reply?.error || { key: 'error.unexpected', params: { message: '' } }, 'error');
        return;
      }
      if (reload) {
        showSaved();
        await tick();
        knowledgeEditor?.recheck?.();
      }
    } finally {
      profileBusy = false;
    }
  }

  async function askProfileName(title, initialValue) {
    const value = await confirmDialog({
      prompt: true, title, initialValue,
      placeholder: $t('interview.profiles.nameLabel'),
      confirmLabel: $t('interview.styleNameSave'),
      cancelLabel: $t('interview.styleNameCancel'),
      maxlength: MAX_PROFILE_NAME,
    });
    return typeof value === 'string' && value.trim() ? value.trim() : '';
  }

  async function switchProfile(id) {
    if (saving || profileBusy || id === activeProfile) return;
    if (!(await settleEdits())) return;
    await profileAction(() => selectInterviewProfile(id));
  }

  async function newProfile(copyCurrent) {
    if (saving || profileBusy) return;
    if (profiles.length >= MAX_PROFILES) {
      showToast($t('error.interviewProfileLimit', { max: MAX_PROFILES }), 'error');
      return;
    }
    const name = copyCurrent
      ? await askProfileName($t('interview.profiles.copyTitle'), $t('interview.profiles.copyName', { name: activeName }))
      : await askProfileName($t('interview.profiles.newTitle'), '');
    if (!name || !(await settleEdits())) return;
    await profileAction(() => createInterviewProfile(name, copyCurrent));
  }

  async function renameProfile() {
    if (saving || profileBusy) return;
    const name = await askProfileName($t('interview.profiles.renameTitle'), activeEntry?.name || activeName);
    if (!name || name === activeEntry?.name) return;
    // Only the name changes: the draft on screen stays as it is.
    await profileAction(() => renameInterviewProfile(activeProfile, name), { reload: false });
  }

  async function deleteProfile() {
    if (saving || profileBusy || profiles.length < 2) return;
    const confirmed = await confirmDialog({
      title: $t('interview.profiles.deleteTitle', { name: activeName }),
      message: $t('interview.profiles.deleteBody'),
      confirmLabel: $t('interview.profiles.delete'),
      cancelLabel: $t('interview.styleNameCancel'),
      danger: true,
    });
    if (confirmed !== true) return;
    knowledgeEditor?.reset?.();
    await profileAction(() => deleteInterviewProfile(activeProfile));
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
    size="xxl"
    headless
    title={$t('interview.preparationTitle')}
    onClose={() => (dialogOpen = false)}
    closeDisabled={saving}
    backdropClickable={!saving}
  >
    <div class="prep-layout">
      <nav class="prep-nav" aria-label={$t('interview.preparationTitle')}>
        <h2 class="prep-title">{$t('interview.prepShortTitle')}</h2>
        <div class="profile-pick">
          <div class="profile-head">
            <span class="eyebrow profile-label" id="interview-profile-label">{$t('interview.profiles.label')}</span>
            <div class="profile-actions" role="group" aria-labelledby="interview-profile-label">
              <button class="btn btn-icon profile-action" type="button" data-profile-action="new"
                title={$t('interview.profiles.new')} aria-label={$t('interview.profiles.new')}
                disabled={saving || profileBusy} on:click={() => newProfile(false)}><Plus size={15} /></button>
              <button class="btn btn-icon profile-action" type="button" data-profile-action="copy"
                title={$t('interview.profiles.copy')} aria-label={$t('interview.profiles.copy')}
                disabled={saving || profileBusy} on:click={() => newProfile(true)}><Copy size={14} /></button>
              <button class="btn btn-icon profile-action" type="button" data-profile-action="rename"
                title={$t('interview.profiles.rename')} aria-label={$t('interview.profiles.rename')}
                disabled={saving || profileBusy} on:click={renameProfile}><Pencil size={14} /></button>
              <button class="btn btn-icon profile-action" type="button" data-profile-action="delete"
                title={$t('interview.profiles.delete')} aria-label={$t('interview.profiles.delete')}
                disabled={saving || profileBusy || profiles.length < 2} on:click={deleteProfile}><Trash2 size={14} /></button>
            </div>
          </div>
          <Dropdown
            id="interview-profile"
            value={activeProfile}
            options={profileOptions}
            disabled={saving || profileBusy}
            ariaLabel={$t('interview.profiles.label')}
            on:change={(e) => switchProfile(e.detail)}
          />
        </div>
        <div class="prep-strips" style="--nav-active: {sectionIndex}">
          {#each PREP_SECTIONS as key (key)}
            <button
              class="nav-strip"
              class:active={section === key}
              class:stacked={key === 'prompts'}
              class:action={key === 'check'}
              type="button"
              data-prep-section={key}
              aria-current={section === key ? 'page' : undefined}
              on:click={() => (section = key)}
            >
              {#if key === 'check'}
                <span class="strip-icon" aria-hidden="true"><Play size={11} /></span>
              {:else}
                <i class="lamp {lamps[key]}" aria-hidden="true"></i>
              {/if}
              <span class="eyebrow">{$t(sectionLabel(key))}</span>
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

        <section class="pane knowledge-pane" hidden={section !== 'knowledge'}>
          <InterviewKnowledge bind:this={knowledgeEditor} disabled={saving} />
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
          <!-- Below the field it does not belong to: the hint above describes
               the free-text rules, this is a separate choice. -->
          <div class="pref gap-rule">
            <h3 class="pane-title gap-title" id="interview-gap-label">{$t('interview.gap.label')}</h3>
            <div class="seg-control gap" role="group" aria-labelledby="interview-gap-label">
              {#each EXPERIENCE_GAPS as value (value)}
                <button
                  type="button"
                  aria-pressed={gap === value}
                  disabled={saving}
                  on:click={() => (draft.experience_gap = value)}
                >{$t(`interview.gap.${value}`)}</button>
              {/each}
            </div>
            <small class="hint">{$t(`interview.gap.${gap}Hint`)}</small>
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
          <GhostSettings bind:this={routesEditor} bind:edits={routeEdits} bind:routes routesOnly locked={saving} />
        </section>

        <section class="pane check-pane" hidden={section !== 'check'}>
          <!-- Earlier answers belong to the profile they were checked with. -->
          {#key activeProfile}
            <InterviewCheck profile={draft} bind:questionsText={draft.check_questions} {routes} disabled={saving} {capturing} />
          {/key}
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
      <button class="btn btn-primary prep-save" type="button" on:click={() => saveDraft()} disabled={saving}>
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
  /* Scrolls only in a window at its minimum height, where the profile list,
     the sections and the note do not fit together. */
  .prep-nav {
    display: flex; flex-direction: column; gap: 10px; min-height: 0; overflow-y: auto;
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
  /* The check is an action, not a setting: an icon in the lamp's place and a
     rule in the gap above it (the 42px row step of the plate stays intact). */
  .strip-icon { display: grid; place-items: center; width: 7px; flex: 0 0 7px; }
  .nav-strip.action::before {
    content: ''; position: absolute; left: 6px; right: 6px; top: -3px; height: 1px;
    background: var(--border);
  }
  .prep-note { margin: auto 4px 0; }
  .profile-pick {
    display: flex; flex-direction: column; gap: 4px; flex: none;
    margin-top: -6px; padding: 0 0 8px; border-bottom: 1px solid var(--border);
  }
  .profile-head { display: flex; align-items: center; justify-content: space-between; gap: 6px; min-width: 0; }
  .profile-label { margin: 0 4px; color: var(--text-dim); }
  .profile-actions { display: flex; gap: 0; }
  .profile-action { width: 26px; height: 26px; padding: 0; color: var(--text-dim); }
  /* At the window's minimum height the note gives way to the sections. */
  @media (max-height: 700px) {
    .prep-note { display: none; }
  }
  .profile-action:hover:not(:disabled) { color: var(--text); }

  .prep-content { display: flex; flex-direction: column; gap: 10px; min-width: 0; min-height: 0; padding: 20px 22px 0; }
  .pane { display: flex; flex-direction: column; gap: 10px; flex: 1; min-height: 0; }
  .pane[hidden] { display: none; }
  .cv-pane { overflow-y: auto; padding-right: 2px; }
  .knowledge-pane { overflow-y: auto; padding-right: 2px; }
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
  .gap-rule { flex: none; padding: 12px 0 14px; border-top: 1px solid var(--border); }
  .gap-title { margin: 0; }
  .seg-control.gap { display: flex; max-width: 520px; }
  .seg-control.gap button { flex: 1 1 0; min-width: 0; white-space: normal; line-height: var(--line-height-tight); }
  .check-pane { overflow-y: auto; }
  .pref-stack { display: flex; flex-direction: column; gap: 18px; max-width: 420px; }
  .pref { display: flex; flex-direction: column; gap: 7px; }
  .seg-control.english-level { display: flex; }
  .pane.providers { overflow-y: auto; padding-right: 32px; }
  .prep-error { padding: 9px 10px; font-size: var(--font-size-control); }
  .prep-save { min-width: 150px; }
</style>

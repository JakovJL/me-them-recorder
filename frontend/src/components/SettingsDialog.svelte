<script>
  import { tick } from 'svelte';
  import GhostSettings from './GhostSettings.svelte';
  import SettingsMeetSection from './SettingsMeetSection.svelte';
  import MeetingsFolderCard from './MeetingsFolderCard.svelte';
  import SourceRecordingsCard from './SourceRecordingsCard.svelte';
  import { settingsOpen, settings, updateDialogOpen, updateStatus, desiredSettingsSection, glossaryTemplates, modelsState, modelDownload } from '../lib/store.js';
  import { can } from '../lib/admission.js';
  import { call, showToast, setUiLanguage as callSetUiLanguage, applyTheme, applyThemeStyle, previewCompletionSound } from '../lib/bridge.js';
  import { confirmDialog } from '../lib/confirm.js';
import { copyText } from '../lib/clipboard.js';  import { t, msg, UI_LANGUAGES, applyLocale } from '../lib/i18n.svelte.js';
  import { mask } from '../lib/format.js';
  import GlossaryCounter from './GlossaryCounter.svelte';
  import HotkeyInput from './HotkeyInput.svelte';
  import GlossaryHubDialog from './GlossaryHubDialog.svelte';
  import Dialog from './Dialog.svelte';
  import Expandable from './Expandable.svelte';
  import SettingsAiSection from './SettingsAiSection.svelte';
  import SettingsModelsSection from './SettingsModelsSection.svelte';
  import { effectivePostStopChoice } from '../lib/transcription.js';
  import { SETTINGS_NAV, settingsNavIndex } from '../lib/settings-nav.js';
  import { credentialArgs } from '../lib/readiness.js';
  import {
    Braces,
    Check,
    ChevronDown,
    Copy,
    Eye,
    EyeOff,
    Layers3,
    Loader,
    Mail,
    MessageCircle,
    Play,
    Plug2,
    RefreshCw,
    Save,
    Trash2,
    Unplug,
    X,
  } from 'lucide-svelte';

  const recordingFormats = [
    { key: 'opus', labelKey: 'settings.recordingFormatOpus' },
    { key: 'flac', labelKey: 'settings.recordingFormatFlac' },
    { key: 'wav', labelKey: 'settings.recordingFormatWav' },
  ];
  const recordingFormatDetailKeys = {
    opus: 'settings.recordingFormatOpusDesc',
    flac: 'settings.recordingFormatFlacDesc',
    wav: 'settings.recordingFormatWavDesc',
  };
  // Visual styles offered in the Appearance section. ``studio`` is the
  // current console look; ``indigo`` restores the pre-redesign palette.
  const themeStyles = [
    { key: 'studio', labelKey: 'settings.styleStudio', descKey: 'settings.styleStudioDesc' },
    { key: 'indigo', labelKey: 'settings.styleIndigo', descKey: 'settings.styleIndigoDesc' },
  ];

  let activeSection = 'models';
  // Row index of the active section for the left menu's sliding tonal plate.
  $: navIndex = settingsNavIndex(activeSection);
  $: activeNavLabelKey = SETTINGS_NAV[navIndex].labelKey;

  // Every section opens at its top: the content column is one scroller shared
  // by all sections, so without this a section inherits the previous one's
  // offset. Runs before the {#key} re-render; showSection's anchor scroll
  // comes after the flush and still wins.
  let contentEl;
  let contentScrolled = false;
  $: resetContentScroll(activeSection);
  function resetContentScroll() {
    if (contentEl) contentEl.scrollTop = 0;
    contentScrolled = false;
  }
  function onContentScroll() {
    contentScrolled = contentEl.scrollTop > 0;
  }
  let mcpClients = [];
  let mcpManualJson = '';
  let manualJsonOpen = false;
  let mcpJsonCopied = false;
  let mcpJsonCopiedTimer;
  let mcpBusy = ''; // client id while its connect/disconnect call is in flight

  async function refreshMcp() {
    const state = await call('get_mcp_state');
    mcpClients = state?.clients || [];
    mcpManualJson = state?.manual_json || '';
  }

  async function connectMcp(client) {
    mcpBusy = client;
    try {
      const result = await call('connect_mcp_client', client);
      if (result?.ok === false) {
        showToast($msg(result.error), 'error');
        return;
      }
      showToast($t('assistants.registered'), 'ok');
      await refreshMcp();
    } finally {
      mcpBusy = '';
    }
  }

  async function disconnectMcp(client) {
    mcpBusy = client;
    try {
      const result = await call('disconnect_mcp_client', client);
      if (result?.ok === false) {
        showToast($msg(result.error), 'error');
        return;
      }
      await refreshMcp();
    } finally {
      mcpBusy = '';
    }
  }

  async function copyMcpJson() {
    await copyText(mcpManualJson);
    mcpJsonCopied = true;
    clearTimeout(mcpJsonCopiedTimer);
    mcpJsonCopiedTimer = setTimeout(() => (mcpJsonCopied = false), 2000);
    showToast($t('assistants.manualJsonCopied'), 'ok');
  }
  let groq = '';
  let hf = '';
  let openrouter = '';
  let cerebras = '';
  let groqReal = '';
  let hfReal = '';
  let openrouterReal = '';
  let cerebrasReal = '';
  let showGroq = false;
  let showHf = false;
  let showOpenrouter = false;
  let showCerebras = false;
  let busyKey = null;
  let groqStatus = null;
  let hfStatus = null;
  let openrouterStatus = null;
  let cerebrasStatus = null;
  // Custom API profile keys by profile id ({id: key}); the AI section masks
  // them and reveals one on demand, exactly like the fixed provider tokens.
  let customProfileKeys = {};

  // Recording/transcription controls lock when the backend admission table
  // refuses their action (`lib/admission.js`) and, as before, while a model
  // download or prewarm (including a Live Runtime or Nemotron quant pulled by
  // the Models tab) is under way.
  $: downloadBusy = ['running', 'prewarming'].includes($modelDownload?.state)
    || $modelsState?.live_streaming?.download?.state === 'running';
  $: captureLocked = !$can('capture_config') || downloadBusy;
  $: postStopLocked = !$can('post_stop_config') || downloadBusy;
  $: hotkeysLocked = !$can('hotkeys') || downloadBusy;

  async function copyContact(method, successKey) {
    const result = await call(method);
    if (result?.ok === false) {
      showToast(result.error, 'error');
      return;
    }
    showToast($t(successKey), 'ok');
  }

  async function load() {
    // A caller can pre-select a Settings section right before opening (the
    // sidebar's "Live settings…" link, a forced API-keys detour, or a missing
    // local model). load() resets activeSection after its first await, which
    // would clobber that selection, so capture the pending section before
    // awaiting and re-apply it after the reset below. A separate reactive
    // statement cannot do this: Svelte orders legacy effects so it would run
    // first and consume (null) the store before load() ever reads it.
    const pendingSection = $desiredSettingsSection;
    if (pendingSection) desiredSettingsSection.set(null);
    const c = await call('get_credentials');
    groqReal = (c && c.GROQ_API_KEY) || '';
    hfReal = (c && c.HF_TOKEN) || '';
    openrouterReal = (c && c.OPENROUTER_API_KEY) || '';
    customProfileKeys = (c && c.custom_profiles) || {};
    cerebrasReal = (c && c.CEREBRAS_API_KEY) || '';
    groq = '';
    hf = '';
    openrouter = '';
    cerebras = '';
    showGroq = false;
    showHf = false;
    showOpenrouter = false;
    showCerebras = false;
    await showSection(pendingSection || 'models');
    loaded = true;
  }

  async function showSection(key) {
    const anchor = SECTION_ANCHORS[key];
    activeSection = anchor ? anchor.section : key;
    // The assistants list is read when its tab is opened, not with the dialog.
    if (activeSection === 'assistants') refreshMcp();
    if (anchor) {
      await tick();
      document.getElementById(anchor.id)?.scrollIntoView({ block: 'start' });
    }
  }

  // Already open (Settings behind a dialog, or a hint inside the window):
  // a link that asks for another section switches to it. Until the first
  // load finished, load() itself consumes the request.
  let loaded = false;
  $: if (!$settingsOpen) loaded = false;
  $: if (loaded && $settingsOpen && $desiredSettingsSection) {
    const pending = $desiredSettingsSection;
    desiredSettingsSection.set(null);
    showSection(pending);
  }

  // Links that open one part of a longer tab: the sidebar's "Live settings…"
  // and the Interview card's "needs live text" both land in Speech
  // recognition, scrolled to the block they talk about.
  const SECTION_ANCHORS = {
    live: { section: 'models', id: 'settings-speech-live' },
    'live-models': { section: 'models', id: 'models-group-nemotron' },
    glossary: { section: 'models', id: 'settings-speech-glossary' },
  };

  // Re-read the stored credentials (the AI section saves and deletes provider
  // keys itself, and the keys section's status labels must stay accurate).
  async function refreshCredentials() {
    const c = await call('get_credentials');
    groqReal = (c && c.GROQ_API_KEY) || '';
    hfReal = (c && c.HF_TOKEN) || '';
    openrouterReal = (c && c.OPENROUTER_API_KEY) || '';
    customProfileKeys = (c && c.custom_profiles) || {};
    cerebrasReal = (c && c.CEREBRAS_API_KEY) || '';
  }
  $: if ($settingsOpen) load();

  // Each key card saves and verifies only its own key: the field typed in
  // is the one sent (the others go as '' = "keep the stored key"), and only
  // that card's status line changes. An empty field verifies the stored key.
  const KEY_STORE = {
    groq: () => groqReal, hf: () => hfReal,
    openrouter: () => openrouterReal, cerebras: () => cerebrasReal,
  };
  function keyField(id) {
    return String({ groq, hf, openrouter, cerebras }[id] || '').trim();
  }
  function setKeyStatus(id, value) {
    if (id === 'groq') groqStatus = value;
    else if (id === 'hf') hfStatus = value;
    else if (id === 'openrouter') openrouterStatus = value;
    else if (id === 'cerebras') cerebrasStatus = value;
  }
  function storeKey(id, value) {
    // The stored value backs the masked placeholder; the field empties so a
    // second click verifies instead of re-saving the same text.
    if (id === 'groq') { groqReal = value; groq = ''; }
    else if (id === 'hf') { hfReal = value; hf = ''; }
    else if (id === 'openrouter') { openrouterReal = value; openrouter = ''; }
    else if (id === 'cerebras') { cerebrasReal = value; cerebras = ''; }
  }
  function keyAction(id) {
    return keyField(id) ? saveKey(id) : verifyKey(id);
  }
  async function saveKey(id) {
    const value = keyField(id);
    if (busyKey || !value) return;
    busyKey = id;
    setKeyStatus(id, null);
    const r = await call('save_credentials', ...credentialArgs(id, value));
    busyKey = null;
    if (!r?.ok) {
      showToast($t('settings.saveError', { error: $msg(r?.error) }), 'error');
      return;
    }
    setKeyStatus(id, r[id] || null);
    storeKey(id, value);
    const ok = Boolean(r[id]?.ok);
    showToast(ok ? $t('settings.keysSaved') : $t('settings.keysSavedIssues'), ok ? 'ok' : 'warn');
  }
  async function verifyKey(id) {
    if (busyKey || !KEY_STORE[id]()) return;
    busyKey = id;
    setKeyStatus(id, null);
    const r = await call('verify_credentials', ...credentialArgs(id, ''));
    busyKey = null;
    setKeyStatus(id, r?.[id] || null);
  }

  async function del(name) {
    // Deleting a stored key is irreversible (the user must re-paste it), so
    // it goes through the themed confirm; the status toast only after.
    const confirmed = await confirmDialog({
      title: $t('settings.deleteApiKey'),
      message: $t('settings.confirmDeleteKey'),
      confirmLabel: $t('dialog.delete'),
      cancelLabel: $t('dialog.cancel'),
      danger: true,
    });
    if (!confirmed) return;
    const r = await call('delete_credential', name);
    if (r.ok) {
      if (name === 'GROQ_API_KEY') { groq = ''; groqReal = ''; groqStatus = null; }
      else if (name === 'HF_TOKEN') { hf = ''; hfReal = ''; hfStatus = null; }
      else if (name === 'OPENROUTER_API_KEY') { openrouter = ''; openrouterReal = ''; openrouterStatus = null; }
      else if (name === 'CEREBRAS_API_KEY') { cerebras = ''; cerebrasReal = ''; cerebrasStatus = null; }
      else { await refreshCredentials(); }
      showToast($t('settings.keyDeleted'), 'info');
    } else {
      showToast(r.error || $t('settings.saveError', { error: '' }), 'error');
    }
  }

  function revealGroq() {
    showGroq = !showGroq;
    if (showGroq && !groq && groqReal) groq = groqReal;
  }
  function revealHf() {
    showHf = !showHf;
    if (showHf && !hf && hfReal) hf = hfReal;
  }
  function revealOpenrouter() {
    showOpenrouter = !showOpenrouter;
    if (showOpenrouter && !openrouter && openrouterReal) openrouter = openrouterReal;
  }
  function revealCerebras() {
    showCerebras = !showCerebras;
    if (showCerebras && !cerebras && cerebrasReal) cerebras = cerebrasReal;
  }
  function setTheme(theme) {
    settings.update((s) => ({ ...s, theme }));
    applyTheme(theme);
    call('set_theme', theme);
  }

  function setThemeStyle(style) {
    settings.update((s) => ({ ...s, theme_style: style }));
    applyThemeStyle(style);
    call('set_theme_style', style);
  }

  function setUiLanguage(value) {
    settings.update((s) => ({ ...s, ui_language: value }));
    applyLocale(value);
    callSetUiLanguage(value);
  }

  function setAnimations(e) {
    const enabled = e.target.checked;
    settings.update((s) => ({ ...s, animations: enabled }));
    call('set_animations', enabled);
  }

  // ---- completion sounds (General) ----------------------------------------
  // The player gates on the window focus; Settings only owns the switches and
  // the level. The slider moves its local readout while dragged and persists
  // on release, so dragging never floods settings.json with writes.
  let soundVolumeInput = 0.6;
  $: soundVolumeInput = Number($settings.sound_volume ?? 0.6);

  function setSoundNotifications(e) {
    const enabled = e.target.checked;
    settings.update((s) => ({ ...s, sound_notifications: enabled }));
    call('set_sound_notifications', enabled);
  }

  function setSoundEvent(event, e) {
    const enabled = e.target.checked;
    const field = {
      summary: 'sound_summary',
      transcription: 'sound_transcription',
      qa: 'sound_qa',
    }[event];
    settings.update((s) => ({ ...s, [field]: enabled }));
    call('set_sound_event', event, enabled).then((result) => {
      if (result?.ok === false) showToast($msg(result.error), 'error');
    });
  }

  const soundVariantFields = {
    summary: 'sound_summary_variant',
    transcription: 'sound_transcription_variant',
    qa: 'sound_qa_variant',
  };

  function setSoundVariant(event, variant) {
    settings.update((s) => ({ ...s, [soundVariantFields[event]]: variant }));
    call('set_sound_variant', event, variant).then((result) => {
      if (result?.ok === false) showToast($msg(result.error), 'error');
    });
    // Picking a variant auditions it right away.
    previewCompletionSound(event, variant);
  }

  function previewSoundVolume(e) {
    soundVolumeInput = Number(e.target.value) / 100;
  }

  async function commitSoundVolume() {
    const value = soundVolumeInput;
    settings.update((s) => ({ ...s, sound_volume: value }));
    const result = await call('set_sound_volume', value);
    if (result?.ok === false) showToast($msg(result.error), 'error');
  }


  function setDeleteWav(e) {
    const checked = e.target.checked;
    settings.update((s) => ({ ...s, delete_wav_after: checked }));
    call('set_delete_wav', checked);
  }

  async function setRecordingAudioFormat(value) {
    const previous = $settings.recording_audio_format;
    if (value === previous) return;
    settings.update((s) => ({ ...s, recording_audio_format: value }));
    const result = await call('set_recording_audio_format', value);
    if (!result.ok) {
      settings.update((s) => ({ ...s, recording_audio_format: previous }));
      showToast($msg(result.error), 'error');
    }
  }

  function setAutoSaveTranscript(e) {
    const checked = e.target.checked;
    settings.update((s) => ({ ...s, auto_save_transcript: checked }));
    call('set_auto_save_transcript', checked);
  }

  function setAutoSaveSummary(e) {
    const checked = e.target.checked;
    settings.update((s) => ({ ...s, auto_save_analysis: checked }));
    call('set_auto_save_analysis', checked);
  }

  function setGlossaryAutoApply(e) {
    const checked = e.target.checked;
    settings.update((s) => ({ ...s, glossary_auto_apply: checked }));
    call('set_glossary_auto_apply', checked);
  }

  async function setGlobalHotkey(field, method, next) {
    const previous = $settings[field] || '';
    const value = String(next || '').trim().toLowerCase();
    settings.update((s) => ({ ...s, [field]: value }));
    const result = await call(method, value);
    if (!result?.ok) {
      settings.update((s) => ({ ...s, [field]: previous }));
      showToast($msg(result?.error), 'error');
      return;
    }
    settings.update((s) => ({ ...s, [field]: result.value ?? value }));
  }

  function setGlobalHotkeyStart(value) {
    return setGlobalHotkey('global_hotkey_start', 'set_global_hotkey_start', value);
  }

  function setGlobalHotkeyStop(value) {
    return setGlobalHotkey('global_hotkey_stop', 'set_global_hotkey_stop', value);
  }

  // ---- glossary ------------------------------------------------------------
  // Editing lives in the shared hub (GlossaryHubDialog); the Transcription
  // panel keeps only a summary card and the entry point.
  let glossaryHubOpen = false;

  async function setMeName(value) {
    const name = (value || '').trim();
    const previous = $settings.me_name || '';
    settings.update((s) => ({ ...s, me_name: name }));
    const result = await call('set_me_name', name);
    if (!result?.ok) {
      settings.update((s) => ({ ...s, me_name: previous }));
      return;
    }
    settings.update((s) => ({ ...s, me_name: result.me_name }));
  }

  async function setAutomaticUpdateChecks(event) {
    const enabled = event.currentTarget.checked;
    settings.update((s) => ({ ...s, automatic_update_checks: enabled }));
    const result = await call('set_automatic_update_checks', enabled);
    if (!result.ok) {
      settings.update((s) => ({ ...s, automatic_update_checks: !enabled }));
      showToast($msg(result.error), 'error');
    }
  }

  async function checkForUpdates() {
    const result = await call('check_for_updates');
    if (!result.ok) showToast($msg(result.error), 'error');
  }

  function openAvailableUpdate() {
    settingsOpen.set(false);
    updateDialogOpen.set(true);
  }

  let liveChunkInput = 30;
  $: liveChunkInput = Number($settings.live_chunk_seconds) || 30;

  // The post-Stop choice has a method-aware default ("auto"): until the user
  // picks one explicitly, the highlighted radio follows the active live
  // method — streaming keeps the quick transcript, chunked asks. On the
  // nemotron engine "auto" resolves to the offline final (no visible radio):
  // highlight nothing rather than mislabel it "keep quick"
  // (effectivePostStopChoice in lib/transcription.js mirrors the backend).
  $: effectivePostStop = effectivePostStopChoice(
    $settings.post_stop_transcription,
    $settings.live_transcription_method,
    $settings.engine,
  );

  function setPostStopTranscription(value) {
    settings.update((s) => ({ ...s, post_stop_transcription: value }));
    call('set_post_stop_transcription', value);
  }

  function setLiveChunkSeconds() {
    const value = Number(liveChunkInput);
    settings.update((s) => ({ ...s, live_chunk_seconds: value }));
    call('set_live_chunk_seconds', value);
  }

  function close() { settingsOpen.set(false); }
</script>

{#if $settingsOpen}
  <Dialog
    size="xl"
    headless
    title={$t('settings.title')}
    onClose={close}
    closeAriaLabel={$t('settings.close')}
  >
    <div class="settings-layout">
        <nav class="settings-nav" style="--nav-active: {navIndex}" aria-label={$t('sidebar.nav')}>
          {#each SETTINGS_NAV as section (section.key)}
            <button
              class="nav-strip"
              class:active={activeSection === section.key}
              on:click={() => {
                activeSection = section.key;
                if (section.key === 'assistants') refreshMcp();
              }}
              aria-current={activeSection === section.key ? 'page' : undefined}
            >
              <i class="lamp" aria-hidden="true"></i>
              <span class="nav-label">{$t(section.labelKey)}</span>
            </button>
          {/each}
        </nav>

        <div class="settings-content" bind:this={contentEl} on:scroll={onContentScroll}>
          <!-- Sticky section head: names the open section and keeps the
               floating close in its own band, so scrolled content passes
               under an opaque strip instead of under the × itself. -->
          <div class="section-head" class:scrolled={contentScrolled}>
            <h3>{$t(activeNavLabelKey)}</h3>
          </div>
          {#key activeSection}
          {#if activeSection === 'models'}
            <div class="tab-body mount-fade">
              <SettingsModelsSection
                credentials={{
                  openrouter: Boolean(openrouterReal),
                  groq: Boolean(groqReal),
                  cerebras: Boolean(cerebrasReal),
                }}
                on:goKeys={() => (activeSection = 'keys')}
                on:goAi={() => (activeSection = 'ai')}
              >
                <div class="pref-group" id="settings-speech-live">
                  <span class="eyebrow strong pref-group-label">{$t('settings.sectionLive')}</span>
                  <div class="notice" role="note">{$t('settings.livePerModelNote')}</div>
                  <div class="preference-card panel">
                    <div>
                      <strong>{$t('settings.liveInterval')}</strong>
                      <span class="hint">{$t('settings.liveIntervalDesc')}</span>
                    </div>
                    <div class="live-interval">
                      <input
                        type="range" min="5" max="120" step="5"
                        bind:value={liveChunkInput}
                        on:change={setLiveChunkSeconds}
                        aria-label={$t('settings.liveInterval')}
                        disabled={captureLocked}
                      />
                      <input
                        type="number" min="1" max="600" step="1"
                        bind:value={liveChunkInput}
                        on:change={setLiveChunkSeconds}
                        class="input live-interval-num"
                        aria-label={$t('settings.liveInterval')}
                        disabled={captureLocked}
                      />
                      <span class="live-interval-unit">{$t('summary.sec', { value: '' })}</span>
                    </div>
                    {#if Number(liveChunkInput) < 30}
                      <div class="notice warn live-quality-warning" role="note">
                        <strong>{$t('settings.liveIntervalQualityTitle')}</strong>
                        <span>{$t('settings.liveIntervalQualityWarning')}</span>
                      </div>
                    {/if}
                  </div>
                  <div class="choice-card panel" role="radiogroup" aria-label={$t('settings.postStop')}>
                    <strong>{$t('settings.postStop')}</strong>
                    <label class="check-row multi">
                      <input type="radio" checked={effectivePostStop === 'ask'} on:change={() => setPostStopTranscription('ask')} disabled={postStopLocked} />
                      <span><b>{$t('settings.postStopAsk')}</b><small class="hint">{$t('settings.postStopAskDesc')}</small></span>
                    </label>
                    <label class="check-row multi">
                      <input type="radio" checked={effectivePostStop === 'auto_improve'} on:change={() => setPostStopTranscription('auto_improve')} disabled={postStopLocked} />
                      <span><b>{$t('settings.postStopAuto')}</b><small class="hint">{$t('settings.postStopAutoDesc')}</small></span>
                    </label>
                    <label class="check-row multi">
                      <input type="radio" checked={effectivePostStop === 'keep_quick'} on:change={() => setPostStopTranscription('keep_quick')} disabled={postStopLocked} />
                      <span><b>{$t('settings.postStopKeep')}</b><small class="hint">{$t('settings.postStopKeepDesc')}</small></span>
                    </label>
                  </div>
                </div>

                <div class="pref-group" id="settings-speech-glossary">
                  <span class="eyebrow strong pref-group-label">{$t('settings.sectionGlossary')}</span>
                  <div class="preference-card panel">
                    <div>
                      <strong>{$t('settings.glossaryGlobal')}</strong>
                      <span class="hint">{$t('settings.glossaryDesc')}</span>
                    </div>
                    <GlossaryCounter entries={$settings.glossary || []} />
                    <div class="templates-manage-row">
                      <button class="btn btn-ghost" on:click={() => (glossaryHubOpen = true)}>
                        <Layers3 size={15} />{$t('glossary.manage')}
                      </button>
                      <span class="hint">
                        {$glossaryTemplates.length
                          ? $t('templates.templatesCount', { count: $glossaryTemplates.length })
                          : $t('templates.empty')}
                      </span>
                    </div>
                    <span class="hint">{$t('settings.glossaryGlobalHint')}</span>
                    <span class="hint">{$t('settings.glossaryPerMeetingHint')}</span>
                    <!-- Auto-apply is its own titled row inside the card: the
                         switch sits beside the setting it changes, not alone
                         under the hints with its meaning a paragraph away. -->
                    <div class="inline-toggle">
                      <div>
                        <strong>{$t('glossary.autoApply')}</strong>
                        <span class="hint" id="settings-glossary-auto-apply-desc">{$t('glossary.autoApplyDesc')}</span>
                      </div>
                      <label class="check-row checkbox compact">
                        <input
                          type="checkbox"
                          class="switch"
                          role="switch"
                          aria-label={$t('glossary.autoApply')}
                          aria-describedby="settings-glossary-auto-apply-desc"
                          checked={$settings.glossary_auto_apply}
                          on:change={setGlossaryAutoApply}
                        />
                      </label>
                    </div>
                  </div>
                  <GlossaryHubDialog
                    open={glossaryHubOpen}
                    onClose={() => (glossaryHubOpen = false)}
                  />
                </div>

              </SettingsModelsSection>
            </div>
          {:else if activeSection === 'ai'}
            <div class="tab-body mount-fade">
              <SettingsAiSection
                credentials={{
                  openrouter: Boolean(openrouterReal),
                  groq: Boolean(groqReal),
                  cerebras: Boolean(cerebrasReal),
                  customProfiles: customProfileKeys,
                }}
                on:goKeys={() => (activeSection = 'keys')}
                on:deleteKey={(event) => del(event.detail)}
                on:credentialsChanged={refreshCredentials}
              />
            </div>
          {:else if activeSection === 'keys'}
            <div class="tab-body mount-fade">
            <div class="pref-group">
              <span class="hint">{$t('settings.apiKeysIntro')}</span>

              <div class="key-card panel">
                <div class="key-head">
                  <div><strong>OpenRouter</strong><span class="hint">{$t('settings.openrouterDesc')}</span></div>
                  <span class="status-pill" class:ok={Boolean(openrouterReal)}>{openrouterReal ? $t('settings.saved') : $t('settings.notAdded')}</span>
                </div>
                <div class="row">
                  <input id="openrouter" class="input" type={showOpenrouter ? 'text' : 'password'} bind:value={openrouter} on:keydown={(e) => e.key === 'Enter' && keyAction('openrouter')} placeholder={openrouterReal ? mask(openrouterReal) : 'sk-or-v1-…'} />
                  <button class="btn btn-icon reveal" on:click={revealOpenrouter} aria-label={$t('settings.reveal')} title={$t('settings.reveal')}>
                    {#if showOpenrouter}<EyeOff size={16} />{:else}<Eye size={16} />{/if}
                  </button>
                  <button class="btn btn-icon danger" on:click={() => del('OPENROUTER_API_KEY')} disabled={!openrouterReal} aria-label={$t('settings.deleteApiKey')} title={$t('settings.deleteApiKey')}><Trash2 size={16} /></button>
                </div>
                {#if busyKey === 'openrouter' || openrouterStatus || openrouter.trim() || openrouterReal}
                <div class="key-foot">
                  {#if busyKey === 'openrouter'}
                    <div class="status"><span class="spin"><Loader size={14} /></span>{$t('settings.verifying')}</div>
                  {:else if openrouterStatus}
                    <div class="status" class:ok={openrouterStatus.ok} class:bad={!openrouterStatus.ok}>
                      {#if openrouterStatus.ok}<Check size={14} />{:else}<X size={14} />{/if}
                      {$msg(openrouterStatus.message)}
                    </div>
                  {/if}
                  <button
                    class="btn key-action"
                    class:btn-primary={Boolean(openrouter.trim())}
                    class:btn-ghost={!openrouter.trim()}
                    on:click={() => keyAction('openrouter')}
                    disabled={busyKey !== null || (!openrouter.trim() && !openrouterReal)}
                  >
                    {#if openrouter.trim()}<Save size={15} />{$t('settings.saveAndVerify')}{:else}{$t('settings.verifyOnly')}{/if}
                  </button>
                </div>
                {/if}
              </div>

              <div class="key-card panel">
                <div class="key-head">
                  <div><strong>Groq</strong><span class="hint">{$t('settings.groqDesc')}</span></div>
                  <span class="status-pill" class:ok={Boolean(groqReal)}>{groqReal ? $t('settings.saved') : $t('settings.notAdded')}</span>
                </div>
                <div class="row">
                  <input id="groq" class="input" type={showGroq ? 'text' : 'password'} bind:value={groq} on:keydown={(e) => e.key === 'Enter' && keyAction('groq')} placeholder={groqReal ? mask(groqReal) : 'gsk_…'} />
                  <button class="btn btn-icon reveal" on:click={revealGroq} aria-label={$t('settings.reveal')} title={$t('settings.reveal')}>
                    {#if showGroq}<EyeOff size={16} />{:else}<Eye size={16} />{/if}
                  </button>
                  <button class="btn btn-icon danger" on:click={() => del('GROQ_API_KEY')} disabled={!groqReal} aria-label={$t('settings.deleteApiKey')} title={$t('settings.deleteApiKey')}><Trash2 size={16} /></button>
                </div>
                {#if busyKey === 'groq' || groqStatus || groq.trim() || groqReal}
                <div class="key-foot">
                  {#if busyKey === 'groq'}
                    <div class="status"><span class="spin"><Loader size={14} /></span>{$t('settings.verifying')}</div>
                  {:else if groqStatus}
                    <div class="status" class:ok={groqStatus.ok} class:bad={!groqStatus.ok}>
                      {#if groqStatus.ok}<Check size={14} />{:else}<X size={14} />{/if}
                      {$msg(groqStatus.message)}
                    </div>
                  {/if}
                  <button
                    class="btn key-action"
                    class:btn-primary={Boolean(groq.trim())}
                    class:btn-ghost={!groq.trim()}
                    on:click={() => keyAction('groq')}
                    disabled={busyKey !== null || (!groq.trim() && !groqReal)}
                  >
                    {#if groq.trim()}<Save size={15} />{$t('settings.saveAndVerify')}{:else}{$t('settings.verifyOnly')}{/if}
                  </button>
                </div>
                {/if}
              </div>

              <div class="key-card panel">
                <div class="key-head">
                  <div><strong>Cerebras</strong><span class="hint">{$t('settings.cerebrasDesc')}</span></div>
                  <span class="status-pill" class:ok={Boolean(cerebrasReal)}>{cerebrasReal ? $t('settings.saved') : $t('settings.notAdded')}</span>
                </div>
                <div class="row">
                  <input id="cerebras" class="input" type={showCerebras ? 'text' : 'password'} bind:value={cerebras} on:keydown={(e) => e.key === 'Enter' && keyAction('cerebras')} placeholder={cerebrasReal ? mask(cerebrasReal) : 'csk-…'} />
                  <button class="btn btn-icon reveal" on:click={revealCerebras} aria-label={$t('settings.reveal')} title={$t('settings.reveal')}>
                    {#if showCerebras}<EyeOff size={16} />{:else}<Eye size={16} />{/if}
                  </button>
                  <button class="btn btn-icon danger" on:click={() => del('CEREBRAS_API_KEY')} disabled={!cerebrasReal} aria-label={$t('settings.deleteApiKey')} title={$t('settings.deleteApiKey')}><Trash2 size={16} /></button>
                </div>
                {#if busyKey === 'cerebras' || cerebrasStatus || cerebras.trim() || cerebrasReal}
                <div class="key-foot">
                  {#if busyKey === 'cerebras'}
                    <div class="status"><span class="spin"><Loader size={14} /></span>{$t('settings.verifying')}</div>
                  {:else if cerebrasStatus}
                    <div class="status" class:ok={cerebrasStatus.ok} class:bad={!cerebrasStatus.ok}>
                      {#if cerebrasStatus.ok}<Check size={14} />{:else}<X size={14} />{/if}
                      {$msg(cerebrasStatus.message)}
                    </div>
                  {/if}
                  <button
                    class="btn key-action"
                    class:btn-primary={Boolean(cerebras.trim())}
                    class:btn-ghost={!cerebras.trim()}
                    on:click={() => keyAction('cerebras')}
                    disabled={busyKey !== null || (!cerebras.trim() && !cerebrasReal)}
                  >
                    {#if cerebras.trim()}<Save size={15} />{$t('settings.saveAndVerify')}{:else}{$t('settings.verifyOnly')}{/if}
                  </button>
                </div>
                {/if}
              </div>

              <div class="key-card panel">
                <div class="key-head">
                  <div><strong>Hugging Face</strong><span class="hint">{$t('settings.huggingfaceDesc')}</span></div>
                  <span class="status-pill" class:ok={Boolean(hfReal)}>{hfReal ? $t('settings.saved') : $t('settings.notAdded')}</span>
                </div>
                <div class="row">
                  <input id="hf" class="input" type={showHf ? 'text' : 'password'} bind:value={hf} on:keydown={(e) => e.key === 'Enter' && keyAction('hf')} placeholder={hfReal ? mask(hfReal) : 'hf_…'} />
                  <button class="btn btn-icon reveal" on:click={revealHf} aria-label={$t('settings.reveal')} title={$t('settings.reveal')}>
                    {#if showHf}<EyeOff size={16} />{:else}<Eye size={16} />{/if}
                  </button>
                  <button class="btn btn-icon danger" on:click={() => del('HF_TOKEN')} disabled={!hfReal} aria-label={$t('settings.deleteApiKey')} title={$t('settings.deleteApiKey')}><Trash2 size={16} /></button>
                </div>
                {#if busyKey === 'hf' || hfStatus || hf.trim() || hfReal}
                <div class="key-foot">
                  {#if busyKey === 'hf'}
                    <div class="status"><span class="spin"><Loader size={14} /></span>{$t('settings.verifying')}</div>
                  {:else if hfStatus}
                    <div class="status" class:ok={hfStatus.ok} class:bad={!hfStatus.ok}>
                      {#if hfStatus.ok}<Check size={14} />{:else}<X size={14} />{/if}
                      {$msg(hfStatus.message)}
                    </div>
                  {/if}
                  <button
                    class="btn key-action"
                    class:btn-primary={Boolean(hf.trim())}
                    class:btn-ghost={!hf.trim()}
                    on:click={() => keyAction('hf')}
                    disabled={busyKey !== null || (!hf.trim() && !hfReal)}
                  >
                    {#if hf.trim()}<Save size={15} />{$t('settings.saveAndVerify')}{:else}{$t('settings.verifyOnly')}{/if}
                  </button>
                </div>
                {/if}
              </div>

            </div>
            </div>
          {:else if activeSection === 'appearance'}
            <div class="tab-body mount-fade">
            <div class="pref-group">
              <span class="eyebrow strong pref-group-label">{$t('settings.language')}</span>
              <div class="lang-grid" role="radiogroup" aria-label={$t('settings.interfaceLanguage')}>
                {#each UI_LANGUAGES as lang (lang.key)}
                  {@const active = $settings.ui_language === lang.key}
                  <button
                    class="lang-chip choice-chip"
                    class:active
                    role="radio"
                    aria-checked={active}
                    on:click={() => setUiLanguage(lang.key)}
                  >
                    <span class="lang-native">{lang.label}</span>
                    <span class="lang-check" class:show={active} aria-hidden="true"><Check size={15} strokeWidth={2.5} /></span>
                  </button>                {/each}
              </div>
            </div>

            <div class="pref-group">
              <span class="eyebrow strong pref-group-label">{$t('settings.themeStyle')}</span>
                <div class="style-grid" role="radiogroup" aria-label={$t('settings.themeStyle')}>
                  {#each themeStyles as style (style.key)}
                    {@const active = $settings.theme_style === style.key}
                    <button
                      class="style-card panel"
                      class:active
                      role="radio"
                      aria-checked={active}
                      on:click={() => setThemeStyle(style.key)}
                    >
                      <span class="style-swatch" class:studio={style.key === 'studio'} class:indigo={style.key === 'indigo'} aria-hidden="true"></span>
                      <span class="style-copy">
                        <strong>{$t(style.labelKey)}</strong>
                        <small class="hint">{$t(style.descKey)}</small>
                      </span>
                      <span class="style-check" class:show={active} aria-hidden="true"><Check size={15} strokeWidth={2.5} /></span>
                    </button>
                  {/each}
                </div>
              </div>

              <div class="pref-group">
                <span class="eyebrow strong pref-group-label">{$t('settings.sectionBrightness')}</span>
                <div class="preference-card panel">
                  <div>
                    <strong>{$t('settings.theme')}</strong>
                  </div>
                  <div class="seg-control" aria-label={$t('settings.theme')}>
                    <button class:active={$settings.theme === 'dark'} on:click={() => setTheme('dark')}>{$t('settings.dark')}</button>
                    <button class:active={$settings.theme === 'light'} on:click={() => setTheme('light')}>{$t('settings.light')}</button>
                  </div>
                </div>
              </div>

              <div class="pref-group">
                <span class="eyebrow strong pref-group-label">{$t('settings.sectionMotion')}</span>
                <div class="preference-card panel horizontal">
                  <div>
                    <strong>{$t('settings.animations')}</strong>
                    <span class="hint" id="settings-animations-desc">{$t('settings.animationsDesc')}</span>
                  </div>
                  <label class="check-row checkbox compact">
                    <input
                      type="checkbox"
                      class="switch"
                      role="switch"
                      aria-label={$t('settings.animations')}
                      aria-describedby="settings-animations-desc"
                      checked={$settings.animations !== false}
                      on:change={setAnimations}
                    />
                  </label>
                </div>
              </div>
            </div>
          {:else if activeSection === 'assistants'}
            <div class="pref-group">
              <p class="hint assistants-desc">{$t('assistants.desc')}</p>
              {#each mcpClients as client (client.id)}
                <div class="assistants-row" class:connected={client.registered}>
                  <span class="lamp" class:ok={client.registered} aria-hidden="true"></span>
                  <div class="assistants-copy">
                    <strong>{$t(`assistants.${client.id}`)}</strong>
                    <small class="hint">{client.registered ? $t('assistants.registered') : $t('assistants.notRegistered')}</small>
                  </div>
                  {#if client.registered}
                    <button class="btn btn-ghost btn-sm" disabled={mcpBusy === client.id} on:click={() => disconnectMcp(client.id)}>
                      {#if mcpBusy === client.id}<span class="spin"><Loader size={12} /></span>{:else}<Unplug size={13} />{/if}
                      {$t('assistants.disconnect')}
                    </button>
                  {:else}
                    <button class="btn btn-primary btn-sm" disabled={mcpBusy === client.id} on:click={() => connectMcp(client.id)}>
                      {#if mcpBusy === client.id}<span class="spin"><Loader size={12} /></span>{:else}<Plug2 size={13} />{/if}
                      {$t('assistants.connect')}
                    </button>
                  {/if}
                </div>
              {/each}
              <div class="assistants-row manual">
                <button
                  class="manual-toggle"
                  aria-expanded={manualJsonOpen}
                  aria-controls="manual-json-panel"
                  on:click={() => manualJsonOpen = !manualJsonOpen}
                >
                  <Braces size={13} aria-hidden="true" />
                  <span class="manual-copy">{$t('assistants.manualJson')}</span>
                  <small class="hint manual-hint">{manualJsonOpen ? $t('assistants.manualJsonHide') : $t('assistants.manualJsonShow')}</small>
                  <ChevronDown size={14} class="chev" aria-hidden="true" />
                </button>
                <Expandable open={manualJsonOpen}>
                  <div class="manual-json-panel" id="manual-json-panel">
                    {#if mcpManualJson}
                      <pre>{mcpManualJson}</pre>
                      <button class="btn btn-ghost btn-sm" on:click={copyMcpJson}>
                        {#if mcpJsonCopied}<Check size={13} />{:else}<Copy size={13} />{/if}
                        {mcpJsonCopied ? $t('assistants.manualJsonCopied') : $t('assistants.manualJsonCopy')}
                      </button>
                    {:else}
                      <span class="hint manual-empty">{$t('assistants.manualJsonEmpty')}</span>
                    {/if}
                  </div>
                </Expandable>
              </div>
            </div>
          {:else if activeSection === 'recording'}
            <div class="tab-body mount-fade">
            <div class="pref-group">
              <span class="eyebrow strong pref-group-label">{$t('settings.sectionFiles')}</span>
                <MeetingsFolderCard />
                <SourceRecordingsCard />
                <div class="preference-card panel">
                  <div>
                    <strong>{$t('settings.recordingFormat')}</strong>
                    <span class="hint">{$t('settings.recordingFormatDesc')}</span>
                  </div>
                  <div class="seg-control recording-format" aria-label={$t('settings.recordingFormat')}>
                    {#each recordingFormats as format}
                      <button
                        class:active={$settings.recording_audio_format === format.key}
                        disabled={captureLocked}
                        on:click={() => setRecordingAudioFormat(format.key)}
                      >{$t(format.labelKey)}</button>
                    {/each}
                  </div>
                  <small class="hint format-detail">
                    {$t(recordingFormatDetailKeys[$settings.recording_audio_format] || recordingFormatDetailKeys.opus)}
                  </small>
                </div>
                <div class="preference-card panel horizontal">
                  <div>
                    <strong>{$t('settings.deleteWav')}</strong>
                    <span class="hint" id="settings-delete-wav-desc">{$t('settings.deleteWavDesc')}</span>
                  </div>
                  <label class="check-row checkbox compact">
                    <input
                      type="checkbox"
                      class="switch"
                      role="switch"
                      aria-label={$t('settings.deleteWav')}
                      aria-describedby="settings-delete-wav-desc"
                      checked={$settings.delete_wav_after}
                      on:change={setDeleteWav}
                    />
                  </label>
                </div>
                <div class="preference-card panel horizontal">
                  <div>
                    <strong>{$t('settings.autoSaveTranscript')}</strong>
                    <span class="hint" id="settings-autosave-transcript-desc">{$t('settings.autoSaveTranscriptDesc')}</span>
                  </div>
                  <label class="check-row checkbox compact">
                    <input
                      type="checkbox"
                      class="switch"
                      role="switch"
                      aria-label={$t('settings.autoSaveTranscript')}
                      aria-describedby="settings-autosave-transcript-desc"
                      checked={$settings.auto_save_transcript}
                      on:change={setAutoSaveTranscript}
                    />
                  </label>
                </div>
                <div class="preference-card panel horizontal">
                  <div>
                    <strong>{$t('settings.autoSaveSummary')}</strong>
                    <span class="hint" id="settings-autosave-summary-desc">{$t('settings.autoSaveSummaryDesc')}</span>
                  </div>
                  <label class="check-row checkbox compact">
                    <input
                      type="checkbox"
                      class="switch"
                      role="switch"
                      aria-label={$t('settings.autoSaveSummary')}
                      aria-describedby="settings-autosave-summary-desc"
                      checked={$settings.auto_save_analysis}
                      on:change={setAutoSaveSummary}
                    />
                  </label>
                </div>
              </div>

              <div class="pref-group">
                <span class="eyebrow strong pref-group-label">{$t('settings.sectionSpeakers')}</span>
                <div class="preference-card panel">
                  <div>
                    <strong>{$t('settings.meNameLabel')}</strong>
                    <span class="hint">{$t('settings.meNameDesc')}</span>
                  </div>
                  <input
                    class="input text-input"
                    value={$settings.me_name || ''}
                    on:change={(e) => setMeName(e.target.value)}
                    placeholder={$t('settings.meNamePlaceholder')}
                    aria-label={$t('settings.meNameLabel')}
                    maxlength="60"
                  />
                </div>
              </div>

              <div class="pref-group">
                <span class="eyebrow strong pref-group-label">{$t('settings.sectionHotkeys')}</span>
                <label class="preference-card panel horizontal">
                  <div>
                    <strong>{$t('settings.hotkeyStart')}</strong>
                  </div>
                  <HotkeyInput
                    value={$settings.global_hotkey_start}
                    disabled={hotkeysLocked}
                    ariaLabel={$t('settings.hotkeyStart')}
                    on:change={(e) => setGlobalHotkeyStart(e.detail)}
                  />
                </label>
                <label class="preference-card panel horizontal">
                  <div>
                    <strong>{$t('settings.hotkeyStop')}</strong>
                  </div>
                  <HotkeyInput
                    value={$settings.global_hotkey_stop}
                    disabled={hotkeysLocked}
                    ariaLabel={$t('settings.hotkeyStop')}
                    on:change={(e) => setGlobalHotkeyStop(e.detail)}
                  />
                </label>
              </div>

            </div>
          {:else if activeSection === 'meet'}
            <div class="tab-body mount-fade">
              <SettingsMeetSection />
            </div>
          {:else if activeSection === 'interview'}
            <div class="tab-body mount-fade">
              <GhostSettings />
            </div>
          {:else}
            <div class="tab-body mount-fade">
              <div class="pref-group">
                <span class="eyebrow strong pref-group-label">{$t('settings.sectionNotifications')}</span>
                <div class="preference-card panel horizontal">
                  <div>
                    <strong>{$t('settings.soundNotifications')}</strong>
                    <span class="hint" id="settings-sound-notifications-desc">{$t('settings.soundNotificationsDesc')}</span>
                  </div>
                  <label class="check-row checkbox compact">
                    <input
                      type="checkbox"
                      class="switch"
                      role="switch"
                      aria-label={$t('settings.soundNotifications')}
                      aria-describedby="settings-sound-notifications-desc"
                      checked={$settings.sound_notifications !== false}
                      on:change={setSoundNotifications}
                    />
                  </label>
                </div>
                <div class="preference-card panel sound-events" class:off={$settings.sound_notifications === false}>
                  {#each [{ id: 'transcription', labelKey: 'settings.soundTranscription' }, { id: 'summary', labelKey: 'settings.soundSummary' }, { id: 'qa', labelKey: 'settings.soundQa' }] as event (event.id)}
                    {@const selectedVariant = $settings[soundVariantFields[event.id]] ?? 1}
                    <div class="sound-event-row">
                      <label class="check-row checkbox compact">
                        <input
                          type="checkbox"
                          class="switch"
                          role="switch"
                          checked={$settings[`sound_${event.id}`] !== false}
                          disabled={$settings.sound_notifications === false}
                          on:change={(e) => setSoundEvent(event.id, e)}
                        />
                        <span>{$t(event.labelKey)}</span>
                      </label>
                      <div class="sound-event-tools">
                        <button
                          type="button"
                          class="btn btn-ghost btn-icon sound-preview"
                          title={$t('settings.soundPreview')}
                          aria-label={`${$t('settings.soundPreview')}: ${$t(event.labelKey)}`}
                          on:click={() => previewCompletionSound(event.id, selectedVariant)}
                        >
                          <Play size={13} />
                        </button>
                        <div class="seg-control sound-variant" role="radiogroup" aria-label={$t('settings.soundVariant')}>
                          {#each [1, 2, 3] as variant (variant)}
                            <button
                              type="button"
                              role="radio"
                              aria-checked={selectedVariant === variant}
                              class:active={selectedVariant === variant}
                              disabled={$settings.sound_notifications === false}
                              on:click={() => setSoundVariant(event.id, variant)}
                            >{variant}</button>
                          {/each}
                        </div>
                      </div>
                    </div>
                  {/each}
                  <div class="sound-volume">
                    <span class="hint">{$t('settings.soundVolume')}</span>
                    <input
                      type="range" min="0" max="100" step="5"
                      value={Math.round(soundVolumeInput * 100)}
                      disabled={$settings.sound_notifications === false}
                      on:input={previewSoundVolume}
                      on:change={commitSoundVolume}
                      aria-label={$t('settings.soundVolume')}
                    />
                    <span class="sound-volume-value">{Math.round(soundVolumeInput * 100)}%</span>
                  </div>
                </div>
              </div>

              <div class="pref-group">
                <span class="eyebrow strong pref-group-label">{$t('settings.sectionUpdates')}</span>
                <div class="preference-card panel update-card">
                  <div>
                    <strong>{$t('settings.updates')}</strong>
                    <span class="hint">{$t('settings.updatesDesc')}</span>
                    {#if $updateStatus.state === 'up_to_date'}
                      <small class="hint update-result ok">{$t('update.upToDate')}</small>
                    {:else if $updateStatus.state === 'error'}
                      <small class="hint update-result bad">{$msg($updateStatus.error)}</small>
                    {:else if ['available', 'downloading', 'ready'].includes($updateStatus.state)}
                      <button class="btn-link update-link" on:click={openAvailableUpdate}>{$t('update.available', { version: $updateStatus.available_version })}</button>
                    {:else if $updateStatus.state === 'unsupported'}
                      <small class="hint update-result">{$t('update.installedOnly')}</small>
                    {/if}
                  </div>
                  <div class="update-actions">
                <label class="check-row checkbox compact">
                      <input type="checkbox" checked={$settings.automatic_update_checks} on:change={setAutomaticUpdateChecks} />
                      {$t('settings.updateAutomatically')}
                    </label>
                    <button class="btn btn-ghost check" on:click={checkForUpdates} disabled={['checking', 'downloading'].includes($updateStatus.state) || $updateStatus.state === 'unsupported'}>
                      {#if $updateStatus.state === 'checking'}<span class="spin"><Loader size={14} /></span>{:else}<RefreshCw size={14} />{/if}
                      {$updateStatus.state === 'checking' ? $t('update.checking') : $t('update.checkNow')}
                    </button>
                  </div>
                </div>
              </div>

              <div class="pref-group">
                <span class="eyebrow strong pref-group-label">{$t('settings.sectionSupport')}</span>
                <div class="preference-card panel contact-card">
                  <div>
                    <strong>{$t('settings.contactTitle')}</strong>
                    <span class="hint">{$t('settings.contactDesc', { name: $settings.contact?.name || '' })}</span>
                  </div>
                  <div class="contact-actions">
                    <button
                      class="contact-link"
                      on:click={() => copyContact('copy_telegram_contact', 'settings.contactTelegramCopied')}
                      title={$t('settings.contactCopyTelegram')}
                    >
                      <MessageCircle size={18} />
                      <span><strong>Telegram</strong><small class="hint">{$settings.contact?.telegram || ''}</small></span>
                      <Copy class="copy-glyph" size={14} />
                    </button>
                    <button
                      class="contact-link"
                      on:click={() => copyContact('copy_email_contact', 'settings.contactEmailCopied')}
                      title={$t('settings.contactCopyEmail')}
                    >
                      <Mail size={18} />
                      <span><strong>Email</strong><small class="hint">{$settings.contact?.email || ''}</small></span>
                      <Copy class="copy-glyph" size={14} />
                    </button>
                  </div>
                </div>
              </div>
            </div>
          {/if}
          {/key}
        </div>
    </div>
  </Dialog>
{/if}

<style>
  /* Settings key icons compose the shared .btn btn-icon recipe; only the
     dim-at-rest tone and the hover shade stay local — the danger tone and the
     disabled weight come from theme.css (.btn-icon.danger, shared disabled). */
  .btn-icon.reveal { color: var(--text-dim); }
  .btn-icon.reveal:hover:not(:disabled) { color: var(--text); background: var(--hover-strong); }

  .settings-layout { display: grid; grid-template-columns: 208px minmax(0, 1fr); flex: 1; min-height: 0; }
  /* The nav is the patch-bay strip of the console: every section is a channel
     strip — silk-screened label plus a lamp that lights when the section is
     patched (active). The patched row is one sliding accent plate (the
     language-chip treatment: accent fill, on-accent ink, soft lamp shadow) —
     same rect as a row (38px + 4px gap = 42px stride), no side strip — so the
     selection travels between bays instead of being stamped per button. */
  .settings-nav {
    position: relative;
    display: flex; flex-direction: column; gap: 4px; padding: 12px;
    background: var(--bg-elev-2); border-right: 1px solid var(--border);
    box-shadow: inset 0 1px 0 rgba(var(--track-rgb), 0.08);
  }
  .settings-nav::before {
    content: ''; position: absolute; left: 12px; right: 12px; top: 12px; height: 38px;
    border-radius: var(--radius-sm);
    background: var(--accent);
    box-shadow: 0 6px 18px rgba(var(--accent-rgb), 0.32);
    transform: translateY(calc(var(--nav-active, 0) * 42px));
    transition: transform 0.28s cubic-bezier(0.22, 0.8, 0.24, 1);
    pointer-events: none;
  }
  @media (prefers-reduced-motion: reduce) {
    .settings-nav::before { transition: none; }
  }
  :global([data-theme="light"]) .settings-nav::before { box-shadow: none; }
  .settings-nav .nav-strip {
    position: relative; z-index: 1;
    display: flex; align-items: center; gap: 10px; width: 100%;
    min-height: 38px; padding: 0 12px;
    color: var(--text-dim); background: transparent; text-align: left; border-radius: var(--radius-sm);
    transition: background var(--dur-fast) ease, color var(--dur-fast) ease;
  }
  .settings-nav .nav-strip:hover { background: var(--surface-chip); color: var(--text); }
  .settings-nav .nav-strip:active:not(.active) { background: var(--hover-pressed); color: var(--text); }
  .settings-nav .nav-strip.active,
  .settings-nav .nav-strip.active:hover { color: var(--on-accent); background: transparent; }
  /* Section names are read, not decoded: body sans in sentence case at the
     control size (the 10px tracked mono caps were the hardest text in the
     dialog to read, and the longest locales wrap them to two lines anyway).
     The lamp and the sliding plate keep the console look. The row's state
     owns the ink, so the label inherits hover/active colors. */
  .settings-nav .nav-label {
    min-width: 0; color: inherit;
    font-family: var(--font); font-size: var(--font-size-body); font-weight: var(--font-weight-medium);
    line-height: 1.2;
  }
  .settings-nav .lamp {
    transition: background var(--dur-fast) ease, box-shadow var(--dur-fast) ease;
  }
  .settings-nav .nav-strip:hover .lamp { background: var(--text-dim); }
  .settings-nav .nav-strip.active .lamp {
    background: var(--on-accent);
    opacity: 0.75;
    box-shadow: none;
  }
  /* Layout role only; the quiet entrance comes from the shared .mount-fade
     utility in theme.css (replayed via {#key activeSection}, killed by
     motion-off / prefers-reduced-motion). */
  .tab-body {
    display: flex; flex-direction: column; gap: 13px; max-width: 540px;
  }

  /* The headless close × floats 10px in from the modal's top-right corner and
     is 32px tall (zone ends at 42px). The sticky section head is 56px tall and
     opaque, with right padding past the ×, so the first line keeps clear air
     below the close (BUG-042) and scrolled rows slide under the head, never
     under the × alone. scroll-padding keeps anchor jumps below the head. */
  .settings-content { min-width: 0; overflow-y: auto; overscroll-behavior: contain; padding: 0 22px 24px; scroll-padding-top: 64px; }
  .section-head {
    position: sticky; top: 0; z-index: 2;
    display: flex; align-items: center;
    height: 56px; margin: 0 -22px 8px; padding: 0 56px 0 22px;
    background: var(--bg-elev);
    border-bottom: 1px solid transparent;
    transition: border-color var(--dur-fast) ease;
  }
  .section-head.scrolled { border-bottom-color: var(--border); }
  .section-head h3 {
    margin: 0; min-width: 0;
    font-size: var(--font-size-subheading); font-weight: 600; color: var(--text);
    overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  }
  .pref-group { display: flex; flex-direction: column; gap: 10px; }
  .pref-group + .pref-group { margin-top: 8px; }
  label { font-size: var(--font-size-control); color: var(--text-dim); }

  .row { display: flex; gap: 7px; align-items: center; }
  .row input { flex: 1; }

  .notice {
    display: flex; flex-direction: column; gap: 2px; padding: 9px 10px;
    font-size: var(--font-size-caption); line-height: 1.4;
  }

  .key-card, .preference-card { padding: 12px; }
  .preference-card > div:first-child { display: flex; flex-direction: column; gap: 2px; }
  .preference-card strong { font-size: var(--font-size-body); }

  .key-card { display: flex; flex-direction: column; gap: 9px; }
  .key-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; }
  .key-head > div { display: flex; flex-direction: column; gap: 1px; }
  .key-head strong { font-size: var(--font-size-body); }
  .row .btn-icon { flex: 0 0 34px; height: 34px; border: 1px solid var(--border); background: var(--bg-elev-2); }

  .preference-card { display: flex; flex-direction: column; gap: 12px; }
  .preference-card.horizontal { flex-direction: row; align-items: center; justify-content: space-between; gap: 20px; }
  /* The setup-again action spans the whole card: a wide inert card around a
     small button read as "dead" to clicks aimed at the row center, while
     every neighboring card (contact links, hotkey labels) is interactive
     across its full area. No dead space left to absorb real clicks. */
  .text-input { width: 100%; padding: 8px 12px; }
  .update-card { align-items: stretch; }
  .update-actions {
    display: flex; align-items: center; justify-content: space-between;
    gap: 8px 16px; flex-wrap: wrap;
  }
  .update-actions .checkbox { white-space: nowrap; }
  .update-actions .check { margin-left: auto; }
  .update-link { align-self: flex-start; margin-top: 5px; }
  .update-result { display: block; margin-top: 5px; }
  .update-result.ok { color: var(--success-text); }
  .update-result.bad { color: var(--danger-text); }
  .lang-grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(124px, 1fr));
    gap: 8px;
  }
  .lang-chip {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    min-height: 46px;
    padding: 10px 13px;
    border-radius: var(--radius-md);
    text-align: left;
  }
  .lang-native { font-size: var(--font-size-body); font-weight: var(--font-weight-medium); line-height: 1.2; }
  .lang-chip.active .lang-native { font-weight: var(--font-weight-semibold); }
  .lang-check { display: inline-flex; opacity: 0; transform: scale(0.5); transition: opacity .18s ease, transform .2s cubic-bezier(0.34, 1.56, 0.64, 1); }
  .lang-check.show { opacity: 1; transform: scale(1); }
  .style-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
    gap: 8px;
  }
  .style-card {
    display: flex;
    align-items: center;
    gap: 10px;
    min-width: 0;
    padding: 10px 12px;
    color: var(--text);
    text-align: left;
    transition: border-color var(--dur-fast) ease, background var(--dur-fast) ease, transform var(--dur-fast) ease, box-shadow var(--dur-fast) ease;
  }
  .style-card:hover { background: var(--surface-chip); border-color: var(--accent); transform: translateY(-1px); }
  .style-card:active { transform: translateY(0); }
  .style-card.active {
    border-color: var(--accent);
    background: rgba(var(--accent-rgb), 0.07);
  }
  /* Swatch preview: a fixed surface chip with the style's accent lamp. The
     colors are hardcoded brand previews, so they must not use the live CSS
     variables (which already reflect the active style). */
  .style-swatch {
    width: 40px; height: 40px; flex: 0 0 40px;
    border: 1px solid var(--border); border-radius: var(--radius-sm);
    position: relative; overflow: hidden;
  }
  .style-swatch.studio { background: #17140f; }
  .style-swatch.indigo { background: #0f1115; }
  .style-swatch::before {
    content: ''; position: absolute; left: 5px; right: 5px; top: 5px; height: 12px;
    border-radius: 3px;
  }
  .style-swatch.studio::before { background: #f2b34a; }
  .style-swatch.indigo::before { background: #6366f1; }
  .style-swatch::after {
    content: ''; position: absolute; left: 5px; right: 5px; bottom: 5px; height: 7px;
    border-radius: 3px;
  }
  .style-swatch.studio::after { background: #29241c; }
  .style-swatch.indigo::after { background: #1a1d24; }
  .style-copy { min-width: 0; flex: 1; display: flex; flex-direction: column; gap: 2px; }
  .style-copy strong { font-size: var(--font-size-body); font-weight: var(--font-weight-semibold); line-height: 1.2; }
  .style-check { display: inline-flex; opacity: 0; transform: scale(0.5); transition: opacity .18s ease, transform .2s cubic-bezier(0.34, 1.56, 0.64, 1); color: var(--accent-ink); }
  .style-check.show { opacity: 1; transform: scale(1); }
  .recording-format button { min-width: 0; }
  .contact-card { margin-top: 2px; }
  .contact-actions { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
  .contact-link {
    display: flex; align-items: center; gap: 9px; min-width: 0; padding: 9px 10px;
    color: var(--text); background: var(--bg-elev-2); border: 1px solid var(--border);
    border-radius: var(--radius-sm); text-align: left;
  }
  .contact-link:hover { color: var(--accent-ink); border-color: var(--accent); }
  .contact-link:active { background: var(--hover-quiet); }
  .contact-link > span { display: flex; min-width: 0; flex: 1; flex-direction: column; gap: 1px; }
  .contact-link :global(.copy-glyph) { flex: 0 0 auto; color: var(--text-dim); }
  .assistants-desc { margin: 0 0 10px; }
  .assistants-row {
    display: flex; align-items: center; gap: 10px; min-width: 0;
    padding: 10px 12px; margin-bottom: 8px;
    border: 1px solid var(--border); border-radius: var(--radius-md);
    background: var(--surface-subtle);
  }
  .assistants-row:last-child { margin-bottom: 0; }
  .assistants-copy { display: flex; flex-direction: column; gap: 2px; min-width: 0; flex: 1; }
  .assistants-copy strong { font-size: var(--font-size-body); font-weight: var(--font-weight-semibold); }
  /* Manual-JSON card: a toggle header (provider-accordion style) that expands
     into a JSON panel with a labeled copy action, so the action is discoverable
     and the raw JSON stays tucked away until needed. */
  .assistants-row.manual { flex-direction: column; align-items: stretch; gap: 0; padding: 6px; }
  .manual-toggle {
    display: flex; align-items: center; gap: 9px; width: 100%; padding: 7px 9px;
    background: none; border: 0; border-radius: var(--radius-sm); cursor: pointer;
    color: var(--text); font-size: var(--font-size-control); text-align: left;
  }
  .manual-toggle:hover { background: var(--hover-strong); }
  .manual-toggle:active { background: var(--hover-pressed); }
  .manual-toggle :global(svg) { flex: 0 0 auto; color: var(--text-dim); }
  /* Same as the provider rows in SettingsAiSection: the chevron is a lucide
     component, so the rule must reach it through :global or Svelte prunes it
     and the icon never turns. */
  .manual-toggle :global(svg.chev) { margin-left: auto; transition: transform var(--dur-fast) ease; }
  .manual-toggle[aria-expanded="true"] :global(svg.chev) { transform: rotate(180deg); }
  .manual-copy { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .manual-hint { flex: 0 0 auto; }
  .manual-json-panel { display: flex; flex-direction: column; gap: 9px; padding: 9px; }
  .manual-json-panel pre {
    margin: 0; padding: 9px 11px; overflow-x: auto;
    background: var(--bg-elev-2); border: 1px solid var(--border); border-radius: var(--radius-sm);
    color: var(--text); font-family: var(--font-mono); font-size: var(--font-size-caption); line-height: 1.5;
  }
  .manual-json-panel .btn { align-self: flex-end; }
  .contact-link strong { font-size: var(--font-size-control); }
  .contact-link small { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

  .checkbox.compact { flex: 0 0 auto; }
  .live-interval { display: flex; align-items: center; gap: 10px; }
  .live-interval input[type="range"] { flex: 1; }
  /* Completion sounds: the per-event switches and the volume slider dim while
     the master switch is off (they stay visible so the shape is discoverable). */
  .sound-events.off { opacity: 0.55; }
  /* The prefixed selector beats the generic `.preference-card > div:first-child`
     column rule, which would otherwise stack the first event row. */
  .preference-card.sound-events > .sound-event-row {
    display: flex; flex-direction: row; align-items: center;
    justify-content: space-between; gap: 12px; min-width: 0;
  }
  .sound-event-tools { display: flex; align-items: center; gap: 8px; flex: 0 0 auto; }
  .sound-preview { width: 28px; height: 28px; }
  .sound-variant button { min-height: 26px; padding: 3px 9px; }
  .sound-volume { display: flex; align-items: center; gap: 10px; }
  .sound-volume input[type="range"] { flex: 1; }
  .sound-volume-value {
    min-width: 38px; text-align: right; color: var(--text-dim);
    font-variant-numeric: tabular-nums;
  }
  .live-interval-num { width: 72px; height: 36px; }
  .live-interval-unit { color: var(--text-dim); font-size: var(--font-size-control); }
  .live-quality-warning { margin-top: -2px; }
  .key-foot { display: flex; align-items: center; justify-content: flex-end; gap: 10px; min-height: 30px; }
  .key-foot .status { margin-right: auto; min-width: 0; }
  .key-action { flex: 0 0 auto; padding: 6px 12px; }
  .status { display: flex; align-items: center; gap: 6px; min-height: 16px; font-size: var(--font-size-control); }
  .status.ok { color: var(--success-text); }
  .status.bad { color: var(--danger-text); }
  .spin { display: inline-flex; }

  @media (max-width: 680px) {
    .settings-layout { grid-template-columns: 1fr; grid-template-rows: auto minmax(0, 1fr); }
    /* The nav is the top row here, and the dialog's floating close sits over
       its top-right corner: the right padding keeps strips out from under it. */
    .settings-nav { flex-direction: row; overflow-x: auto; padding: 12px 44px 12px 12px; border-right: 0; border-bottom: 1px solid var(--border); }
    .settings-nav .nav-strip { justify-content: center; min-height: 36px; padding: 0 12px; flex: 0 0 auto; }
    .settings-nav::before { display: none; }
    .settings-nav .nav-strip.active,
    .settings-nav .nav-strip.active:hover { background: var(--accent); color: var(--on-accent); }
    .settings-content { padding: 0 16px 16px; }
    .section-head { height: 48px; margin: 0 -16px 4px; padding: 0 16px; }
    .preference-card.horizontal { align-items: flex-start; flex-direction: column; }
    .contact-actions { grid-template-columns: 1fr; }
  }

  button:disabled { opacity: 0.45; cursor: not-allowed; }

  .inline-toggle {
    display: flex; align-items: center; justify-content: space-between; gap: 14px;
    margin-top: 4px; padding-top: 12px; border-top: 1px solid var(--border);
  }
  .inline-toggle > div { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
  .inline-toggle > .check-row { flex: 0 0 auto; }
  .templates-manage-row {
    display: flex; align-items: center; gap: 10px; margin-top: 6px;
  }
  .choice-card { padding: 12px; display: flex; flex-direction: column; gap: 9px; }
</style>

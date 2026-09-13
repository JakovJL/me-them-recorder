<script>
  import { Copy, MoreHorizontal, Pencil, RotateCcw, Search, Sparkles, X } from 'lucide-svelte';
  import { onDestroy, tick } from 'svelte';
  import {
    transcript, analysis, analysisState, questionState, captureWarning, transcriptMode, transcriptFocus,
    transcriptDraft, transcriptQuality, transcriptionState, transcriptionWarning, settings, themName, currentMeeting,
    glossaryTemplates, glossaryAutoApplied, hasWav, modelsState, localSetup,
  } from '../lib/store.js';
  import { speakerLabel, speakerNumber } from '../lib/speaker.js';
  import { glossaryAutoApplyVisible } from '../lib/glossary.js';
  import { _hhmmss } from '../lib/format.js';
  import { buildTranscriptText } from '../lib/clipboard.js';
  import { itemTimestamp } from '../lib/meeting.js';
  import { requestAudioSeek, audioAvailable } from '../lib/audio.js';
  import { call, showToast } from '../lib/bridge.js';
  import { confirmDialog } from '../lib/confirm.js';
  import { transcribe, improveTranscript } from '../lib/recorder.js';
  import { improveOptions } from '../lib/local-models.js';
  import { t, msg } from '../lib/i18n.svelte.js';
  import Expandable from './Expandable.svelte';
  import TemplatePickerDialog from './TemplatePickerDialog.svelte';
  import ImproveTranscriptDialog from './ImproveTranscriptDialog.svelte';

  let namesOpen = false;
  let namesSaving = false;
  let namesStem = '';
  let speakerNameDrafts = {};
  let search = '';
  let highlighted = '';
  let highlightTimer;

  // Glossary template post-apply: the "Apply template" action opens a modal
  // listing the stored templates; choosing one previews the deterministic
  // rewrites (preview_only), confirms, and applies (the backend emits
  // ``done``, which marks the transcript unsaved and refreshes the view). A
  // one-level undo restores the backend snapshot.
  let templatePickerOpen = false;
  let templateUndo = false;
  let improveOpen = false;
  // The "Quick transcript is ready" notice behaves like a notification: it
  // auto-dismisses after a few seconds (or on the first transcript scroll or
  // the manual ×), while the persistent "Improve" action stays in the head row
  // so the capability is never lost. While an improvement runs, the same strip
  // switches to progress + Cancel and never auto-hides.
  let quickDismissed = false;
  let quickTimer;
  // The final (offline-decode) provenance card is a decision surface like the
  // nemotron quick notice: dismissed only explicitly, never on a timer.
  let finalDismissed = false;
  let moreOpen = false;

  $: quickReady = $transcriptQuality === 'quick' && $transcriptionState !== 'running';
  $: quickImproving = $transcriptQuality === 'quick' && $transcriptionState === 'running';
  // Nemotron provenance: its quick draft can still be upgraded by a fast
  // offline full-file decode (``transcribe_last`` re-runs the saved sources
  // through the settings engine), so the quick notice carries that action
  // and — being a decision, not just a notification — does not auto-dismiss.
  $: nemotronEngine = $settings.engine === 'nemotron';
  $: finalReady = $transcriptQuality === 'final';
  $: {
    if (quickReady && !nemotronEngine) {
      clearTimeout(quickTimer);
      quickTimer = setTimeout(() => { quickDismissed = true; }, 8000);
    } else {
      clearTimeout(quickTimer);
    }
    // Any non-quick quality (a fresh recording, an improved final transcript)
    // resets the dismissal so the next quick transcript notifies again.
    if ($transcriptQuality !== 'quick') quickDismissed = false;
    // Likewise, leaving the final tier (a new recording or an Improve pass
    // committing) re-arms the offline-decode provenance card.
    if ($transcriptQuality !== 'final') finalDismissed = false;
  }
  $: transcriptBusy = $transcript.length === 0
    || $transcriptDraft
    || $transcriptionState === 'running'
    || $analysisState === 'running'
    || $questionState === 'running';
  // Reprocessing (Improve) re-runs the final engine on the saved source audio
  // — the same underlying pass the removed "Re-transcribe" offered, with the
  // glossary/template and diarization choices in the Improve dialog. It is a
  // first-class action and stays visible in the head row whenever there is
  // something to improve; it needs the source audio still on disk (the
  // recordings/ copies load_meeting restores into ``has_wav``) — without it
  // only the deterministic post pass (Apply template) is offered.
  $: improveVisible = $hasWav && $transcript.length > 0;
  // Glossary auto-apply card: a deterministic post pass rewrote variants
  // after the last commit. Visible while the same meeting is open and no
  // pass is running; Undo reuses the template-apply undo bridge call.
  $: autoApplyCard = $glossaryAutoApplied;
  $: autoApplyVisible = glossaryAutoApplyVisible(autoApplyCard, {
    stem: $currentMeeting?.stem || '',
    running: $transcriptionState === 'running',
  });
  // Groq final ASR can still use the local pyannote pass, so availability comes
  // from the backend's exact runtime/device/model check rather than engine type.
  $: diarizationAvailable = Boolean($modelsState.diarization_available);
  // One-off improve engines for the Improve dialog: every downloaded Whisper
  // model, every downloaded Nemotron quant, and Groq when its key is saved
  // (the localSetup plan reports the key).
  $: improveChoices = improveOptions(
    $modelsState.models,
    $modelsState.live_streaming?.models || [],
    Boolean($localSetup.has_groq_key),
  );

  async function onImproveSubmit(options) {
    const result = await improveTranscript(options);
    if (!result?.ok) {
      showToast($msg(result?.error), 'error');
      return;
    }
    improveOpen = false;
    showToast($t('improve.started'), 'info');
  }

  async function cancelImprovement() {
    const result = await call('cancel_transcription');
    if (!result?.ok) showToast($msg(result?.error), 'error');
  }

  function openTemplatePicker() {
    templatePickerOpen = true;
  }

  // The dialog reports the picked template; apply the deterministic post pass
  // (preview → confirm → apply).
  function onTemplateSelect(template) {
    templatePickerOpen = false;
    applyTemplateToTranscript(template.name);
  }

  function truncate(text, max = 40) {
    const value = String(text ?? '');
    return value.length > max ? `${value.slice(0, max)}…` : value;
  }

  // Build the confirm message: a localized summary plus up to four examples
  // of concrete rewrites (old spelling → canonical, ×count).
  function templatePreviewSummary(preview) {
    const counts = new Map();
    for (const change of preview.changes || []) {
      const key = `${change.old}\u0000${change.new}`;
      counts.set(key, (counts.get(key) || 0) + change.count);
    }
    const examples = [...counts.entries()]
      .slice(0, 4)
      .map(([key, count]) => {
        const [oldText, newText] = key.split('\u0000');
        return `“${truncate(oldText)}” → “${truncate(newText)}” ×${count}`;
      });
    const lines = [$t('transcript.templatePreview', {
      count: preview.applied,
      segments: (preview.changes || []).length,
    })];
    if (examples.length) lines.push(examples.join('\n'));
    return lines.join('\n');
  }

  async function applyTemplateToTranscript(name) {
    const preview = await call('apply_template_to_transcript', name, true);
    if (!preview?.ok) {
      showToast($msg(preview.error), 'error');
      return;
    }
    if (!preview.applied) {
      showToast($t('transcript.templateNoChanges'), 'info');
      return;
    }
    const confirmed = await confirmDialog({
      title: $t('transcript.templateApplyTitle'),
      message: templatePreviewSummary(preview),
      confirmLabel: $t('transcript.templateApply'),
      cancelLabel: $t('dialog.cancel'),
    });
    if (!confirmed) return;
    const result = await call('apply_template_to_transcript', name, false);
    if (!result?.ok) {
      showToast($msg(result.error), 'error');
      return;
    }
    templateUndo = true;
    showToast($t('transcript.templateApplied', { count: result.applied }), 'ok');
  }

  async function undoTemplateApply() {
    const result = await call('undo_template_apply');
    if (!result?.ok) {
      showToast($msg(result.error), 'error');
      return;
    }
    if (!result.undone) {
      templateUndo = false;
      // A stale card (the backend buffer was already replaced) must not
      // survive a failed undo: its count no longer describes the text.
      glossaryAutoApplied.set(null);
      showToast($t('transcript.templateUndoNone'), 'info');
      return;
    }
    templateUndo = false;
    glossaryAutoApplied.set(null);
    showToast($t('transcript.templateUndone'), 'ok');
  }

  $: query = search.trim().toLocaleLowerCase();
  $: filtered = query
    ? $transcript.filter((segment) => (
      `${displaySpeaker(segment)} ${segment.speaker || ''} ${segment.text || ''} ${_hhmmss(segment.start)}`
        .toLocaleLowerCase()
        .includes(query)
    ))
    : $transcript;
  $: if ($transcriptFocus) revealTimestamp($transcriptFocus);
  $: speakerGroups = collectSpeakerGroups($transcript);
  $: canNameSpeakers = speakerGroups.length > 0;
  $: if (
    namesOpen
    && ($transcript.length === 0 || namesStem !== ($currentMeeting?.stem || ''))
  ) namesOpen = false;

  // --- Inline Decision/Task Highlights -----------------------------------
  // Match transcript segments to analysis items by exact HH:MM:SS string,
  // the same key the rest of the cross-view navigation already uses.
  $: decisionTimestamps = new Set(
    ($analysis?.decisions || [])
      .map((item) => itemTimestamp(item))
      .filter(Boolean),
  );
  $: taskTimestamps = new Set(
    ($analysis?.tasks || [])
      .map((item) => itemTimestamp(item))
      .filter(Boolean),
  );

  function lineAnnotation(segment) {
    const ts = _hhmmss(segment.start);
    if (decisionTimestamps.has(ts)) return 'decision';
    if (taskTimestamps.has(ts)) return 'task';
    return '';
  }

  onDestroy(() => { clearTimeout(highlightTimer); clearTimeout(quickTimer); });

  function speakerClass(speaker) {
    return speaker === 'me' ? 'me' : speaker === 'them' ? 'them' : 'unknown';
  }

  function displaySpeaker(segment) {
    const number = speakerNumber(segment?.speaker_id);
    const detectedLabel = number
      ? $t('transcript.defaultSpeaker', { number })
      : '';
    return speakerLabel(
      segment,
      $settings.me_name,
      $themName,
      detectedLabel,
    );
  }

  function collectSpeakerGroups(segments) {
    const groups = new Map();
    for (const segment of segments) {
      if (!segment.speaker_id) continue;
      if (!groups.has(segment.speaker_id)) {
        groups.set(segment.speaker_id, {
          id: segment.speaker_id,
          number: speakerNumber(segment.speaker_id) || groups.size + 1,
          name: segment.speaker_name || '',
          sample: segment.text || '',
        });
      } else if (!groups.get(segment.speaker_id).name && segment.speaker_name) {
        groups.get(segment.speaker_id).name = segment.speaker_name;
      }
    }
    return [...groups.values()];
  }

  async function revealTimestamp(timestamp) {
    transcriptFocus.set(null);
    search = '';
    await tick();
    const target = Array.from(document.querySelectorAll('[data-transcript-timestamp]'))
      .find((node) => node.dataset.transcriptTimestamp === timestamp);
    if (!target) return;
    target.scrollIntoView({ behavior: 'smooth', block: 'center' });
    highlighted = timestamp;
    clearTimeout(highlightTimer);
    highlightTimer = setTimeout(() => (highlighted = ''), 2600);
  }

  async function copyTranscript() {
    if ($transcript.length === 0) return;
    const text = buildTranscriptText($transcript, {
      withTimestamp: true,
      meName: $settings.me_name,
      themName: $themName,
      labelFor: displaySpeaker,
    });
    try {
      const result = await call('copy_transcript', text);
      showToast(
        result?.ok
          ? $t('transcript.copied')
          : $t('transcript.copyFailed', {
            error: $msg(result?.error, 'recorder.unknownError'),
          }),
        result?.ok ? 'info' : 'error',
      );
    } catch (error) {
      showToast($t('transcript.copyError', { error }), 'error');
    }
  }

  function openSpeakerNames() {
    namesStem = $currentMeeting?.stem || '';
    speakerNameDrafts = Object.fromEntries(
      speakerGroups.map((speaker) => [speaker.id, speaker.name]),
    );
    namesOpen = true;
  }

  async function applySpeakerNames() {
    if (namesSaving) return;
    namesSaving = true;
    try {
      const result = await call('set_speaker_names', speakerNameDrafts);
      if (!result?.ok) {
        showToast($msg(result?.error, 'recorder.unknownError'), 'error');
        return;
      }
      if (Array.isArray(result.segments)) transcript.set(result.segments);
      namesOpen = false;
      showToast($t('transcript.speakerNamesSaved'), 'ok');
    } catch (error) {
      showToast(
        $t('transcript.speakerNamesFailed', { error: error?.message || error }),
        'error',
      );
    } finally {
      namesSaving = false;
    }
  }
</script>

<section class="transcript-view">
  <!-- One head row: search grows, the primary Copy + an overflow menu absorb
       the secondary actions, so nothing ever wraps into a ragged second line. -->
  <div class="head-row">
    <label class="search focus-halo">
      <Search size={15} />
      <input bind:value={search} placeholder={$t('transcript.searchPlaceholder')} aria-label={$t('transcript.searchAria')} />
      {#if query}<span>{$t('transcript.ofCount', { found: filtered.length, total: $transcript.length })}</span>{/if}
    </label>
    <div class="head-actions">
      {#if improveVisible}
        <button
          class="btn btn-ghost improve"
          on:click={() => (improveOpen = true)}
          disabled={transcriptBusy}
          title={transcriptBusy ? undefined : $t('improve.subtitle')}
        >
          <Sparkles size={15} />{$t('quick.improve')}
        </button>
      {/if}
      <button class="btn btn-primary" on:click={copyTranscript} disabled={$transcript.length === 0}><Copy size={15} />{$t('transcript.copy')}</button>
      <div class="more">
        <button
          class="btn btn-ghost btn-icon"
          on:click={() => (moreOpen = !moreOpen)}
          aria-label={$t('transcript.more')}
          title={$t('transcript.more')}
          aria-haspopup="menu"
          aria-expanded={moreOpen}
        ><MoreHorizontal size={17} /></button>
        {#if moreOpen}
          <button class="menu-backdrop" aria-hidden="true" tabindex="-1" on:click={() => (moreOpen = false)}></button>
          <div class="more-menu panel" role="menu" aria-label={$t('transcript.more')}>
            <button
              class="more-item"
              role="menuitem"
              on:click={() => { moreOpen = false; openTemplatePicker(); }}
              disabled={transcriptBusy}
            ><Sparkles size={15} />{$t('transcript.templateApply')}</button>
            {#if templateUndo}
              <button class="more-item" role="menuitem" on:click={() => { moreOpen = false; undoTemplateApply(); }}><RotateCcw size={15} />{$t('transcript.templateUndo')}</button>
            {/if}
            {#if canNameSpeakers}
              <button
                class="more-item"
                role="menuitem"
                on:click={() => { moreOpen = false; openSpeakerNames(); }}
                disabled={$transcriptDraft || $transcriptionState === 'running'}
              ><Pencil size={15} />{$t('transcript.speakerNames')}</button>
            {/if}
          </div>
        {/if}
      </div>
    </div>
  </div>

  <Expandable open={namesOpen}>
    <div class="speaker-names panel" role="group" aria-label={$t('transcript.speakerNames')}>
      <div class="speaker-names-head">
        <strong>{$t('transcript.speakerNames')}</strong>
        <span>{$t('transcript.speakerNamesHint')}</span>
        {#if speakerGroups.length === 1}
          <span class="single-speaker-warning">{$t('transcript.singleSpeakerHint')}</span>
        {/if}
      </div>
      <div class="speaker-name-fields">
        {#each speakerGroups as speaker}
          <label>
            <span>{$t('transcript.defaultSpeaker', { number: speaker.number })}</span>
            <input
              class="input"
              bind:value={speakerNameDrafts[speaker.id]}
              placeholder={$t('transcript.defaultSpeaker', { number: speaker.number })}
              maxlength="60"
            />
            <small>{speaker.sample}</small>
          </label>
        {/each}
      </div>
      <div class="speaker-name-actions">
        <button class="btn btn-ghost" on:click={() => (namesOpen = false)} disabled={namesSaving}>
          {$t('import.cancel')}
        </button>
        <button class="btn btn-primary" on:click={applySpeakerNames} disabled={namesSaving}>
          {$t('transcript.applySpeakerNames')}
        </button>
      </div>
    </div>
  </Expandable>

  <Expandable open={!!$captureWarning}>
    {#if $captureWarning}<div class="capture-warning notice danger" role="alert">{$msg($captureWarning)}</div>{/if}
  </Expandable>
  <Expandable open={!!$transcriptionWarning}>
    {#if $transcriptionWarning}<div class="transcription-warning notice warn" role="alert">{$msg($transcriptionWarning)}</div>{/if}
  </Expandable>
  <Expandable open={!!$transcriptDraft}>
    <!-- One draft indicator only: the notice below already says the transcript
         is a draft and explains what is happening (finalizing vs. failed). The
         former separate "Draft" badge duplicated that message. -->
    {#if $transcriptDraft}
    <div class="draft-notice notice" class:accent={$transcriptionState !== 'error'} class:danger={$transcriptionState === 'error'} role="status">
      <strong>{$t($transcriptionState === 'running' ? 'transcript.draftFinalizingTitle' : 'transcript.draftFailedTitle')}</strong>
      <span>{$t($transcriptionState === 'running' ? 'transcript.draftFinalizingDesc' : 'transcript.draftFailedDesc')}</span>
    </div>
    {/if}
  </Expandable>

  <!-- The quick notice is transient: ready shows once and auto-dismisses
       (timer / first scroll / ×), leaving the Improve action in the head row;
       improving is live progress and stays until the replacement ASR ends.
       On the Nemotron engine the notice instead carries the offline-decode
       decision, so it never auto-dismisses (manual × only). -->
  <Expandable open={quickReady && !quickDismissed}>
    {#if quickReady && !quickDismissed}
      <div class="quick-notice notice accent" role="status">
        <div class="quick-copy">
          <strong>{$t('quick.title')}</strong>
          <span>{$t('quick.desc')}</span>
          {#if !$hasWav}<small>{$t('quick.noSource')}</small>{/if}
          {#if $transcriptMode === 'online'}<small>{$t('quick.remoteCombined')}</small>{/if}
        </div>
        <!-- The offline decode re-runs the saved sources through the settings
             engine (``transcribe_last``); it needs the retained audio, so the
             action only appears while the sources still exist. -->
        {#if nemotronEngine && $hasWav}
          <button class="btn btn-primary btn-sm" on:click={() => transcribe()}>
            {$t('quick.runFinal')}
          </button>
        {/if}
        <!-- Improve lives in the head row above, so the notification itself
             stays informational: text + dismiss only. -->
        <button
          class="btn btn-ghost btn-icon"
          on:click={() => (quickDismissed = true)}
          aria-label={$t('dialog.cancel')}
          title={$t('dialog.cancel')}
        ><X size={15} /></button>
      </div>
    {/if}
  </Expandable>
  <Expandable open={quickImproving}>
    {#if quickImproving}
      <div class="quick-notice notice accent" role="status">
        <div class="quick-copy">
          <strong>{$t('quick.improvingTitle')}</strong>
          <span>{$t('quick.improvingDesc')}</span>
        </div>
        <button class="btn btn-ghost" on:click={cancelImprovement}>{$t('quick.cancel')}</button>
      </div>
    {/if}
  </Expandable>

  <!-- The glossary auto-apply card: the deterministic post pass rewrote
       spelling variants after the last commit (the backend applies before
       the disk write, so this card, the workspace, and the saved files
       always agree). A no-op never emits, so nothing appears. The × just
       hides the card locally; Undo restores the pre-apply text. -->
  <Expandable open={autoApplyVisible}>
    {#if autoApplyVisible && autoApplyCard}
      <div class="quick-notice notice accent" role="status">
        <div class="quick-copy">
          <strong>{$t('glossary.autoAppliedTitle', { count: autoApplyCard.applied })}</strong>
          <span>{autoApplyCard.stats.map((entry) => `“${entry.term}” ×${entry.count}`).join(', ')}</span>
          <small>{$t('glossary.autoAppliedHint')}</small>
        </div>
        <button class="btn btn-ghost" on:click={undoTemplateApply}>
          <RotateCcw size={15} />{$t('transcript.templateUndo')}
        </button>
        <button
          class="btn btn-ghost btn-icon"
          on:click={() => glossaryAutoApplied.set(null)}
          aria-label={$t('dialog.cancel')}
          title={$t('dialog.cancel')}
        ><X size={15} /></button>
      </div>
    {/if}
  </Expandable>

  <!-- The offline-decode provenance card: the Nemotron final is an honest
       middle tier — a fast full-file decode, better than the live quick
       draft, still short of a glossary Improve — so the copy names exactly
       what produced the text and hands off to the same Improve flow. It sits
       between the quick notice and the (head-row-only) improved state, and
       dismisses only explicitly (×), like the decision cards above. -->
  <Expandable open={finalReady && !finalDismissed}>
    {#if finalReady && !finalDismissed}
      <div class="quick-notice final-notice notice success" role="status">
        <div class="quick-copy">
          <strong>{$t('final.title')}</strong>
          <span>{$t('final.desc')}</span>
        </div>
        {#if improveVisible}
          <button
            class="btn btn-ghost improve"
            on:click={() => (improveOpen = true)}
            disabled={transcriptBusy}
            title={transcriptBusy ? undefined : $t('improve.subtitle')}
          >
            <Sparkles size={15} />{$t('quick.improve')}
          </button>
        {/if}
        <button
          class="btn btn-ghost btn-icon"
          on:click={() => (finalDismissed = true)}
          aria-label={$t('dialog.cancel')}
          title={$t('dialog.cancel')}
        ><X size={15} /></button>
      </div>
    {/if}
  </Expandable>

  <div class="transcript-body" on:scroll={() => { if (quickReady && !nemotronEngine) quickDismissed = true; }}>
    {#each filtered as segment}
      <article
        class="line {speakerClass(segment.speaker)}"
        class:highlighted={highlighted === _hhmmss(segment.start)}
        class:decision={lineAnnotation(segment) === 'decision'}
        class:task={lineAnnotation(segment) === 'task'}
        data-transcript-timestamp={_hhmmss(segment.start)}
      >
        <span
          class="timestamp"
          class:seekable={$audioAvailable}
          on:dblclick={() => { if ($audioAvailable) requestAudioSeek(segment.start); }}
          title={$audioAvailable ? $t('transcript.playFromHere') : undefined}
        >[{_hhmmss(segment.start)}]</span>
        <span class="speaker">{displaySpeaker(segment)}:</span>
        <span class="text">{segment.text}</span>
      </article>
    {:else}
      <div class="empty">{query ? $t('transcript.emptySearch') : $t('transcript.empty')}</div>
    {/each}
  </div>

  <TemplatePickerDialog
    open={templatePickerOpen}
    title={$t('transcript.templateApplyTitle')}
    subtitle={$t('transcript.templateChoose')}
    templates={$glossaryTemplates}
    onSelect={onTemplateSelect}
    onClose={() => (templatePickerOpen = false)}
  />
  <ImproveTranscriptDialog
    open={improveOpen}
    engine={$settings.engine}
    model={$settings.model}
    language={$settings.language}
    mode={$transcriptMode || $settings.mode}
    templates={$glossaryTemplates}
    {improveChoices}
    {diarizationAvailable}
    onImprove={onImproveSubmit}
    onClose={() => (improveOpen = false)}
  />
</section>

<style>
  .transcript-view { flex: 1; min-width: 0; min-height: 0; padding: 18px; display: flex; flex-direction: column; }
  .head-row { margin: 0 0 12px; display: flex; align-items: center; gap: 10px; }
  .head-actions { margin-left: auto; display: flex; align-items: center; gap: 7px; flex-shrink: 0; }
  .head-actions .improve { color: var(--accent-ink); }
  .more { position: relative; }
  .menu-backdrop { position: fixed; inset: 0; z-index: 60; border: none; background: transparent; cursor: default; }
  .more-menu {
    position: absolute; top: calc(100% + 6px); right: 0; z-index: 61;
    min-width: 230px; padding: 5px; display: flex; flex-direction: column; gap: 2px;
    box-shadow: var(--shadow);
  }
  .more-item {
    display: flex; align-items: center; gap: 9px; padding: 8px 10px;
    border: none; border-radius: var(--radius-sm); background: transparent;
    color: var(--text); font-size: var(--font-size-control); text-align: left; cursor: pointer;
  }
  .more-item:hover:not(:disabled) { background: var(--surface-subtle); }
  .more-item:disabled { opacity: 0.5; cursor: not-allowed; }
  .speaker-names { margin-top: 12px; padding: 12px; display: flex; flex-direction: column; gap: 10px; }
  .speaker-names-head { display: flex; flex-direction: column; gap: 2px; }
  .speaker-names-head strong { font-size: var(--font-size-body); }
  .speaker-names-head span { color: var(--text-dim); font-size: var(--font-size-caption); }
  .speaker-names-head .single-speaker-warning { color: var(--warn-fg, #f59e0b); }
  .speaker-name-fields { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 9px; }
  .speaker-name-fields label { display: flex; flex-direction: column; gap: 5px; color: var(--text-dim); font-size: var(--font-size-caption); }
  .speaker-name-fields small { overflow: hidden; color: var(--text-dim); text-overflow: ellipsis; white-space: nowrap; }
  .speaker-name-actions { display: flex; justify-content: flex-end; gap: 7px; }
  .capture-warning { margin-top: 12px; padding: 9px 11px; font-size: var(--font-size-control); }
  .transcription-warning { margin-top: 12px; padding: 9px 11px; font-size: var(--font-size-control); }
  .draft-notice { margin-top: 12px; padding: 10px 12px; display: flex; flex-direction: column; gap: 3px; font-size: var(--font-size-control); }
  .draft-notice span { color: var(--text-dim); }
  .quick-notice { margin-top: 12px; padding: 10px 12px; display: flex; align-items: center; justify-content: space-between; gap: 12px; }
  .quick-copy { min-width: 0; display: flex; flex-direction: column; gap: 3px; }
  .quick-copy span, .quick-copy small { color: var(--text-dim); font-size: var(--font-size-caption); }
  .quick-copy small { color: var(--warning-text); }
  .search { flex: 1; min-width: 0; max-width: 460px; height: 36px; padding: 0 10px; display: flex; align-items: center; gap: 8px; border: 1px solid var(--border); border-radius: var(--radius-sm); background: var(--bg-elev-2); color: var(--text-dim); }
  .search input { min-width: 0; flex: 1; border: none; outline: none; background: transparent; color: var(--text); font: inherit; font-size: var(--font-size-control); }
  .search span { font-size: var(--font-size-caption); white-space: nowrap; }

  .transcript-body { flex: 1; min-width: 0; min-height: 0; overflow-y: auto; padding-right: 7px; display: flex; flex-direction: column; gap: 5px; -webkit-user-select: text; -moz-user-select: text; user-select: text; cursor: text; }
  .line { padding: 7px 9px; display: grid; grid-template-columns: 72px max-content 1fr; gap: 7px; border-radius: var(--radius-sm); font-size: var(--font-size-body); line-height: var(--line-height-body); transition: background 0.2s, box-shadow 0.2s; }
  .line:hover { background: var(--surface-subtle); }
  .line.highlighted { background: rgba(var(--accent-rgb), 0.18); box-shadow: inset 3px 0 var(--accent) !important; }
  .line.decision { box-shadow: inset 3px 0 var(--decision-color); background: color-mix(in srgb, var(--decision-color) 7%, transparent); }
  .line.task { box-shadow: inset 3px 0 var(--task-color); background: color-mix(in srgb, var(--task-color) 7%, transparent); }
  .timestamp { color: var(--text-dim); font-variant-numeric: tabular-nums; }
  .timestamp.seekable { cursor: pointer; }
  .timestamp.seekable:hover { color: var(--accent-ink); }
  .speaker { font-weight: var(--font-weight-semibold); }
  .me .speaker { color: var(--me-color); }
  .them .speaker { color: var(--them-color); }
  .text { min-width: 0; overflow-wrap: anywhere; }
  .empty { margin: auto; color: var(--text-dim); font-size: var(--font-size-body); }
  @media (max-width: 980px) {
    .line { grid-template-columns: 72px max-content 1fr; }
  }
  @media (max-width: 640px) {
    .speaker-name-fields { grid-template-columns: 1fr; }
  }
  @media (prefers-reduced-motion: reduce) {
    .line { transition: none; }
  }
</style>

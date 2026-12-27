<script>
  import { ArrowDown, MoreHorizontal, X } from 'lucide-svelte';
  import { onDestroy, onMount, tick } from 'svelte';
  import {
    transcript, analysis, captureWarning, transcriptMode, transcriptFocus,
    transcriptDraft, transcriptQuality, transcriptionState, transcriptionWarning, settings, themName, currentMeeting,
    meetings, deferredPasses,
    glossaryTemplates, glossaryAutoApplied, hasWav, modelsState, localSetup,
    recState, transcriptionStage, transcriptionProgress, view, meetingTab, workspaceSplit,
  } from '../lib/store.js';
  import { speakerLabel, speakerNumber } from '../lib/speaker.js';
  import { glossaryAutoApplyVisible } from '../lib/glossary.js';
  import { _hhmmss, localeLower } from '../lib/format.js';
  import { buildTranscriptText } from '../lib/clipboard.js';
  import { closestTimestampIndex } from '../lib/meeting.js';
  import {
    requestAudioSeek, audioAvailable, playbackPosition, playbackPlaying, formatPlaybackTime,
  } from '../lib/audio.js';
  import { analysisMarks, buildTranscriptFlow, segmentAt } from '../lib/transcript-turns.js';
  import { participationColor } from '../lib/talktime.js';
  import { call, showToast } from '../lib/bridge.js';
  import { can } from '../lib/admission.js';
  import { confirmDialog } from '../lib/confirm.js';
  import { transcribe, improveTranscript } from '../lib/recorder.js';
  import { improveOptions } from '../lib/local-models.js';
  import { t, msg, locale } from '../lib/i18n.svelte.js';
  import Expandable from './Expandable.svelte';
  import TemplatePickerDialog from './TemplatePickerDialog.svelte';
  import ImproveTranscriptDialog from './ImproveTranscriptDialog.svelte';
  import { floatingPopup } from '../lib/popup.js';
  import TranscriptionProgress from './TranscriptionProgress.svelte';
  import { transcriptionSession, postTranscriptionRunning } from '../lib/transcription-presentation.js';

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
  // ``done`` after saving the spelling edit and retaining derived results).
  // One-level Undo also persists restored text when the meeting was saved.
  let templatePickerOpen = false;
  let templateUndo = false;
  let improveOpen = false;
  // The "Quick transcript is ready" notice behaves like a notification: it
  // auto-dismisses after a few seconds (or on the first transcript scroll or
  // the manual ×), while the persistent "Improve" action stays in the head row
  // so the capability is never lost. The common cassette card owns progress
  // and Cancel while an improvement/final pass runs; the text stays available.
  let quickDismissed = false;
  let quickTimer;
  let moreOpen = false;
  // The view's own width drives the narrow layouts (name above the text
  // under 560 px, the notice action under its text under 620 px). Zero until
  // the first measure, which keeps the wide layout. A name too long for the
  // name column also puts names above the text (``longNames`` below).
  let viewWidth = 0;
  $: narrow = viewWidth > 0 && viewWidth <= 560;
  $: compact = viewWidth > 0 && viewWidth <= 620;
  $: stacked = narrow || longNames;
  let moreEl;
  let moreButton;
  let morePanel;
  const moreId = 'transcript-actions';

  function closeMore(restore = true) {
    moreOpen = false;
    if (restore) moreButton?.focus({ preventScroll: true });
  }

  function moreKeydown(event) {
    if (moreOpen && event.key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      closeMore();
    }
  }

  function outsideMore(event) {
    if (moreOpen && !moreEl?.contains(event.target) && !morePanel?.contains(event.target)) {
      closeMore(event.type === 'mousedown');
    }
  }

  $: quickReady = $transcriptQuality === 'quick' && $transcriptionState !== 'running';
  $: processing = postTranscriptionRunning($transcriptionState, $recState);
  // Nemotron provenance: its quick draft can still be upgraded by a fast
  // offline full-file decode (``transcribe_last`` re-runs the saved sources
  // through the settings engine), so the quick notice carries that action
  // and — being a decision, not just a notification — does not auto-dismiss.
  $: nemotronEngine = $settings.engine === 'nemotron';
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
  }
  // Needs a final transcript on screen, and the backend admission for the
  // action (`lib/admission.js`): Improve and a template apply wait for a pass,
  // a batch, saving and a running summary/question.
  $: noFinalText = $transcript.length === 0 || $transcriptDraft;
  $: improveLocked = noFinalText || !$can('improve_transcript');
  $: templateLocked = noFinalText || !$can('apply_glossary');
  // Reprocessing (Improve) re-runs the final engine on the saved source audio
  // — the same underlying pass the removed "Re-transcribe" offered, with the
  // glossary/template and diarization choices in the Improve dialog. It is a
  // first-class action and stays visible in the head row whenever there is
  // something to improve; it needs the source audio still on disk (the
  // recordings/ copies load_meeting restores into ``has_wav``) — without it
  // only the deterministic post pass (Apply template) is offered.
  $: improveVisible = $hasWav && $transcript.length > 0;
  // A fast Stop while recognition was behind: the text has no end yet
  // (BUG-122). The deferred queue adds it; with no pass left (cancelled,
  // failed, the app was closed) the text stays short until Improve.
  $: openStem = $currentMeeting?.stem || '';
  $: endMissing = Boolean(openStem) && $transcriptionState !== 'running'
    && $meetings.some((row) => row.stem === openStem && row.transcription?.incomplete === true);
  $: endPending = endMissing && $deferredPasses.some((pass) => pass.stem === openStem);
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

  // Both sides fold with the interface locale, so a Turkish "İlk" matches a
  // typed "ilk" (host-locale folding would produce "i̇lk" and miss).
  $: query = localeLower(search.trim(), $locale);
  $: filtered = query
    ? $transcript.filter((segment) => (
      localeLower(
        `${displaySpeaker(segment)} ${segment.speaker || ''} ${segment.text || ''} ${_hhmmss(segment.start)}`,
        $locale,
      ).includes(query)
    ))
    : $transcript;
  $: if ($transcriptFocus) revealTimestamp($transcriptFocus);

  // --- Reading flow --------------------------------------------------------
  // Turns instead of lines: one name and one start per voice, paragraphs
  // inside a long monologue, the analysis chapters as dividers. A search
  // shows the matching segments only, so it drops the chapter dividers.
  $: flow = buildTranscriptFlow(filtered, { chapters: query ? [] : ($analysis?.chapters || []) });

  // The phrase being heard follows the shared playback clock. While audio
  // plays the view keeps it in sight until the reader scrolls away on
  // purpose; then a "back to the sound" pill offers the way back.
  let body;
  let follow = true;
  let lastActive = null;
  let wasPlaying = false;
  $: activeIndex = $audioAvailable && ($playbackPlaying || $playbackPosition > 0)
    ? segmentAt($transcript, $playbackPosition) : -1;
  $: activeSegment = activeIndex >= 0 ? $transcript[activeIndex] : null;
  $: onPlayingChange($playbackPlaying);
  $: onActiveChange(activeSegment);
  $: lostSound = $playbackPlaying && !follow && !!activeSegment;

  function onPlayingChange(playing) {
    if (playing && !wasPlaying) {
      follow = true;
      scrollToActive(true);
    }
    wasPlaying = playing;
  }

  function onActiveChange(segment) {
    if (segment === lastActive) return;
    lastActive = segment;
    if (segment && follow && $playbackPlaying) scrollToActive(false);
  }

  function reducedMotion() {
    return document.documentElement.classList.contains('motion-off')
      || window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
  }

  async function scrollToActive(force) {
    await tick();
    const node = body?.querySelector('.seg.now');
    if (!node || !body) return;
    const box = body.getBoundingClientRect();
    const rect = node.getBoundingClientRect();
    // Scroll only when the phrase leaves the calm middle band, so reading
    // along is not a constant jitter.
    if (force || rect.top < box.top + box.height * 0.18 || rect.bottom > box.top + box.height * 0.72) {
      node.scrollIntoView({ block: 'center', behavior: reducedMotion() ? 'auto' : 'smooth' });
    }
  }

  function scrollIntent() {
    if ($playbackPlaying) follow = false;
  }

  function scrollKeys(event) {
    if (['PageUp', 'PageDown', 'ArrowUp', 'ArrowDown', 'Home', 'End', ' '].includes(event.key)) scrollIntent();
  }

  function backToSound() {
    follow = true;
    scrollToActive(true);
  }

  function playFrom(seconds) {
    follow = true;
    requestAudioSeek(seconds);
  }

  function voiceColor(segment) {
    if (segment?.speaker_id) return participationColor({ speakerId: segment.speaker_id });
    if (segment?.speaker === 'me') return 'var(--me-color)';
    if (segment?.speaker === 'them') return 'var(--them-color)';
    return 'var(--text-dim)';
  }

  // Search hits are marked inside the text. Marking needs the folded text to
  // keep the original length (locale folding can change it, e.g. "İ");
  // otherwise the segment is shown unmarked rather than mis-marked.
  function pieces(text, needle) {
    const value = String(text || '');
    if (!needle) return [{ text: value, hit: false }];
    const folded = localeLower(value, $locale);
    if (folded.length !== value.length) return [{ text: value, hit: false }];
    const parts = [];
    let from = 0;
    let at = folded.indexOf(needle);
    while (at >= 0) {
      if (at > from) parts.push({ text: value.slice(from, at), hit: false });
      parts.push({ text: value.slice(at, at + needle.length), hit: true });
      from = at + needle.length;
      at = folded.indexOf(needle, from);
    }
    if (from < value.length) parts.push({ text: value.slice(from), hit: false });
    return parts;
  }
  $: speakerGroups = collectSpeakerGroups($transcript);
  $: canNameSpeakers = speakerGroups.length > 0;
  $: if (
    namesOpen
    && ($transcript.length === 0 || namesStem !== ($currentMeeting?.stem || ''))
  ) namesOpen = false;

  // --- Inline Decision/Task Highlights -----------------------------------
  // Each analysis stamp names one segment: the one starting in that second,
  // or the nearest start within 15 s when the model drifted.
  $: marks = analysisMarks($transcript, $analysis);

  function paragraphMark(paragraph) {
    const kinds = paragraph.items.map((entry) => lineAnnotation(entry.segment));
    return kinds.includes('decision') ? 'decision' : kinds.includes('task') ? 'task' : '';
  }

  function lineAnnotation(segment) {
    return marks.get(segment) || '';
  }

  onDestroy(() => { clearTimeout(highlightTimer); clearTimeout(quickTimer); });

  function speakerClass(speaker) {
    return speaker === 'me' ? 'me' : speaker === 'them' ? 'them' : 'unknown';
  }

  function displaySpeaker(segment) {
    return speakerName(segment, $settings.me_name, $themName, $t);
  }

  function speakerName(segment, meName, otherName, translate) {
    const number = speakerNumber(segment?.speaker_id);
    const detectedLabel = number
      ? translate('transcript.defaultSpeaker', { number })
      : '';
    return speakerLabel(segment, meName, otherName, detectedLabel);
  }

  // --- Name placement ------------------------------------------------------
  // Short labels ("me", "them", "Speaker 2") sit in a name column beside the
  // text. One name wider than that column would narrow every line of text,
  // so the whole transcript then puts each name above its text, as a narrow
  // view does. The names come from the whole transcript, so a search never
  // flips the layout; a hidden probe measures them in the view's own font.
  // ``.flow`` --who-max is this width plus the voice dot, gap and padding.
  const INLINE_NAME_MAX = 96;
  let nameProbe;
  let fontsLoaded = 0;
  let measuredKey = '';
  let measuredLong = false;
  $: shownNames = shownSpeakerNames($transcript, $settings.me_name, $themName, $t);
  $: longNames = namesTooWide(shownNames, nameProbe, viewWidth > 0, fontsLoaded);

  // The interface font is a web font: names measured before it arrived are
  // measured again once it has.
  onMount(() => {
    const fonts = document.fonts;
    if (!fonts?.addEventListener) return undefined;
    const remeasure = () => { fontsLoaded += 1; };
    fonts.addEventListener('loadingdone', remeasure);
    fonts.ready?.then(remeasure);
    return () => fonts.removeEventListener('loadingdone', remeasure);
  });

  // Every name the transcript shows, once.
  function shownSpeakerNames(segments, meName, otherName, translate) {
    const seen = new Set();
    const names = new Set();
    for (const segment of segments) {
      const key = `${segment.speaker_name || ''}\n${segment.speaker_id || ''}\n${segment.speaker || ''}`;
      if (seen.has(key)) continue;
      seen.add(key);
      names.add(speakerName(segment, meName, otherName, translate));
    }
    return [...names];
  }

  // A hidden view (another tab is open) measures zero; it keeps the column
  // and measures again once it is shown, since its width then changes.
  function namesTooWide(names, probe, visible, fontsTick) {
    if (!probe || !visible || names.length === 0) return false;
    const style = getComputedStyle(probe);
    const key = [fontsTick, style.fontFamily, style.fontSize, style.fontWeight, ...names].join('\n');
    if (key === measuredKey) return measuredLong;
    let widest = 0;
    for (const name of names) {
      probe.textContent = name;
      widest = Math.max(widest, probe.scrollWidth);
    }
    probe.textContent = '';
    if (widest === 0) return false;
    measuredKey = key;
    measuredLong = widest > INLINE_NAME_MAX;
    return measuredLong;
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
    const nodes = Array.from(document.querySelectorAll('[data-transcript-timestamp]'));
    const exact = nodes.find((node) => node.dataset.transcriptTimestamp === timestamp);
    const target = exact || nodes[closestTimestampIndex(
      nodes.map((node) => node.dataset.transcriptTimestamp), timestamp,
    )];
    if (!target) return;
    target.scrollIntoView({ behavior: 'smooth', block: 'center' });
    highlighted = target.dataset.transcriptTimestamp;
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

<svelte:window on:mousedown={outsideMore} on:focusin={outsideMore} />

<section class="transcript-view" class:compact bind:clientWidth={viewWidth}>
  <!-- One head row: search grows, the primary Copy + an overflow menu absorb
       the secondary actions, so nothing ever wraps into a ragged second line. -->
  <div class="head-row">
    <label class="search focus-halo">
      <input bind:value={search} placeholder={$t('transcript.searchPlaceholder')} aria-label={$t('transcript.searchAria')} />
      {#if query}<span>{$t('transcript.ofCount', { found: filtered.length, total: $transcript.length })}</span>{/if}
    </label>
    <!-- Quiet toolbar: plain words without frames; Improve keeps the lamp
         ink as the one action worth noticing. -->
    <div class="head-actions">
      {#if improveVisible}
        <button
          class="btn improve"
          on:click={() => (improveOpen = true)}
          disabled={improveLocked}
          title={improveLocked ? undefined : $t('improve.subtitle')}
        >
          {$t('quick.improve')}
        </button>
      {/if}
      <button class="btn tool" on:click={copyTranscript} disabled={$transcript.length === 0}>{$t('transcript.copy')}</button>
      <div class="more" bind:this={moreEl}>
        <button
          bind:this={moreButton}
          class="btn btn-icon tool"
          on:click={() => (moreOpen = !moreOpen)}
          aria-label={$t('transcript.more')}
          title={$t('transcript.more')}
          aria-expanded={moreOpen}
          aria-controls={moreOpen ? moreId : undefined}
          on:keydown={moreKeydown}
        ><MoreHorizontal size={17} /></button>
        {#if moreOpen}
          <!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
          <div class="more-menu panel" id={moreId} bind:this={morePanel}
            use:floatingPopup={{ anchor: moreButton, align: 'end', minWidth: 230 }}
            role="group" aria-label={$t('transcript.more')} on:keydown={moreKeydown}>
            <button
              class="more-item"
              on:click={() => { closeMore(); openTemplatePicker(); }}
              disabled={templateLocked}
            >{$t('transcript.templateApply')}</button>
            {#if templateUndo}
              <button class="more-item" on:click={() => { closeMore(); undoTemplateApply(); }}>{$t('transcript.templateUndo')}</button>
            {/if}
            {#if canNameSpeakers}
              <button
                class="more-item"
                on:click={() => { closeMore(); openSpeakerNames(); }}
                disabled={$transcriptDraft || !$can('speaker_names')}
              >{$t('transcript.speakerNames')}</button>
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
  <Expandable open={endMissing}>
    {#if endMissing}
      <div class="draft-notice notice" class:accent={endPending} class:warn={!endPending} role="status">
        <strong>{$t(endPending ? 'transcript.tailPendingTitle' : 'transcript.tailMissingTitle')}</strong>
        {#if endPending}
          <span>{$t('transcript.tailPendingDesc')}</span>
        {:else if $hasWav}
          <span>{$t('transcript.tailMissingDesc', { improve: $t('quick.improve') })}</span>
        {/if}
      </div>
    {/if}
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
       decision, so it never auto-dismisses (manual × only). A text without
       its end is not ready: the notice above speaks for it. -->
  <Expandable open={quickReady && !quickDismissed && !endMissing}>
    {#if quickReady && !quickDismissed && !endMissing}
      <!-- A neutral strip, not a framed amber box: the notice informs, and
           the one lit button on the canvas stays the summary's Create. -->
      <div class="quick-notice notice" role="status">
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
          <button class="btn btn-sm soft-action" on:click={() => transcribe()}>
            {$t('quick.runFinal')}
          </button>
        {/if}
        <!-- Improve lives in the head row above, so the notification itself
             stays informational: text + dismiss only. -->
        <button
          class="btn btn-icon btn-sm dismiss"
          on:click={() => (quickDismissed = true)}
          aria-label={$t('dialog.cancel')}
          title={$t('dialog.cancel')}
        ><X size={15} /></button>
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
      <div class="quick-notice notice" role="status">
        <div class="quick-copy">
          <strong>{$t('glossary.autoAppliedTitle', { count: autoApplyCard.applied })}</strong>
          <span>{autoApplyCard.stats.map((entry) => `“${entry.term}” ×${entry.count}`).join(', ')}</span>
          <small>{$t('glossary.autoAppliedHint')}</small>
        </div>
        <button class="btn btn-sm soft-action" on:click={undoTemplateApply}>
          {$t('transcript.templateUndo')}
        </button>
        <button
          class="btn btn-icon btn-sm dismiss"
          on:click={() => glossaryAutoApplied.set(null)}
          aria-label={$t('dialog.cancel')}
          title={$t('dialog.cancel')}
        ><X size={15} /></button>
      </div>
    {/if}
  </Expandable>

  <!-- A focusable scroll region: keyboard readers scroll the transcript with
       the arrow and page keys, and those keys stop the follow-along. -->
  <!-- svelte-ignore a11y_no_noninteractive_tabindex a11y_no_noninteractive_element_interactions -->
  <div
    class="transcript-body"
    bind:this={body}
    role="region"
    aria-label={$t('workspace.transcript')}
    tabindex="0"
    on:scroll={() => { if (quickReady && !nemotronEngine) quickDismissed = true; }}
    on:wheel|passive={scrollIntent}
    on:touchmove|passive={scrollIntent}
    on:keydown={scrollKeys}
  >
    <!-- Share the existing scroller with the text. A short window must not
         let the cassette collapse the usable transcript area to zero. -->
    {#if processing && $transcriptionSession}
      <TranscriptionProgress
        compact session={$transcriptionSession} stage={$transcriptionStage} progress={$transcriptionProgress}
        active={$view === 'transcript' && ($meetingTab === 'transcript' || $workspaceSplit)}
      />
    {/if}
    <div class="flow" class:stacked>
      {#each flow as item (item.key)}
        {#if item.kind === 'chapter'}
          <div class="chapter" data-chapter-seconds={item.seconds}>
            <div class="chapter-line">
              <span class="chapter-no">{$t('canvas.chapterNumber', { number: item.number })}</span>
              <span class="chapter-title">{item.title}</span>
            </div>
          </div>
        {:else}
          <!-- A turn with several paragraphs draws a thin thread in the
               voice color from the name down, so a continuation paragraph
               never reads as an unattributed line. -->
          <article class="turn {speakerClass(item.segment.speaker)}" class:multi={item.paragraphs.length > 1} style="--voice: {voiceColor(item.segment)}">
            {#each item.paragraphs as paragraph, position (paragraph.key)}
              <div class="para">
                {#if paragraphMark(paragraph)}
                  <span class="pin {paragraphMark(paragraph)}" aria-hidden="true" title={$t(paragraphMark(paragraph) === 'decision' ? 'canvas.decision' : 'canvas.task')}></span>
                {/if}
                <button
                  type="button"
                  class="gutter-time"
                  class:seekable={$audioAvailable}
                  disabled={!$audioAvailable}
                  on:click={() => playFrom(paragraph.start)}
                  title={$audioAvailable ? $t('transcript.playFromHere') : _hhmmss(paragraph.start)}
                >{formatPlaybackTime(paragraph.start)}</button>
                {#if position === 0}
                  <!-- The name inputs are passed explicitly: a legacy-mode
                       template re-renders on the names it references, so a
                       renamed "them" updates at once, in step with the layout. -->
                  <span class="who" title={speakerName(item.segment, $settings.me_name, $themName, $t)}>
                    <span class="voice-dot" aria-hidden="true"></span>
                    <span class="speaker">{speakerName(item.segment, $settings.me_name, $themName, $t)}</span>
                  </span>
                {:else}
                  <span class="who" aria-hidden="true"></span>
                {/if}
                <p class="para-text">
                  {#each paragraph.items as entry (entry.index)}
                    <span
                      class="seg line-settle"
                      class:now={entry.segment === activeSegment}
                      class:highlighted={highlighted === _hhmmss(entry.segment.start)}
                      class:decision={lineAnnotation(entry.segment) === 'decision'}
                      class:task={lineAnnotation(entry.segment) === 'task'}
                      data-transcript-timestamp={_hhmmss(entry.segment.start)}
                    >{#if lineAnnotation(entry.segment) === 'decision'}<span class="sr-only">{$t('canvas.decision')}: </span>{:else if lineAnnotation(entry.segment) === 'task'}<span class="sr-only">{$t('canvas.task')}: </span>{/if}{#each pieces(entry.segment.text, query) as piece}{#if piece.hit}<mark>{piece.text}</mark>{:else}{piece.text}{/if}{/each}</span>{' '}
                  {/each}
                </p>
              </div>
            {/each}
          </article>
        {/if}
      {:else}
        <div class="empty">{query ? $t('transcript.emptySearch') : $t('transcript.empty')}</div>
      {/each}
    </div>
  </div>
  <span class="speaker name-probe" aria-hidden="true" bind:this={nameProbe}></span>
  {#if lostSound}
    <button type="button" class="back-to-sound" on:click={backToSound}>
      <ArrowDown size={13} />{$t('canvas.backToSound')}
    </button>
  {/if}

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
    finalQuality={$transcriptQuality === 'final'}
    onImprove={onImproveSubmit}
    onClose={() => (improveOpen = false)}
  />
</section>

<style>
  /* No CSS container queries here: in the desktop Qt WebEngine (Chromium
     134) an inline-size container in this pane was left without layout, so
     the whole transcript card rendered empty (BUG-097). The width classes
     below come from ``bind:clientWidth`` instead. */
  .transcript-view { position: relative; flex: 1; min-width: 0; min-height: 0; padding: 0; display: flex; flex-direction: column; }
  /* The card's header bar: the same height and hairline as the rail's tab
     strip (MeetingWorkspace --pane-head / --pane-line). */
  .head-row {
    flex: 0 0 auto; min-height: var(--pane-head, 52px); padding: 8px 10px 8px 12px;
    display: flex; align-items: center; gap: 10px;
    border-bottom: 1px solid var(--pane-line, var(--border));
  }
  .head-actions { margin-left: auto; display: flex; align-items: center; gap: 2px; flex-shrink: 0; }
  .head-actions .improve { margin-right: 4px; color: var(--accent-ink); font-weight: var(--font-weight-semibold); }
  .head-actions .improve:hover:not(:disabled) { background: rgba(var(--accent-rgb), 0.12); }
  .head-actions .improve:active:not(:disabled) { background: rgba(var(--accent-rgb), 0.2); }
  .tool { color: var(--text-dim); font-weight: var(--font-weight-semibold); }
  .tool:hover:not(:disabled), .tool[aria-expanded="true"] { color: var(--text); background: var(--hover-strong); }
  .tool:active:not(:disabled) { background: var(--hover-pressed); }
  .more { position: relative; }
  .more-menu {
    position: fixed; inset: auto; z-index: 61; margin: 0;
    padding: 5px; display: flex; flex-direction: column; gap: 2px;
    overflow-y: auto; overscroll-behavior: contain;
    /* A floating popup over live text needs an opaque surface: the shared
       .panel recipe paints --card-bg, which is translucent by design and
       let the transcript bleed through. Same local surface as the
       Dropdown list. */
    background: var(--bg-elev);
    box-shadow: var(--shadow);
  }
  .more-item {
    display: flex; align-items: center; gap: 9px; padding: 8px 10px;
    border: none; border-radius: var(--radius-sm); background: transparent;
    color: var(--text); font-size: var(--font-size-control); text-align: left; cursor: pointer;
    overflow-wrap: anywhere;
  }
  .more-item:hover:not(:disabled) { background: var(--surface-subtle); }
  .more-item:active:not(:disabled) { background: var(--surface-chip); }
  .more-item:disabled { opacity: 0.5; cursor: not-allowed; }
  .speaker-names { margin: 12px 14px 0; padding: 12px; display: flex; flex-direction: column; gap: 10px; }
  .speaker-names-head { display: flex; flex-direction: column; gap: 2px; }
  .speaker-names-head strong { font-size: var(--font-size-body); }
  .speaker-names-head span { color: var(--text-dim); font-size: var(--font-size-caption); }
  .speaker-names-head .single-speaker-warning { color: var(--warning-text); }
  .speaker-name-fields { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 9px; }
  .speaker-name-fields label { display: flex; flex-direction: column; gap: 5px; color: var(--text-dim); font-size: var(--font-size-caption); }
  .speaker-name-fields small { overflow: hidden; color: var(--text-dim); text-overflow: ellipsis; white-space: nowrap; }
  .speaker-name-actions { display: flex; justify-content: flex-end; gap: 7px; }
  .capture-warning { margin: 12px 14px 0; padding: 9px 11px; font-size: var(--font-size-control); }
  .transcription-warning { margin: 12px 14px 0; padding: 9px 11px; font-size: var(--font-size-control); }
  .draft-notice { margin: 12px 14px 0; padding: 10px 12px; display: flex; flex-direction: column; gap: 3px; font-size: var(--font-size-control); }
  .draft-notice span { color: var(--text-dim); }
  /* copy · action · dismiss in one row; a narrow transcript moves the
     action under the copy instead of squeezing the words into a column. */
  .quick-notice {
    margin: 12px 14px 0; padding: 9px 8px 9px 12px;
    display: grid; align-items: center; column-gap: 11px; row-gap: 8px;
    grid-template-columns: minmax(0, 1fr) auto auto;
    grid-template-areas: "copy action dismiss";
  }
  .quick-notice .soft-action { grid-area: action; justify-self: end; }
  .quick-notice .dismiss { grid-area: dismiss; }
  .quick-copy { grid-area: copy; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
  .quick-copy strong { font-size: var(--font-size-control); font-weight: var(--font-weight-semibold); }
  .quick-copy span, .quick-copy small { color: var(--text-dim); font-size: var(--font-size-caption); }
  .quick-copy small { color: var(--warning-text); }
  /* A tinted action: clearly a button, but quieter than the lit lamp. */
  .soft-action { flex: 0 1 auto; min-width: 0; color: var(--accent-ink); background: rgba(var(--accent-rgb), 0.12); font-weight: var(--font-weight-semibold); white-space: normal; text-align: center; line-height: 1.25; padding-block: 5px; }
  .soft-action:hover:not(:disabled) { background: rgba(var(--accent-rgb), 0.2); }
  .soft-action:active:not(:disabled) { background: rgba(var(--accent-rgb), 0.28); }
  .dismiss { color: var(--text-dim); }
  .dismiss:hover:not(:disabled) { color: var(--text); background: var(--hover-strong); }
  /* A soft filled field that frames itself only on hover and focus. */
  .search {
    flex: 1; min-width: 0; max-width: 420px; height: 34px; padding: 0 10px;
    display: flex; align-items: center; gap: 8px;
    border: 1px solid transparent; border-radius: var(--radius-md);
    background: var(--surface-chip); color: var(--text-dim);
    transition: border-color var(--dur-fast) ease, box-shadow var(--dur-fast) ease;
  }
  .search:hover:not(:focus-within) { border-color: var(--border); }
  .search input { min-width: 0; flex: 1; border: none; outline: none; background: transparent; color: var(--text); font: inherit; font-size: var(--font-size-control); }
  .search input::placeholder { color: var(--text-dim); }
  .search span { font-size: var(--font-size-caption); white-space: nowrap; }

  .transcript-body {
    flex: 1; min-width: 0; min-height: 0; overflow-y: auto; padding: 14px 8px 48px 14px;
    display: flex; flex-direction: column; outline: none;
    -webkit-user-select: text; -moz-user-select: text; user-select: text; cursor: text;
    scroll-padding-block: 24px;
  }
  .transcript-body:focus-visible { box-shadow: inset 0 0 0 2px rgba(var(--accent-rgb), 0.35); border-radius: var(--radius-sm); }
  /* Reading grid: time · who · text. The name is printed once per turn, so a
     quick exchange stays one line per reply and a monologue reads as
     paragraphs under one name; the text keeps a comfortable measure. */
  /* One grid for the whole transcript: turns and paragraphs are subgrids,
     so the name column is as wide as the longest name on screen (capped)
     and the text starts at the same edge in every turn; short labels such
     as "me" / "them" no longer leave a wide empty band before the text.
     --who-max fits INLINE_NAME_MAX (96 px) of name with the dot, gap and
     padding; a longer name stacks the whole flow instead of widening it. */
  .flow {
    --gutter: 52px; --who-max: 124px;
    width: min(100%, 980px); margin: 0 auto;
    display: grid; align-content: start;
    grid-template-columns: var(--gutter) fit-content(var(--who-max)) minmax(0, 1fr);
  }
  .turn { position: relative; grid-column: 1 / -1; display: grid; grid-template-columns: subgrid; padding: 7px 0 3px; }
  .para { position: relative; grid-column: 1 / -1; display: grid; grid-template-columns: subgrid; align-items: baseline; }
  .who {
    min-width: 0; padding-right: 12px; display: flex; align-items: baseline; gap: 8px;
    overflow: hidden; white-space: nowrap;
  }
  /* The voice's dot heads the turn; in a multi-paragraph turn a thread in the
     same color runs down from it past every continuation paragraph. */
  .voice-dot {
    flex: 0 0 auto; align-self: center; width: 8px; height: 8px;
    border-radius: var(--radius-full); background: var(--voice);
  }
  .turn.multi::before {
    content: ''; position: absolute; left: calc(var(--gutter) + 3px); top: 27px; bottom: 12px;
    width: 2px; border-radius: 1px; pointer-events: none;
    background: color-mix(in srgb, var(--voice) 32%, transparent);
  }
  .speaker {
    min-width: 0; overflow: hidden; text-overflow: ellipsis;
    color: var(--voice); font-size: var(--font-size-body); font-weight: var(--font-weight-semibold);
  }
  /* Measures names in the speaker font: a zero box, so a long name never
     widens or scrolls the view; its scrollWidth is the name's width. */
  .name-probe {
    position: absolute; top: 0; left: 0; width: 0; height: 0;
    white-space: nowrap; visibility: hidden; pointer-events: none;
  }
  .gutter-time {
    position: relative; justify-self: start; min-height: 0; padding: 0 6px 0 0;
    border: none; background: none; color: var(--text-dim);
    font-family: var(--font-mono); font-size: var(--font-size-caption);
    font-variant-numeric: tabular-nums; opacity: 0.6; cursor: default;
  }
  .gutter-time:disabled { color: var(--text-dim); }
  .gutter-time.seekable { cursor: pointer; }
  /* Hover only recolors the time itself. Nothing appears or disappears
     over it: the transparent Qt window does not always repaint where a
     small overlay was hidden, and a play glyph stayed stuck on the digits. */
  .para:hover .gutter-time { opacity: 1; }
  .para:hover .gutter-time.seekable { color: var(--accent-ink); }
  .gutter-time.seekable:hover { text-decoration: underline; text-underline-offset: 3px; }
  .gutter-time.seekable:focus-visible { outline: none; opacity: 1; border-radius: 3px; box-shadow: 0 0 0 2px var(--accent-ink); }
  .para-text {
    margin: 0 0 6px; max-width: 76ch; color: var(--text);
    font-size: calc(var(--font-size-body) + 1px); line-height: 1.62; overflow-wrap: anywhere;
  }
  .seg {
    border-radius: 4px; padding: 1px 0;
    -webkit-box-decoration-break: clone; box-decoration-break: clone;
    transition: background var(--dur-fast), box-shadow var(--dur-fast), color var(--dur-fast);
  }
  /* The phrase being heard: a soft accent plate that moves with the sound. */
  .seg.now { background: rgba(var(--accent-rgb), 0.2); box-shadow: 0 0 0 2px rgba(var(--accent-rgb), 0.2); }
  .seg.highlighted { background: rgba(var(--accent-rgb), 0.3); box-shadow: 0 0 0 2px rgba(var(--accent-rgb), 0.3); }
  .seg.decision { text-decoration: underline dotted 2px var(--decision-color); text-underline-offset: 5px; }
  .seg.task { text-decoration: underline dotted 2px var(--task-color); text-underline-offset: 5px; }
  /* Margin pins: the meeting map's shapes, so a diamond means a decision and
     a dot a task everywhere on the canvas. */
  .pin { position: absolute; left: calc(var(--gutter) - 13px); top: 0.72em; width: 7px; height: 7px; }
  .pin.decision { background: var(--decision-color); border-radius: 1px; transform: rotate(45deg); }
  .pin.task { background: var(--task-color); border-radius: var(--radius-full); }
  .sr-only { position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; border: 0; }
  mark { border-radius: 3px; background: rgba(var(--accent-rgb), 0.35); color: inherit; }
  .chapter { grid-column: 1 / -1; margin: 26px 0 4px; padding-left: var(--gutter); }
  .chapter:first-child { margin-top: 6px; }
  .chapter-line {
    min-width: 0; padding-bottom: 9px; display: flex; align-items: baseline; gap: 10px;
    border-bottom: 1px solid var(--border);
  }
  .chapter-no {
    flex: 0 0 auto; color: var(--accent-ink); font-family: var(--font-mono);
    font-size: var(--font-size-micro); font-weight: var(--font-weight-semibold);
    letter-spacing: 0.08em; text-transform: uppercase;
  }
  .chapter-title { min-width: 0; font-size: var(--font-size-subheading); font-weight: var(--font-weight-semibold); letter-spacing: var(--tracking-head); }
  .back-to-sound {
    position: absolute; left: 50%; bottom: 22px; z-index: 2; transform: translateX(-50%);
    min-height: 32px; padding: 0 14px; display: inline-flex; align-items: center; gap: 7px;
    border: 1px solid rgba(var(--accent-rgb), 0.5); border-radius: var(--radius-full);
    background: var(--bg-elev-2); color: var(--accent-ink); box-shadow: var(--shadow);
    font-size: var(--font-size-control); font-weight: var(--font-weight-semibold);
  }
  .back-to-sound:hover { background: rgba(var(--accent-rgb), 0.16); }
  .empty { grid-column: 1 / -1; margin: auto; padding: 40px 0; color: var(--text-dim); font-size: var(--font-size-body); text-align: center; }
  @media (max-width: 640px) {
    .speaker-name-fields { grid-template-columns: 1fr; }
  }
  .compact .quick-notice {
    grid-template-columns: minmax(0, 1fr) auto;
    grid-template-areas: "copy dismiss" "action .";
  }
  .compact .quick-notice .soft-action { justify-self: start; }
  /* Names above the text: a narrow view, or a name too long for the column. */
  .flow.stacked { grid-template-columns: var(--gutter) minmax(0, 1fr); }
  .stacked .turn.multi::before { display: none; }
  .stacked .who:empty { display: none; }
  .stacked .who { grid-column: 2; padding: 2px 0 2px; }
  .stacked .who + .para-text { grid-column: 2; }
  @media (prefers-reduced-motion: reduce) {
    .seg { transition: none; }
  }
  :global(.motion-off) .seg { transition: none; }
</style>

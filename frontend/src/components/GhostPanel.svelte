<script>
  import { afterUpdate, onMount, tick } from 'svelte';
  import { CircleHelp, GripVertical, Loader2, LogOut, X } from 'lucide-svelte';
  import {
    recState, liveTranscript, liveUnstable, interviewSession, settings, liveThemName,
  } from '../lib/store.js';
  import { call } from '../lib/bridge.js';
  import {
    ghostState, activeGhostTier, setGhostMode, askTier, retryTier, cancelTier,
    setGhostClickThrough, ghostTierSlot, ghostTierHistory, ghostHasCurrentFull,
    applyGhostState, applyGhostSession,
  } from '../lib/ghost.js';
  import { start, stop } from '../lib/recorder.js';
  import { latestThemBlock } from '../lib/interview.js';
  import { speakerLabel } from '../lib/speaker.js';
  import { displayModel } from '../lib/format.js';
  import { ANALYSIS_PROVIDERS } from '../lib/analysis-providers.js';
  import { t, msg } from '../lib/i18n.svelte.js';
  import Dropdown from './Dropdown.svelte';

  // Compact two-column ghost overlay: live conversation on the left, the two
  // independent answer tiers on the right. No timer, no clarification field,
  // no general history or analysis — Start/Stop, tier provider switches, help
  // and an explicit exit are the whole chrome. Native hotkeys stay entirely
  // in the backend; this component never registers a keyboard shortcut.
  const PROVIDERS = ANALYSIS_PROVIDERS.filter(
    (provider) => ['openrouter', 'groq', 'cerebras', 'custom'].includes(provider.key),
  );
  const PROVIDER_OPTIONS = PROVIDERS.map((provider) => ({
    value: provider.key,
    label: provider.label,
  }));

  $: session = $interviewSession;
  $: active = $activeGhostTier === 'full' ? 'full' : 'quick';
  $: quickSlot = ghostTierSlot(session, 'quick');
  $: fullSlot = ghostTierSlot(session, 'full');
  $: slot = active === 'full' ? fullSlot : quickSlot;
  $: tierHistory = ghostTierHistory(session, active);
  $: priorEntry = tierHistory.length ? tierHistory[tierHistory.length - 1] : null;
  $: draftAnswer = slot.draft?.answer || '';
  $: draftDetails = slot.draft?.details || '';
  $: hasDraft = Boolean(draftAnswer || draftDetails);
  $: capturing = $recState === 'recording' || $recState === 'paused';
  $: saving = $recState === 'saving' || $recState === 'save_error';
  $: interactive = capturing && session.active === true;
  // Readiness follows committed interviewer speech only; the mutable
  // recognizer tail below is shown separately and never gates a request.
  $: committedQuestion = latestThemBlock($liveTranscript).trim();
  $: hasQuestion = Boolean(committedQuestion);
  $: fullAutostart = $settings.interview_full_autostart !== false;
  $: fullHasWork = ghostHasCurrentFull(session);
  $: canQuick = interactive && hasQuestion && !actionBusy.quick;
  $: canFull = interactive && hasQuestion && !actionBusy.full
    && (fullAutostart ? !fullHasWork : fullSlot.state !== 'running');
  $: quickProvider = providerChoice.quick
    || quickSlot.provider
    || $settings.interview_quick_provider
    || $settings.analysis_provider
    || 'openrouter';
  $: fullProvider = providerChoice.full
    || fullSlot.provider
    || $settings.interview_full_provider
    || $settings.analysis_provider
    || 'openrouter';
  $: recLabel = $recState === 'recording'
    ? $t('status.recording')
    : $recState === 'paused'
      ? $t('status.paused')
      : $recState === 'saving'
        ? $t('status.savingWav')
        : $recState === 'save_error'
          ? $t('status.saveError')
          : $t('ghost.ready');
  $: captureReason = errorText($ghostState.capture_error);
  $: hotkeyReason = ($ghostState.hotkey_errors || [])
    .map(errorText)
    .filter(Boolean)
    .join(' · ') || $t('ghost.invalidSetting');
  // A completed answer stays visible while the next generation runs (or
  // fails); only a finished replacement takes its place.
  $: showPrior = Boolean(priorEntry)
    && (slot.state === 'running' || slot.state === 'error' || !hasDraft);
  $: resultEntry = hasDraft ? null : priorEntry;
  $: resultModel = slot.model || resultEntry?.model || '';
  $: unstableKey = `${$liveUnstable.me?.text || ''}\u0000${$liveUnstable.them?.text || ''}`;

  let actionBusy = { quick: false, full: false };
  let providerBusy = { quick: false, full: false };
  let providerChoice = { quick: '', full: '' };
  let actionError = { quick: '', full: '' };
  let providerError = { quick: '', full: '' };
  let ghostError = '';
  let ghostBusy = false;
  let clickThroughBusy = false;
  let entryNotice = true;
  onMount(() => {
    const timer = setTimeout(() => { entryNotice = false; }, 1000);
    return () => clearTimeout(timer);
  });

  // Auto-follow owns only the conversation scroller. Wheel-up and a scrollbar
  // drag flip the intent synchronously (the scroll event arrives after live
  // updates); returning to the bottom re-arms it. A live text selection is
  // never scrolled away.
  let listEl;
  let following = true;
  let lastCount = -1;
  let lastUnstable = '';

  let helpOpen = false;
  let helpEl;
  let helpBtnEl;

  function errorText(value) {
    if (!value) return '';
    if (typeof value === 'string') return value;
    return $msg(value);
  }

  function bindingLabel(value) {
    const text = String(value || '').trim();
    if (!text) return $t('ghost.disabled');
    return text
      .split('+')
      .map((part) => (part ? part.charAt(0).toUpperCase() + part.slice(1) : ''))
      .join('+');
  }

  function selectionActive() {
    if (typeof window === 'undefined') return false;
    const selection = window.getSelection();
    if (!selection || selection.isCollapsed || !listEl) return false;
    return listEl.contains(selection.anchorNode) || listEl.contains(selection.focusNode);
  }

  function scrollToBottom() {
    if (!listEl || selectionActive()) return;
    listEl.scrollTop = listEl.scrollHeight;
  }

  function onScroll() {
    if (!listEl) return;
    const distance = listEl.scrollHeight - listEl.scrollTop - listEl.clientHeight;
    following = distance <= 24;
    if (following) scrollToBottom();
  }

  function onWheel(event) {
    if (event.deltaY < 0) following = false;
  }

  function onPointerDown(event) {
    if (event.pointerType === 'touch' || event.target === listEl) following = false;
  }

  afterUpdate(() => {
    if (!listEl || !following) return;
    if ($liveTranscript.length === lastCount && unstableKey === lastUnstable) return;
    lastCount = $liveTranscript.length;
    lastUnstable = unstableKey;
    scrollToBottom();
  });

  async function onStart() {
    if (capturing || saving) return;
    await start('button');
  }

  async function onStop() {
    if (!capturing) return;
    await stop('button');
  }

  async function onAsk(tier) {
    const target = tier === 'full' ? 'full' : 'quick';
    activeGhostTier.set(target);
    // Alt+2/Full with autostart on focuses the existing generation instead of
    // creating a third request. The same guard applies to the button.
    if (target === 'full' && fullAutostart && fullHasWork) return;
    if (actionBusy[target] || !interactive || !hasQuestion) return;
    actionBusy = { ...actionBusy, [target]: true };
    actionError = { ...actionError, [target]: '' };
    try {
      const reply = await askTier(target);
      if (reply?.ok === false) {
        actionError = {
          ...actionError,
          [target]: reply.error || { key: 'ghost.invalidSetting', params: {} },
        };
      }
    } finally {
      actionBusy = { ...actionBusy, [target]: false };
    }
  }

  async function onRetry(tier) {
    const target = tier === 'full' ? 'full' : 'quick';
    if (actionBusy[target] || !interactive) return;
    actionBusy = { ...actionBusy, [target]: true };
    actionError = { ...actionError, [target]: '' };
    try {
      const reply = await retryTier(target);
      if (reply?.ok === false) {
        actionError = {
          ...actionError,
          [target]: reply.error || { key: 'ghost.invalidSetting', params: {} },
        };
      }
    } finally {
      actionBusy = { ...actionBusy, [target]: false };
    }
  }

  async function onCancel(tier) {
    const target = tier === 'full' ? 'full' : 'quick';
    const reply = await cancelTier(target);
    if (reply?.ok === false) {
      actionError = {
        ...actionError,
        [target]: reply.error || { key: 'ghost.invalidSetting', params: {} },
      };
    }
  }

  async function onProviderChange(tier, event) {
    const target = tier === 'full' ? 'full' : 'quick';
    const provider = String(event.detail || '');
    if (!provider || providerBusy[target]) return;
    const currentSlot = target === 'full' ? fullSlot : quickSlot;
    const currentProvider = currentSlot.provider
      || $settings[target === 'full' ? 'interview_full_provider' : 'interview_quick_provider']
      || $settings.analysis_provider
      || 'openrouter';
    const currentModel = currentSlot.model
      || $settings[target === 'full' ? 'interview_full_model' : 'interview_quick_model']
      || '';
    // A changed provider starts from its own default model; keeping the old
    // provider's model id would send a request that cannot work.
    const model = provider === currentProvider ? currentModel : '';
    const fallbackProvider = $settings[target === 'full'
      ? 'interview_full_fallback_provider'
      : 'interview_quick_fallback_provider'] || '';
    const fallbackModel = fallbackProvider
      ? ($settings[target === 'full'
        ? 'interview_full_fallback_model'
        : 'interview_quick_fallback_model'] || '')
      : '';
    providerBusy = { ...providerBusy, [target]: true };
    providerError = { ...providerError, [target]: '' };
    try {
      const reply = await call(
        'set_interview_tier',
        target,
        provider,
        model,
        fallbackProvider,
        fallbackModel,
      );
      if (reply?.ok === false) {
        providerError = {
          ...providerError,
          [target]: reply.error || { key: 'ghost.invalidSetting', params: {} },
        };
        return;
      }
      providerChoice = { ...providerChoice, [target]: provider };
      if (reply?.settings && typeof reply.settings === 'object') {
        settings.update((current) => ({ ...current, ...reply.settings }));
      }
      if (reply?.ghost) applyGhostState(reply.ghost);
      if (reply?.session) applyGhostSession(reply.session);
    } finally {
      providerBusy = { ...providerBusy, [target]: false };
    }
  }

  async function onClickThrough() {
    if (clickThroughBusy) return;
    clickThroughBusy = true;
    ghostError = '';
    try {
      const reply = await setGhostClickThrough(!$ghostState.click_through);
      if (reply?.ok === false) {
        ghostError = reply.error || { key: 'ghost.clickThroughUnavailable', params: {} };
      }
    } finally {
      clickThroughBusy = false;
    }
  }

  async function exitGhost() {
    if (ghostBusy) return;
    ghostBusy = true;
    ghostError = '';
    try {
      const reply = await setGhostMode(false);
      if (reply?.ok === false) {
        ghostError = reply.error || { key: 'ghost.invalidSetting', params: {} };
      }
    } finally {
      ghostBusy = false;
    }
  }

  function openPreparation() {
    if (typeof window !== 'undefined') {
      window.dispatchEvent(new CustomEvent('interview-prepare'));
    }
  }

  async function toggleHelp() {
    helpOpen = !helpOpen;
    if (helpOpen) {
      await tick();
      helpEl?.focus();
    } else {
      helpBtnEl?.focus();
    }
  }

  function closeHelp() {
    if (!helpOpen) return;
    helpOpen = false;
    helpBtnEl?.focus();
  }

  function onHelpOutside(event) {
    if (!helpOpen) return;
    if (helpEl?.contains(event.target) || helpBtnEl?.contains(event.target)) return;
    helpOpen = false;
  }

  function onWindowKeydown(event) {
    if (event.key === 'Escape' && helpOpen) {
      event.stopPropagation();
      closeHelp();
    }
  }

  function selectTab(tab) {
    activeGhostTier.set(tab === 'full' ? 'full' : 'quick');
  }

  function onTabKeydown(event) {
    if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
    event.preventDefault();
    const next = active === 'quick' ? 'full' : 'quick';
    selectTab(next);
    tick().then(() => {
      if (typeof document !== 'undefined') {
        document.getElementById(`ghost-tab-${next}`)?.focus();
      }
    });
  }

  function entryAnswer(entry) {
    if (typeof entry?.answer === 'string') return entry.answer;
    if (entry?.answer && typeof entry.answer.answer === 'string') return entry.answer.answer;
    return '';
  }

  function entryDetails(entry) {
    if (typeof entry?.details === 'string') return entry.details;
    if (entry?.answer && typeof entry.answer.details === 'string') return entry.answer.details;
    return '';
  }

  function entryModel(entry) {
    return displayModel(entry?.model_name, entry?.model, $t, 'questions.notFound');
  }

  function entryKey(entry, index) {
    return `${entry?.id || entry?.request_id || entry?.question || 'q'}@${index}`;
  }
</script>

<svelte:window on:mousedown={onHelpOutside} on:keydown={onWindowKeydown} />

<section
  class="ghost-panel"
  class:opaque={!$ghostState.background_opacity_supported}
  style="--ghost-opacity: {$ghostState.opacity}"
  aria-label={$t('ghost.title')}
>
  {#if entryNotice}
    <p class="ghost-enter-notice" role="status">{$t('ghost.activeNotice')}</p>
  {/if}
  <header class="ghost-bar">
    <button class="btn btn-ghost btn-sm ghost-move" type="button"
      aria-label={$t('ghost.moveWindow')} title={$t('ghost.moveWindow')}
      on:mousedown={(event) => {
        if (event.button !== 0) return;
        event.preventDefault();
        call('begin_ghost_drag', false);
      }}
      on:click={(event) => { if (event.detail === 0) call('begin_ghost_drag', true); }}
    ><GripVertical size={14} /></button>
    <div class="transport">
      {#if capturing}
        <button class="btn btn-danger btn-sm" type="button" on:click={onStop}>
          {$t('ghost.stop')}
        </button>
      {:else}
        <button class="btn btn-primary btn-sm" type="button" on:click={onStart} disabled={saving}>
          {$t('ghost.start')}
        </button>
      {/if}
      <span class="ghost-state" role="status">{$recState === 'recording' ? '● ' : ''}{recLabel}</span>
      {#if hasQuestion}
        <span class="flag ok question-flag">{$t('ghost.questionReady')}</span>
      {/if}
    </div>

    <div class="tier-select">
      <span class="eyebrow">{$t('ghost.quick')}</span>
      <div class="dropdown-slot">
        <Dropdown
          value={quickProvider}
          options={PROVIDER_OPTIONS}
          disabled={providerBusy.quick}
          ariaLabel={$t('ghost.providerQuick')}
          on:change={(event) => onProviderChange('quick', event)}
        />
      </div>
    </div>
    <div class="tier-select">
      <span class="eyebrow">{$t('ghost.full')}</span>
      <div class="dropdown-slot">
        <Dropdown
          value={fullProvider}
          options={PROVIDER_OPTIONS}
          disabled={providerBusy.full}
          ariaLabel={$t('ghost.providerFull')}
          on:change={(event) => onProviderChange('full', event)}
        />
      </div>
    </div>

    <div class="tool-group">
      <button class="btn btn-ghost btn-sm" type="button" on:click={openPreparation}>
        {$t('interview.prepare')}
      </button>
      <button
        class="btn btn-ghost btn-sm"
        type="button"
        aria-pressed={$ghostState.click_through}
        disabled={clickThroughBusy || !$ghostState.visible}
        title={!$ghostState.visible
          ? $t('ghost.clickThroughUnavailable')
          : $t('ghost.clickThroughNote')}
        on:click={onClickThrough}
      >
        {$t('ghost.actionClickThrough')}:
        {$ghostState.click_through ? $t('ghost.on') : $t('ghost.off')}
      </button>
      <button
        bind:this={helpBtnEl}
        class="btn btn-icon btn-sm"
        type="button"
        aria-expanded={helpOpen}
        aria-controls="ghost-help"
        aria-label={$t('ghost.helpButton')}
        title={$t('ghost.helpButton')}
        on:click={toggleHelp}
      >
        <CircleHelp size={15} />
      </button>
      <button class="btn btn-ghost btn-sm ghost-exit" type="button" on:click={exitGhost} disabled={ghostBusy}>
        <LogOut size={13} />
        {$t('ghost.exit')}
      </button>
    </div>
  </header>

  {#if $ghostState.enabled || session.enabled}
    <div class="ghost-flags">
      {#if $ghostState.capture_excluded}
        <span class="flag ok"><i class="dot" aria-hidden="true"></i>{$t('ghost.captureExcluded')}</span>
      {:else if captureReason}
        <span class="flag danger" role="alert">{$t('ghost.captureFailed', { reason: captureReason })}</span>
      {:else}
        <span class="flag warn">{$t('ghost.capturePending')}</span>
      {/if}
      {#if ($ghostState.hotkey_errors || []).length}
        <span class="flag danger" role="alert">{$t('ghost.hotkeyFailed', { keys: hotkeyReason })}</span>
      {:else if $ghostState.hotkeys_ok}
        <span class="flag ok"><i class="dot" aria-hidden="true"></i>{$t('ghost.hotkeysOk')}</span>
      {/if}
      {#if $ghostState.tray_hidden}
        <span class="flag">{$t('ghost.trayHidden')}</span>
      {/if}
      {#if !$ghostState.visible}
        <span class="flag warn">{$t('ghost.hidden')}</span>
      {/if}
      {#if !$ghostState.background_opacity_supported}
        <span class="flag warn">{$t('ghost.opacityUnavailable')}</span>
      {/if}
      {#if $ghostState.click_through && !$ghostState.visible}
        <span class="flag danger">{$t('ghost.clickThroughUnavailable')}</span>
      {/if}
      {#if providerError.quick || providerError.full}
        <span class="flag danger" role="alert">{$msg(providerError.quick || providerError.full)}</span>
      {/if}
      {#if ghostError}
        <span class="flag danger" role="alert">{$msg(ghostError)}</span>
      {/if}
    </div>
  {/if}

  {#if helpOpen}
    <div
      bind:this={helpEl}
      class="ghost-help panel"
      id="ghost-help"
      role="dialog"
      aria-label={$t('ghost.helpTitle')}
      tabindex="-1"
    >
      <div class="help-head">
        <strong>{$t('ghost.helpTitle')}</strong>
        <button class="btn btn-icon btn-sm" type="button" on:click={closeHelp} aria-label={$t('settings.close')} title={$t('settings.close')}>
          <X size={14} />
        </button>
      </div>
      <p class="hint">{$t('ghost.helpCapture')}</p>
      <p class="hint">{$t('ghost.helpLimits')}</p>
      <section class="help-section" aria-label={$t('ghost.helpHotkeys')}>
        <div class="eyebrow">{$t('ghost.helpHotkeys')}</div>
        <dl class="help-keys">
          <div><dt>{$t('ghost.actionQuick')}</dt><dd>{bindingLabel($settings.interview_hotkey_quick_answer)}</dd></div>
          <div><dt>{$t('ghost.actionFull')}</dt><dd>{bindingLabel($settings.interview_hotkey_full_answer)}</dd></div>
          <div><dt>{$t('ghost.actionWindow')}</dt><dd>{bindingLabel($settings.interview_hotkey_window)}</dd></div>
          <div><dt>{$t('ghost.actionClickThrough')}</dt><dd>{bindingLabel($settings.interview_hotkey_click_through)}</dd></div>
          <div><dt>{$t('ghost.actionOpacityDown')}</dt><dd>{bindingLabel($settings.interview_hotkey_opacity_down)}</dd></div>
          <div><dt>{$t('ghost.actionOpacityUp')}</dt><dd>{bindingLabel($settings.interview_hotkey_opacity_up)}</dd></div>
          <div><dt>{$t('settings.hotkeyStart')}</dt><dd>{bindingLabel($settings.global_hotkey_start)}</dd></div>
          <div><dt>{$t('settings.hotkeyStop')}</dt><dd>{bindingLabel($settings.global_hotkey_stop)}</dd></div>
        </dl>
      </section>
      <p class="hint">{$t('ghost.clickThroughNote')}</p>
      <p class="hint">{$t('ghost.fullAutoNote')}</p>
      <p class="hint danger">{$t('ghost.helpEmergency')}</p>
    </div>
  {/if}

  <div class="ghost-body">
    <section class="pane conversation-pane" aria-label={$t('ghost.liveTitle')}>
      <div class="pane-head">
        <span class="eyebrow">{$t('ghost.liveTitle')}</span>
      </div>
      <div
        class="conversation-list"
        role="region"
        aria-label={$t('ghost.liveTitle')}
        bind:this={listEl}
        on:scroll={onScroll}
        on:wheel={onWheel}
        on:pointerdown={onPointerDown}
      >
        {#each $liveTranscript as seg (`${seg.speaker}@${seg.start}@${seg.text}`)}
          <div class="line {seg.speaker === 'me' ? 'me' : seg.speaker === 'them' ? 'them' : 'unknown'}">
            <span class="speaker {seg.speaker === 'me' ? 'me' : seg.speaker === 'them' ? 'them' : 'unknown'}">{speakerLabel(seg, $settings.me_name, $liveThemName)}:</span>
            <span class="text">{seg.text}</span>
          </div>
        {/each}
        {#each ['me', 'them'] as role}
          {#if $liveUnstable[role]?.text}
            <div class="line unstable {role}" aria-hidden="true">
              <span class="speaker {role}">{speakerLabel({ speaker: role }, $settings.me_name, $liveThemName)}:</span>
              <span class="text">{$liveUnstable[role].text}</span>
            </div>
          {/if}
        {/each}
        {#if $liveTranscript.length === 0 && !$liveUnstable.me && !$liveUnstable.them}
          <p class="hint">{$t('live.empty')}</p>
        {/if}
      </div>
    </section>

    <section class="pane answer-pane" aria-label={$t('ghost.tabs')}>
      <div class="answer-head">
        <div class="tier-tabs" role="tablist" tabindex="-1" aria-label={$t('ghost.tabs')} on:keydown={onTabKeydown}>
          <button
            id="ghost-tab-quick"
            class="tier-tab"
            class:active={active === 'quick'}
            type="button"
            role="tab"
            aria-selected={active === 'quick'}
            aria-controls="ghost-tier-panel"
            tabindex={active === 'quick' ? 0 : -1}
            on:click={() => selectTab('quick')}
          >
            {$t('ghost.quick')}
          </button>
          <button
            id="ghost-tab-full"
            class="tier-tab"
            class:active={active === 'full'}
            type="button"
            role="tab"
            aria-selected={active === 'full'}
            aria-controls="ghost-tier-panel"
            tabindex={active === 'full' ? 0 : -1}
            on:click={() => selectTab('full')}
          >
            {$t('ghost.full')}
          </button>
        </div>
        <div class="answer-meta">
          <span class="tier-state">
            {#if slot.state === 'running'}
              <Loader2 class="spin" size={12} /> {$t('interview.asking')}
            {:else if slot.state === 'ready'}
              {$t('interview.ready')}
            {:else if slot.state === 'error'}
              <span class="danger-text">{$t('interview.errorTitle')}</span>
            {:else}
              {$t('ghost.ready')}
            {/if}
          </span>
          {#if slot.fallback_used}
            <span class="flag warn">{$t('ghost.fallbackActive')}</span>
          {/if}
          {#if slot.provider}
            <span>{$t('ghost.providerLabel')}: {slot.provider}</span>
          {/if}
          {#if resultModel}
            <span class="model-line">{$t('interview.historyModel', { model: displayModel(resultEntry?.model_name, resultModel, $t, 'questions.notFound') })}</span>
          {/if}
          {#if slot.submitted_question}
            <span class="job-line" title={slot.submitted_question}>
              {$t('interview.submittedLabel', { question: slot.submitted_question })}
            </span>
          {/if}
        </div>
      </div>

      <div class="answer-actions">
        {#if active === 'quick'}
          {#if quickSlot.state === 'running'}
            <button class="btn btn-ghost btn-sm" type="button" on:click={() => onAsk('quick')} disabled={!canQuick}>
              {$t('ghost.askAgain')}
            </button>
            <button class="btn btn-danger btn-sm" type="button" on:click={() => onCancel('quick')}>
              {$t('interview.cancel')}
            </button>
          {:else}
            <button class="btn btn-primary btn-sm" type="button" on:click={() => onAsk('quick')} disabled={!canQuick}>
              {$t(quickSlot.state === 'ready' ? 'ghost.askAgain' : 'ghost.getQuick')}
            </button>
            {#if quickSlot.state === 'error'}
              <button class="btn btn-ghost btn-sm" type="button" on:click={() => onRetry('quick')} disabled={actionBusy.quick}>
                {$t('interview.retry')}
              </button>
            {/if}
          {/if}
        {:else if fullAutostart && !fullHasWork}
          <button class="btn btn-primary btn-sm" type="button" on:click={() => onAsk('full')} disabled={!canFull}>
            {$t('ghost.getFull')}
          </button>
        {:else if fullSlot.state === 'running'}
          <button class="btn btn-danger btn-sm" type="button" on:click={() => onCancel('full')}>
            {$t('interview.cancel')}
          </button>
        {:else if fullSlot.state === 'error'}
          <button class="btn btn-ghost btn-sm" type="button" on:click={() => onRetry('full')} disabled={actionBusy.full}>
            {$t('interview.retry')}
          </button>
        {:else if fullSlot.state === 'ready'}
          {#if !fullAutostart}
            <button class="btn btn-primary btn-sm" type="button" on:click={() => onAsk('full')} disabled={!canFull}>
              {$t('ghost.askAgain')}
            </button>
          {/if}
        {:else if fullAutostart && fullHasWork}
          <span class="hint">{$t('ghost.fullAutoNote')}</span>
        {:else}
          <button class="btn btn-primary btn-sm" type="button" on:click={() => onAsk('full')} disabled={!canFull}>
            {$t('ghost.getFull')}
          </button>
        {/if}
        {#if !hasQuestion}
          <span class="hint">{$t('interview.waitTranscript')}</span>
        {/if}
      </div>

      <div
        class="answer-body"
        id="ghost-tier-panel"
        role="tabpanel"
        aria-labelledby={`ghost-tab-${active}`}
      >
        {#if hasDraft}
          <article class="answer-card" aria-live="off">
            <div class="eyebrow accent">{$t('interview.answerLabel')}</div>
            {#if draftAnswer}<p class="answer-main">{draftAnswer}</p>{/if}
            {#if draftDetails}
              <details class="answer-details">
                <summary>{$t('interview.detailsLabel')}</summary>
                <p>{draftDetails}</p>
              </details>
            {/if}
          </article>
        {/if}

        {#if showPrior && priorEntry}
          <article class="answer-card previous" aria-live="off">
            <div class="eyebrow">{$t('ghost.previousAnswer')}</div>
            {#if entryAnswer(priorEntry)}<p class="answer-main">{entryAnswer(priorEntry)}</p>{/if}
            {#if entryDetails(priorEntry)}
              <details class="answer-details">
                <summary>{$t('interview.detailsLabel')}</summary>
                <p>{entryDetails(priorEntry)}</p>
              </details>
            {/if}
            <p class="hint history-model">{$t('interview.historyModel', { model: entryModel(priorEntry) })}</p>
          </article>
        {/if}

        {#if slot.state === 'running' && !hasDraft}
          <div class="hint drafting" role="status">
            <span class="typing" aria-hidden="true"><span></span><span></span><span></span></span>
            {$t('interview.asking')}
          </div>
        {/if}

        {#if slot.state === 'error' || actionError[active]}
          <div class="notice danger ghost-error" role="alert">
            <div>
              <strong>{$t('interview.errorTitle')}</strong>
              <span>{$msg(slot.error || actionError[active])}</span>
            </div>
            {#if slot.state === 'error' && interactive}
              <button class="btn btn-ghost btn-sm" type="button" on:click={() => onRetry(active)} disabled={actionBusy[active]}>
                {$t('interview.retry')}
              </button>
            {/if}
          </div>
        {/if}

        {#if tierHistory.length}
          <details class="ghost-history">
            <summary>{$t('interview.historyTitle')} ({tierHistory.length})</summary>
            <ul class="history-list">
              {#each tierHistory as entry, index (entryKey(entry, index))}
                <li>
                  <details class="history-item">
                    <summary>{entry.question || ''}</summary>
                    <div class="history-body">
                      {#if entryAnswer(entry)}<p class="history-answer">{entryAnswer(entry)}</p>{/if}
                      {#if entryDetails(entry)}
                        <details class="answer-details">
                          <summary>{$t('interview.detailsLabel')}</summary>
                          <p>{entryDetails(entry)}</p>
                        </details>
                      {/if}
                      <p class="hint history-model">{$t('interview.historyModel', { model: entryModel(entry) })}</p>
                    </div>
                  </details>
                </li>
              {/each}
            </ul>
          </details>
        {:else if !hasDraft && !showPrior && slot.state !== 'running' && slot.state !== 'error'}
          <p class="hint">{$t('interview.emptyHistory')}</p>
        {/if}
      </div>
    </section>
  </div>
</section>

<style>
  .ghost-panel {
    position: relative;
    display: flex;
    flex-direction: column;
    width: 100%;
    height: 100%;
    min-width: 0;
    min-height: 0;
    overflow: hidden;
    color: var(--text);
    background: var(--bg-elev);
    border: 1px solid var(--border);
  }
  /* Only the surface carries the saved alpha. Text, borders and controls stay
     fully opaque; the fallback declaration keeps the panel readable when a
     background color-mix is unsupported. */
  .ghost-panel:not(.opaque) {
    background: color-mix(
      in srgb,
      var(--bg-elev) calc(var(--ghost-opacity, 85) * 1%),
      transparent
    );
  }
  .ghost-enter-notice {
    position: absolute;
    z-index: 45;
    top: 10px;
    left: 50%;
    transform: translateX(-50%);
    max-width: calc(100% - 24px);
    margin: 0;
    padding: 7px 12px;
    border: 1px solid var(--accent-border-mid);
    border-radius: var(--radius-md);
    background: var(--bg-elev-2);
    box-shadow: var(--shadow);
    color: var(--text);
    font-size: var(--font-size-control);
    pointer-events: none;
  }

  .ghost-bar {
    flex: 0 0 auto;
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px 12px;
    padding: 9px 12px;
    border-bottom: 1px solid var(--border);
    background: var(--surface-subtle);
  }
  .transport {
    display: flex;
    align-items: center;
    gap: 8px;
    min-width: 0;
  }
  .ghost-state {
    color: var(--text-dim);
    font-family: var(--font-mono);
    font-size: var(--font-size-caption);
    white-space: nowrap;
  }
  .question-flag { color: var(--success-text); }

  .tier-select {
    display: flex;
    align-items: center;
    gap: 6px;
    min-width: 0;
  }
  .dropdown-slot { width: 132px; }
  .dropdown-slot :global(.dropdown) { width: 100%; }

  .tool-group {
    display: flex;
    align-items: center;
    gap: 6px;
    flex-wrap: wrap;
    margin-left: auto;
  }
  .ghost-exit { margin-left: 2px; }
  .tool-group .btn-icon,
  .help-head .btn-icon { padding: 0; flex-shrink: 0; }
  .tool-group .btn-icon :global(svg),
  .help-head .btn-icon :global(svg) { flex-shrink: 0; }

  .ghost-flags {
    flex: 0 0 auto;
    display: flex;
    flex-wrap: wrap;
    gap: 4px 14px;
    padding: 6px 12px;
    border-bottom: 1px solid var(--border);
    font-size: var(--font-size-caption);
  }
  .flag {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    color: var(--text-dim);
  }
  .flag.ok { color: var(--success-text); }
  .flag.warn { color: var(--warning-text); }
  .flag.danger { color: var(--danger-text); }
  .dot {
    width: 5px;
    height: 5px;
    border-radius: var(--radius-full);
    background: currentColor;
    flex: 0 0 auto;
  }

  .ghost-body {
    flex: 1 1 auto;
    min-height: 0;
    display: grid;
    grid-template-columns: minmax(0, 1fr) minmax(0, 1.15fr);
  }
  .pane {
    min-width: 0;
    min-height: 0;
    display: flex;
    flex-direction: column;
  }
  .conversation-pane { border-right: 1px solid var(--border); }
  .pane-head {
    flex: 0 0 auto;
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: 8px;
    padding: 8px 12px;
    border-bottom: 1px solid var(--border);
  }
  .conversation-list {
    flex: 1 1 auto;
    min-height: 0;
    overflow-y: auto;
    padding: 10px 12px 14px;
    display: flex;
    flex-direction: column;
    gap: 7px;
    user-select: text;
    -webkit-user-select: text;
  }
  .line {
    display: flex;
    gap: 7px;
    font-size: var(--font-size-body);
    line-height: 1.45;
  }
  .speaker {
    flex: 0 0 auto;
    font-weight: var(--font-weight-semibold);
  }
  .speaker.me { color: var(--me-color); }
  .speaker.them { color: var(--them-color); }
  .speaker.unknown { color: var(--text-dim); }
  .text { color: var(--text); }
  .line.unstable { color: var(--text-dim); font-style: italic; }
  .line.unstable .text { color: var(--text-dim); }

  .answer-head {
    flex: 0 0 auto;
    padding: 8px 12px 0;
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  .tier-tabs {
    display: flex;
    gap: 2px;
    border-bottom: 1px solid var(--border);
  }
  .tier-tab {
    padding: 7px 10px;
    border: 0;
    border-bottom: 2px solid transparent;
    background: transparent;
    color: var(--text-dim);
    font: inherit;
    font-size: var(--font-size-control);
    font-weight: var(--font-weight-semibold);
    cursor: pointer;
  }
  .tier-tab:hover { color: var(--text); }
  .tier-tab.active {
    color: var(--accent-ink);
    border-bottom-color: var(--accent);
  }
  .tier-tab:focus-visible {
    outline: 2px solid var(--accent);
    outline-offset: -2px;
    border-radius: var(--radius-sm);
  }
  .answer-meta {
    display: flex;
    flex-wrap: wrap;
    gap: 3px 12px;
    padding-bottom: 8px;
    color: var(--text-dim);
    font-size: var(--font-size-caption);
  }
  .tier-state {
    display: inline-flex;
    align-items: center;
    gap: 5px;
  }
  .danger-text { color: var(--danger-text); }
  .job-line {
    min-width: 0;
    max-width: 100%;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .answer-actions {
    flex: 0 0 auto;
    display: flex;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
    padding: 8px 12px;
    border-bottom: 1px solid var(--border);
  }
  .answer-body {
    flex: 1 1 auto;
    min-height: 0;
    overflow-y: auto;
    padding: 12px;
    display: flex;
    flex-direction: column;
    gap: 10px;
    user-select: text;
    -webkit-user-select: text;
  }

  .answer-card {
    padding: 11px 12px;
    border: 1px solid var(--border);
    border-radius: var(--radius-md);
    background: var(--surface-subtle);
  }
  .answer-card.previous { background: transparent; }
  .answer-main {
    margin: 6px 0 0;
    white-space: pre-wrap;
    overflow-wrap: anywhere;
    font-size: var(--font-size-subheading);
    letter-spacing: var(--tracking-head);
    line-height: var(--line-height-body);
  }
  .answer-details { margin-top: 8px; }
  .answer-details summary,
  .ghost-history > summary,
  .history-item > summary {
    cursor: pointer;
    color: var(--accent-ink);
    font-size: var(--font-size-control);
    font-weight: var(--font-weight-semibold);
  }
  .answer-details summary:focus-visible,
  .ghost-history > summary:focus-visible,
  .history-item > summary:focus-visible {
    outline: 2px solid var(--accent);
    outline-offset: 2px;
    border-radius: var(--radius-sm);
  }
  .answer-details p,
  .history-answer {
    margin: 6px 0 0;
    white-space: pre-wrap;
    overflow-wrap: anywhere;
    font-size: var(--font-size-body);
    line-height: var(--line-height-body);
  }
  .history-model { margin: 8px 0 0; }

  .drafting { display: flex; align-items: center; gap: 8px; }
  .typing { display: inline-flex; gap: 3px; }
  .typing span {
    width: 5px;
    height: 5px;
    border-radius: var(--radius-full);
    background: var(--text-dim);
    animation: blink 1.1s infinite ease-in-out;
  }
  .typing span:nth-child(2) { animation-delay: 0.18s; }
  .typing span:nth-child(3) { animation-delay: 0.36s; }
  @keyframes blink {
    0%, 100% { opacity: 0.25; }
    50% { opacity: 1; }
  }

  .ghost-error {
    padding: 10px 11px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    flex-wrap: wrap;
    gap: 10px;
    font-size: var(--font-size-control);
    overflow-wrap: anywhere;
  }
  .ghost-error div {
    min-width: 0;
    flex: 1 1 180px;
    display: flex;
    flex-direction: column;
    gap: 2px;
  }

  .ghost-history {
    padding-top: 2px;
  }
  .history-list {
    margin: 6px 0 0;
    padding: 0;
    list-style: none;
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  .history-item {
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    padding: 7px 9px;
  }
  .history-item > summary { color: var(--text); }
  .history-body { padding-top: 4px; }

  .ghost-help {
    position: absolute;
    z-index: 40;
    top: 54px;
    right: 12px;
    width: min(430px, calc(100% - 24px));
    max-height: 70vh;
    overflow-y: auto;
    display: flex;
    flex-direction: column;
    gap: 8px;
    padding: 14px;
    background: var(--bg-elev);
    border: 1px solid var(--border);
    border-radius: var(--radius-md);
    box-shadow: var(--shadow);
    font-size: var(--font-size-control);
  }
  .ghost-help:focus-visible {
    outline: 2px solid var(--accent);
    outline-offset: 2px;
  }
  .help-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
  }
  .help-section { display: flex; flex-direction: column; gap: 6px; margin-top: 2px; }
  .help-keys {
    margin: 0;
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto;
    gap: 5px 12px;
  }
  .help-keys div { display: contents; }
  .help-keys dt { color: var(--text-dim); }
  .help-keys dd {
    margin: 0;
    font-family: var(--font-mono);
    color: var(--text);
    white-space: nowrap;
  }

  @media (max-width: 760px) {
    .ghost-body {
      grid-template-columns: minmax(0, 1fr);
      grid-template-rows: minmax(150px, 1fr) minmax(230px, 1.2fr);
    }
    .conversation-pane {
      border-right: 0;
      border-bottom: 1px solid var(--border);
    }
    .tool-group { margin-left: 0; }
  }

  @media (prefers-reduced-motion: reduce) {
    .typing span { animation: none; opacity: 0.7; }
  }
  :global(.motion-off) .typing span { animation: none; opacity: 0.7; }
</style>

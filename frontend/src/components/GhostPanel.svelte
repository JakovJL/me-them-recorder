<script>
  import { afterUpdate, onMount, tick } from 'svelte';
  import { GripVertical, Info, Keyboard, LogOut, MousePointer2, X } from 'lucide-svelte';
  import {
    recState, liveTranscript, liveUnstable, interviewSession, settings, liveThemName,
    transcriptionState, recordingSaves,
    dismissedInterviewKnowledgeSession,
  } from '../lib/store.js';
  import { call } from '../lib/bridge.js';
  import {
    ghostState, activeGhostTier, setGhostMode, askTier, retryTier, cancelTier,
    setGhostClickThrough, setGhostOpacity, ghostTierSlot, ghostTierHistory,
    ghostHasCurrentFull, ghostHasCompletedQuick, clampGhostOpacity, ghostHelpToggle, consumeGhostHelp,
    retryGhostHotkeys, ghostActionContext, noteGhostUiEvent, nextGhostHold,
  } from '../lib/ghost.js';
  import { start, stop } from '../lib/recorder.js';
  import { latestLiveThemBlock, fullMode } from '../lib/interview.js';
  import { knowledgeWarningCount } from '../lib/interview-knowledge.js';
  import { createGhostFollow, GHOST_FOLLOW_BOTTOM_PX } from '../lib/ghost-follow.js';
  import { motionReduced } from '../lib/motion.js';
  import { speakerLabel } from '../lib/speaker.js';
  import { t, nt, msg } from '../lib/i18n.svelte.js';
  import GhostAnswer from './GhostAnswer.svelte';
  import RecordingSaveStatus from './RecordingSaveStatus.svelte';

  // Compact two-column ghost overlay: live conversation on the left, the two
  // independent answer tiers on the right. Quick, Full and Both are pure
  // presentation choices; provider/model routing lives in preparation. Native
  // hotkeys stay entirely in the backend; this component never registers a
  // general keyboard shortcut.
  const FIT_DEBOUNCE_MS = 120;
  const FIT_EPSILON = 2;
  const MIN_BODY_HEIGHT = 120;
  const ANSWER_PADDING = 20;
  // Upper bound of the smooth return animation; afterwards scroll events are
  // the reader's again even if the animation was interrupted.
  const AUTO_SCROLL_GUARD_MS = 1200;

  $: session = $interviewSession;
  $: knowledgeIssues = session.active && session.session_id !== $dismissedInterviewKnowledgeSession
    ? knowledgeWarningCount(session.knowledge) : 0;
  $: if ($dismissedInterviewKnowledgeSession && !session.active && session.session_id === $dismissedInterviewKnowledgeSession) dismissedInterviewKnowledgeSession.set('');
  $: quickSlot = ghostTierSlot(session, 'quick');
  $: fullSlot = ghostTierSlot(session, 'full');
  $: quickHistory = ghostTierHistory(session, 'quick');
  $: fullHistory = ghostTierHistory(session, 'full');
  $: capturing = $recState === 'recording' || $recState === 'paused';
  $: saving = $recState === 'saving' || $recState === 'save_error';
  $: startBlocked = saving || $transcriptionState === 'running';
  $: interactive = capturing && session.active === true;
  // The current gray interviewer tail can make an answer ready; only an
  // explicit click or hotkey sends it to the provider.
  $: liveQuestion = latestLiveThemBlock($liveTranscript, $liveUnstable).trim();
  $: hasQuestion = Boolean(liveQuestion);
  $: selectedFullMode = fullMode(session.profile);
  $: fullAutostart = selectedFullMode !== 'standalone';
  $: quickForFull = ghostHasCompletedQuick(session) || quickSlot.state === 'running';
  $: fullModeHint = $t(`interview.prompts.${selectedFullMode}Hint`);
  $: fullHasWork = ghostHasCurrentFull(session);
  $: canQuick = interactive && hasQuestion && !actionBusy.quick;
  $: canFull = interactive && !actionBusy.full
    && (fullAutostart ? !fullHasWork && (hasQuestion || quickForFull)
      : hasQuestion && fullSlot.state !== 'running');
  $: captureReason = errorText($ghostState.capture_error);
  $: hotkeyErrors = $ghostState.hotkey_errors || [];
  $: hotkeyReason = hotkeyErrors
    .map(errorText)
    .filter(Boolean)
    .join(' · ') || $t('ghost.invalidSetting');
  $: opacity = clampGhostOpacity($ghostState.opacity);
  $: hasStatus = knowledgeIssues > 0 || $recordingSaves.length > 0 || Boolean(
    ($ghostState.enabled || session.enabled)
      ? !$ghostState.capture_excluded
        || hotkeyErrors.length > 0
        || !$ghostState.background_opacity_supported
        || ghostError
        || opacityError
      : ghostError || opacityError,
  );
  $: unstableKey = `${$liveUnstable.me?.text || ''}\u0000${$liveUnstable.them?.text || ''}`;
  // The window fits its height to the answer pane. While a new answer is being
  // drafted the pane keeps the height the previous answer had, so the window
  // does not shrink to a status line and grow back (it would break the
  // reader's concentration). Measured before the DOM updates, at the edge.
  $: tiersRunning = quickSlot.state === 'running' || fullSlot.state === 'running';
  $: syncAnswerHold(tiersRunning);

  let actionBusy = { quick: false, full: false };
  let actionError = { quick: '', full: '' };
  let ghostError = '';
  let ghostBusy = false;
  let clickThroughBusy = false;
  let hotkeyRetryBusy = false;
  let entryNotice = true;
  let viewMode = 'both';
  let focusedTier = $activeGhostTier === 'full' ? 'full' : 'quick';
  let activeUnsub = null;
  let firstActive = true;
  let suppressFocus = false;

  let opacityBusy = false;
  let opacityQueued = null;
  let opacityError = '';

  let hotkeysOpen = false;
  let hotkeysEl;
  let hotkeysBtnEl;
  let infoOpen = false;
  let infoEl;
  let infoBtnEl;
  let observedHotkeys = null;

  // Height fitting: measure intrinsic chrome and answer content only. The
  // transcript scroller is independently scrollable and never drives height.
  let headerEl;
  let headerHeight = 36;
  let statusEl;
  let answerHeadEl;
  let answerContentEl;
  let gripEl;
  let dragStart = null;
  let resizeObserver = null;
  let observedStatus = null;
  const observed = new Set();
  let fitTimer = null;
  let fitInFlight = false;
  let fitQueued = false;
  let lastFitHeight = -1;
  let holdHeight = 0;
  let holdWasRunning = false;
  let disposed = false;

  // Auto-follow owns only the conversation scroller, with a sticky bottom
  // (lib/ghost-follow.js). Wheel-up and a scrollbar drag flip the intent
  // synchronously (the scroll event arrives after live updates). Reaching the
  // bottom re-arms it, and so does the timed return once new text has waited
  // through a reading pause. A live text selection is never scrolled away.
  let listEl;
  const follow = createGhostFollow();
  let returnTimer = null;
  let autoScrolling = false;
  let autoScrollTimer = null;
  let autoScrollTop = 0;
  let pointerHeld = false;
  let prefersReducedMotion = false;
  let lastCount = -1;
  let lastUnstable = '';

  onMount(() => {
    const noticeTimer = setTimeout(() => { entryNotice = false; }, 1000);
    const motionMedia = typeof window !== 'undefined'
      ? window.matchMedia?.('(prefers-reduced-motion: reduce)')
      : null;
    const motionChanged = () => { prefersReducedMotion = Boolean(motionMedia?.matches); };
    motionChanged();
    motionMedia?.addEventListener?.('change', motionChanged);
    if (typeof window !== 'undefined') {
      window.addEventListener('mousedown', onWindowMousedown);
      window.addEventListener('keydown', onWindowKeydown);
      window.addEventListener('pointerup', onWindowPointerUp);
      window.addEventListener('pointercancel', onWindowPointerUp);
      // A release outside the overlay may never arrive; losing focus ends the
      // hold so the sticky bottom cannot stay blocked.
      window.addEventListener('blur', onWindowPointerUp);
    }
    if (typeof ResizeObserver !== 'undefined') {
      resizeObserver = new ResizeObserver(() => requestFit());
      observeElement(headerEl);
      observeElement(answerHeadEl);
      observeElement(answerContentEl);
      observeStatus(statusEl);
    }
    activeUnsub = activeGhostTier.subscribe((value) => {
      const tier = value === 'full' ? 'full' : 'quick';
      focusedTier = tier;
      if (firstActive) {
        firstActive = false;
        return;
      }
      // In single mode a native hotkey must reveal its tier; in Both it only
      // focuses/scrolls that answer without hiding the other one.
      if (viewMode !== 'both') viewMode = tier;
      if (suppressFocus) return;
      tick().then(() => focusTier(tier));
    });
    const helpUnsub = ghostHelpToggle.subscribe(() => {
      if (consumeGhostHelp() % 2 === 1) toggleHotkeys();
    });
    tick().then(() => requestFit(true));
    return () => {
      disposed = true;
      clearTimeout(noticeTimer);
      clearReturn();
      endAutoScroll();
      motionMedia?.removeEventListener?.('change', motionChanged);
      if (typeof window !== 'undefined') {
        window.removeEventListener('mousedown', onWindowMousedown);
        window.removeEventListener('keydown', onWindowKeydown);
        window.removeEventListener('pointerup', onWindowPointerUp);
        window.removeEventListener('pointercancel', onWindowPointerUp);
        window.removeEventListener('blur', onWindowPointerUp);
      }
      if (fitTimer) clearTimeout(fitTimer);
      fitTimer = null;
      resizeObserver?.disconnect();
      resizeObserver = null;
      observed.clear();
      activeUnsub?.();
      activeUnsub = null;
      helpUnsub();
      removeDragListeners();
    };
  });

  $: if (resizeObserver) observeStatus(statusEl);
  $: if (resizeObserver) observeHotkeys(hotkeysOpen ? hotkeysEl : null);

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

  function clearReturn() {
    if (returnTimer) clearTimeout(returnTimer);
    returnTimer = null;
  }

  function endAutoScroll() {
    autoScrolling = false;
    if (autoScrollTimer) clearTimeout(autoScrollTimer);
    autoScrollTimer = null;
  }

  function scheduleReturn() {
    clearReturn();
    if (disposed) return;
    const decision = follow.check({ selection: selectionActive() });
    if (decision.action === 'return') returnToLatest();
    else if (decision.action === 'wait') returnTimer = setTimeout(scheduleReturn, decision.delay);
  }

  function distanceFromBottom() {
    return listEl.scrollHeight - listEl.scrollTop - listEl.clientHeight;
  }

  function leaveHistory() {
    endAutoScroll();
    follow.leave();
    scheduleReturn();
  }

  function returnToLatest() {
    if (!listEl) return;
    follow.arrive();
    const smooth = !motionReduced($settings.animations, prefersReducedMotion);
    if (smooth && typeof listEl.scrollTo === 'function') {
      // Scroll events of our own animation are not the reader leaving again.
      endAutoScroll();
      autoScrolling = true;
      autoScrollTop = listEl.scrollTop;
      autoScrollTimer = setTimeout(onAutoScrollGuardEnd, AUTO_SCROLL_GUARD_MS);
      listEl.scrollTo({ top: listEl.scrollHeight, behavior: 'smooth' });
    } else {
      listEl.scrollTop = listEl.scrollHeight;
    }
  }

  function onAutoScrollGuardEnd() {
    autoScrollTimer = null;
    autoScrolling = false;
    // Content growth during the return scrolls to the bottom on its own, so
    // still being away here means the animation was interrupted.
    if (listEl && distanceFromBottom() > GHOST_FOLLOW_BOTTOM_PX) leaveHistory();
  }

  function onScroll() {
    if (!listEl) return;
    if (distanceFromBottom() <= GHOST_FOLLOW_BOTTOM_PX) {
      endAutoScroll();
      clearReturn();
      follow.arrive();
      scrollToBottom();
      return;
    }
    if (autoScrolling && listEl.scrollTop >= autoScrollTop - 1) {
      // Our return only moves down; any upward step is the reader (PageUp,
      // Home, assistive scrolling) taking the scroller back.
      autoScrollTop = listEl.scrollTop;
      return;
    }
    leaveHistory();
  }

  function onWheel(event) {
    // Wheel-up leaves at once; any wheel while away restarts the reading pause.
    if (event.deltaY < 0 || !follow.following) leaveHistory();
  }

  function onPointerDown(event) {
    // A held pointer (scrollbar drag or a selection in progress) postpones the
    // return until it is released anywhere in the window.
    pointerHeld = true;
    follow.hold(true);
    if (autoScrolling && listEl) {
      // Pressing on the text mid-return stops the animation under the
      // pointer, so a selection that starts now is not scrolled away.
      listEl.scrollTop = listEl.scrollTop;
      leaveHistory();
    } else if (event.pointerType === 'touch' || event.target === listEl) {
      endAutoScroll();
      follow.leave();
    }
  }

  function onWindowPointerUp() {
    if (!pointerHeld) return;
    pointerHeld = false;
    follow.hold(false);
    scheduleReturn();
  }

  afterUpdate(() => {
    if (!listEl) return;
    if ($liveTranscript.length === lastCount && unstableKey === lastUnstable) return;
    lastCount = $liveTranscript.length;
    lastUnstable = unstableKey;
    if (follow.noteContent() === 'scroll') {
      scrollToBottom();
      return;
    }
    scheduleReturn();
  });

  async function onStart() {
    if (capturing || startBlocked) return;
    await start('button');
  }

  async function onStop() {
    if (!capturing) return;
    await stop('button');
  }

  // Trace-only context (INT-014): what this press saw on screen.
  function uiContext() {
    return ghostActionContext('button', { tail: $liveUnstable?.them?.text || '', block: liveQuestion });
  }

  async function onAsk(tier) {
    const target = tier === 'full' ? 'full' : 'quick';
    activeGhostTier.set(target);
    // Alt+2/Full with autostart on focuses the existing generation instead of
    // creating a third request. The same guard applies to the button.
    if (target === 'full' && fullAutostart && fullHasWork) {
      noteGhostUiEvent({ type: 'open_full', tier: 'full', request_id: fullSlot.request_id, attempt_id: fullSlot.attempt_id });
      return;
    }
    if (actionBusy[target] || !interactive || !(target === 'full' ? canFull : hasQuestion)) return;
    actionBusy = { ...actionBusy, [target]: true };
    actionError = { ...actionError, [target]: '' };
    try {
      const reply = await askTier(target, uiContext());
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
      const reply = await retryTier(target, uiContext());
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
    const reply = await cancelTier(target, uiContext());
    if (reply?.ok === false) {
      actionError = {
        ...actionError,
        [target]: reply.error || { key: 'ghost.invalidSetting', params: {} },
      };
    }
  }

  async function onRetryHotkeys() {
    if (hotkeyRetryBusy) return;
    hotkeyRetryBusy = true;
    try {
      await retryGhostHotkeys();
    } finally {
      hotkeyRetryBusy = false;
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

  function stepOpacity(delta) {
    const current = clampGhostOpacity($ghostState.opacity);
    const next = clampGhostOpacity(current + delta);
    if (next === current) return;
    opacityError = '';
    opacityQueued = next;
    if (!opacityBusy) runOpacityQueue();
  }

  // One bridge request at a time; a burst of presses collapses to the latest
  // requested value. A refusal restores the authoritative store value through
  // setGhostOpacity and stays visible in the compact status line.
  async function runOpacityQueue() {
    opacityBusy = true;
    try {
      while (opacityQueued !== null) {
        const value = opacityQueued;
        opacityQueued = null;
        const reply = await setGhostOpacity(value);
        if (reply?.ok === false) {
          opacityError = reply.error || { key: 'ghost.opacityUnavailable', params: {} };
          opacityQueued = null;
          return;
        }
      }
    } finally {
      opacityBusy = false;
    }
  }

  function syncAnswerHold(running) {
    const measured = answerContentEl ? elementHeight(answerContentEl) : 0;
    holdHeight = nextGhostHold(holdWasRunning, running, measured, holdHeight);
    holdWasRunning = running;
  }

  function setView(mode) {
    const next = mode === 'quick' || mode === 'full' ? mode : 'both';
    if (next === viewMode) return;
    viewMode = next;
    // Another view has another natural height; hold it again at the next run.
    holdHeight = 0;
    noteGhostUiEvent({ type: 'view', mode: next });
    if (next !== 'both') {
      // The view button keeps focus; a native hotkey still focuses the pane.
      suppressFocus = true;
      activeGhostTier.set(next);
      suppressFocus = false;
    }
    tick().then(() => requestFit());
  }

  function focusTier(tier) {
    if (disposed || typeof document === 'undefined') return;
    const el = document.getElementById(`ghost-tier-${tier}`);
    if (!el) return;
    const active = document.activeElement;
    if (active && el.contains(active)) return;
    el.focus?.({ preventScroll: true });
    el.scrollIntoView?.({ block: 'nearest' });
  }

  function toggleHotkeys() {
    infoOpen = false;
    hotkeysOpen = !hotkeysOpen;
    if (hotkeysOpen) {
      tick().then(() => hotkeysEl?.focus());
    } else {
      hotkeysBtnEl?.focus();
    }
    requestFit(true);
  }

  function closeHotkeys() {
    if (!hotkeysOpen) return;
    hotkeysOpen = false;
    hotkeysBtnEl?.focus();
    requestFit(true);
  }

  function toggleInfo() {
    hotkeysOpen = false;
    infoOpen = !infoOpen;
    if (infoOpen) tick().then(() => infoEl?.focus());
    else infoBtnEl?.focus();
    requestFit(true);
  }

  function closeInfo() {
    if (!infoOpen) return;
    infoOpen = false;
    infoBtnEl?.focus();
  }

  function onWindowMousedown(event) {
    if (hotkeysOpen && !hotkeysEl?.contains(event.target) && !hotkeysBtnEl?.contains(event.target)) closeHotkeys();
    if (infoOpen && !infoEl?.contains(event.target) && !infoBtnEl?.contains(event.target)) closeInfo();
  }

  function onWindowKeydown(event) {
    if (event.key === 'Escape' && hotkeysOpen) {
      event.stopPropagation();
      closeHotkeys();
    } else if (event.key === 'Escape' && infoOpen) {
      event.stopPropagation();
      closeInfo();
    }
  }

  function onHeaderMousedown(event) {
    if (event.button !== 0) return;
    // Only the grip or genuinely empty header space moves the window; never a
    // button, input, label or text inside the chrome.
    const onGrip = Boolean(gripEl && gripEl.contains(event.target));
    if (event.target !== headerEl && !onGrip) return;
    event.preventDefault();
    dragStart = { x: event.clientX, y: event.clientY };
    if (typeof window !== 'undefined') {
      window.addEventListener('mousemove', onWindowDrag, true);
      window.addEventListener('mouseup', onWindowDragEnd, true);
    }
  }

  function onWindowDrag(event) {
    if (!dragStart) return;
    const dx = event.screenX - dragStart.x;
    const dy = event.screenY - dragStart.y;
    const bridge = typeof window !== 'undefined' ? window.pywebview : null;
    if (typeof bridge?._jsApiCallback === 'function') {
      bridge._jsApiCallback('pywebviewMoveWindow', [dx, dy], 'move');
    }
  }

  function onWindowDragEnd() {
    dragStart = null;
    removeDragListeners();
  }

  function removeDragListeners() {
    if (typeof window === 'undefined') return;
    window.removeEventListener('mousemove', onWindowDrag, true);
    window.removeEventListener('mouseup', onWindowDragEnd, true);
  }

  function onGripKeydown(event) {
    if (event.key !== 'Enter' && event.key !== ' ') return;
    event.preventDefault();
    call('begin_ghost_drag', true);
  }

  function observeElement(el) {
    if (!resizeObserver || !el || observed.has(el)) return;
    observed.add(el);
    resizeObserver.observe(el);
  }

  function observeStatus(el) {
    if (!resizeObserver || observedStatus === el) return;
    if (observedStatus) {
      resizeObserver.unobserve(observedStatus);
      observed.delete(observedStatus);
    }
    observedStatus = el;
    observeElement(el);
    requestFit();
  }

  function observeHotkeys(el) {
    if (observedHotkeys === el) return;
    if (observedHotkeys) {
      resizeObserver.unobserve(observedHotkeys);
      observed.delete(observedHotkeys);
    }
    observedHotkeys = el;
    observeElement(el);
    requestFit(true);
  }

  function elementHeight(el) {
    if (!el) return 0;
    const rect = typeof el.getBoundingClientRect === 'function'
      ? el.getBoundingClientRect().height : 0;
    return Math.max(rect || 0, el.offsetHeight || 0);
  }

  function measureGhostHeight() {
    if (!headerEl) return 0;
    const header = elementHeight(headerEl);
    headerHeight = header;
    const status = elementHeight(statusEl);
    const toolbar = elementHeight(answerHeadEl);
    const content = answerContentEl
      ? Math.max(
          elementHeight(answerContentEl),
          Number.isFinite(answerContentEl.scrollHeight) ? answerContentEl.scrollHeight : 0,
        )
      : 0;
    const body = Math.max(MIN_BODY_HEIGHT, Math.ceil(content + ANSWER_PADDING));
    const sheet = hotkeysOpen ? header + elementHeight(hotkeysEl) + 12 : 0;
    return Math.ceil(Math.max(header + status + toolbar + body + 2, sheet));
  }

  function requestFit(immediate = false) {
    if (disposed) return;
    if (fitTimer) clearTimeout(fitTimer);
    fitTimer = setTimeout(() => {
      fitTimer = null;
      flushFit();
    }, immediate ? 0 : FIT_DEBOUNCE_MS);
  }

  async function flushFit() {
    if (disposed) return;
    if (fitInFlight) {
      fitQueued = true;
      return;
    }
    const height = measureGhostHeight();
    if (!Number.isFinite(height) || height <= 0) return;
    if (lastFitHeight > 0 && Math.abs(height - lastFitHeight) < FIT_EPSILON) return;
    fitInFlight = true;
    lastFitHeight = height;
    try {
      const ratio = typeof window !== 'undefined' && Number.isFinite(window.devicePixelRatio)
        ? window.devicePixelRatio
        : 1;
      // Presentation-only: the reply is not folded into ghostState and never
      // triggers another measurement or resize feedback.
      await call('fit_ghost_height', height, ratio || 1);
    } catch {
      // Hosts without the resize bridge keep their current native height.
    } finally {
      fitInFlight = false;
      if (fitQueued) {
        fitQueued = false;
        requestFit();
      }
    }
  }

  // Right-edge width handle: the native window grows from its right edge and
  // the answer column takes the extra width (the transcript keeps its own), so
  // a long answer spreads in width instead of height. Like height fitting it
  // keeps one request in flight and sends only the latest width; the width is
  // saved with the rest of the geometry when Ghost mode ends.
  const WIDTH_STEP = 40;
  // Native lower bound (ghost_window.py ``_clamp``) in CSS pixels.
  const GHOST_MIN_WIDTH = 520;
  let windowWidth = 0;
  // aria-valuemax only; the native side clamps to the Ghost monitor itself.
  $: widthMax = typeof window !== 'undefined' && window.screen
    ? Math.max(window.screen.availWidth, windowWidth)
    : windowWidth;
  let widthDrag = null;
  let widthQueued = null;
  let widthInFlight = false;

  function requestWidth(width) {
    if (!Number.isFinite(width)) return;
    widthQueued = Math.round(width);
    if (!widthInFlight) flushWidth();
  }

  async function flushWidth() {
    if (disposed || widthQueued === null) return;
    const width = widthQueued;
    widthQueued = null;
    widthInFlight = true;
    try {
      const ratio = typeof window !== 'undefined' && Number.isFinite(window.devicePixelRatio)
        ? window.devicePixelRatio
        : 1;
      await call('resize_ghost_width', width, ratio || 1);
    } catch {
      // Hosts without the resize bridge keep their current native width.
    } finally {
      widthInFlight = false;
      if (widthQueued !== null) flushWidth();
    }
  }

  function onWidthPointerDown(event) {
    if (event.button !== 0) return;
    event.preventDefault();
    widthDrag = { x: event.screenX, width: windowWidth };
    event.currentTarget.setPointerCapture?.(event.pointerId);
  }

  function onWidthPointerMove(event) {
    if (!widthDrag) return;
    // A release that never reached us (window hidden mid-drag) ends the drag
    // instead of letting a plain hover resize the window later.
    if (!(event.buttons & 1)) {
      widthDrag = null;
      return;
    }
    requestWidth(widthDrag.width + event.screenX - widthDrag.x);
  }

  function onWidthPointerUp(event) {
    if (!widthDrag) return;
    widthDrag = null;
    event.currentTarget.releasePointerCapture?.(event.pointerId);
  }

  function onWidthCaptureLost() {
    widthDrag = null;
  }

  function onWidthKeydown(event) {
    if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
    event.preventDefault();
    requestWidth(windowWidth + (event.key === 'ArrowRight' ? WIDTH_STEP : -WIDTH_STEP));
  }
</script>

<svelte:window bind:innerWidth={windowWidth} />

<section
  class="ghost-panel"
  class:opaque={!$ghostState.background_opacity_supported}
  style="--ghost-opacity: {$ghostState.opacity}; --ghost-header-height: {headerHeight}px"
  aria-label={$t('ghost.title')}
>
  {#if entryNotice}
    <p class="ghost-enter-notice" role="status">{$t('ghost.activeNotice')}</p>
  {/if}
  <header class="ghost-bar" bind:this={headerEl} role="presentation" on:mousedown={onHeaderMousedown}>
    <div
      class="ghost-drag-handle"
      bind:this={gripEl}
      role="button"
      tabindex="0"
      aria-label={$t('ghost.moveWindow')}
      title={$t('ghost.moveWindow')}
      on:keydown={onGripKeydown}
      on:click={(event) => { if (event.detail === 0) call('begin_ghost_drag', true); }}
    ><GripVertical size={14} /></div>
    <div class="transport">
      {#if capturing}
        <button class="btn btn-danger btn-sm" type="button" on:click={onStop}>
          {$t('ghost.stop')}
        </button>
      {:else}
        <button class="btn btn-primary btn-sm" type="button" on:click={onStart} disabled={startBlocked}
          aria-busy={saving}
          title={startBlocked ? $t($transcriptionState === 'running' ? 'error.waitTranscription' : 'error.waitSavePrevious') : undefined}>
          {$t('ghost.start')}
        </button>
      {/if}
    </div>

    <div class="opacity-controls" role="group" aria-label={$t('ghost.opacity')}>
      <button
        class="btn btn-icon btn-sm"
        type="button"
        aria-label={$t('ghost.opacityDown')}
        title={$t('ghost.opacityDown')}
        disabled={opacity <= 20}
        on:click={() => stepOpacity(-5)}
      >&minus;</button>
      <span class="opacity-value" aria-live="polite" aria-atomic="true">
        {$t('ghost.opacityValue', { value: opacity })}
      </span>
      <button
        class="btn btn-icon btn-sm"
        type="button"
        aria-label={$t('ghost.opacityUp')}
        title={$t('ghost.opacityUp')}
        disabled={opacity >= 100}
        on:click={() => stepOpacity(5)}
      >+</button>
    </div>

    <div class="tool-group">
      <button
        bind:this={hotkeysBtnEl}
        class="btn btn-ghost btn-sm ghost-hotkeys-button"
        type="button"
        aria-expanded={hotkeysOpen}
        aria-controls="ghost-hotkeys"
        on:click={toggleHotkeys}
      >
        <Keyboard size={13} />
        {$t('ghost.hotkeysButton')}
        {#if $settings.interview_hotkey_help}<kbd>{bindingLabel($settings.interview_hotkey_help)}</kbd>{/if}
      </button>
      <button bind:this={infoBtnEl} class="btn btn-ghost btn-sm ghost-info-button" type="button" aria-label={$t('ghost.infoButton')} title={$t('ghost.infoButton')} aria-expanded={infoOpen} aria-controls="ghost-info" on:click={toggleInfo}><Info size={14} /></button>
      <button
        class="btn btn-ghost btn-sm"
        type="button"
        aria-label={$t('ghost.actionClickThrough')}
        aria-pressed={$ghostState.click_through}
        disabled={clickThroughBusy || !$ghostState.visible}
        title={!$ghostState.visible
          ? $t('ghost.clickThroughUnavailable')
          : $t('ghost.clickThroughNote')}
        on:click={onClickThrough}
      >
        <MousePointer2 size={14} />
      </button>
      <button class="btn btn-ghost btn-sm ghost-exit" type="button" aria-label={$t('ghost.exit')} title={$t('ghost.exit')} on:click={exitGhost} disabled={ghostBusy}>
        <LogOut size={13} />
      </button>
    </div>
  </header>

  {#if hasStatus}
    <div class="ghost-status" bind:this={statusEl}>
      {#if knowledgeIssues}
        <div class="ghost-knowledge">
          <span>{$nt('knowledge.warning', knowledgeIssues, { count: knowledgeIssues })}</span>
          <button class="btn btn-icon btn-sm" type="button" aria-label={$t('knowledge.dismiss')} title={$t('knowledge.dismiss')} on:click={() => dismissedInterviewKnowledgeSession.set(session.session_id)}><X size={12} /></button>
        </div>
      {/if}
      <RecordingSaveStatus />
      {#if !$ghostState.capture_excluded}
        {#if captureReason}
          <span class="flag danger" role="alert">{$t('ghost.captureFailed', { reason: captureReason })}</span>
        {:else if $ghostState.enabled || session.enabled}
          <span class="flag warn">{$t('ghost.capturePending')}</span>
        {/if}
      {/if}
      {#if hotkeyErrors.length}
        <span class="flag danger" role="alert">{$t('ghost.hotkeyFailed', { keys: hotkeyReason })}</span>
        <button
          class="btn btn-ghost btn-sm hotkey-retry"
          type="button"
          disabled={hotkeyRetryBusy}
          aria-busy={hotkeyRetryBusy}
          on:click={onRetryHotkeys}
        >{$t('ghost.retryHotkeys')}</button>
      {/if}
      {#if !$ghostState.background_opacity_supported}
        <span class="flag warn">{$t('ghost.opacityUnavailable')}</span>
      {/if}
      {#if ghostError}
        <span class="flag danger" role="alert">{$msg(ghostError)}</span>
      {/if}
      {#if opacityError}
        <span class="flag danger" role="alert">{$msg(opacityError)}</span>
      {/if}
    </div>
  {/if}

  {#if hotkeysOpen}
    <div
      bind:this={hotkeysEl}
      class="ghost-hotkeys"
      id="ghost-hotkeys"
      role="dialog"
      aria-label={$t('ghost.actionHelp')}
      tabindex="-1"
    >
      <div class="hotkeys-head">
        <strong>{$t('ghost.hotkeysButton')}</strong>
        <button class="btn btn-icon btn-sm" type="button" on:click={closeHotkeys} aria-label={$t('ghost.hotkeysClose')} title={$t('ghost.hotkeysClose')}>
          <X size={14} />
        </button>
      </div>
      <section class="hotkeys-section" aria-label={$t('ghost.actionHelp')}>
        <dl class="hotkeys-list">
          <div><dt>{$t('ghost.actionQuick')}</dt><dd>{bindingLabel($settings.interview_hotkey_quick_answer)}</dd></div>
          <div><dt>{$t('ghost.actionFull')}</dt><dd>{bindingLabel($settings.interview_hotkey_full_answer)}</dd></div>
          <div><dt>{$t('ghost.actionWindow')}</dt><dd>{bindingLabel($settings.interview_hotkey_window)}</dd></div>
          <div><dt>{$t('ghost.actionClickThrough')}</dt><dd>{bindingLabel($settings.interview_hotkey_click_through)}</dd></div>
          <div><dt>{$t('ghost.actionOpacityDown')}</dt><dd>{bindingLabel($settings.interview_hotkey_opacity_down)}</dd></div>
          <div><dt>{$t('ghost.actionOpacityUp')}</dt><dd>{bindingLabel($settings.interview_hotkey_opacity_up)}</dd></div>
          <div><dt>{$t('ghost.start')}</dt><dd>{bindingLabel($settings.global_hotkey_start)}</dd></div>
          <div><dt>{$t('ghost.stop')}</dt><dd>{bindingLabel($settings.global_hotkey_stop)}</dd></div>
          <div><dt>{$t('ghost.actionHelp')}</dt><dd>{bindingLabel($settings.interview_hotkey_help)}</dd></div>
        </dl>
      </section>

    </div>
  {/if}

  {#if infoOpen}
    <div bind:this={infoEl} class="ghost-info" id="ghost-info" role="dialog" aria-label={$t('ghost.infoButton')} tabindex="-1">
      <div class="hotkeys-head"><strong>{$t('ghost.infoButton')}</strong><button class="btn btn-icon btn-sm" type="button" aria-label={$t('settings.close')} on:click={closeInfo}><X size={14} /></button></div>
      <div class="info-status">
        {#if $ghostState.capture_excluded}
          <span class="flag ok"><i class="dot" aria-hidden="true"></i>{$t('ghost.captureExcluded')}</span>
        {:else if captureReason}
          <span class="flag danger" role="alert">{$t('ghost.captureFailed', { reason: captureReason })}</span>
        {:else}
          <span class="flag warn">{$t('ghost.capturePending')}</span>
        {/if}
        {#if hotkeyErrors.length}
          <span class="flag danger" role="alert">{$t('ghost.hotkeyFailed', { keys: hotkeyReason })}</span>
        {:else if $ghostState.hotkeys_ok}
          <span class="flag ok"><i class="dot" aria-hidden="true"></i>{$t('ghost.hotkeysOk')}</span>
        {/if}
        {#if $ghostState.tray_hidden}
          <span class="flag">{$t('ghost.trayHidden')}</span>
        {/if}
        {#if !$ghostState.background_opacity_supported}
          <span class="flag warn">{$t('ghost.opacityUnavailable')}</span>
        {/if}
        {#if $ghostState.click_through && !$ghostState.visible}
          <span class="flag danger">{$t('ghost.clickThroughUnavailable')}</span>
        {/if}
      </div>

      <section class="answer-info" aria-label={$t('ghost.answerInfo')}>
        {#each [{ title: 'ghost.quick', slot: quickSlot }, { title: 'ghost.full', slot: fullSlot }] as item}
          {#if item.slot.provider || item.slot.model || item.slot.submitted_question}
            <div><strong>{$t(item.title)}</strong> <span>{item.slot.provider} {item.slot.model}</span>
            {#if item.slot.submitted_question}<p>{$t('interview.submittedLabel', { question: item.slot.submitted_question })}</p>{/if}</div>
          {/if}
        {/each}
      </section>
      <p class="hint">{$t('ghost.helpCapture')}</p>
      <p class="hint">{$t('ghost.helpLimits')}</p>
      <p class="hint">{$t('ghost.clickThroughNote')}</p>
      <p class="hint">{fullModeHint}</p>
      <p class="hint danger">{$t('ghost.helpEmergency')}</p>
    </div>
  {/if}

  <div class="ghost-body">
    <section class="pane conversation-pane" aria-label={$t('ghost.liveTitle')}>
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
      <div class="answer-toolbar" bind:this={answerHeadEl}>
        <div class="view-switch" role="group" aria-label={$t('ghost.viewLabel')}>
          <button
            class="view-btn"
            class:active={viewMode === 'both'}
            type="button"
            aria-pressed={viewMode === 'both'}
            title={$t('ghost.viewBothHint')}
            on:click={() => setView('both')}
          >{$t('ghost.both')}</button>
          <button
            class="view-btn"
            class:active={viewMode === 'quick'}
            type="button"
            aria-pressed={viewMode === 'quick'}
            title={$t('ghost.viewQuickHint')}
            on:click={() => setView('quick')}
          >{$t('ghost.quick')}</button>
          <button
            class="view-btn"
            class:active={viewMode === 'full'}
            type="button"
            aria-pressed={viewMode === 'full'}
            title={$t('ghost.viewFullHint')}
            on:click={() => setView('full')}
          >{$t('ghost.full')}</button>
        </div>
      </div>
      <div class="answer-scroll">
        <div
          class="answer-sections"
          bind:this={answerContentEl}
          style:min-height={holdHeight > 0 ? `${holdHeight}px` : null}
        >
          {#if viewMode !== 'full'}
            <GhostAnswer
              tier="quick"
              title={$t('ghost.quick')}
              slot={quickSlot}
              history={quickHistory}
              interactive={interactive}
              busy={actionBusy.quick}
              actionError={actionError.quick}
              canAsk={canQuick}
              autostart={fullAutostart}
              fullHint={fullModeHint}
              hasWork={false}
              focused={focusedTier === 'quick'}
              on:ask={() => onAsk('quick')}
              on:retry={() => onRetry('quick')}
              on:cancel={() => onCancel('quick')}
              on:copied={(event) => noteGhostUiEvent({ type: 'copy', ...event.detail })}
            />
          {/if}
          {#if viewMode !== 'quick'}
            <GhostAnswer
              tier="full"
              title={$t('ghost.full')}
              slot={fullSlot}
              history={fullHistory}
              interactive={interactive}
              busy={actionBusy.full}
              actionError={actionError.full}
              canAsk={canFull}
              autostart={fullAutostart}
              fullHint={fullModeHint}
              hasWork={fullHasWork}
              showLead={viewMode === 'full'}
              focused={focusedTier === 'full'}
              on:ask={() => onAsk('full')}
              on:retry={() => onRetry('full')}
              on:cancel={() => onCancel('full')}
              on:copied={(event) => noteGhostUiEvent({ type: 'copy', ...event.detail })}
            />
          {/if}
        </div>
      </div>
    </section>
  </div>
  <div
    class="ghost-width-handle"
    class:dragging={widthDrag}
    role="separator"
    aria-orientation="vertical"
    aria-label={$t('ghost.resizeWidth')}
    aria-valuenow={windowWidth}
    aria-valuemin={GHOST_MIN_WIDTH}
    aria-valuemax={widthMax}
    title={$t('ghost.resizeWidth')}
    tabindex="0"
    on:pointerdown={onWidthPointerDown}
    on:pointermove={onWidthPointerMove}
    on:pointerup={onWidthPointerUp}
    on:pointercancel={onWidthPointerUp}
    on:lostpointercapture={onWidthCaptureLost}
    on:keydown={onWidthKeydown}
  ></div>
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
    text-shadow: var(--ghost-text-halo);
    background: var(--bg-elev);
    border: 1px solid var(--border);
  }
  /* The panel surface is the single owner of the saved alpha. Structural
     children below stay transparent; controls/buttons keep their own opaque
     chrome and text stays fully opaque either way. */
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
    background: color-mix(in srgb, var(--bg-elev-2) 92%, transparent);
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
    gap: 6px;
    padding: 4px 6px;
    border-bottom: 1px solid var(--border);
    background: transparent;
    user-select: none;
    -webkit-user-select: none;
  }
  .ghost-drag-handle {
    display: grid;
    place-items: center;
    width: 20px;
    height: 26px;
    flex: 0 0 20px;
    border-radius: var(--radius-sm);
    color: var(--text-dim);
    cursor: grab;
  }
  .ghost-drag-handle:hover { background: var(--surface-subtle); color: var(--text); }
  .ghost-drag-handle:focus-visible {
    outline: 2px solid var(--accent);
    outline-offset: 1px;
  }
  .transport {
    display: flex;
    align-items: center;
    gap: 8px;
    min-width: 0;
  }

  .opacity-controls {
    display: inline-flex;
    align-items: center;
    gap: 2px;
    flex: 0 0 auto;
  }
  .opacity-controls .btn-icon {
    width: 24px;
    height: 24px;
    padding: 0;
    font-size: var(--font-size-control);
    line-height: 1;
  }
  .opacity-value {
    min-width: 3.2em;
    text-align: center;
    color: var(--text);
    font-family: var(--font-mono);
    font-size: var(--font-size-caption);
    font-variant-numeric: tabular-nums;
  }

  .tool-group {
    display: flex;
    align-items: center;
    gap: 4px;
    flex-wrap: nowrap;
    margin-left: auto;
  }
  .ghost-exit { margin-left: 1px; }
  .tool-group .btn-icon,
  .hotkeys-head .btn-icon { padding: 0; flex-shrink: 0; }
  .tool-group .btn-icon :global(svg),
  .hotkeys-head .btn-icon :global(svg) { flex-shrink: 0; }
  .ghost-hotkeys-button :global(svg) { flex-shrink: 0; }

  .ghost-status {
    flex: 0 0 auto;
    display: flex;
    flex-wrap: wrap;
    gap: 3px 12px;
    padding: 5px 10px;
    border-bottom: 1px solid var(--border);
    font-size: var(--font-size-caption);
    line-height: 1.35;
  }
  .ghost-knowledge { flex: 1 0 100%; min-width: 0; display: flex; align-items: center; gap: 8px; color: var(--text-dim); }
  .ghost-knowledge span { flex: 1; min-width: 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .flag {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    color: var(--text-dim);
  }
  .flag.ok { color: var(--success-text); }
  .flag.warn { color: var(--warning-text); }
  .flag.danger { color: var(--danger-text); }
  .hotkey-retry { flex: 0 0 auto; }
  .dot {
    width: 5px;
    height: 5px;
    border-radius: var(--radius-full);
    background: currentColor;
    flex: 0 0 auto;
  }
  .question-flag { color: var(--success-text); }

  .ghost-body {
    flex: 1 1 auto;
    min-height: 0;
    display: grid;
    /* The transcript keeps a bounded width; a wider window widens the answers. */
    grid-template-columns: clamp(180px, 40%, 260px) minmax(0, 1fr);
    /* Own gutter for the width handle, so it never covers the answer scrollbar. */
    padding-right: 7px;
  }
  /* Right-edge width handle below the header (the header owns its buttons). */
  .ghost-width-handle {
    position: absolute;
    top: var(--ghost-header-height);
    right: 0;
    bottom: 0;
    width: 7px;
    z-index: 2;
    cursor: ew-resize;
    touch-action: none;
  }
  .ghost-width-handle:hover,
  .ghost-width-handle.dragging { background: var(--accent-border-mid); }
  .ghost-width-handle:focus-visible {
    outline: 2px solid var(--accent);
    outline-offset: -2px;
  }
  .pane {
    min-width: 0;
    min-height: 0;
    display: flex;
    flex-direction: column;
    background: transparent;
  }
  .conversation-pane { border-right: 1px solid var(--border); }
  .pane-head {
    flex: 0 0 auto;
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: 6px;
    padding: 7px 10px;
    border-bottom: 1px solid var(--border);
  }
  .pane-head .flag { font-size: var(--font-size-caption); }
  .conversation-list {
    flex: 1 1 auto;
    min-height: 0;
    overflow-y: auto;
    padding: 9px 10px 12px;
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

  .answer-toolbar {
    flex: 0 0 auto;
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 6px;
    padding: 3px 8px;
    border-bottom: 1px solid var(--border);
  }
  .answer-toolbar .hint { margin: 0; }
  .view-switch {
    display: inline-flex;
    gap: 2px;
    padding: 1px;
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    background: transparent;
  }
  .view-btn {
    padding: 3px 8px;
    border: 0;
    border-radius: calc(var(--radius-sm) - 1px);
    background: transparent;
    color: var(--text-dim);
    font: inherit;
    font-size: var(--font-size-caption);
    font-weight: var(--font-weight-semibold);
    cursor: pointer;
  }
  .view-btn:hover { color: var(--text); background: var(--surface-subtle); }
  .view-btn.active {
    color: var(--accent-ink);
    background: color-mix(in srgb, var(--accent) 12%, transparent);
  }
  .view-btn:focus-visible {
    outline: 2px solid var(--accent);
    outline-offset: 1px;
  }

  .answer-scroll {
    flex: 1 1 auto;
    min-height: 0;
    overflow-y: auto;
    padding: 8px 10px 11px;
  }
  .answer-sections {
    flex: 0 0 auto;
    display: flex;
    flex-direction: column;
    gap: 8px;
    min-width: 0;
  }

  .ghost-hotkeys, .ghost-info {
    position: absolute;
    z-index: 40;
    top: calc(var(--ghost-header-height, 36px) + 3px);
    right: 6px;
    width: calc(100% - 12px);
    display: flex;
    flex-direction: column;
    gap: 7px;
    padding: 8px;
    background: var(--bg-elev);
    color: var(--text);
    text-shadow: none;
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    box-shadow: var(--shadow);
    font-size: var(--font-size-control);
  }
  .ghost-hotkeys:focus-visible, .ghost-info:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; }
  .ghost-info { max-height: calc(100% - var(--ghost-header-height, 36px) - 10px); overflow-y: auto; }
  .hotkeys-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
  .info-status, .answer-info { display: flex; flex-direction: column; gap: 4px; }
  .answer-info p { margin: 3px 0; }
  .answer-info:empty { display: none; }
  .hotkeys-list {
    display: grid;
    grid-auto-flow: column;
    grid-template-rows: repeat(5, auto);
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 5px 14px;
    margin: 0;
  }
  .hotkeys-list div { display: flex; align-items: center; min-width: 0; gap: 7px; }
  .hotkeys-list dt { order: 2; min-width: 0; overflow-wrap: anywhere; line-height: 1.25; }
  .hotkeys-list dd { order: 1; flex: 0 0 auto; min-width: 48px; margin: 0; padding: 1px 3px; border: 1px solid var(--border); border-radius: 3px; background: var(--bg-elev-2); text-align: center; font-family: var(--font-mono); font-size: var(--font-size-caption); }
  .ghost-hotkeys-button kbd { font: inherit; font-family: var(--font-mono); font-size: var(--font-size-caption); border-left: 1px solid var(--border); margin-left: 2px; padding-left: 5px; }
  .tool-group > button:not(.ghost-hotkeys-button) { width: 26px; height: 26px; padding: 0; flex: 0 0 26px; }
  .opacity-controls { background: var(--bg-elev-2); border: 1px solid var(--border); border-radius: var(--radius-sm); text-shadow: none; }
  .view-switch { background: var(--bg-elev-2); text-shadow: none; }
  .ghost-panel :global(.btn) { text-shadow: none; }
  .ghost-panel :global(.btn-ghost), .ghost-panel :global(.btn-icon) { background: var(--bg-elev-2); }
  .ghost-panel :global(.btn:disabled) { opacity: 1; background: var(--bg-elev-2); color: var(--text-dim); border-color: var(--border); }
  .ghost-panel :global(.eyebrow) { opacity: 1; }

  @media (max-width: 600px) {
    .ghost-bar { gap: 5px; padding: 4px 6px; }
    .ghost-hotkeys, .ghost-info { right: 6px; width: calc(100% - 12px); }
  }

  @media (max-width: 420px) {
    .hotkeys-list { grid-auto-flow: row; grid-template-rows: none; grid-template-columns: minmax(0, 1fr); }
  }

  @media (prefers-reduced-motion: reduce) {
    .typing span { animation: none; opacity: 0.7; }
  }
  :global(.motion-off) .typing span { animation: none; opacity: 0.7; }
</style>

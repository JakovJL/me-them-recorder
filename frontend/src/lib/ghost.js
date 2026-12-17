import { get, writable } from 'svelte/store';
import {
  settings,
  interviewSession,
  getInterviewRevision,
  recState,
  recordTabDismissedInterview,
} from './store.js';
import { call, showToast } from './bridge.js';
import { normalizeInterviewSnapshot, fullMode } from './interview.js';

// Ghost interview mode (INT-008+): stealth-window state plus the two answer
// tiers (quick / full). The backend owns HWND affinity, tray, hotkeys and
// provider fallback; this module only mirrors its snapshots into stores and
// exposes the method wrappers used by GhostPanel and GhostSettings.
//
// Bridge contract (implemented by the parent in gui/webapi/interview.py and
// gui/web_api.py):
//   set_interview_ghost_mode(enabled)
//   set_interview_ghost_setting(name, value)
//   set_ghost_opacity(value)
//   set_ghost_click_through(enabled)
//   toggle_ghost_window()
//   retry_interview_ghost_hotkeys()
//   ask_interview_answer(question = "", tier)
//   retry_interview_answer(tier)
//   cancel_interview_answer(tier)
// Replies carry {ok, error?, ghost?, session?, settings?}. Ghost events are
// {kind: "ghost_state", payload} and tier deltas carry
// {session_id, tier, job_id, request_id, draft}. Nothing here talks to the
// bridge at module-evaluation time, so the bridge can import this module for
// event routing without a top-level cycle.

const GHOST_TIERS = ['quick', 'full'];

function initialGhostState() {
  return {
    enabled: false,
    capture_excluded: false,
    capture_error: '',
    hotkeys_ok: false,
    hotkey_errors: [],
    tray_hidden: false,
    click_through: false,
    visible: true,
    opacity: 85,
    background_opacity_supported: false,
    transitioning: false,
    restoration_pending: false,
  };
}

export const ghostState = writable(initialGhostState());

// Which answer tier the right-hand pane shows. Native ghost hotkeys still
// choose the request; the bridge (or GhostPanel) only moves this selection.
export const activeGhostTier = writable('quick');

// Bumped for every native help hotkey event. The overlay subscribes and opens
// its shortcuts panel. Consumption is remembered across mounts, so a pending
// first request opens help but an already handled request is not replayed.
export const ghostHelpToggle = writable(0);
let handledHelpCount = 0;

export function consumeGhostHelp() {
  const requested = get(ghostHelpToggle);
  const pending = Math.max(0, requested - handledHelpCount);
  handledHelpCount = requested;
  return pending;
}

export function clampGhostOpacity(value) {
  const number = Number(value);
  if (!Number.isFinite(number)) return 85;
  return Math.min(100, Math.max(20, Math.round(number)));
}

function nestedGhost(payload) {
  if (!payload || typeof payload !== 'object') return null;
  if (payload.ghost && typeof payload.ghost === 'object') return payload.ghost;
  if (payload.ghost_state && typeof payload.ghost_state === 'object') return payload.ghost_state;
  if (payload.state && typeof payload.state === 'object') return payload.state;
  return payload;
}

function ghostFields(payload) {
  const raw = nestedGhost(payload);
  if (!raw) return null;
  const fields = {};
  if ('enabled' in raw) fields.enabled = raw.enabled === true;
  if ('capture_excluded' in raw) fields.capture_excluded = raw.capture_excluded === true;
  if ('capture_error' in raw) fields.capture_error = raw.capture_error || '';
  if ('restoration_pending' in raw) fields.restoration_pending = raw.restoration_pending === true;
  if ('hotkeys_ok' in raw) fields.hotkeys_ok = raw.hotkeys_ok === true;
  if ('hotkey_errors' in raw) {
    fields.hotkey_errors = Array.isArray(raw.hotkey_errors)
      ? raw.hotkey_errors.filter(Boolean)
      : [];
  }
  if ('tray_hidden' in raw) fields.tray_hidden = raw.tray_hidden === true;
  if ('click_through' in raw) fields.click_through = raw.click_through === true;
  if ('visible' in raw) fields.visible = raw.visible !== false;
  if ('opacity' in raw) fields.opacity = clampGhostOpacity(raw.opacity);
  if ('background_opacity_supported' in raw) {
    fields.background_opacity_supported = raw.background_opacity_supported === true;
  }
  return fields;
}

// Normalize a complete (or partial) ghost payload into the public shape. A
// missing field falls back to the documented default; applyGhostState merges
// partial events with the current store first, so a click-through toggle
// cannot reset capture or hotkey status.
export function normalizeGhostState(payload) {
  const base = initialGhostState();
  const fields = ghostFields(payload);
  if (!fields) return base;
  return {
    ...base,
    ...fields,
    hotkey_errors: fields.hotkey_errors || base.hotkey_errors,
  };
}

// Fold an authoritative ghost snapshot/event into the store. Returns the
// normalized state so callers can branch on it without re-reading the store.
export function applyGhostState(payload) {
  const fields = ghostFields(payload);
  const previous = get(ghostState);
  const next = fields
    ? normalizeGhostState({ ...previous, ...fields })
    : initialGhostState();
  ghostState.set(next);
  if (previous.enabled && !next.enabled) noteGhostLeft();
  if (typeof document !== 'undefined') {
    document.documentElement?.toggleAttribute?.(
      'data-ghost-transparent', next.enabled && next.background_opacity_supported,
    );
  }
  if (fields && 'opacity' in fields) {
    settings.update((current) => (
      current.interview_ghost_opacity === next.opacity
        ? current
        : { ...current, interview_ghost_opacity: next.opacity }
    ));
  }
  return next;
}

// Leaving Ghost once the recording is over returns to a clean Record tab
// (BUG-027): the finished session's suggestions stay with the meeting. Every
// path out of Ghost (button, hotkey, a backend event) passes through here.
// Leaving mid-recording keeps the live answer panel: the session goes on.
function noteGhostLeft() {
  const capturing = ['recording', 'paused'].includes(get(recState));
  const session = get(interviewSession);
  if (capturing && session.active) return;
  recordTabDismissedInterview.set(String(session.session_id || ''));
}

export function emptyGhostTier() {
  return {
    state: 'idle',
    phase: '',
    job_id: '',
    request_id: '',
    attempt_id: '',
    submitted_question: '',
    resolved_question: '',
    draft: { answer: '', details: '' },
    draft_owner: { request_id: '', attempt_id: '' },
    lead: '',
    draft_complete: false,
    draft_version: 0,
    error: '',
    provider: '',
    model: '',
    fallback_used: false,
    full_basis: null,
    revises_quick: false,
  };
}

export function normalizeGhostTier(raw) {
  const base = emptyGhostTier();
  if (!raw || typeof raw !== 'object') return base;
  const draft = raw.draft && typeof raw.draft === 'object' ? raw.draft : {};
  const owner = raw.draft_owner && typeof raw.draft_owner === 'object' ? raw.draft_owner : {};
  const basis = raw.full_basis && typeof raw.full_basis === 'object' ? raw.full_basis : null;
  return {
    ...base,
    state: ['idle', 'running', 'ready', 'error'].includes(raw.state) ? raw.state : 'idle',
    phase: ['generating', 'waiting_quick'].includes(raw.phase) ? raw.phase : '',
    job_id: String(raw.job_id ?? ''),
    request_id: String(raw.request_id ?? ''),
    attempt_id: String(raw.attempt_id ?? ''),
    submitted_question: String(raw.submitted_question ?? ''),
    resolved_question: String(raw.resolved_question ?? ''),
    draft: {
      answer: String(draft.answer ?? ''),
      details: String(draft.details ?? ''),
    },
    draft_owner: {
      request_id: String(owner.request_id ?? ''),
      attempt_id: String(owner.attempt_id ?? ''),
    },
    // Full only: the Quick answer the draft continues (draft.answer then
    // holds just the continuation); it belongs to the draft's owner.
    lead: String(raw.lead ?? ''),
    // Snapshots from before ownership existed carry finished drafts only.
    draft_complete: raw.draft_complete === undefined ? raw.state === 'ready' : raw.draft_complete === true,
    draft_version: Number.isFinite(Number(raw.draft_version)) ? Number(raw.draft_version) : 0,
    error: raw.error || '',
    provider: String(raw.provider ?? ''),
    model: String(raw.model ?? ''),
    fallback_used: raw.fallback_used === true,
    full_basis: basis ? { ...basis } : null,
    revises_quick: raw.revises_quick === true,
  };
}

// Which text a tier card shows and how it is labelled (BUG-036). The
// slot's draft belongs to `draft_owner`; only the current attempt's text is
// the main answer. Any other text is shown once, as the previous answer (an
// earlier request) or the previous attempt (a retry of the same request).
export function ghostDraftView(slot) {
  const tier = normalizeGhostTier(slot);
  const text = [tier.draft.answer, tier.draft.details].some((part) => part.trim());
  const owner = tier.draft_owner.attempt_id;
  const current = text && (owner ? owner === tier.attempt_id : !tier.attempt_id || tier.state !== 'running');
  return {
    hasText: text,
    current,
    stale: text && !current,
    staleKind: text && !current && tier.draft_owner.request_id
      && tier.draft_owner.request_id === tier.request_id ? 'attempt' : 'answer',
    incomplete: text && !tier.draft_complete && !(current && tier.state === 'running'),
  };
}

// While a tier waits for its new text, the previous answer (the stale draft or
// the last finished history entry) is only a folded reference: an old Quick
// lead inside the Full card must never read as the current answer.
export function ghostPriorCollapsed(slot) {
  const tier = normalizeGhostTier(slot);
  return tier.state === 'running' && !ghostDraftView(tier).current;
}

// Answer-pane height hold. The native Ghost window fits its height to the
// answer pane, so a folded previous answer would shrink the window and grow it
// again when the new text streams in. While any tier runs, the pane keeps the
// height it had when the run started (0 = no hold): `measured` is read once at
// the not-running -> running edge and kept until every tier has settled.
export function nextGhostHold(wasRunning, running, measured, hold) {
  if (!running) return 0;
  if (wasRunning) return Number.isFinite(hold) && hold > 0 ? hold : 0;
  const height = Number(measured);
  return Number.isFinite(height) && height > 0 ? Math.ceil(height) : 0;
}

export function normalizeGhostTiers(raw) {
  const source = raw && typeof raw === 'object' ? raw : {};
  return {
    request_id: String(source.request_id ?? ''),
    quick: normalizeGhostTier(source.quick),
    full: normalizeGhostTier(source.full),
  };
}

export function ghostHasCurrentFull(session) {
  const slot = session?.tiers?.full;
  // A settled Full on the press button belongs to the one Quick it continued.
  if (session?.profile?.full_mode === 'manual_continue' && slot?.state !== 'running'
      && (!ghostHasCompletedQuick(session)
        || slot?.full_basis?.quick_attempt_id !== session?.tiers?.quick?.attempt_id)) return false;
  // A cancelled Full keeps its partial text but can be asked for again.
  if (session?.profile?.full_mode !== 'standalone' && slot?.state === 'ready'
      && !(slot.draft_complete && slot.draft_owner?.attempt_id === slot.attempt_id)) return false;
  const request = session?.tiers?.request_id || session?.tiers?.quick?.request_id || slot?.request_id;
  return Boolean(slot && slot.state && slot.state !== 'idle' && request
    && String(slot.request_id || '') === String(request));
}

export function ghostHasCompletedQuick(session) {
  const slot = ghostTierSlot(session, 'quick');
  return slot.state === 'ready' && slot.draft_complete && ghostDraftView(slot).current
    && Boolean(slot.draft.answer.trim());
}

export function ghostTierSlot(session, tier) {
  const key = tier === 'full' ? 'full' : 'quick';
  return normalizeGhostTier(session?.tiers?.[key]);
}

export function ghostTierHistory(session, tier) {
  const key = tier === 'full' ? 'full' : 'quick';
  const history = Array.isArray(session?.history) ? session.history : [];
  return history.filter((entry) => entry && entry.tier === key);
}

// Accept one streaming delta only when it belongs to the CURRENT running slot
// for that tier: session, tier, job and request must all match (and request id
// must be present on both sides). A stale late answer can never revive a
// cancelled pair or leak into the other tier's draft.
export function applyGhostTierDelta(session, payload) {
  if (!session || typeof session !== 'object') return null;
  if (!payload || typeof payload !== 'object') return null;
  const tier = payload.tier === 'quick' || payload.tier === 'full' ? payload.tier : '';
  if (!tier) return null;
  const slot = session.tiers && typeof session.tiers === 'object'
    ? session.tiers[tier]
    : null;
  if (!slot || slot.state !== 'running') return null;
  if (!session.session_id) return null;
  if (String(payload.session_id ?? '') !== String(session.session_id)) return null;
  const jobId = String(payload.job_id ?? '');
  if (!jobId || jobId !== String(slot.job_id ?? '')) return null;
  const requestId = String(payload.request_id ?? '');
  if (!requestId || requestId !== String(slot.request_id ?? '')) return null;
  const draft = payload.draft && typeof payload.draft === 'object' ? payload.draft : null;
  if (!draft) return null;
  // The delta says who owns the text it carries: a question-only update can
  // arrive while an older attempt's draft is still the visible one.
  const attemptId = String(payload.attempt_id ?? slot.attempt_id ?? '');
  const owner = payload.draft_owner && typeof payload.draft_owner === 'object'
    ? { request_id: String(payload.draft_owner.request_id ?? ''), attempt_id: String(payload.draft_owner.attempt_id ?? '') }
    : { request_id: requestId, attempt_id: attemptId };
  return {
    ...session,
    tiers: {
      ...session.tiers,
      [tier]: {
        ...slot,
        draft: {
          answer: String(draft.answer ?? ''),
          details: String(draft.details ?? ''),
        },
        draft_owner: owner,
        lead: String(payload.lead ?? slot.lead ?? ''),
        draft_complete: payload.draft_complete === true,
        draft_version: Number(payload.draft_version ?? slot.draft_version ?? 0) || 0,
        resolved_question: String(payload.resolved_question ?? slot.resolved_question ?? ''),
      },
    },
  };
}

// Apply a session snapshot without dropping the tier map. The parent extends
// normalizeInterviewSnapshot to retain tiers; this overlay also supports a
// partial reply that carries no tiers yet, keeping the current map only for
// the same session. A different session always starts with empty tiers.
export function applyGhostSession(payload) {
  if (!payload || typeof payload !== 'object') return get(interviewSession);
  const raw = payload.session && typeof payload.session === 'object' ? payload.session : payload;
  const current = get(interviewSession);
  const next = normalizeInterviewSnapshot(payload);
  if (raw.tiers && typeof raw.tiers === 'object') {
    next.tiers = normalizeGhostTiers(raw.tiers);
  } else if (next.tiers && typeof next.tiers === 'object') {
    next.tiers = normalizeGhostTiers(next.tiers);
  } else if (next.session_id && next.session_id === current.session_id && current.tiers) {
    next.tiers = normalizeGhostTiers(current.tiers);
  } else {
    next.tiers = normalizeGhostTiers(null);
  }
  interviewSession.set(next);
  return next;
}

// Native ghost hotkeys are backend-driven. The bridge forwards a
// {action: "quick" | "full" | "help"} event; answer actions only select the
// tab, help only bumps the overlay counter. No DOM shortcut is registered
// here (and none may be, or the hotkey would fire twice).
export function applyGhostAction(payload) {
  const action = typeof payload === 'string' ? payload : payload?.action;
  if (action === 'help') {
    if (!get(ghostState).enabled) return null;
    ghostHelpToggle.update((count) => count + 1);
    return action;
  }
  if (action !== 'quick' && action !== 'full') return null;
  activeGhostTier.set(action);
  return action;
}

function fallbackError(key) {
  return key === 'error.unexpected'
    ? { key, params: { message: '' } }
    : { key, params: {} };
}

async function invoke(method, ...args) {
  try {
    return await call(method, ...args);
  } catch (error) {
    const payload = {
      key: 'error.unexpected',
      params: { message: error?.message || String(error || '') },
    };
    showToast(payload, 'error');
    return { ok: false, error: payload };
  }
}

function reportFailure(reply, fallbackKey) {
  if (!reply || reply.ok !== false) return;
  showToast(reply.error || fallbackError(fallbackKey), 'error');
}

function isGhostStateShaped(value) {
  return Boolean(value && typeof value === 'object'
    && ('capture_excluded' in value
      || 'hotkeys_ok' in value
      || 'click_through' in value
      || 'background_opacity_supported' in value));
}

// Apply every snapshot a method may return. Settings are merged additively;
// ghost state is authoritative for the stealth badges; an attached session
// (even a refusal snapshot) updates the tiers unless an event already landed.
function applyReply(reply, revision) {
  if (!reply || typeof reply !== 'object') return reply;
  if (reply.settings && typeof reply.settings === 'object') {
    settings.update((current) => ({ ...current, ...reply.settings }));
  }
  const statePayload = reply.ghost || reply.ghost_state
    || (reply.state && typeof reply.state === 'object' ? reply.state : null);
  if (statePayload && typeof statePayload === 'object') {
    applyGhostState(statePayload);
  } else if (isGhostStateShaped(reply)) {
    applyGhostState(reply);
  }
  const hasSession = reply.session && typeof reply.session === 'object';
  const sessionAtTop = reply.session_id !== undefined
    && (Array.isArray(reply.history) || reply.tiers !== undefined || reply.state !== undefined);
  if ((hasSession || sessionAtTop)
    && (revision === undefined || revision === getInterviewRevision())) {
    applyGhostSession(reply);
  }
  return reply;
}

export async function setGhostMode(enabled) {
  const revision = getInterviewRevision();
  ghostState.update((state) => ({ ...state, transitioning: true }));
  try {
    const reply = await invoke('set_interview_ghost_mode', enabled === true);
    reportFailure(reply, 'ghost.invalidSetting');
    applyReply(reply, revision);
    return reply;
  } finally {
    ghostState.update((state) => ({ ...state, transitioning: false }));
  }
}

let ghostActionSeq = 0;

// Trace-only metadata for one press (INT-014). The backend snapshot taken at
// admission is always the frozen input; this only records what the UI showed.
export function ghostActionContext(source = 'button', visible = {}) {
  ghostActionSeq += 1;
  return {
    action_id: `ui-${Date.now().toString(36)}-${ghostActionSeq}`,
    source,
    ui_ts: Date.now(),
    visible_tail: String(visible.tail || ''),
    visible_block: String(visible.block || ''),
  };
}
// The UI confirms when it applied an attempt's first text and its finished
// text (INT-014: "first text in the UI" means applied, not read).
const ackedDraftAttempts = new Set();
export function ackGhostDraft(payload) {
  const attempt = String(payload?.attempt_id ?? '');
  if (!attempt) return;
  const first = !ackedDraftAttempts.has(attempt);
  if (!first && payload?.draft_complete !== true) return;
  ackedDraftAttempts.add(attempt);
  if (ackedDraftAttempts.size > 500) ackedDraftAttempts.delete(ackedDraftAttempts.values().next().value);
  noteGhostUiEvent({
    type: 'draft_applied',
    tier: payload.tier,
    attempt_id: attempt,
    request_id: String(payload.request_id ?? ''),
    version: Number(payload.draft_version) || 0,
  });
}

// Fire-and-forget UI trace event; never starts a generation and never throws.
export function noteGhostUiEvent(event) {
  try {
    const fn = window?.pywebview?.api?.note_interview_ui_event;
    if (typeof fn === 'function') {
      Promise.resolve(fn({ ui_ts: Date.now(), ...event })).catch(() => {});
    }
  } catch {
    // tracing is best effort
  }
}

export async function askTier(tier, context = null) {
  const target = tier === 'full' ? 'full' : 'quick';
  activeGhostTier.set(target);
  // A Full that continues Quick has one generation per Quick. A press then
  // only focuses it (or its error state) instead of creating a third request;
  // Retry is the explicit recovery path.
  if (target === 'full' && fullMode(get(interviewSession).profile) !== 'standalone') {
    const session = get(interviewSession);
    if (ghostHasCurrentFull(session)) {
      const slot = ghostTierSlot(session, 'full');
      noteGhostUiEvent({ type: 'open_full', tier: 'full', request_id: slot.request_id, attempt_id: slot.attempt_id });
      return { ok: true, focused: true };
    }
  }
  const revision = getInterviewRevision();
  const reply = await invoke('ask_interview_answer', '', target, context || ghostActionContext());
  reportFailure(reply, 'error.unexpected');
  applyReply(reply, revision);
  return reply;
}

export async function retryTier(tier, context = null) {
  const target = tier === 'full' ? 'full' : 'quick';
  activeGhostTier.set(target);
  const revision = getInterviewRevision();
  const reply = await invoke('retry_interview_answer', target, context || ghostActionContext());
  reportFailure(reply, 'error.unexpected');
  applyReply(reply, revision);
  return reply;
}

export async function retryGhostHotkeys() {
  const revision = getInterviewRevision();
  const previous = get(ghostState);
  const reply = await invoke('retry_interview_ghost_hotkeys');
  // A newer event or mode transition owns the state if it arrived meanwhile.
  if (get(ghostState) === previous) applyReply(reply, revision);
  return reply;
}

export async function cancelTier(tier, context = null) {
  const target = tier === 'full' ? 'full' : 'quick';
  const revision = getInterviewRevision();
  const reply = await invoke('cancel_interview_answer', target, context || ghostActionContext());
  reportFailure(reply, 'error.unexpected');
  applyReply(reply, revision);
  return reply;
}

export async function setGhostSetting(name, value) {
  const revision = getInterviewRevision();
  const reply = await invoke('set_interview_ghost_setting', String(name ?? ''), value);
  reportFailure(reply, 'ghost.invalidSetting');
  applyReply(reply, revision);
  return reply;
}

export async function setGhostOpacity(value) {
  const opacity = clampGhostOpacity(value);
  const previous = get(ghostState).opacity;
  ghostState.update((state) => ({ ...state, opacity }));
  const revision = getInterviewRevision();
  const reply = await invoke('set_ghost_opacity', opacity);
  if (reply?.ok === false) {
    ghostState.update((state) => ({ ...state, opacity: previous }));
  }
  reportFailure(reply, 'ghost.opacityUnavailable');
  applyReply(reply, revision);
  return reply;
}

export async function setGhostClickThrough(enabled) {
  const value = enabled === true;
  const current = get(ghostState);
  if (value && !current.visible) {
    const error = fallbackError('ghost.clickThroughUnavailable');
    showToast(error, 'error');
    return { ok: false, error };
  }
  const previous = current.click_through;
  ghostState.update((state) => ({ ...state, click_through: value }));
  const revision = getInterviewRevision();
  const reply = await invoke('set_ghost_click_through', value);
  if (reply?.ok === false) {
    ghostState.update((state) => ({ ...state, click_through: previous }));
  }
  reportFailure(reply, 'ghost.clickThroughUnavailable');
  applyReply(reply, revision);
  return reply;
}

export async function toggleGhostWindow() {
  const revision = getInterviewRevision();
  const reply = await invoke('toggle_ghost_window');
  reportFailure(reply, 'ghost.windowUnavailable');
  applyReply(reply, revision);
  return reply;
}

export { GHOST_TIERS };

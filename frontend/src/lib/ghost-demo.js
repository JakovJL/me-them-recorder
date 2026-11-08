// Synthetic browser preview only. The desktop host always supplies real APIs;
// this adapter never claims native capture exclusion or sends provider requests.
export function attachGhostDemoApi(api, state, queue) {
  const clone = (value) => JSON.parse(JSON.stringify(value));
  const session = () => state.interview_session;
  const emit = () => queue.push({ kind: 'interview_session', payload: clone(session()) });
  const error = (key) => ({ ok: false, error: { key, params: {} } });
  let sequence = 0;
  const legacy = {
    ask: api.ask_interview_answer, retry: api.retry_interview_answer,
    cancel: api.cancel_interview_answer,
  };
  Object.assign(state, {
    mode_values: ['call', 'interview', 'room', 'online'],
    streaming_engine_values: ['nemotron'],
    interview_ghost_default: true, interview_full_autostart: true,
    interview_save_meeting: true, interview_ghost_opacity: 85,
    interview_hotkey_quick_answer: 'alt+1', interview_hotkey_full_answer: 'alt+2',
    interview_hotkey_window: 'alt+3', interview_hotkey_click_through: 'alt+4',
    interview_hotkey_opacity_down: 'alt+5', interview_hotkey_opacity_up: 'alt+6',
    interview_ghost_state: {
      enabled: false, visible: true, click_through: false, opacity: 85,
      capture_excluded: false, capture_error: { key: 'ghost.windowUnavailable', params: {} },
      hotkeys_ok: false, hotkey_errors: [{ key: 'ghost.windowUnavailable', params: {} }],
      tray_hidden: false, background_opacity_supported: false,
    },
  });
  const ghostReply = () => {
    const snapshot = clone(state.interview_ghost_state);
    queue.push({ kind: 'ghost_state', payload: snapshot });
    return { ok: true, state: snapshot };
  };
  function cancel(tier = '') {
    for (const name of tier ? [tier] : ['quick', 'full']) {
      const slot = session().tiers?.[name];
      if (slot) {
        slot.job_id = '';
        slot.state = slot.draft?.answer ? 'ready' : 'idle';
      }
    }
    emit();
    return { ok: true, session: clone(session()) };
  }
  function ask(tier) {
    if (!session().active) return error('error.interviewNotRecording');
    if (tier === 'full' && state.interview_full_autostart) {
      return { ok: true, focused: true, session: clone(session()) };
    }
    session().tiers ||= {};
    if (tier === 'quick') cancel();
    const request = tier === 'quick' ? `preview-${++sequence}`
      : session().tiers.quick?.request_id || `preview-${++sequence}`;
    const targets = tier === 'quick' && state.interview_full_autostart ? ['quick', 'full'] : [tier];
    for (const name of targets) {
      const slot = {
        state: 'running', job_id: `${request}-${name}-${++sequence}`, request_id: request,
        submitted_question: session().question,
        draft: { answer: '', details: '' }, error: '', fallback_used: false,
        provider: state[`interview_${name}_provider`] || state.analysis_provider,
        model: state[`interview_${name}_model`] || 'preview',
      };
      session().tiers[name] = slot;
      const current = () => session().active && session().tiers?.[name] === slot && slot.state === 'running';
      // Same light Markdown the answer prompt asks for: bold key phrases
      // and bullet lines.
      const quickAnswer = 'Contract tests check that a **consumer and a provider agree** on requests and responses, '
        + 'so a change on one side cannot quietly break the other.\n'
        + '- I check the **schema** and the required fields on both sides.\n'
        + '- I also cover **error responses**, because clients depend on them too.';
      // Like the backend: an auto-started Full writes only the continuation
      // of Quick and shows Quick as its lead.
      const continues = name === 'full' && targets.includes('quick');
      const lead = continues ? quickAnswer : '';
      const answer = name === 'quick'
        ? quickAnswer
        : continues
          ? 'For example, on a payments service I **pinned the fields the checkout expects**. Later a developer renamed one of them, '
            + 'and the contract test **failed the build before release**, not in production.'
          : 'Contract tests verify the **expectations between a consumer and a provider**.\n'
            + '- I would validate the **schema** and the required fields.\n'
            + '- I would check **error responses** and **backward compatibility**.';
      setTimeout(() => {
        if (!current()) return;
        slot.draft = { answer: answer.slice(0, Math.floor(answer.length / 2)), details: '' };
        slot.lead = lead;
        queue.push({ kind: 'interview_delta', payload: {
          session_id: session().session_id, tier: name, job_id: slot.job_id,
          request_id: request, draft: clone(slot.draft), lead,
        } });
      }, name === 'quick' ? 200 : 500);
      setTimeout(() => {
        if (!current()) return;
        slot.state = 'ready';
        slot.draft = { answer, details: name === 'full' && !continues ? '- An **optional field** can be added while existing consumers keep working.' : '' };
        slot.lead = lead;
        session().history.push({
          id: slot.job_id, tier: name, request_id: request, question: slot.submitted_question,
          ...slot.draft, provider: slot.provider, model: slot.model,
          ...(continues ? { answer: `${lead}\n\n${answer}`, continuation: answer } : {}),
        });
        emit();
      }, name === 'quick' ? 450 : 1100);
    }
    emit();
    return { ok: true, session: clone(session()) };
  }
  Object.assign(api, {
    set_mode: async (value) => {
      state.mode = value;
      state.interview_enabled = value === 'interview';
      queue.push({ kind: 'settings', payload: { mode: value, interview_enabled: state.interview_enabled } });
      return { ok: true, mode: value };
    },
    get_interview_ghost_state: async () => clone(state.interview_ghost_state),
    set_interview_ghost_mode: async (enabled) => {
      state.interview_ghost_state.enabled = enabled === true;
      return ghostReply();
    },
    set_interview_ghost_setting: async (name, value) => {
      state[name] = value;
      if (name === 'interview_ghost_opacity') state.interview_ghost_state.opacity = value;
      queue.push({ kind: 'settings', payload: { [name]: value } });
      return { ...ghostReply(), settings: { [name]: value } };
    },
    set_ghost_opacity: async (value) => {
      state.interview_ghost_opacity = value;
      state.interview_ghost_state.opacity = value;
      return ghostReply();
    },
    set_ghost_click_through: async () => error('ghost.clickThroughUnavailable'),
    toggle_ghost_window: async () => error('ghost.windowUnavailable'),
    begin_ghost_drag: async () => error('ghost.windowUnavailable'),
    fit_ghost_height: async () => error('ghost.windowUnavailable'),
    set_interview_tier: async (tier, provider, model, fallbackProvider = '', fallbackModel = '', reasoning = null) => {
      const change = {
        [`interview_${tier}_provider`]: provider, [`interview_${tier}_model`]: model,
        [`interview_${tier}_fallback_provider`]: fallbackProvider,
        [`interview_${tier}_fallback_model`]: fallbackModel,
      };
      if (reasoning !== null) change[`interview_${tier}_reasoning`] = reasoning;
      Object.assign(state, change);
      queue.push({ kind: 'settings', payload: change });
      return { ok: true, settings: change };
    },
    start_recording: async () => {
      Object.assign(session(), {
        enabled: state.interview_enabled, active: true,
        session_id: `preview-${++sequence}`, history: [], tiers: {},
        profile: clone(state.interview_profile), question: 'Can you explain contract testing?',
      });
      queue.push({ kind: 'state', payload: 'recording' });
      emit();
      queue.push({ kind: 'partial', payload: [session().session_id, [
        { speaker: 'them', text: session().question, start: 0, end: 3 },
      ]] });
      return { ok: true };
    },
    stop_recording: async () => {
      cancel();
      session().active = false;
      emit();
      queue.push({ kind: 'state', payload: 'idle' });
      return { ok: true, paths: {} };
    },
    ask_interview_answer: async (question = '', tier = '') => tier ? ask(tier) : legacy.ask(question),
    retry_interview_answer: async (tier = '') => {
      if (!tier) return legacy.retry();
      // A preview retry is synthetic; real frozen snapshots belong to Python.
      const autostart = state.interview_full_autostart;
      state.interview_full_autostart = false;
      try { return ask(tier); } finally { state.interview_full_autostart = autostart; }
    },
    cancel_interview_answer: async (tier = '') => {
      const reply = cancel(tier);
      return tier ? reply : legacy.cancel();
    },
  });
}

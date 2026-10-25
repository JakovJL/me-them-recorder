import { get } from 'svelte/store';
import { call, showToast, sanitizeRoleName } from './bridge.js';
import { msgNow } from './i18n.svelte.js';
import {
  transcript, currentMeeting, meetingTitle, themName, meetingMetaLoaded,
  meetingTitlePushed, themNamePushed,
} from './store.js';

// The workspace edits its own stem. Recorder metadata has an independent
// owner in recording-context.js. Backend pushes/acknowledgements are echo
// references; reverting to one cancels a pending intermediate edit.
const DEBOUNCE_MS = 350;
let channels = [];
let stop = null;
const workspaceStem = () => get(currentMeeting)?.stem || '';

function createChannel({ field, pushed, fieldName, legacyMethod, sanitize, onAck }) {
  let lastSent = get(field);
  let timer;
  let pending = null;
  let running = 0;
  let chain = Promise.resolve(true);

  async function send({ value, stem }) {
    if (workspaceStem() !== stem) return true;
    let result;
    try {
      if (stem) {
        result = await call('set_workspace_context', stem, fieldName, value);
      } else {
        // Compatibility only for older bridges/mocks. The current bridge
        // never accepts an unowned workspace edit through a legacy setter.
        if (typeof window?.pywebview?.api?.set_workspace_context === 'function') return true;
        result = await call(legacyMethod, value);
      }
    } catch (error) {
      showToast(msgNow({ key: 'error.unexpected', params: { message: String(error?.message || error) } }), 'error');
      return false;
    }
    if (workspaceStem() !== stem) return true;
    const current = get(field) === value;
    if (result?.ok) {
      pushed.set(value);
      if (current) onAck?.(result);
      return true;
    }
    if (result?.stale) return true;
    if (current && typeof result?.[fieldName] === 'string') field.set(sanitize(result[fieldName]));
    if (result?.error) showToast(msgNow(result.error), 'error');
    return false;
  }

  function enqueue(request) {
    running += 1;
    chain = chain.then(() => send(request), () => send(request))
      .catch(() => false).finally(() => { running -= 1; });
    return chain;
  }

  function flush() {
    clearTimeout(timer);
    if (pending) {
      const request = pending;
      pending = null;
      enqueue(request);
    }
    return chain;
  }

  const unsubscribe = field.subscribe(raw => {
    if (raw === lastSent) return;
    lastSent = raw;
    clearTimeout(timer);
    pending = null;
    if (raw === get(pushed)) return;
    pending = { value: raw || '', stem: workspaceStem() };
    if (pending.stem || get(meetingMetaLoaded)) timer = setTimeout(flush, DEBOUNCE_MS);
    else flush();
  });
  return {
    flush,
    pending: () => Boolean(pending) || running > 0,
    stop() { clearTimeout(timer); pending = null; unsubscribe(); },
  };
}

export function startMeetingContextSync() {
  if (stop) return stop;
  channels = [
    createChannel({
      field: themName, pushed: themNamePushed, fieldName: 'them_name',
      legacyMethod: 'set_them_name', sanitize: sanitizeRoleName,
      onAck: result => {
        if (Array.isArray(result.segments)) transcript.set(result.segments);
        if (typeof result.them_name === 'string') themName.set(sanitizeRoleName(result.them_name));
      },
    }),
    createChannel({
      field: meetingTitle, pushed: meetingTitlePushed, fieldName: 'meeting_title',
      legacyMethod: 'set_meeting_title', sanitize: value => value,
    }),
  ];
  stop = () => {
    channels.forEach(channel => channel.stop());
    channels = [];
    stop = null;
  };
  return stop;
}

// An explicit edit of the old heading must finish before capture/import
// replaces that workspace. This never writes the independent Recorder form.
export async function flushMeetingContext() {
  for (let attempt = 0; attempt < 8; attempt += 1) {
    const results = await Promise.all(channels.map(channel => channel.flush()));
    if (results.some(result => result === false)) return false;
    if (!channels.some(channel => channel.pending())) return true;
  }
  return false;
}

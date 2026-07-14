import { settings, status, transcript, theme, level, recState, hasLast, lastLabel, toasts, view } from './store.js';

const POLL_MS = 120;

function api() {
  return window.pywebview && window.pywebview.api;
}

export function showToast(message, kind = 'info') {
  const id = Date.now() + Math.random();
  toasts.update((t) => [...t, { id, message, kind }]);
  setTimeout(() => {
    toasts.update((t) => t.filter((x) => x.id !== id));
  }, 4000);
}

function applyEvent(ev) {
  switch (ev.kind) {
    case 'status': status.set(ev.payload); break;
    case 'level': level.set(ev.payload); break;
    case 'state': recState.set(ev.payload); break;
    case 'progress':
      status.set(`Статус: транскрипция… ${ev.payload[0]}/${ev.payload[1]}`);
      break;
    case 'warn': showToast(ev.payload, 'warn'); break;
    case 'error': showToast(ev.payload, 'error'); break;
    case 'has_last': hasLast.set(ev.payload); if (ev.payload) view.set('transcript'); break;
    case 'last_label': lastLabel.set(ev.payload); break;
    case 'theme': theme.set(ev.payload); break;
    case 'settings': settings.update((s) => ({ ...s, ...ev.payload })); break;
    case 'done': {
      transcript.set(ev.payload[1]);
      hasLast.set(true);
      status.set(`Статус: готово, сегментов: ${ev.payload[1].length}`);
      view.set('transcript');
      break;
    }
    default: break;
  }
}

function ready() {
  return new Promise((resolve) => {
    if (window.pywebview && window.pywebview.api) return resolve();
    window.addEventListener('pywebviewready', () => resolve(), { once: true });
    // Dev shim (no real pywebview): resolve after a short grace period.
    setTimeout(() => resolve(), 500);
  });
}

export async function init() {
  await ready();
  const s = await api().get_initial_state();
  settings.set(s);
  document.documentElement.setAttribute('data-theme', 'dark');
  theme.set('dark');
  pollLoop();
}

async function pollLoop() {
  try {
    const events = await api().poll();
    for (const ev of events) applyEvent(ev);
  } catch (e) {
    // window not ready yet
  }
  setTimeout(pollLoop, POLL_MS);
}

export const call = (method, ...args) => api()[method](...args);

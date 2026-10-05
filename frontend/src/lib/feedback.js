import { get, writable } from 'svelte/store';

// A channel replaces only its own pending stage, so streaming cannot queue
// obsolete progress speech. Visual content never lives inside these regions.
export const announcements = writable([]);
let sequence = 0;

export function announce(message, { urgent = false, channel = null } = {}) {
  if (!message) return;
  const entry = { id: ++sequence, message, urgent, channel };
  announcements.update((items) => [
    ...items.filter((item) => !channel || item.channel !== channel), entry,
  ].slice(-50));
}

export function clearAnnouncement(channel) {
  announcements.update((items) => items.filter((item) => item.channel !== channel));
}

export function feedbackText(payload, translate) {
  return Array.isArray(payload)
    ? payload.map((item) => feedbackText(item, translate)).filter(Boolean).join('\n')
    : translate(payload);
}

// Both empty regions exist before the first text mutation. Keep ordinary
// updates polite and errors independent, without rereading the toast stack.
export function connectAnnouncements(status, alert, translate) {
  const timers = new Map();
  let disposed = false;
  function pump(urgent) {
    if (disposed || timers.has(urgent) || !get(announcements).some((item) => item.urgent === urgent)) return;
    const node = urgent ? alert : status;
    node.textContent = '';
    timers.set(urgent, setTimeout(() => {
      // Resolve at delivery time: completion may have replaced a stage and
      // the locale may have changed since this message was enqueued.
      const item = get(announcements).find((entry) => entry.urgent === urgent);
      if (item) {
        node.textContent = feedbackText(item.message, translate);
        announcements.update((items) => items.filter((entry) => entry.id !== item.id));
      }
      timers.set(urgent, setTimeout(() => {
        timers.delete(urgent);
        pump(urgent);
      }, urgent ? 700 : 1400));
    }, 60));
  }
  const unsubscribe = announcements.subscribe(() => { pump(false); pump(true); });
  return {
    clear() { status.textContent = ''; alert.textContent = ''; },
    destroy() {
      disposed = true;
      unsubscribe();
      for (const timer of timers.values()) clearTimeout(timer);
    },
  };
}

// Pointer and keyboard pause independently. Resume the remaining reading time
// only after both leave, without expiring a focused dismiss button.
export function pausableTimeout(callback, duration = 4000, clock = {
  now: () => Date.now(), set: (fn, ms) => setTimeout(fn, ms), clear: (id) => clearTimeout(id),
}) {
  const paused = new Set();
  let remaining = duration;
  let started;
  let timer;
  let stopped = false;
  function run() {
    if (stopped || paused.size) return;
    started = clock.now();
    timer = clock.set(() => { stopped = true; callback(); }, remaining);
  }
  run();
  return {
    pause(reason) {
      if (stopped || paused.has(reason)) return;
      if (!paused.size) {
        remaining = Math.max(0, remaining - (clock.now() - started));
        clock.clear(timer);
      }
      paused.add(reason);
    },
    resume(reason) {
      if (!paused.delete(reason) || paused.size) return;
      run();
    },
    destroy() { stopped = true; clock.clear(timer); },
  };
}

export function toastLifetime(node, dismiss) {
  const timer = pausableTimeout(dismiss);
  const enter = () => timer.pause('pointer');
  const leave = () => timer.resume('pointer');
  const focus = () => timer.pause('focus');
  const blur = (event) => { if (!node.contains(event.relatedTarget)) timer.resume('focus'); };
  node.addEventListener('pointerenter', enter);
  node.addEventListener('pointerleave', leave);
  node.addEventListener('focusin', focus);
  node.addEventListener('focusout', blur);
  return { destroy() {
    timer.destroy();
    node.removeEventListener('pointerenter', enter);
    node.removeEventListener('pointerleave', leave);
    node.removeEventListener('focusin', focus);
    node.removeEventListener('focusout', blur);
  } };
}

export function progressPercent(done, total) {
  const count = Number(total);
  return Number.isFinite(count) && count > 0
    ? Math.min(100, Math.max(0, (Number(done) || 0) / count * 100))
    : null;
}

import { writable, get } from 'svelte/store';
import { call, showToast } from './bridge.js';
import { settings, recState } from './store.js';

export const timer = writable('00:00:00');
let elapsed = 0;
let ticker = null;

function startTicker() {
  const start = Date.now();
  ticker = setInterval(() => {
    elapsed = (Date.now() - start) / 1000;
    const s = Math.floor(elapsed);
    timer.set(
      `${String(Math.floor(s / 3600)).padStart(2, '0')}:` +
      `${String(Math.floor(s / 60) % 60).padStart(2, '0')}:` +
      `${String(s % 60).padStart(2, '0')}`
    );
  }, 250);
}

export function stopTicker() {
  if (ticker) clearInterval(ticker);
  ticker = null;
  timer.set('00:00:00');
  elapsed = 0;
}

export async function start() {
  const st = get(recState);
  if (st === 'recording' || st === 'paused') return;
  const r = await call('start_recording');
  if (!r.ok) { showToast(r.error, 'error'); return; }
  stopTicker();
  startTicker();
}

export async function stop() {
  const r = await call('stop_recording');
  stopTicker();
  if (!r.ok) showToast(r.error, 'error');
}

export function pause() { call('pause_recording'); }

export async function transcribe() {
  const r = await call('transcribe_last');
  if (!r.ok) showToast(r.error, 'error');
}

export async function save() {
  const deleteWav = get(settings).delete_wav_after;
  const r = await call('save_outputs', deleteWav);
  showToast(r.ok ? 'Сохранено' : `Ошибка: ${r.error}`, r.ok ? 'ok' : 'error');
}

export function openFolder() { call('open_folder'); }

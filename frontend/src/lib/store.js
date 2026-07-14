import { writable } from 'svelte/store';

export const settings = writable({
  version: '0.1.0-alpha',
  mode: 'Звонок (микрофон + системный звук)',
  engine: 'Локально (WhisperX)',
  model: 'medium',
  language: 'auto',
  delete_wav_after: false,
  mode_values: [],
  engine_values: [],
  model_values: [],
  language_values: ['auto', 'ru', 'en'],
  mic_values: ['—'],
  loopback_values: ['—'],
  mic: '—',
  loopback: '—',
});
export const status = writable('Статус: готов');
export const transcript = writable([]);
export const devices = writable({ mic_values: ['—'], loopback_values: ['—'], mic: '—', loopback: '—' });
export const theme = writable('dark');
export const level = writable(0);
export const recState = writable('idle');
export const hasLast = writable(false);
export const lastLabel = writable('');
export const toasts = writable([]);
export const view = writable('recorder');
export const settingsOpen = writable(false);

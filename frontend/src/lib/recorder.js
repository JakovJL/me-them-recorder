import { get } from 'svelte/store';
import { call, showToast } from './bridge.js';
import {
  settings, recState, transcriptionState, analysisState, questionState,
} from './store.js';

export async function start() {
  const st = get(recState);
  if (st === 'recording' || st === 'paused') return;
  if (get(transcriptionState) === 'running') return;
  if (get(analysisState) === 'running') return;
  if (get(questionState) === 'running') return;
  const r = await call('start_recording');
  if (!r.ok) { showToast(r.error, 'error'); return; }
}

export async function stop() {
  const r = await call('stop_recording');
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

export async function analyze() {
  const r = await call('analyze_transcript');
  if (!r.ok) showToast(r.error, 'error');
}

export async function saveAnalysis() {
  const r = await call('save_analysis');
  showToast(r.ok ? 'Резюме сохранено' : `Ошибка: ${r.error}`, r.ok ? 'ok' : 'error');
}

export async function askQuestion(question) {
  const r = await call('ask_transcript', question);
  if (!r.ok) {
    showToast(r.error, 'error');
    return false;
  }
  return true;
}

export function openFolder() { call('open_folder'); }

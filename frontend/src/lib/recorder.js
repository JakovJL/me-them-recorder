import { get } from 'svelte/store';
import { call, showToast } from './bridge.js';
import {
  settings, transcript, recState, transcriptSaveState, transcriptionState,
  meetingTitle, meetingMetaLoaded, openSettingsAt,
  modelDownload, roomMaxSpeakers, analysisFocus, recordingContextBusy,
  batch, batchChoice, recordReadiness, readinessAttention, view,
  currentMeeting, meetings, titleGenerating,
} from './store.js';
import { confirmDialog } from './confirm.js';
import { admission, decide } from './admission.js';
import { refreshReadiness } from './setup-path.js';
import { tNow as t, msgNow as msg } from './i18n.svelte.js';
import { modelDownloadRelevant, offerActiveWhisperDownload } from './local-models.js';
import { flushMeetingContext } from './meeting-context.js';
import { flushRecordingContext, stopRecordingWithContext, isRecordingContextAvailable, canStopWithRecordingContext } from './recording-context.js';

let startRequest = null;
// Where a start came from: 'mouse' (record button), 'keyboard' (in-app Space
// shortcut) or 'hotkey' (global hotkey). Only a mouse click may mean the user
// has never met the global hotkeys, so only that path offers the hint.
const HOTKEY_HINT_KEY = 'mt.hotkeyHintRetired';
// One toast per action per session; the permanent retire flag covers both.
let hotkeyHintShown = { start: false, stop: false };
const hintStore = typeof localStorage === 'undefined' ? null : localStorage;

export function start(origin = 'mouse') {
  if (startRequest) return startRequest;
  if (origin === 'hotkey') {
    // The user already drives recording from the keyboard: retire the hint
    // for good, even if this particular start is rejected.
    retireHotkeyHint();
  }
  startRequest = startOnce(origin).finally(() => {
    startRequest = null;
  });
  return startRequest;
}

// Resolves true only when the backend admitted the capture (Meet auto-record
// claims the session after that); every refusal resolves false.
async function startOnce(origin) {
  const st = get(recState);
  if (['recording', 'paused', 'saving', 'save_error'].includes(st)) return false;
  // The previous meeting's final pass never holds a Start back (REC-006):
  // the backend marks the Start `defers` and finishes that pass after this
  // recording, so nothing is lost and nothing needs confirming.
  const decision = decide(get(admission), 'start_recording');
  if (decision.defers !== true && get(transcriptionState) === 'running') return false;
  // A running analysis/Q&A no longer blocks a new recording: it finishes in the
  // background and saves its result for the meeting it belongs to.
  if (modelDownloadRelevant(get(modelDownload), get(settings))) {
    showToast(t('error.modelPreparing'), 'warn');
    return false;
  }
  const selected = ['room', 'online'].includes(get(settings).mode)
    ? get(roomMaxSpeakers)
    : null;
  // Every Start origin (mouse, Space, global hotkey) enters here, so one
  // barrier covers them all: the latest draft keystroke reaches the backend
  // before admission. A failed flush keeps the entered values and prevents
  // Start; the form stays disabled until the admission reply lands. Bridges
  // without the additive recording-context API keep the original synchronous
  // start path (legacy sessions and focused test mocks).
  const contextSync = isRecordingContextAvailable();
  if (contextSync) recordingContextBusy.set(true);
  try {
    if (contextSync) {
      if (!await flushMeetingContext()) return false;
      const flushed = await flushRecordingContext();
      if (!flushed) return false;
    }
    const r = await call('start_recording', selected);
    if (!r.ok) {
      // What the next Start still needs is offered by the readiness row
      // under the record disc (the same preflight answered it). Point there
      // instead of opening dialogs; a keyboard or hotkey start also gets a
      // toast, because the window may not be in front.
      if (readinessCovers(r)) {
        refreshReadiness(0);
        view.set('recorder');
        readinessAttention.update((n) => n + 1);
        if (origin !== 'mouse') showToast(r.error, 'warn');
        return false;
      }
      if (r.error?.key === 'error.localModelNotDownloaded') {
        const offered = await offerActiveWhisperDownload();
        if (offered.handled) return false;
        // Nothing the row can install (e.g. a token is missing): land on
        // Settings -> Models where the Download button waits.
        openSettingsAt('models');
      }
      showToast(r.error, 'error');
      return false;
    }
    maybeHotkeyToast('start', origin);
    return true;
  } finally {
    if (contextSync) recordingContextBusy.set(false);
  }
}

// A refusal the readiness row can resolve: it names a missing key, a blocked
// mode, or an install it can offer.
function readinessCovers(reply) {
  if (reply.needs_key) return true;
  if (reply.error?.key === 'error.roomNeedsGpu') return true;
  const refusal = reply.needs_local_setup || reply.needs_live_setup
    || ['error.localModelNotDownloaded', 'error.liveStreamingNotReady', 'error.localRuntimeNotInstalled']
      .includes(reply.error?.key);
  const install = get(recordReadiness)?.target?.install;
  return Boolean(refusal) && (install === 'setup' || install === 'model');
}

// After a mouse click on start/stop, teach the keyboard path for the action
// just performed: click start → the start hotkey, click stop → the stop
// hotkey. Shown at most once per action per session, retired for good the
// first time the user acts from the keyboard, and skipped entirely while
// either hotkey is disabled (empty binding).
function maybeHotkeyToast(action, origin) {
  if (origin !== 'mouse' || hotkeyHintShown[action]) return;
  const ownKey = String(get(settings)[action === 'start' ? 'global_hotkey_start' : 'global_hotkey_stop'] || '').trim();
  const otherKey = String(get(settings)[action === 'start' ? 'global_hotkey_stop' : 'global_hotkey_start'] || '').trim();
  if (!ownKey || !otherKey) return;
  try {
    if (hintStore && hintStore.getItem(HOTKEY_HINT_KEY) === '1') return;
  } catch { /* storage unavailable */ }
  hotkeyHintShown[action] = true;
  showToast(t(action === 'start' ? 'recorder.hotkeyStartHint' : 'recorder.hotkeyStopHint', { key: fmtBinding(ownKey) }), 'info');
}

function retireHotkeyHint() {
  try { hintStore.setItem(HOTKEY_HINT_KEY, '1'); } catch { /* storage unavailable */ }
}

// "alt+r" → "Alt+R" for display.
function fmtBinding(binding) {
  return String(binding)
    .split('+')
    .map((part) => (part ? part.charAt(0).toUpperCase() + part.slice(1) : part))
    .join('+');
}

export async function stop(origin = 'mouse') {
  const previousState = get(recState);
  if (!['recording', 'paused'].includes(previousState)) return;
  if (origin === 'hotkey') retireHotkeyHint();
  // pywebview may serialize a long-running bridge call. Reflect the accepted
  // Stop intent immediately; the backend publishes the same authoritative
  // state before it closes devices and saves the source-audio files.
  recState.set('saving');
  try {
    // Active captures commit the latest form in the Stop bridge call itself,
    // so no separate awaited metadata write can race the frozen buffers. The
    // wrapper refuses an old owner's Stop before it can stop a newer session.
    const r = canStopWithRecordingContext()
      ? (await stopRecordingWithContext()).result
      : await call('stop_recording');
    if (!r.ok) {
      recState.set(r.retryable ? 'save_error' : previousState);
      if (r.error) showToast(r.error, 'error');
      return;
    }
    maybeHotkeyToast('stop', origin);
  } catch (error) {
    recState.set(previousState);
    showToast(t('error.unexpected', { message: error?.message || error }), 'error');
  }
}

export async function retrySave() {
  if (get(recState) !== 'save_error') return;
  recState.set('saving');
  try {
    const r = await call('stop_recording');
    if (!r.ok) {
      // A retryable result means the frozen buffers are still backend-owned.
      // A stale/non-retryable rejection has no session left to protect.
      recState.set(r.retryable ? 'save_error' : 'idle');
      showToast(r.error, 'error');
    }
  } catch (error) {
    recState.set('save_error');
    showToast(t('error.unexpected', { message: error?.message || error }), 'error');
  }
}

export function pause() { call('pause_recording'); }

export async function transcribe() {
  const r = await call('transcribe_last');
  if (!r.ok) showToast(r.error, 'error');
}

// One-off improve pass over the retained source audio. ``engine``/``model``
// come from the Improve dialog's picker and override the configured engine
// for this pass only; null keeps the backend's configured engine (which
// defaults a nemotron settings engine to local Whisper).
export async function improveTranscript(options) {
  return call(
    'improve_transcript',
    options.glossaryMode,
    options.templateName,
    options.withDiarization,
    options.engine ?? null,
    options.model ?? null,
  );
}

// Multi-file variant used by the batch flow: opens the same native picker with
// allow_multiple=True and returns {files, diarization_available}.
export async function transcribeFiles() {
  const st = get(recState);
  if (['recording', 'paused', 'saving', 'save_error'].includes(st)) return null;
  if (get(transcriptionState) === 'running') return null;
  if (get(batch).state === 'running') return null;
  const r = await call('pick_audio_files');
  if (!r.ok) {
    showToast(r.error, 'error');
    return null;
  }
  if (r.cancelled) return null;
  return r;
}

export async function transcribeImportedBatch(paths, withDiarization, maxSpeakers = null) {
  const names = paths.map((p) => String(p).split(/[\\/]/).pop() || '');
  // Reflect an immediate intent locally (mirroring the single-import wrapper):
  // the idle section collapses and the batch panel appears before the backend
  // confirms. The backend's own ``batch`` event replaces this snapshot with
  // the authoritative queue, so rollback on synchronous rejection is exact.
  batch.set({
    state: 'running',
    total: paths.length,
    done: 0,
    failed: 0,
    cancelled: 0,
    current: null,
    current_name: names[0] || '',
    jobs: names.map((name) => ({
      name, status: 'pending', error: null, progress: null,
    })),
  });
  batchChoice.set(null);
  try {
    const r = await call(
      'transcribe_imported_batch',
      paths,
      withDiarization,
      withDiarization ? maxSpeakers : null,
    );
    if (!r.ok) {
      batch.set({
        state: 'idle', total: 0, done: 0, failed: 0, cancelled: 0,
        current: null, current_name: '', jobs: [],
      });
      showToast(r.error, 'error');
      return false;
    }
    return true;
  } catch (error) {
    batch.set({
      state: 'idle', total: 0, done: 0, failed: 0, cancelled: 0,
      current: null, current_name: '', jobs: [],
    });
    showToast(t('error.unexpected', { message: error?.message || error }), 'error');
    return false;
  }
}

export function cancelBatch() {
  call('cancel_batch').catch(() => {});
}

export async function transcribeImportedFile(path, withDiarization, maxSpeakers = null) {
  const previous = get(transcriptionState);
  // A single-file import uses the same independent draft as capture: flush it
  // before admission. The backend stages the values and only consumes them
  // after an accepted start, so a refusal leaves the draft intact.
  const contextSync = isRecordingContextAvailable();
  if (contextSync) recordingContextBusy.set(true);
  try {
    if (contextSync) {
      if (!await flushMeetingContext()) return;
      const flushed = await flushRecordingContext();
      if (!flushed) return;
    }
    // Reflect an immediate intent locally so the idle section (and its import
    // card) collapses before the backend confirms. Roll back to the previous
    // state on any synchronous rejection — the backend's own ``transcription_state``
    // event drives the accepted case, and its worker-driven ``error`` event drives
    // the async failure case, so the store must never stay pinned at ``running``
    // when the bridge call returns ``{ok: false}`` without spawning a worker.
    transcriptionState.set('running');
    try {
      const r = await call(
        'transcribe_imported_file',
        path,
        withDiarization,
        withDiarization ? maxSpeakers : null,
      );
      if (!r.ok) {
        transcriptionState.set(previous);
        showToast(r.error, 'error');
      }
    } catch (error) {
      transcriptionState.set(previous);
      showToast(t('error.unexpected', { message: error?.message || error }), 'error');
    }
  } finally {
    recordingContextBusy.set(false);
  }
}

export async function save() {
  if (get(transcriptSaveState) === 'saving') return false;
  const transcriptAtStart = get(transcript);
  transcriptSaveState.set('saving');
  const deleteWav = get(settings).delete_wav_after;
  const title = get(meetingTitle) || '';
  try {
    const r = await call('save_outputs', deleteWav, title);
    const isCurrentTranscript = get(transcript) === transcriptAtStart;
    if (isCurrentTranscript) transcriptSaveState.set(r.ok ? 'saved' : 'idle');
    // A successful save consumes the pending meeting title (auto-save already
    // did the same on the backend), so the next meeting starts fresh. An open
    // saved meeting is the exception: its title is that meeting's persisted
    // value (edited via the sidebar), so the field must stay in sync with it.
    if (r.ok && !get(meetingMetaLoaded)) meetingTitle.set('');
    const message = r.ok
      ? (isCurrentTranscript ? t('recorder.saved') : t('recorder.savedPrevious'))
      : t('error.unexpected', { message: msg(r.error) });
    showToast(message, r.ok ? (isCurrentTranscript ? 'ok' : 'warn') : 'error');
    return r.ok;
  } catch (error) {
    if (get(transcript) === transcriptAtStart) transcriptSaveState.set('idle');
    showToast(t('error.unexpected', { message: error?.message || error }), 'error');
    return false;
  }
}

export async function analyze() {
  // Send the current per-meeting summary customization (sections, detail
  // level, optional free-text instructions) with the request.
  const r = await call('analyze_transcript', get(analysisFocus));
  if (!r.ok) showToast(r.error, 'error');
}

// Name the open meeting with one small request, without creating a summary.
let titleRequest = false;

export async function generateTitle() {
  if (titleRequest) return;
  titleRequest = true;
  try {
    // An edit still waiting in the header's debounce must reach the backend first.
    if (!(await flushMeetingContext())) return;
    const stem = get(currentMeeting)?.stem || '';
    const current = get(meetingTitle) || get(meetings).find((m) => m.stem === stem)?.title || '';
    if (current && !(await confirmDialog({
      title: t('summary.titleReplaceTitle'),
      message: t('summary.titleReplaceText', { title: current }),
      confirmLabel: t('summary.titleReplace'),
      cancelLabel: t('dialog.cancel'),
    }))) return;
    titleGenerating.set(true);
    const r = await call('generate_meeting_title');
    if (!r.ok) showToast(r.error, 'error');
    else if (r.applied) showToast(t('summary.titleDone', { title: r.meeting_title }), 'ok');
    else showToast(t('summary.titleSkipped'), 'warn');
  } catch (error) {
    showToast(t('error.unexpected', { message: error?.message || error }), 'error');
  } finally {
    titleGenerating.set(false);
    titleRequest = false;
  }
}

export function cancelAnalysis() { call('cancel_analysis'); }

export function cancelQuestion() { call('cancel_question'); }

export async function saveAnalysis() {
  const r = await call('save_analysis');
  showToast(
    r.ok ? t('recorder.summarySaved') : t('error.unexpected', { message: msg(r.error) }),
    r.ok ? 'ok' : 'error',
  );
}

// The ask bridge answers with the freshly updated recent-questions ring
// (kept in its own sidecar, outside settings.json); fold it into the
// settings store so suggestion chips react without a full settings reload.
function rememberRecentQuestions(list) {
  if (Array.isArray(list)) {
    settings.update((s) => ({ ...s, recent_questions: list }));
  }
}

export async function askQuestion(question) {
  const r = await call('ask_transcript', question);
  if (!r.ok) {
    showToast(r.error, 'error');
    return false;
  }
  rememberRecentQuestions(r.recent_questions);
  return true;
}

export async function askLiveQuestion(question) {
  const r = await call('ask_live_question', question);
  if (!r.ok) {
    showToast(r.error, 'error');
    return false;
  }
  rememberRecentQuestions(r.recent_questions);
  return true;
}

export function cancelLiveQuestion() { call('cancel_live_question'); }

export function openFolder() { call('open_folder'); }

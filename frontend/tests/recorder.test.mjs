import { test, describe, beforeEach, afterEach } from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { get } from 'svelte/store';
import { setupPywebviewMock } from './helpers.mjs';

setupPywebviewMock();

const {
  recState, settings, modelsState, settingsOpen, meetingGlossary, themName,
  roomMaxSpeakers, analysisFocus, batch, batchChoice, meetingTitle, liveThemName,
  meetingTitlePushed, themNamePushed,
  meetingMetaLoaded, meetingMetaMode, modelDownload, transcript,
  transcriptDraft, transcriptQuality, transcriptionState, hasWav, liveTranscript, liveUnstable,
  toasts,
} = await import('../src/lib/store.js');
const {
  start, stop, retrySave, analyze, save, transcribeImportedBatch, cancelBatch,
} = await import('../src/lib/recorder.js');
const { resetRecordingUi } = await import('../src/lib/store.js');
const { recordingReadout, formatDuration } = await import('../src/lib/format.js');
const { applyEvent } = await import('../src/lib/bridge.js');
const { resolveConfirm } = await import('../src/lib/confirm.js');

test('level ring skips unchanged writes and initializes a remounted SVG', async (context) => {
  const { setupJsdom, loadComponents } = await import('./svelte-components.mjs');
  const { mount, unmount, tick } = await import('./svelte-client.mjs');
  const { level } = await import('../src/lib/store.js');
  const api = window.pywebview.api;
  const dom = setupJsdom();
  window.pywebview = { api };
  const frames = new Map();
  let nextFrame = 0;
  context.mock.method(globalThis, 'requestAnimationFrame', (callback) => {
    frames.set(++nextFrame, callback);
    return nextFrame;
  });
  context.mock.method(globalThis, 'cancelAnimationFrame', (id) => frames.delete(id));
  const advanceFrame = async (now) => {
    assert.ok(frames.size > 0, 'the existing animation loop remains scheduled');
    const pending = [...frames.values()];
    frames.clear();
    pending.forEach((callback) => callback(now));
    await tick();
  };
  const stylePrototype = Object.getPrototypeOf(document.createElementNS('http://www.w3.org/2000/svg', 'circle').style);
  const descriptor = Object.getOwnPropertyDescriptor(stylePrototype, 'strokeDashoffset');
  const writes = new Map();
  Object.defineProperty(stylePrototype, 'strokeDashoffset', {
    ...descriptor,
    set(value) {
      const values = writes.get(this) || [];
      values.push(value);
      writes.set(this, values);
      descriptor.set.call(this, value);
    },
  });
  let instance;
  try {
    const { Recorder } = await loadComponents([
      'components/Recorder.svelte',
      'components/KnownNameInput.svelte',
      'components/TranscriptionProgress.svelte',
      'components/ProgressBar.svelte',
      'components/LivePanel.svelte',
      'components/InterviewSetup.svelte', 'components/InterviewProfileSwitcher.svelte', 'components/InterviewCheck.svelte', 'components/InterviewPrompts.svelte',
      'components/InterviewKnowledge.svelte',
      'components/GhostSettings.svelte',
      'components/InterviewPanel.svelte', 'components/AnswerText.svelte',
      'components/Dropdown.svelte',
      'components/Expandable.svelte',
      'components/GlossaryCounter.svelte',
      'components/GlossaryHubDialog.svelte',
    'components/GlossaryBudget.svelte',
      'components/GlossaryEditor.svelte',
      'components/GlossaryExternalDraftDialog.svelte',
      'components/TemplatePickerDialog.svelte',
      'components/Dialog.svelte',
    ]);
    resetRecordingUi();
    modelDownload.set(null);
    settings.update((state) => ({
      ...state, mode: 'call', engine: 'groq', live_transcription: false, animations: true,
    }));
    instance = mount(Recorder, { target: document.body });
    await tick();
    const ring = document.querySelector('.lvl-fg');
    assert.ok(ring);
    assert.deepEqual(writes.get(ring.style), ['339.29'], 'mount seeds the SVG before a frame');
    await advanceFrame(0);
    await advanceFrame(16);
    await advanceFrame(32);
    assert.equal(writes.get(ring.style).length, 1, 'unchanged frames must not write again');

    recState.set('recording');
    level.set(0.5);
    await tick();
    await advanceFrame(48);
    assert.equal(writes.get(ring.style).length, 2, 'a changed level writes once');
    const changedOffset = Number(ring.style.strokeDashoffset);
    assert.ok(changedOffset < 339.29 && changedOffset > 169.645);
    await advanceFrame(48);
    assert.equal(writes.get(ring.style).length, 2, 'an unchanged smoothed value must not write');
    await advanceFrame(64);
    assert.equal(writes.get(ring.style).length, 3, 'continued smoothing still updates the ring');
    assert.ok(Number(ring.style.strokeDashoffset) < changedOffset);

    await unmount(instance);
    instance = null;
    recState.set('idle');
    resetRecordingUi();
    instance = mount(Recorder, { target: document.body });
    await tick();
    const remountedRing = document.querySelector('.lvl-fg');
    assert.notEqual(remountedRing, ring);
    assert.deepEqual(writes.get(remountedRing.style), ['339.29'], 'a new SVG gets its own seed');
    await advanceFrame(80);
    await advanceFrame(96);
    assert.equal(writes.get(remountedRing.style).length, 1, 'remounted unchanged frames skip writes');
    assert.equal(writes.get(ring.style).length, 3, 'the detached SVG is no longer updated');
  } finally {
    if (instance) await unmount(instance);
    Object.defineProperty(stylePrototype, 'strokeDashoffset', descriptor);
    resetRecordingUi();
    dom.window.close();
    globalThis.window = { pywebview: { api } };
  }
});

describe('recorder readout', () => {
  const toSeconds = (text) => text.split(':').reduce((total, part) => total * 60 + Number(part), 0);

  test('floors while capturing so a live second never shows ahead', () => {
    assert.equal(recordingReadout(166.9, true), '00:02:46');
    assert.equal(recordingReadout(0.6, true), '00:00:00');
  });

  test('matches the sidebar duration once capture closes', () => {
    // Both render the same frozen seconds value; differing rounding read 2:46
    // next to 2:47 for one recording.
    for (const seconds of [166.9, 166.4, 59.6, 3599.7]) {
      assert.equal(
        toSeconds(recordingReadout(seconds, false)),
        toSeconds(formatDuration(seconds)),
        `the readout and the sidebar duration must agree at ${seconds}s`,
      );
    }
  });
});

describe('recorder', () => {
  let originalSetTimeout;
  beforeEach(() => {
    originalSetTimeout = globalThis.setTimeout;
    globalThis.setTimeout = () => 0;
  });
  afterEach(() => {
    globalThis.setTimeout = originalSetTimeout;
  });

  test('concurrent Start actions share one bridge request', async () => {
    let finishStart;
    let calls = 0;
    window.pywebview.api.start_recording = () => {
      calls += 1;
      return new Promise((resolve) => {
        finishStart = resolve;
      });
    };
    recState.set('idle');
    transcriptionState.set('idle');
    modelDownload.set(null);
    settings.update((state) => ({ ...state, mode: 'call', engine: 'groq' }));

    const first = start();
    const second = start();

    assert.equal(first, second, 'both actions must await the same in-flight Start');
    assert.equal(calls, 1);
    finishStart({ ok: true });
    await Promise.all([first, second]);
  });

  test('mouse stop shows the stop-hotkey toast once per session', async () => {
    window.pywebview.api.stop_recording = async () => ({ ok: true });
    settings.update((state) => ({
      ...state, global_hotkey_start: 'alt+r', global_hotkey_stop: 'alt+s',
    }));
    toasts.set([]); // earlier tests may have left toasts (dismissal is timer-driven)

    recState.set('recording');
    await stop('mouse');
    let messages = get(toasts).map((toast) => toast.message);
    assert.equal(messages.length, 1, 'the first mouse stop teaches the stop hotkey');
    assert.match(messages[0], /Alt\+S/);

    recState.set('recording');
    await stop('mouse');
    messages = get(toasts).map((toast) => toast.message);
    assert.equal(messages.length, 1, 'the hint is capped at once per session');

    recState.set('recording');
    await stop('hotkey');
    messages = get(toasts).map((toast) => toast.message);
    assert.equal(messages.length, 1, 'hotkey stops never show a hint');
  });

  test('analyze sends the current summary focus with the request', async () => {
    let captured;
    window.pywebview.api.analyze_transcript = (focus) => {
      captured = focus;
      return { ok: true };
    };
    analysisFocus.set({
      sections: ['tasks'],
      emphasis: 'detailed',
      instructions: 'подчеркни дедлайны',
    });

    await analyze();

    assert.deepEqual(captured, {
      sections: ['tasks'],
      emphasis: 'detailed',
      instructions: 'подчеркни дедлайны',
    });
  });

  test('stop updates the controls before the bridge call resolves', async () => {
    let finishStop;
    window.pywebview.api.stop_recording = () => new Promise((resolve) => {
      finishStop = resolve;
    });
    recState.set('recording');
    const pending = stop();
    assert.equal(
      get(recState),
      'saving',
      'Stop must update the controls before the bridge call resolves',
    );
    finishStop({ ok: true });
    await pending;
    assert.equal(get(recState), 'saving');
  });

  test('a rejected stop restores the previous recording state', async () => {
    window.pywebview.api.stop_recording = async () => ({
      ok: false,
      error: { key: 'error.noActiveRecording', params: {} },
    });
    recState.set('paused');
    await stop();
    assert.equal(
      get(recState),
      'paused',
      'A rejected Stop must restore the previous recording state',
    );
  });

  test('a failed source save enters the retryable save_error state', async () => {
    window.pywebview.api.stop_recording = async () => ({
      ok: false,
      retryable: true,
      error: { key: 'error.saveFailed', params: { message: 'disk full' } },
    });
    recState.set('recording');

    await stop();

    assert.equal(
      get(recState),
      'save_error',
      'A frozen RAM recording must not look like active capture after save failure',
    );
  });

  test('retrySave persists the same frozen recording again', async () => {
    let calls = 0;
    window.pywebview.api.stop_recording = async () => {
      calls += 1;
      return { ok: true, paths: { me: 'meeting_me.opus' } };
    };
    recState.set('save_error');

    await retrySave();

    assert.equal(calls, 1);
    assert.equal(
      get(recState),
      'saving',
      'The backend state event owns the successful transition to idle',
    );
  });

  test('recorder renders a localized save recovery action', async () => {
    const source = await readFile(
      new URL('../src/components/Recorder.svelte', import.meta.url),
      'utf8',
    );

    assert.match(source, /\$recState === 'save_error'/);
    assert.match(source, /on:click=\{retrySave\}/);
    assert.match(source, /\$t\('status\.saveError'\)/);
    assert.match(source, /\$t\('recorder\.retry'\)/);
  });

  test('missing whisper downloads directly instead of opening settings', async () => {
    const modelCalls = [];
    window.pywebview.api.start_recording = async () => ({
      ok: false,
      error: {
        key: 'error.localModelNotDownloaded',
        params: { name: 'Whisper medium' },
      },
    });
    window.pywebview.api.set_model = async (value) => {
      modelCalls.push(['set_model', value]);
    };
    window.pywebview.api.download_model = async (id) => {
      modelCalls.push(['download_model', id]);
      return { ok: true };
    };
    recState.set('idle');
    settingsOpen.set(false);
    settings.update((state) => ({ ...state, engine: 'local', model: 'medium' }));
    modelsState.set({
      models: [{
        id: 'whisper-medium', name: 'Whisper medium', downloaded: false,
        approx_bytes: 1_000,
      }],
      download: null,
    });

    // The download suggestion is the themed confirmDialog (not window.confirm);
    // accept it so start() proceeds to download the missing Whisper model.
    // ``start()`` reaches the dialog only after the bridge round-trip, so let
    // the microtask queue drain before resolving it.
    const pending = start();
    await new Promise((resolve) => setImmediate(resolve));
    resolveConfirm(true);
    await pending;

    assert.deepEqual(modelCalls, [
      ['set_model', 'medium'],
      ['download_model', 'whisper-medium'],
    ]);
    assert.equal(
      get(settingsOpen),
      false,
      'missing Whisper should download directly instead of opening Settings',
    );
  });

  test('meeting context replaces stale per-meeting glossary and name', () => {
    meetingGlossary.set(['old term']);
    themName.set('Old person');

    applyEvent({
      kind: 'meeting_context',
      payload: { meeting_glossary: [], them_name: '' },
    });

    assert.deepEqual(get(meetingGlossary), []);
    assert.equal(get(themName), '');
  });

  test('quick done provenance survives improvement running state', () => {
    const quick = [{ start: 0, speaker: 'me', text: 'Quick text' }];
    hasWav.set(true);
    applyEvent({
      kind: 'done',
      payload: ['meeting_quick', quick, 'call', { quality: 'quick' }],
    });
    assert.equal(get(transcriptQuality), 'quick');
    assert.deepEqual(get(transcript), quick);

    applyEvent({ kind: 'transcription_state', payload: 'running' });
    assert.equal(get(transcriptionState), 'running');
    assert.deepEqual(
      get(transcript),
      quick,
      'Improve must not hide the complete quick transcript',
    );

    // The backend re-publishes the preserved workspace while the replacement
    // ASR runs (draft false, finalizing true). The UI must stay in the
    // running state so the quick-card keeps its Cancel action instead of
    // offering Improve again mid-pass.
    applyEvent({
      kind: 'done',
      payload: [
        'meeting_quick',
        quick,
        'call',
        { draft: false, finalizing: true, quality: 'quick', duration: 1 },
      ],
    });
    assert.equal(
      get(transcriptionState),
      'running',
      'an in-flight final pass must stay running during Improve',
    );
    assert.equal(get(transcriptDraft), false);
    assert.equal(get(transcriptQuality), 'quick');
    assert.deepEqual(get(transcript), quick);
  });

  test('legacy done events default to unknown quality', () => {
    applyEvent({
      kind: 'done',
      payload: ['meeting_old', [{ start: 0, speaker: 'me', text: 'Old' }], 'call'],
    });
    assert.equal(get(transcriptQuality), 'unknown');
  });

  test('streaming deltas append committed text and replace mutable channel tails', () => {
    applyEvent({ kind: 'state', payload: 'recording' });
    applyEvent({
      kind: 'live_delta',
      payload: {
        generation: 11,
        stream: 'me',
        committed: [{ start: 0, speaker: 'me', text: 'Hello' }],
        unstable: { start: 0.3, speaker: 'me', text: 'wor' },
      },
    });
    applyEvent({
      kind: 'live_delta',
      payload: {
        generation: 11,
        stream: 'me',
        committed: [],
        unstable: { start: 0.3, speaker: 'me', text: 'world' },
      },
    });

    assert.deepEqual(get(liveTranscript), [
      { start: 0, speaker: 'me', text: 'Hello' },
    ]);
    assert.equal(get(liveUnstable).me.text, 'world');

    applyEvent({
      kind: 'live_delta',
      payload: {
        generation: 10,
        stream: 'them',
        committed: [{ start: 0, speaker: 'them', text: 'Late' }],
        unstable: null,
      },
    });
    assert.equal(get(liveTranscript).length, 1, 'stale generation must be ignored');
  });

  test('a committed delta finishing during pause remains visible', () => {
    applyEvent({ kind: 'state', payload: 'recording' });
    applyEvent({ kind: 'state', payload: 'paused' });
    applyEvent({
      kind: 'live_delta',
      payload: {
        generation: 12,
        stream: 'them',
        committed: [{ start: 1, speaker: 'them', text: 'Finished before pause' }],
        unstable: null,
      },
    });

    assert.equal(get(liveTranscript).at(-1).text, 'Finished before pause');
  });

  test('Room start passes the selected maximum speaker count', async () => {
    const calls = [];
    window.pywebview.api.start_recording = async (maxSpeakers) => {
      calls.push(maxSpeakers);
      return { ok: true };
    };
    recState.set('idle');
    settings.update((state) => ({ ...state, mode: 'room', engine: 'groq' }));
    roomMaxSpeakers.set(3);

    await start();

    assert.deepEqual(calls, [3]);
  });

  test('Online room start passes the selected maximum speaker count', async () => {
    const calls = [];
    window.pywebview.api.start_recording = async (maxSpeakers) => {
      calls.push(maxSpeakers);
      return { ok: true };
    };
    recState.set('idle');
    settings.update((state) => ({ ...state, mode: 'online', engine: 'groq' }));
    roomMaxSpeakers.set(10);

    await start();

    assert.deepEqual(calls, [10]);
  });

  test('oversized recorder content remains reachable in a short window', async () => {
    const source = await readFile(
      new URL('../src/components/Recorder.svelte', import.meta.url),
      'utf8',
    );

    assert.match(source, /\.recorder\s*\{[\s\S]*?justify-content:\s*safe center;/);
    assert.match(source, /\.recorder\s*\{[\s\S]*?overflow-y:\s*auto;/);
  });

  test('transcribeImportedBatch reflects intent and rolls back on rejection', async () => {
    window.pywebview.api.transcribe_imported_batch = async () => ({
      ok: false,
      error: { key: 'error.batchRunning', params: {} },
    });
    batchChoice.set({
      files: [{ path: '/tmp/a.wav' }, { path: '/tmp/b.wav' }],
      diarization_available: false,
    });

    const ok = await transcribeImportedBatch(['/tmp/a.wav', '/tmp/b.wav'], false);

    assert.equal(ok, false);
    // The optimistic running snapshot is rolled back on a synchronous refusal.
    assert.equal(get(batch).state, 'idle');
    assert.equal(get(batchChoice), null);
  });

  test('transcribeImportedBatch keeps the running snapshot while the batch runs', async () => {
    window.pywebview.api.transcribe_imported_batch = async () => ({ ok: true });

    const ok = await transcribeImportedBatch(['/tmp/a.wav', '/tmp/b.wav'], false);

    assert.equal(ok, true);
    const b = get(batch);
    assert.equal(b.state, 'running');
    assert.equal(b.total, 2);
    assert.equal(b.jobs[0].name, 'a.wav');
  });

  test('batch events drive the batch store, including per-file progress', () => {
    applyEvent({
      kind: 'batch',
      payload: {
        state: 'running', total: 2, done: 1, failed: 0, cancelled: 0,
        current: 1, current_name: 'b.wav',
        jobs: [
          { name: 'a.wav', stem: 'a', status: 'done', error: null, progress: null },
          { name: 'b.wav', stem: 'b', status: 'running', error: null, progress: [3, 10] },
        ],
      },
    });
    assert.equal(get(batch).state, 'running');
    assert.equal(get(batch).current_name, 'b.wav');
    assert.equal(get(batch).done, 1);

    applyEvent({ kind: 'batch_progress', payload: [1, 5, 10] });
    assert.deepEqual(get(batch).jobs[1].progress, [5, 10]);
    // The done row is untouched by the progress event.
    assert.equal(get(batch).jobs[0].status, 'done');
  });

  test('meeting_context syncs the pending meeting title', () => {
    applyEvent({
      kind: 'meeting_context',
      payload: { meeting_glossary: [], them_name: '', meeting_title: 'План на квартал' },
    });
    assert.equal(get(meetingTitle), 'План на квартал');

    applyEvent({
      kind: 'meeting_context',
      payload: { meeting_glossary: [], them_name: '', meeting_title: '' },
    });
    assert.equal(get(meetingTitle), '');
  });

  test('meeting_context loaded flag drives saved-meeting meta editing', () => {
    applyEvent({
      kind: 'meeting_context',
      payload: {
        meeting_glossary: [], them_name: 'Анна', meeting_title: 'План',
        loaded: true, mode: 'call',
      },
    });
    assert.equal(get(meetingTitle), 'План');
    assert.equal(get(themName), 'Анна');
    assert.equal(get(meetingMetaLoaded), true);
    assert.equal(get(meetingMetaMode), 'call');

    // A recording start returns to pending context (no ``loaded`` key).
    applyEvent({
      kind: 'meeting_context',
      payload: { meeting_glossary: [], them_name: '', meeting_title: '', mode: 'call' },
    });
    assert.equal(get(meetingMetaLoaded), false);
    assert.equal(get(meetingTitle), '');
  });

  test('meeting_context records pushed title/name for the sidebar echo guard', () => {
    // BUG-001a: a backend-authored value is the persisted truth already; the
    // sidebar must not echo it back (an empty restore push with loaded:true
    // would otherwise erase the stored title of the open meeting).
    applyEvent({
      kind: 'meeting_context',
      payload: {
        meeting_glossary: [], them_name: 'Анна', meeting_title: 'План',
        loaded: true, mode: 'call',
      },
    });
    assert.equal(get(meetingTitlePushed), 'План');
    assert.equal(get(themNamePushed), 'Анна');

    applyEvent({
      kind: 'meeting_context',
      payload: { meeting_glossary: [], them_name: '', meeting_title: '', loaded: true, mode: 'call' },
    });
    assert.equal(get(meetingTitlePushed), '');
    assert.equal(get(themNamePushed), '');
    assert.equal(get(meetingTitle), '');
    assert.equal(get(themName), '');

    resetRecordingUi();
    assert.equal(get(meetingTitlePushed), '');
    assert.equal(get(themNamePushed), '');
  });

  test('resetRecordingUi clears the meeting title and saved-meta flags', () => {
    meetingTitle.set('Старое название');
    meetingMetaLoaded.set(true);
    meetingMetaMode.set('call');
    themName.set('Анна');

    resetRecordingUi();

    assert.equal(get(meetingTitle), '');
    assert.equal(get(themName), '');
    assert.equal(get(meetingMetaLoaded), false);
    assert.equal(get(meetingMetaMode), '');
  });

  test('recording start freezes the name used by live-draft labels', () => {
    themName.set('Alice');
    applyEvent({ kind: 'state', payload: 'recording' });
    assert.equal(get(liveThemName), 'Alice');
    // A name typed mid-call must not rewrite already-displayed live lines.
    themName.set('Bob');
    assert.equal(get(liveThemName), 'Alice');
  });

  test('a successful save consumes the pending meeting title', async () => {
    window.pywebview.api.save_outputs = async () => ({ ok: true });
    settings.update((state) => ({ ...state, delete_wav_after: false }));
    meetingTitle.set('План на квартал');
    transcript.set([]);

    await save();

    assert.equal(get(meetingTitle), '');
  });

  test('a successful save keeps an open saved meeting title in the field', async () => {
    window.pywebview.api.save_outputs = async () => ({ ok: true });
    settings.update((state) => ({ ...state, delete_wav_after: false }));
    meetingTitle.set('План на квартал');
    meetingMetaLoaded.set(true);
    transcript.set([]);

    await save();

    // The open meeting's title is a persisted value, not pending context, so
    // a manual save must not wipe the field (backend already owns it).
    assert.equal(get(meetingTitle), 'План на квартал');
    meetingMetaLoaded.set(false);
  });

  test('store seeds animations on by default', async () => {
    const source = await readFile(
      new URL('../src/lib/store.js', import.meta.url),
      'utf8',
    );
    assert.match(source, /animations:\s*true/, 'store default enables animations');
  });

  test('settings event toggles the animations preference', () => {
    applyEvent({ kind: 'settings', payload: { animations: false } });
    assert.equal(get(settings).animations, false);
    applyEvent({ kind: 'settings', payload: { animations: true } });
    assert.equal(get(settings).animations, true);
  });

  test('recorder reduces motion from both the app setting and the OS signal', async () => {
    const source = await readFile(
      new URL('../src/components/Recorder.svelte', import.meta.url),
      'utf8',
    );

    assert.match(source, /settings\.subscribe\(syncMotion\)/, 'must subscribe to the settings store');
    assert.match(source, /prefers-reduced-motion/, 'must keep listening to the OS signal');
    assert.match(source, /motionReduced\(/, 'must use the shared motionReduced helper');
  });

  test('recorder parks the rAF loop when idle under reduced motion', async () => {
    const source = await readFile(
      new URL('../src/components/Recorder.svelte', import.meta.url),
      'utf8',
    );

    assert.match(source, /reducedMotion && !capturing/, 'park condition');
    assert.match(source, /if \(capturing\) wakeDial\(\)/, 'capture start wakes the loop');
  });

  test('cancelBatch forwards to the bridge', () => {
    let called = false;
    window.pywebview.api.cancel_batch = async () => {
      called = true;
      return { ok: true };
    };
    cancelBatch();
    // The bridge call is fire-and-forget; flush the microtask queue.
    return new Promise((resolve) => setImmediate(() => {
      assert.equal(called, true);
      resolve();
    }));
  });

  test('partial live events append deltas and keep order', () => {
    try {
      recState.set('recording');
      liveTranscript.set([]);
      applyEvent({
        kind: 'partial',
        payload: ['stem', [{ start: 5, speaker: 'them', text: 'b' }], 'call'],
      });
      applyEvent({
        kind: 'partial',
        payload: ['stem', [{ start: 1, speaker: 'me', text: 'a' }], 'call'],
      });
      const segments = get(liveTranscript);
      assert.equal(segments.length, 2, 'each window appends its own segments');
      assert.equal(segments[0].text, 'a', 'merged list stays sorted by start');
    } finally {
      recState.set('idle');
    }
  });

  test('a stale live generation is superseded by a newer recording', () => {
    try {
      // Start a recording: the state reset clears the drawer and the generation.
      recState.set('recording');
      applyEvent({ kind: 'state', payload: 'recording' });
      // An old-generation event that was still queued when the reset ran gets
      // adopted as the live generation (the drawer cannot tell it apart).
      applyEvent({
        kind: 'live_delta',
        payload: {
          generation: 7,
          stream: 'me',
          committed: [{ start: 1, end: 2, speaker: 'me', text: 'stale line' }],
          unstable: null,
        },
      });
      assert.equal(get(liveTranscript).length, 1);

      // The new recording's first delta must supersede the stale adoption and
      // rebuild the drawer from its own generation instead of being dropped.
      applyEvent({
        kind: 'live_delta',
        payload: {
          generation: 8,
          stream: 'me',
          committed: [{ start: 0.5, end: 1, speaker: 'me', text: 'fresh line' }],
          unstable: null,
        },
      });
      const segments = get(liveTranscript);
      assert.equal(segments.length, 1);
      assert.equal(segments[0].text, 'fresh line');

      // Older generations are still rejected afterwards.
      applyEvent({
        kind: 'live_delta',
        payload: {
          generation: 7,
          stream: 'them',
          committed: [{ start: 3, end: 4, speaker: 'them', text: 'late stale' }],
          unstable: null,
        },
      });
      assert.equal(get(liveTranscript).length, 1);
    } finally {
      recState.set('idle');
    }
  });
});

import { test, describe, beforeEach, afterEach, after } from 'node:test';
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
  toasts, windowVisible, recordReadiness, readinessAttention, view, localSetup, devices, audioDevices, channelHealth,
} = await import('../src/lib/store.js');
const {
  start, stop, retrySave, analyze, save, transcribeImportedBatch, cancelBatch,
} = await import('../src/lib/recorder.js');
const { resetRecordingUi } = await import('../src/lib/store.js');
const { recordingReadout, formatDuration } = await import('../src/lib/format.js');
const { applyEvent } = await import('../src/lib/bridge.js');
const { resolveConfirm } = await import('../src/lib/confirm.js');

const RECORDER_COMPONENTS = [
  'components/Recorder.svelte', 'components/MeetAutoCard.svelte',
  'components/RecordReadiness.svelte',
  'components/KnownNameInput.svelte',
  'components/ConversationDisc.svelte', 'components/TranscriptionProgress.svelte',
  'components/ProgressBar.svelte',
  'components/LivePanel.svelte',
  'components/InterviewSetup.svelte', 'components/InterviewProfileSwitcher.svelte', 'components/InterviewCheck.svelte', 'components/InterviewPrompts.svelte',
  'components/InterviewKnowledge.svelte',
  'components/GhostSettings.svelte', 'components/HotkeyInput.svelte',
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
];

// One jsdom for every mounted-Recorder test: the Svelte runtime keeps the DOM
// accessors of the first window it sees, so a second window cannot be used.
let recorderDom = null;
let recorderComponent = null;
after(() => { recorderDom?.window.close(); });

// Mounts the real Recorder in jsdom with a manual animation-frame clock.
async function recorderHarness(context, initialSettings = {}, { soundCheckOpens = true } = {}) {
  const { setupJsdom, loadComponents } = await import('./svelte-components.mjs');
  const { mount, unmount, tick } = await import('./svelte-client.mjs');
  const api = window.pywebview.api;
  if (!recorderDom) recorderDom = setupJsdom();
  else globalThis.window = recorderDom.window;
  window.pywebview = { api };
  const frames = new Map();
  let nextFrame = 0;
  context.mock.method(globalThis, 'requestAnimationFrame', (callback) => {
    frames.set(++nextFrame, callback);
    return nextFrame;
  });
  context.mock.method(globalThis, 'cancelAnimationFrame', (id) => frames.delete(id));
  // jsdom has no active window; the user is looking at this one.
  context.mock.method(document, 'hasFocus', () => true);
  if (!recorderComponent) recorderComponent = (await loadComponents(RECORDER_COMPONENTS)).Recorder;
  const Recorder = recorderComponent;
  resetRecordingUi();
  recState.set('idle');
  modelDownload.set(null);
  settings.update((state) => ({
    ...state, mode: 'call', engine: 'groq', live_transcription: false, animations: true,
    ...initialSettings,
  }));
  const calls = [];
  const stubs = {
    sound_check_start: async () => {
      calls.push('start');
      return soundCheckOpens ? { ok: true, channels: ['me'] } : { ok: false, error: { key: 'error.micTestFailed' } };
    },
    sound_check_stop: async () => { calls.push('stop'); return { ok: true }; },
    get_capture_envelope: async () => ({ ok: true, active: false, step: 1, me: [], them: null }),
  };
  Object.assign(api, stubs);
  const instance = mount(Recorder, { target: document.body });
  await tick();
  return {
    calls,
    frames,
    tick,
    async settle() {
      for (let i = 0; i < 4; i += 1) await Promise.resolve();
      await tick();
    },
    async advanceFrame(now) {
      const pending = [...frames.values()];
      frames.clear();
      pending.forEach((callback) => callback(now));
      await tick();
    },
    async close() {
      await unmount(instance);
      for (const name of Object.keys(stubs)) delete api[name];
      recState.set('idle');
      resetRecordingUi();
      windowVisible.set(true);
      settings.update((state) => ({ ...state, live_transcription: false, animations: true, mode: 'call' }));
      globalThis.window = { pywebview: { api } };
    },
  };
}

test('the conversation disc is the one transport in every layout', async (context) => {
  const harness = await recorderHarness(context);
  try {
    const hubs = document.querySelectorAll('.disc-block button.hub');
    assert.equal(hubs.length, 1, 'one Start/Stop button');
    const hub = hubs[0];
    assert.ok(hub.getAttribute('aria-label'));
    assert.equal(hub.querySelector('.clock').textContent, '00:00:00', 'the clock lives on the label');
    assert.equal(document.querySelector('.timer'), null);
    assert.equal(document.querySelector('.record'), null, 'the old lens is gone');
    // A call shows both channels as meters, a room recording only the microphone.
    assert.equal(document.querySelectorAll('.legend [role="meter"]').length, 2);
    settings.update((state) => ({ ...state, mode: 'room' }));
    await harness.tick();
    assert.equal(document.querySelectorAll('.legend [role="meter"]').length, 1);

    // Live text: the same disc shrinks into the compact transport, with the
    // clock beside it, so the trace it holds survives the layout change.
    settings.update((state) => ({ ...state, mode: 'call', live_transcription: true }));
    recState.set('recording');
    await harness.tick();
    assert.ok(document.querySelector('.disc-block.compact'));
    assert.equal(document.querySelector('.disc-block button.hub'), hub);
    assert.equal(hub.querySelector('.clock'), null);
    assert.equal(document.querySelector('.legend'), null);
    assert.equal(document.querySelectorAll('.timer').length, 1);
  } finally {
    await harness.close();
  }
});

test('a channel in trouble is named in the legend while recording', async (context) => {
  const harness = await recorderHarness(context);
  try {
    recState.set('recording');
    applyEvent({
      kind: 'channel_health',
      payload: {
        mode: 'call',
        me: { level: 0.4, state: 'ok', message: { key: 'recorder.recording', params: {} } },
        them: { level: 0, state: 'missing', message: { key: 'recorder.noData', params: {} } },
      },
    });
    await harness.tick();
    const mine = document.querySelector('.legend .chan.me .what');
    const theirs = document.querySelector('.legend .chan.them .what');
    assert.equal(mine.classList.contains('danger') || mine.classList.contains('warn'), false);
    assert.ok(theirs.classList.contains('danger'));
    assert.notEqual(theirs.textContent, mine.textContent);
    assert.equal(document.querySelector('.legend .chan.them').getAttribute('aria-valuetext'), theirs.textContent);
  } finally {
    await harness.close();
  }
});

test('the legend names the devices and one line tells about a headset', async (context) => {
  context.mock.timers.enable({ apis: ['setTimeout'] });
  // The check opens the microphone alone: system sound is found later.
  const harness = await recorderHarness(context);
  const api = window.pywebview.api;
  const auto = { me: true, them: true };
  const mic = (kind) => ({ kind, name: `${kind} device`, on: kind === 'headset', moving: false });
  const out = (kind) => ({ kind, name: `${kind} device`, on: kind === 'headphones', moving: false });
  const words = () => [...document.querySelectorAll('.legend .what')].map((node) => node.textContent);
  const line = () => document.querySelector('.disc-block .note');
  const show = async (picture) => {
    applyEvent({ kind: 'audio_devices', payload: { marks: [], auto, ...picture } });
    await harness.tick();
  };
  const messages = () => get(toasts).map((toast) => toast.message);
  try {
    assert.deepEqual(words(), ['Microphone', 'System sound'], 'unknown devices keep the general words');
    await harness.settle();
    await show({ worn: false, boom: false, me: mic('built_in'), them: { ...out('other'), name: '' } });
    assert.deepEqual(words(), ['Built-in microphone', 'No data']);
    await show({ worn: false, boom: false, me: mic('built_in'), them: out('speakers') });
    assert.deepEqual(words(), ['Built-in microphone', 'Speakers']);
    assert.equal(document.querySelector('.legend .what').title, 'built_in device');
    assert.equal(line(), null, 'the first picture is not an event');

    // A headset next to a microphone chosen by name: one click takes it.
    let asked = 0;
    api.use_windows_devices = async () => { asked += 1; return { ok: true }; };
    const chosen = { worn: true, boom: true, me: mic('built_in'), them: out('headphones'), auto: { me: false, them: true } };
    await show(chosen);
    assert.match(line().textContent, /another microphone is selected/);
    line().querySelector('button').click();
    await harness.settle();
    assert.equal(asked, 1);
    assert.equal(line(), null);

    await show({ worn: true, boom: true, me: mic('headset'), them: out('headphones') });
    assert.deepEqual(words(), ['Headset microphone', 'Headphones']);
    assert.equal(line().textContent.trim(), 'Headset connected');
    assert.equal(line().querySelector('button'), null);
    const laptop = { worn: false, boom: false, me: mic('built_in'), them: out('speakers') };
    await show(laptop);
    assert.equal(line().textContent.trim(), 'Headset disconnected');
    context.mock.timers.tick(4000);
    await harness.tick();
    assert.equal(line(), null, 'the line leaves by itself');

    // The devices of a running recording are locked: words, no button.
    recState.set('recording');
    await harness.tick();
    await show(chosen);
    assert.match(line().textContent, /another microphone is selected/);
    assert.equal(line().querySelector('button'), null);
    assert.deepEqual(messages(), [], 'the big disc needs no toast');

    // Beside live text the disc is small: the names stand under the meters
    // and the news is a toast.
    settings.update((state) => ({ ...state, live_transcription: true }));
    channelHealth.set({ mode: 'call', me: { state: 'ok', level: 0.2 }, them: { state: 'ok', level: 0.2 } });
    await show(laptop);
    assert.equal(line(), null);
    assert.deepEqual([...document.querySelectorAll('.mini-device')].map((node) => node.textContent), ['Built-in microphone', 'Speakers']);
    assert.deepEqual(messages(), ['Headset disconnected']);
    // Found and in use a moment later is one message, not two.
    const found = { worn: true, boom: true, me: { ...mic('built_in'), moving: true }, them: { ...out('speakers'), moving: true } };
    await show(found);
    context.mock.timers.tick(700);
    await show({ worn: true, boom: true, me: mic('headset'), them: out('headphones') });
    context.mock.timers.tick(3000);
    assert.deepEqual(messages(), ['Headset disconnected', 'Headset connected']);
    // Without sound in the headphones the recording stays where it was.
    await show(laptop);
    await show(found);
    context.mock.timers.tick(1500);
    assert.equal(messages().at(-1), 'Headset found');

    // Nobody reads a hidden window; it opens with the headphones already on.
    const told = messages().length;
    windowVisible.set(false);
    await show(laptop);
    assert.equal(messages().length, told);
  } finally {
    toasts.set([]);
    delete api.use_windows_devices;
    audioDevices.set(null);
    await harness.close();
  }
});

test('automatic system sound moves on without restarting the sound check', async (context) => {
  const harness = await recorderHarness(context);
  const known = get(devices);
  try {
    devices.set({ ...known, mic: 'Mic', loopback: 'Auto A', loopback_auto: true });
    await harness.settle();
    harness.calls.length = 0;
    // The backend listens to the new output by itself (REC-008).
    devices.set({ ...known, mic: 'Mic', loopback: 'Auto B', loopback_auto: true });
    await harness.settle();
    assert.deepEqual(harness.calls, []);
    devices.set({ ...known, mic: 'Mic', loopback: 'Speakers', loopback_auto: false });
    await harness.settle();
    assert.deepEqual(harness.calls, ['stop', 'start']);
  } finally {
    devices.set(known);
    await harness.close();
  }
});

test('the idle disc listens by itself while the window is on screen; hiding it and Start close the check', async (context) => {
  context.mock.timers.enable({ apis: ['setTimeout'] });
  const initialDevices = get(devices);
  const harness = await recorderHarness(context);
  try {
    await harness.settle();
    assert.deepEqual(harness.calls, ['start'], 'no pointing needed: the check opens with the screen');
    // The check opened only the microphone: the legend says system sound is missing.
    assert.ok(document.querySelector('.legend .chan.them .what').classList.contains('danger'));
    assert.equal(document.querySelector('.legend .chan.me .what').classList.contains('danger'), false);

    // Signal events must reach the disc, including its canvas-frame readout.
    applyEvent({ kind: 'sound_check_level', payload: { channel: 'me', level: 0.8 } });
    await harness.settle();
    assert.equal(document.querySelector('.legend .chan.me').getAttribute('aria-valuenow'), '0.8');
    await harness.advanceFrame(40);
    assert.ok(Number(document.querySelector('.disc-block').style.getPropertyValue('--me-lamp')) > 0);

    applyEvent({ kind: 'devices', payload: { ...get(devices), mic: 'Changed microphone' } });
    await harness.settle();
    assert.deepEqual(harness.calls, ['start', 'stop', 'start'], 'a device change stops the old check before reopening it');
    harness.calls.length = 0;

    // A second device change can arrive before the first open replies.
    // Its stale failure must neither retry nor clear the replacement's state.
    const api = window.pywebview.api;
    const startCheck = api.sound_check_start;
    let finishOpen;
    api.sound_check_start = () => {
      api.sound_check_start = startCheck;
      harness.calls.push('start');
      return new Promise((resolve) => { finishOpen = resolve; });
    };
    devices.update((state) => ({ ...state, mic: 'Opening microphone' }));
    await harness.settle();
    assert.deepEqual(harness.calls, ['stop', 'start']);
    devices.update((state) => ({ ...state, mic: 'Replacement microphone' }));
    await harness.settle();
    assert.deepEqual(harness.calls, ['stop', 'start'], 'the replacement waits for the opening probe');
    finishOpen({ ok: false });
    await harness.settle();
    await harness.settle();
    assert.deepEqual(harness.calls, ['stop', 'start', 'stop', 'start']);
    assert.equal(document.querySelector('.legend .chan.me .what').classList.contains('danger'), false);
    harness.calls.length = 0;

    // A native hide already closed the probes. A quick restore must reopen
    // them even when the page's two-second visibility grace has not elapsed.
    windowVisible.set(false);
    await harness.settle();
    assert.deepEqual(harness.calls, ['stop'], 'a native hide invalidates the open check immediately');

    windowVisible.set(true);
    await harness.settle();
    assert.deepEqual(harness.calls, ['stop', 'start'], 'back on screen, listening again');
    context.mock.timers.tick(2000);
    await harness.settle();
    assert.deepEqual(harness.calls, ['stop', 'start'], 'the old hide timer cannot close the new check');

    // Page-only visibility still has a short grace: no host closed its probes.
    Object.defineProperty(document, 'hidden', { configurable: true, value: true });
    document.dispatchEvent(new Event('visibilitychange'));
    await harness.settle();
    context.mock.timers.tick(1999);
    await harness.settle();
    assert.deepEqual(harness.calls, ['stop', 'start']);
    Object.defineProperty(document, 'hidden', { configurable: true, value: false });
    document.dispatchEvent(new Event('visibilitychange'));
    await harness.settle();
    context.mock.timers.tick(1);
    await harness.settle();
    assert.deepEqual(harness.calls, ['stop', 'start'], 'a quick page-only hide keeps the running check');

    recState.set('recording');
    await harness.settle();
    assert.deepEqual(harness.calls, ['stop', 'start', 'stop'], 'Start closes an open check');
  } finally {
    delete document.hidden;
    await harness.close();
    devices.set(initialDevices);
    context.mock.timers.reset();
  }
});

test('an open sound check repaints at the full rate only while there is something to follow', async (context) => {
  context.mock.timers.enable({ apis: ['setTimeout'] });
  const harness = await recorderHarness(context);
  const hear = async (level) => {
    applyEvent({ kind: 'sound_check_level', payload: { channel: 'me', level } });
    await harness.settle();
  };
  try {
    await harness.settle();
    // Silence: one calm paint, then the loop sleeps instead of asking for frames.
    await harness.advanceFrame(1000);
    assert.equal(harness.frames.size, 0, 'no frame is requested during the nap');
    context.mock.timers.tick(87);
    assert.equal(harness.frames.size, 0);
    context.mock.timers.tick(1);
    assert.equal(harness.frames.size, 1, 'the next calm paint is almost due');
    await harness.advanceFrame(1100);
    assert.equal(harness.frames.size, 0);

    // Sound ends the nap at once and keeps every frame coming.
    await hear(0.5);
    assert.equal(harness.frames.size, 1, 'sound does not wait for the nap');
    for (const now of [1120, 1155, 1190]) {
      await harness.advanceFrame(now);
      assert.equal(harness.frames.size, 1, 'the full rate while the contour moves');
    }

    // Behind another window the same sound is followed calmly.
    window.dispatchEvent(new Event('blur'));
    await harness.advanceFrame(1300);
    assert.equal(harness.frames.size, 0);
    await hear(0.9);
    assert.equal(harness.frames.size, 0, 'sound does not wake a window in the background');
    window.dispatchEvent(new Event('focus'));
    assert.equal(harness.frames.size, 1, 'coming back resumes at once');

    // A recording keeps its full rate wherever the window is.
    window.dispatchEvent(new Event('blur'));
    recState.set('recording');
    await harness.settle();
    for (const now of [1400, 1440, 1480]) {
      await harness.advanceFrame(now);
      assert.equal(harness.frames.size, 1, 'the capture trace is never slowed down');
    }
  } finally {
    await harness.close();
  }
});

test('a check the host refused retries a few times, then again once a local setup ends', async (context) => {
  context.mock.timers.enable({ apis: ['setTimeout'] });
  const harness = await recorderHarness(context, {}, { soundCheckOpens: false });
  try {
    await harness.settle();
    for (let i = 0; i < 4; i += 1) {
      context.mock.timers.tick(1500);
      await harness.settle();
    }
    assert.deepEqual(harness.calls, ['start', 'start', 'start', 'start'], 'three retries, then it waits');
    localSetup.update((state) => ({ ...state, job: { state: 'running', stage: 'model' } }));
    await harness.settle();
    localSetup.update((state) => ({ ...state, job: { state: 'complete', stage: 'complete' } }));
    await harness.settle();
    assert.equal(harness.calls.length, 5, 'the end of the setup is the next chance');
  } finally {
    localSetup.update((state) => ({ ...state, job: { state: 'idle' } }));
    await harness.close();
    context.mock.timers.reset();
  }
});

test('the disc parks its frame loop when idle under reduced motion and wakes for capture', async (context) => {
  // No microphone to listen to: nothing live, so nothing to repaint.
  const harness = await recorderHarness(context, { animations: false }, { soundCheckOpens: false });
  try {
    assert.equal(harness.frames.size, 1, 'one frame paints the resting disc');
    await harness.advanceFrame(16);
    assert.equal(harness.frames.size, 0, 'idle with animations off schedules nothing');
    recState.set('recording');
    await harness.tick();
    assert.equal(harness.frames.size, 1, 'capture wakes the loop');
    await harness.advanceFrame(32);
    assert.equal(harness.frames.size, 1, 'the trace keeps drawing while recording');

    // With animations on the idle disc keeps breathing.
    recState.set('idle');
    resetRecordingUi();
    settings.update((state) => ({ ...state, animations: true }));
    await harness.tick();
    await harness.advanceFrame(48);
    await harness.advanceFrame(64);
    assert.equal(harness.frames.size, 1);
  } finally {
    await harness.close();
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

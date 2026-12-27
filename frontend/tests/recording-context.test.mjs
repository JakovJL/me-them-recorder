import { test, beforeEach, before, afterEach } from 'node:test';
import assert from 'node:assert/strict';
import { get } from 'svelte/store';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { setupJsdom, loadComponents } from './svelte-components.mjs';
import { mount, unmount, tick } from './svelte-client.mjs';

const dom = setupJsdom();
globalThis.requestAnimationFrame = () => 0;
globalThis.cancelAnimationFrame = () => {};
const store = await import('../src/lib/store.js');
const context = await import('../src/lib/recording-context.js');
const { applyEvent } = await import('../src/lib/bridge.js');
const recorder = await import('../src/lib/recorder.js');
const { startMeetingContextSync } = await import('../src/lib/meeting-context.js');
const { applyLocale, tNow } = await import('../src/lib/i18n.svelte.js');

let serial = 0;
let server;
let calls;
let getOverride;
let writeOverride;
let startOverride;
let stopSync;
let components;
const mounted = [];
const pause = () => new Promise(resolve => setTimeout(resolve, 0));
function deferred() {
  let resolve;
  const promise = new Promise(done => { resolve = done; });
  return { promise, resolve };
}
function accept(request) {
  if (request.owner !== server.owner || request.revision < server.revision) {
    return { ok: false, stale: true, recording_context: { ...server } };
  }
  server = { ...server, revision: request.revision,
    meeting_title: request.meeting_title.trim(), them_name: request.them_name.trim() };
  return { ok: true, recording_context: { ...server } };
}
function transition(phase, values = {}) {
  server = { owner: `owner-${++serial}`, generation: server.generation + 1,
    revision: 0, phase, meeting_title: '', them_name: '', ...values };
  applyEvent({ kind: 'recording_context', payload: { ...server } });
}
function typeForm(title, name = '') {
  store.recordingContext.update(s => ({ ...s, meeting_title: title, them_name: name }));
}

before(async () => {
  const paths = new Set();
  function collect(rel) {
    if (paths.has(rel)) return;
    paths.add(rel);
    const text = readFileSync(path.resolve('frontend/src', rel), 'utf8');
    for (const match of text.matchAll(/from\s*['"]([^'"]+\.svelte)['"]/g)) {
      if (match[1].startsWith('.')) collect(path.posix.normalize(path.posix.join(path.posix.dirname(rel), match[1])));
    }
  }
  for (const rel of ['components/Recorder.svelte', 'components/Sidebar.svelte', 'components/MeetingHeader.svelte', 'components/SharePanel.svelte']) collect(rel);
  components = await loadComponents([...paths]);
});

beforeEach(t => {
  serial += 10;
  server = { owner: `owner-${serial}`, generation: serial * 10,
    revision: 0, phase: 'draft', meeting_title: '', them_name: '' };
  calls = [];
  getOverride = writeOverride = startOverride = null;
  window.pywebview = { api: {
    get_recording_context: async () => getOverride ? getOverride() : { ...server },
    set_recording_context: async request => {
      calls.push(['write', { ...request }]);
      return writeOverride ? writeOverride(request) : accept(request);
    },
    start_recording: async () => {
      calls.push(['start', { ...server }]);
      if (startOverride) return startOverride();
      transition('recording', { meeting_title: server.meeting_title, them_name: server.them_name });
      applyEvent({ kind: 'state', payload: 'recording' });
      return { ok: true };
    },
    stop_recording_with_context: async request => {
      calls.push(['stop-context', { ...request }]);
      const reply = accept(request);
      if (!reply.ok) return reply;
      transition('draft');
      applyEvent({ kind: 'state', payload: 'idle' });
      return { ok: true };
    },
    stop_recording: async () => { calls.push(['stop-legacy']); return { ok: true }; },
    set_workspace_context: async (stem, field, value) => {
      calls.push(['workspace', stem, field, value]);
      return { ok: true, [field]: value };
    },
    set_mode: async mode => ({ ok: true, mode }),
  } };
  store.recState.set('idle');
  store.transcriptionState.set('idle');
  store.analysisState.set('idle');
  store.questionState.set('idle');
  store.modelDownload.set(null);
  store.batch.set({ state: 'idle', current: null, jobs: [] });
  store.recordingContextBusy.set(false);
  store.settings.update(s => ({ ...s, mode: 'call', mode_values: ['call', 'room', 'online', 'interview'],
    engine: 'groq', live_transcription: false, animations: false,
    global_hotkey_start: '', global_hotkey_stop: '' }));
  store.currentMeeting.set(null);
  store.meetingMetaLoaded.set(false);
  store.meetingTitlePushed.set('');
  store.themNamePushed.set('');
  store.meetingTitle.set('');
  store.themName.set('');
  applyLocale('en');
  if (!t.name.startsWith('a late initialization')) context.applyRecordingContext({ ...server });
});

afterEach(async () => {
  stopSync?.();
  stopSync = null;
  for (const instance of mounted.splice(0)) await unmount(instance);
  document.body.replaceChildren();
});

test('a late initialization response cannot replace a newer recording owner', async () => {
  const waiting = deferred();
  const entered = deferred();
  const initial = { ...server };
  getOverride = () => { entered.resolve(); return waiting.promise; };
  stopSync = context.startRecordingContextSync();
  await entered.promise;
  transition('recording', { meeting_title: 'Current call', them_name: 'Current person' });
  waiting.resolve(initial);
  await pause();
  assert.equal(get(store.recordingContext).meeting_title, 'Current call');
  assert.equal(get(store.recordingContext).owner, server.owner);
});

test('an acknowledgement keeps raw spaces needed to type the next word', async () => {
  stopSync = context.startRecordingContextSync();
  typeForm('Hello ', 'First ');
  assert.equal(await context.flushRecordingContext(), true);
  assert.equal(get(store.recordingContext).meeting_title, 'Hello ');
  assert.equal(get(store.recordingContext).them_name, 'First ');
  typeForm('Hello world', 'First Last');
  assert.equal(await context.flushRecordingContext(), true);
  assert.equal(server.meeting_title, 'Hello world');
  assert.equal(server.them_name, 'First Last');
});

test('an old acknowledgement cannot roll back an authoritative newer revision', async () => {
  const entered = deferred();
  const waiting = deferred();
  writeOverride = async request => {
    const response = accept(request);
    entered.resolve();
    await waiting.promise;
    return response;
  };
  stopSync = context.startRecordingContextSync();
  typeForm('Local input');
  await entered.promise;
  server = { ...server, revision: 20, meeting_title: 'Server revision' };
  context.applyRecordingContext({ ...server });
  waiting.resolve();
  await pause();
  assert.equal(get(store.recordingContext).revision, 20);
  assert.equal(get(store.recordingContext).meeting_title, 'Local input');
});

test('an immediate hotkey Start waits for the final typed character', async () => {
  const entered = deferred();
  const waiting = deferred();
  let first = true;
  writeOverride = async request => {
    if (first) {
      first = false;
      entered.resolve();
      await waiting.promise;
    }
    return accept(request);
  };
  stopSync = context.startRecordingContextSync();
  typeForm('N', 'A');
  await entered.promise;
  typeForm('Next call', 'Alice');
  const starting = recorder.start('hotkey');
  await pause();
  assert.equal(calls.filter(([kind]) => kind === 'start').length, 0);
  waiting.resolve();
  await starting;
  const adopted = calls.find(([kind]) => kind === 'start')[1];
  assert.equal(adopted.meeting_title, 'Next call');
  assert.equal(adopted.them_name, 'Alice');
  assert.equal(get(store.recordingContextBusy), false);
});

test('a rejected flush prevents Start and preserves the entered draft', async () => {
  writeOverride = async () => ({ ok: false, error: { key: 'error.noDataToSave' } });
  stopSync = context.startRecordingContextSync();
  typeForm('Keep this', 'Keep person');
  await recorder.start('hotkey');
  assert.equal(calls.some(([kind]) => kind === 'start'), false);
  assert.equal(get(store.recordingContext).meeting_title, 'Keep this');
  assert.equal(get(store.recordingContextBusy), false);
});

test('a failed Start preserves both next draft and previous workspace', async () => {
  startOverride = () => ({ ok: false, error: { key: 'error.selectMic' } });
  store.currentMeeting.set({ stem: 'old' });
  applyEvent({ kind: 'meeting_context', payload: { loaded: true, mode: 'call',
    meeting_title: 'Previous', them_name: 'Previous person' } });
  stopSync = context.startRecordingContextSync();
  typeForm('Next', 'Next person');
  await recorder.start('mouse');
  assert.equal(get(store.recordingContext).meeting_title, 'Next');
  assert.equal(get(store.meetingTitle), 'Previous');
  assert.equal(get(store.themName), 'Previous person');
  assert.equal(get(store.meetingMetaLoaded), true);
});

test('Start flushes an explicit edit of the previous workspace before replacing it', async () => {
  store.currentMeeting.set({ stem: 'old' });
  applyEvent({ kind: 'meeting_context', payload: { loaded: true, mode: 'call',
    meeting_title: 'Previous', them_name: 'Previous person' } });
  const stopWorkspaceSync = startMeetingContextSync();
  stopSync = context.startRecordingContextSync();
  try {
    store.meetingTitle.set('Renamed previous');
    typeForm('Next call', 'Next person');
    await recorder.start('hotkey');
    const workspaceIndex = calls.findIndex(([kind]) => kind === 'workspace');
    const startIndex = calls.findIndex(([kind]) => kind === 'start');
    assert.ok(workspaceIndex >= 0 && workspaceIndex < startIndex);
    assert.deepEqual(calls[workspaceIndex], ['workspace', 'old', 'meeting_title', 'Renamed previous']);
    assert.equal(calls[startIndex][1].meeting_title, 'Next call');
  } finally {
    stopWorkspaceSync();
  }
});

test('a late previous-workspace response cannot revert the newly opened meeting', async () => {
  const entered = deferred();
  const waiting = deferred();
  window.pywebview.api.set_workspace_context = async () => {
    entered.resolve();
    return waiting.promise;
  };
  store.currentMeeting.set({ stem: 'old' });
  applyEvent({ kind: 'meeting_context', payload: { loaded: true, mode: 'call', meeting_title: 'Old' } });
  const stopWorkspaceSync = startMeetingContextSync();
  try {
    store.meetingTitle.set('Edit old');
    await entered.promise;
    store.currentMeeting.set({ stem: 'other' });
    applyEvent({ kind: 'meeting_context', payload: { loaded: true, mode: 'call', meeting_title: 'Other' } });
    waiting.resolve({ ok: false, meeting_title: 'Old', error: { key: 'error.noDataToSave' } });
    await pause();
    assert.equal(get(store.meetingTitle), 'Other');
    assert.equal(get(store.meetingTitlePushed), 'Other');
  } finally {
    stopWorkspaceSync();
  }
});

test('live labels freeze the adopted interlocutor rather than the previous workspace', () => {
  store.themName.set('Previous person');
  transition('recording', { them_name: 'Current person' });
  applyEvent({ kind: 'state', payload: 'recording' });
  assert.equal(get(store.liveThemName), 'Current person');
});

test('Stop submits the last edit in its own call before a delayed older write', async () => {
  transition('recording', { meeting_title: 'Active', them_name: 'Person' });
  store.recState.set('recording');
  const entered = deferred();
  const waiting = deferred();
  writeOverride = async request => { entered.resolve(); await waiting.promise; return accept(request); };
  stopSync = context.startRecordingContextSync();
  typeForm('Last title', 'Last name');
  await entered.promise;
  await recorder.stop('hotkey');
  const stopped = calls.find(([kind]) => kind === 'stop-context')[1];
  assert.equal(stopped.meeting_title, 'Last title');
  assert.equal(stopped.them_name, 'Last name');
  assert.equal(calls.some(([kind]) => kind === 'stop-legacy'), false);
  waiting.resolve();
  await pause();
  assert.equal(get(store.recordingContext).phase, 'draft');
  assert.equal(get(store.recordingContext).meeting_title, '');
});

test('Retry saving uses the existing frozen-recording retry path', async () => {
  transition('recording', { meeting_title: 'Frozen title' });
  store.recState.set('save_error');
  await recorder.retrySave();
  assert.deepEqual(calls, [['stop-legacy']]);
  assert.equal(get(store.recordingContext).meeting_title, 'Frozen title');
});

test('loaded history keeps two separate Recorder inputs through navigation and mode changes', async () => {
  stopSync = context.startRecordingContextSync();
  store.currentMeeting.set({ stem: 'old' });
  store.meetings.set([{ stem: 'old', title: 'Previous meeting' }]);
  store.hasTranscript.set(true);
  applyEvent({ kind: 'meeting_context', payload: { loaded: true, mode: 'call',
    meeting_title: 'Previous meeting', them_name: 'Previous person' } });
  const recTarget = document.createElement('section');
  const sideTarget = document.createElement('aside');
  const headTarget = document.createElement('header');
  document.body.append(recTarget, sideTarget, headTarget);
  mounted.push(mount(components.Recorder, { target: recTarget }),
    mount(components.Sidebar, { target: sideTarget }), mount(components.MeetingHeader, { target: headTarget }));
  await tick();
  let inputs = recTarget.querySelectorAll('.meeting-fields input');
  assert.equal(inputs.length, 2);
  assert.equal(inputs[0].value, '');
  assert.equal(inputs[1].value, '');
  inputs[0].value = 'Next meeting';
  inputs[0].dispatchEvent(new Event('input', { bubbles: true }));
  inputs[1].value = 'Next person';
  inputs[1].dispatchEvent(new Event('input', { bubbles: true }));
  await tick();
  await context.flushRecordingContext();
  assert.equal(server.meeting_title, 'Next meeting');
  assert.equal(server.them_name, 'Next person');
  assert.equal(headTarget.querySelector('.head-text').textContent, 'Previous meeting');
  assert.match(headTarget.querySelector('.them-chip').textContent, /Previous person/);
  const nav = name => [...sideTarget.querySelectorAll('nav button')].find(b => b.title === tNow(name));
  nav('sidebar.history').click();
  await tick();
  nav('sidebar.recording').click();
  await tick();
  sideTarget.querySelector('[data-mode="room"]').click();
  await pause();
  await tick();
  sideTarget.querySelector('[data-mode="call"]').click();
  await pause();
  await tick();
  inputs = recTarget.querySelectorAll('.meeting-fields input');
  assert.equal(inputs.length, 2);
  assert.equal(inputs[0].value, 'Next meeting');
  assert.equal(inputs[1].value, 'Next person');
  applyEvent({ kind: 'meeting_context', payload: { loaded: true, mode: 'call',
    meeting_title: 'Late previous title', them_name: 'Late previous person' } });
  await tick();
  assert.equal(inputs[0].value, 'Next meeting');
  assert.equal(inputs[1].value, 'Next person');
});

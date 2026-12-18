import { before, beforeEach, afterEach, test } from 'node:test';
import assert from 'node:assert/strict';
import { get } from 'svelte/store';
import { mount, unmount, tick } from './svelte-client.mjs';
import { setupJsdom, loadComponents } from './svelte-components.mjs';

setupJsdom();
const stores = await import('../src/lib/store.js');
const { applyLocale } = await import('../src/lib/i18n.svelte.js');
const { applyEvent } = await import('../src/lib/bridge.js');
const { tapeDeck } = await import('../src/lib/tape-deck.js');
const { transcriptionSession, batchTranscriptionSession, transcriptionSceneOwnsProgress } =
    await import('../src/lib/transcription-presentation.js');
let components, mounted, action, svg, session, media, observer, dimensions, frames, sequence;
let originals;
before(async () => {
    components = await loadComponents([
        'components/ConversationDisc.svelte', 'components/TranscriptionProgress.svelte', 'components/ProgressBar.svelte',
        'components/Recorder.svelte', 'components/MeetAutoCard.svelte',
        'components/RecordReadiness.svelte',
        'components/KnownNameInput.svelte', 'components/LivePanel.svelte', 'components/Dropdown.svelte',
        'components/InterviewSetup.svelte', 'components/InterviewProfileSwitcher.svelte', 'components/InterviewCheck.svelte', 'components/InterviewPrompts.svelte', 'components/InterviewPanel.svelte', 'components/AnswerText.svelte',
        'components/InterviewKnowledge.svelte',
        'components/GhostSettings.svelte', 'components/HotkeyInput.svelte',
        'components/Expandable.svelte', 'components/GlossaryCounter.svelte', 'components/GlossaryHubDialog.svelte',
    'components/GlossaryBudget.svelte',
        'components/GlossaryEditor.svelte', 'components/GlossaryExternalDraftDialog.svelte',
        'components/TemplatePickerDialog.svelte', 'components/Dialog.svelte',
        'components/TranscriptView.svelte', 'components/ImproveTranscriptDialog.svelte',
    ]);
});
beforeEach(() => {
    originals = { raf: globalThis.requestAnimationFrame, cancel: globalThis.cancelAnimationFrame,
        resize: globalThis.ResizeObserver, media: globalThis.matchMedia,
        bounds: SVGElement.prototype.getBoundingClientRect,
        canvas: HTMLCanvasElement.prototype.getContext };
    frames = new Map(); sequence = 0; dimensions = 660;
    globalThis.requestAnimationFrame = callback => { const id = ++sequence; frames.set(id, callback); return id; };
    globalThis.cancelAnimationFrame = id => frames.delete(id);
    media = { matches: false, listeners: new Set(),
        addEventListener: (_event, callback) => media.listeners.add(callback),
        removeEventListener: (_event, callback) => media.listeners.delete(callback) };
    globalThis.matchMedia = () => media;
    globalThis.ResizeObserver = class {
        constructor(callback) { this.callback = callback; this.disconnected = false; observer = this; }
        observe() {}
        // Svelte's bind:clientWidth (TranscriptView) shares one observer and
        // unobserves its element on unmount.
        unobserve() {}
        disconnect() { this.disconnected = true; }
    };
    SVGElement.prototype.getBoundingClientRect = () => ({ width: dimensions, height: 264 });
    // Renderer behavior is tested with a real mock context in diarization-wave.test.mjs.
    HTMLCanvasElement.prototype.getContext = () => null;
    Object.defineProperty(document, 'hidden', { value: false, configurable: true });
    applyLocale('en');
    stores.settings.update(s => ({ ...s, animations: true, engine: 'groq', live_transcription: false }));
    stores.recState.set('idle'); stores.transcriptionState.set('idle');
    stores.transcriptDraft.set(false); stores.transcriptQuality.set(''); stores.transcriptionStage.set('transcribing');
    stores.transcriptionProgress.set([0, 0]); stores.modelDownload.set(null);
    stores.batch.set({ state: 'idle', current: null, jobs: [] });
    session = { seed: 2022494267, seconds: 0, startedAt: Date.now() - 8000 };
});
afterEach(async () => {
    if (mounted) await unmount(mounted);
    action?.destroy(); action = null; mounted = null;
    document.body.replaceChildren(); delete document.hidden;
    globalThis.requestAnimationFrame = originals.raf; globalThis.cancelAnimationFrame = originals.cancel;
    globalThis.ResizeObserver = originals.resize; globalThis.matchMedia = originals.media;
    SVGElement.prototype.getBoundingClientRect = originals.bounds;
    HTMLCanvasElement.prototype.getContext = originals.canvas;
    stores.transcriptionState.set('idle');
});
function options(overrides = {}) {
    return { session, active: true, moving: true, animations: true,
        cassetteLabel: number => `Cassette ${number}`, ...overrides };
}
function attach(overrides) {
    svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    document.body.appendChild(svg); action = tapeDeck(svg, options(overrides));
}
function step(now) {
    const pending = [...frames.values()]; frames.clear();
    for (const callback of pending) callback(now);
}
function hidden(value) {
    Object.defineProperty(document, 'hidden', { value, configurable: true });
    document.dispatchEvent(new Event('visibilitychange'));
}

test('clock parks for stage/visibility/tab/motion changes and never catches up after a long pause', () => {
    attach(); step(0); step(50);
    const position = session.seconds;
    assert.ok(position > 0);
    hidden(true); assert.equal(frames.size, 0); assert.equal(svg.dataset.transport, 'parked');
    hidden(false); step(100000); assert.equal(session.seconds, position);
    for (const off of [{ moving: false }, { active: false }, { animations: false }]) {
        action.update(options(off)); assert.equal(frames.size, 0);
        assert.equal(svg.querySelector('[data-cassette]').getAttribute('transform'), 'translate(0 0.0)');
        action.update(options()); step(200000); assert.equal(session.seconds, position);
    }
    media.matches = true; for (const callback of media.listeners) callback();
    assert.equal(frames.size, 0);
    media.matches = false; for (const callback of media.listeners) callback();
    step(300000); assert.equal(session.seconds, position);
    step(300050); assert.ok(session.seconds > position);
});

test('a reduced-motion preference readable before its event parks a cassette mid-exchange', () => {
    session.seconds = 5.45; attach(); step(0);
    const position = session.seconds;
    media.matches = true; step(50);
    assert.equal(frames.size, 0);
    assert.equal(session.seconds, position);
    assert.equal(svg.dataset.transport, 'parked');
    assert.equal(svg.querySelector('[data-cassette]').getAttribute('transform'), 'translate(0 0.0)');
    const film = svg.querySelector('[data-continuous-film]').getAttribute('d');
    step(50000);
    assert.equal(svg.querySelector('[data-continuous-film]').getAttribute('d'), film);
});

test('an intact cassette carries every film layer, guide and pad during ejection', () => {
    session.seconds = 5.45; attach();
    const cassette = svg.querySelector('[data-cassette="1"]');
    assert.match(cassette.getAttribute('transform'), /translate\(0 -/);
    const film = cassette.querySelector('[data-continuous-film]');
    assert.equal(film.parentElement, cassette);
    assert.equal(cassette.querySelectorAll('[data-guide]').length, 4);
    assert.ok(cassette.querySelector('[data-pressure-pad]'));
    assert.equal(film.getAttribute('d').match(/M/g).length, 1);
    assert.equal(film.style.strokeWidth, '1.8');
    assert.equal(film.hasAttribute('mask'), false);
    const inserted = svg.querySelector('[data-cassette="2"]');
    session.seconds = 6.85 + .01; action.update(options());
    assert.equal(svg.querySelector('[data-cassette="2"]'), inserted);
    assert.equal(cassette.isConnected, false);
    assert.equal(svg.querySelectorAll('[data-cassette]').length, 2);
});

test('aliasing reel and drive details blur out while winding and sharpen at rest', () => {
    session.seconds = 4.1; attach(); step(0);
    const spoke = svg.querySelector('[data-cassette="1"] [data-spoke]');
    assert.equal(Number(spoke.style.opacity), 0.85);
    step(34);
    assert.ok(Number(spoke.style.opacity) < 0.8, 'supply spokes must blur at winding speed');
    const capstanMark = svg.querySelector('[data-capstan] line');
    const pinchMark = svg.querySelector('[data-pinch-roller] line');
    const rollerMark = svg.querySelector('[data-guide="roller"] line');
    assert.ok(Number(capstanMark.style.opacity) < 0.3);
    assert.ok(Number(pinchMark.style.opacity) < 0.3);
    assert.ok(Number(rollerMark.style.opacity) < 0.3);
    action.update(options({ moving: false }));
    assert.equal(Number(spoke.style.opacity), 0.85);
    assert.equal(Number(capstanMark.style.opacity), 1);
    assert.equal(Number(rollerMark.style.opacity), 1);
});

test('the capstan and pinch carry their rotation across an exchange without teleporting', () => {
    attach();
    const rotation = (selector) => () =>
        Number(svg.querySelector(selector).getAttribute('transform').match(/rotate\((-?[\d.]+)\)/)[1]);
    const capstan = rotation('[data-capstan]');
    const pinch = rotation('[data-pinch-roller]');
    session.seconds = 5.5; action.update(options());
    const midEject = capstan(), midEjectPinch = pinch();
    session.seconds = 6.1; action.update(options());
    assert.equal(capstan(), midEject, 'rotation must hold through the open clutch');
    assert.equal(pinch(), midEjectPinch);
    session.seconds = 6.83; action.update(options());
    assert.equal(capstan(), midEject);
    session.seconds = 6.87; action.update(options());
    assert.ok(Math.abs(capstan() - midEject) < 2, 'the wrap continues the same turning basis');
});

test('skin identity and mechanical clock survive resize, remount and engraving locale changes', () => {
    session.seconds = 9; attach();
    const skin = svg.querySelector('[data-cassette="2"]').dataset.skin;
    const ribbon = svg.querySelector('[data-continuous-film]').getAttribute('d');
    dimensions = 1800; observer.callback();
    assert.equal(svg.querySelector('[data-continuous-film]').getAttribute('d'), ribbon,
        'enlarging the presentation preserves the complete mechanism instead of stretching it');
    dimensions = 272; observer.callback();
    action.update(options({ cassetteLabel: number => `Кассета ${number}` }));
    assert.equal(svg.dataset.cassette, '2');
    assert.equal(svg.querySelector('[data-cassette="2"]').dataset.skin, skin);
    assert.match(svg.querySelector('[data-engraving="2"]').textContent, /Кассета/);
    assert.equal(session.seconds, 9);
    action.destroy(); action = null; svg.remove(); attach();
    assert.equal(svg.dataset.cassette, '2');
    assert.equal(svg.querySelector('[data-cassette="2"]').dataset.skin, skin);
});

test('zero-width mounting schedules no animation; appearing wakes it and destroy cleans resources', () => {
    dimensions = 0; attach(); assert.equal(frames.size, 0);
    dimensions = 320; observer.callback(); assert.equal(frames.size, 1);
    const resize = observer; action.destroy(); action = null;
    assert.equal(frames.size, 0); assert.ok(resize.disconnected); assert.equal(media.listeners.size, 0);
    assert.equal(svg.children.length, 0);
    hidden(true); hidden(false); assert.equal(frames.size, 0);
});

test('two scenes have unique gradient IDs and only the active scene advances', () => {
    attach();
    const second = document.createElementNS('http://www.w3.org/2000/svg', 'svg'); document.body.appendChild(second);
    const other = tapeDeck(second, options({ active: false }));
    try {
        const ids = [...document.querySelectorAll('[id]')].map(node => node.id);
        assert.equal(new Set(ids).size, ids.length);
        assert.equal(frames.size, 1);
        const reference = svg.querySelector('[data-continuous-film]').style.stroke.match(/#([^"')]+)/)[1];
        assert.ok(svg.querySelector(`[id="${reference}"]`));
    } finally { other.destroy(); }
});

test('real progress has one accessible owner; cassette count does not change the percentage', async () => {
    session.seconds = 70;
    mounted = mount(components.TranscriptionProgress, { target: document.body,
        props: { session, progress: [500, 2000] } }); await tick();
    const bar = document.querySelector('[role="progressbar"]');
    assert.equal(bar.getAttribute('aria-valuenow'), '25');
    assert.equal(bar.getAttribute('aria-label'), 'Recognizing your voice…');
    assert.equal(document.querySelector('.tape-deck').getAttribute('aria-hidden'), 'true');
    assert.equal(document.querySelectorAll('[aria-live], [role="status"]').length, 0);
    assert.equal(document.querySelector('.tape-deck').dataset.cassette, '11');
    assert.match(document.querySelector('.elapsed').textContent, /0:08/);
    applyLocale('ja'); await tick();
    assert.match(document.querySelector('[data-engraving="11"]').textContent, /カセット/);
    assert.equal(document.querySelector('[role="progressbar"]').getAttribute('aria-valuenow'), '25');
});

test('loading the model keeps a complete parked cassette and honest indeterminate progress', async () => {
    mounted = mount(components.TranscriptionProgress, { target: document.body,
        props: { session, stage: 'loading_model', progress: [750, 1000] } }); await tick();
    assert.equal(document.querySelector('[role="progressbar"]').hasAttribute('aria-valuenow'), false);
    assert.equal(document.querySelector('.tape-deck').dataset.transport, 'parked');
    assert.equal(frames.size, 0);
    assert.equal(document.querySelector('h3').textContent, 'Loading the model…');
});

test('Cancel blocks repeats while awaiting cooperative completion and recovers from rejection', async () => {
    let calls = 0, finish;
    mounted = mount(components.TranscriptionProgress, { target: document.body,
        props: { session, onCancel: () => { calls++; return new Promise(resolve => { finish = resolve; }); } } });
    await tick(); const button = document.querySelector('button');
    button.click(); button.click(); await tick();
    assert.equal(calls, 1); assert.ok(button.disabled); assert.equal(button.getAttribute('aria-busy'), 'true');
    finish({ ok: false, error: { key: 'error.transcriptionStartFailed' } }); await tick(); await tick();
    assert.equal(button.disabled, false);
    button.click(); await tick(); finish({ ok: true }); await tick(); await tick();
    assert.ok(button.disabled, 'accepted Cancel stays disabled until the worker finishes');
});

test('optimistic admission preserves the session on bridge running; rollback/error/new jobs replace it', () => {
    stores.transcriptionState.set('running');
    const first = get(transcriptionSession); first.seconds = 8;
    applyEvent({ kind: 'transcription_state', payload: 'running' });
    assert.equal(get(transcriptionSession), first);
    stores.transcriptionState.set('idle'); assert.equal(get(transcriptionSession), null);
    stores.transcriptionState.set('running'); assert.notEqual(get(transcriptionSession), first);
    applyEvent({ kind: 'transcription_state', payload: 'error' }); assert.equal(get(transcriptionSession), null);
    stores.recState.set('recording'); stores.transcriptionState.set('running');
    assert.equal(get(transcriptionSession), null, 'live capture does not start the final-pass clock');
    stores.recState.set('saving'); assert.equal(get(transcriptionSession), null);
    stores.recState.set('idle'); assert.equal(get(transcriptionSession).seconds, 0);
});

test('batch has a separate stable session per current file and only the queue owns cancellation', async () => {
    const jobs = [{ name: 'one.wav', progress: [5, 10] }, { name: 'two.wav', progress: [0, 0] }];
    stores.batch.set({ state: 'running', current: 0, jobs });
    const first = get(batchTranscriptionSession);
    stores.batch.update(queue => ({ ...queue, done: 0 })); assert.equal(get(batchTranscriptionSession), first);
    stores.batch.update(queue => ({ ...queue, current: 1 })); assert.notEqual(get(batchTranscriptionSession), first);
    assert.equal(get(transcriptionSession), null);
    mounted = mount(components.TranscriptionProgress, { target: document.body,
        props: { session: first, cancellable: false, title: jobs[0].name } }); await tick();
    assert.equal(document.querySelectorAll('button').length, 0);
    stores.batch.update(queue => ({ ...queue, state: 'done', current: null }));
    assert.equal(get(batchTranscriptionSession), null);
});

test('the running batch keeps its queue cancellation reachable before and during the first file', async () => {
    const jobs = [{ name: 'one.wav', status: 'running', progress: [5, 10] }];
    stores.batch.set({ state: 'running', total: 1, done: 0, failed: 0, cancelled: 0,
        current: null, current_name: '', jobs });
    mounted = mount(components.Recorder, { target: document.body }); await tick();
    let cancel = document.querySelector('.batch-results')?.parentElement.querySelector('.import-cancel');
    assert.ok(cancel, 'queue cancellation must not depend on the idle-only import section');
    assert.equal(cancel.closest('[inert]'), null);
    stores.batch.update(queue => ({ ...queue, current: 0, current_name: 'one.wav' })); await tick();
    assert.ok(document.querySelector('.transcription-progress'));
    assert.equal(document.querySelector('.transcription-progress').querySelectorAll('button').length, 0);
    cancel = document.querySelector('.batch-results').parentElement.querySelector('.import-cancel');
    assert.equal(cancel.closest('[inert]'), null);
    const bridge = window.pywebview; let calls = 0;
    window.pywebview = { api: { cancel_batch: async () => { calls++; return { ok: true }; } } };
    try { cancel.click(); await tick(); assert.equal(calls, 1); }
    finally { window.pywebview = bridge; }
});

test('Stop/import events select cassette then waveform; real done immediately opens actual text', async () => {
    mounted = mount(components.Recorder, { target: document.body }); await tick();
    applyEvent({ kind: 'transcription_state', payload: 'running' });
    applyEvent({ kind: 'transcription_stage', payload: 'transcribing' });
    applyEvent({ kind: 'progress', payload: [400, 1000] }); await tick();
    assert.ok(document.querySelector('.transcription-progress'));
    assert.equal(document.querySelector('.disc-block'), null, 'no competing central transport');
    assert.equal(document.querySelector('[role="progressbar"]').getAttribute('aria-valuenow'), '40');
    const scene = document.querySelector('.transcription-progress');
    const cancel = scene.querySelector('button'); cancel.focus();
    applyEvent({ kind: 'transcription_stage', payload: 'diarizing' }); await tick();
    assert.equal(document.querySelector('.transcription-progress'), scene);
    assert.ok(scene.querySelector('canvas.diarization-wave'));
    assert.equal(scene.querySelector('.tape-deck'), null);
    assert.equal(scene.querySelector('[role="progressbar"]').hasAttribute('aria-valuenow'), false);
    assert.equal(scene.querySelector('button'), cancel);
    assert.equal(document.activeElement, cancel);
    const text = [{ start: 0, end: 2, speaker: 'me', text: 'A real finished transcript.' }];
    applyEvent({ kind: 'done', payload: ['call', text, '', { quality: 'improved' }] }); await tick();
    assert.equal(document.querySelector('.transcription-progress'), null);
    assert.equal(get(stores.view), 'transcript'); assert.deepEqual(get(stores.transcript), text);
    assert.equal(get(transcriptionSession), null);
});

test('improvement keeps the searchable existing text and pauses the hidden transcript scene', async () => {
    stores.transcript.set([{ start: 0, end: 3, speaker: 'me', text: 'The existing quick text.' }]);
    stores.transcriptQuality.set('quick'); stores.view.set('transcript'); stores.meetingTab.set('transcript');
    stores.transcriptionState.set('running');
    mounted = mount(components.TranscriptView, { target: document.body }); await tick();
    assert.ok(document.querySelector('.transcription-progress.compact'));
    assert.match(document.querySelector('.transcript-body').textContent, /existing quick text/);
    assert.equal(document.querySelectorAll('[role="progressbar"]').length, 1);
    const body = document.querySelector('.transcript-body');
    const search = document.querySelector('.search input');
    search.focus(); body.scrollTop = 80;
    const range = document.createRange();
    range.selectNodeContents(body.querySelector('.seg'));
    const selection = window.getSelection(); selection.removeAllRanges(); selection.addRange(range);
    stores.transcriptionProgress.set([45, 100]); await tick();
    assert.equal(document.activeElement, search);
    assert.equal(document.querySelector('.transcript-body'), body);
    assert.equal(body.scrollTop, 80);
    assert.equal(selection.toString(), 'The existing quick text.');
    stores.meetingTab.set('summary'); await tick(); assert.equal(frames.size, 0);
    stores.meetingTab.set('transcript'); await tick(); assert.equal(frames.size, 1);
    assert.ok(transcriptionSceneOwnsProgress('transcript', 'transcript', 'running', 'idle'));
    assert.equal(transcriptionSceneOwnsProgress('transcript', 'summary', 'running', 'idle'), false);
    assert.equal(transcriptionSceneOwnsProgress('history', 'transcript', 'running', 'idle'), false);
    assert.equal(transcriptionSceneOwnsProgress('recorder', 'transcript', 'running', 'saving'), false);
    stores.transcriptionStage.set('diarizing'); await tick();
    assert.ok(document.querySelector('.transcription-progress.compact canvas.diarization-wave'));
    assert.equal(document.querySelector('.transcript-body'), body);
    assert.equal(body.scrollTop, 80);
    assert.equal(document.activeElement, search);
    assert.equal(selection.toString(), 'The existing quick text.');
});

test('diarization ignores stale numeric progress and retains the real Cancel action', async () => {
    let calls = 0;
    const bridge = window.pywebview;
    window.pywebview = { api: { cancel_transcription: async () => { calls++; return { ok: true }; } } };
    try {
        mounted = mount(components.Recorder, { target: document.body }); await tick();
        applyEvent({ kind: 'transcription_state', payload: 'running' });
        applyEvent({ kind: 'transcription_stage', payload: 'diarizing' }); await tick();
        const canvas = document.querySelector('canvas.diarization-wave');
        assert.ok(canvas);
        assert.equal(canvas.getAttribute('aria-hidden'), 'true');
        applyEvent({ kind: 'progress', payload: [1000, 1000] }); await tick();
        assert.equal(document.querySelector('canvas.diarization-wave'), canvas);
        assert.equal(document.querySelector('[role="progressbar"]').hasAttribute('aria-valuenow'), false);
        assert.equal(document.querySelector('.transcription-progress .percent'), null);
        const button = document.querySelector('.transcription-progress button');
        button.click(); button.click(); await tick(); await tick();
        assert.equal(calls, 1); assert.ok(button.disabled);
        applyEvent({ kind: 'transcription_state', payload: 'idle' }); await tick();
        assert.equal(document.querySelector('canvas.diarization-wave'), null);
    } finally { window.pywebview = bridge; }
});

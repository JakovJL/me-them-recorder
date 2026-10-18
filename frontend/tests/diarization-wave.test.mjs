// Lifecycle and rendering regression tests for the decorative diarization
// waveform. The 2D context is mocked so every canvas call is observable; the
// action itself runs with the real ownerDocument/defaultView, the real
// ResizeObserver/IntersectionObserver/MutationObserver mocks and a manual
// requestAnimationFrame clock.
import { test, beforeEach, afterEach } from 'node:test';
import assert from 'node:assert/strict';
import { setupJsdom } from './svelte-components.mjs';

const dom = setupJsdom();
const { diarizationWave } = await import('../src/lib/diarization-wave.js');

const HEIGHT = 264;
const STEP_EPS = 1e-9;
const THEME = {
    '--diarization-wave-low': 'rgb(129, 79, 22)',
    '--diarization-wave-mid': 'rgb(156, 109, 45)',
    '--diarization-wave-high': 'rgb(178, 144, 85)',
};
const LIGHT_THEME = {
    '--diarization-wave-low': 'rgb(214, 170, 112)',
    '--diarization-wave-mid': 'rgb(196, 148, 84)',
    '--diarization-wave-high': 'rgb(176, 126, 62)',
};
const TEXT_COLOR = 'rgb(230, 225, 216)';

let theme, canvas, ctx, action, frames, sequence, media, resizeObserver, intersection, size;

function override(target, name, value) {
    Object.defineProperty(target, name, { value, configurable: true, writable: true });
}

function createContext() {
    const calls = { fill: [], line: [], clear: [], transforms: [] };
    const context = {
        fillStyle: '',
        globalAlpha: 1,
        globalCompositeOperation: 'source-over',
        setTransform(...args) {
            calls.transforms.push(args);
        },
        clearRect(...args) {
            calls.clear.push(args);
        },
        beginPath() {
            context._path = [];
        },
        closePath() {},
        lineTo(x, y) {
            calls.line.push([x, y]);
            context._path.push([x, y]);
        },
        fill() {
            calls.fill.push({
                style: context.fillStyle,
                alpha: context.globalAlpha,
                composite: context.globalCompositeOperation,
                path: context._path.slice(),
            });
        },
    };
    context.calls = calls;
    return context;
}

function attach(width = 540, height = HEIGHT, options = {}) {
    ctx = createContext();
    canvas = document.createElement('canvas');
    document.body.appendChild(canvas);
    size = { width, height };
    canvas.getBoundingClientRect = () => ({
        width: size.width,
        height: size.height,
        left: 0,
        top: 0,
        right: size.width,
        bottom: size.height,
        x: 0,
        y: 0,
    });
    canvas.getContext = () => ctx;
    action = diarizationWave(canvas, { active: true, animations: true, ...options });
    return canvas;
}

function resizeTo(width, height = HEIGHT) {
    size.width = width;
    size.height = height;
    resizeObserver.callback();
}

function step(now) {
    const pending = [...frames.values()];
    frames.clear();
    for (const callback of pending) callback(now);
}

function hidden(value) {
    Object.defineProperty(document, 'hidden', { value, configurable: true });
    document.dispatchEvent(new dom.window.Event('visibilitychange'));
}

function fire(listeners) {
    for (const listener of [...listeners]) listener();
}

function settle() {
    return new Promise((resolve) => setTimeout(resolve, 0));
}

function setPixelRatio(value) {
    try {
        Object.defineProperty(dom.window, 'devicePixelRatio', { value, configurable: true });
    } catch {
        // Not adjustable in this environment; the DPR test reports the mismatch.
    }
}

const fills = () => ctx.calls.fill;
const lastFills = () => fills().slice(-6);
const paints = () => ctx.calls.clear.length;
const ySpan = (path) => Math.max(...path.map((point) => point[1])) - Math.min(...path.map((point) => point[1]));

beforeEach(() => {
    theme = { ...THEME, color: TEXT_COLOR };
    frames = new Map();
    sequence = 0;
    override(dom.window, 'requestAnimationFrame', (callback) => {
        const id = ++sequence;
        frames.set(id, callback);
        return id;
    });
    override(dom.window, 'cancelAnimationFrame', (id) => frames.delete(id));
    override(dom.window, 'getComputedStyle', () => ({
        color: theme.color,
        getPropertyValue: (name) => theme[name] ?? '',
    }));
    media = {
        matches: false,
        listeners: new Set(),
        addEventListener: (_event, callback) => media.listeners.add(callback),
        removeEventListener: (_event, callback) => media.listeners.delete(callback),
    };
    override(dom.window, 'matchMedia', () => media);
    resizeObserver = null;
    override(dom.window, 'ResizeObserver', class {
        constructor(callback) {
            this.callback = callback;
            this.disconnected = false;
            resizeObserver = this;
        }
        observe() {}
        disconnect() {
            this.disconnected = true;
        }
    });
    intersection = null;
    override(dom.window, 'IntersectionObserver', class {
        constructor(callback) {
            this.callback = callback;
            this.disconnected = false;
            intersection = this;
        }
        observe() {}
        disconnect() {
            this.disconnected = true;
        }
    });
    setPixelRatio(1);
    Object.defineProperty(document, 'hidden', { value: false, configurable: true });
    document.documentElement.removeAttribute('data-theme');
});

afterEach(() => {
    if (action) action.destroy();
    action = null;
    canvas = null;
    ctx = null;
    document.body.replaceChildren();
    document.documentElement.removeAttribute('data-theme');
    delete document.hidden;
    frames.clear();
});

for (const width of [320, 360, 540, 900]) {
    test(`renders three bounded, smooth, varied contours at ${width}px`, () => {
        attach(width);
        assert.equal(canvas.dataset.waveState, 'running');
        assert.equal(frames.size, 1, 'exactly one pending frame while running');
        assert.equal(fills().length, 0, 'nothing is painted before the first frame');
        step(0);
        step(60);
        step(200);
        const painted = lastFills();
        assert.equal(painted.length, 6, 'three layers mirrored above and below the axis');
        for (const fill of painted) {
            assert.equal(fill.composite, 'screen');
            assert.ok(Math.abs(fill.alpha - 0.7) < 1e-9);
            assert.ok(fill.path.length >= 1000, 'dense contour sampling');
        }
        for (const [x, y] of ctx.calls.line) {
            assert.ok(Number.isFinite(x) && Number.isFinite(y), 'finite canvas coordinates');
            assert.ok(x >= 0 && x <= width + STEP_EPS, 'x stays inside the canvas');
            assert.ok(y >= 0 && y <= HEIGHT + STEP_EPS, 'y stays inside the canvas');
        }
        assert.deepEqual(
            painted.map((fill) => fill.style),
            [
                THEME['--diarization-wave-low'],
                THEME['--diarization-wave-low'],
                THEME['--diarization-wave-mid'],
                THEME['--diarization-wave-mid'],
                THEME['--diarization-wave-high'],
                THEME['--diarization-wave-high'],
            ],
        );
        assert.notDeepEqual(painted[0].path, painted[2].path, 'layers carry different contours');
        assert.notDeepEqual(painted[0].path, painted[1].path, 'upper and lower lobes are mirrored');
        assert.ok(ySpan(painted[0].path) > 8, 'visible lobes, not a flat line');
        let jump = 0;
        for (let index = 1; index < painted[0].path.length; index++)
            jump = Math.max(
                jump,
                Math.abs(painted[0].path[index][1] - painted[0].path[index - 1][1]),
            );
        assert.ok(jump < 12, `smooth contour, no fragmented segments (max step ${jump})`);
        const maxX = Math.max(...painted[0].path.map((point) => point[0]));
        assert.ok(maxX > width * 0.98, 'the contour spans the measured width');
    });
}

test('paints are capped near 30 per second', () => {
    attach(540);
    step(0);
    for (let now = 10; now <= 200; now += 10) step(now);
    assert.ok(paints() >= 5 && paints() <= 7, `paints over 200 ms: ${paints()}`);
    assert.equal(frames.size, 1, 'the loop stays scheduled');
});

test('phase and envelope evolve with the clock', () => {
    attach(540);
    step(0);
    step(60);
    const early = lastFills()[0].path;
    step(600);
    const later = lastFills()[0].path;
    assert.notDeepEqual(later, early, 'time advances phases and amplitudes');
});

test('layer envelopes rise, fade out and respawn over their lifetimes', () => {
    attach(540);
    const centerLine = HEIGHT / 2;
    const peaks = [];
    step(0);
    let now = 0;
    for (let index = 0; index < 250; index++) {
        now += 40;
        step(now);
        peaks.push(centerLine - Math.min(...lastFills()[0].path.map((point) => point[1])));
        ctx.calls.fill.length = 0;
        ctx.calls.line.length = 0;
    }
    const peak = Math.max(...peaks);
    assert.ok(peak > peaks[0] * 1.5, 'the first envelope grows from its spawn');
    const faded = peaks.findIndex((value, index) => index > 0 && value < peaks[index - 1] * 0.7);
    assert.ok(faded > 0, 'the envelope fades before it respawns');
    assert.ok(
        peaks.slice(faded).some((value) => value > peaks[faded] * 2),
        'a respawned layer rises again with a new lifetime',
    );
});

test('parks with a visible silhouette and honors live preference updates', () => {
    attach(540, HEIGHT, { animations: false });
    assert.equal(canvas.dataset.waveState, 'parked');
    assert.equal(frames.size, 0);
    assert.equal(paints(), 1, 'the parked silhouette is drawn immediately');
    const parked = lastFills();
    assert.equal(parked.length, 6);
    assert.ok(ySpan(parked[0].path) > 20, 'the parked frame is a real silhouette');
    assert.notDeepEqual(parked[0].path, parked[2].path);
    action.update({ active: true, animations: true });
    assert.equal(canvas.dataset.waveState, 'running');
    assert.equal(frames.size, 1);
    action.update({ active: true, animations: false });
    assert.equal(canvas.dataset.waveState, 'parked');
    assert.equal(frames.size, 0);
    assert.equal(paints(), 2, 're-parking repaints exactly once');
    step(1000);
    assert.equal(paints(), 2, 'no frame runs while parked');
});

test('hidden and offscreen views park; resuming never jumps the clock', () => {
    attach(540);
    step(0);
    step(100);
    const frozen = lastFills().map((fill) => fill.path);
    hidden(true);
    assert.equal(canvas.dataset.waveState, 'parked');
    assert.equal(frames.size, 0);
    hidden(false);
    assert.equal(canvas.dataset.waveState, 'running');
    assert.equal(frames.size, 1);
    step(1_000_000);
    assert.deepEqual(
        lastFills().map((fill) => fill.path),
        frozen,
        'the first resumed frame continues exactly where the wave was frozen',
    );
    step(1_000_040);
    assert.notDeepEqual(lastFills().map((fill) => fill.path), frozen);
    intersection.callback([{ isIntersecting: false }]);
    assert.equal(canvas.dataset.waveState, 'parked');
    assert.equal(frames.size, 0);
    intersection.callback([{ isIntersecting: true }]);
    assert.equal(canvas.dataset.waveState, 'running');
    assert.equal(frames.size, 1);
    const before = lastFills().map((fill) => fill.path);
    step(2_000_000);
    assert.deepEqual(lastFills().map((fill) => fill.path), before);
});

test('a long hidden pause preserves envelope lifetime as well as the first resumed pose', () => {
    attach(540);
    step(0); step(100);
    hidden(true); hidden(false);
    step(1_000_000); step(1_000_040);
    const resumed = lastFills().map(fill => fill.path);
    action.destroy(); action = null;
    attach(540);
    step(0); step(100); step(140);
    assert.deepEqual(lastFills().map(fill => fill.path), resumed,
        'time spent hidden must not expire the contour envelopes');
});

test('zero-sized canvases stay quiet and recover on resize', () => {
    attach(0);
    assert.equal(canvas.dataset.waveState, 'parked');
    assert.equal(frames.size, 0);
    assert.equal(paints(), 0);
    assert.equal(canvas.width, 0);
    resizeTo(320);
    assert.equal(canvas.dataset.waveState, 'running');
    assert.equal(frames.size, 1);
    step(0);
    step(60);
    step(200);
    const painted = lastFills();
    assert.equal(painted.length, 6);
    for (const [x, y] of ctx.calls.line) {
        assert.ok(x >= 0 && x <= 320 + STEP_EPS && y >= 0 && y <= HEIGHT + STEP_EPS);
    }
    assert.ok(Math.max(...painted[0].path.map((point) => point[0])) > 320 * 0.98);
    action.destroy();
    action = null;
    attach(0, HEIGHT, { animations: false });
    assert.equal(frames.size, 0);
    assert.equal(paints(), 0, 'nothing is drawn into a zero-sized canvas');
    resizeTo(320);
    assert.equal(frames.size, 0);
    assert.equal(canvas.dataset.waveState, 'parked');
    assert.equal(lastFills().length, 6, 'the parked silhouette appears once it has size');
});

test('bounds the device pixel ratio at 2 and re-seats with the real width', () => {
    setPixelRatio(3);
    attach(540);
    assert.equal(canvas.width, 1080);
    assert.equal(canvas.height, 528);
    assert.deepEqual(ctx.calls.transforms.at(-1), [2, 0, 0, 2, 0, 0]);
    setPixelRatio(1);
    resizeTo(900, HEIGHT);
    assert.equal(canvas.width, 900);
    assert.equal(canvas.height, HEIGHT);
    step(0);
    step(60);
    step(200);
    const maxX = Math.max(...lastFills()[0].path.map((point) => point[0]));
    assert.ok(maxX > 890, 'the wave follows the measured width, not a fixed design');
});

test('repaints a parked frame when root theme attributes change', async () => {
    attach(540, HEIGHT, { animations: false });
    const parked = lastFills();
    assert.equal(parked[0].style, THEME['--diarization-wave-low']);
    const paintsBefore = paints();
    for (const [name, value] of Object.entries(LIGHT_THEME)) theme[name] = value;
    document.documentElement.setAttribute('data-theme', 'light');
    await settle();
    assert.equal(canvas.dataset.waveState, 'parked', 'theme changes never start motion');
    assert.equal(frames.size, 0);
    assert.equal(paints(), paintsBefore + 1, 'exactly one repaint');
    const repainted = lastFills();
    assert.deepEqual(
        repainted.map((fill) => fill.style),
        [
            LIGHT_THEME['--diarization-wave-low'],
            LIGHT_THEME['--diarization-wave-low'],
            LIGHT_THEME['--diarization-wave-mid'],
            LIGHT_THEME['--diarization-wave-mid'],
            LIGHT_THEME['--diarization-wave-high'],
            LIGHT_THEME['--diarization-wave-high'],
        ],
    );
    assert.deepEqual(
        repainted.map((fill) => fill.path),
        parked.map((fill) => fill.path),
        'the silhouette survives the repaint unchanged',
    );
    document.documentElement.setAttribute('data-theme', 'dark');
    await settle();
    assert.equal(paints(), paintsBefore + 1, 'a mutation without color changes does not repaint');
    delete theme['--diarization-wave-mid'];
    theme.color = 'rgb(20, 18, 16)';
    document.documentElement.setAttribute('data-theme', 'dark-2');
    await settle();
    assert.equal(paints(), paintsBefore + 2);
    assert.equal(
        lastFills()[2].style,
        'rgb(20, 18, 16)',
        'a missing role falls back to the resolved computed text color',
    );
});

test('reduced motion parks at once and re-parks a running wave', () => {
    media.matches = true;
    attach(540);
    assert.equal(canvas.dataset.waveState, 'parked');
    assert.equal(frames.size, 0);
    assert.equal(paints(), 1);
    media.matches = false;
    fire(media.listeners);
    assert.equal(canvas.dataset.waveState, 'running');
    assert.equal(frames.size, 1);
    step(0);
    step(60);
    assert.equal(paints(), 3);
    media.matches = true;
    fire(media.listeners);
    assert.equal(canvas.dataset.waveState, 'parked');
    assert.equal(frames.size, 0);
});

test('missing or throwing 2D contexts degrade to unavailable without exceptions', () => {
    canvas = document.createElement('canvas');
    document.body.appendChild(canvas);
    canvas.getBoundingClientRect = () => ({
        width: 540,
        height: HEIGHT,
        left: 0,
        top: 0,
        right: 540,
        bottom: HEIGHT,
        x: 0,
        y: 0,
    });
    canvas.getContext = () => null;
    assert.doesNotThrow(() => {
        action = diarizationWave(canvas, { active: true, animations: true });
    });
    assert.equal(canvas.dataset.waveState, 'unavailable');
    assert.equal(frames.size, 0);
    action.update({ active: true, animations: true });
    hidden(true);
    hidden(false);
    assert.equal(frames.size, 0);
    assert.doesNotThrow(() => action.destroy());
    action = null;
    canvas.getContext = () => {
        throw new Error('no 2d context');
    };
    assert.doesNotThrow(() => {
        action = diarizationWave(canvas, { active: true });
    });
    assert.equal(canvas.dataset.waveState, 'unavailable');
    assert.equal(frames.size, 0);
    assert.doesNotThrow(() => action.destroy());
    action = null;
});

test('destroy releases frames, observers and listeners and never restarts', () => {
    delete dom.window.ResizeObserver;
    const tracked = new Map();
    const add = dom.window.addEventListener;
    const remove = dom.window.removeEventListener;
    override(dom.window, 'addEventListener', (type, callback, options) => {
        tracked.set(callback, (tracked.get(callback) || 0) + 1);
        return add.call(dom.window, type, callback, options);
    });
    override(dom.window, 'removeEventListener', (type, callback, options) => {
        tracked.set(callback, (tracked.get(callback) || 0) - 1);
        return remove.call(dom.window, type, callback, options);
    });
    try {
        attach(540);
        step(0);
        const painted = paints();
        assert.equal(frames.size, 1);
        assert.equal(media.listeners.size, 1);
        assert.equal(intersection.disconnected, false);
        action.destroy();
        const destroyedAction = action;
        action = null;
        assert.equal(frames.size, 0);
        assert.equal(paints(), painted + 1, 'destroy clears the canvas once');
        assert.equal(media.listeners.size, 0);
        assert.equal(intersection.disconnected, true);
        assert.equal(
            [...tracked.values()].reduce((sum, count) => sum + count, 0),
            0,
            'every window listener is removed',
        );
        destroyedAction.update({ active: true, animations: true });
        document.dispatchEvent(new dom.window.Event('visibilitychange'));
        dom.window.dispatchEvent(new dom.window.Event('resize'));
        step(0);
        assert.equal(frames.size, 0, 'no stale callback restarts the loop');
        assert.equal(paints(), painted + 1, 'nothing paints after destroy');
    } finally {
        override(dom.window, 'addEventListener', add);
        override(dom.window, 'removeEventListener', remove);
    }
});

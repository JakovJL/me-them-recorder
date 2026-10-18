// Decorative Canvas waveform for the speaker-separation scene (stage
// "diarizing"). Contour math adapted from kopiro/siriwave `src/ios9-curve.ts`
// as selected and initialized in the approved reference
// studio-phosphor-wave.html: three layers, curve ranges, speed 0.12,
// amplitude 2.45, pixelDepth 0.04, alpha 0.7, 'screen' blending, and a parked
// frame scaled to 0.76 of each final amplitude with phases 0.8 + index * 1.1.
//
// MIT License
//
// Copyright (c) 2020 Flavio Maria De Stefano
//
// Permission is hereby granted, free of charge, to any person obtaining a copy
// of this software and associated documentation files (the "Software"), to deal
// in the Software without restriction, including without limitation the rights
// to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
// copies of the Software, and to permit persons to whom the Software is
// furnished to do so, subject to the following conditions:
//
// The above copyright notice and this permission notice shall be included in
// all copies or substantial portions of the Software.
//
// THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
// IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
// FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
// AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
// LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING
// FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS
// IN THE SOFTWARE.
//
// The shapes are decorative indeterminate activity: they never report audio,
// inference progress, speakers or identities. The action paints a visible
// parked silhouette when motion is off, repaints it when the theme changes,
// degrades quietly without a 2D context or a size, and never restarts after
// destroy(). The component owns the canvas CSS box; this action sizes only
// the backing store (device pixel ratio bounded to 2).

import { motionReduced } from './motion.js';

const LAYER_COUNT = 3;
const COLOR_ROLES = ['low', 'mid', 'high'];
const COLOR_PREFIX = '--diarization-wave-';

// iOS9 contour constants and reference initialization values.
const GRAPH_X = 25;
const AMPLITUDE_FACTOR = 0.8;
const ATT_FACTOR = 4;
const SPEED_FACTOR = 1;
const DESPAWN_FACTOR = 0.02;
const DEAD_PX = 2;
const SPEED = 0.12;
const AMPLITUDE = 2.45;
const PIXEL_DEPTH = 0.04;
const TAU = Math.PI * 2;
const HEIGHT_MARGIN = 6;

// The reference advances amplitude and phase once per 60 Hz draw step. This
// port advances the same amount per elapsed second, so the motion is time
// based and the paint rate only decides how often a frame is produced.
const STEP_RATE = 60;

const RANGES = {
    noOfCurves: [2, 3],
    amplitude: [0.5, 1],
    offset: [-2.1, 2.1],
    width: [1.9, 3.4],
    speed: [0.35, 0.75],
    despawnTimeout: [1300, 3000],
    verses: [-1, 1],
};

const PAINT_INTERVAL = 1000 / 30;
const MAX_STEP_SECONDS = 0.1;
const MAX_DPR = 2;
const PAINT_ALPHA = 0.7;
const BLEND = 'screen';

const PARKED_AMPLITUDE = 0.76;
const PARKED_PHASE = 0.8;
const PARKED_PHASE_STEP = 1.1;
const PARKED_FLAT = 0.01;

const COLOR_SENTINEL = '#010203';

// Deterministic decorative sequence, like the cassette skin: every mount
// draws the same family of lobes, and each respawn advances the sequence.
const SEED = 0x9e3779b9;

function clamp(value, min, max) {
    return Math.min(Math.max(value, min), max);
}

function createLayer() {
    return {
        spawnAt: null,
        noOfCurves: 0,
        prevMaxY: 0,
        phases: [],
        offsets: [],
        speeds: [],
        finalAmplitudes: [],
        widths: [],
        amplitudes: [],
        despawnTimeouts: [],
        verses: [],
    };
}

/**
 * Svelte action drawing the decorative diarization waveform.
 *
 * active - animate while true. Defaults to false: a deterministic parked
 *   silhouette with no scheduling until the scene opts in.
 * animations - the app Animations preference (defaults to true);
 *   motionReduced() combines it with the OS prefers-reduced-motion setting.
 *
 * Colors are read from the resolved --diarization-wave-low/mid/high computed
 * custom properties, so both themes and theme switches stay CSS-owned. The
 * canvas reports its state through data-wave-state: "running", "parked"
 * (a visible static frame) or "unavailable" (missing/throwing 2D context).
 *
 * @param {HTMLCanvasElement} canvas
 * @param {{ active?: boolean, animations?: boolean }} [initialOptions]
 * @returns {{ update(options: { active?: boolean, animations?: boolean }): void, destroy(): void }}
 */
export function diarizationWave(canvas, initialOptions) {
    const ownerDocument = canvas.ownerDocument;
    const ownerWindow =
        ownerDocument && ownerDocument.defaultView ? ownerDocument.defaultView : globalThis;
    const requestFrame =
        typeof ownerWindow.requestAnimationFrame === 'function'
            ? ownerWindow.requestAnimationFrame.bind(ownerWindow)
            : null;
    const cancelFrame =
        typeof ownerWindow.cancelAnimationFrame === 'function'
            ? ownerWindow.cancelAnimationFrame.bind(ownerWindow)
            : null;

    const options = { active: false, animations: true };
    if (initialOptions && typeof initialOptions.active === 'boolean')
        options.active = initialOptions.active;
    if (initialOptions && typeof initialOptions.animations === 'boolean')
        options.animations = initialOptions.animations;

    const layers = [];
    for (let index = 0; index < LAYER_COUNT; index++) layers.push(createLayer());

    let colors = [null, null, null];
    let context = null;
    try {
        context = typeof canvas.getContext === 'function' ? canvas.getContext('2d') : null;
    } catch {
        context = null;
    }

    let destroyed = false;
    let frameId = 0;
    let frameToken = 0;
    let lastPaintAt = null;
    let activeTime = 0;
    let cssWidth = 0;
    let cssHeight = 0;
    let cssRatio = 1;
    let intersecting = true;
    let randomState = SEED;

    function random() {
        randomState = (randomState + 0x6d2b79f5) | 0;
        let value = randomState;
        value = Math.imul(value ^ (value >>> 15), value | 1);
        value ^= value + Math.imul(value ^ (value >>> 7), value | 61);
        return ((value ^ (value >>> 14)) >>> 0) / 4294967296;
    }

    function randomRange(range) {
        return range[0] + random() * (range[1] - range[0]);
    }

    function clock() {
        if (ownerWindow.performance && typeof ownerWindow.performance.now === 'function')
            return ownerWindow.performance.now();
        return Date.now();
    }

    function readSize() {
        const rect = canvas.getBoundingClientRect();
        return [
            Math.max(0, Math.round(rect.width || 0)),
            Math.max(0, Math.round(rect.height || 0)),
        ];
    }

    function setState(value) {
        if (canvas.dataset.waveState !== value) canvas.dataset.waveState = value;
    }

    function deviceRatio() {
        const value = Number(ownerWindow.devicePixelRatio);
        return Number.isFinite(value) && value > 0 ? Math.min(value, MAX_DPR) : 1;
    }

    function resize() {
        const [width, height] = readSize();
        // A canvas without a CSS box would follow its own backing store; keep
        // the ratio at 1 there instead of chasing the layout in a loop.
        const followsBacking =
            (width !== cssWidth || height !== cssHeight) &&
            width === canvas.width &&
            height === canvas.height;
        const ratio = followsBacking ? 1 : deviceRatio();
        if (width === cssWidth && height === cssHeight && ratio === cssRatio) return;
        cssWidth = width;
        cssHeight = height;
        cssRatio = ratio;
        canvas.width = Math.round(width * ratio);
        canvas.height = Math.round(height * ratio);
        if (context && typeof context.setTransform === 'function')
            context.setTransform(ratio, 0, 0, ratio, 0, 0);
    }

    function computedStyle() {
        try {
            return typeof ownerWindow.getComputedStyle === 'function'
                ? ownerWindow.getComputedStyle(canvas)
                : null;
        } catch {
            return null;
        }
    }

    // Validate through the real 2D context: whatever fillStyle accepts is what
    // the fill calls will use, even when the custom property holds a color the
    // canvas parser cannot resolve directly.
    function acceptColor(value) {
        if (!value || value === 'none') return null;
        const previous = context.fillStyle;
        context.fillStyle = COLOR_SENTINEL;
        context.fillStyle = value;
        const applied = context.fillStyle;
        context.fillStyle = previous;
        if (typeof applied !== 'string' || !applied) return null;
        if (applied === COLOR_SENTINEL && value.toLowerCase() !== COLOR_SENTINEL) return null;
        return applied;
    }

    function refreshColors() {
        if (!context) return;
        const style = computedStyle();
        const fallback = style && style.color ? acceptColor(String(style.color).trim()) : null;
        colors = COLOR_ROLES.map((role) => {
            const raw = style
                ? String(style.getPropertyValue(COLOR_PREFIX + role) || '').trim()
                : '';
            return acceptColor(raw) || fallback;
        });
    }

    function mediaReduced() {
        return motionReduced(options.animations, !!(media && media.matches === true));
    }

    function canRun() {
        return (
            !destroyed &&
            !!context &&
            !!requestFrame &&
            !!cancelFrame &&
            options.active === true &&
            !mediaReduced() &&
            !(ownerDocument && ownerDocument.hidden === true) &&
            intersecting &&
            cssWidth >= 1 &&
            cssHeight >= 1
        );
    }

    function spawnTerm(layer, index) {
        layer.phases[index] = 0;
        layer.amplitudes[index] = 0;
        layer.despawnTimeouts[index] = randomRange(RANGES.despawnTimeout);
        layer.offsets[index] = randomRange(RANGES.offset);
        layer.speeds[index] = randomRange(RANGES.speed);
        layer.finalAmplitudes[index] = randomRange(RANGES.amplitude);
        layer.widths[index] = randomRange(RANGES.width);
        layer.verses[index] = randomRange(RANGES.verses);
    }

    function spawnLayer(layer, now) {
        layer.spawnAt = now;
        // The reference range [2, 3) always floors to two internal terms.
        layer.noOfCurves = Math.floor(randomRange(RANGES.noOfCurves));
        layer.phases = new Array(layer.noOfCurves);
        layer.offsets = new Array(layer.noOfCurves);
        layer.speeds = new Array(layer.noOfCurves);
        layer.finalAmplitudes = new Array(layer.noOfCurves);
        layer.widths = new Array(layer.noOfCurves);
        layer.amplitudes = new Array(layer.noOfCurves);
        layer.despawnTimeouts = new Array(layer.noOfCurves);
        layer.verses = new Array(layer.noOfCurves);
        for (let index = 0; index < layer.noOfCurves; index++) spawnTerm(layer, index);
    }

    function attenuation(x) {
        return Math.pow(ATT_FACTOR / (ATT_FACTOR + x * x), ATT_FACTOR);
    }

    function relativeY(layer, sample) {
        let y = 0;
        for (let index = 0; index < layer.noOfCurves; index++) {
            const spread = 4 * (-1 + (index / Math.max(1, layer.noOfCurves - 1)) * 2);
            const centered = spread + layer.offsets[index];
            const x = sample / layer.widths[index] - centered;
            y += Math.abs(
                layer.amplitudes[index] *
                    Math.sin(layer.verses[index] * x - layer.phases[index]) *
                    attenuation(x),
            );
        }
        return y / Math.max(1, layer.noOfCurves);
    }

    function sampleY(layer, sample, heightMax) {
        return (
            AMPLITUDE_FACTOR *
            heightMax *
            AMPLITUDE *
            relativeY(layer, sample) *
            attenuation((sample / GRAPH_X) * 2)
        );
    }

    function drawLayer(layer, color, heightMax) {
        if (!color) return;
        let maxY = -Infinity;
        for (const sign of [1, -1]) {
            context.beginPath();
            for (let sample = -GRAPH_X; sample <= GRAPH_X; sample += PIXEL_DEPTH) {
                const y = sampleY(layer, sample, heightMax);
                if (sign === 1) maxY = Math.max(maxY, y);
                const x = clamp(cssWidth * ((sample + GRAPH_X) / (GRAPH_X * 2)), 0, cssWidth);
                context.lineTo(x, clamp(cssHeight / 2 - sign * y, 0, cssHeight));
            }
            context.closePath();
            context.fillStyle = color;
            context.fill();
        }
        // A layer that faded to a flat line respawns with new parameters.
        if (maxY < DEAD_PX && layer.prevMaxY > maxY) layer.spawnAt = null;
        layer.prevMaxY = maxY;
    }

    function evolveLayer(layer, now, seconds) {
        const steps = seconds * STEP_RATE;
        for (let index = 0; index < layer.noOfCurves; index++) {
            const despawning = layer.spawnAt + layer.despawnTimeouts[index] <= now;
            const delta = DESPAWN_FACTOR * steps;
            layer.amplitudes[index] = clamp(
                layer.amplitudes[index] + (despawning ? -delta : delta),
                0,
                layer.finalAmplitudes[index],
            );
            layer.phases[index] =
                (layer.phases[index] + SPEED * layer.speeds[index] * SPEED_FACTOR * steps) % TAU;
        }
    }

    function draw(seconds, now) {
        if (!context || cssWidth < 1 || cssHeight < 1) return;
        const heightMax = cssHeight / 2 - HEIGHT_MARGIN;
        context.clearRect(0, 0, cssWidth, cssHeight);
        context.globalCompositeOperation = BLEND;
        context.globalAlpha = PAINT_ALPHA;
        for (let index = 0; index < layers.length; index++) {
            const layer = layers[index];
            if (layer.spawnAt === null) spawnLayer(layer, now);
            if (seconds > 0) evolveLayer(layer, now, seconds);
            drawLayer(layer, colors[index], heightMax);
        }
        context.globalAlpha = 1;
        context.globalCompositeOperation = 'source-over';
    }

    function drawParked() {
        if (!context || cssWidth < 1 || cssHeight < 1) return;
        const now = activeTime;
        for (const layer of layers) {
            if (layer.spawnAt === null || layer.amplitudes.every((value) => value <= PARKED_FLAT)) {
                spawnLayer(layer, now);
                layer.amplitudes = layer.finalAmplitudes.map((value) => value * PARKED_AMPLITUDE);
                layer.phases = layer.phases.map((_, index) => PARKED_PHASE + index * PARKED_PHASE_STEP);
            }
        }
        draw(0, now);
    }

    function paint(now) {
        const seconds =
            lastPaintAt === null
                ? 0
                : Math.min(MAX_STEP_SECONDS, Math.max(0, (now - lastPaintAt) / 1000));
        lastPaintAt = now;
        activeTime += seconds * 1000;
        draw(seconds, activeTime);
    }

    function stopFrame() {
        frameToken++;
        if (frameId) {
            if (cancelFrame) cancelFrame(frameId);
            frameId = 0;
        }
    }

    function schedule() {
        if (destroyed || frameId || !requestFrame) return;
        const token = ++frameToken;
        frameId = requestFrame((time) => {
            if (token !== frameToken || destroyed) return;
            frameId = 0;
            frame(typeof time === 'number' ? time : clock());
        });
    }

    function frame(now) {
        if (destroyed) return;
        if (!canRun()) {
            lastPaintAt = null;
            setState('parked');
            drawParked();
            return;
        }
        if (lastPaintAt === null || now - lastPaintAt >= PAINT_INTERVAL) paint(now);
        schedule();
    }

    // Every lifecycle signal funnels through here: options updates, visibility,
    // media preference, resize, offscreen intersection and theme mutations.
    function synchronize() {
        if (destroyed) return;
        const wasRunning = frameId !== 0;
        stopFrame();
        if (!context) {
            setState('unavailable');
            return;
        }
        resize();
        refreshColors();
        if (!canRun()) {
            lastPaintAt = null;
            setState('parked');
            drawParked();
            return;
        }
        setState('running');
        if (!wasRunning) lastPaintAt = null;
        schedule();
    }

    function themeChanged() {
        if (destroyed || !context) return;
        const previous = colors;
        refreshColors();
        if (colors.some((value, index) => value !== previous[index])) synchronize();
    }

    function measure() {
        const [width, height] = readSize();
        if (width !== cssWidth || height !== cssHeight) synchronize();
    }

    const media =
        typeof ownerWindow.matchMedia === 'function'
            ? (() => {
                  try {
                      return ownerWindow.matchMedia('(prefers-reduced-motion: reduce)');
                  } catch {
                      return null;
                  }
              })()
            : null;

    let resizeObserver = null;
    if (typeof ownerWindow.ResizeObserver === 'function') {
        resizeObserver = new ownerWindow.ResizeObserver(measure);
        resizeObserver.observe(canvas);
    } else if (typeof ownerWindow.addEventListener === 'function') {
        ownerWindow.addEventListener('resize', measure);
    }

    let intersectionObserver = null;
    if (typeof ownerWindow.IntersectionObserver === 'function') {
        intersectionObserver = new ownerWindow.IntersectionObserver((entries) => {
            const entry = entries && entries.length ? entries[entries.length - 1] : null;
            const next = !entry || entry.isIntersecting !== false;
            if (next === intersecting) return;
            intersecting = next;
            synchronize();
        });
        intersectionObserver.observe(canvas);
    }

    let themeObserver = null;
    if (
        ownerDocument &&
        ownerDocument.documentElement &&
        typeof ownerWindow.MutationObserver === 'function'
    ) {
        themeObserver = new ownerWindow.MutationObserver(themeChanged);
        themeObserver.observe(ownerDocument.documentElement, { attributes: true });
    }

    if (ownerDocument && typeof ownerDocument.addEventListener === 'function')
        ownerDocument.addEventListener('visibilitychange', synchronize);
    media?.addEventListener?.('change', synchronize);

    synchronize();

    function update(next) {
        if (destroyed) return;
        if (next && typeof next.active === 'boolean') options.active = next.active;
        if (next && typeof next.animations === 'boolean') options.animations = next.animations;
        synchronize();
    }

    function destroy() {
        if (destroyed) return;
        destroyed = true;
        stopFrame();
        resizeObserver?.disconnect();
        if (!resizeObserver && typeof ownerWindow.removeEventListener === 'function')
            ownerWindow.removeEventListener('resize', measure);
        intersectionObserver?.disconnect();
        themeObserver?.disconnect();
        if (ownerDocument && typeof ownerDocument.removeEventListener === 'function')
            ownerDocument.removeEventListener('visibilitychange', synchronize);
        media?.removeEventListener?.('change', synchronize);
        if (context && cssWidth >= 1 && cssHeight >= 1) {
            try {
                context.clearRect(0, 0, cssWidth, cssHeight);
            } catch {
                // The context is already gone; there is nothing left to clear.
            }
        }
    }

    return { update, destroy };
}

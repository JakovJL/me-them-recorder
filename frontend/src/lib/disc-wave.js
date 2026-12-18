// A damped string closed around the record. The meter drives it, but the
// displacement and its afterimage never feed back into the capture trace.
export const WAVE_POINTS = 192;
const N = WAVE_POINTS;
const STEP = 1 / 120;
const SPEED = 72; // neighbours per second, SPEED * STEP < 1 for stability
const SPRING = 28;
const DRAG = 22;

// Two pressure patterns travel in opposite directions. Sample them between
// nodes so a slow turn is smooth even on the smallest signal.
const swells = new Float32Array(N);
const ripples = new Float32Array(N);
for (let i = 0; i < N; i++) {
    const a = i * Math.PI * 2 / N;
    swells[i] = (0.5 + 0.5 * Math.cos(4 * a + 1.2 * Math.sin(3 * a))) ** 2;
    ripples[i] = (0.5 + 0.5 * Math.cos(9 * a - 1.4 * Math.sin(5 * a))) ** 3;
}

function sample(pattern, offset) {
    const index = Math.floor(offset);
    const left = pattern[index % N];
    return left + (pattern[(index + 1) % N] - left) * (offset - index);
}

export function createDiscWave(direction = 1) {
    return {
        direction,
        position: direction > 0 ? 0 : N * 0.37,
        height: new Float32Array(N),
        velocity: new Float32Array(N),
        trail: new Float32Array(N),
        peak: 0,
    };
}

export function advanceDiscWave(wave, level, dt, reduced = false) {
    const { height, velocity, trail, direction } = wave;
    // A parked meter shows the level without travel or residual oscillation.
    if (reduced || (!level && wave.peak < 0.002)) {
        if (!wave.peak && !level) return;
        height.fill(level);
        velocity.fill(0);
        trail.fill(level);
        wave.peak = level;
        return;
    }

    // Bound the integration cost after a slow paint or a hidden window.
    if (!(dt > 0)) return;
    const elapsed = Math.min(0.1, dt);
    const steps = Math.ceil(elapsed / STEP);
    const h = elapsed / steps;
    const decay = Math.exp(-8 * h);
    for (let step = 0; step < steps; step++) {
        wave.peak = Math.max(level, wave.peak * decay);
        // A syllable releases the fine ripples first. The broad crests keep
        // some pressure so they coast instead of snapping flat on a zero.
        const pressure = 0.35 * level + 0.65 * wave.peak;
        wave.position += direction * N * h * (0.055 + 0.085 * wave.peak);
        // Wrap each offset independently so neither pattern jumps at noon.
        const broad = N - wave.position % N;
        const fine = N + (wave.position * 0.73) % N;
        for (let i = 0; i < N; i++) {
            const a = sample(swells, i + broad);
            const b = sample(ripples, i + fine);
            const drive = pressure * (0.075 + 0.72 * a) + level * b * (0.60 + 0.24 * a);
            const bend = height[(i + N - 1) % N] + height[(i + 1) % N] - 2 * height[i];
            const force = SPEED ** 2 * bend + SPRING ** 2 * (drive - height[i]);
            velocity[i] += h * (force - DRAG * velocity[i]);
        }
        // Every node must see its neighbours from the same instant.
        for (let i = 0; i < N; i++) {
            height[i] += h * velocity[i];
            trail[i] += (height[i] - trail[i]) * (h * 11);
        }
    }
}

// Two delayed filaments flank the leading edge. Roll off strong transients
// smoothly before they can cross the scale or the engraved label.
export function discWaveHeight(wave, index, layer) {
    const shift = wave.direction * (layer === 1 ? 5 : -7);
    const value = layer === 0 ? wave.height[index % N]
        : wave.trail[(index + shift + N) % N] * (layer === 1 ? 0.89 : 0.71);
    return value > 0.72 ? 1 - 0.28 * Math.exp((0.72 - value) / 0.28) : Math.max(0, value);
}

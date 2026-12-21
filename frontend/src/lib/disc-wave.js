// Each meter drives a damped string and the film between it and the
// groove. Neither displacement feeds back into the capture trace.
export const WAVE_POINTS = 192;
export const RADIAL_STEPS = 8;
const N = WAVE_POINTS;
const CELLS = N * (RADIAL_STEPS + 1);
const STEP = 1 / 120;
const SPEED = 72; // neighbours per second, SPEED * STEP < 1 for stability
const SPRING = 28;
const DRAG = 22;

// One closed spatial mode per log-frequency band from audio/spectrum.py.
// Higher notes excite shorter waves. Partially compensate for the string's
// tension, which otherwise smooths almost all the fine detail away.
const MODES = Array.from({ length: 24 }, (_, band) => {
    const cycles = band + 2;
    const gain = 1 + 0.8 * (2 * SPEED / SPRING * Math.sin(Math.PI * cycles / N)) ** 2;
    const phase = band * band * 0.73;
    const shape = Float32Array.from({ length: N }, (_, i) =>
        Math.cos(2 * Math.PI * cycles * i / N + phase));
    return { shape, gain };
});

function updateProfile(wave, spectrum) {
    if (wave.spectrum === spectrum) return;
    wave.spectrum = spectrum;
    wave.tonal = false;
    wave.low = 0;
    if (!Array.isArray(spectrum) || spectrum.length !== MODES.length) return;
    let power = 0;
    for (const value of spectrum) {
        if (!Number.isFinite(value) || value < 0 || value > 255) return;
        power += value;
    }
    if (!power) return;
    // The host sends power. Amplitude weights let a quieter note keep its
    // shape over a bass line while the meter still sets the overall size.
    wave.tonal = true;
    wave.low = Math.sqrt((spectrum[0] + spectrum[1] + spectrum[2]) / power);
    wave.profile.fill(0);
    wave.detail.fill(0);
    for (let band = 0; band < MODES.length; band++) {
        if (!spectrum[band]) continue;
        const weight = Math.sqrt(spectrum[band] / power);
        const { shape, gain } = MODES[band];
        // Bring in the counter-moving strand gradually from 220 to 440 Hz.
        const upper = Math.min(1, Math.max(0, (band - 4) / 3));
        for (let i = 0; i < N; i++) {
            const amplitude = weight * shape[i];
            wave.profile[i] += amplitude * gain;
            wave.detail[i] += amplitude * upper;
        }
    }
}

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

// An annular membrane lies between the groove and the moving contour. A
// bass onset pushes near the groove, hardest at the current angular phase.
// The displaced patch sends fronts both around and across the annulus.
function strike(wave, impulse) {
    const centre = Math.round(wave.position) % N;
    for (let i = 0; i < N; i++) {
        const distance = Math.abs((i - centre + N * 1.5) % N - N / 2);
        const push = impulse * (5 + 37 * Math.exp(-0.5 * (distance / 6.5) ** 2));
        wave.flow[N + i] += 0.5 * push;
        wave.flow[2 * N + i] += push;
        wave.flow[3 * N + i] += 0.5 * push;
    }
    wave.ringing = 1.4;
}

// Damped 2D wave equation on a strip with periodic sides and fixed rims.
// Two half steps keep hypot(174, 25) * dt below one even at the step cap.
function advanceSurface(wave, dt) {
    const { surface, flow } = wave;
    const h = dt / 2;
    for (let step = 0; step < 2; step++) {
        for (let row = N; row < CELLS - N; row += N) {
            for (let i = 0; i < N; i++) {
                const k = row + i;
                const around = surface[row + (i + N - 1) % N] + surface[row + (i + 1) % N] - 2 * surface[k];
                const across = surface[k - N] + surface[k + N] - 2 * surface[k];
                flow[k] += h * (174 ** 2 * around + 25 ** 2 * across - 8 * flow[k]);
            }
        }
        for (let k = N; k < CELLS - N; k++) surface[k] += h * flow[k];
    }
    wave.ringing -= dt;
    if (wave.ringing <= 0) clearSurface(wave);
}

function clearSurface(wave) {
    wave.surface.fill(0);
    wave.flow.fill(0);
    wave.ringing = 0;
}

export function createDiscWave(direction = 1) {
    return {
        direction,
        position: direction > 0 ? 0 : N * 0.37,
        height: new Float32Array(N),
        velocity: new Float32Array(N),
        trail: new Float32Array(N),
        peak: 0,
        spectrum: null,
        tonal: false,
        profile: new Float32Array(N),
        detail: new Float32Array(N),
        overtone: new Float32Array(N),
        low: 0,
        bass: 0,
        attack: 0,
        surface: new Float32Array(CELLS),
        flow: new Float32Array(CELLS),
        ringing: 0,
    };
}

export function advanceDiscWave(wave, level, dt, reduced = false, spectrum = null) {
    const { height, velocity, trail, direction } = wave;
    // An empty array marks a stalled input. Missing spectra on older hosts
    // still support the original level-only response.
    if (Array.isArray(spectrum) && !spectrum.length) level = 0;
    // A parked meter shows the level without travel or residual oscillation.
    if (reduced || (!level && wave.peak < 0.002)) {
        if (!wave.peak && !level) return;
        height.fill(level);
        velocity.fill(0);
        trail.fill(level);
        wave.overtone.fill(0);
        wave.bass = wave.attack = 0;
        if (wave.ringing) clearSurface(wave);
        wave.peak = level;
        return;
    }

    // Bound the integration cost after a slow paint or a hidden window.
    if (!(dt > 0)) return;
    if (level) updateProfile(wave, spectrum);
    const elapsed = Math.min(0.1, dt);
    const steps = Math.ceil(elapsed / STEP);
    const h = elapsed / steps;
    const decay = Math.exp(-8 * h);
    // Expand the compressed meter for the attack only. A rise in low-band
    // amplitude kicks the string once. Holding the note adds no more kicks.
    const bass = wave.low * level ** 6;
    const impulse = Math.min(1, 2 * (bass - wave.bass - 0.10));
    if (impulse > wave.attack) strike(wave, impulse - wave.attack);
    wave.attack = Math.max(wave.attack, impulse);
    wave.bass = bass;
    for (let step = 0; step < steps; step++) {
        if (wave.ringing) advanceSurface(wave, h);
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
            const drive = wave.tonal
                ? pressure * (0.34 + 0.15 * a) + level * (0.07 * b + 0.43 * sample(wave.profile, i + broad))
                    + 0.20 * wave.attack + 0.52 * wave.surface[3 * N + i]
                : pressure * (0.075 + 0.72 * a) + level * b * (0.60 + 0.24 * a);
            const detail = wave.tonal && level ? level * sample(wave.detail, i + fine) : 0;
            wave.overtone[i] += (detail - wave.overtone[i]) * (h * 24);
            const bend = height[(i + N - 1) % N] + height[(i + 1) % N] - 2 * height[i];
            const force = SPEED ** 2 * bend + SPRING ** 2 * (drive - height[i]);
            velocity[i] += h * (force - DRAG * velocity[i]);
        }
        wave.attack *= decay;
        // Every node must see its neighbours from the same instant.
        for (let i = 0; i < N; i++) {
            height[i] += h * velocity[i];
            trail[i] += (height[i] - trail[i]) * (h * 11);
        }
    }
}

// The film and the two delayed filaments share the same tapered ends on
// the unused arc. Roll off transients before they cross the scale or label.
export function discWaveHeight(wave, index, layer, start = null) {
    const taper = start === null ? 1 : Math.min(1, (index - start) / 8, (N - index) / 8);
    if (taper <= 0) return 0;
    const shift = wave.direction * (layer === 1 ? 5 : -7);
    const value = layer === 0 ? wave.height[index % N]
        : wave.trail[(index + shift + N) % N] * (layer === 1 ? 0.89 : 0.71)
            + (layer === 1 ? 0.28 * wave.overtone[index % N] : 0);
    return taper * (value > 0.72 ? 1 - 0.28 * Math.exp((0.72 - value) / 0.28) : Math.max(0, value));
}

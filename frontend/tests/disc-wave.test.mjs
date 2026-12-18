import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
    WAVE_POINTS, advanceDiscWave, createDiscWave, discWaveHeight,
} from '../src/lib/disc-wave.js';

function spectrum(...indices) {
    return Array.from({ length: 24 }, (_, i) => indices.includes(i) ? 255 : 0);
}

function play(wave, bands, level = 0.68) {
    for (let frame = 0; frame < 30; frame++) {
        advanceDiscWave(wave, level, 1 / 30, false, bands);
    }
}

// Measure the actual contour after damping, independently of its rotation.
function modeStrength(wave, cycles) {
    let x = 0, y = 0;
    for (let k = 0; k < WAVE_POINTS; k++) {
        const a = 2 * Math.PI * k * cycles / WAVE_POINTS;
        const h = discWaveHeight(wave, k, 0);
        x += h * Math.cos(a);
        y += h * Math.sin(a);
    }
    return Math.hypot(x, y) / WAVE_POINTS;
}

test('equal-level low and high notes excite different spatial frequencies', () => {
    const wave = createDiscWave();
    play(wave, spectrum(4)); // 220 Hz
    assert.ok(modeStrength(wave, 6) > 0.09);
    assert.ok(modeStrength(wave, 15) < 0.03);
    play(wave, spectrum(13)); // 1760 Hz
    assert.ok(modeStrength(wave, 6) < 0.03);
    assert.ok(modeStrength(wave, 15) > 0.09);
});

test('both notes of a chord survive on the same ring and silence clears the response', () => {
    const wave = createDiscWave(-1);
    play(wave, spectrum(4, 13));
    assert.ok(modeStrength(wave, 6) > 0.06 && modeStrength(wave, 15) > 0.06);
    play(wave, []); // An idle loopback can still have a nonzero last RMS.
    assert.equal(wave.peak, 0);
    assert.ok(wave.height.every(value => value === 0));
});

test('a quieter middle note remains visible over a bass line with nine times its power', () => {
    const wave = createDiscWave(-1);
    const mix = spectrum(0, 7);
    mix[0] = 230;
    mix[7] = 25;
    play(wave, mix, 0.85);
    assert.ok(modeStrength(wave, 2) > 0.12);
    assert.ok(modeStrength(wave, 9) > 0.04);
    assert.ok(wave.overtone.some(v => v > 0.1));
    play(wave, spectrum(0), 0.85);
    assert.ok(wave.overtone.every(v => Math.abs(v) < 0.001));
});

test('a rise in bass at constant volume kicks once, settles and resets on pause', () => {
    const wave = createDiscWave();
    play(wave, spectrum(7), 1);
    assert.equal(wave.attack, 0);
    advanceDiscWave(wave, 1, 1 / 30, false, spectrum(0));
    assert.ok(wave.attack > 0.6);
    for (let frame = 0; frame < 30; frame++) {
        const previous = wave.attack;
        advanceDiscWave(wave, 1, 1 / 30, false, spectrum(0));
        assert.ok(wave.attack < previous);
    }
    assert.ok(wave.attack < 0.001);
    advanceDiscWave(wave, 1, 1 / 30, false, spectrum(7));
    advanceDiscWave(wave, 1, 1 / 30, false, spectrum(0));
    assert.ok(wave.attack > 0.6);
    advanceDiscWave(wave, 0, 1 / 30, true);
    assert.equal(wave.attack, 0);
    assert.ok(wave.overtone.every(v => v === 0));
});

test('missing or malformed frequency data preserves the level-only response', () => {
    const reference = createDiscWave();
    play(reference, null);
    for (const bad of [[1], new Array(24).fill(NaN), new Array(24).fill(0), new Array(24).fill(-1)]) {
        const wave = createDiscWave();
        play(wave, bad);
        assert.deepEqual(wave.height, reference.height);
    }
});

test('a brief syllable leaves a moving crest that dies away in silence', () => {
    const wave = createDiscWave();
    advanceDiscWave(wave, 0.8, 1 / 30);
    const attack = wave.height.slice();
    assert.ok(Math.max(...attack) > 0.2);
    assert.ok(Math.max(...attack) > Math.max(...wave.trail));
    advanceDiscWave(wave, 0, 1 / 30);
    assert.notDeepEqual(wave.height, attack);
    assert.ok(Math.max(...wave.height) > 0.1);
    for (let i = 0; i < 30; i++) advanceDiscWave(wave, 0, 1 / 30);
    assert.equal(wave.peak, 0);
    for (const field of [wave.height, wave.velocity, wave.trail]) {
        assert.ok(field.every(value => value === 0));
    }
});

test('the two channels travel independently and a silent input stays flat', () => {
    const mic = createDiscWave(1);
    const system = createDiscWave(-1);
    const initial = system.position;
    for (let i = 0; i < 15; i++) {
        advanceDiscWave(mic, 0.6, 1 / 30);
        advanceDiscWave(system, 0, 1 / 30);
    }
    assert.ok(system.height.every(value => value === 0));
    assert.equal(system.position, initial);
    const before = mic.height.slice();
    for (let i = 0; i < 15; i++) {
        advanceDiscWave(mic, 0.6, 1 / 30);
        advanceDiscWave(system, 0.6, 1 / 30);
    }
    assert.ok(mic.position > 0 && system.position < initial);
    assert.notDeepEqual(mic.height, before);
    assert.notDeepEqual(mic.height, system.height);
});

test('motion follows elapsed time and bounds work after a long frame', () => {
    const a = createDiscWave();
    const b = createDiscWave();
    for (const level of [0.2, 1, 0.47, 0.02, 0.9, 0]) {
        advanceDiscWave(a, level, 1 / 30);
        advanceDiscWave(b, level, 1 / 60);
        advanceDiscWave(b, level, 1 / 60);
    }
    assert.deepEqual(a, b);
    advanceDiscWave(a, 0.7, 30);
    advanceDiscWave(b, 0.7, 0.1);
    assert.deepEqual(a, b);
});

test('all strands meet at the seam and stay within their own side of the dial', () => {
    const wave = createDiscWave(-1);
    for (let i = 0; i < 240; i++) {
        advanceDiscWave(wave, i % 4 ? 1 : 0, 0.1);
        for (let layer = 0; layer < 3; layer++) {
            assert.equal(discWaveHeight(wave, 0, layer), discWaveHeight(wave, WAVE_POINTS, layer));
            for (let k = 0; k < WAVE_POINTS; k++) {
                const h = discWaveHeight(wave, k, layer);
                assert.ok(h >= 0 && h <= 1);
            }
        }
    }
});

test('switching off motion parks the wave immediately and still reports level changes', () => {
    const wave = createDiscWave();
    advanceDiscWave(wave, 1, 0.1);
    const position = wave.position;
    for (const level of [0.3, 0.3, 0.8, 0]) {
        advanceDiscWave(wave, level, 0.2, true);
        assert.equal(wave.position, position);
        assert.equal(wave.peak, level);
        assert.ok(wave.height.every(value => value === Math.fround(level)));
        assert.ok(wave.velocity.every(value => value === 0));
    }
});

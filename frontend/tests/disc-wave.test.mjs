import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
    WAVE_POINTS, advanceDiscWave, createDiscWave, discWaveHeight,
} from '../src/lib/disc-wave.js';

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

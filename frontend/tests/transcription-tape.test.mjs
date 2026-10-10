import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import {
    CORE, PACK_PITCH, TAPE_WIDTH, CAPSTAN_R, PINCH_R, CASSETTE_PERIOD,
    geom, stockAt, tapePrefixAt, leftTape, ribbonAt, reelAngles,
    driveGeometry, transportAt, engageAt, rotationFade, cassetteSkin, hubSocket,
} from '../src/lib/tape-mechanics.js';

const near = (actual, expected, tolerance = 1e-7) =>
    assert.ok(Math.abs(actual - expected) < tolerance, `${actual} != ${expected}`);
const widths = [240, 272, 320, 660, 736];
const fractions = [0, .1, .25, .5, .75, .92, 1];

test('material is conserved, including the exposed span, across sizes and winding states', () => {
    for (const width of widths) {
        const g = geom(width), initial = stockAt(g, 0), full = stockAt(g, 1);
        let previous;
        for (const fraction of fractions) {
            const stock = stockAt(g, fraction);
            near(stock.source + stock.destination + stock.span, stock.total, .01);
            near(initial.source - stock.source + tapePrefixAt(g, initial.s)
                - tapePrefixAt(g, stock.s), stock.travel, .01);
            near(stock.travel, full.travel * fraction);
            if (previous) {
                assert.ok(stock.source < previous.source);
                assert.ok(stock.destination > previous.destination);
            }
            previous = stock;
        }
        near(initial.s, g.R - 8);
        near(initial.d, CORE);
        near(full.s, CORE);
        near(full.d, g.R - 8);
    }
});

test('one ribbon reaches both fixed cores and has smooth, forward peel joins', () => {
    for (const width of widths) for (const fraction of fractions) {
        const g = geom(width), stock = stockAt(g, fraction), ribbon = ribbonAt(g, stock);
        assert.equal(ribbon.d.match(/M/g).length, 1);
        assert.doesNotMatch(ribbon.d, /NaN|Infinity/);
        near(Math.hypot(ribbon.points[0].x - g.lx, ribbon.points[0].y - g.cy), CORE);
        near(Math.hypot(ribbon.points.at(-1).x - g.rx, ribbon.points.at(-1).y - g.cy), CORE);
        const [peel, next] = leftTape(g, stock.s);
        near(Math.hypot(peel.x - g.lx, peel.y - g.cy), stock.s);
        const angle = Math.atan2(peel.y - g.cy, peel.x - g.lx), pitch = PACK_PITCH / (2 * Math.PI);
        const tangent = { x: pitch * Math.cos(angle) + stock.s * Math.sin(angle),
            y: pitch * Math.sin(angle) - stock.s * Math.cos(angle) };
        const outgoing = { x: next.x - peel.x, y: next.y - peel.y };
        near(tangent.x * outgoing.y - tangent.y * outgoing.x, 0, 1e-5);
        assert.ok(tangent.x * outgoing.x + tangent.y * outgoing.y > 0);
        near(ribbon.source.angle - angle, (stock.s - CORE) * 2 * Math.PI / PACK_PITCH);
    }
});

test('both reels rotate forward; shrinking supply accelerates and filling take-up slows', () => {
    for (const width of widths) {
        const g = geom(width);
        let before = reelAngles(g, stockAt(g, 0));
        for (const fraction of fractions.slice(1)) {
            const next = reelAngles(g, stockAt(g, fraction));
            assert.ok(next.source < before.source);
            assert.ok(next.destination < before.destination);
            before = next;
        }
        const speed = (fraction, side) => Math.abs(reelAngles(g, stockAt(g, fraction + .0001))[side]
            - reelAngles(g, stockAt(g, fraction - .0001))[side]);
        assert.ok(speed(.75, 'source') > speed(.25, 'source'));
        assert.ok(speed(.75, 'destination') < speed(.25, 'destination'));
    }
});

test('drive grips a constant-width tape and its rigid arm clears the head and guide', () => {
    for (const width of widths) {
        const g = geom(width), engaged = driveGeometry(g, 1);
        near(Math.hypot(engaged.capstan.x - engaged.contact.x,
            engaged.capstan.y - engaged.contact.y), CAPSTAN_R + TAPE_WIDTH / 2);
        near(Math.hypot(engaged.pinch.x - engaged.contact.x,
            engaged.pinch.y - engaged.contact.y), PINCH_R + TAPE_WIDTH / 2);
        assert.ok(engaged.pinch.x - PINCH_R > g.cx + 18);
        assert.ok(Math.hypot(engaged.pinch.x - g.guideRX, engaged.pinch.y - g.guideY) > PINCH_R + 3.5);
        const length = Math.hypot(engaged.pinch.x - engaged.pivot.x, engaged.pinch.y - engaged.pivot.y);
        let gap = TAPE_WIDTH;
        for (const amount of [1, .75, .5, .25, 0]) {
            const drive = driveGeometry(g, amount);
            near(Math.hypot(drive.pinch.x - drive.pivot.x, drive.pinch.y - drive.pivot.y), length);
            const nextGap = Math.hypot(drive.pinch.x - drive.capstan.x, drive.pinch.y - drive.capstan.y)
                - PINCH_R - CAPSTAN_R;
            assert.ok(nextGap >= gap - 1e-7);
            gap = nextGap;
        }
        assert.ok(gap > 5);
    }
});

test('every exchange brakes, disengages, removes the full cassette, seats and engages its successor', () => {
    for (const cycle of [0, 1, 2, 100, 2000]) {
        const offset = cycle * CASSETTE_PERIOD;
        for (const local of [0, .4, 2, 4.8, 4.9, 5.1, 5.4, 5.75, 6.1, 6.5, 6.7]) {
            const transport = transportAt(offset + local);
            assert.equal(transport.cassette, cycle + 1);
            if (transport.motor > 1e-7) near(transport.engage, 1);
            if ((transport.oldY < 0 && transport.oldY > -280)
                || (transport.nextY > 0 && transport.nextY < 280)) {
                near(transport.motor, 0);
                near(transport.engage, 0);
                near(transport.wind, 1);
            }
        }
        const ejected = transportAt(offset + 5.8);
        assert.ok(ejected.oldY + 216 < 0, 'all tape travels out with the old body');
        const seated = transportAt(offset + 6.5);
        near(seated.nextY, 0);
        near(seated.motor, 0);
        const next = transportAt(offset + CASSETTE_PERIOD + 1e-8);
        assert.equal(next.cassette, cycle + 2);
        near(next.oldY, 0);
        near(next.wind, 0);
    }
});

test('the exchange flings the old body out, seats the next one with a bounded settle and no teleports', () => {
    for (let local = 0; local < CASSETTE_PERIOD; local += .01) {
        const transport = transportAt(local);
        assert.ok(transport.oldY <= 0 && transport.oldY >= -280, 'eject stays in its track');
        assert.ok(transport.nextY <= 280 && transport.nextY >= -8, 'insert settles above its seat only');
        if (local >= 6.28 && local < 6.5)
            assert.ok(transport.nextY <= 0, 'the settle rebound never lifts below the seat line');
    }
    // The eject accelerates away (fling) instead of leaving the deck at rest.
    assert.ok(transportAt(5.59).oldY - transportAt(5.55).oldY
        < transportAt(5.35).oldY - transportAt(5.31).oldY);
    // The insert decelerates into the deck: the last stretch moves least.
    const late = Math.abs(transportAt(6.27).nextY - transportAt(6.2).nextY);
    const early = Math.abs(transportAt(5.95).nextY - transportAt(5.85).nextY);
    assert.ok(late < early && late < 1);
    let previousOld = 0, previousNext = 280;
    for (let local = 0; local < CASSETTE_PERIOD; local += .01) {
        const transport = transportAt(local);
        assert.ok(Math.abs(transport.oldY - previousOld) < 40, 'eject never teleports');
        assert.ok(Math.abs(transport.nextY - previousNext) < 40, 'insert never teleports');
        previousOld = transport.oldY;
        previousNext = transport.nextY;
    }
});

test('engagement is a pure function of cycle time and matches every transport state', () => {
    for (let local = 0; local <= CASSETTE_PERIOD; local += .01)
        near(engageAt(local % CASSETTE_PERIOD), transportAt(local).engage, 1e-9);
    for (const cycle of [0, 3, 41])
        for (const local of [0, 4.89, 4.9, 5.02, 5.15, 6.54, 6.7, 6.849])
            near(engageAt(local), transportAt(cycle * CASSETTE_PERIOD + local).engage, 1e-9);
});

test('rotation fade blanks exactly at the aliasing threshold of a periodic detail', () => {
    assert.equal(rotationFade(0, 1), 1);
    assert.equal(rotationFade(-0.3, 1), 1);
    assert.equal(rotationFade(0.59, 1), 1, 'resolvable rotation stays sharp');
    assert.equal(rotationFade(0.61, 1) < 1, true);
    assert.equal(rotationFade(1, 1), 0, 'a half-period step reads as blur, not false motion');
    assert.equal(rotationFade(3.5, 1), 0);
    near(rotationFade(0.8, 1), 0.5, 1e-9);
});

test('stock travel is an exact fraction of one full transport length', () => {
    for (const width of widths) {
        const g = geom(width), full = stockAt(g, 1);
        near(full.travel, full.full);
        for (const fraction of [.13, .5, .87])
            near(stockAt(g, fraction).travel, stockAt(g, fraction).full * fraction);
    }
});

test('transport distance follows motor acceleration and braking without a finite completion timer', () => {
    for (let time = .01; time < 6.84; time += .01) {
        const derivative = (transportAt(time + .0001).wind - transportAt(time - .0001).wind) / .0002;
        near(derivative * 4.35, transportAt(time).motor, 1e-5);
    }
    assert.equal(transportAt(3600).cassette, Math.floor(3600 / CASSETTE_PERIOD) + 1);
});

test('skins have three distinct constructions, stable details and one common drive interface', () => {
    for (const seed of [0, 1, 42, 2022494267, 4294967295]) {
        const sequence = [1, 2, 3].map(index => cassetteSkin(seed, index));
        assert.equal(new Set(sequence.map(skin => skin.type)).size, 3);
        assert.equal(new Set(sequence.map(skin => skin.spokes)).size, 3);
        for (let index = 1; index <= 12; index++) {
            assert.deepEqual(cassetteSkin(seed, index), cassetteSkin(seed, index));
            assert.notDeepEqual(cassetteSkin(seed, index), cassetteSkin(seed + 1, index));
            assert.notEqual(cassetteSkin(seed, index).type, cassetteSkin(seed, index + 1).type);
        }
    }
    assert.equal(hubSocket().match(/L/g).length, 23);
});

test('cassette roles and component typography reference defined canonical theme tokens', () => {
    const theme = readFileSync(new URL('../src/styles/theme.css', import.meta.url), 'utf8');
    const names = new Set([...theme.matchAll(/(--[\w-]+)\s*:/g)].map(match => match[1]));
    const owner = theme.slice(theme.indexOf('/* Cassette material'), theme.indexOf('/* ------------------------------------------------------------------'));
    for (const source of [owner,
        readFileSync(new URL('../src/lib/tape-deck.js', import.meta.url), 'utf8'),
        readFileSync(new URL('../src/components/TranscriptionProgress.svelte', import.meta.url), 'utf8')]) {
        for (const match of source.matchAll(/var\((--[\w-]+)/g)) assert.ok(names.has(match[1]), `Undefined token ${match[1]}`);
    }
});

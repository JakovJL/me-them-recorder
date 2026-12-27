// The headset on the disc: what is said, what is worn, and how it moves.
import { test, describe } from 'node:test';
import assert from 'node:assert/strict';
import { get } from 'svelte/store';
import { setupPywebviewMock } from './helpers.mjs';

setupPywebviewMock();

const { discHeadset, headsetLit, headsetNews, microphoneLabel, outputLabel } = await import('../src/lib/headset.js');
const {
  advanceHeadset, createHeadset, headsetMoves, headsetPalette, headsetPose, mixColor,
} = await import('../src/lib/disc-headset.js');
const { messages } = await import('../src/lib/i18n/index.js');
const { audioDevices } = await import('../src/lib/store.js');
const { applyEvent } = await import('../src/lib/bridge.js');

const auto = { me: true, them: true };
const mic = (kind, extra = {}) => ({ kind, name: kind, on: kind === 'headset', moving: false, ...extra });
const out = (kind, extra = {}) => ({ kind, name: kind, on: kind === 'headphones', moving: false, ...extra });
const laptop = { worn: false, boom: false, me: mic('built_in'), them: out('speakers'), auto };
const seen = {
  worn: true, boom: true, auto,
  me: mic('built_in', { moving: true }), them: out('speakers', { moving: true }),
};
const halfway = { ...seen, me: mic('headset') };
const headset = { worn: true, boom: true, me: mic('headset'), them: out('headphones'), auto };
const phones = { worn: true, boom: false, me: mic('built_in'), them: out('headphones'), auto };
const chosen = { ...headset, me: mic('built_in'), auto: { me: false, them: true } };
const room = { ...headset, them: null };

describe('the line under the disc', () => {
  const cases = [
    ['the first picture is a fact, not an event', null, headset, null],
    ['nothing changed', headset, headset, null],
    ['seen, but the recording has not moved', laptop, seen, 'headset.seen'],
    ['the microphone moved, the sound has not', seen, halfway, null],
    ['everything moved', halfway, headset, 'headset.on'],
    ['seen and used at once', laptop, headset, 'headset.on'],
    ['headphones without a microphone', laptop, phones, 'headset.phonesOn'],
    ['headphones, the sound follows later', laptop, { ...phones, them: out('speakers', { moving: true }) }, 'headset.phonesSeen'],
    ['their microphone turned up a moment later', phones, headset, 'headset.on'],
    ['pulled out', headset, laptop, 'headset.off'],
    ['headphones pulled out', phones, laptop, 'headset.phonesOff'],
    ['only the microphone is recorded', { ...laptop, them: null }, room, 'headset.on'],
    ['speakers became a monitor', laptop, { ...laptop, them: out('display') }, null],
  ];
  for (const [name, before, after, key] of cases) {
    test(name, () => assert.equal(headsetNews(before, after)?.key ?? null, key));
  }

  test('another microphone was chosen: the headset is offered', () => {
    assert.deepEqual(headsetNews(laptop, chosen), { key: 'headset.other', offer: true });
    // Taking the offer reads as an ordinary connection.
    assert.equal(headsetNews(chosen, headset).key, 'headset.on');
  });

  test('it is lit only when every connected part is used', () => {
    assert.deepEqual([laptop, seen, halfway, headset, phones, chosen, room].map(headsetLit),
      [false, false, false, true, true, false, true]);
  });
});

describe('the words of the legend', () => {
  test('they name what is really used', () => {
    assert.equal(microphoneLabel(laptop), 'devices.mic.built_in');
    assert.equal(microphoneLabel(headset), 'devices.mic.headset');
    assert.equal(microphoneLabel(seen), 'devices.moving');
    assert.equal(outputLabel(laptop, true), 'devices.out.speakers');
    assert.equal(outputLabel(headset, true), 'devices.out.headphones');
  });

  test('a recording waits for sound in the headphones, an idle app just switches', () => {
    assert.equal(outputLabel(seen, true), 'devices.waiting');
    assert.equal(outputLabel(seen, false), 'devices.moving');
    // Another output without headphones: the one still used keeps its name.
    const monitor = { ...laptop, them: out('speakers', { moving: true }) };
    assert.equal(outputLabel(monitor, true), 'devices.out.speakers');
  });

  test('unknown devices keep the general words', () => {
    assert.equal(microphoneLabel(null), 'recorder.mic');
    assert.equal(outputLabel(null, false), 'recorder.systemSound');
    assert.equal(microphoneLabel({ ...laptop, me: mic('other') }), 'recorder.mic');
    assert.equal(outputLabel({ ...laptop, them: out('other') }, false), 'recorder.systemSound');
    assert.equal(outputLabel(room, true), 'recorder.systemSound');
  });

  test('every word exists in all fifteen languages', () => {
    const keys = Object.keys(messages.en).filter((key) => /^(devices|headset)\./.test(key));
    assert.equal(keys.length, 16);
    assert.equal(Object.keys(messages).length, 15);
    for (const [locale, table] of Object.entries(messages)) {
      for (const key of keys) assert.ok(table[key]?.trim(), `${locale}: ${key}`);
    }
  });
});

describe('what the disc wears', () => {
  const worn = discHeadset(headset);

  test('the picture reaches the disc', () => {
    applyEvent({ kind: 'audio_devices', payload: headset });
    assert.deepEqual(discHeadset(get(audioDevices)), { worn: true, boom: true, voice: true, sound: true });
    applyEvent({ kind: 'audio_devices', payload: null });
    assert.equal(discHeadset(get(audioDevices)), null);
    assert.deepEqual(discHeadset(room), { worn: true, boom: true, voice: true, sound: false });
  });

  test('a headset that was there from the start is simply there', () => {
    const state = createHeadset();
    assert.equal(advanceHeadset(state, null, 0.03), false);
    assert.equal(state.known, false);
    assert.equal(advanceHeadset(state, worn, 0.03), false);
    assert.deepEqual(state, { known: true, wear: 1, boom: 1, voice: 1, sound: 1 });
    assert.equal(headsetMoves(state, worn), false);
  });

  // Runs the motion and notes when each part first arrives.
  function play(state, target, seconds = 2, dt = 1 / 60) {
    const arrived = {};
    let rings = 0;
    for (let t = dt; t <= seconds; t += dt) {
      if (advanceHeadset(state, target, dt)) rings += 1;
      for (const part of ['wear', 'boom', 'voice', 'sound']) {
        if (arrived[part] === undefined && !headsetMoves({ ...state, known: true }, target)) arrived.all ??= t;
        if (arrived[part] === undefined && state[part] === (target?.worn ? 1 : 0)) arrived[part] = t;
      }
    }
    return { arrived, rings };
  }

  test('it goes on in order: band and cups, the microphone, then the lights', () => {
    const state = createHeadset();
    advanceHeadset(state, discHeadset(laptop), 0);
    assert.equal(headsetMoves(state, worn), true);
    const { arrived, rings } = play(state, worn);
    assert.ok(arrived.wear < arrived.boom && arrived.boom < arrived.voice, JSON.stringify(arrived));
    assert.ok(arrived.all < 1.4);
    assert.equal(rings, 1);  // one ring of light, not one per frame
  });

  test('without light the contour stays dark until the recording moves', () => {
    const state = createHeadset();
    advanceHeadset(state, discHeadset(laptop), 0);
    assert.equal(play(state, discHeadset(seen)).rings, 0);
    assert.deepEqual([state.wear, state.boom, state.voice, state.sound], [1, 1, 0, 0]);
    assert.equal(play(state, worn).rings, 1);
    assert.deepEqual([state.voice, state.sound], [1, 1]);
  });

  test('it leaves faster than it came, and a change of mind turns it back', () => {
    const state = createHeadset();
    advanceHeadset(state, worn, 0);
    const { arrived } = play(state, discHeadset(laptop));
    assert.ok(arrived.wear < 0.4, JSON.stringify(arrived));
    for (let i = 0; i < 12; i += 1) advanceHeadset(state, worn, 1 / 60);
    const reached = state.wear;
    assert.ok(reached > 0 && reached < 1);
    advanceHeadset(state, discHeadset(laptop), 1 / 60);
    assert.ok(state.wear < reached && state.wear > 0);
  });

  test('unseen or without decorative motion it changes at once', () => {
    const state = createHeadset();
    advanceHeadset(state, discHeadset(laptop), 0);
    assert.equal(advanceHeadset(state, worn, 0, true), false);
    assert.equal(headsetMoves(state, worn), false);
  });

  test('the cups follow the band and rest exactly in place', () => {
    const at = (wear) => headsetPose({ wear, boom: 0, voice: 0, sound: 0 });
    assert.equal(at(0).cupsShown, 0);
    assert.equal(at(0.5).cupsShown, 0);
    assert.ok(at(0.5).band > 0.9);
    assert.deepEqual([at(1).band, at(1).cups, at(1).cupsShown], [1, 1, 1]);
    // They click in: a little past the place, never far.
    const highest = Math.max(...Array.from({ length: 101 }, (_, i) => at(i / 100).cups));
    assert.ok(highest > 1.02 && highest < 1.12, String(highest));
  });
});

test('metal and leather come from the tokens of the theme', () => {
  assert.equal(mixColor('#000000', '#ffffff', 0.5), 'rgb(128, 128, 128)');
  assert.equal(mixColor('#fff', 'rgb(0, 0, 0)', 1), 'rgb(0, 0, 0)');
  const tokens = {
    text: '#efe8da', dim: '#a79c8a', border: '#3a342a', bg: '#17140f', elev: '#201c16', elev2: '#29241c',
  };
  for (const light of [false, true]) {
    const palette = headsetPalette({ ...tokens, light });
    for (const name of ['metalDark', 'metal', 'yoke', 'cupLight', 'cupDark', 'edge', 'rubber', 'numeral']) {
      assert.match(palette[name], /^rgb\(\d+, \d+, \d+\)$/, name);
    }
  }
});

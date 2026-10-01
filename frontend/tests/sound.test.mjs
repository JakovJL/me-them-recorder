// Completion-sound unit tests: motif variants, gating (master / per-event /
// window focus / volume), the global cooldown dedupe, the preview bypass,
// and the pure bridge event mapping. jsdom has no AudioContext, so the
// player receives an injected fake everywhere — the same seam bridge.js
// relies on in production.
import { test, describe } from 'node:test';
import assert from 'node:assert/strict';

import {
  SOUND_EVENTS,
  SOUND_VARIANTS,
  SOUND_MOTIFS,
  soundVolume,
  normalizeVariant,
  resolveMotif,
  shouldPlaySound,
  soundEventForBridgeEvent,
  createSoundPlayer,
} from '../src/lib/sound.js';

const ALL_ON = {
  sound_notifications: true,
  sound_summary: true,
  sound_transcription: true,
  sound_qa: true,
  sound_volume: 0.6,
  sound_summary_variant: 1,
  sound_transcription_variant: 1,
  sound_qa_variant: 1,
};

function fakeAudioContext() {
  const context = {
    state: 'running',
    currentTime: 5,
    destination: { name: 'destination' },
    oscillators: [],
    gains: [],
    resumeCalls: 0,
    createOscillator() {
      const oscillator = {
        type: '',
        frequency: {
          values: [],
          setValueAtTime(value, at) { this.values.push([value, at]); },
        },
        connectedTo: [],
        connect(node) { this.connectedTo.push(node); },
        startedAt: [],
        stoppedAt: [],
        start(at) { this.startedAt.push(at); },
        stop(at) { this.stoppedAt.push(at); },
      };
      context.oscillators.push(oscillator);
      return oscillator;
    },
    createGain() {
      const gain = {
        gain: {
          ramps: [],
          setValueAtTime(value, at) { this.initial = [value, at]; },
          exponentialRampToValueAtTime(value, at) { this.ramps.push([value, at]); },
        },
        connectedTo: [],
        connect(node) { this.connectedTo.push(node); },
      };
      context.gains.push(gain);
      return gain;
    },
    resume() {
      context.resumeCalls += 1;
      return Promise.resolve();
    },
  };
  return context;
}

describe('sound motifs', () => {
  test('every event carries three distinct short variants', () => {
    assert.deepEqual(SOUND_EVENTS, ['summary', 'transcription', 'qa']);
    assert.deepEqual(SOUND_VARIANTS, [1, 2, 3]);
    const signatures = new Set();
    for (const kind of SOUND_EVENTS) {
      for (const variant of SOUND_VARIANTS) {
        const motif = SOUND_MOTIFS[kind][variant];
        assert.ok(Array.isArray(motif) && motif.length >= 1, `${kind} v${variant}`);
        for (const note of motif) {
          assert.ok(note.freq > 0, `${kind} v${variant} frequency`);
          assert.ok(note.duration > 0, `${kind} v${variant} duration`);
          assert.ok(note.offset >= 0, `${kind} v${variant} offset`);
        }
        signatures.add(motif.map((note) => `${note.freq}@${note.offset}`).join('|'));
      }
    }
    assert.equal(signatures.size, SOUND_EVENTS.length * SOUND_VARIANTS.length, 'all nine must differ');
  });

  test('variant resolution falls back to the first motif', () => {
    assert.equal(normalizeVariant('2'), 1);
    assert.equal(normalizeVariant(3), 3);
    assert.equal(normalizeVariant(0), 1);
    assert.equal(resolveMotif('summary', 2), SOUND_MOTIFS.summary[2]);
    assert.equal(resolveMotif('summary', 9), SOUND_MOTIFS.summary[1]);
    assert.equal(resolveMotif('bogus', 1), null);
  });
});

describe('soundVolume', () => {
  test('defaults when absent or unusable and clamps to 0..1', () => {
    assert.equal(soundVolume(undefined), 0.6);
    assert.equal(soundVolume('loud'), 0.6);
    assert.equal(soundVolume(Number.NaN), 0.6);
    assert.equal(soundVolume(-2), 0);
    assert.equal(soundVolume(4.5), 1);
    assert.equal(soundVolume(0.25), 0.25);
  });
});

describe('shouldPlaySound', () => {
  test('plays only for an enabled event while the window is unfocused', () => {
    assert.equal(shouldPlaySound(ALL_ON, 'summary', false), true);
    assert.equal(shouldPlaySound(ALL_ON, 'summary', true), false);
    assert.equal(
      shouldPlaySound({ ...ALL_ON, sound_notifications: false }, 'summary', false),
      false,
    );
    assert.equal(
      shouldPlaySound({ ...ALL_ON, sound_summary: false }, 'summary', false),
      false,
    );
    assert.equal(shouldPlaySound(ALL_ON, 'qa', false), true);
    assert.equal(shouldPlaySound(ALL_ON, 'bogus', false), false);
    assert.equal(shouldPlaySound(ALL_ON, 'summary', undefined), true);
  });

  test('an older settings snapshot without the keys behaves as all-on', () => {
    assert.equal(shouldPlaySound({}, 'transcription', false), true);
    assert.equal(shouldPlaySound(undefined, 'transcription', false), true);
  });

  test('a zero volume silences the signal', () => {
    assert.equal(shouldPlaySound({ ...ALL_ON, sound_volume: 0 }, 'qa', false), false);
  });
});

describe('soundEventForBridgeEvent', () => {
  test('maps only real completions onto sounds', () => {
    assert.equal(soundEventForBridgeEvent({ kind: 'analysis_done', payload: { summary: 'x' } }), 'summary');
    assert.equal(soundEventForBridgeEvent({ kind: 'analysis_done', payload: null }), null);

    assert.equal(
      soundEventForBridgeEvent({
        kind: 'done',
        payload: ['stem', [{ text: 'hi' }], 'call', { finalizing: false }],
      }),
      'transcription',
    );
    assert.equal(
      soundEventForBridgeEvent({
        kind: 'done',
        payload: ['stem', [], 'call', { finalizing: true }],
      }),
      null,
    );
    assert.equal(
      soundEventForBridgeEvent({ kind: 'done', payload: ['stem', []] }),
      'transcription',
    );
    assert.equal(soundEventForBridgeEvent({ kind: 'done', payload: null }), null);

    assert.equal(soundEventForBridgeEvent({ kind: 'question_done', payload: { answer: 'x' } }), 'qa');
    assert.equal(soundEventForBridgeEvent({ kind: 'question_done', payload: null }), null);
    assert.equal(soundEventForBridgeEvent({ kind: 'live_question_done', payload: { answer: 'x' } }), 'qa');
    assert.equal(soundEventForBridgeEvent({ kind: 'status', payload: 'x' }), null);
  });
});

describe('createSoundPlayer', () => {
  test('schedules the selected variant on the injected context', () => {
    const context = fakeAudioContext();
    const player = createSoundPlayer({
      audioContextFactory: () => context,
      isFocused: () => false,
      now: () => 1000,
    });

    assert.equal(player.play('summary', { ...ALL_ON, sound_summary_variant: 3 }), true);

    const motif = SOUND_MOTIFS.summary[3];
    assert.equal(context.oscillators.length, motif.length);
    assert.equal(context.gains.length, motif.length);
    motif.forEach((note, index) => {
      const oscillator = context.oscillators[index];
      assert.equal(oscillator.frequency.values[0][0], note.freq);
      assert.equal(oscillator.startedAt[0], context.currentTime + note.offset);
      assert.equal(oscillator.connectedTo[0], context.gains[index]);
      assert.equal(context.gains[index].connectedTo[0], context.destination);
      // 60% slider through the 0.5 peak gives a 0.3 envelope ceiling.
      assert.equal(context.gains[index].gain.ramps[0][0], 0.3);
    });
  });

  test('an invalid or missing variant falls back to the first motif', () => {
    const context = fakeAudioContext();
    const player = createSoundPlayer({
      audioContextFactory: () => context,
      isFocused: () => false,
      now: () => 0,
    });

    assert.equal(player.play('summary', { ...ALL_ON, sound_summary_variant: 9 }), true);
    assert.equal(context.oscillators[0].frequency.values[0][0], SOUND_MOTIFS.summary[1][0].freq);
  });

  test('cooldown skips duplicate signals from simultaneous jobs', () => {
    const context = fakeAudioContext();
    let clock = 0;
    const player = createSoundPlayer({
      audioContextFactory: () => context,
      isFocused: () => false,
      now: () => clock,
    });

    assert.equal(player.play('summary', ALL_ON), true);
    clock = 1000;
    assert.equal(player.play('transcription', ALL_ON), false);
    clock = 2500;
    assert.equal(player.play('transcription', ALL_ON), true);
    assert.equal(
      context.oscillators.length,
      SOUND_MOTIFS.summary[1].length + SOUND_MOTIFS.transcription[1].length,
    );
  });

  test('focus, switches, and volume are enforced before scheduling', () => {
    let focused = true;
    const context = fakeAudioContext();
    const player = createSoundPlayer({
      audioContextFactory: () => context,
      isFocused: () => focused,
      now: () => 0,
    });

    assert.equal(player.play('summary', ALL_ON), false);
    focused = false;
    assert.equal(player.play('summary', { ...ALL_ON, sound_notifications: false }), false);
    assert.equal(player.play('summary', { ...ALL_ON, sound_volume: 0 }), false);
    assert.equal(context.oscillators.length, 0);
  });

  test('preview ignores switches, focus, and the cooldown', () => {
    let focused = true;
    const context = fakeAudioContext();
    const player = createSoundPlayer({
      audioContextFactory: () => context,
      isFocused: () => focused,
      now: () => 0,
    });
    const off = {
      ...ALL_ON,
      sound_notifications: false,
      sound_summary: false,
      sound_volume: 0.5,
    };

    assert.equal(player.preview('summary', 2, off), true);
    assert.equal(player.play('summary', ALL_ON), false, 'focus still gates real events');
    focused = false;
    assert.equal(player.play('summary', ALL_ON), true, 'a real event still rings right after');
    assert.equal(context.oscillators.length, SOUND_MOTIFS.summary[2].length + SOUND_MOTIFS.summary[1].length);

    assert.equal(player.preview('summary', 2, { ...off, sound_volume: 0 }), false);
    assert.equal(player.preview('bogus', 1, off), false);
  });

  test('resumes a suspended context and tolerates a missing AudioContext', () => {
    const context = fakeAudioContext();
    context.state = 'suspended';
    const player = createSoundPlayer({
      audioContextFactory: () => context,
      isFocused: () => false,
      now: () => 0,
    });
    assert.equal(player.play('qa', ALL_ON), true);
    assert.equal(context.resumeCalls, 1);

    const silent = createSoundPlayer({
      audioContextFactory: () => null,
      isFocused: () => false,
      now: () => 0,
    });
    assert.equal(silent.play('qa', ALL_ON), false);
    assert.equal(silent.preview('qa', 1, ALL_ON), false);

    const broken = createSoundPlayer({
      audioContextFactory: () => { throw new Error('no audio device'); },
      isFocused: () => false,
      now: () => 0,
    });
    assert.equal(broken.play('qa', ALL_ON), false);
  });
});

// One jsdom window for the wiring tests: the fake contexts collect their
// scheduled oscillators, and the focus answer is switchable per test.
const { setupJsdom } = await import('./svelte-components.mjs');
const dom = setupJsdom();
const contexts = [];
let focused = false;
dom.window.AudioContext = function FakeAudioContext() {
  const context = fakeAudioContext();
  contexts.push(context);
  return context;
};
dom.window.document.hasFocus = () => focused;
const oscillators = () => contexts.reduce((sum, context) => sum + context.oscillators.length, 0);

const { applyEvent, previewCompletionSound } = await import('../src/lib/bridge.js');
const { settings } = await import('../src/lib/store.js');
settings.update((s) => ({ ...s, ...ALL_ON }));

describe('bridge wiring', () => {
  test('a finished transcription rings through applyEvent, re-publishes stay silent', () => {
    const before = oscillators();
    applyEvent({
      kind: 'done',
      payload: ['meeting_1', [{ start: 0, speaker: 'me', text: 'hi' }], 'call', { finalizing: false }],
    });
    assert.equal(oscillators(), before + SOUND_MOTIFS.transcription[1].length);

    applyEvent({
      kind: 'done',
      payload: ['meeting_1', [{ start: 0, speaker: 'me', text: 'hi' }], 'call', { finalizing: true }],
    });
    assert.equal(oscillators(), before + SOUND_MOTIFS.transcription[1].length);

    applyEvent({ kind: 'analysis_done', payload: null });
    assert.equal(oscillators(), before + SOUND_MOTIFS.transcription[1].length);
  });

  test('a focused window never rings, but a preview always does', () => {
    focused = true;
    const before = oscillators();
    applyEvent({ kind: 'question_done', payload: { answer: { answer: 'x' } } });
    assert.equal(oscillators(), before);

    previewCompletionSound('qa', 3);
    assert.equal(oscillators(), before + SOUND_MOTIFS.qa[3].length);
    focused = false;
  });
});

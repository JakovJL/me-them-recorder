import { test, describe } from 'node:test';
import assert from 'node:assert/strict';
import { BOOT_STEPS, bootStepStates, bootComplete } from '../src/lib/boot.js';
import { messages } from '../src/lib/i18n/index.js';

describe('boot card', () => {
  test('steps light in order: done, one active, rest idle', () => {
    assert.deepEqual(bootStepStates({}), ['active', 'idle', 'idle']);
    assert.deepEqual(
      bootStepStates({ bridge: true }),
      ['done', 'active', 'idle'],
    );
    assert.deepEqual(
      bootStepStates({ bridge: true, state: true }),
      ['done', 'done', 'active'],
    );
    assert.deepEqual(
      bootStepStates({ bridge: true, state: true, events: true }),
      ['done', 'done', 'done'],
    );
  });

  test('bootComplete only when every milestone landed', () => {
    assert.equal(bootComplete({}), false);
    assert.equal(bootComplete({ bridge: true, state: true }), false);
    assert.equal(bootComplete({ bridge: true, state: true, events: true }), true);
    // Robust against a missing store value.
    assert.equal(bootComplete(undefined), false);
  });

  test('every locale carries the boot card keys', () => {
    const keys = [
      'rightbar.bootTitle',
      'rightbar.bootStep.bridge',
      'rightbar.bootStep.state',
      'rightbar.bootStep.events',
    ];
    for (const locale of Object.keys(messages)) {
      for (const key of keys) {
        assert.ok(
          typeof messages[locale][key] === 'string' && messages[locale][key],
          `${locale} is missing ${key}`,
        );
      }
    }
    // The rendered step labels derive from BOOT_STEPS ids.
    assert.deepEqual(BOOT_STEPS, ['bridge', 'state', 'events']);
  });
});

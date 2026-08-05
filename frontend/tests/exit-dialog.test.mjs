import { test, describe } from 'node:test';
import assert from 'node:assert/strict';
import {
  firstActionableIndex,
  focusCycleIndex,
  restoreFocus,
} from '../src/lib/focus-trap.js';

describe('exit dialog focus behavior', () => {
  test('initial focus selects the first actionable control', () => {
    assert.equal(
      firstActionableIndex([{ disabled: true }, { disabled: false }, { disabled: false }]),
      1,
    );
  });

  test('Tab and Shift+Tab wrap within dialog controls', () => {
    assert.equal(focusCycleIndex(2, 3), 0);
    assert.equal(focusCycleIndex(0, 3, true), 2);
    assert.equal(focusCycleIndex(-1, 3), 0);
  });

  test('focus restoration returns to the opening element', () => {
    let focused = 0;
    restoreFocus({ focus: () => { focused += 1; } });
    assert.equal(focused, 1);
  });
});

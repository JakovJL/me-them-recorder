import { test, describe, beforeEach, afterEach } from 'node:test';
import assert from 'node:assert/strict';
import { get } from 'svelte/store';
import { setupPywebviewMock } from './helpers.mjs';

setupPywebviewMock();

const {
  messages, messagesUnread, messagesOpen, MESSAGE_LIMIT,
  pushMessage, markMessagesRead, clearMessages,
} = await import('../src/lib/store.js');
const { showToast } = await import('../src/lib/bridge.js');

// showToast schedules a 4-second removal; the log assertions only care about the
// synchronous append, so park the timer instead of waiting it out.
let originalSetTimeout;
beforeEach(() => {
  originalSetTimeout = globalThis.setTimeout;
  globalThis.setTimeout = () => 0;
  clearMessages();
  messagesOpen.set(false);
});
afterEach(() => {
  globalThis.setTimeout = originalSetTimeout;
});

describe('message log', () => {
  test('keeps new entries first with a timestamp and kind', () => {
    pushMessage({ kind: 'warn', message: { key: 'warn.micNotRecorded' } });
    pushMessage({ kind: 'error', message: { key: 'error.saveFailed' } });

    const log = get(messages);
    assert.equal(log.length, 2);
    assert.equal(log[0].message.key, 'error.saveFailed');
    assert.equal(log[0].kind, 'error');
    assert.equal(log[1].message.key, 'warn.micNotRecorded');
    assert.equal(typeof log[0].at, 'number');
  });

  test('drops an empty payload', () => {
    // The backend uses "" as its absence sentinel for capture warnings.
    assert.equal(pushMessage({ message: '' }), false);
    assert.equal(pushMessage({ message: null }), false);
    assert.equal(get(messages).length, 0);
  });

  test('deduplicates a payload identical to the newest entry', () => {
    const warn = { kind: 'warn', message: { key: 'warn.themNotRecorded' } };
    assert.equal(pushMessage(warn), true);
    assert.equal(pushMessage(warn), false);
    assert.equal(get(messages).length, 1);
  });

  test('allows the same payload again after a different one', () => {
    const a = { kind: 'warn', message: { key: 'warn.micNotRecorded' } };
    const b = { kind: 'error', message: { key: 'error.saveFailed' } };
    pushMessage(a);
    pushMessage(b);
    pushMessage(a);
    assert.equal(get(messages).length, 3);
  });

  test('tells two warning lists apart', () => {
    // The capture warning arrives as a list; comparing lists by reference would
    // collapse any two of them into one entry.
    pushMessage({ kind: 'warn', message: [{ key: 'warn.micNotRecorded' }] });
    pushMessage({ kind: 'warn', message: [{ key: 'warn.themNotRecorded' }] });
    assert.equal(get(messages).length, 2);
  });

  test('counts unread only while the log is closed', () => {
    pushMessage({ message: 'a' });
    assert.equal(get(messagesUnread), 1);

    markMessagesRead();
    assert.equal(get(messagesUnread), 0);

    pushMessage({ message: 'b' });
    assert.equal(get(messagesUnread), 1);

    messagesOpen.set(true);
    pushMessage({ message: 'c' });
    assert.equal(get(messagesUnread), 1, 'an open log is already read');
    messagesOpen.set(false);
  });

  test('caps the log at the message limit', () => {
    for (let i = 0; i < MESSAGE_LIMIT + 10; i += 1) {
      pushMessage({ message: `entry-${i}` });
    }
    assert.equal(get(messages).length, MESSAGE_LIMIT);
    assert.equal(get(messages)[0].message, `entry-${MESSAGE_LIMIT + 9}`);
  });

  test('clear empties the log and the badge', () => {
    pushMessage({ message: 'a' });
    pushMessage({ message: 'b' });
    clearMessages();
    assert.deepEqual(get(messages), []);
    assert.equal(get(messagesUnread), 0);
  });
});

describe('showToast funnel', () => {
  test('errors and warnings reach the log', () => {
    showToast({ key: 'error.saveFailed' }, 'error');
    showToast({ key: 'warn.weakSignal' }, 'warn');
    assert.deepEqual(
      get(messages).map((entry) => entry.kind),
      ['warn', 'error'],
    );
  });

  test('info and ok toasts stay transient', () => {
    showToast({ key: 'update.availableToast' }, 'info');
    showToast({ key: 'history.deleted' }, 'ok');
    assert.equal(get(messages).length, 0);
  });

  test('a toast can carry a jump target', () => {
    showToast({ key: 'warn.micNotRecorded' }, 'warn', { view: 'transcript' });
    assert.deepEqual(get(messages)[0].target, { view: 'transcript' });
  });
});

describe('stage 4: clearing the durable log asks first', () => {
  test('Clear runs through the themed confirm before clearMessages', async () => {
    const src = await import('node:fs').then((fs) => fs.readFileSync(new URL('../src/components/MessagesDialog.svelte', import.meta.url), 'utf8'));
    assert.match(src, /import \{ confirmDialog \} from '\.\.\/lib\/confirm\.js';/);
    assert.match(src, /onClear/);
    assert.match(src, /if \(confirmed\) clearMessages\(\);/);
    assert.doesNotMatch(src, /on:click=\{clearMessages\}/, 'no direct one-click wipe');
  });
});

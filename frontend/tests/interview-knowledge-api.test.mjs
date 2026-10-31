import { test } from 'node:test';
import assert from 'node:assert/strict';
import { get } from 'svelte/store';
import { setupPywebviewMock } from './helpers.mjs';

const native = setupPywebviewMock();
const bridge = await import('../src/lib/bridge.js');
const { settings } = await import('../src/lib/store.js');

test('knowledge calls preserve Unicode paths, empty clearing and complete native reports', async () => {
  const calls = [];
  const result = { ok: true, dir: 'D:\\Знания Interview', report: { status: 'ok', entries: [{ path: 'cv.md' }] } };
  native.set_interview_knowledge_dir = async (...args) => { calls.push(['set', ...args]); return result; };
  native.check_interview_knowledge = async (...args) => { calls.push(['check', ...args]); return result; };
  native.choose_interview_knowledge_dir = async (...args) => { calls.push(['choose', ...args]); return result; };
  assert.equal(await bridge.setInterviewKnowledgeDir(result.dir), result);
  await bridge.setInterviewKnowledgeDir('');
  assert.equal(await bridge.checkInterviewKnowledge(), result);
  assert.equal(await bridge.chooseInterviewKnowledgeDir(), result);
  assert.deepEqual(calls, [['set', result.dir], ['set', ''], ['check'], ['choose']]);
});

test('failed save and cancelled picker leave the settings store authoritative', async () => {
  settings.set({ interview_knowledge_dir: 'saved folder' });
  const failure = { ok: false, error: { key: 'warn.settingsSaveFailed', params: {} } };
  const cancelled = { ok: true, cancelled: true, dir: 'saved folder', report: null };
  native.set_interview_knowledge_dir = async () => failure;
  native.choose_interview_knowledge_dir = async () => cancelled;
  assert.equal(await bridge.setInterviewKnowledgeDir('unsaved'), failure);
  assert.equal(await bridge.chooseInterviewKnowledgeDir(), cancelled);
  assert.deepEqual(get(settings), { interview_knowledge_dir: 'saved folder' });
});

test('native bridge rejection reaches the caller so the UI can release its busy state', async () => {
  native.check_interview_knowledge = async () => { throw new Error('Bridge unavailable'); };
  await assert.rejects(bridge.checkInterviewKnowledge(), /Bridge unavailable/);
});

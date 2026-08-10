import { test, describe } from 'node:test';
import assert from 'node:assert/strict';
import { get } from 'svelte/store';
import { setupPywebviewMock } from './helpers.mjs';

setupPywebviewMock();

const {
  transcriptionProgress, analysisProgress, questionProgress, status,
  transcriptionStage, liveState, recordingElapsed, currentMeeting,
} = await import('../src/lib/store.js');
const { applyEvent } = await import('../src/lib/bridge.js');

describe('transcriptionProgress', () => {
  test('progress event sets the [done, total] bar values', () => {
    applyEvent({ kind: 'progress', payload: [3, 10] });
    assert.deepEqual(
      get(transcriptionProgress), [3, 10],
      'progress event must set transcriptionProgress to [done, total]',
    );
  });

  test('transcription_state running resets the bar', () => {
    applyEvent({ kind: 'progress', payload: [3, 10] });
    applyEvent({ kind: 'transcription_state', payload: 'running' });
    assert.deepEqual(
      get(transcriptionProgress), [0, 0],
      'transcription_state running must reset the bar',
    );
  });

  test('transcription_state running clears the previous capture timer', () => {
    recordingElapsed.set(187);
    applyEvent({ kind: 'transcription_state', payload: 'running' });
    assert.equal(
      get(recordingElapsed), 0,
      're-transcription must not display the previous capture duration',
    );
    applyEvent({ kind: 'transcription_state', payload: 'idle' });
  });

  test('final done metadata updates the loaded meeting duration', () => {
    currentMeeting.set({ stem: 'meeting', duration: 187, saved_at: 'old' });
    applyEvent({
      kind: 'done',
      payload: [
        'meeting',
        [{ start: 0, speaker: 'me', text: 'new' }],
        'call',
        { draft: false, finalizing: false, duration: 42.5 },
      ],
    });
    assert.deepEqual(get(currentMeeting), {
      stem: 'meeting', duration: 42.5, saved_at: 'old',
    });
    currentMeeting.set(null);
  });

  test('transcription_state idle resets the bar', () => {
    applyEvent({ kind: 'progress', payload: [10, 10] });
    applyEvent({ kind: 'transcription_state', payload: 'idle' });
    assert.deepEqual(
      get(transcriptionProgress), [0, 0],
      'transcription_state idle must reset the bar',
    );
  });
});

describe('transcriptionStage', () => {
  test('transcription_stage events drive the coarse phase store', () => {
    applyEvent({ kind: 'progress', payload: [3, 10] });
    applyEvent({ kind: 'transcription_stage', payload: 'loading_model' });
    assert.equal(get(transcriptionStage), 'loading_model');
    assert.deepEqual(get(transcriptionProgress), [0, 0]);
    assert.deepEqual(get(status), {
      key: 'status.transcribing', params: {}, indeterminate: true,
    });
    applyEvent({ kind: 'transcription_stage', payload: 'diarizing' });
    assert.equal(get(transcriptionStage), 'diarizing');
    assert.deepEqual(get(status), {
      key: 'status.diarizing', params: {}, indeterminate: true,
    });
  });

  test('starting a transcription resets the stage to transcribing', () => {
    applyEvent({ kind: 'transcription_stage', payload: 'loading_model' });
    applyEvent({ kind: 'transcription_state', payload: 'running' });
    assert.equal(get(transcriptionStage), 'transcribing');
    // Restore a quiet idle workspace so sibling tests see a clean state
    // (the diarizing stage above also published a titlebar status line).
    applyEvent({ kind: 'transcription_state', payload: 'idle' });
    status.set('');
  });
});

describe('liveState', () => {
  test('live_state events drive the drawer phase store', () => {
    applyEvent({ kind: 'live_state', payload: 'processing' });
    assert.equal(get(liveState).phase, 'processing');
    assert.ok(get(liveState).at > 0, 'the phase transition must be timestamped');
    applyEvent({ kind: 'live_state', payload: 'streaming' });
    assert.equal(get(liveState).phase, 'streaming');
  });

  test('starting a recording resets the phase to streaming', () => {
    applyEvent({ kind: 'live_state', payload: 'processing' });
    applyEvent({ kind: 'state', payload: 'recording' });
    assert.equal(get(liveState).phase, 'streaming');
    applyEvent({ kind: 'state', payload: 'idle' });
  });
});

describe('analysis/question background progress', () => {
  test('analysis_progress stores the pair and sets a percent titlebar status', () => {
    applyEvent({ kind: 'analysis_progress', payload: [3, 10] });
    assert.deepEqual(get(analysisProgress), [3, 10]);
    assert.deepEqual(get(status), {
      key: 'status.analyzingProgress',
      params: { percent: 30 },
    });
  });

  test('question_progress stores the pair and sets a percent titlebar status', () => {
    applyEvent({ kind: 'question_progress', payload: [7, 20] });
    assert.deepEqual(get(questionProgress), [7, 20]);
    assert.deepEqual(get(status), {
      key: 'status.searchingAnswerProgress',
      params: { percent: 35 },
    });
  });

  test('background progress never fights the recording status', () => {
    applyEvent({ kind: 'state', payload: 'recording' });
    status.set('Recording…');
    applyEvent({ kind: 'analysis_progress', payload: [3, 10] });
    assert.equal(get(status), 'Recording…', 'recording status must survive analysis progress');
    applyEvent({ kind: 'state', payload: 'idle' });
  });

  test('background progress never fights an active transcription', () => {
    applyEvent({ kind: 'transcription_state', payload: 'running' });
    status.set('Transcribing…');
    applyEvent({ kind: 'question_progress', payload: [1, 4] });
    assert.equal(get(status), 'Transcribing…', 'transcription status must survive question progress');
    applyEvent({ kind: 'transcription_state', payload: 'idle' });
  });

  test('a single-request analysis shows an indeterminate state, not a stuck 0%', () => {
    // Short transcripts are one request (total 1); a percent would sit at 0%
    // for the whole model call, then jump to 100. The label is marked
    // indeterminate instead so the titlebar pulses and the sidebar shimmers.
    applyEvent({ kind: 'analysis_progress', payload: [0, 1] });
    assert.deepEqual(get(status), {
      key: 'status.analyzing',
      params: {},
      indeterminate: true,
    });
    applyEvent({ kind: 'question_progress', payload: [0, 1] });
    assert.deepEqual(get(status), {
      key: 'status.searchingAnswer',
      params: {},
      indeterminate: true,
    });
  });

  test('an unknown total yields the indeterminate label, not a crash', () => {
    applyEvent({ kind: 'analysis_progress', payload: [0, 0] });
    assert.deepEqual(get(status), {
      key: 'status.analyzing',
      params: {},
      indeterminate: true,
    });
  });

  test('a multi-request analysis shows a real percent, not indeterminate', () => {
    applyEvent({ kind: 'analysis_progress', payload: [1, 4] });
    assert.deepEqual(get(status), {
      key: 'status.analyzingProgress',
      params: { percent: 25 },
    });
  });
});

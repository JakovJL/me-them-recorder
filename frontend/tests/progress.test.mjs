import { test, describe, beforeEach, afterEach } from 'node:test';
import assert from 'node:assert/strict';
import { get } from 'svelte/store';
import { setupPywebviewMock } from './helpers.mjs';

setupPywebviewMock();

const {
  transcriptionProgress, analysisProgress, questionProgress, status,
  transcriptionStage, transcriptionState: transcriptionState_store, liveState,
  recordingElapsed, currentMeeting, displayDuration,
  liveLag, liveLagKnown, messages, clearMessages,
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

  test('transcription_state running preserves the frozen capture timer', () => {
    recordingElapsed.set(187);
    applyEvent({ kind: 'transcription_state', payload: 'running' });
    assert.equal(
      get(recordingElapsed), 187,
      'a re-transcription must not reset the frozen capture timer',
    );
    applyEvent({ kind: 'transcription_state', payload: 'idle' });
    recordingElapsed.set(0);
  });

  test('displayDuration reports the open meeting over the capture timer', () => {
    recordingElapsed.set(187);
    currentMeeting.set(null);
    assert.equal(
      get(displayDuration), 187,
      'with no meeting open the capture timer is the displayed duration',
    );
    currentMeeting.set({ stem: 'meeting', duration: 42.5 });
    assert.equal(
      get(displayDuration), 42.5,
      'an open meeting reports its own duration, not the stale capture timer',
    );
    currentMeeting.set(null);
    recordingElapsed.set(0);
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
    applyEvent({ kind: 'transcription_stage', payload: 'diarizing' });
    assert.equal(get(transcriptionStage), 'diarizing');
  });

  test('transcription progress never publishes a titlebar status line', () => {
    // The right sidebar stage card owns transcription progress end to end;
    // the titlebar must not duplicate it (single-progress rule).
    status.set('');
    applyEvent({ kind: 'transcription_state', payload: 'running' });
    applyEvent({ kind: 'transcription_stage', payload: 'transcribing' });
    applyEvent({ kind: 'progress', payload: [500, 2000] });
    assert.deepEqual(get(transcriptionProgress), [500, 2000]);
    assert.equal(get(transcriptionStage), 'transcribing');
    assert.equal(get(transcriptionState_store), 'running');
    assert.deepEqual(get(status), '', 'no transcription status may reach the titlebar');
    applyEvent({ kind: 'transcription_state', payload: 'idle' });
  });

  test('starting a transcription resets the stage to transcribing', () => {
    applyEvent({ kind: 'transcription_stage', payload: 'loading_model' });
    applyEvent({ kind: 'transcription_state', payload: 'running' });
    assert.equal(get(transcriptionStage), 'transcribing');
    // Restore a quiet idle workspace so sibling tests see a clean state.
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

describe('liveLag', () => {
  // The warn path shows a toast, which schedules a 4-second removal timer the
  // assertions do not need; park it so the suite does not hold the process.
  // The lag stores are module-level, so reset them too and keep the cases
  // order-independent.
  let originalSetTimeout;
  beforeEach(() => {
    originalSetTimeout = globalThis.setTimeout;
    globalThis.setTimeout = () => 0;
    liveLag.set(0);
    liveLagKnown.set(false);
  });
  afterEach(() => {
    globalThis.setTimeout = originalSetTimeout;
  });

  test('live_lag feeds the drawer lag store', () => {
    applyEvent({ kind: 'live_lag', payload: 12.5 });
    assert.equal(get(liveLag), 12.5);
  });

  test('a reading marks the lag as measured for this recording', () => {
    // The chunked worker never sends live_lag, so the drawer needs to know the
    // difference between "caught up" and "not measured".
    assert.equal(get(liveLagKnown), false);
    applyEvent({ kind: 'live_lag', payload: 0 });
    assert.equal(get(liveLagKnown), true);
  });

  test('a negative or garbage payload never reads as caught up twice', () => {
    applyEvent({ kind: 'live_lag', payload: -3 });
    assert.equal(get(liveLag), 0);
    applyEvent({ kind: 'live_lag', payload: null });
    assert.equal(get(liveLag), 0);
  });

  test('starting a recording clears the previous lag', () => {
    applyEvent({ kind: 'live_lag', payload: 30 });
    applyEvent({ kind: 'state', payload: 'recording' });
    assert.equal(get(liveLag), 0);
    assert.equal(get(liveLagKnown), false);
    applyEvent({ kind: 'state', payload: 'idle' });
  });

  test('a large lag warns once per recording and reaches the message log', () => {
    clearMessages();
    applyEvent({ kind: 'state', payload: 'recording' });
    applyEvent({ kind: 'live_lag', payload: 15 });
    applyEvent({ kind: 'live_lag', payload: 40 });

    const warnings = get(messages).filter((m) => m.message?.key === 'live.behindHint');
    assert.equal(warnings.length, 1, 'a persistent condition must not spam the log');
    assert.equal(warnings[0].message.params.seconds, 15);
    applyEvent({ kind: 'state', payload: 'idle' });

    applyEvent({ kind: 'state', payload: 'recording' });
    applyEvent({ kind: 'live_lag', payload: 20 });
    assert.equal(
      get(messages).filter((m) => m.message?.key === 'live.behindHint').length,
      2,
      'the next recording reports its own lag',
    );
    applyEvent({ kind: 'state', payload: 'idle' });
    clearMessages();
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

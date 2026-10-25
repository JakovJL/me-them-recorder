<script>
  import { onDestroy, onMount } from 'svelte';
  import { get } from 'svelte/store';
  import { level, channelHealth, recState, displayDuration, transcriptionState, transcriptionStage, transcriptionProgress, liveActive, modelDownload, settings, importChoice, batchChoice, batch, roomMaxSpeakers, guideState, interviewSession, recordingContext, recordingContextBusy, hasWav, hasTranscript } from '../lib/store.js';
  import { call, showToast } from '../lib/bridge.js';
  import { start, stop, retrySave, pause, transcribe, transcribeFiles, transcribeImportedFile, transcribeImportedBatch, cancelBatch } from '../lib/recorder.js';
  import { recordingReadout } from '../lib/format.js';
  import { Loader2, Pause, Square, Play, FileAudio, Files, Check, X, RotateCcw, Upload } from 'lucide-svelte';
  import LivePanel from './LivePanel.svelte';
  import InterviewSetup from './InterviewSetup.svelte';
  import InterviewPanel from './InterviewPanel.svelte';
  import KnownNameInput from './KnownNameInput.svelte';
  import { interviewVisible } from '../lib/interview.js';
  import Dropdown from './Dropdown.svelte';
  import Expandable from './Expandable.svelte';
  import { t, msg } from '../lib/i18n.svelte.js';
  import { modelDownloadRelevant } from '../lib/local-models.js';
  import { motionReduced } from '../lib/motion.js';
  import TranscriptionProgress from './TranscriptionProgress.svelte';
  import { transcriptionSession, batchTranscriptionSession, postTranscriptionRunning } from '../lib/transcription-presentation.js';

  $: recording = $recState === 'recording';
  $: paused = $recState === 'paused';
  $: saving = $recState === 'saving';
  $: saveError = $recState === 'save_error';
  // Capture is only "live" while recording (or paused mid-recording). After
  // Stop the backend publishes one frozen channel-health snapshot and stops
  // emitting levels, so showing the meters/ring any longer would look like the
  // recording is still running (the final transcription can take a while).
  $: capturing = recording || paused;
  // Under reduced motion the loop parks while idle; capture must wake it.
  $: if (capturing) wakeDial();
  $: if (!tapeVisible) wakeDial();
  $: levelPct = capturing ? Math.min(1, $level) : 0;
  $: live = $liveActive;
  // Interview answer panel: visible whenever the scenario owns something to
  // show (a live/paused session, a job, history, or an error) — independent
  // of the ordinary live Q&A drawer, which the panel never replaces.
  $: showInterview = interviewVisible($interviewSession);
  // The explicit bridge state keeps progress/error/ready UI independent from
  // localized status-message wording.
  $: transcribing = $transcriptionState === 'running';
  // A download/prewarm only blocks recording when it is relevant to the
  // selected engine/mode, so Groq/Call can start while a local model warms.
  $: modelPreparing = modelDownloadRelevant($modelDownload, $settings);
  // The transport is lit red only while actually capturing (or the brief
  // saving moment after Stop). Model prewarm and the post-stop final pass
  // are busy, not recording: they keep the dark standby lens with a spinner.
  // ``transcribing`` is also true during live recording, so both derived
  // states explicitly exclude recording/paused.
  $: preparing = modelPreparing && !recording && !paused && !saveError;
  $: processing = postTranscriptionRunning($transcriptionState, $recState);
  $: currentBatchJob = $batch.state === 'running' && $batch.current !== null
    ? $batch.jobs[$batch.current] : null;
  $: tapeVisible = processing || !!currentBatchJob;
  $: idle = !recording && !paused && !saving && !saveError && !transcribing && !modelPreparing
    && $batch.state !== 'running';
  // Prewarm is the no-progress half of model preparation (weights being
  // loaded into memory); a download has real progress and keeps the plain
  // spinner. Prewarm gets the "Spark": the lens filament breathes while an
  // ember index orbits the dial, and a one-shot ignition fires the moment
  // the model is ready (see the Spark section below).
  $: prewarming = modelPreparing && $modelDownload?.state === 'prewarming';

  // Pending meeting context sits next to the transport, where it is filled
  // in right before Record. It is an independent draft for the next capture:
  // an open saved meeting no longer takes these fields over (BUG-053), and
  // the workspace header keeps editing its own meeting. The form stays
  // visible through capture so metadata can follow the live call.
  $: showMeetingFields = (capturing || idle) && !tapeVisible;
  $: showThemField = $settings.mode === 'call' || $settings.mode === 'interview';
  // A source recording without a transcript (no final pass ran, or it was
  // cancelled) keeps its one action on the recorder.
  $: wavReady = idle && $hasWav && !$hasTranscript && !['running', 'error'].includes($transcriptionState);
  function transcribeSource() {
    if ($batch.state !== 'running') transcribe();
  }
  // The Interview mode owns the scenario and its preparation card; plain
  // Call/Room/Online recordings never show the card or open a session.
  $: showInterviewSetup = $settings.mode === 'interview';

  // Imported-audio flow: after the native picker returns, an inline card shows
  // the chosen filename and, when speaker diarization is available, a "split
  // speakers" toggle. ``importSplit`` is local card state reset each time a
  // new file is picked; the default mirrors the most common case (split).
  let importSplit = true;
  let importMaxSpeakers = null;
  const speakerLimits = Array.from({ length: 9 }, (_, index) => index + 2);
  $: speakerOptions = [
    { value: null, label: $t('diarization.auto') },
    ...speakerLimits.map((count) => ({ value: count, label: $t('diarization.atMost', { count }) })),
  ];
  // The Nemotron engine cannot diarize an import (its replay is a plain
  // single-stream decode), so the split toggle is hidden and the request is
  // always sent without diarization — otherwise the backend's synchronous
  // ``error.nemotronNoDiarization`` refusal would greet a default-on toggle
  // the UI never showed.
  $: nemotronEngine = $settings.engine === 'nemotron';

  async function pickAudioFile() {
    // One button opens the multi-select picker: a single file keeps the exact
    // existing single-card flow, two or more route to the batch card.
    const result = await transcribeFiles();
    if (!result) return;
    importSplit = true;
    importMaxSpeakers = null;
    const files = result.files || [];
    if (files.length > 1) {
      batchChoice.set(result);
    } else if (files.length === 1) {
      importChoice.set({
        path: files[0].path,
        name: files[0].name,
        diarization_available: result.diarization_available,
      });
    }
  }

  function cancelImport() {
    importChoice.set(null);
  }

  function cancelBatchChoice() {
    batchChoice.set(null);
  }

  // The dial button's one handler: stop/retry/start with an explicit mouse
  // origin (a bare `start` here would receive the click event as the origin).
  function onRecordClick() {
    if (recording || paused) stop('mouse');
    else if (saveError) retrySave();
    else start('mouse');
  }

  // Tooltip mirrors the aria-label and, while idle, advertises the configured
  // global start hotkey in display form ("Alt+R"). Hover-only, so the stage
  // stays text-free.
  function fmtBindingDisplay(binding) {
    return String(binding || '').trim()
      .split('+')
      .map((part) => (part ? part.charAt(0).toUpperCase() + part.slice(1) : part))
      .join('+');
  }
  $: recordTitle = $t(recording || paused ? 'rightbar.stop' : saveError ? 'recorder.retry' : 'recorder.ariaRecord')
    + (idle && $settings.global_hotkey_start ? ` · ${fmtBindingDisplay($settings.global_hotkey_start)}` : '');

  // One-shot hand-off: when the first-run guide finishes it sets
  // ``handoffPending``; the moment the transport is idle, greet the real
  // screen — the same lens-click + dial ignition flash the prewarm ends with
  // (skipped under reduced motion, like every decorative wave) and a toast
  // naming the configured global start hotkey. The latch fires exactly once,
  // so a later remount or a view switch cannot replay the greeting.
  let handoffPulseDone = false;
  $: if ($guideState.handoffPending && !handoffPulseDone && idle) {
    handoffPulseDone = true;
    guideState.update((s) => ({ ...s, handoffPending: false }));
    const startKey = String($settings.global_hotkey_start || '').trim();
    showToast($t('guide.handoff', { key: startKey ? ' · ' + startKey.toUpperCase() : '' }), 'info');
    if (!reducedMotion) {
      ignite = true;
      igniteStart = performance.now();
    }
  }

  async function startBatchTranscription() {
    const choice = get(batchChoice);
    if (!choice) return;
    const withDiarization = choice.diarization_available && !nemotronEngine ? importSplit : false;
    // The optimistic ``batch=running`` snapshot + rollback lives in the
    // ``transcribeImportedBatch`` wrapper, so the batch panel appears
    // immediately while a synchronous rejection restores the idle section.
    await transcribeImportedBatch(
      choice.files.map((f) => f.path),
      withDiarization,
      withDiarization ? importMaxSpeakers : null,
    );
  }

  async function openBatchResult(stem) {
    const r = await call('load_meeting', stem);
    if (!r.ok) showToast(r.error, 'error');
  }

  function dismissBatch() {
    batch.set({
      state: 'idle', total: 0, done: 0, failed: 0, cancelled: 0,
      current: null, current_name: '', jobs: [],
    });
    batchChoice.set(null);
  }

  // Overall completion for the batch progress bar (done+failed+cancelled).
  $: batchCompleted = $batch.total ? $batch.done + $batch.failed + $batch.cancelled : 0;
  $: batchPercent = $batch.total
    ? Math.min(100, Math.round((batchCompleted / $batch.total) * 100))
    : 0;
  // "File N of M" position: completed + the one currently running.
  $: batchPosition = $batch.total
    ? Math.min($batch.total, batchCompleted + ($batch.state === 'running' ? 1 : 0))
    : 0;

  async function startImportTranscription() {
    const choice = get(importChoice);
    if (!choice) return;
    const withDiarization = choice.diarization_available && !nemotronEngine ? importSplit : false;
    importChoice.set(null);
    // The optimistic ``transcription_state=running`` + rollback lives in the
    // ``transcribeImportedFile`` wrapper (mirroring ``stop``), so the idle
    // section collapses immediately while a synchronous rejection restores it.
    await transcribeImportedFile(
      choice.path,
      withDiarization,
      withDiarization ? importMaxSpeakers : null,
    );
  }

  function stateLabel(channel, translate, translateMessage) {
    if (!channel) return '';
    if (channel.state === 'missing') return translate('recorder.noData');
    if (channel.state === 'silent') return translate('recorder.weakSignal');
    return translateMessage(channel.message);
  }

  // --- Peak hold ----------------------------------------------------------
  // Tracks the loudest observed level per channel and slowly decays so the
  // user sees both the live level and the recent crest. Pure local UI state;
  // the bridge keeps emitting the live level as before.
  //
  // Reactive blocks only ever RAISE the peak; decay happens exclusively in a
  // setInterval. Writing the decay inside a `$:` block would re-trigger the
  // block on every assignment and collapse the peak to the live level within
  // a single tick.
  let peakMe = 0;
  let peakThem = 0;
  let peakDecayTimer = null;

  $: if ($channelHealth?.me) {
    const live = $channelHealth.me.level || 0;
    if (live > peakMe) peakMe = live;
    ensurePeakDecay();
  }
  $: if ($channelHealth?.them) {
    const live = $channelHealth.them.level || 0;
    if (live > peakThem) peakThem = live;
    ensurePeakDecay();
  }

  function ensurePeakDecay() {
    if (peakDecayTimer) return;
    peakDecayTimer = setInterval(() => {
      const liveMe = $channelHealth?.me?.level || 0;
      const liveThem = $channelHealth?.them?.level || 0;
      // Only decay; never raise — raising is the reactive block's job.
      if (peakMe > liveMe) peakMe = Math.max(liveMe, peakMe - 0.05);
      if (peakThem > liveThem) peakThem = Math.max(liveThem, peakThem - 0.05);
      if (peakMe <= liveMe && peakThem <= liveThem && peakDecayTimer) {
        clearInterval(peakDecayTimer);
        peakDecayTimer = null;
      }
    }, 100);
  }

  onMount(() => {
    if (typeof matchMedia === 'function') {
      motionMql = matchMedia('(prefers-reduced-motion: reduce)');
      motionMql.addEventListener('change', syncMotion);
    }
    unsubMotion = settings.subscribe(syncMotion);
    syncMotion();
    // Seed the ring so it never flashes a full circle before the first frame
    // (stroke-dashoffset defaults to 0), then let the rAF loop own it.
    if (lvlFgEl) lvlFgEl.style.strokeDashoffset = String(339.29 * (1 - levelPct));
    wakeDial();
  });

  onDestroy(() => {
    if (peakDecayTimer) clearInterval(peakDecayTimer);
    unsubMotion?.();
    motionMql?.removeEventListener('change', syncMotion);
    if (dialRaf) { cancelAnimationFrame(dialRaf); dialRaf = 0; }
  });

  // --- Console VU meters --------------------------------------------------
  // Segmented LED arrays, bottom-up on the vertical strips, left-to-right on
  // the live mini meters. Zones encode the signal honestly: green healthy,
  // amber weak, red hot/missing — the classic VU banding.
  const VU_SEGMENTS = 22;
  const VU_GREEN = Math.floor(VU_SEGMENTS * 0.64);    // 14
  const VU_AMBER = Math.floor(VU_SEGMENTS * 0.85);    // 18
  const MINI_SEGMENTS = 12;
  const MINI_GREEN = Math.floor(MINI_SEGMENTS * 0.6); // 7
  const MINI_AMBER = Math.floor(MINI_SEGMENTS * 0.85); // 10
  const vuSegments = Array.from({ length: VU_SEGMENTS });
  const miniSegments = Array.from({ length: MINI_SEGMENTS });
  function litCount(level, total) {
    if (!level || level <= 0) return 0;
    return Math.max(1, Math.min(total, Math.ceil(level * total)));
  }

  // --- Tape-transport capstan (recording arc) -------------------------------
  // A thin arc sweeps the bezel while capture is live, like tape passing a
  // capstan. It slows to a crawl in silence (no signal, no hurry — honest)
  // and freezes while paused. Both the capstan reel and the level ring are
  // driven by the rAF loop below from one smoothed level, so the arcs glide
  // instead of stepping with each raw meter tick.

  // --- Mechanical latch -----------------------------------------------------
  // Start/Stop trigger a one-shot two-phase press: a deep dip → a snap with a
  // pronounced overshoot (latch-in), and a release when capture closes
  // (latch-out). On top of that, the lens physically sinks under the pointer
  // on every press (``pressed``), so the control reads as a real switch even
  // before the recording state arrives. Latch classes are cleared on
  // animationend so the same direction can re-trigger on the next transition.
  let latchDir = null;
  let pressed = false;
  let prevRecState = null;
  $: if (prevRecState !== $recState) {
    const from = prevRecState;
    prevRecState = $recState;
    if ($recState === 'recording' && from !== 'recording') latchDir = 'in';
    else if (from === 'recording' && $recState !== 'recording') latchDir = 'out';
  }
  function onLatchEnd(event) {
    if (event.animationName === 'latch-in' || event.animationName === 'latch-out') {
      latchDir = null;
    } else if (event.animationName === 'ignite-lens') {
      ignite = false;
    }
  }
  function onPressStart() {
    if (!recording && !paused && (saving || transcribing || modelPreparing)) return;
    pressed = true;
  }
  function onPressEnd() {
    pressed = false;
  }

  // --- Engraved dial ticks --------------------------------------------------
  // 60 short lines inside the level ring so the transport reads as a machined
  // bezel rather than a plain circle. Static decoration, level-independent.
  const TICK_COUNT = 60;
  const tickLines = Array.from({ length: TICK_COUNT }, (_, i) => {
    const angle = (i / TICK_COUNT) * Math.PI * 2;
    const cos = Math.cos(angle);
    const sin = Math.sin(angle);
    return {
      x1: 60 + cos * 47, y1: 60 + sin * 47,
      x2: 60 + cos * 52.5, y2: 60 + sin * 52.5,
    };
  });

  // --- Warm-up neon (the engraved ticks themselves) --------------------------
  // The 60 engraved ticks are the "fibers". While the pointer (or keyboard
  // focus) stays on the lens, the warm-up grows and the ticks wake in a
  // growing arc: the first tick starts blinking immediately, then the next
  // neighbour joins every second, and so on around the dial until after
  // TICK_FULL_SECONDS every one of the 60 ticks blinks. Each awake tick is a
  // sharp neon square wave — fully saturated amber, hard on/off — and the lit
  // band sweeps around the ring (TICK_BAND_WIDTH ticks wide), so a bright
  // wave visibly runs through the awake arc. Leaving the lens decays the
  // warm-up (3× faster than it accumulates), shrinking the arc back. Pure
  // decoration; disabled under prefers-reduced-motion.
  const TICK_FULL_SECONDS = 60;        // hover time until all 60 ticks blink
  const TICK_DECAY_RATE = 3;           // decay is 3× faster than accumulation
  const TICK_WAVE_TICKS_PER_SEC = 20;  // marquee: the lit band advances 20 ticks/s (full lap ≈ 3 s)
  const TICK_BAND_WIDTH = 18;          // ≈ 1/3 of the dial lit at once (neon duty)
  let tickEls = [];
  let warmup = 0; // 0..1 — the whole ring blinking at 1
  // Per-tick display state: 0 = asleep (neutral engraving), 1 = awake but in
  // the dark half of the wave, 2 = awake and lit. Styles are written only on
  // transitions, so the running wave costs a handful of writes per frame.
  const tickStates = new Array(TICK_COUNT).fill(0);
  function updateTicks(t) {
    const awake = warmup > 0 ? Math.max(1, Math.ceil(warmup * TICK_COUNT)) : 0;
    const bandStart = Math.floor(t * TICK_WAVE_TICKS_PER_SEC) % TICK_COUNT;
    for (let i = 0; i < TICK_COUNT; i++) {
      const el = tickEls[i];
      if (!el) continue;
      const state = i < awake
        ? (((i - bandStart + TICK_COUNT) % TICK_COUNT) < TICK_BAND_WIDTH ? 2 : 1)
        : 0;
      if (state === tickStates[i]) continue;
      tickStates[i] = state;
      if (state === 0) {
        el.style.opacity = '';
        el.style.stroke = '';
        el.style.filter = '';
      } else if (state === 1) {
        el.style.opacity = '0.1';
        el.style.stroke = 'var(--accent-ink)';
        el.style.filter = '';
      } else {
        el.style.opacity = '1';
        el.style.stroke = 'var(--accent-ink)';
        el.style.filter = 'drop-shadow(0 0 3px rgba(var(--accent-rgb), 0.9))';
      }
    }
  }

  // --- Spark: prewarm filament + ignition ----------------------------------
  // While a local model prewarms there is no progress to report — the
  // backend only publishes the state — so the lens carries the wait: the
  // standby dot becomes a breathing filament (dim ember → warm glow, ~6 s
  // period) and a single ember index orbits the 60 dial ticks (~3 s per
  // lap) with a short comet tail. The instant prewarm ends, a one-shot
  // ignition fires: the lens clicks into place (dip → overshoot → settle)
  // while a bright band sweeps the dial once and the filament flares.
  // Purely decorative — the real status stays in the stage panel — and the
  // motion is skipped under prefers-reduced-motion.
  const PREWARM_TICKS_PER_SEC = 20; // ember orbit: one lap ≈ 3 s
  const PREWARM_TRAIL_TICKS = 22;   // phosphor trail length behind the index
  const IGNITION_SECONDS = 0.7;     // one-shot completion wave duration
  const IGNITE_BAND = 8;            // tight bright band during the sweep
  const IGNITE_SWEEP_FRAC = 0.6;    // timeline fraction spent sweeping the dial
  const IGNITE_FLARE_HOLD = 0.3;    // flare phase held at full brightness
  let ignite = false;               // lens click + dot flare (CSS one-shot)
  let igniteStart = 0;              // rAF timestamp of the wave (0 = none)
  let wasPrewarming = false;
  $: if (prewarming !== wasPrewarming) {
    const started = prewarming;
    wasPrewarming = prewarming;
    if (started) {
      // A fresh warm-up cancels any leftover ignition wave.
      ignite = false;
      igniteStart = 0;
    } else if (igniteStart === 0) {
      // The lens click is pure decoration: under prefers-reduced-motion it is
      // skipped entirely (no lingering class, no wave).
      ignite = !reducedMotion;
      igniteStart = reducedMotion ? 0 : performance.now();
    }
  }
  // Stage-wide "spark": true while warming and through the ignition moment,
  // so the outer capstan idle-sweep and the bezel flash share the state.
  $: sparking = prewarming || ignite;

  // --- Seconds hand: the dial as a timepiece while recording --------------
  // The 60 engraved ticks are a real seconds scale: while capturing, the
  // head advances one tick per second (a full revolution is exactly one
  // minute) and drags a short phosphor afterglow behind it, in record red.
  // Driven directly by displayDuration — the same store that feeds the
  // readout — so the hand and the timecode can never disagree, and a pause
  // freezes both mid-fade. The head ticks once per second; the previous
  // second's tick fades out as the current second runs, keeping the
  // direction readable. The hover warm-up and the decorative dial spin
  // rest while the ring is the clock.

  // One bright index orbits the dial with a short comet tail, like a pilot
  // light circling a machined bezel while the engine warms. The orbit is
  // computed in tick space, so the ring must not rotate underneath it (the
  // rAF loop freezes the dial spin while the spark is running). Styles are
  // written only on transitions, mirroring updateTicks.
  function updatePrewarmTicks(t) {
    // The index glides with a gentle breathing on its position (±2.5 ticks
    // over an 8 s cycle) so the orbit never reads robotic, and it drags a
    // long phosphor trail behind it — a quadratic afterglow that wraps
    // around the dial like a CRT. Opacity is quantized so ticks that did
    // not change are not rewritten. The position is wrapped to the dial
    // before the trail is computed (phase grows unboundedly with time).
    const phase = t * PREWARM_TICKS_PER_SEC + 2.5 * Math.sin((t / 8) * Math.PI * 2);
    const wrapped = phase % TICK_COUNT;
    for (let i = 0; i < TICK_COUNT; i++) {
      let behind = wrapped - i;
      if (behind < 0) behind += TICK_COUNT;
      let key;
      let opacity = '';
      let filter = '';
      if (behind < PREWARM_TRAIL_TICKS) {
        const decay = 1 - behind / PREWARM_TRAIL_TICKS;
        // The head is the only full-bright tick: the trail starts dim and
        // falls off fast, so the comet reads as one spark with an afterglow
        // — never as two bright dots running a tick apart.
        const q = behind < 1
          ? 1
          : Math.round((0.06 + 0.55 * decay * decay) * 12) / 12;
        key = 't' + q;
        opacity = String(q);
        filter = q > 0.8 ? 'drop-shadow(0 0 4px rgba(var(--accent-rgb), 0.95))' : '';
      } else {
        key = 't0';
      }
      if (key === tickStates[i]) continue;
      tickStates[i] = key;
      const el = tickEls[i];
      if (!el) continue;
      if (key === 't0') {
        el.style.opacity = '';
        el.style.stroke = '';
        el.style.filter = '';
      } else {
        el.style.opacity = opacity;
        el.style.stroke = 'var(--accent-ink)';
        el.style.filter = filter;
      }
    }
  }

  // One-shot completion wave: the whole ring wakes dim and a bright band
  // sweeps once around the dial, then everything falls back to the neutral
  // engraving as the lens settles into idle breathing.
  function updateIgnitionTicks(progress) {
    for (let i = 0; i < TICK_COUNT; i++) {
      let key;
      let opacity = '';
      let filter = '';
      if (progress < IGNITE_SWEEP_FRAC) {
        // Phase 1: a tight bright band streaks once around the dial while
        // the rest of the ring stays dim-awake — energy building up.
        const bandStart = Math.floor((progress / IGNITE_SWEEP_FRAC) * TICK_COUNT);
        const ahead = (i - bandStart + TICK_COUNT) % TICK_COUNT; // 0 = band head
        const lit = ahead < IGNITE_BAND;
        key = lit ? 'i2' : 'i1';
        opacity = lit ? '1' : '0.15';
        filter = lit ? 'drop-shadow(0 0 5px rgba(var(--accent-rgb), 0.95))' : '';
      } else {
        // Phase 2: the engine catches — the whole ring flares to full
        // brightness, holds a beat, then fades back to the neutral
        // engraving as the lens settles into idle breathing.
        const flare = (progress - IGNITE_SWEEP_FRAC) / (1 - IGNITE_SWEEP_FRAC);
        let o = flare < IGNITE_FLARE_HOLD
          ? 1
          : Math.max(0, 1 - (flare - IGNITE_FLARE_HOLD) / (1 - IGNITE_FLARE_HOLD));
        const q = Math.round(o * 10) / 10;
        key = 'i3' + q;
        if (q > 0) {
          opacity = String(q);
          filter = q >= 0.9
            ? 'drop-shadow(0 0 5px rgba(var(--accent-rgb), 0.95))'
            : q > 0.4 ? 'drop-shadow(0 0 3px rgba(var(--accent-rgb), 0.5))' : '';
        }
      }
      if (key === tickStates[i]) continue;
      tickStates[i] = key;
      const el = tickEls[i];
      if (!el) continue;
      if (opacity === '') {
        el.style.opacity = '';
        el.style.stroke = '';
        el.style.filter = '';
      } else {
        el.style.opacity = opacity;
        el.style.stroke = 'var(--accent-ink)';
        el.style.filter = filter;
      }
    }
  }

  // The seconds hand: the head ticks once per second (record red — the
  // machine is live), with the previous second's tick fading out as a
  // phosphor echo and a dim second echo behind it. Quantized writes, same
  // discipline as the spark trail. Purely store-driven, so it stays in
  // lockstep with the readout by construction.
  function updateSecondsTicks() {
    const elapsed = Math.max(0, $displayDuration || 0);
    const whole = Math.floor(elapsed);
    const frac = elapsed - whole; // 0..1 through the current second
    const head = whole % TICK_COUNT;
    for (let i = 0; i < TICK_COUNT; i++) {
      const age = (head - i + TICK_COUNT) % TICK_COUNT; // 0 = the head
      let key;
      let opacity = '';
      let filter = '';
      if (age === 0) {
        key = 's1';
        opacity = '1';
        filter = 'drop-shadow(0 0 3px rgba(var(--record-rgb), 0.8))';
      } else if (age === 1) {
        const q = Math.round((1 - frac) * 8) / 8;
        key = 's2' + q;
        if (q > 0) {
          opacity = String(q);
          filter = q > 0.6 ? 'drop-shadow(0 0 2px rgba(var(--record-rgb), 0.5))' : '';
        }
      } else if (age === 2) {
        const q = Math.round((1 - frac) * 0.4 * 8) / 8;
        key = 's3' + q;
        if (q > 0) opacity = String(q);
      } else {
        key = 's0';
      }
      if (key === tickStates[i]) continue;
      tickStates[i] = key;
      const el = tickEls[i];
      if (!el) continue;
      if (opacity === '') {
        el.style.opacity = '';
        el.style.stroke = '';
        el.style.filter = '';
      } else {
        el.style.opacity = opacity;
        el.style.stroke = 'var(--record-color)';
        el.style.filter = filter;
      }
    }
  }

  // --- Rotating dial + smoothed meters (rAF machinery) ----------------------
  // One rAF loop owns every eased motion on the transport:
  //  • the tick ring stays perfectly still until the pointer enters the
  //    button, then spools up smoothly (exponential velocity approach,
  //    frame-rate independent, clamped dt) and spins down with inertia;
  //  • the level ring and the capstan reel both follow one low-pass-filtered
  //    level, so the arcs glide instead of stepping with each raw meter tick;
  //  • the capstan reel's angular speed eases toward a level-driven target
  //    (loud ≈ fast, silent ≈ near-still, paused → frozen).
  // The decorative rotations (ticks, capstan) are skipped under
  // prefers-reduced-motion; the level ring is essential feedback and always
  // follows the signal.
  let dialTickGroup;
  let lvlFgEl;
  let capFgEl;
  let dialHovered = false;
  let dialAngle = 0;
  let dialSpeed = 0;
  let dialLastT = null;
  let dialRaf = 0;
  const DIAL_SPIN_SPEED = 360 / 4;    // deg/s → one revolution ≈ 4 s at full spin
  const DIAL_ACCEL_TAU = 1.0;         // seconds; ~95% of full speed after ~3 s of hover
  const DIAL_DECEL_TAU = 1.35;        // seconds; full stop after ~10 s of spin-down
  const LEVEL_TAU = 0.18;             // seconds; low-pass for the level arcs
  const CAP_BASE_SPEED = 34;          // deg/s at silence (≈ 10.6 s per turn)
  const CAP_RANGE_SPEED = 191;        // deg/s added at full signal (≈ 1.6 s per turn)
  const CAP_IDLE_SPEED = 26;          // deg/s warm-standby sweep during a spark (≈ 14 s per turn)
  const CAP_TAU = 0.4;                // seconds; reel accelerates/decelerates naturally
  // Reactive reduced-motion signal: the OS ``prefers-reduced-motion`` media
  // query OR the app setting (Settings → Appearance → Animations). Either one
  // disables decorative motion. ``matchMedia`` may be absent in tests.
  let reducedMotion = false;
  let motionMql = null;
  let unsubMotion = null;
  function syncMotion() {
    const was = reducedMotion;
    reducedMotion = motionReduced(
      get(settings).animations,
      Boolean(motionMql?.matches),
    );
    // Re-enabling animations while idle must restart the parked loop.
    if (was && !reducedMotion) wakeDial();
  }
  function wakeDial() {
    if (dialRaf || tapeVisible) return;
    dialLastT = null;
    dialRaf = requestAnimationFrame(dialFrame);
  }
  // Smoothed level shared by the level ring and the capstan reel.
  let ringPct = 0;
  let capAngle = 0;
  let capSpeed = 0;

  function dialFrame(now) {
    if (dialLastT === null) dialLastT = now;
    const dt = Math.min(0.05, (now - dialLastT) / 1000);
    dialLastT = now;
    // Low-pass the level: fast enough to feel live, slow enough to kill the
    // stepwise jitter of the ~10 Hz bridge ticks.
    ringPct += (levelPct - ringPct) * (1 - Math.exp(-dt / LEVEL_TAU));
    if (lvlFgEl) {
      const offset = String(339.29 * (1 - ringPct));
      if (lvlFgEl.style.strokeDashoffset !== offset) lvlFgEl.style.strokeDashoffset = offset;
    }
    if (!reducedMotion) {
      // Busy modes own the dial: while recording the ring is the seconds
      // hand, and during a spark the ember orbit/ignition wave are computed
      // in tick space — so in both, the ring must not rotate beneath them
      // and the hover warm-up must rest.
      const busy = recording || paused || sparking;
      const hover = busy ? false : dialHovered;
      // Warm-up: attention on the lens accumulates blinking fibers.
      warmup = busy ? 0 : Math.max(0, Math.min(1, warmup + (
        hover ? dt / TICK_FULL_SECONDS : -dt * TICK_DECAY_RATE / TICK_FULL_SECONDS
      )));
      // Tick ring: asymmetric spool-up on hover, inertial spin-down on leave.
      const target = hover ? DIAL_SPIN_SPEED : 0;
      const tau = hover ? DIAL_ACCEL_TAU : DIAL_DECEL_TAU;
      dialSpeed += (target - dialSpeed) * (1 - Math.exp(-dt / tau));
      // Snap to a true standstill once the residual creep is imperceptible.
      if (!hover && Math.abs(dialSpeed) < 0.05) dialSpeed = 0;
      dialAngle = (dialAngle + dialSpeed * dt) % 360;
      if (dialTickGroup) dialTickGroup.style.transform = `rotate(${dialAngle}deg)`;
      // Capstan reel: the speed eases toward its level-driven target, so the
      // arc never jumps — it spools up and down like a real tape transport.
      // During a spark the reel idles at a slow warm-standby sweep instead of
      // standing dead still; recording takes over with the level-driven
      // speed, and the spark's end lets it wind down.
      const capTarget = capturing && !paused
        ? CAP_BASE_SPEED + CAP_RANGE_SPEED * ringPct
        : sparking ? CAP_IDLE_SPEED : 0;
      capSpeed += (capTarget - capSpeed) * (1 - Math.exp(-dt / CAP_TAU));
      if (Math.abs(capSpeed) < 0.05) capSpeed = 0;
      capAngle = (capAngle + capSpeed * dt) % 360;
      if (capFgEl) capFgEl.style.transform = `rotate(${capAngle}deg)`;
      if (recording || paused) {
        updateSecondsTicks();
      } else if (prewarming) {
        updatePrewarmTicks(now / 1000);
      } else if (igniteStart > 0) {
        const progress = (now - igniteStart) / 1000 / IGNITION_SECONDS;
        if (progress >= 1) {
          igniteStart = 0;
          // Clear the class here as well as on animationend: the wave and the
          // CSS lens click share the same duration, so a missed event (frozen
          // tab, reduced compositor) still settles deterministically.
          ignite = false;
          // Let the neutral pass settle the dial back to the engraving (or
          // resume the hover warm-up) once the wave completes.
          updateTicks(now / 1000);
        } else {
          updateIgnitionTicks(progress);
        }
      } else {
        updateTicks(now / 1000);
      }
    }
    // Park the loop when there is nothing essential to draw: with decorative
    // motion disabled (the reduced-motion signal), the only remaining job of
    // this loop is the live level ring, which matters only while capturing.
    // Idle → zero frames. Capture start or re-enabling animations wakes it.
    if (tapeVisible || (reducedMotion && !capturing)) {
      dialRaf = 0;
    } else {
      dialRaf = requestAnimationFrame(dialFrame);
    }
  }
</script>

<div class="recorder-shell">
<section class="recorder" class:live={live && !tapeVisible}>
  <!-- Screen-reader view heading: each view owns an h2 (history and the
       meeting workspace render their own), so heading navigation covers the
       recorder too without adding visible chrome. -->
  <h2 class="sr-only">{$t('recorder.ariaRecord')}</h2>
  {#if processing && $transcriptionSession}
    <TranscriptionProgress session={$transcriptionSession} stage={$transcriptionStage} progress={$transcriptionProgress} />
  {:else if currentBatchJob && $batchTranscriptionSession}
    <TranscriptionProgress
      session={$batchTranscriptionSession}
      progress={currentBatchJob.progress || [0, 0]}
      title={$batch.current_name || currentBatchJob.name}
      cancellable={false}
    />
  {/if}
  {#if !tapeVisible}
  <div class="topbar">
  <div class="recbar">
  <div class="console">
    {#if !live && capturing && $channelHealth.me}
      <div class="vu-strip me" class:silent={$channelHealth.me.state === 'silent'} class:missing={$channelHealth.me.state === 'missing'}>
        <span class="vu-silk silkscreen">ME</span>
        <div
          class="vu-track"
          role="meter"
          aria-label={$t('recorder.mic')}
          aria-valuemin="0"
          aria-valuemax="1"
          aria-valuenow={$channelHealth.me.level || 0}
        >
          {#each vuSegments as _, i}
            <span
              class="seg"
              class:on={i < litCount($channelHealth.me.level, VU_SEGMENTS)}
              class:zone-green={i < VU_GREEN}
              class:zone-amber={i >= VU_GREEN && i < VU_AMBER}
              class:zone-red={i >= VU_AMBER}
            ></span>
          {/each}
          <span class="peak" style={`bottom: ${peakMe * 100}%`} aria-hidden="true"></span>
        </div>
        <span class="vu-state">{stateLabel($channelHealth.me, $t, $msg)}</span>
      </div>
    {/if}

    <div class="stage" class:igniting={ignite}>
      <svg class="level" viewBox="0 0 120 120">
        <g class="tick-ring" bind:this={dialTickGroup}>
          {#each tickLines as tick, i}
            <line class="tick" x1={tick.x1} y1={tick.y1} x2={tick.x2} y2={tick.y2} bind:this={tickEls[i]} />
          {/each}
        </g>
        <circle class="lvl-bg" cx="60" cy="60" r="54" />
        <circle
          class="lvl-fg"
          bind:this={lvlFgEl}
          cx="60" cy="60" r="54"
          stroke-dasharray="339.29"
        />
      </svg>

      <svg
        class="capstan"
        class:active={capturing}
        class:spark={sparking}
        viewBox="0 0 150 150"
        aria-hidden="true"
      >
        <circle class="cap-bg" cx="75" cy="75" r="68" />
        <circle
          class="cap-fg"
          bind:this={capFgEl}
          cx="75" cy="75" r="68"
        />
      </svg>

      <button
        class="record"
        class:recording
        class:idle
        class:preparing
        class:processing
        class:save-error={saveError}
        class:pressed
        class:ignite
        class:latch-in={latchDir === 'in'}
        class:latch-out={latchDir === 'out'}
        on:pointerenter={() => (dialHovered = true)}
        on:pointerleave={() => (dialHovered = false)}
        on:focus={() => (dialHovered = true)}
        on:blur={() => (dialHovered = false)}
        on:pointerdown={onPressStart}
        on:pointerup={onPressEnd}
        on:pointerleave={onPressEnd}
        on:animationend={onLatchEnd}
        disabled={!recording && !paused && !saveError && (saving || transcribing || modelPreparing)}
        on:click={onRecordClick}
        title={recordTitle}
        aria-label={$t(recording || paused ? 'rightbar.stop' : saveError ? 'recorder.retry' : 'recorder.ariaRecord')}
      >
        {#if recording || paused}<Square size={40} color="#fff" />
        {:else if saveError}<RotateCcw size={38} />
        {:else if prewarming}<span class="dot"></span>
        {:else if saving || modelPreparing || transcribing}<Loader2 class="spin" size={38} />
        {:else}<span class="dot"></span>{/if}
      </button>
    </div>

    {#if !live && capturing && $channelHealth.mode === 'call' && $channelHealth.them}
      <div class="vu-strip them" class:silent={$channelHealth.them.state === 'silent'} class:missing={$channelHealth.them.state === 'missing'}>
        <span class="vu-silk silkscreen">THEM</span>
        <div
          class="vu-track"
          role="meter"
          aria-label={$t('recorder.systemSound')}
          aria-valuemin="0"
          aria-valuemax="1"
          aria-valuenow={$channelHealth.them.level || 0}
        >
          {#each vuSegments as _, i}
            <span
              class="seg"
              class:on={i < litCount($channelHealth.them.level, VU_SEGMENTS)}
              class:zone-green={i < VU_GREEN}
              class:zone-amber={i >= VU_GREEN && i < VU_AMBER}
              class:zone-red={i >= VU_AMBER}
            ></span>
          {/each}
          <span class="peak" style={`bottom: ${peakThem * 100}%`} aria-hidden="true"></span>
        </div>
        <span class="vu-state">{stateLabel($channelHealth.them, $t, $msg)}</span>
      </div>
    {/if}
    {#if !live && capturing && $channelHealth.me && !$channelHealth.them}
      <!-- Room/online-room captures have a single mic channel: the lone ME
           strip would push the transport off-center, so mirror it with an
           invisible twin on the right to keep the button dead-center. -->
      <div class="vu-strip vu-balance" aria-hidden="true"></div>
    {/if}
  </div>

  <div class="timer">{recordingReadout($displayDuration, capturing)}</div>

  {#if saveError}
    <div class="save-recovery" role="alert">
      <span>{$t('status.saveError')}</span>
      <button type="button" on:click={retrySave}>
        <RotateCcw size={15} />{$t('recorder.retry')}
      </button>
    </div>
  {/if}

  {#if recording || paused}
    <div class="transport">
      <button
        class="transport-pause"
        class:resume={paused}
        on:click={pause}
        aria-label={$t(paused ? 'rightbar.resume' : 'rightbar.pause')}
      >
        {#if paused}<Play size={16} />{:else}<Pause size={16} />{/if}
        {$t(paused ? 'rightbar.resume' : 'rightbar.pause')}
      </button>
    </div>
  {/if}
  </div>

  {#if live && capturing}
    <div class="live-channels">
      {#if $channelHealth.me}
        <div class="mini-channel">
          <span class="mini-label silkscreen me">ME</span>
          <div class="mini-meter">
            {#each miniSegments as _, i}
              <span
                class="seg"
                class:on={i < litCount($channelHealth.me.level, MINI_SEGMENTS)}
                class:zone-green={i < MINI_GREEN}
                class:zone-amber={i >= MINI_GREEN && i < MINI_AMBER}
                class:zone-red={i >= MINI_AMBER}
              ></span>
            {/each}
            <span class="peak" style={`left: ${peakMe * 100}%`} aria-hidden="true"></span>
          </div>
        </div>
      {/if}
      {#if $channelHealth.mode === 'call' && $channelHealth.them}
        <div class="mini-channel">
          <span class="mini-label silkscreen them">THEM</span>
          <div class="mini-meter">
            {#each miniSegments as _, i}
              <span
                class="seg"
                class:on={i < litCount($channelHealth.them.level, MINI_SEGMENTS)}
                class:zone-green={i < MINI_GREEN}
                class:zone-amber={i >= MINI_GREEN && i < MINI_AMBER}
                class:zone-red={i >= MINI_AMBER}
              ></span>
            {/each}
            <span class="peak" style={`left: ${peakThem * 100}%`} aria-hidden="true"></span>
          </div>
        </div>
      {/if}
    </div>
  {/if}
  {#if showMeetingFields}
    <div class="meeting-context" class:compact={live && capturing}>
      <span class="meeting-context-label">{$t($recordingContext.phase === 'recording' ? 'recorder.currentMeeting' : 'recorder.nextMeeting')}</span>
      <div class="meeting-fields">
        <input
          class="input text-input meeting-input focus-halo"
          bind:value={$recordingContext.meeting_title}
          placeholder={$t('recorder.titlePlaceholder')}
          aria-label={$t('recorder.titlePlaceholder')}
          maxlength="120"
          disabled={$recordingContextBusy || !$recordingContext.initialized}
        />
        {#if showThemField}
          <!-- Known interlocutors drop down on focus: one click fills a name
               the user already talked to. -->
          <div class="meeting-input them">
            <KnownNameInput
              id="recorder-them"
              inputClass="input text-input focus-halo"
              bind:value={$recordingContext.them_name}
              placeholder={$t('recorder.themNamePlaceholder')}
              ariaLabel={$t('recorder.themNamePlaceholder')}
              maxlength={60}
              disabled={$recordingContextBusy || !$recordingContext.initialized}
            />
          </div>
        {/if}
      </div>
    </div>
  {/if}
  </div>

  {/if}
  {#if idle || $batch.state !== 'idle'}
    {#if idle}
    {#if wavReady}
      <div class="source-ready notice accent" role="status">
        <FileAudio size={16} aria-hidden="true" />
        <span>{$t('rightbar.wavReady')}</span>
        <button class="btn btn-primary btn-sm" type="button" on:click={transcribeSource} disabled={$batch.state === 'running'}>
          {$t('rightbar.transcribe')}
        </button>
      </div>
    {/if}
    {#if showInterviewSetup}<InterviewSetup />{/if}
    {#if ['room', 'online'].includes($settings.mode) && !$importChoice}
      <label class="hint speaker-limit">
        <span>{$t('diarization.maxSpeakers')}</span>
        <Dropdown
          value={$roomMaxSpeakers}
          options={speakerOptions}
          ariaLabel={$t('diarization.maxSpeakers')}
          on:change={(e) => roomMaxSpeakers.set(e.detail)}
        />
        <small>{$t('diarization.limitHint')}</small>
      </label>
    {/if}
    {/if}

    <div class="import-block">
      <Expandable open={!$importChoice && !$batchChoice && $batch.state === 'idle'}>
        <div class="import-pick">
          <button
            class="import-link"
            type="button"
            on:click={pickAudioFile}
            aria-label={$t('recorder.transcribeFileAria')}
            title={$t('recorder.transcribeFile')}
          >
            <Upload size={14} aria-hidden="true" />
            <span>{$t('recorder.transcribeFile')}</span>
          </button>
        </div>
      </Expandable>
      <Expandable open={!!$importChoice}>
        <div class="import-card panel" role="group" aria-label={$t('import.title')}>
          {#if $importChoice}
          <div class="import-head">
            <FileAudio size={16} />
            <strong>{$t('import.title')}</strong>
          </div>
          <p class="import-file panel-well" title={$importChoice.name}>{$t('import.selectedFile', { name: $importChoice.name })}</p>
          {#if $importChoice.diarization_available && !nemotronEngine}
            <label class="import-split check-row multi">
              <input type="checkbox" bind:checked={importSplit} />
              <span>
                <span class="import-split-label">{$t('import.splitSpeakers')}</span>
                <small class="hint">{$t('import.splitHint')}</small>
              </span>
            </label>
            {#if importSplit}
              <label class="hint speaker-limit import-speaker-limit">
                <span>{$t('diarization.maxSpeakers')}</span>
                <Dropdown
                  value={importMaxSpeakers}
                  options={speakerOptions}
                  ariaLabel={$t('diarization.maxSpeakers')}
                  on:change={(e) => (importMaxSpeakers = e.detail)}
                />
                <small>{$t('diarization.limitHint')}</small>
              </label>
            {/if}
          {:else}
            <p class="hint import-nosplit panel-well">{$t('import.noSplitHint')}</p>
          {/if}
          <div class="import-actions">
            <button class="btn btn-ghost import-cancel" type="button" on:click={cancelImport}>
              {$t('import.cancel')}
            </button>
            <button class="btn btn-primary import-go" type="button" on:click={startImportTranscription}>
              {$t('import.transcribe')}
            </button>
          </div>
          {/if}
        </div>
      </Expandable>
      <Expandable open={!!$batchChoice}>
        <div class="import-card panel" role="group" aria-label={$t('batch.title', { count: $batchChoice?.files?.length || 0 })}>
          {#if $batchChoice}
          <div class="import-head">
            <Files size={16} />
            <strong>{$t('batch.title', { count: $batchChoice.files.length })}</strong>
          </div>
          <ul class="batch-list">
            {#each $batchChoice.files as file}
              <li title={file.name}><FileAudio size={14} /><span>{file.name}</span></li>
            {/each}
          </ul>
          {#if $batchChoice.diarization_available && !nemotronEngine}
            <label class="import-split check-row multi">
              <input type="checkbox" bind:checked={importSplit} />
              <span>
                <span class="import-split-label">{$t('import.splitSpeakers')}</span>
                <small class="hint">{$t('import.splitHint')}</small>
              </span>
            </label>
            {#if importSplit}
              <label class="hint speaker-limit import-speaker-limit">
                <span>{$t('diarization.maxSpeakers')}</span>
                <Dropdown
                  value={importMaxSpeakers}
                  options={speakerOptions}
                  ariaLabel={$t('diarization.maxSpeakers')}
                  on:change={(e) => (importMaxSpeakers = e.detail)}
                />
                <small>{$t('diarization.limitHint')}</small>
              </label>
            {/if}
          {:else}
            <p class="hint import-nosplit panel-well">{$t('import.noSplitHint')}</p>
          {/if}
          <div class="import-actions">
            <button class="btn btn-ghost import-cancel" type="button" on:click={cancelBatchChoice}>
              {$t('import.cancel')}
            </button>
            <button class="btn btn-primary import-go" type="button" on:click={startBatchTranscription}>
              {$t('batch.transcribeAll')}
            </button>
          </div>
          {/if}
        </div>
      </Expandable>
      <Expandable open={!$importChoice && !$batchChoice && $batch.state !== 'idle'}>
        <div class="import-card panel" role="group" aria-label={$t('batch.progressTitle')}>
          <div class="import-head">
            {#if $batch.state === 'running'}
              <Loader2 size={16} class="spin" />
              <strong>{$t('batch.transcribing', { name: $batch.current_name })}</strong>
            {:else}
              <Files size={16} />
              <strong>{$t('batch.completeTitle')}</strong>
            {/if}
          </div>
          {#if $batch.state === 'running'}
            <div class="progress" role="progressbar" aria-valuenow={batchPercent} aria-valuemin="0" aria-valuemax="100">
              <div class="progress-fill" style={`width: ${batchPercent}%`}></div>
            </div>
            <p class="hint batch-summary">{$t('batch.progress', { done: batchPosition, total: $batch.total })}</p>
          {:else}
            <p class="hint batch-summary">{$t('batch.complete', { done: $batch.done, failed: $batch.failed })}</p>
          {/if}
          <ul class="batch-list batch-results">
            {#each $batch.jobs as job, i}
              <li class:current={$batch.state === 'running' && $batch.current === i}>
                {#if job.status === 'done'}
                  <Check class="batch-status-ok" size={14} />
                {:else if job.status === 'failed'}
                  <X class="batch-status-bad" size={14} />
                {:else if job.status === 'cancelled'}
                  <X class="batch-status-dim" size={14} />
                {:else}
                  <Loader2 size={14} class="spin" />
                {/if}
                <span class="batch-name" title={job.name} tabindex="0">{job.name}</span>
                {#if job.status === 'running' && job.progress && job.progress[1]}
                  <span class="batch-pct">{Math.round((job.progress[0] / job.progress[1]) * 100)}%</span>
                {:else if job.status === 'done' && job.stem}
                  <button class="btn-link batch-open" type="button" on:click={() => openBatchResult(job.stem)}>
                    {$t('batch.openResult')}
                  </button>
                {:else if job.status === 'failed' && job.error}
                  <span class="batch-error" title={$msg(job.error)}>{$msg(job.error)}</span>
                {/if}
              </li>
            {/each}
          </ul>
          <div class="import-actions">
            {#if $batch.state === 'running'}
              <button class="btn btn-ghost import-cancel" type="button" on:click={cancelBatch}>
                {$t('batch.cancel')}
              </button>
            {:else}
              <button class="btn btn-primary import-go" type="button" on:click={dismissBatch}>
                {$t('batch.dismiss')}
              </button>
            {/if}
          </div>
        </div>
      </Expandable>
    </div>
  {/if}

  <div class="live-row">
    <LivePanel />
  </div>

</section>
{#if showInterview}
  <!-- Interview answers get their own column beside the capture, the one
       place the window grows a right column: the transcript stays readable
       in the centre while suggestions arrive at the side. -->
  <aside class="interview-rail">
    <InterviewPanel />
  </aside>
{/if}
</div>

<style>
  .recorder {
    flex: 1;
    min-height: 0;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: safe center;
    overflow-x: hidden;
    overflow-y: auto;
    padding-block: 14px;
    box-sizing: border-box;
    gap: 18px;
    user-select: none;
    position: relative;
    transition: gap var(--dur-med) ease, padding var(--dur-med) ease, justify-content var(--dur-med) ease;
  }
  /* When the live transcript drawer is open, the centered record UI morphs into
     a compact horizontal status bar at the top (lit transport button + timer +
     two mini meters) so the transcript can use the rest of the panel. The morph
     animates via size/axis transitions; flex-direction reflows to a row. */
  .recorder.live {
    justify-content: flex-start;
    overflow: hidden;
    padding: 14px 0 0;
    gap: 12px;
    container-type: inline-size;
    container-name: recorder;
  }
  /* The capture column and, in the Interview scenario, the answer rail beside
     it. The rail is fixed-width and full-height; each pane keeps its own
     scroller (.live-list, .interview-body), so the row itself never scrolls. */
  .recorder-shell {
    flex: 1;
    min-width: 0;
    min-height: 0;
    display: flex;
  }
  .interview-rail {
    flex: 0 0 320px;
    width: 320px;
    min-height: 0;
    box-sizing: border-box;
    padding: 14px 12px 12px;
    display: flex;
    flex-direction: column;
    border-left: 1px solid var(--border);
    background: var(--panel-bg);
  }
  .interview-rail > :global(.interview) { flex: 1 1 auto; min-height: 0; }
  .live-row {
    display: flex;
    width: 100%;
    min-width: 0;
    min-height: 0;
    flex: 0 1 auto;
  }
  .recorder.live .live-row {
    flex: 1 1 0;
    overflow: hidden;
  }
  .live-row > :global(.live-drawer) {
    min-width: 0;
    min-height: 0;
    margin-top: 0;
    width: 100%;
  }
  .topbar { display: contents; }
  .recorder.live .topbar {
    display: flex;
    flex-direction: row;
    flex-wrap: wrap;
    align-items: center;
    justify-content: center;
    width: 100%;
    gap: 8px 18px;
  }
  .recbar {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 16px;
    transition: gap var(--dur-med) ease;
  }
  .recorder.live .recbar {
    flex-direction: row;
    align-items: center;
    gap: 16px;
  }
  /* The console: the two channel strips flank the transport so the recorder
     literally reads as a two-channel desk. When live, the strips leave and
     the stage alone morphs into the compact transport. */
  .console { display: flex; align-items: center; gap: 26px; }
  .recorder.live .console { gap: 0; }
  /* Compact live transport: every piece of the stage shrinks to a small
     status strip so the row fits above the transcript drawer. Without these
     the 200px stage overflows narrow panels and clips to the left edge. */
  .recorder.live .stage { width: 44px; height: 44px; }
  .recorder.live .level { display: none; }
  /* Live fallback: at 38px the capstan arc cannot read, so the compact
     transport keeps just the lit button (and the mini meters carry signal). */
  .recorder.live .capstan { display: none; }
  .recorder.live .record { width: 38px; height: 38px; }
  .recorder.live .record .dot { width: 12px; height: 12px; }
  .recorder.live .record :global(svg) { width: 18px; height: 18px; }

  /* --- Vertical VU channel strips --------------------------------------- */
  .vu-strip {
    width: 60px;
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 7px;
  }
  .vu-silk { font-size: var(--font-size-caption); }
  .vu-strip.me .vu-silk { color: var(--me-color); }
  .vu-strip.them .vu-silk { color: var(--them-color); }
  .vu-track {
    position: relative;
    width: 14px;
    height: 150px;
    padding: 3px;
    display: flex;
    flex-direction: column-reverse;
    gap: 2px;
    border-radius: 4px;
    border: 1px solid rgba(var(--track-rgb), 0.14);
    background: rgba(var(--track-rgb), 0.07);
  }
  .vu-track .seg {
    flex: 1;
    border-radius: 2px;
    background: rgba(var(--track-rgb), 0.09);
    transition: background 0.1s linear, box-shadow 0.1s linear;
  }
  .vu-track .seg.on.zone-green { background: var(--vu-green); box-shadow: 0 0 5px rgba(87, 201, 141, 0.4); }
  .vu-track .seg.on.zone-amber { background: var(--vu-amber); }
  .vu-track .seg.on.zone-red { background: var(--vu-red); }
  /* Weak signal shifts the whole lit column to amber; no signal to red. */
  .vu-strip.silent .vu-track .seg.on { background: var(--vu-amber); box-shadow: none; }
  .vu-strip.missing .vu-track .seg.on { background: var(--vu-red); box-shadow: none; }
  .vu-track .peak {
    position: absolute;
    left: 1px; right: 1px;
    height: 2px;
    background: var(--text);
    box-shadow: 0 0 5px rgba(var(--accent-rgb), 0.55);
    pointer-events: none;
    transform: translateY(50%);
  }
  .vu-state {
    font-family: var(--font-mono);
    font-size: var(--font-size-micro);
    letter-spacing: 0.04em;
    color: var(--text-dim);
    text-align: center;
    line-height: 1.3;
    max-width: 60px;
  }
  /* Single-channel captures (Room / online-room without a system loopback)
     render only the ME strip; the invisible twin keeps the transport centered
     so the console reads symmetric. Height is irrelevant — centering only
     needs the 60px strip width. */
  .vu-balance { visibility: hidden; }
  .vu-strip.silent .vu-state { color: var(--warning-text); }
  .vu-strip.missing .vu-state { color: var(--danger-text); font-weight: var(--font-weight-semibold); }

  /* Concentric "stage": a fixed square that absolutely centers every child so
     the button, the level ring, and the capstan arc share one center. */
  .stage {
    position: relative;
    width: 200px;
    height: 200px;
    display: flex;
    align-items: center;
    justify-content: center;
    transition: width var(--dur-med) ease, height var(--dur-med) ease;
  }
  /* level ring doubles as the engraved dial bezel; ticks sit just inside it */
  .level { position: absolute; z-index: 1; width: 200px; height: 200px; transform: rotate(-90deg); opacity: 0.5; pointer-events: none; transition: width var(--dur-med) ease, height var(--dur-med) ease; }
  /* The tick ring rotates around the dial center; the angle is driven by the
     rAF loop (slow standby spin, smooth 2× spool-up on hover). */
  .tick-ring {
    transform-box: fill-box;
    transform-origin: center;
  }
  /* Each tick can shimmer: the rAF loop sets stroke/opacity inline per frame
     when the warm-up wakes it, turning the neutral engraving into a breathing
     amber fiber; asleep ticks keep this neutral engraved look. */
  .tick { stroke: rgba(var(--track-rgb), 0.45); stroke-width: 1; }
  .lvl-bg { fill: none; stroke: rgba(var(--track-rgb), 0.18); stroke-width: 6; }
  /* dashoffset is written every rAF frame from the smoothed level, so no CSS
     transition here — one would lag or fight the per-frame update. */
  .lvl-fg { fill: none; stroke: var(--record-color); stroke-width: 6; stroke-linecap: round; }
  /* Capstan arc: a thin red arc sweeps the bezel while capture is live, like
     tape passing a capstan. It is the single motion anchor while recording:
     it slows to a crawl in silence and freezes while paused. The sweep angle
     is driven per rAF frame from the smoothed level (see the dial loop), so
     the arc spools up and down instead of restarting on every meter tick. */
  .capstan {
    position: absolute;
    z-index: 1;
    width: 150px; height: 150px;
    transform: rotate(-90deg);
    opacity: 0;
    pointer-events: none;
    transition: opacity 0.24s ease;
  }
  .capstan.active { opacity: 1; }
  /* Warm standby: while a model prewarms (and through the ignition moment)
     the capstan idles in amber at a slow sweep — the machine is running,
     not dead — before recording takes the arc over in red. */
  .capstan.spark { opacity: 1; }
  .capstan.spark .cap-fg {
    stroke: var(--accent-ink);
    opacity: 0.45;
    filter: drop-shadow(0 0 4px rgba(var(--accent-rgb), 0.35));
  }
  .cap-bg { fill: none; stroke: rgba(var(--track-rgb), 0.14); stroke-width: 5; }
  .cap-fg {
    fill: none;
    stroke: var(--record-color);
    stroke-width: 5;
    stroke-linecap: round;
    stroke-dasharray: 128.2;                 /* 0.30 × 2π×68 */
    transform-box: fill-box;
    transform-origin: center;
    opacity: 0.9;
    filter: drop-shadow(0 0 4px rgba(var(--record-rgb), 0.45));
  }
  .record {
    position: relative;
    z-index: 2;
    width: 120px; height: 120px; border-radius: 50%;
    background: var(--record-color); color: #fff;
    display: flex; align-items: center; justify-content: center;
    box-shadow: 0 0 0 10px rgba(var(--record-rgb), 0.16), 0 0 26px rgba(var(--record-rgb), 0.35);
    transition: width 0.28s ease, height 0.28s ease, transform 0.09s ease-out;
  }
  /* Idle: the lens goes dark with a dim amber standby dot, so flipping to the
     lit red transport at Start reads as a real state change, not a tint. The
     1px ``border`` is the bezel edge; the inset shadow gives the recessed
     lens depth (the faint 10px halo is intentionally gone from idle). */
  .record.idle {
    background: var(--bg-elev-2);
    border: 1px solid var(--border);
    box-shadow: inset 0 2px 8px rgba(0, 0, 0, 0.45);
  }
  .record.idle:hover { border-color: var(--accent-border-mid); }
  /* The standby dot uses accent-ink: physically the same amber in dark mode,
     but a darkened amber that stays visible on the daylight lens. */
  .record.idle .dot { background: var(--accent-ink); opacity: 0.55; box-shadow: 0 0 10px rgba(var(--accent-rgb), 0.5); }
  /* Spinner: white while saving on the hot red transport, accent-ink on the
     standby lens (prewarm / final pass) — the same amber the stage panel uses
     for its busy icons, so the button and the stage speak one language. */
  .record :global(.spin) { color: #fff; }
  .record.preparing :global(.spin), .record.processing :global(.spin) { color: var(--accent-ink); }
  .record.paused { background: var(--pause-color); box-shadow: 0 0 0 10px rgba(232, 163, 61, 0.16), 0 0 26px rgba(232, 163, 61, 0.35); }
  /* Busy but NOT recording: model prewarm and the post-stop final pass keep
     the dark standby lens with a spinner, so red strictly means capturing.
     Disabled is the busy signal here, so the transport must not wash out at
     the global 0.45 disabled opacity. */
  .record.preparing, .record.processing {
    background: var(--bg-elev-2);
    border: 1px solid var(--border);
    box-shadow: inset 0 2px 8px rgba(0, 0, 0, 0.45);
  }
  .record.save-error {
    background: var(--bg-elev-2);
    color: var(--danger-text);
    border: 1px solid var(--danger-border);
    box-shadow: inset 0 2px 8px rgba(0, 0, 0, 0.35), 0 0 18px rgba(var(--record-rgb), 0.18);
  }
  .record:disabled { opacity: 1; }
  /* Daylight adjustments: the hard black inset would read as a dirty vignette
     on the light lens, so soften it and lift the standby dot to full opacity. */
  :global(html[data-theme="light"]) .record.idle .dot { opacity: 1; }
  :global(html[data-theme="light"]) .record.idle,
  :global(html[data-theme="light"]) .record.preparing,
  :global(html[data-theme="light"]) .record.processing {
    box-shadow: inset 0 2px 8px rgba(38, 34, 27, 0.16);
  }
  /* Latch rules come after the idle breathing and the pressed sink so the
     one-shot press wins while both classes are present; animationend clears
     the latch class. The pointer sink uses a fast transform transition; the
     latch animation overrides it while it runs. */
  .record.idle { animation: breathe 2.4s ease-in-out infinite; }
  .record.pressed { transform: scale(0.94); animation: none; }
  .record.latch-in { animation: latch-in 0.34s cubic-bezier(0.2, 0.9, 0.3, 1.25); }
  .record.latch-out { animation: latch-out 0.28s ease-in; }
  /* Ignition: the one-shot moment a prewarm finishes — the lens clicks into
     place (deep dip → overshoot → settle, like the latch but in amber) while
     the filament flares and the dial flashes a wave (rAF-driven, in the
     script). animationend clears the class so the idle breathing resumes.
     Placed after the latch rules and the idle breathing so it wins while it
     runs. */
  .record.ignite { animation: ignite-lens 0.7s cubic-bezier(0.2, 0.9, 0.3, 1.25); }
  .record.ignite .dot { animation: ignite-dot 0.7s ease-out; }
  /* The double-thump: a deep dip, a pronounced overshoot as the engine
     catches (peaking with the full-ring flare), a small spring-back dip,
     then a settle — a real mechanical latch, not a fade. */
  @keyframes ignite-lens {
    0% { transform: scale(1); }
    30% { transform: scale(0.88); box-shadow: 0 0 0 4px rgba(var(--accent-rgb), 0.22), 0 0 10px rgba(var(--accent-rgb), 0.25); }
    55% { transform: scale(1.12); box-shadow: 0 0 0 14px rgba(var(--accent-rgb), 0.3), 0 0 40px rgba(var(--accent-rgb), 0.7); }
    78% { transform: scale(0.96); box-shadow: 0 0 0 8px rgba(var(--accent-rgb), 0.25), 0 0 24px rgba(var(--accent-rgb), 0.5); }
    100% { transform: scale(1); box-shadow: inset 0 2px 8px rgba(0, 0, 0, 0.45); }
  }
  @keyframes ignite-dot {
    0% { opacity: 0.25; transform: scale(0.8); box-shadow: 0 0 6px rgba(var(--accent-rgb), 0.25); }
    50% { opacity: 1; transform: scale(1.3); box-shadow: 0 0 30px rgba(var(--accent-rgb), 1); }
    100% { opacity: 0.55; transform: scale(1); box-shadow: 0 0 10px rgba(var(--accent-rgb), 0.5); }
  }
  /* The bezel flash: the level ring (empty while idle) briefly strokes amber
     at the moment the dial flares, so the ignition reads across the whole
     transport, not just the lens. */
  .stage.igniting .lvl-fg { animation: ring-flash 0.7s ease-out; }
  @keyframes ring-flash {
    0%, 100% { stroke: var(--record-color); filter: none; }
    55% { stroke: var(--accent-ink); filter: drop-shadow(0 0 6px rgba(var(--accent-rgb), 0.8)); }
  }
  .record .dot { width: 26px; height: 26px; border-radius: 50%; background: #fff; }
  /* Prewarm "Spark": the standby dot becomes a warm filament — a dim ember
     that slowly breathes up to a soft glow (~6 s period) while the ember
     index circles the dial. Purely decorative; the stage panel still owns
     the real status. */
  .record.preparing .dot {
    background: var(--accent-ink);
    animation: filament 6s ease-in-out infinite;
  }
  @keyframes filament {
    0%, 100% { opacity: 0.25; transform: scale(0.8); box-shadow: 0 0 6px rgba(var(--accent-rgb), 0.25); }
    50% { opacity: 1; transform: scale(1.05); box-shadow: 0 0 18px rgba(var(--accent-rgb), 0.9); }
  }
  @keyframes breathe {
    0%, 100% { transform: scale(1); }
    50% { transform: scale(1.04); }
  }
  /* The dip sells the mechanical press (glow tightens), the overshoot sells
     the latch engaging (glow flares), then it settles. */
  @keyframes latch-in {
    0% { transform: scale(1); box-shadow: 0 0 0 10px rgba(var(--record-rgb), 0.16), 0 0 26px rgba(var(--record-rgb), 0.35); }
    30% { transform: scale(0.88); box-shadow: 0 0 0 5px rgba(var(--record-rgb), 0.28), 0 0 10px rgba(var(--record-rgb), 0.25); }
    65% { transform: scale(1.09); box-shadow: 0 0 0 13px rgba(var(--record-rgb), 0.22), 0 0 40px rgba(var(--record-rgb), 0.55); }
    100% { transform: scale(1); box-shadow: 0 0 0 10px rgba(var(--record-rgb), 0.16), 0 0 26px rgba(var(--record-rgb), 0.35); }
  }
  @keyframes latch-out {
    0% { transform: scale(1); }
    40% { transform: scale(0.9); box-shadow: 0 0 0 5px rgba(var(--record-rgb), 0.2); }
    100% { transform: scale(1); box-shadow: 0 0 0 10px rgba(var(--record-rgb), 0.16), 0 0 26px rgba(var(--record-rgb), 0.35); }
  }
  /* The timecode is the console's readout: mono, tabular, steady. */
  .timer {
    font-family: var(--font-mono);
    font-size: var(--font-size-display);
    font-weight: var(--font-weight-medium);
    font-variant-numeric: tabular-nums;
    letter-spacing: 0.02em;
    transition: font-size var(--dur-med) ease;
  }
  .recorder.live .timer { font-size: 18px; }
  .save-recovery {
    display: flex;
    align-items: center;
    gap: 12px;
    max-width: min(420px, calc(100% - 32px));
    padding: 10px 12px;
    border: 1px solid color-mix(in srgb, var(--danger-border) 45%, transparent);
    border-radius: var(--radius-md);
    background: color-mix(in srgb, var(--danger-border) 10%, var(--bg-elev-2));
    color: var(--text);
    font-size: var(--font-size-control);
  }
  .save-recovery button {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    flex-shrink: 0;
    padding: 7px 11px;
    border: 1px solid var(--danger-border);
    border-radius: var(--radius-full);
    color: var(--danger-text);
    background: transparent;
    font-weight: var(--font-weight-semibold);
  }
  .save-recovery button:hover { background: color-mix(in srgb, var(--danger-border) 14%, transparent); }

  /* --- Live-mode mini segmented meters ----------------------------------- */
  .live-channels { display: none; flex-direction: row; align-items: center; gap: 16px; }
  .recorder.live .live-channels { display: flex; }
  .mini-channel { display: flex; flex-direction: column; align-items: center; gap: 3px; }
  .mini-label { font-size: var(--font-size-micro); }
  .mini-label.me { color: var(--me-color); }
  .mini-label.them { color: var(--them-color); }
  .mini-meter {
    position: relative;
    width: 92px;
    height: 7px;
    padding: 1px;
    display: flex;
    gap: 2px;
    border-radius: 3px;
    border: 1px solid rgba(var(--track-rgb), 0.14);
    background: rgba(var(--track-rgb), 0.07);
  }
  .mini-meter .seg { flex: 1; border-radius: 2px; background: rgba(var(--track-rgb), 0.09); transition: background 0.1s linear; }
  .mini-meter .seg.on.zone-green { background: var(--vu-green); }
  .mini-meter .seg.on.zone-amber { background: var(--vu-amber); }
  .mini-meter .seg.on.zone-red { background: var(--vu-red); }
  .mini-meter .peak {
    position: absolute;
    top: 1px; bottom: 1px;
    width: 2px;
    background: var(--text);
    box-shadow: 0 0 4px rgba(var(--accent-rgb), 0.5);
    pointer-events: none;
    transform: translateX(-50%);
  }

  .speaker-limit { width: min(480px, 86%); display: flex; flex-direction: column; gap: 5px; text-align: center; }
  .speaker-limit > span { color: var(--text); font-size: var(--font-size-control); font-weight: var(--font-weight-semibold); }
  .speaker-limit small { line-height: 1.35; }
  .import-speaker-limit { width: 100%; text-align: left; }
  /* Pending meeting context under the timer: one shared center-column width
     with the idle stack below it. In the live strip it joins the row as a
     compact pair after the transport. */
  .meeting-context {
    display: flex; flex-direction: column; gap: 5px;
    width: min(480px, 86%);
    margin-inline: auto;
  }
  .meeting-context-label {
    color: var(--text-dim);
    font-size: var(--font-size-caption);
    letter-spacing: var(--tracking-caps, 0.08em);
    text-transform: uppercase;
  }
  .meeting-fields {
    display: flex; gap: 8px;
    width: 100%;
  }
  .meeting-input { flex: 1 1 0; min-width: 0; }
  .meeting-input.them { flex: 0.8 1 0; display: flex; }
  .meeting-input.them :global(.known-name) { flex: 1; }
  .meeting-context.compact { width: auto; flex: 0 1 360px; margin-inline: 0; }
  .source-ready {
    width: min(480px, 86%); box-sizing: border-box; padding: 9px 12px;
    display: flex; align-items: center; gap: 10px;
    font-size: var(--font-size-body);
  }
  .source-ready > span { flex: 1; min-width: 0; }
  /* Importing files is the quiet alternative to recording: a link-weight
     action, not a second call to action competing with the transport. */
  .import-link {
    display: inline-flex; align-items: center; gap: 7px; padding: 4px 8px;
    border: 0; border-radius: var(--radius-sm); background: transparent;
    color: var(--text-dim); font-size: var(--font-size-control);
  }
  .import-link:hover { color: var(--accent-ink); background: var(--hover-quiet); }
  .import-link:active { background: var(--hover-pressed); }
  /* The recorder column is centered with a flex gap, so the pick button and
     the import card live inside a single flex item: a collapsed Expandable
     would otherwise add phantom gap space around itself. The Expandables
     inside swap (pick out, card in) without any inter-gap. */
  .import-block { width: min(480px, 86%); display: flex; flex-direction: column; align-items: center; }
  .import-block :global(.expandable) { width: 100%; }
  .import-pick { width: 100%; display: flex; flex-direction: column; align-items: center; gap: 18px; }
  .import-card {
    width: 100%;
    display: flex; flex-direction: column; gap: 9px;
    padding: 14px;
  }
  .import-head { display: flex; align-items: center; gap: 8px; color: var(--accent-ink); }
  .import-head strong { font-size: var(--font-size-body); font-weight: var(--font-weight-semibold); color: var(--text); }
  .import-file {
    margin: 0; padding: 8px 10px;
    color: var(--text); font-size: var(--font-size-control);
    font-family: var(--font-mono);
    overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  }
  .import-split-label { font-size: var(--font-size-control); color: var(--text); font-weight: var(--font-weight-semibold); }
  .import-nosplit { margin: 0; padding: 8px 10px; }
  .import-actions { display: flex; gap: 8px; justify-content: flex-end; margin-top: 2px; }
  .import-cancel {
    padding: 8px 14px; color: var(--text-dim); font-weight: var(--font-weight-semibold);
  }
  .import-cancel:hover { color: var(--text); border-color: var(--text-dim); }
  .import-cancel:active { background: var(--surface-subtle); }
  .import-go {
    padding: 8px 16px; font-weight: var(--font-weight-semibold);
  }
  .batch-list {
    margin: 0; padding: 0; list-style: none;
    display: flex; flex-direction: column; gap: 4px;
    max-height: 168px; overflow-y: auto;
  }
  .batch-list li {
    display: flex; align-items: center; gap: 8px;
    padding: 5px 9px; border-radius: var(--radius-sm);
    background: var(--bg-elev-2); color: var(--text-dim);
    font-size: var(--font-size-caption); min-width: 0;
  }
  .batch-list li svg { flex-shrink: 0; }
  .batch-list li.current { outline: 1px solid var(--accent); color: var(--text); }
  .batch-list li .batch-name {
    flex: 1; min-width: 0;
    overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
    font-family: var(--font-mono);
  }
  .batch-status-ok { color: var(--success-text); flex-shrink: 0; }
  .batch-status-bad { color: var(--danger-text); flex-shrink: 0; }
  .batch-status-dim { color: var(--text-dim); flex-shrink: 0; }
  .batch-pct { color: var(--accent-ink); font-family: var(--font-mono); font-variant-numeric: tabular-nums; flex-shrink: 0; }
  .batch-open { flex-shrink: 0; }
  .batch-error {
    flex-shrink: 0; max-width: 45%;
    overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
    color: var(--danger-text);
  }
  .batch-summary { margin: 0; text-align: center; }
  .transport { display: flex; gap: 10px; margin-top: 2px; }
  .transport-pause {
    display: inline-flex; align-items: center; gap: 7px;
    padding: 9px 16px; border-radius: var(--radius-full);
    border: 1px solid var(--border); background: var(--bg-elev-2);
    color: var(--text); font-size: var(--font-size-control); font-weight: var(--font-weight-semibold);
  }
  .transport-pause:hover { border-color: var(--accent); }
  .transport-pause:active { background: rgba(var(--accent-rgb), 0.1); }
  .transport-pause.resume { color: var(--pause-color); border-color: rgba(232, 163, 61, 0.4); }
  .recorder.live .transport { margin-left: 6px; }

  @media (prefers-reduced-motion: reduce) {
    .record.idle { animation: none; }
    .record.latch-in, .record.latch-out { animation: none; }
    .record.preparing .dot, .record.ignite, .record.ignite .dot { animation: none; }
    .stage.igniting .lvl-fg { animation: none; }
    .capstan .cap-fg { animation: none; }
  }
</style>

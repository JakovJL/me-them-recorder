<script>
  import { onDestroy } from 'svelte';
  import { Pause, Play } from 'lucide-svelte';
  import { call } from '../lib/bridge.js';
  import { hasWav, currentMeeting, transcript, analysis, workspaceSplit, settings, themName } from '../lib/store.js';
  import {
    formatPlaybackTime, seekRequest, audioAvailable, playbackPosition, playbackPlaying, momentHover,
  } from '../lib/audio.js';
  import { analysisPins, chapterAt, chapterBands, meetingSpan, speakerLanes } from '../lib/meeting-map.js';
  import { segmentAt } from '../lib/transcript-turns.js';
  import { participationColor } from '../lib/talktime.js';
  import { speakerLabel, speakerNumber } from '../lib/speaker.js';
  import { goToTranscript } from '../lib/meeting.js';
  import { _hhmmss } from '../lib/format.js';
  import { t } from '../lib/i18n.svelte.js';

  let tracks = [];
  let audioMe = null;
  let audioThem = null;
  let current = 0;
  let duration = 0;
  let playing = false;
  let scrubbing = false;
  let pendingSeek = null;
  let handledSeek = null;
  let loadedKey = null;
  $: playbackPlaying.set(playing);

  // --- Meeting map ---------------------------------------------------------
  // The transport is also the meeting's map: who spoke when (one lane per
  // voice), the analysis chapters, the decision and task pins, and a hover
  // preview of what was said at that moment. It works without source audio
  // too: a click then opens that moment in the transcript.
  let map;
  let mapWidth = 0;
  let hoverX = null;
  let hoverWidth = 0;
  let dragging = false;
  $: span = meetingSpan($transcript, duration || $currentMeeting?.duration || 0);
  $: lanes = speakerLanes($transcript, span);
  $: bands = chapterBands($analysis?.chapters, span);
  $: pins = analysisPins($analysis, span);
  $: showMap = span > 0 && $transcript.length > 0;
  $: playedFraction = span > 0 && tracks.length ? Math.max(0, Math.min(1, current / span)) : 0;
  $: hoverSeconds = hoverX === null || !hoverWidth ? null : Math.max(0, Math.min(span, (hoverX / hoverWidth) * span));
  $: hoverPin = hoverSeconds === null ? null : nearestPin(hoverX, pins);
  $: hoverBand = hoverSeconds === null ? null : chapterAt(bands, hoverSeconds);
  $: hoverIndex = hoverSeconds === null ? -1 : segmentAt($transcript, hoverSeconds, 4);
  $: hoverSegment = hoverIndex >= 0 ? $transcript[hoverIndex] : null;
  $: currentBand = chapterAt(bands, tracks.length ? current : -1);
  $: markFraction = Number.isFinite($momentHover) && span > 0 ? Math.max(0, Math.min(1, $momentHover / span)) : null;
  $: valueText = formatPlaybackTime(tracks.length ? current : 0) + (currentBand ? ` · ${currentBand.title}` : '');

  function laneColor(lane) {
    if (lane.key === 'more') return 'var(--text-dim)';
    return participationColor(
      { speakerId: lane.segment.speaker_id, role: lane.segment.speaker },
      { me: 'var(--me-color)', them: 'var(--them-color)' },
    );
  }

  function voiceName(segment) {
    const number = speakerNumber(segment?.speaker_id);
    const detected = number ? $t('transcript.defaultSpeaker', { number }) : '';
    return speakerLabel(segment, $settings.me_name, $themName, detected);
  }

  function nearestPin(x, list) {
    if (!hoverWidth) return null;
    let best = null;
    let distance = 7;
    for (const pin of list) {
      const delta = Math.abs(pin.left * hoverWidth - x);
      if (delta <= distance) { best = pin; distance = delta; }
    }
    return best;
  }

  function quote(text, max = 140) {
    const value = String(text || '').trim();
    return value.length > max ? `${value.slice(0, max).trimEnd()}…` : value;
  }

  function secondsAt(event) {
    const rect = map.getBoundingClientRect();
    hoverWidth = rect.width;
    const x = Math.max(0, Math.min(rect.width, event.clientX - rect.left));
    return { x, seconds: rect.width ? (x / rect.width) * span : 0 };
  }

  function onMapMove(event) {
    const { x, seconds } = secondsAt(event);
    hoverX = x;
    if (dragging && tracks.length) scrubTo(seconds);
  }

  function onMapLeave() {
    if (!dragging) hoverX = null;
  }

  function onMapDown(event) {
    if (event.button !== 0) return;
    const { x, seconds } = secondsAt(event);
    hoverX = x;
    const pin = nearestPin(x, pins);
    const target = pin ? pin.start : seconds;
    if (!tracks.length) {
      goToTranscript({ timestamp: _hhmmss(target) });
      return;
    }
    dragging = true;
    scrubbing = true;
    map.setPointerCapture?.(event.pointerId);
    scrubTo(target);
  }

  function onMapUp(event) {
    if (!dragging) return;
    dragging = false;
    scrubbing = false;
    map.releasePointerCapture?.(event.pointerId);
    // Paused: show the words at the new spot. Playing: the transcript already
    // follows the sound on its own.
    if (!playing && $workspaceSplit) goToTranscript({ timestamp: _hhmmss(current) });
    const rect = map.getBoundingClientRect();
    const outside = event.clientX < rect.left || event.clientX > rect.right
      || event.clientY < rect.top || event.clientY > rect.bottom;
    if (outside) hoverX = null;
  }

  function scrubTo(seconds) {
    const at = Math.max(0, Math.min(duration || span, seconds));
    current = at;
    playbackPosition.set(at);
    seekAll(at);
  }

  function onMapKey(event) {
    const step = event.shiftKey ? 30 : 5;
    const moves = {
      ArrowLeft: -step, ArrowDown: -step, ArrowRight: step, ArrowUp: step, PageDown: -60, PageUp: 60,
    };
    let target = null;
    if (event.key in moves) target = current + moves[event.key];
    else if (event.key === 'Home') target = 0;
    else if (event.key === 'End') target = duration || span;
    else if (event.key === ' ' || event.key === 'Enter') {
      event.preventDefault();
      if (tracks.length) toggle();
      return;
    }
    if (target === null) return;
    event.preventDefault();
    if (tracks.length) scrubTo(target);
    else goToTranscript({ timestamp: _hhmmss(Math.max(0, Math.min(span, target))) });
  }

  // Live audio elements only: after a track-count change Svelte may leave a
  // detached reference behind, and playing that would restart the old file.
  function elements() {
    return [audioMe, audioThem].filter((element) => element && element.isConnected);
  }

  // The loaded meeting and the audio-presence flag together decide which
  // tracks to show: a fresh Stop, opening another meeting, or losing the
  // source audio each produce a new key here.
  $: nextKey = $hasWav ? ($currentMeeting?.stem || '') : null;
  $: if (nextKey !== loadedKey) {
    loadedKey = nextKey;
    if (nextKey === null) reset();
    else loadTracks();
  }

  async function loadTracks() {
    const key = loadedKey;
    let next = [];
    try {
      const result = await call('get_meeting_audio');
      next = result?.ok ? (result.tracks || []) : [];
    } catch {
      next = [];
    }
    // A newer meeting/state won while the bridge call was in flight.
    if (key !== loadedKey) return;
    // The same meeting re-published its audio (e.g. a fresh Stop followed by
    // its `done` event): keep the live elements and their playback state —
    // resetting here would zero the clock while the audio keeps playing.
    const unchanged = next.length === tracks.length
      && next.every((track, index) => track.url === tracks[index].url);
    if (unchanged) return;
    reset();
    tracks = next;
    audioAvailable.set(tracks.length > 0);
    playbackPosition.set(tracks.length > 0 ? 0 : null);
  }

  function reset() {
    elements().forEach((element) => element.pause());
    tracks = [];
    current = 0;
    duration = 0;
    playing = false;
    scrubbing = false;
    pendingSeek = null;
    audioAvailable.set(false);
    playbackPosition.set(null);
  }

  // Every source track shares one timeline origin, so seek and play apply to
  // all of them together (Call records me and them in parallel).
  function seekAll(seconds) {
    for (const element of elements()) {
      try {
        element.currentTime = Math.min(seconds, element.duration || seconds);
      } catch {
        // Metadata is not ready yet; onMeta re-applies the pending seek.
      }
    }
  }

  async function playAll(from = null) {
    const els = elements();
    if (!els.length) return;
    if (els.some((element) => element.readyState < 1)) {
      pendingSeek = from ?? current;
      return;
    }
    const restart = from === null && (
      els.every((element) => element.ended)
      || (duration > 0 && current >= duration - 0.05)
    );
    const at = restart ? 0 : (from ?? current);
    current = at;
    playbackPosition.set(at);
    seekAll(at);
    await Promise.all(els.map((element) => element.play().catch(() => {})));
    playing = true;
  }

  function toggle() {
    if (playing) {
      elements().forEach((element) => element.pause());
      playing = false;
    } else {
      playAll();
    }
  }

  // A timestamp double-click (or any future caller) asks for a fresh seek.
  $: if ($seekRequest && $seekRequest !== handledSeek) {
    handledSeek = $seekRequest;
    current = $seekRequest.seconds;
    playbackPosition.set(current);
    playAll($seekRequest.seconds);
  }

  function onMeta() {
    const els = elements();
    duration = els.reduce(
      (longest, element) => Math.max(longest, element.duration || 0),
      0,
    );
    if (pendingSeek !== null && els.every((element) => element.readyState >= 1)) {
      const at = pendingSeek;
      pendingSeek = null;
      playAll(at);
    }
  }

  function onTime() {
    if (scrubbing) return;
    current = elements().reduce(
      (furthest, element) => Math.max(furthest, element.currentTime),
      0,
    );
    playbackPosition.set(current);
  }

  function onEnded() {
    if (elements().every((element) => element.ended)) playing = false;
  }

  function onScrub(event) {
    const at = Number(event.currentTarget.value) || 0;
    current = at;
    playbackPosition.set(current);
    seekAll(at);
  }

  onDestroy(() => {
    elements().forEach((element) => element.pause());
    playbackPlaying.set(false);
  });
</script>

{#if tracks.length || showMap}
  <section class="audio-player" class:silent={!tracks.length} aria-label={$t('player.title')}>
    <div class="audio-controls">
      {#if tracks.length}
        <button
          class="btn btn-icon play"
          on:click={toggle}
          aria-label={$t(playing ? 'player.pause' : 'player.play')}
          title={$t(playing ? 'player.pause' : 'player.play')}
        >
          {#if playing}<Pause size={15} />{:else}<Play size={15} />{/if}
        </button>
        <span class="clock now-clock">{formatPlaybackTime(current)}</span>
      {/if}
      {#if showMap}
        <!-- svelte-ignore a11y_no_noninteractive_tabindex -->
        <div
          class="map"
          class:dragging
          bind:this={map}
          bind:clientWidth={mapWidth}
          role="slider"
          tabindex="0"
          aria-label={$t(tracks.length ? 'player.seek' : 'canvas.mapNoAudio')}
          aria-valuemin="0"
          aria-valuemax={Math.round(span)}
          aria-valuenow={Math.round(tracks.length ? current : 0)}
          aria-valuetext={valueText}
          on:pointermove={onMapMove}
          on:pointerleave={onMapLeave}
          on:pointerdown={onMapDown}
          on:pointerup={onMapUp}
          on:pointercancel={onMapUp}
          on:keydown={onMapKey}
        >
          <div class="chapters" aria-hidden="true">
            {#each bands as band (band.number)}
              <div
                class="band"
                class:current={currentBand === band}
                class:hovered={hoverBand === band}
                style="left:{band.left * 100}%;width:{band.width * 100}%"
              >{#if band.width * mapWidth >= 64}<span>{band.title}</span>{:else if band.width * mapWidth >= 16}<span class="band-number">{band.number}</span>{/if}</div>
            {/each}
          </div>
          <div class="pins" aria-hidden="true">
            {#each pins as pin}
              <span class="pin {pin.kind}" class:hovered={hoverPin === pin} style="left:{pin.left * 100}%"></span>
            {/each}
          </div>
          <div class="lanes" aria-hidden="true" style="--lanes:{Math.max(1, lanes.length)}">
            {#each lanes as lane (lane.key)}
              <div class="lane" style="--voice:{laneColor(lane)}">
                {#each lane.runs as run}
                  <span class="run" style="left:{run.left * 100}%;width:max(2px, {run.width * 100}%)"></span>
                {/each}
              </div>
            {/each}
            {#if tracks.length}
              <div class="played" style="--lanes:{Math.max(1, lanes.length)};clip-path:inset(0 {100 - playedFraction * 100}% 0 0)">
                {#each lanes as lane (lane.key)}
                  <div class="lane" style="--voice:{laneColor(lane)}">
                    {#each lane.runs as run}
                      <span class="run" style="left:{run.left * 100}%;width:max(2px, {run.width * 100}%)"></span>
                    {/each}
                  </div>
                {/each}
              </div>
            {/if}
          </div>
          {#if markFraction !== null}
            <span class="moment-mark" aria-hidden="true" style="left:{markFraction * 100}%"></span>
          {/if}
          {#if tracks.length}
            <span class="playhead" aria-hidden="true" style="left:{playedFraction * 100}%"></span>
          {/if}
          {#if hoverSeconds !== null}
            <span class="hover-line" aria-hidden="true" style="left:{hoverX}px"></span>
            <div class="peek panel" aria-hidden="true" style="left:clamp(150px, {hoverX}px, calc(100% - 150px))">
              <div class="peek-head">
                <span class="peek-time">{formatPlaybackTime(hoverPin ? hoverPin.start : hoverSeconds)}</span>
                {#if hoverPin}
                  <span class="peek-kind {hoverPin.kind}">{$t(hoverPin.kind === 'decision' ? 'canvas.decision' : 'canvas.task')}</span>
                {:else if hoverBand}
                  <span class="peek-chapter">{hoverBand.title}</span>
                {/if}
              </div>
              {#if hoverPin}
                <p>{quote(hoverPin.text)}</p>
              {:else if hoverSegment}
                <p><strong style="color:{laneColor({ key: '', segment: hoverSegment })}">{voiceName(hoverSegment)}:</strong> {quote(hoverSegment.text)}</p>
              {/if}
            </div>
          {/if}
        </div>
      {/if}
      <span class="clock">{formatPlaybackTime(tracks.length ? (duration || span) : span)}</span>
    </div>
    {#if tracks.length}
      <audio
        bind:this={audioMe}
        src={tracks[0].url}
        preload="metadata"
        on:loadedmetadata={onMeta}
        on:timeupdate={onTime}
        on:ended={onEnded}
      ></audio>
      {#if tracks.length > 1}
        <audio
          bind:this={audioThem}
          src={tracks[1].url}
          preload="metadata"
          on:loadedmetadata={onMeta}
          on:timeupdate={onTime}
          on:ended={onEnded}
        ></audio>
      {/if}
    {/if}
  </section>
{/if}

<style>
  /* The meeting workspace's bottom transport and map: a full-width bar under
     the canvas (the negative margins cancel the workspace padding), so the
     timeline gets the whole window width. */
  .audio-player {
    flex: 0 0 auto; margin: 12px -18px -18px; padding: 9px 18px 10px; min-height: 52px;
    display: flex; align-items: center;
    border-top: 1px solid var(--border); background: var(--bar-bg);
  }
  .audio-controls { flex: 1; min-width: 0; display: flex; align-items: center; gap: 12px; }
  .play {
    flex: 0 0 34px; width: 34px; height: 34px; padding: 0; border-radius: var(--radius-full);
    background: var(--accent); color: var(--on-accent);
  }
  .play:hover:not(:disabled) { background: var(--accent-hover); }
  .clock {
    flex: 0 0 auto; color: var(--text-dim); font-family: var(--font-mono);
    font-size: var(--font-size-caption); font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }
  .now-clock { min-width: 52px; color: var(--text); }

  .map {
    position: relative; flex: 1; min-width: 0; height: 50px;
    display: grid; grid-template-rows: 15px 9px minmax(0, 1fr); row-gap: 3px;
    cursor: pointer; touch-action: none; outline: none; border-radius: var(--radius-sm);
  }
  .map:focus-visible { box-shadow: 0 0 0 2px rgba(var(--accent-rgb), 0.55); }
  .map.dragging { cursor: grabbing; }
  .chapters, .pins, .lanes { position: relative; min-width: 0; }
  .band {
    position: absolute; top: 0; bottom: 0; padding: 0 6px; overflow: hidden;
    display: flex; align-items: center;
    border-left: 2px solid var(--border);
    color: var(--text-dim); font-size: var(--font-size-micro); line-height: 1;
    white-space: nowrap; transition: color var(--dur-fast), border-color var(--dur-fast), background var(--dur-fast);
  }
  .band span { overflow: hidden; text-overflow: ellipsis; }
  /* A chapter too narrow for its title shows its number; the hover card
     names it in full. */
  .band-number { font-family: var(--font-mono); font-variant-numeric: tabular-nums; }
  .band.current { color: var(--text); border-left-color: var(--accent); }
  .band.hovered { color: var(--text); background: var(--surface-subtle); }
  .pin {
    position: absolute; top: 50%; width: 7px; height: 7px; transform: translate(-50%, -50%);
    transition: transform var(--dur-fast);
  }
  .pin.decision { background: var(--decision-color); transform: translate(-50%, -50%) rotate(45deg); border-radius: 1px; }
  .pin.task { background: var(--task-color); border-radius: var(--radius-full); }
  .pin.decision.hovered { transform: translate(-50%, -50%) rotate(45deg) scale(1.6); }
  .pin.task.hovered { transform: translate(-50%, -50%) scale(1.6); }
  .lanes {
    display: grid; grid-template-rows: repeat(var(--lanes), minmax(0, 1fr)); row-gap: 2px;
    border-radius: 3px; background: var(--surface-subtle);
  }
  .lane { position: relative; min-height: 0; }
  .run { position: absolute; top: 0; bottom: 0; border-radius: 2px; background: var(--voice); opacity: 0.36; }
  .played {
    position: absolute; inset: 0; pointer-events: none;
    display: grid; grid-template-rows: repeat(var(--lanes), minmax(0, 1fr)); row-gap: 2px;
  }
  .played .run { opacity: 1; }
  .playhead, .hover-line, .moment-mark { position: absolute; top: -2px; bottom: -2px; width: 0; pointer-events: none; }
  .playhead { border-left: 2px solid var(--accent); transform: translateX(-1px); }
  .playhead::before {
    content: ''; position: absolute; top: -3px; left: -6px; width: 10px; height: 10px;
    border-radius: var(--radius-full); background: var(--accent); box-shadow: 0 0 0 3px rgba(var(--accent-rgb), 0.25);
  }
  .hover-line { border-left: 1px solid color-mix(in srgb, var(--text) 55%, transparent); }
  .moment-mark { border-left: 2px dashed var(--accent-ink); }
  .peek {
    position: absolute; bottom: calc(100% + 12px); z-index: 30; width: 300px; padding: 9px 11px;
    transform: translateX(-50%); pointer-events: none;
    background: var(--bg-elev-2); box-shadow: var(--shadow);
  }
  .peek-head { display: flex; align-items: baseline; gap: 8px; min-width: 0; }
  .peek-time { flex: 0 0 auto; color: var(--accent-ink); font-family: var(--font-mono); font-size: var(--font-size-caption); font-variant-numeric: tabular-nums; }
  .peek-chapter { min-width: 0; overflow: hidden; color: var(--text-dim); font-size: var(--font-size-caption); text-overflow: ellipsis; white-space: nowrap; }
  .peek-kind { font-size: var(--font-size-micro); font-weight: var(--font-weight-semibold); letter-spacing: 0.04em; text-transform: uppercase; }
  .peek-kind.decision { color: var(--decision-color); }
  .peek-kind.task { color: var(--task-color); }
  .peek p { margin: 5px 0 0; color: var(--text); font-size: var(--font-size-control); line-height: 1.45; }
  @media (prefers-reduced-motion: reduce) {
    .band, .pin { transition: none; }
  }
</style>

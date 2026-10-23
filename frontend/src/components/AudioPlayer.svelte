<script>
  import { onDestroy } from 'svelte';
  import { Pause, Play } from 'lucide-svelte';
  import { call } from '../lib/bridge.js';
  import { hasWav, currentMeeting } from '../lib/store.js';
  import { formatPlaybackTime, seekRequest, audioAvailable, playbackPosition } from '../lib/audio.js';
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

  onDestroy(() => elements().forEach((element) => element.pause()));
</script>

{#if tracks.length}
  <section class="audio-player" aria-label={$t('player.title')}>
    <div class="audio-controls">
      <button
        class="btn btn-icon play"
        on:click={toggle}
        aria-label={$t(playing ? 'player.pause' : 'player.play')}
        title={$t(playing ? 'player.pause' : 'player.play')}
      >
        {#if playing}<Pause size={15} />{:else}<Play size={15} />{/if}
      </button>
      <input
        class="scrub"
        type="range"
        min="0"
        max={duration || 0}
        step="0.1"
        value={current}
        disabled={!duration}
        aria-label={$t('player.seek')}
        aria-valuetext={formatPlaybackTime(current)}
        on:input={onScrub}
        on:pointerdown={() => (scrubbing = true)}
        on:pointerup={() => (scrubbing = false)}
        on:pointercancel={() => (scrubbing = false)}
      />
      <span class="clock">{formatPlaybackTime(current)} / {formatPlaybackTime(duration)}</span>
    </div>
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
  </section>
{/if}

<style>
  /* The meeting workspace's bottom transport: a full-width bar under the
     tabs (the negative margins cancel the workspace padding), so the scrub
     line gets the whole window width instead of a side column. */
  .audio-player {
    flex: 0 0 auto; margin: 12px -18px -18px; padding: 0 18px; min-height: 52px;
    display: flex; align-items: center;
    border-top: 1px solid var(--border); background: var(--bar-bg);
  }
  .audio-controls { flex: 1; min-width: 0; display: flex; align-items: center; gap: 12px; }
  .play {
    flex: 0 0 32px; width: 32px; height: 32px; padding: 0; border-radius: var(--radius-full);
    background: var(--accent); color: var(--on-accent);
  }
  .play:hover:not(:disabled) { background: var(--accent-hover); }
  .scrub { flex: 1; min-width: 0; accent-color: var(--accent); }
  .clock {
    color: var(--text-dim); font-family: var(--font-mono);
    font-size: var(--font-size-caption); font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }
</style>

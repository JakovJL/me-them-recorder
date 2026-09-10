<script>
  // Participation (talk-time) view: read-only analytics over the transcript
  // segments already in memory. Computes nothing on the backend, writes
  // nothing to disk, and never reaches analysis prompts or exports by
  // construction — the data exists only inside this component's render.
  import { BarChart3 } from 'lucide-svelte';
  import { t } from '../lib/i18n.svelte.js';
  import { speakerLabel, speakerNumber } from '../lib/speaker.js';
  import { buildParticipation } from '../lib/talktime.js';
  import { formatDuration } from '../lib/format.js';
  import { settings, themName, currentMeeting, transcript } from '../lib/store.js';

  // Room speakers beyond me/them cycle a deterministic hue list; me/them keep
  // the transcript's color language through component-local variables that
  // light-theme indigo/studio override with a livelier amber for bar fills
  // (the text-safe theme tokens stay untouched for labels elsewhere).
  const ROOM_HUES = ['#57c98d', '#c084fc', '#f472b6', '#60a5fa', '#fbbf24', '#34d399', '#f87171', '#a78bfa'];

  function hueFor(bucket) {
    if (bucket.role === 'me') return 'var(--talk-me)';
    if (bucket.role === 'them') return 'var(--talk-them)';
    const number = speakerNumber(bucket.speakerId) || 0;
    return ROOM_HUES[number % ROOM_HUES.length];
  }

  function nameFor(bucket) {
    const detected = bucket.speakerId && !bucket.speakerName
      ? $t('transcript.defaultSpeaker', { number: speakerNumber(bucket.speakerId) || 0 })
      : '';
    return speakerLabel(
      { speaker: bucket.role, speaker_name: bucket.speakerName, speaker_id: bucket.speakerId },
      $settings.me_name,
      $themName,
      detected,
    );
  }

  $: stats = buildParticipation($transcript, {
    totalDuration: $currentMeeting?.duration || 0,
  });

  // Ribbon spans are positioned percentage-wise across the meeting duration;
  // unreliable fragments get the same axis but a hatched danger style, so
  // they must not carry an inline background (it would outrank the class).
  $: ribbonSpan = stats.meetingSeconds > 0 ? stats.meetingSeconds : 0;
  function spanPos(item) {
    if (ribbonSpan <= 0) return '';
    const left = Math.max(0, (item.start / ribbonSpan) * 100);
    const width = Math.max(0.4, ((item.end - item.start) / ribbonSpan) * 100);
    return `left:${left}%;width:${Math.min(width, 100 - left)}%`;
  }
  function spanStyle(item) {
    const bucket = stats.speakers.find((s) => s.key === item.key);
    return `${spanPos(item)};background:${hueFor(bucket || {})}`;
  }

  // Even, readable time ticks: a nice step that keeps at most four intervals,
  // plus the exact end. Ticks too close to the end are dropped so the labels
  // never collide on a narrow panel.
  function axisTicks(span) {
    if (!(span > 0)) return [];
    const steps = [15, 30, 60, 120, 300, 600, 900, 1800, 3600];
    let step = steps[steps.length - 1];
    for (const candidate of steps) {
      if (span / candidate <= 4) {
        step = candidate;
        break;
      }
    }
    const ticks = [0];
    for (let tick = step; tick < span; tick += step) {
      if (span - tick >= span * 0.12) ticks.push(tick);
    }
    ticks.push(span);
    return ticks;
  }

  $: ticks = axisTicks(ribbonSpan);
</script>

<div class="participation">
  {#if !stats.hasSpeakers}
    <div class="empty">
      <BarChart3 size={22} aria-hidden="true" />
      <strong>{$t('participation.emptyTitle')}</strong>
      <span>{$t('participation.emptyBody')}</span>
    </div>
  {:else}
    <p class="head-line">
      {$t('participation.headLine', {
        talk: formatDuration(stats.speechSeconds),
        total: formatDuration(stats.meetingSeconds),
      })}
      {#if stats.silenceSeconds >= 1}
        · <span class="dim">{$t('participation.silence', { duration: formatDuration(stats.silenceSeconds) })}</span>
      {/if}
    </p>

    <div class="ribbon-block">
      <div class="legend">
        {#each stats.speakers as bucket (bucket.key)}
          <span class="legend-item">
            <i class="dot" style="background:{hueFor(bucket)}"></i>
            {nameFor(bucket)}
          </span>
        {/each}
        <span class="axis-end">0:00 → {formatDuration(ribbonSpan)}</span>
      </div>
      <div class="ribbon" aria-hidden="true">
        {#each stats.ribbon as item, i (i)}
          <span class="span" style={spanStyle(item)}></span>
        {/each}
        {#each stats.unreliable as item, i (i)}
          <span class="span bad" style={spanPos(item)}></span>
        {/each}
      </div>
      <div class="axis" aria-hidden="true">
        {#each ticks as tick, i (i)}
          <span class="tick" style="left:{ribbonSpan > 0 ? (tick / ribbonSpan) * 100 : 0}%">
            {formatDuration(tick)}
          </span>
        {/each}
      </div>
    </div>

    {#if stats.unreliableTotal > 0}
      <p class="note">{$t('participation.unreliableNote', { count: stats.unreliableTotal })}</p>
    {/if}

    {#if stats.speakers.length}
      <table>
        <thead>
          <tr>
            <th>{$t('participation.speaker')}</th>
            <th>{$t('participation.share')}</th>
            <th>{$t('participation.time')}</th>
            <th>{$t('participation.wpm')}</th>
            <th>{$t('participation.phrases')}</th>
            <th>{$t('participation.avgPhrase')}</th>
          </tr>
        </thead>
        <tbody>
          {#each stats.speakers as bucket (bucket.key)}
            <tr>
              <td>
                <span class="name">
                  <i class="dot" style="background:{hueFor(bucket)}"></i>
                  <span title={nameFor(bucket)}>{nameFor(bucket)}</span>
                </span>
              </td>
              <td>{bucket.share}%</td>
              <td>{formatDuration(bucket.seconds)}</td>
              <td>{bucket.wpm}</td>
              <td>{bucket.phrases}</td>
              <td>{formatDuration(bucket.avgPhrase)}</td>
            </tr>
          {/each}
        </tbody>
      </table>
    {/if}
  {/if}
</div>

<style>
  .participation {
    --talk-me: var(--me-color);
    --talk-them: var(--them-color);
    display: flex; flex-direction: column; gap: 12px; height: 100%; overflow-y: auto; padding: 16px 18px;
  }
  :global([data-theme='light'][data-style='indigo']) .participation { --talk-them: #d97706; }
  :global([data-theme='light']:not([data-style='indigo'])) .participation { --talk-me: #d97706; }
  .empty {
    display: flex; flex-direction: column; align-items: center; gap: 8px;
    margin: auto; padding: 26px; text-align: center; color: var(--text-dim);
    border: 1px dashed var(--border); border-radius: var(--radius-md);
  }
  .empty strong { color: var(--text); font-size: var(--font-size-control); }
  .empty span { max-width: 420px; font-size: var(--font-size-caption); line-height: 1.5; }
  .head-line { margin: 0; color: var(--text); font-size: var(--font-size-control); font-variant-numeric: tabular-nums; }
  .head-line .dim { color: var(--text-dim); }
  .ribbon-block { display: flex; flex-direction: column; gap: 6px; }
  .legend { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 14px; color: var(--text-dim); font-size: var(--font-size-caption); }
  .legend-item { display: inline-flex; align-items: center; gap: 6px; }
  .axis-end { margin-left: auto; font-size: var(--font-size-micro); font-variant-numeric: tabular-nums; }
  .dot { width: 8px; height: 8px; flex: 0 0 8px; border-radius: 50%; }
  .ribbon {
    position: relative; height: 14px; border-radius: var(--radius-sm);
    background: var(--surface-chip); border: 1px solid var(--border); overflow: hidden;
  }
  .ribbon .span { position: absolute; top: 0; bottom: 0; opacity: 0.9; }
  .ribbon .span.bad {
    top: -1px; bottom: -1px; opacity: 1;
    background: repeating-linear-gradient(45deg, rgba(239, 68, 68, 0.5) 0 4px, rgba(239, 68, 68, 0.12) 4px 8px);
    border: 1px dashed rgba(239, 68, 68, 0.7);
  }
  .axis { position: relative; height: 14px; margin-top: 1px; }
  .tick {
    position: absolute; transform: translateX(-50%);
    color: var(--text-dim); font-size: var(--font-size-micro); font-variant-numeric: tabular-nums;
  }
  .tick:first-child { transform: none; }
  .tick:last-child { transform: translateX(-100%); }
  .note { margin: 0; color: var(--text-dim); font-size: var(--font-size-micro); }
  table { width: 100%; max-width: 760px; border-collapse: collapse; table-layout: fixed; font-variant-numeric: tabular-nums; }
  th {
    padding: 4px 5px 6px; border-bottom: 1px solid var(--border);
    color: var(--text-dim); font-size: var(--font-size-micro); font-weight: var(--font-weight-semibold);
    text-align: right; vertical-align: bottom; overflow-wrap: anywhere;
  }
  th:first-child { text-align: left; }
  th:nth-child(1) { width: 34%; }
  th:nth-child(2) { width: 13%; }
  th:nth-child(3) { width: 14%; }
  th:nth-child(4) { width: 12%; }
  th:nth-child(5) { width: 14%; }
  th:nth-child(6) { width: 13%; }
  td { padding: 9px 5px; border-bottom: 1px solid var(--surface-chip); font-size: var(--font-size-control); text-align: right; }
  td:first-child { text-align: left; }
  tbody tr:hover td { background: var(--surface-subtle); }
  tbody tr:last-child td { border-bottom: 0; }
  .name { display: inline-flex; align-items: center; gap: 7px; min-width: 0; max-width: 100%; }
  .name > span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
</style>

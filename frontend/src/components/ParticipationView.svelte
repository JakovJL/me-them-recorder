<script>
  // Participation (talk-time) view: read-only analytics over the transcript
  // segments already in memory. Computes nothing on the backend, writes
  // nothing to disk, and never reaches analysis prompts or exports by
  // construction — the data exists only inside this component's render.
  import { BarChart3 } from 'lucide-svelte';
  import { t } from '../lib/i18n.svelte.js';
  import { speakerLabel, speakerNumber } from '../lib/speaker.js';
  import { buildParticipation } from '../lib/talktime.js';
  import { _hhmmss } from '../lib/format.js';
  import { settings, themName, currentMeeting, transcript } from '../lib/store.js';

  // Room speakers beyond me/them cycle a deterministic hue list; me/them keep
  // the transcript's exact color language via CSS vars.
  const ROOM_HUES = ['#57c98d', '#c084fc', '#f472b6', '#60a5fa', '#fbbf24', '#34d399', '#f87171', '#a78bfa'];

  function hueFor(bucket) {
    if (bucket.role === 'me') return 'var(--me-color)';
    if (bucket.role === 'them') return 'var(--them-color)';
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

  // The hero bar shows the me/them BALANCE (share of combined role speech,
  // from meShare/themShare) so the pair always fills 100% together; extra Room
  // voices are not part of this bar — they appear in the cards below.
  $: heroSlices = stats.hasRoles && stats.meShare !== null
    ? [
        { key: 'me', role: 'me', share: stats.meShare },
        { key: 'them', role: 'them', share: stats.themShare },
      ].filter((s) => s.share !== null)
    : [];

  // Ribbon spans are positioned percentage-wise across the meeting duration.
  $: ribbonSpan = stats.meetingSeconds > 0 ? stats.meetingSeconds : 0;
  function spanStyle(item) {
    if (ribbonSpan <= 0) return '';
    const left = Math.max(0, (item.start / ribbonSpan) * 100);
    const width = Math.max(0.4, ((item.end - item.start) / ribbonSpan) * 100);
    const bucket = stats.speakers.find((s) => s.key === item.key);
    return `left:${left}%;width:${Math.min(width, 100 - left)}%;background:${hueFor(bucket || {})}`;
  }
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
        talk: _hhmmss(stats.speechSeconds),
        total: _hhmmss(stats.meetingSeconds),
      })}
    </p>

    {#if heroSlices.length}
      <div class="hero" role="img" aria-label={$t('participation.heroLabel')}>
        {#each heroSlices as slice (slice.key)}
          <span
            class="slice"
            style="width:{Math.max(1, slice.share)}%;background:{hueFor(slice)}"
            title="{nameFor(slice)} — {slice.share}%"
          ></span>
        {/each}
      </div>

      <div class="hero-labels">
        {#each heroSlices as slice (slice.key)}
          <span class="hero-label">
            <i class="dot" style="background:{hueFor(slice)}"></i>
            {nameFor(slice)} {slice.share}%
          </span>
        {/each}
      </div>
    {/if}

    <div class="ribbon" aria-hidden="true">
      {#each stats.ribbon as item, i (i)}
        <span class="span" style={spanStyle(item)}></span>
      {/each}
    </div>
    <span class="ribbon-axis">0:00 → {_hhmmss(ribbonSpan)}</span>

    <div class="cards">
      {#each stats.speakers as bucket (bucket.key)}
        <article class="card">
          <header>
            <i class="dot" style="background:{hueFor(bucket)}"></i>
            <strong>{nameFor(bucket)}</strong>
            <span class="share">{bucket.share}%</span>
          </header>
          <div class="meter"><span style="width:{Math.max(1, bucket.share)}%;background:{hueFor(bucket)}"></span></div>
          <dl>
            <div><dt>{$t('participation.time')}</dt><dd>{_hhmmss(bucket.seconds)}</dd></div>
            <div><dt>{$t('participation.words')}</dt><dd>{bucket.words}</dd></div>
            <div><dt>{$t('participation.wpm')}</dt><dd>{bucket.wpm}</dd></div>
            <div><dt>{$t('participation.questions')}</dt><dd>{bucket.questions}</dd></div>
            <div><dt>{$t('participation.turns')}</dt><dd>{bucket.turns}</dd></div>
          </dl>
        </article>
      {/each}
    </div>
  {/if}
</div>

<style>
  .participation { display: flex; flex-direction: column; gap: 14px; height: 100%; overflow-y: auto; padding: 2px; }
  .empty {
    display: flex; flex-direction: column; align-items: center; gap: 8px;
    margin: auto; padding: 26px; text-align: center; color: var(--text-dim);
    border: 1px dashed var(--border); border-radius: var(--radius-md);
  }
  .empty strong { color: var(--text); font-size: var(--font-size-control); }
  .empty span { max-width: 420px; font-size: var(--font-size-caption); line-height: 1.5; }
  .head-line { margin: 0; color: var(--text-dim); font-size: var(--font-size-caption); font-variant-numeric: tabular-nums; }
  .hero {
    display: flex; height: 16px; overflow: hidden;
    border-radius: var(--radius-full); background: var(--surface-chip); border: 1px solid var(--border);
  }
  .slice { height: 100%; }
  .hero-labels { display: flex; flex-wrap: wrap; gap: 4px 14px; }
  .hero-label { display: inline-flex; align-items: center; gap: 6px; color: var(--text-dim); font-size: var(--font-size-caption); font-variant-numeric: tabular-nums; }
  .dot { width: 8px; height: 8px; flex: 0 0 8px; border-radius: 50%; }
  .ribbon {
    position: relative; height: 10px; border-radius: var(--radius-sm);
    background: var(--surface-chip); border: 1px solid var(--border); overflow: hidden;
  }
  .ribbon .span { position: absolute; top: 0; bottom: 0; opacity: 0.9; }
  .ribbon-axis { color: var(--text-dim); font-size: var(--font-size-micro); font-variant-numeric: tabular-nums; align-self: flex-end; }
  .cards { display: flex; flex-direction: column; gap: 10px; }
  .card {
    display: flex; flex-direction: column; gap: 8px; padding: 12px 14px;
    border: 1px solid var(--border); border-radius: var(--radius-md); background: var(--surface-subtle);
  }
  .card header { display: flex; align-items: center; gap: 9px; }
  .card strong { font-size: var(--font-size-body); font-weight: var(--font-weight-semibold); min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .card .share { margin-left: auto; color: var(--text-dim); font-variant-numeric: tabular-nums; }
  .meter { height: 6px; overflow: hidden; border-radius: var(--radius-full); background: rgba(var(--track-rgb), 0.16); }
  .meter > span { display: block; height: 100%; border-radius: inherit; transition: width 0.2s linear; }
  .card dl { display: flex; flex-wrap: wrap; gap: 6px 18px; margin: 0; }
  .card dl > div { display: flex; flex-direction: column; gap: 1px; }
  .card dt { color: var(--text-dim); font-size: var(--font-size-micro); }
  .card dd { margin: 0; font-variant-numeric: tabular-nums; font-size: var(--font-size-control); }
</style>

<script>
  import { Copy, Plus, Search, UsersRound } from 'lucide-svelte';
  import { onDestroy, tick } from 'svelte';
  import {
    transcript, analysis, captureWarning, view, transcriptMode, transcriptFocus,
  } from '../lib/store.js';
  import { _hhmmss, parseTimestamp } from '../lib/format.js';
  import { itemTimestamp, goToTranscript } from '../lib/meeting.js';
  import { call, showToast } from '../lib/bridge.js';
  import RemapDialog from './RemapDialog.svelte';

  let remapOpen = false;
  let search = '';
  let highlighted = '';
  let highlightTimer;

  $: query = search.trim().toLocaleLowerCase();
  $: filtered = query
    ? $transcript.filter((segment) => (
      `${segment.speaker || ''} ${segment.text || ''} ${_hhmmss(segment.start)}`
        .toLocaleLowerCase()
        .includes(query)
    ))
    : $transcript;
  $: if ($transcriptFocus) revealTimestamp($transcriptFocus);

  // --- Speaker Timeline Scrubber data -------------------------------------
  // Visible only when there is enough time-spread to be informative. Each
  // segment contributes a flex fraction proportional to its own duration.
  $: timelineSegments = (() => {
    if ($transcript.length < 2) return null;
    const first = $transcript[0];
    const last = $transcript[$transcript.length - 1];
    const span = Math.max(0, (last.end ?? last.start) - first.start);
    if (span <= 0) return null;
    return $transcript
      .map((segment) => {
        const start = Math.max(first.start, segment.start);
        const end = Math.min((last.end ?? last.start), Math.max(segment.end ?? segment.start, segment.start));
        const duration = Math.max(0.05, end - start); // min sliver so short turns stay visible
        return {
          segment,
          frac: duration / span,
          cls: speakerClass(segment.speaker),
          label: `${_hhmmss(segment.start)} · ${segment.speaker || '?'}`,
        };
      });
  })();

  // --- Chapter Markers data ----------------------------------------------
  // Position each chapter as a vertical-percentage of the transcript scroll
  // area based on the chapter's start timestamp relative to total duration.
  $: chapterMarkers = (() => {
    const chapters = $analysis?.chapters;
    if (!Array.isArray(chapters) || chapters.length === 0 || $transcript.length === 0) return [];
    const first = $transcript[0].start;
    const last = $transcript[$transcript.length - 1];
    const span = Math.max(0, (last.end ?? last.start) - first);
    if (span <= 0) return [];
    return chapters
      .map((chapter) => {
        const ts = itemTimestamp(chapter);
        const seconds = parseTimestamp(ts);
        if (!Number.isFinite(seconds)) return null;
        const pct = Math.min(100, Math.max(0, ((seconds - first) / span) * 100));
        return { chapter, pct, ts };
      })
      .filter(Boolean);
  })();

  // --- Inline Decision/Task Highlights -----------------------------------
  // Match transcript segments to analysis items by exact HH:MM:SS string,
  // the same key the rest of the cross-view navigation already uses.
  $: decisionTimestamps = new Set(
    ($analysis?.decisions || [])
      .map((item) => itemTimestamp(item))
      .filter(Boolean),
  );
  $: taskTimestamps = new Set(
    ($analysis?.tasks || [])
      .map((item) => itemTimestamp(item))
      .filter(Boolean),
  );

  function lineAnnotation(segment) {
    const ts = _hhmmss(segment.start);
    if (decisionTimestamps.has(ts)) return 'decision';
    if (taskTimestamps.has(ts)) return 'task';
    return '';
  }

  onDestroy(() => clearTimeout(highlightTimer));

  function speakerClass(speaker) {
    return speaker === 'me' ? 'me' : speaker === 'them' ? 'them' : 'unknown';
  }

  async function revealTimestamp(timestamp) {
    transcriptFocus.set(null);
    search = '';
    await tick();
    const target = Array.from(document.querySelectorAll('[data-transcript-timestamp]'))
      .find((node) => node.dataset.transcriptTimestamp === timestamp);
    if (!target) return;
    target.scrollIntoView({ behavior: 'smooth', block: 'center' });
    highlighted = timestamp;
    clearTimeout(highlightTimer);
    highlightTimer = setTimeout(() => (highlighted = ''), 2600);
  }

  async function copyTranscript() {
    if ($transcript.length === 0) return;
    const text = $transcript
      .map((segment) => `[${_hhmmss(segment.start)}] ${segment.speaker}: ${segment.text}`)
      .join('\n');
    try {
      const result = await call('copy_transcript', text);
      showToast(
        result?.ok ? 'Транскрипт скопирован в буфер' : `Не удалось скопировать: ${result?.error || 'неизвестно'}`,
        result?.ok ? 'info' : 'error',
      );
    } catch (error) {
      showToast(`Ошибка копирования: ${error}`, 'error');
    }
  }
</script>

<section class="transcript-view">
  <header class="view-head">
    <div>
      <h3>Транскрипт</h3>
      <p>Исходный текст встречи с разбивкой по участникам и времени</p>
    </div>
    <div class="actions">
      <button class="subtle" on:click={() => view.set('recorder')}><Plus size={15} />Новая запись</button>
      <button class="primary" on:click={copyTranscript} disabled={$transcript.length === 0}><Copy size={15} />Копировать</button>
      <button
        class="subtle"
        on:click={() => (remapOpen = true)}
        disabled={$transcript.length === 0 || $transcriptMode !== 'room'}
        title={$transcriptMode === 'room' ? '' : 'Доступно только в режиме «Комната»'}
      ><UsersRound size={15} />Кто есть кто</button>
    </div>
  </header>

  {#if $captureWarning}<div class="capture-warning" role="alert">{$captureWarning}</div>{/if}

  <div class="toolbar">
    <label class="search">
      <Search size={15} />
      <input bind:value={search} placeholder="Поиск по транскрипту" aria-label="Поиск по транскрипту" />
      {#if query}<span>{filtered.length} из {$transcript.length}</span>{/if}
    </label>
  </div>

  {#if timelineSegments}
    <div class="scrubber" aria-label="Шкала докладчиков" role="group">
      {#each timelineSegments as { segment, frac, cls, label }}
        <button
          class="scrub-seg {cls}"
          style={`flex: ${frac.toFixed(4)}`}
          title={label}
          aria-label={label}
          on:click={() => transcriptFocus.set(_hhmmss(segment.start))}
        ></button>
      {/each}
    </div>
  {/if}

  <div class="transcript-scroll-wrap">
    {#if chapterMarkers.length}
      <div class="chapter-rail" aria-label="Главы встречи" role="navigation">
        {#each chapterMarkers as { chapter, pct }}
          <button
            class="chapter-marker"
            style={`top: ${pct.toFixed(2)}%`}
            title={`${itemTimestamp(chapter)} · ${chapter.title}`}
            aria-label={`Глава: ${chapter.title}`}
            on:click={() => goToTranscript(chapter)}
          ></button>
        {/each}
      </div>
    {/if}

    <div class="transcript-body">
      {#each filtered as segment}
        <article
          class="line {speakerClass(segment.speaker)}"
          class:highlighted={highlighted === _hhmmss(segment.start)}
          class:decision={lineAnnotation(segment) === 'decision'}
          class:task={lineAnnotation(segment) === 'task'}
          data-transcript-timestamp={_hhmmss(segment.start)}
        >
          <span class="timestamp">[{_hhmmss(segment.start)}]</span>
          <span class="speaker">{segment.speaker}:</span>
          <span class="text">{segment.text}</span>
        </article>
      {:else}
        <div class="empty">{query ? 'По вашему запросу ничего не найдено.' : 'Текст не распознан.'}</div>
      {/each}
    </div>
  </div>
</section>

<RemapDialog open={remapOpen} />

<style>
  .transcript-view { flex: 1; min-width: 0; min-height: 0; padding: 18px; display: flex; flex-direction: column; }
  .view-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 18px; }
  h3 { margin: 0; font-size: var(--font-size-heading); }
  p { margin: 4px 0 0; color: var(--text-dim); font-size: var(--font-size-control); }
  .actions { display: flex; align-items: center; justify-content: flex-end; gap: 7px; flex-wrap: wrap; }
  button { min-height: 32px; padding: 0 10px; display: inline-flex; align-items: center; gap: 6px; font-size: var(--font-size-control); }
  button:disabled { opacity: 0.45; cursor: default; }
  .primary { background: var(--accent); color: #fff; }
  .primary:hover:not(:disabled) { background: var(--accent-hover); }
  .subtle { background: var(--bg-elev-2); color: var(--text); border: 1px solid var(--border); }
  .capture-warning { margin-top: 12px; padding: 9px 11px; border: 1px solid #b94949; border-radius: 8px; background: rgba(185, 73, 73, 0.12); color: var(--danger-text); font-size: var(--font-size-control); }
  .toolbar { margin: 16px 0 12px; display: flex; align-items: center; }
  .search { width: min(440px, 100%); height: 36px; padding: 0 10px; display: flex; align-items: center; gap: 8px; border: 1px solid var(--border); border-radius: 9px; background: var(--bg-elev-2); color: var(--text-dim); }
  .search:focus-within { border-color: var(--accent); }
  .search input { min-width: 0; flex: 1; border: none; outline: none; background: transparent; color: var(--text); font: inherit; font-size: var(--font-size-control); }
  .search span { font-size: var(--font-size-caption); white-space: nowrap; }

  /* Speaker Timeline Scrubber: discrete bars (one per segment) with small
     gaps between them, so each turn reads as its own block instead of a
     continuous pill. Bar width is proportional to the segment duration. */
  .scrubber {
    display: flex; align-items: stretch; gap: 2px; height: 14px;
    margin-bottom: 12px; padding: 2px;
    border-radius: 6px; background: var(--bg-elev-2);
    user-select: none;
  }
  .scrub-seg {
    padding: 0; border: none; min-width: 3px; border-radius: 2px;
    opacity: 0.75; transition: opacity 0.15s, transform 0.15s; cursor: pointer;
  }
  .scrub-seg:hover { opacity: 1; transform: scaleY(1.08); }
  .scrub-seg.me { background: var(--me-color); }
  .scrub-seg.them { background: var(--them-color); }
  .scrub-seg.unknown { background: var(--text-dim); }

  /* Chapter rail: a fixed navigation strip where each marker sits at its
     relative position in the total transcript duration (not in the scroll).
     Acts like a minimap of chapter boundaries; clicking a marker jumps to
     the corresponding transcript segment via the standard timestamp flow. */
  .transcript-scroll-wrap { flex: 1; min-height: 0; display: flex; gap: 6px; position: relative; }
  .chapter-rail { flex: 0 0 14px; position: relative; }
  .chapter-marker {
    position: absolute; transform: translate(-50%, -50%);
    width: 8px; height: 8px; left: 50%;
    background: var(--accent); border: none; padding: 0; cursor: pointer;
    rotate: 45deg;
    box-shadow: 0 0 0 2px var(--bg-elev);
    transition: transform 0.12s;
  }
  .chapter-marker:hover { transform: translate(-50%, -50%) scale(1.35); }

  .transcript-body { flex: 1; min-width: 0; min-height: 0; overflow-y: auto; padding-right: 7px; display: flex; flex-direction: column; gap: 5px; user-select: text; }
  .line { padding: 7px 9px; display: grid; grid-template-columns: 72px max-content 1fr; gap: 7px; border-radius: 8px; font-size: var(--font-size-body); line-height: var(--line-height-body); transition: background 0.2s, box-shadow 0.2s; }
  .line:hover { background: var(--surface-subtle); }
  .line.highlighted { background: rgba(99, 102, 241, 0.18); box-shadow: inset 3px 0 var(--accent) !important; }
  .line.decision { box-shadow: inset 3px 0 var(--decision-color); background: rgba(129, 140, 248, 0.06); }
  .line.task { box-shadow: inset 3px 0 var(--task-color); background: rgba(103, 196, 138, 0.06); }
  .timestamp { color: var(--text-dim); font-variant-numeric: tabular-nums; }
  .speaker { font-weight: var(--font-weight-semibold); }
  .me .speaker { color: var(--me-color); }
  .them .speaker { color: var(--them-color); }
  .text { min-width: 0; overflow-wrap: anywhere; }
  .empty { margin: auto; color: var(--text-dim); font-size: var(--font-size-body); }
  @media (max-width: 980px) {
    .view-head { flex-direction: column; }
    .actions { justify-content: flex-start; }
    .line { grid-template-columns: 72px max-content 1fr; }
  }
  @media (prefers-reduced-motion: reduce) {
    .scrub-seg, .chapter-marker { transition: none; }
  }
</style>

<script>
  import { Clock3, Coins, Layers3, RefreshCw, Save, Settings2, Sparkles } from 'lucide-svelte';
  import {
    analysis, analysisState, analysisError, analysisProgress,
    questionState, settingsOpen, settings, transcript,
  } from '../lib/store.js';
  import { call } from '../lib/bridge.js';
  import { analyze, saveAnalysis } from '../lib/recorder.js';
  import { goToTranscript, itemTimestamp } from '../lib/meeting.js';

  $: analyzing = $analysisState === 'running';
  $: asking = $questionState === 'running';
  $: showSettings = ($analysisError || '').toLocaleLowerCase().includes('openrouter')
    || ($analysisError || '').toLocaleLowerCase().includes('privacy')
    || ($analysisError || '').toLocaleLowerCase().includes('настрой');
  let estimate = null;
  let estimating = false;
  let estimateSignature = '';
  let estimateRequest = 0;
  $: signature = `${$settings.openrouter_model}:${$transcript.length}:${$transcript.reduce((total, item) => total + (item.text || '').length, 0)}`;
  $: if (signature && signature !== estimateSignature) {
    estimateSignature = signature;
    refreshEstimate();
  }

  async function refreshEstimate() {
    const request = ++estimateRequest;
    estimating = true;
    try {
      const result = await call('get_analysis_estimate');
      if (request === estimateRequest) estimate = result.ok ? result.estimate : null;
    } catch (_) {
      if (request === estimateRequest) estimate = null;
    } finally {
      if (request === estimateRequest) estimating = false;
    }
  }

  function compactNumber(value) {
    const number = Math.max(0, Number(value) || 0);
    if (number >= 1000) return `${(number / 1000).toFixed(number >= 10000 ? 0 : 1)} тыс.`;
    return `${Math.round(number)}`;
  }

  function timeValue(seconds) {
    const value = Math.max(0, Number(seconds) || 0);
    return value < 60 ? `${Math.round(value)} сек` : `${Math.ceil(value / 60)} мин`;
  }

  function timeRange(value) {
    return `${timeValue(value.low)}–${timeValue(value.high)}`;
  }

  function tokenRange() {
    const low = estimate.input_tokens.low + estimate.output_tokens.low;
    const high = estimate.input_tokens.high + estimate.output_tokens.high;
    return `${compactNumber(low)}–${compactNumber(high)}`;
  }

  function partLabel(value) {
    const last = value % 10;
    const lastTwo = value % 100;
    if (last === 1 && lastTwo !== 11) return `${value} часть`;
    if (last >= 2 && last <= 4 && (lastTwo < 12 || lastTwo > 14)) return `${value} части`;
    return `${value} частей`;
  }

  function requestLabel(value) {
    const last = value % 10;
    const lastTwo = value % 100;
    if (last === 1 && lastTwo !== 11) return `${value} запрос`;
    if (last >= 2 && last <= 4 && (lastTwo < 12 || lastTwo > 14)) return `${value} запроса`;
    return `${value} запросов`;
  }

  function costRange(cost) {
    if (cost.free) return 'Бесплатно';
    if (!cost.known) return 'Цена неизвестна';
    if (cost.high < 0.01) return '< $0.01';
    return `$${cost.low.toFixed(2)}–$${cost.high.toFixed(2)}`;
  }
</script>

<section class="summary-view" aria-live="polite">
  <header class="view-head">
    <div>
      <h3>Резюме встречи</h3>
      <p>Краткое содержание, решения и задачи — одним текстом</p>
    </div>
    {#if $analysis}
      <div class="actions">
        <button class="subtle" on:click={analyze} disabled={analyzing || asking}><RefreshCw size={15} />Обновить</button>
        <button class="primary" on:click={saveAnalysis} disabled={analyzing || asking}><Save size={15} />Сохранить</button>
      </div>
    {/if}
  </header>

  {#if analyzing}
    <div class="loading-state">
      <div class="loading-copy">
        <span class="spark"><Sparkles size={21} /></span>
        <div>
          <strong>Создаём резюме</strong>
          <span>Анализируем только содержание текущего транскрипта</span>
          {#if estimate}<small>Обычно {timeRange(estimate.seconds)} · {requestLabel(estimate.requests)}</small>{/if}
        </div>
        {#if $analysisProgress[1]}<b>{$analysisProgress[0]}/{$analysisProgress[1]}</b>{/if}
      </div>
      <div class="progress"><span style={`width: ${$analysisProgress[1] ? ($analysisProgress[0] / $analysisProgress[1]) * 100 : 18}%`}></span></div>
      <div class="skeleton-lines" aria-hidden="true">
        <div></div>
        <div></div>
        <div></div>
        <div></div>
      </div>
    </div>
  {:else if $analysisError}
    <div class="empty-state error-state">
      <div class="empty-icon">!</div>
      <h4>Не удалось создать резюме</h4>
      <p>{$analysisError}</p>
      <div class="empty-actions">
        <button class="primary" on:click={analyze} disabled={asking}><RefreshCw size={15} />Повторить</button>
        {#if showSettings}<button class="subtle" on:click={() => settingsOpen.set(true)}><Settings2 size={15} />Настройки</button>{/if}
      </div>
    </div>
  {:else if !$analysis}
    <div class="empty-state">
      <span class="empty-spark"><Sparkles size={28} /></span>
      <h4>Соберите итоги встречи</h4>
      <p>OpenRouter выделит краткое содержание, решения, задачи, ключевые вопросы и главы с таймкодами.</p>
      <div class="estimate-card" aria-busy={estimating}>
        {#if estimating && !estimate}
          <span class="estimate-loading"><RefreshCw class="spin" size={15} />Считаем объём и стоимость…</span>
        {:else if estimate}
          <div>
            <span><Layers3 size={15} />Объём</span>
            <strong>{partLabel(estimate.parts)} · {requestLabel(estimate.requests)}</strong>
          </div>
          <div>
            <span><Clock3 size={15} />Обычно</span>
            <strong>{timeRange(estimate.seconds)}</strong>
          </div>
          <div>
            <span><Coins size={15} />Стоимость</span>
            <strong>{costRange(estimate.cost_usd)}</strong>
          </div>
          <small>≈ {tokenRange()} токенов. Очередь модели и повторные запросы могут увеличить время и цену.</small>
        {:else}
          <span class="estimate-loading">Оценка временно недоступна</span>
        {/if}
      </div>
      <button class="primary create" on:click={analyze} disabled={asking}><Sparkles size={16} />Создать резюме</button>
      <small>Транскрипт будет отправлен выбранной облачной модели</small>
    </div>
  {:else}
    <div class="summary-content">
      <article class="summary-document">
        <section class="summary-section">
          <h4>Краткое содержание</h4>
          <p>{$analysis.summary || 'Краткое содержание не сформировано.'}</p>
        </section>

        <section class="summary-section">
          <h4>Решения</h4>
          {#if ($analysis.decisions || []).length}
            <ul>
              {#each $analysis.decisions || [] as item}
                <li>
                  {#if itemTimestamp(item)}<button class="timestamp" on:click={() => goToTranscript(item)} title="Открыть в транскрипте">[{itemTimestamp(item)}]</button>{/if}
                  <span>{item.text}</span>
                </li>
              {/each}
            </ul>
          {:else}<p class="nothing">Не зафиксированы.</p>{/if}
        </section>

        <section class="summary-section">
          <h4>Задачи и ответственные</h4>
          {#if ($analysis.tasks || []).length}
            <ul>
              {#each $analysis.tasks || [] as item}
                <li>
                  <div>
                    {#if itemTimestamp(item)}<button class="timestamp" on:click={() => goToTranscript(item)} title="Открыть в транскрипте">[{itemTimestamp(item)}]</button>{/if}
                    <span>{item.text}</span>
                  </div>
                  {#if item.assignee || item.deadline}
                    <span class="item-meta">
                      {#if item.assignee}Ответственный: {item.assignee}{/if}{#if item.assignee && item.deadline} · {/if}{#if item.deadline}Срок: {item.deadline}{/if}
                    </span>
                  {/if}
                </li>
              {/each}
            </ul>
          {:else}<p class="nothing">Не зафиксированы.</p>{/if}
        </section>

        <section class="summary-section">
          <h4>Ключевые вопросы</h4>
          {#if ($analysis.questions || []).length}
            <ul>
              {#each $analysis.questions || [] as item}
                <li>
                  {#if itemTimestamp(item)}<button class="timestamp" on:click={() => goToTranscript(item)} title="Открыть в транскрипте">[{itemTimestamp(item)}]</button>{/if}
                  <span>{item.text}</span>
                </li>
              {/each}
            </ul>
          {:else}<p class="nothing">Не зафиксированы.</p>{/if}
        </section>

        <section class="summary-section">
          <h4>Главы встречи</h4>
          {#if ($analysis.chapters || []).length}
            <ol class="chapters">
              {#each $analysis.chapters || [] as chapter}
                <li>
                  <div>
                    {#if itemTimestamp(chapter)}<button class="timestamp" on:click={() => goToTranscript(chapter)} title="Открыть в транскрипте">[{itemTimestamp(chapter)}]</button>{/if}
                    <strong>{chapter.title}</strong>
                  </div>
                  {#if chapter.summary}<p>{chapter.summary}</p>{/if}
                </li>
              {/each}
            </ol>
          {:else}<p class="nothing">Не сформированы.</p>{/if}
        </section>

        <footer class="model">Модель: {$analysis.model_name || $analysis.model || 'не указана'}{#if $analysis.parts > 1} · частей: {$analysis.parts}{/if}</footer>
      </article>
    </div>
  {/if}
</section>

<style>
  .summary-view { flex: 1; min-width: 0; min-height: 0; padding: 18px; display: flex; flex-direction: column; }
  .view-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 18px; flex: 0 0 auto; }
  h3 { margin: 0; font-size: var(--font-size-heading); line-height: var(--line-height-tight); }
  .view-head p { margin: 4px 0 0; color: var(--text-dim); font-size: var(--font-size-control); }
  .actions, .empty-actions { display: flex; gap: 7px; }
  button { min-height: 32px; padding: 0 11px; display: inline-flex; align-items: center; justify-content: center; gap: 6px; font-size: var(--font-size-control); }
  button:disabled { opacity: 0.45; cursor: default; }
  .primary { background: var(--accent); color: #fff; }
  .primary:hover:not(:disabled) { background: var(--accent-hover); }
  .subtle { border: 1px solid var(--border); background: var(--bg-elev-2); color: var(--text); }
  .empty-state { width: min(560px, 94%); margin: auto; display: flex; flex-direction: column; align-items: center; text-align: center; }
  .empty-spark, .spark { width: 54px; height: 54px; display: inline-flex; align-items: center; justify-content: center; border-radius: 16px; background: rgba(99, 102, 241, 0.14); color: var(--accent-hover); }
  .empty-state h4 { margin: 16px 0 7px; font-size: var(--font-size-heading); line-height: var(--line-height-tight); }
  .empty-state p { margin: 0; color: var(--text-dim); font-size: var(--font-size-body); line-height: var(--line-height-body); }
  .empty-state .create { margin-top: 18px; min-height: 38px; padding: 0 15px; }
  .empty-state small { margin-top: 10px; color: var(--text-dim); font-size: var(--font-size-caption); }
  .estimate-card { width: 100%; min-height: 88px; margin-top: 18px; padding: 12px; display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; border: 1px solid var(--border); border-radius: 11px; background: var(--surface-subtle); text-align: left; }
  .estimate-card > div { min-width: 0; display: flex; flex-direction: column; gap: 4px; }
  .estimate-card > div > span { display: flex; align-items: center; gap: 5px; color: var(--text-dim); font-size: var(--font-size-caption); }
  .estimate-card strong { font-size: var(--font-size-control); line-height: var(--line-height-tight); }
  .estimate-card > small { grid-column: 1 / -1; margin: 0; line-height: 1.4; }
  .estimate-loading { grid-column: 1 / -1; align-self: center; display: flex; align-items: center; justify-content: center; gap: 7px; color: var(--text-dim); font-size: var(--font-size-control); }
  .error-state .empty-icon { width: 46px; height: 46px; display: grid; place-items: center; border-radius: 50%; background: rgba(185, 73, 73, 0.14); color: var(--danger-text); font-size: var(--font-size-page-title); font-weight: var(--font-weight-bold); }
  .error-state .empty-actions { margin-top: 17px; }
  .loading-state { margin-top: 18px; overflow: hidden; }
  .loading-copy { display: flex; align-items: center; gap: 12px; }
  .loading-copy .spark { width: 42px; height: 42px; border-radius: 12px; }
  .loading-copy div { display: flex; flex-direction: column; gap: 3px; }
  .loading-copy strong { font-size: var(--font-size-subheading); line-height: var(--line-height-tight); }
  .loading-copy span { color: var(--text-dim); font-size: var(--font-size-control); }
  .loading-copy small { margin-top: 2px; color: var(--text-dim); font-size: var(--font-size-caption); }
  .loading-copy b { margin-left: auto; color: var(--text-dim); font-size: var(--font-size-control); }
  .progress { height: 4px; margin: 14px 0 16px; overflow: hidden; border-radius: 999px; background: var(--bg-elev-2); }
  .progress span { display: block; height: 100%; min-width: 12%; border-radius: inherit; background: var(--accent); transition: width 0.25s; }
  .skeleton-lines { display: flex; flex-direction: column; gap: 11px; }
  .skeleton-lines div { height: 13px; border-radius: 999px; background: linear-gradient(100deg, var(--bg-elev-2) 25%, rgba(99, 102, 241, 0.09) 42%, var(--bg-elev-2) 58%); background-size: 220% 100%; animation: shimmer 1.4s infinite; }
  .skeleton-lines div:nth-child(1) { width: 42%; }
  .skeleton-lines div:nth-child(2) { width: 94%; }
  .skeleton-lines div:nth-child(3) { width: 86%; }
  .skeleton-lines div:nth-child(4) { width: 68%; }
  .summary-content { min-height: 0; margin-top: 16px; padding-right: 6px; overflow-y: auto; user-select: text; }
  .summary-document { width: min(760px, 100%); margin: 0 auto; }
  .summary-section { padding: 18px 2px; border-top: 1px solid var(--border); }
  .summary-section:first-child { padding-top: 2px; border-top: none; }
  .summary-section h4 { margin: 0 0 9px; font-size: var(--font-size-subheading); line-height: var(--line-height-tight); }
  .summary-section p { margin: 0; white-space: pre-wrap; font-size: var(--font-size-body); line-height: var(--line-height-body); }
  .summary-section ul, .summary-section ol { margin: 0; padding-left: 22px; }
  .summary-section li { margin: 7px 0; padding-left: 3px; font-size: var(--font-size-body); line-height: var(--line-height-body); }
  .summary-section li:first-child { margin-top: 0; }
  .summary-section li:last-child { margin-bottom: 0; }
  .timestamp { min-height: auto; margin: 0 4px 0 0; padding: 0; border: none; background: transparent; color: var(--accent-hover); font-size: var(--font-size-caption); font-variant-numeric: tabular-nums; vertical-align: baseline; }
  .timestamp:hover { text-decoration: underline; }
  .item-meta { display: block; margin-top: 2px; color: var(--text-dim); font-size: var(--font-size-caption); }
  .chapters li + li { margin-top: 12px; }
  .chapters p { margin-top: 2px; color: var(--text-dim); }
  .nothing { color: var(--text-dim); font-size: var(--font-size-control); }
  .model { padding: 12px 2px 2px; border-top: 1px solid var(--border); color: var(--text-dim); font-size: var(--font-size-micro); }
  @keyframes shimmer { to { background-position-x: -220%; } }
  :global(.spin) { animation: spin 1s linear infinite; }
  @keyframes spin { to { transform: rotate(360deg); } }
</style>

<script>
  import { Clock3, RefreshCw, Save, Settings2, Sparkles } from 'lucide-svelte';
  import {
    analysis, analysisState, analysisError, analysisProgress,
    questionState, settingsOpen,
  } from '../lib/store.js';
  import { analyze, saveAnalysis } from '../lib/recorder.js';
  import { goToTranscript, itemTimestamp } from '../lib/meeting.js';

  $: analyzing = $analysisState === 'running';
  $: asking = $questionState === 'running';
  $: showSettings = ($analysisError || '').toLocaleLowerCase().includes('openrouter')
    || ($analysisError || '').toLocaleLowerCase().includes('privacy')
    || ($analysisError || '').toLocaleLowerCase().includes('настрой');
</script>

<section class="summary-view" aria-live="polite">
  <header class="view-head">
    <div>
      <h3>Резюме встречи</h3>
      <p>Решения, задачи и важные темы — отдельно от исходного текста</p>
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
        </div>
        {#if $analysisProgress[1]}<b>{$analysisProgress[0]}/{$analysisProgress[1]}</b>{/if}
      </div>
      <div class="progress"><span style={`width: ${$analysisProgress[1] ? ($analysisProgress[0] / $analysisProgress[1]) * 100 : 18}%`}></span></div>
      <div class="skeleton-grid">
        <div class="skeleton wide"></div>
        <div class="skeleton"></div>
        <div class="skeleton"></div>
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
      <button class="primary create" on:click={analyze} disabled={asking}><Sparkles size={16} />Создать резюме</button>
      <small>Транскрипт будет отправлен выбранной облачной модели</small>
    </div>
  {:else}
    <div class="summary-content">
      <article class="summary-card hero">
        <div class="section-title"><span class="marker accent">✦</span><h4>Кратко</h4></div>
        <p>{$analysis.summary || 'Краткое содержание не сформировано.'}</p>
      </article>

      <div class="summary-grid">
        <article class="summary-card">
          <div class="section-title"><span class="marker green">✓</span><h4>Решения</h4><b>{($analysis.decisions || []).length}</b></div>
          <div class="items">
            {#each $analysis.decisions || [] as item}
              <div class="summary-item">
                {#if itemTimestamp(item)}<button class="timestamp" on:click={() => goToTranscript(item)} title="Открыть в транскрипте"><Clock3 size={12} />{itemTimestamp(item)}</button>{/if}
                <span>{item.text}</span>
              </div>
            {:else}<div class="nothing">Не зафиксированы</div>{/each}
          </div>
        </article>

        <article class="summary-card">
          <div class="section-title"><span class="marker blue">→</span><h4>Задачи и ответственные</h4><b>{($analysis.tasks || []).length}</b></div>
          <div class="items">
            {#each $analysis.tasks || [] as item}
              <div class="summary-item task">
                <div>
                  {#if itemTimestamp(item)}<button class="timestamp" on:click={() => goToTranscript(item)} title="Открыть в транскрипте"><Clock3 size={12} />{itemTimestamp(item)}</button>{/if}
                  <span>{item.text}</span>
                </div>
                {#if item.assignee || item.deadline}
                  <div class="tags">
                    {#if item.assignee}<span>{item.assignee}</span>{/if}
                    {#if item.deadline}<span>Срок: {item.deadline}</span>{/if}
                  </div>
                {/if}
              </div>
            {:else}<div class="nothing">Не зафиксированы</div>{/each}
          </div>
        </article>

        <article class="summary-card">
          <div class="section-title"><span class="marker amber">?</span><h4>Ключевые вопросы</h4><b>{($analysis.questions || []).length}</b></div>
          <div class="items">
            {#each $analysis.questions || [] as item}
              <div class="summary-item">
                {#if itemTimestamp(item)}<button class="timestamp" on:click={() => goToTranscript(item)} title="Открыть в транскрипте"><Clock3 size={12} />{itemTimestamp(item)}</button>{/if}
                <span>{item.text}</span>
              </div>
            {:else}<div class="nothing">Не зафиксированы</div>{/each}
          </div>
        </article>

        <article class="summary-card">
          <div class="section-title"><span class="marker violet">§</span><h4>Главы встречи</h4><b>{($analysis.chapters || []).length}</b></div>
          <div class="items chapters">
            {#each $analysis.chapters || [] as chapter}
              <div class="summary-item chapter">
                {#if itemTimestamp(chapter)}<button class="timestamp" on:click={() => goToTranscript(chapter)} title="Открыть в транскрипте"><Clock3 size={12} />{itemTimestamp(chapter)}</button>{/if}
                <div><strong>{chapter.title}</strong>{#if chapter.summary}<p>{chapter.summary}</p>{/if}</div>
              </div>
            {:else}<div class="nothing">Не сформированы</div>{/each}
          </div>
        </article>
      </div>

      <footer class="model">Модель: {$analysis.model || 'не указана'}{#if $analysis.parts > 1} · частей: {$analysis.parts}{/if}</footer>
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
  .empty-state { width: min(470px, 90%); margin: auto; display: flex; flex-direction: column; align-items: center; text-align: center; }
  .empty-spark, .spark { width: 54px; height: 54px; display: inline-flex; align-items: center; justify-content: center; border-radius: 16px; background: rgba(99, 102, 241, 0.14); color: var(--accent-hover); }
  .empty-state h4 { margin: 16px 0 7px; font-size: var(--font-size-heading); line-height: var(--line-height-tight); }
  .empty-state p { margin: 0; color: var(--text-dim); font-size: var(--font-size-body); line-height: var(--line-height-body); }
  .empty-state .create { margin-top: 18px; min-height: 38px; padding: 0 15px; }
  .empty-state small { margin-top: 10px; color: var(--text-dim); font-size: var(--font-size-caption); }
  .error-state .empty-icon { width: 46px; height: 46px; display: grid; place-items: center; border-radius: 50%; background: rgba(185, 73, 73, 0.14); color: var(--danger-text); font-size: var(--font-size-page-title); font-weight: var(--font-weight-bold); }
  .error-state .empty-actions { margin-top: 17px; }
  .loading-state { margin-top: 18px; overflow: hidden; }
  .loading-copy { display: flex; align-items: center; gap: 12px; }
  .loading-copy .spark { width: 42px; height: 42px; border-radius: 12px; }
  .loading-copy div { display: flex; flex-direction: column; gap: 3px; }
  .loading-copy strong { font-size: var(--font-size-subheading); line-height: var(--line-height-tight); }
  .loading-copy span { color: var(--text-dim); font-size: var(--font-size-control); }
  .loading-copy b { margin-left: auto; color: var(--text-dim); font-size: var(--font-size-control); }
  .progress { height: 4px; margin: 14px 0 16px; overflow: hidden; border-radius: 999px; background: var(--bg-elev-2); }
  .progress span { display: block; height: 100%; min-width: 12%; border-radius: inherit; background: var(--accent); transition: width 0.25s; }
  .skeleton-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 11px; }
  .skeleton { min-height: 150px; border-radius: 11px; background: linear-gradient(100deg, var(--bg-elev-2) 25%, rgba(99, 102, 241, 0.09) 42%, var(--bg-elev-2) 58%); background-size: 220% 100%; animation: shimmer 1.4s infinite; }
  .skeleton.wide { grid-column: 1 / -1; min-height: 100px; }
  .summary-content { min-height: 0; margin-top: 16px; padding-right: 6px; overflow-y: auto; user-select: text; }
  .summary-grid { margin-top: 11px; display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); align-items: start; gap: 11px; }
  .summary-card { padding: 14px; border: 1px solid var(--border); border-radius: 11px; background: var(--bg-elev-2); }
  .summary-card.hero { background: linear-gradient(135deg, rgba(99, 102, 241, 0.12), var(--bg-elev-2) 60%); }
  .summary-card.hero > p { margin: 10px 0 0; white-space: pre-wrap; font-size: var(--font-size-body); line-height: var(--line-height-body); }
  .section-title { display: flex; align-items: center; gap: 8px; }
  .section-title h4 { margin: 0; font-size: var(--font-size-body); font-weight: var(--font-weight-semibold); }
  .section-title b { margin-left: auto; min-width: 20px; height: 20px; display: grid; place-items: center; border-radius: 999px; background: var(--surface-chip); color: var(--text-dim); font-size: var(--font-size-micro); }
  .marker { width: 23px; height: 23px; display: grid; place-items: center; border-radius: 7px; font-size: var(--font-size-control); font-weight: var(--font-weight-bold); }
  .marker.accent, .marker.violet { background: rgba(99, 102, 241, 0.15); color: var(--accent-hover); }
  .marker.green { background: rgba(76, 175, 120, 0.14); color: var(--success-text); }
  .marker.blue { background: rgba(62, 142, 208, 0.14); color: var(--info-text); }
  .marker.amber { background: rgba(224, 164, 88, 0.14); color: var(--warning-text); }
  .items { margin-top: 10px; display: flex; flex-direction: column; gap: 8px; }
  .summary-item { padding-top: 8px; border-top: 1px solid rgba(154, 163, 178, 0.12); font-size: var(--font-size-body); line-height: var(--line-height-body); }
  .summary-item:first-child { padding-top: 0; border-top: none; }
  .summary-item.task > div:first-child { display: block; }
  .timestamp { min-height: 22px; margin: 0 7px 3px 0; padding: 0 6px; border: 1px solid rgba(99, 102, 241, 0.25); border-radius: 6px; background: rgba(99, 102, 241, 0.1); color: var(--accent-hover); font-size: var(--font-size-caption); font-variant-numeric: tabular-nums; vertical-align: middle; }
  .timestamp:hover { border-color: var(--accent); }
  .tags { margin-top: 6px; display: flex; gap: 5px; flex-wrap: wrap; }
  .tags span { padding: 2px 7px; border-radius: 999px; background: var(--surface-chip); color: var(--text-dim); font-size: var(--font-size-caption); }
  .chapter { display: flex; align-items: flex-start; }
  .chapter p { margin: 2px 0 0; color: var(--text-dim); }
  .nothing { color: var(--text-dim); font-size: var(--font-size-control); }
  .model { padding: 12px 2px 2px; color: var(--text-dim); font-size: var(--font-size-micro); }
  @keyframes shimmer { to { background-position-x: -220%; } }
  @media (max-width: 980px) { .summary-grid { grid-template-columns: 1fr; } }
</style>

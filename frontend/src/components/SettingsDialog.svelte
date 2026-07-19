<script>
  import { settingsOpen, settings } from '../lib/store.js';
  import { call, showToast } from '../lib/bridge.js';
  import {
    Cpu,
    Check,
    Eye,
    EyeOff,
    KeyRound,
    Loader,
    RefreshCw,
    Save,
    Settings2,
    Trash2,
    X,
  } from 'lucide-svelte';

  const RANDOM_MODEL = 'openrouter/free';
  const CUSTOM_MODEL = '__custom__';

  let activeSection = 'models';
  let activeProvider = null;
  // Accordion: clicking a provider button expands its settings panel and
  // collapses any other; clicking the open one again collapses it (null).
  // Starts collapsed so the AI-models section shows only the button column.
  function toggleProvider(key) {
    activeProvider = activeProvider === key ? null : key;
  }
  // Ordered provider list. Each renders as a self-contained accordion item so
  // its settings panel unfolds directly beneath the button (scales to many).
  const providers = [
    { key: 'openrouter', label: 'Open Router' },
    { key: 'openai', label: 'OpenAI' },
    { key: 'deepseek', label: 'DeepSeek API' },
    { key: 'ollama', label: 'Ollama' },
    { key: 'custom', label: 'Custom API' },
  ];
  let groq = '';
  let hf = '';
  let openrouter = '';
  let groqReal = '';
  let hfReal = '';
  let openrouterReal = '';
  let showGroq = false;
  let showHf = false;
  let showOpenrouter = false;
  let saving = false;
  let groqStatus = null;
  let hfStatus = null;
  let openrouterStatus = null;
  let openrouterModel = RANDOM_MODEL;
  let openrouterModelChoice = RANDOM_MODEL;
  let openrouterModels = [{
    id: RANDOM_MODEL,
    name: 'Автоматически — случайная бесплатная модель',
    context_length: null,
    is_free: true,
    prompt_price: 0,
    completion_price: 0,
    supports_structured_output: true,
  }];
  let modelSearch = '';
  let modelQuery = '';
  let modelKind = 'all';
  let modelSort = 'name';
  let catalogFreeCount = 0;
  let catalogPaidCount = 0;
  let freeModels = [];
  let paidModels = [];
  let selectedOpenrouterModel = null;
  let selectedModelOutsideFilter = false;
  let selectedModelIsPaid = false;
  let modelListLoading = false;
  let modelListError = '';

  $: modelQuery = modelSearch.trim().toLowerCase();
  $: catalogFreeCount = openrouterModels.filter((model) => (
    model.id !== RANDOM_MODEL && model.is_free
  )).length;
  $: catalogPaidCount = openrouterModels.filter((model) => !model.is_free).length;
  $: freeModels = visibleModels(
    true,
    openrouterModels,
    modelKind,
    modelQuery,
    modelSort,
  );
  $: paidModels = visibleModels(
    false,
    openrouterModels,
    modelKind,
    modelQuery,
    modelSort,
  );
  $: selectedOpenrouterModel = openrouterModels.find((model) => model.id === openrouterModel) || null;
  $: selectedModelOutsideFilter = Boolean(
    selectedOpenrouterModel
    && selectedOpenrouterModel.id !== RANDOM_MODEL
    && ![...freeModels, ...paidModels].some((model) => model.id === selectedOpenrouterModel.id)
  );
  $: selectedModelIsPaid = selectedOpenrouterModel
    ? !selectedOpenrouterModel.is_free
    : openrouterModelChoice === CUSTOM_MODEL
      && openrouterModel !== RANDOM_MODEL
      && !openrouterModel.endsWith(':free');

  async function load() {
    const c = await call('get_credentials');
    groqReal = (c && c.GROQ_API_KEY) || '';
    hfReal = (c && c.HF_TOKEN) || '';
    openrouterReal = (c && c.OPENROUTER_API_KEY) || '';
    groq = '';
    hf = '';
    openrouter = '';
    showGroq = false;
    showHf = false;
    showOpenrouter = false;
    activeSection = 'models';
    activeProvider = null;
    modelSearch = '';
    modelKind = 'all';
    modelSort = 'name';
    openrouterModel = $settings.openrouter_model || RANDOM_MODEL;
    syncOpenrouterModelChoice();
    await loadOpenrouterModels(false);
  }
  $: if ($settingsOpen) load();

  function mask(v) {
    if (!v) return '';
    if (v.length <= 8) return `${v.slice(0, 2)}••••`;
    return `${v.slice(0, 4)}••••${v.slice(-4)}`;
  }

  function setStatus(payload) {
    groqStatus = (groq || groqReal) && payload?.groq ? payload.groq : null;
    hfStatus = (hf || hfReal) && payload?.hf ? payload.hf : null;
    openrouterStatus = (openrouter || openrouterReal) && payload?.openrouter
      ? payload.openrouter : null;
  }

  async function saveKeys() {
    if (saving) return;
    saving = true;
    groqStatus = hfStatus = openrouterStatus = null;
    const r = await call('save_credentials', groq, hf, openrouter);
    saving = false;
    if (!r.ok) {
      showToast(`Ошибка сохранения: ${r.error}`, 'error');
      return;
    }
    setStatus(r);
    // Refresh the masked "stored" values so the hint stays accurate if the
    // status row is later cleared. Empty field => kept existing (already current).
    if (groq) groqReal = groq;
    if (hf) hfReal = hf;
    if (openrouter) openrouterReal = openrouter;
    const okAll = (!groqReal || r.groq.ok)
      && (!hfReal || r.hf.ok)
      && (!openrouterReal || r.openrouter.ok);
    showToast(okAll ? 'Ключи сохранены и проверены ✓' : 'Сохранено, но есть проблемы с ключами', okAll ? 'ok' : 'warn');
  }

  async function checkOnly() {
    if (saving) return;
    saving = true;
    const r = await call('verify_credentials', groq, hf, openrouter);
    saving = false;
    setStatus(r);
    showToast('Проверка завершена', 'info');
  }

  async function del(name) {
    const r = await call('delete_credential', name);
    if (r.ok) {
      if (name === 'GROQ_API_KEY') { groq = ''; groqReal = ''; groqStatus = null; }
      else if (name === 'HF_TOKEN') { hf = ''; hfReal = ''; hfStatus = null; }
      else { openrouter = ''; openrouterReal = ''; openrouterStatus = null; }
      showToast('Ключ удалён', 'info');
    } else {
      showToast(r.error || 'Ошибка', 'error');
    }
  }

  function revealGroq() {
    showGroq = !showGroq;
    if (showGroq && !groq && groqReal) groq = groqReal;
  }
  function revealHf() {
    showHf = !showHf;
    if (showHf && !hf && hfReal) hf = hfReal;
  }
  function revealOpenrouter() {
    showOpenrouter = !showOpenrouter;
    if (showOpenrouter && !openrouter && openrouterReal) openrouter = openrouterReal;
  }

  function syncOpenrouterModelChoice() {
    openrouterModelChoice = openrouterModels.some((model) => model.id === openrouterModel)
      ? openrouterModel
      : CUSTOM_MODEL;
  }

  function modelMatches(model, query) {
    if (!query) return true;
    return `${model.name || ''} ${model.id}`.toLowerCase().includes(query);
  }

  function compareModels(left, right, sortMode) {
    const byName = () => (left.name || left.id).localeCompare(
      right.name || right.id,
      ['ru', 'en'],
      { sensitivity: 'base' },
    );
    if (sortMode === 'context') {
      return Number(right.context_length || 0) - Number(left.context_length || 0)
        || byName();
    }
    if (sortMode === 'price') {
      const leftPrice = Number(left.prompt_price || 0) + Number(left.completion_price || 0);
      const rightPrice = Number(right.prompt_price || 0) + Number(right.completion_price || 0);
      return leftPrice - rightPrice || byName();
    }
    if (sortMode === 'reliability') {
      return Number(Boolean(right.supports_structured_output))
        - Number(Boolean(left.supports_structured_output))
        || Number(right.context_length || 0) - Number(left.context_length || 0)
        || byName();
    }
    return byName();
  }

  function visibleModels(isFree, models, kind, query, sortMode) {
    return models
      .filter((model) => model.id !== RANDOM_MODEL && Boolean(model.is_free) === isFree)
      .filter(() => kind === 'all' || (kind === 'free') === isFree)
      .filter((model) => modelMatches(model, query))
      .sort((left, right) => compareModels(left, right, sortMode));
  }

  function formatPrice(value) {
    const price = Number(value || 0);
    const digits = price >= 1 ? 2 : price >= 0.01 ? 3 : 4;
    return price.toFixed(digits).replace(/0+$/, '').replace(/\.$/, '') || '0';
  }

  function pluralizeModels(count, one, few, many) {
    const lastTwo = count % 100;
    const last = count % 10;
    if (lastTwo >= 11 && lastTwo <= 14) return many;
    if (last === 1) return one;
    if (last >= 2 && last <= 4) return few;
    return many;
  }

  function modelLabel(model) {
    if (model.id === RANDOM_MODEL) return model.name;
    const context = Number(model.context_length || 0);
    const contextLabel = context ? ` · ${Math.round(context / 1000)}K` : '';
    const priceLabel = model.is_free
      ? ' · бесплатно'
      : ` · $${formatPrice(model.prompt_price)}/$${formatPrice(model.completion_price)}`;
    return `${model.name || model.id}${contextLabel}${priceLabel}`;
  }

  function paidModelMessage(model) {
    const price = model
      ? `Текущий тариф: $${formatPrice(model.prompt_price)} за 1M входных и $${formatPrice(model.completion_price)} за 1M выходных токенов.`
      : 'Тариф этой модели не загружен — проверьте его на OpenRouter.';
    return `Вы выбрали платную модель OpenRouter. ${price}\n\nРезюме и ответы на вопросы будут расходовать баланс. Продолжить?`;
  }

  function confirmPaidModel(modelId) {
    const model = openrouterModels.find((item) => item.id === modelId) || null;
    const isPaid = model
      ? !model.is_free
      : modelId !== RANDOM_MODEL && !modelId.endsWith(':free');
    return !isPaid || window.confirm(paidModelMessage(model));
  }

  async function loadOpenrouterModels(forceRefresh) {
    if (modelListLoading) return;
    modelListLoading = true;
    modelListError = '';
    const r = await call('list_openrouter_models', forceRefresh);
    modelListLoading = false;
    openrouterModels = Array.isArray(r?.models) ? r.models : [];
    modelListError = r?.ok ? '' : (r?.error || 'Не удалось загрузить список моделей');
    syncOpenrouterModelChoice();
  }

  async function chooseOpenrouterModel() {
    if (openrouterModelChoice === CUSTOM_MODEL) return;
    openrouterModel = openrouterModelChoice;
    await saveOpenrouterModel(true);
  }

  async function saveOpenrouterModel(requirePaidConfirmation = false) {
    openrouterModel = openrouterModel.trim();
    if (requirePaidConfirmation && !confirmPaidModel(openrouterModel)) {
      openrouterModel = $settings.openrouter_model || RANDOM_MODEL;
      syncOpenrouterModelChoice();
      return;
    }
    const r = await call('set_openrouter_model', openrouterModel);
    if (!r.ok) {
      openrouterModel = $settings.openrouter_model || RANDOM_MODEL;
      syncOpenrouterModelChoice();
      showToast(r.error, 'error');
      return;
    }
    openrouterModel = r.model;
    syncOpenrouterModelChoice();
    settings.update((s) => ({ ...s, openrouter_model: r.model }));
  }

  async function setOpenrouterDataCollection(event) {
    const enabled = event.currentTarget.checked;
    if (enabled) {
      const confirmed = window.confirm(
        'Провайдер модели сможет хранить отправленный транскрипт и использовать его для обучения моделей. Разрешить?'
      );
      if (!confirmed) {
        event.currentTarget.checked = false;
        return;
      }
    }
    const r = await call('set_openrouter_data_collection', enabled);
    if (!r.ok) {
      event.currentTarget.checked = !enabled;
      showToast(r.error, 'error');
      return;
    }
    settings.update((s) => ({
      ...s,
      openrouter_allow_data_collection: r.enabled,
    }));
    showToast(
      r.enabled
        ? 'Обработка данных провайдерами разрешена'
        : 'Включён приватный режим OpenRouter',
      r.enabled ? 'warn' : 'ok',
    );
  }

  function setTheme(t) {
    settings.update((s) => ({ ...s, theme: t }));
    document.documentElement.setAttribute('data-theme', t);
    call('set_theme', t);
  }

  function setDeleteWav(e) {
    const checked = e.target.checked;
    settings.update((s) => ({ ...s, delete_wav_after: checked }));
    call('set_delete_wav', checked);
  }

  let liveChunkInput = 30;
  $: liveChunkInput = Number($settings.live_chunk_seconds) || 30;
  $: isRoom = Boolean($settings.mode) && $settings.mode.includes('Комната');

  function setLiveTranscription(event) {
    const checked = event.currentTarget.checked;
    settings.update((s) => ({ ...s, live_transcription: checked }));
    call('set_live_transcription', checked);
  }

  function setLiveChunkSeconds() {
    const value = Number(liveChunkInput);
    settings.update((s) => ({ ...s, live_chunk_seconds: value }));
    call('set_live_chunk_seconds', value);
  }

  function close() { settingsOpen.set(false); }
  function handleKeydown(event) {
    if (event.key === 'Escape') close();
  }
</script>

<svelte:window on:keydown={handleKeydown} />

{#if $settingsOpen}
  <div class="overlay">
    <button class="backdrop" on:click={close} aria-label="Закрыть настройки"></button>
    <div class="modal" role="dialog" aria-modal="true" aria-labelledby="settings-title">
      <div class="head">
        <div>
          <h2 id="settings-title">Настройки</h2>
          <p>Модели, доступы и поведение приложения</p>
        </div>
        <button class="icon close" on:click={close} aria-label="Закрыть"><X size={18} /></button>
      </div>

      <div class="settings-layout">
        <nav class="settings-nav" aria-label="Разделы настроек">
          <button
            class:active={activeSection === 'models'}
            on:click={() => activeSection = 'models'}
            aria-current={activeSection === 'models' ? 'page' : undefined}
          >
            <Cpu size={18} />
            <span><strong>ИИ-модели</strong><small>Резюме и вопросы</small></span>
          </button>
          <button
            class:active={activeSection === 'keys'}
            on:click={() => activeSection = 'keys'}
            aria-current={activeSection === 'keys' ? 'page' : undefined}
          >
            <KeyRound size={18} />
            <span><strong>API-ключи</strong><small>Доступ к сервисам</small></span>
          </button>
          <button
            class:active={activeSection === 'app'}
            on:click={() => activeSection = 'app'}
            aria-current={activeSection === 'app' ? 'page' : undefined}
          >
            <Settings2 size={18} />
            <span><strong>Приложение</strong><small>Тема и файлы</small></span>
          </button>
        </nav>

        <div class="settings-content">
          {#if activeSection === 'models'}
            <div class="provider-list" aria-label="Провайдеры ИИ-моделей">
              {#each providers as p (p.key)}
                <div class="provider-item">
                  <button
                    class="provider-btn"
                    class:open={activeProvider === p.key}
                    aria-expanded={activeProvider === p.key}
                    aria-controls={'provider-panel-' + p.key}
                    on:click={() => toggleProvider(p.key)}
                  >{p.label}</button>
                  {#if activeProvider === p.key}
                    <div class="provider-panel" id={'provider-panel-' + p.key}>
                      {#if p.key === 'openrouter'}
            <section>
              <div class="section-head">
                <div>
                  <h3>Модель для резюме и вопросов</h3>
                  <p>OpenRouter получает транскрипт только после вашего действия.</p>
                </div>
              </div>

              {#if !openrouterReal && !openrouter}
                <div class="setup-banner">
                  <div>
                    <strong>Сначала добавьте ключ OpenRouter</strong>
                    <span>Без него резюме и ответы на вопросы не запустятся.</span>
                  </div>
                  <button on:click={() => activeSection = 'keys'}>Добавить ключ</button>
                </div>
              {/if}

              <div class="current-model">
                <div>
                  <span>Используется сейчас</span>
                  <strong>{selectedOpenrouterModel?.name || openrouterModel}</strong>
                  {#if selectedOpenrouterModel && selectedOpenrouterModel.id !== RANDOM_MODEL}
                    <small>{selectedOpenrouterModel.id}</small>
                  {/if}
                </div>
                <span class="model-type" class:paid={selectedModelIsPaid}>
                  {selectedModelIsPaid ? 'Платная' : 'Бесплатная'}
                </span>
              </div>

              <div class="model-toolbar">
                <div class="kind-filter" aria-label="Фильтр моделей OpenRouter">
                  <button class:active={modelKind === 'all'} aria-pressed={modelKind === 'all'} on:click={() => modelKind = 'all'}>Все</button>
                  <button class:active={modelKind === 'free'} aria-pressed={modelKind === 'free'} on:click={() => modelKind = 'free'}>Бесплатные</button>
                  <button class:active={modelKind === 'paid'} aria-pressed={modelKind === 'paid'} on:click={() => modelKind = 'paid'}>Платные</button>
                </div>
                <label class="sort-control">
                  <span>Сортировка</span>
                  <select bind:value={modelSort} aria-label="Сортировка моделей OpenRouter">
                    <option value="name">По названию</option>
                    <option value="reliability">Сначала надёжные</option>
                    <option value="context">По контексту</option>
                    <option value="price">По цене</option>
                  </select>
                </label>
              </div>

              <div class="search-row">
                <input
                  id="openrouter-model-search"
                  class="model-search"
                  bind:value={modelSearch}
                  placeholder="Найти модель по названию или ID…"
                  aria-label="Поиск модели OpenRouter"
                />
                <button
                  class="icon refresh"
                  on:click={() => loadOpenrouterModels(true)}
                  disabled={modelListLoading}
                  aria-label="Обновить список моделей"
                  title="Обновить список моделей"
                >
                  <RefreshCw class={modelListLoading ? 'spin' : ''} size={16} />
                </button>
              </div>

              <label class="field-label" for="openrouter-model">Выбрать модель</label>
              <div class="model-row">
                <select
                  id="openrouter-model"
                  aria-label="Модель OpenRouter"
                  bind:value={openrouterModelChoice}
                  on:change={chooseOpenrouterModel}
                  disabled={modelListLoading}
                >
                  <option value={RANDOM_MODEL}>Автоматически — случайная бесплатная</option>
                  {#if selectedModelOutsideFilter}
                    <optgroup label="Текущая модель — вне фильтра">
                      <option value={selectedOpenrouterModel.id}>{modelLabel(selectedOpenrouterModel)}</option>
                    </optgroup>
                  {/if}
                  {#if freeModels.length}
                    <optgroup label="Бесплатные модели">
                      {#each freeModels as model (model.id)}
                        <option value={model.id}>{modelLabel(model)}</option>
                      {/each}
                    </optgroup>
                  {/if}
                  {#if paidModels.length}
                    <optgroup label="Платные — вход / выход за 1M токенов">
                      {#each paidModels as model (model.id)}
                        <option value={model.id}>{modelLabel(model)}</option>
                      {/each}
                    </optgroup>
                  {/if}
                  <option value={CUSTOM_MODEL}>Указать ID вручную…</option>
                </select>
              </div>
              {#if openrouterModelChoice === CUSTOM_MODEL}
                <input
                  class="model-input"
                  bind:value={openrouterModel}
                  on:change={() => saveOpenrouterModel(true)}
                  placeholder="provider/model"
                  aria-label="Идентификатор модели OpenRouter"
                />
              {/if}

              {#if modelListError}
                <div class="hint model-error">{modelListError}. Автовыбор и ручной ID доступны.</div>
              {:else}
                <div class="catalog-hint">
                  <span>{catalogFreeCount} {pluralizeModels(catalogFreeCount, 'бесплатная', 'бесплатные', 'бесплатных')}</span>
                  <span>{catalogPaidCount} {pluralizeModels(catalogPaidCount, 'платная', 'платные', 'платных')}</span>
                  <span>Под фильтр: {freeModels.length + paidModels.length}</span>
                </div>
              {/if}

              {#if selectedModelIsPaid}
                <div class="notice warning">
                  <strong>Платная модель</strong>
                  {#if selectedOpenrouterModel}
                    <span>${formatPrice(selectedOpenrouterModel.prompt_price)} вход / ${formatPrice(selectedOpenrouterModel.completion_price)} выход за 1M токенов.</span>
                  {:else}
                    <span>Проверьте актуальную цену выбранного ID на OpenRouter.</span>
                  {/if}
                </div>
              {/if}
              {#if (selectedOpenrouterModel && !selectedOpenrouterModel.supports_structured_output) || (!selectedOpenrouterModel && openrouterModelChoice === CUSTOM_MODEL)}
                <div class="notice">
                  <strong>Совместимый режим</strong>
                  <span>Строгий JSON не заявлен. Ответ проверяется автоматически, но иногда запрос потребуется повторить.</span>
                </div>
              {/if}

              <div class="privacy-card">
                <div>
                  <strong>Приватность OpenRouter</strong>
                  <span>
                    {$settings.openrouter_allow_data_collection
                      ? 'Провайдеру разрешено хранить данные и использовать их для обучения.'
                      : 'Хранение и обучение у провайдера запрещены.'}
                  </span>
                </div>
                <label class="checkbox privacy-consent">
                  <input
                    type="checkbox"
                    checked={$settings.openrouter_allow_data_collection}
                    on:change={setOpenrouterDataCollection}
                  />
                  Разрешить хранение и обучение
                </label>
                <button class="privacy-link" on:click={() => call('open_openrouter_privacy')}>
                  Настройки приватности OpenRouter
                </button>
              </div>
            </section>
                      {:else}
                        <section class="coming-soon">
                          <p>Этот провайдер появится в будущих версиях. Сейчас доступен только <strong>Open Router</strong> — откройте его, чтобы настроить модель для резюме и вопросов.</p>
                        </section>
                      {/if}
                    </div>
                  {/if}
                </div>
              {/each}
            </div>
          {:else if activeSection === 'keys'}
            <section>
              <div class="section-head">
                <div>
                  <h3>API-ключи</h3>
                  <p>Ключи хранятся локально на этом компьютере и не попадают в транскрипты.</p>
                </div>
              </div>

              <div class="key-card">
                <div class="key-head">
                  <div><strong>OpenRouter</strong><span>Резюме и вопросы по транскрипту</span></div>
                  <span class="saved-badge" class:ready={Boolean(openrouterReal)}>{openrouterReal ? 'Сохранён' : 'Не добавлен'}</span>
                </div>
                <div class="row">
                  <input id="openrouter" type={showOpenrouter ? 'text' : 'password'} bind:value={openrouter} placeholder={openrouterReal ? mask(openrouterReal) : 'sk-or-v1-…'} />
                  <button class="icon" on:click={revealOpenrouter} aria-label="Показать ключ OpenRouter" title="Показать ключ">
                    {#if showOpenrouter}<EyeOff size={16} />{:else}<Eye size={16} />{/if}
                  </button>
                  <button class="icon danger" on:click={() => del('OPENROUTER_API_KEY')} disabled={!openrouterReal} aria-label="Удалить ключ OpenRouter" title="Удалить ключ"><Trash2 size={16} /></button>
                </div>
                {#if openrouterStatus || saving}
                  <div class="status" class:ok={openrouterStatus?.ok} class:bad={openrouterStatus && !openrouterStatus.ok}>
                    {#if saving}<span class="spin"><Loader size={14} /></span>{:else if openrouterStatus?.ok}<Check size={14} />{:else if openrouterStatus}<X size={14} />{/if}
                    {saving ? 'Проверяем…' : openrouterStatus.message}
                  </div>
                {/if}
              </div>

              <div class="key-card">
                <div class="key-head">
                  <div><strong>Groq</strong><span>Быстрая облачная транскрибация</span></div>
                  <span class="saved-badge" class:ready={Boolean(groqReal)}>{groqReal ? 'Сохранён' : 'Не добавлен'}</span>
                </div>
                <div class="row">
                  <input id="groq" type={showGroq ? 'text' : 'password'} bind:value={groq} placeholder={groqReal ? mask(groqReal) : 'gsk_…'} />
                  <button class="icon" on:click={revealGroq} aria-label="Показать ключ Groq" title="Показать ключ">
                    {#if showGroq}<EyeOff size={16} />{:else}<Eye size={16} />{/if}
                  </button>
                  <button class="icon danger" on:click={() => del('GROQ_API_KEY')} disabled={!groqReal} aria-label="Удалить ключ Groq" title="Удалить ключ"><Trash2 size={16} /></button>
                </div>
                {#if groqStatus || saving}
                  <div class="status" class:ok={groqStatus?.ok} class:bad={groqStatus && !groqStatus.ok}>
                    {#if saving}<span class="spin"><Loader size={14} /></span>{:else if groqStatus?.ok}<Check size={14} />{:else if groqStatus}<X size={14} />{/if}
                    {saving ? 'Проверяем…' : groqStatus.message}
                  </div>
                {/if}
              </div>

              <div class="key-card">
                <div class="key-head">
                  <div><strong>Hugging Face</strong><span>Разделение говорящих в режиме «Комната»</span></div>
                  <span class="saved-badge" class:ready={Boolean(hfReal)}>{hfReal ? 'Сохранён' : 'Не добавлен'}</span>
                </div>
                <div class="row">
                  <input id="hf" type={showHf ? 'text' : 'password'} bind:value={hf} placeholder={hfReal ? mask(hfReal) : 'hf_…'} />
                  <button class="icon" on:click={revealHf} aria-label="Показать токен Hugging Face" title="Показать токен">
                    {#if showHf}<EyeOff size={16} />{:else}<Eye size={16} />{/if}
                  </button>
                  <button class="icon danger" on:click={() => del('HF_TOKEN')} disabled={!hfReal} aria-label="Удалить токен Hugging Face" title="Удалить токен"><Trash2 size={16} /></button>
                </div>
                {#if hfStatus || saving}
                  <div class="status" class:ok={hfStatus?.ok} class:bad={hfStatus && !hfStatus.ok}>
                    {#if saving}<span class="spin"><Loader size={14} /></span>{:else if hfStatus?.ok}<Check size={14} />{:else if hfStatus}<X size={14} />{/if}
                    {saving ? 'Проверяем…' : hfStatus.message}
                  </div>
                {/if}
              </div>

              <div class="actions">
                <button class="save" on:click={saveKeys} disabled={saving}><Save size={16} /> {saving ? 'Проверяем…' : 'Сохранить и проверить'}</button>
                <button class="check" on:click={checkOnly} disabled={saving}>Только проверить</button>
              </div>
            </section>
          {:else}
            <section>
              <div class="section-head">
                <div>
                  <h3>Приложение</h3>
                  <p>Внешний вид и управление исходными аудиофайлами.</p>
                </div>
              </div>

              <div class="preference-card">
                <div>
                  <strong>Тема</strong>
                  <span>Выберите комфортное оформление интерфейса.</span>
                </div>
                <div class="seg" aria-label="Тема приложения">
                  <button class:active={$settings.theme === 'dark'} on:click={() => setTheme('dark')}>Тёмная</button>
                  <button class:active={$settings.theme === 'light'} on:click={() => setTheme('light')}>Светлая</button>
                </div>
              </div>

              <div class="preference-card horizontal">
                <div>
                  <strong>Удалять исходные WAV</strong>
                  <span>После успешного сохранения транскрипта освобождать место на диске.</span>
                </div>
                <label class="checkbox compact">
                  <input type="checkbox" checked={$settings.delete_wav_after} on:change={setDeleteWav} />
                  {$settings.delete_wav_after ? 'Включено' : 'Выключено'}
                </label>
              </div>

              <div class="preference-card horizontal">
                <div>
                  <strong>Живая транскрипция</strong>
                  <span>Показывать черновик расшифровки во время звонка (только режим «Звонок»).</span>
                </div>
                <label class="checkbox compact">
                  <input
                    type="checkbox"
                    checked={$settings.live_transcription}
                    on:change={setLiveTranscription}
                    disabled={isRoom}
                  />
                  {$settings.live_transcription ? 'Включено' : 'Выключено'}
                </label>
              </div>
              {#if isRoom}
                <div class="hint live-hint">Живая транскрипция доступна только в режиме «Звонок».</div>
              {/if}

              <div class="preference-card">
                <div>
                  <strong>Интервал частей живой транскрипции</strong>
                  <span>Сколько секунд аудио накапливать перед следующей частичной расшифровкой (1–600).</span>
                </div>
                <div class="live-interval">
                  <input
                    type="range" min="5" max="120" step="5"
                    bind:value={liveChunkInput}
                    on:change={setLiveChunkSeconds}
                    aria-label="Интервал живой транскрипции (ползунок)"
                  />
                  <input
                    type="number" min="1" max="600" step="1"
                    bind:value={liveChunkInput}
                    on:change={setLiveChunkSeconds}
                    class="live-interval-num"
                    aria-label="Интервал живой транскрипции (число)"
                  />
                  <span class="live-interval-unit">сек</span>
                </div>
              </div>
            </section>
          {/if}
        </div>
      </div>
    </div>
  </div>
{/if}

<style>
  .overlay {
    position: fixed; inset: 0;
    display: flex; align-items: center; justify-content: center; z-index: 100;
  }
  .backdrop { position: absolute; inset: 0; width: 100%; height: 100%; padding: 0; border: 0; border-radius: 0; background: rgba(0,0,0,0.5); }
  .modal {
    width: 780px; max-width: 94vw; height: min(620px, 90vh); background: var(--bg-elev);
    border: 1px solid var(--border); border-radius: 16px;
    display: flex; flex-direction: column; position: relative; overflow: hidden;
    box-shadow: var(--shadow-soft);
  }
  .head {
    display: flex; justify-content: space-between; align-items: center;
    padding: 17px 20px; border-bottom: 1px solid var(--border);
  }
  .head h2 { margin: 0; font-size: var(--font-size-heading); line-height: var(--line-height-tight); }
  .head p { margin: 3px 0 0; color: var(--text-dim); font-size: var(--font-size-control); }
  .icon {
    display: inline-flex; align-items: center; justify-content: center;
    background: transparent; color: var(--text-dim); padding: 6px; border-radius: 7px;
  }
  .icon:hover { background: var(--bg-elev-2); color: var(--text); }
  .icon:disabled { opacity: 0.35; cursor: default; }
  .icon.danger:hover { color: #c0392b; }
  .icon.close { align-self: flex-start; }

  .settings-layout { display: grid; grid-template-columns: 190px minmax(0, 1fr); flex: 1; min-height: 0; }
  .settings-nav {
    display: flex; flex-direction: column; gap: 6px; padding: 12px;
    background: var(--bg-elev-2); border-right: 1px solid var(--border);
  }
  .settings-nav button {
    display: flex; align-items: center; gap: 10px; width: 100%; padding: 10px;
    color: var(--text-dim); background: transparent; text-align: left; border-radius: 9px;
  }
  .settings-nav button:hover { background: var(--surface-chip); color: var(--text); }
  .settings-nav button.active { color: var(--text); background: var(--bg-elev); box-shadow: inset 3px 0 0 var(--accent); }
  .settings-nav button > span { display: flex; flex-direction: column; min-width: 0; }
  .settings-nav strong { font-size: var(--font-size-body); font-weight: var(--font-weight-semibold); }
  .settings-nav small { margin-top: 1px; color: var(--text-dim); font-size: var(--font-size-micro); }

  .settings-content { min-width: 0; overflow-y: auto; padding: 20px 22px 24px; }
  .provider-list { display: flex; flex-direction: column; gap: 8px; }
  .provider-item { display: flex; flex-direction: column; }
  .provider-btn {
    display: flex; align-items: center; justify-content: flex-start;
    width: 100%; padding: 10px 14px; border-radius: 8px; text-align: left;
    color: var(--text-dim); background: var(--bg-elev-2);
    border: 1px solid var(--border); font-size: var(--font-size-control);
    cursor: pointer;
    transition: background 0.15s ease, color 0.15s ease, border-color 0.15s ease;
  }
  .provider-btn:hover { color: var(--text); border-color: var(--accent); }
  .provider-btn.open { color: #fff; background: var(--accent); border-color: var(--accent); }
  .provider-panel {
    margin: 8px 0 4px; padding-left: 14px; border-left: 2px solid var(--border);
  }
  .coming-soon {
    padding: 14px 16px; border: 1px dashed var(--border); border-radius: 10px;
    background: var(--surface-subtle); color: var(--text-dim);
    font-size: var(--font-size-body); line-height: 1.5;
  }
  section { display: flex; flex-direction: column; gap: 13px; max-width: 540px; }
  .section-head { display: flex; justify-content: space-between; align-items: flex-start; }
  .section-head h3 { margin: 0; font-size: var(--font-size-subheading); line-height: var(--line-height-tight); }
  .section-head p { margin: 4px 0 0; color: var(--text-dim); font-size: var(--font-size-control); }
  label { font-size: var(--font-size-control); color: var(--text-dim); }

  .setup-banner {
    display: flex; align-items: center; justify-content: space-between; gap: 14px;
    padding: 11px 12px; border: 1px solid rgba(99, 102, 241, 0.34);
    border-radius: 10px; background: rgba(99, 102, 241, 0.09);
  }
  .setup-banner div { display: flex; flex-direction: column; gap: 2px; }
  .setup-banner strong { font-size: var(--font-size-body); }
  .setup-banner span { color: var(--text-dim); font-size: var(--font-size-caption); }
  .setup-banner button { flex: 0 0 auto; padding: 7px 10px; color: #fff; background: var(--accent); border-radius: 8px; font-size: var(--font-size-control); }

  .current-model {
    display: flex; align-items: center; justify-content: space-between; gap: 12px;
    padding: 11px 12px; border: 1px solid var(--border); border-radius: 10px;
    background: var(--surface-subtle);
  }
  .current-model > div { display: flex; flex-direction: column; min-width: 0; }
  .current-model div > span { color: var(--text-dim); font-size: var(--font-size-micro); text-transform: uppercase; letter-spacing: 0.06em; }
  .current-model strong { margin-top: 2px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: var(--font-size-body); }
  .current-model small { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--text-dim); font-size: var(--font-size-micro); }
  .model-type { flex: 0 0 auto; padding: 4px 7px; border-radius: 999px; color: var(--success-text); background: var(--surface-chip); font-size: var(--font-size-micro); font-weight: var(--font-weight-semibold); }
  .model-type.paid { color: var(--warning-text); }

  .model-toolbar { display: flex; align-items: flex-end; justify-content: space-between; gap: 12px; }
  .kind-filter { display: flex; padding: 3px; border-radius: 9px; background: var(--bg-elev-2); }
  .kind-filter button { padding: 6px 9px; color: var(--text-dim); background: transparent; border-radius: 7px; font-size: var(--font-size-control); }
  .kind-filter button:hover { color: var(--text); }
  .kind-filter button.active { color: #fff; background: var(--accent); }
  .sort-control { display: flex; flex-direction: column; gap: 3px; min-width: 150px; }
  .sort-control select { width: 100%; }

  .search-row, .model-row, .row { display: flex; gap: 7px; align-items: center; }
  .search-row input, .model-row select, .row input, .model-input, .sort-control select {
    min-width: 0; height: 36px; padding: 7px 9px; color: var(--text);
    background: var(--bg-elev-2); border: 1px solid var(--border); border-radius: 8px;
    outline: none;
  }
  .search-row input:focus, .model-row select:focus, .row input:focus, .model-input:focus, .sort-control select:focus { border-color: var(--accent); }
  .search-row input, .model-row select, .row input { flex: 1; }
  .search-row .refresh { flex: 0 0 36px; height: 36px; border: 1px solid var(--border); background: var(--bg-elev-2); }
  .field-label { margin-bottom: -8px; }
  .model-input { width: 100%; }
  .model-error { color: var(--warning-text); }
  .catalog-hint { display: flex; flex-wrap: wrap; gap: 6px; color: var(--text-dim); font-size: var(--font-size-caption); }
  .catalog-hint span { padding: 3px 7px; border-radius: 999px; background: var(--surface-chip); }

  .notice {
    display: flex; flex-direction: column; gap: 2px; padding: 9px 10px;
    border: 1px solid var(--border); border-radius: 9px; background: var(--surface-subtle);
    color: var(--text-dim); font-size: var(--font-size-caption); line-height: 1.4;
  }
  .notice strong { color: var(--text); }
  .notice.warning { border-color: rgba(224, 164, 88, 0.45); background: rgba(224, 164, 88, 0.09); color: var(--warning-text); }
  .notice.warning strong { color: var(--warning-text); }

  .privacy-card, .key-card, .preference-card { padding: 12px; border: 1px solid var(--border); border-radius: 10px; background: var(--surface-subtle); }
  .privacy-card { display: grid; grid-template-columns: 1fr auto; gap: 9px 14px; align-items: center; }
  .privacy-card > div, .preference-card > div:first-child { display: flex; flex-direction: column; gap: 2px; }
  .privacy-card strong, .preference-card strong { font-size: var(--font-size-body); }
  .privacy-card span, .preference-card span { color: var(--text-dim); font-size: var(--font-size-caption); }
  .privacy-consent { justify-self: end; white-space: nowrap; }
  .privacy-link { grid-column: 1 / -1; justify-self: start; padding: 0; color: var(--info-text); background: transparent; border-radius: 0; font-size: var(--font-size-control); }
  .privacy-link:hover { text-decoration: underline; }

  .key-card { display: flex; flex-direction: column; gap: 9px; }
  .key-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; }
  .key-head > div { display: flex; flex-direction: column; gap: 1px; }
  .key-head strong { font-size: var(--font-size-body); }
  .key-head div span { color: var(--text-dim); font-size: var(--font-size-caption); }
  .saved-badge { flex: 0 0 auto; padding: 3px 7px; color: var(--text-dim); background: var(--surface-chip); border-radius: 999px; font-size: var(--font-size-micro); }
  .saved-badge.ready { color: var(--success-text); }
  .row .icon { flex: 0 0 34px; height: 34px; border: 1px solid var(--border); background: var(--bg-elev-2); }

  .preference-card { display: flex; flex-direction: column; gap: 12px; }
  .preference-card.horizontal { flex-direction: row; align-items: center; justify-content: space-between; gap: 20px; }
  .seg { display: flex; gap: 5px; padding: 3px; border-radius: 9px; background: var(--bg-elev-2); }
  .seg button { flex: 1; padding: 7px 12px; color: var(--text-dim); background: transparent; border-radius: 7px; }
  .seg button.active { color: #fff; background: var(--accent); }

  .hint { font-size: var(--font-size-caption); color: var(--text-dim); }
  .checkbox { display: flex; gap: 7px; align-items: center; color: var(--text); font-size: var(--font-size-control); }
  .checkbox input { accent-color: var(--accent); }
  .checkbox.compact { flex: 0 0 auto; }
  .live-hint { color: var(--warning-text); }
  .live-interval { display: flex; align-items: center; gap: 10px; }
  .live-interval input[type="range"] { flex: 1; accent-color: var(--accent); }
  .live-interval-num {
    width: 72px; height: 36px; padding: 7px 9px; color: var(--text);
    background: var(--bg-elev-2); border: 1px solid var(--border); border-radius: 8px; outline: none;
  }
  .live-interval-num:focus { border-color: var(--accent); }
  .live-interval-unit { color: var(--text-dim); font-size: var(--font-size-control); }
  .actions { display: flex; gap: 8px; padding-top: 2px; }
  .save { display: flex; gap: 7px; align-items: center; justify-content: center; background: var(--accent); color: #fff; padding: 8px 12px; border-radius: 8px; }
  .save:hover { background: var(--accent-hover); }
  .check { display: flex; align-items: center; color: var(--text); font-size: var(--font-size-control); background: var(--bg-elev-2); padding: 8px 12px; border-radius: 8px; }
  .save:disabled, .check:disabled { opacity: 0.55; cursor: default; }
  .status { display: flex; align-items: center; gap: 6px; min-height: 16px; font-size: var(--font-size-control); }
  .status.ok { color: var(--success-text); }
  .status.bad { color: var(--danger-text); }
  .spin { display: inline-flex; animation: spin 1s linear infinite; }

  @media (max-width: 680px) {
    .modal { height: 92vh; }
    .settings-layout { grid-template-columns: 1fr; grid-template-rows: auto minmax(0, 1fr); }
    .settings-nav { flex-direction: row; border-right: 0; border-bottom: 1px solid var(--border); }
    .settings-nav button { justify-content: center; padding: 8px; }
    .settings-nav button.active { box-shadow: inset 0 -3px 0 var(--accent); }
    .settings-nav small { display: none; }
    .settings-content { padding: 16px; }
    .model-toolbar { align-items: stretch; flex-direction: column; }
    .kind-filter button { flex: 1; }
    .preference-card.horizontal { align-items: flex-start; flex-direction: column; }
  }

  @keyframes spin { from { transform: rotate(0); } to { transform: rotate(360deg); } }
</style>

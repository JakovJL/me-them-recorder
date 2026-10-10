# Transcription Tape Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. The user's current instruction authorizes inline implementation; preserve this checkout and stop before committing for manual acceptance.

**Goal:** Перенести согласованную кассету в настоящую обработку Stop/импорта/Improve, сохранив честный прогресс и доступность результата.

**Architecture:** Чистая геометрия и бесконечный механический цикл в `tape-mechanics.js`; SVG action в `tape-deck.js`; стабильные UI-сессии в `transcription-presentation.js`. Один `TranscriptionProgress.svelte` используется в Recorder и TranscriptView; RightSidebar уступает ему дублирующий индикатор только когда компонент виден.

**Tech Stack:** Svelte 5 (existing legacy component syntax), SVG, theme.css, Node test runner/jsdom; existing Python/WebView2 bridge unchanged.

Covers: TRN-001, TRN-007, TRN-010, TRN-011, APP-008, NFR-005

## Global Constraints

- Spec: [принятое W-16](../specs/2026-10-05-transcription-tape-design.md).
- Base version: `config.APP_VERSION = 0.1.0-alpha.277`; user-facing bump → `0.1.0-alpha.278`.
- Сохранить согласованные dirty-изменения PLANS.md и любые посторонние файлы.
- Все новые строки — 15 локалей; обе темы обоих стилей; общий motion owner.
- Никаких новых зависимостей/settings/bridge signatures/pipeline изменений.
- Один коммит только после подтверждения ручной проверки; cmdc и публикация не запрошены.

### Task 1: геометрия и жизненный цикл

**Files:** create `frontend/src/lib/tape-mechanics.js`, `frontend/src/lib/tape-deck.js`, `frontend/src/lib/transcription-presentation.js`; test `frontend/tests/transcription-tape.test.mjs`.

**Interfaces:** `geom(width)`, `stockAt(geometry, fraction)`, `ribbonAt(geometry, stock)`, `transportAt(seconds)`, `cassetteSkin(seed, index)`; SVG action `tapeDeck(node, { session, moving, active, animations, cassetteLabel })` returns `update`/`destroy`. Sessions contain `{ seed, seconds, startedAt }` and retain their identity until the worker run ends.

- [x] Перенести точную спираль/касательные/материальный бюджет из принятого эскиза; импортировать публичные функции в Node tests.
- [x] Заменить конечный demo-clock бесконечным циклом:

```js
const cycle = Math.floor(seconds / 6.85);
const local = seconds - cycle * 6.85;
const cassetteNumber = cycle + 1;
```

- [x] Проверить инварианты на widths 240/320/660/736, нескольких долях и циклах 0/1/2/1000; полная кассета остановлена до извлечения, новая установлена до вращения.
- [x] SVG action создаёт уникальные gradient IDs, сохраняет seed/clock, меняет только реальную геометрию; проверка `ribbon.d.match(/M/g).length === 1` исключает разрыв полотна.
- [x] Закрыть RAF/ResizeObserver/media/visibility listeners при destroy; скрытое время и reduced motion не сдвигают `session.seconds`.

### Task 2: интеграция реального worker-пути

**Files:** create `frontend/src/components/TranscriptionProgress.svelte`; modify `Recorder.svelte`, `TranscriptView.svelte`, `RightSidebar.svelte`, `frontend/src/styles/theme.css`; test `frontend/tests/transcription-tape-motion.test.mjs`.

**Interfaces:** component props `{ compact = false, session, stage, progress, title, active = true, cancellable = true, onCancel }`; stores supply final-run/current-batch sessions, existing bridge owns actual state/progress/text.

- [x] При post-Stop running заменить недоступный транспорт; для current batch передать только его job progress, filename и штатный cancel_batch.
- [x] При финализации/Improve показать компактную сцену в transcript pane; сохранить search/scroll/Copy и убрать дублирующий quick-improving Cancel.
- [x] Правый stage panel скрывается только когда общий компонент действительно виден; на Summary/Questions/Participation он остаётся доступен.
- [x] Реальная progressbar:

```js
const decoded = decodeTranscriptionProgress(progress[0], progress[1]);
const unknown = stage === 'loading_model' || stage === 'diarizing' || !decoded.known;
```

- [x] Проверить повторные progress events без remount, stage transitions, bounded duplicate Cancel, транспортный отказ, сохранение черновика и немедленное удаление сцены при terminal state.
- [x] Использовать shared buttons/focus/motion и один материал-рецепт theme.css; длинная engraved подпись переносится при минимуме 11px.

### Task 3: локализация, документация и версия

**Files:** `frontend/src/lib/i18n/locales/*.js`, `FRONTEND.md`, `README.md`, `AGENTS.md`, `config.py`, `release-notes.md`, `PLANS.md`, consolidated plan W-16/result entry.

- [x] Добавить `transcription.cassette` (`Cassette {{number}}`) во все 15 словарей; существующие stage/cancel labels использовать без копий. Дублирующая подпись Audio tape удалена при итерации α.279.
- [x] Проверить key/placeholder parity и длинную гравировку, японский и украинский; пересчитать только изменившийся Node-набор.
- [x] Синхронизировать α.278 из config; release notes — только delta от α.277; отметить реализацию и ожидаемую ручную приёмку.

### Task 4: проверки и ручная приёмка

- [x] `npm --prefix frontend run build` — без ошибок.
- [x] `node --test --test-concurrency=1 frontend/tests/*.test.mjs` — полный набор.
- [x] `.venv/Scripts/python.exe tools/req.py --check` и `git diff --check`.
- [x] Strict premium static audit в `.codex-tmp/`; оценить findings отдельно от подтверждённых ошибок текущей работы.
- [x] Изолированный source-host новой dist: настоящий импорт/повторная обработка/Cancel, визуальная матрица на контролируемых событиях, клавиатура, малый viewport, style×theme, app×OS reduced motion. Сохранить скриншоты; отметить границы проверки ниже.
- [x] Исправить подтверждённые дефекты; записать actual results и недоступные проверки, дать короткий пользовательский чеклист.
- [ ] Пользовательская приёмка в реальном интерфейсе: Stop своей записи, Improve, пакетный импорт, настоящий OS reduced motion и изменение размера окна; ошибка/Retry при доступном безопасном сценарии.
- [ ] Дождаться подтверждения пользователя; затем один отдельный `feat:` commit с bump и документацией, без attribution. После коммита остановиться.

## Результаты реализации, 2026-10-07

Первоначальная α.278 была подготовлена к ручной приёмке; по её результату
пользователь запросил открытую сцену α.279 (уточнение W-16 в spec). Коммит не создан.
Новый общий компонент включён
в настоящий путь Recorder/TranscriptView. Backend, bridge signatures, настройки
и файлы транскрипта не менялись. Готовый текст доступен без декоративной задержки;
анимация разделения голосов остаётся отдельной будущей задачей.

Автоматически: build без ошибок; **702/702 Node**, 33 файла/124 suites;
**22/22** новых профильных проверок; **66/66** релевантных Python-проверок
(`test_web_api_transcription_cancel`, `test_web_api_import`, `test_native_engine`,
`test_import_nemotron`). Requirements: **54 requirements / 32 acceptance criteria /
37 manual scenarios**; diff check без ошибок. Существующие предупреждения
сборки о CSS/a11y и размере bundle не стали новыми ошибками этой реализации.

Живой WebView2 запущен с `ME_THEM_DATA_DIR=.codex-tmp/tape-live-profile-20261007`
и собранной `frontend/dist`; конечный bundle `index-Dgit2v83.js` проверен в окне.
Источник — синтетическая SAPI-запись, без личных аудио/ключей. Настоящий native
import завершился и сохранил TXT/JSON; результат повторно открыт через штатный
history API. Настоящая повторная обработка отменена через Tab/Enter: прежние
три сегмента восстановились, SHA-256 обоих сохранённых файлов не изменился.
Нативный file picker не пройден до успешного выбора; для импорта использовался
публичный API, поэтому мышиный путь выбора файла остаётся в приёмке пользователя.

Для продолжительной визуальной матрицы изолированный diagnostic host подавал
контролируемые штатные backend events; это проверка настоящего dist/WebView2,
но не новые ASR-запуски. Проверены четыре style/theme сочетания, русские/японские/
украинские подписи, viewport 1100×760 и 900×640 без горизонтального переполнения,
полная смена кассет, loading/diarizing без фиктивного процента, app off и
эмуляция OS reduced motion. В компактной сцене текст прокручен на 480 px,
поиск остался доступен; область чтения имеет 400 px вместо прежних 0 px.
В пакете проверены переход между файлами, собственный процент, очередь и
фокус Cancel (Tab автоматически прокрутил его в окно). Фактические Stop,
Improve и многофайловый ASR, Retry и настоящий системный переключатель motion
не прогонялись; resize проверен через viewport, не через перетаскивание окна.
NVDA не обнаружен; проверены именованная progressbar и скрытый от AT SVG,
но это не прослушивание скринридером. Скриншоты: `.codex-tmp/tape-*.png`.

По живой проверке исправлены неверный цветовой alias корпуса, нулевая высота
прежнего текста в узком окне, скрытие Cancel пакета за idle-условием и зависание
кадра извлечения при motion preference, доступной до её change event. Каждая
причина подтверждена на реальном пути отображения. Регрессии покрывают цветовые
роли, парковку, отмену очереди и сохранение фокуса/выделения; ненулевую высоту
области чтения проверили по геометрии живого WebView2, не по jsdom.

Strict audit выполнен один раз: не зелёный (**457** findings, включая старые
копии `.codex-tmp`). В текущем `frontend/src` **148**: 141 actionless-button —
scanner не распознаёт подключённые `on:click`; 6 старых textarea resize и
один общий scrollbar gap вне этой доработки. В новых компонентах/modules
findings нет. Остальные этапы ради scanner не изменялись. Cmdc, публикация
и изменение настоящего профиля пользователя не выполнялись.

## Итерация α.279 по живой приёмке, 2026-10-07

По скриншоту и замечанию пользователя до кода оформлено уточнение W-16 в spec.
Внешняя карточка, её фон/рамка и повторяющиеся Transcript/Audio tape удалены.
Открытая сцена шириной до 900 px масштабирует целиком ограниченный 660 px
геометрический мир; корпус, катушки, крепёж и гравировка растут согласованно.
Статус центрирован над кассетой, progress/time/Cancel расположены под ней.
Компактная сцена сохраняет левое выравнивание и общий scroller с текстом.

Повторные проверки: build без ошибок, **702/702 Node**, **22/22** профильных;
в существующий resize regression добавлен инвариант формы механизма при
расширении viewport до 1800 px. Новых тестов нет, счётчики не изменились.
В изолированном WebView2 загружен новый `index-BXa0GcyC.js`; на контролируемых
progress events проверены обе темы studio/indigo, viewport 1920×1024 и 900×640,
отсутствие внешней рамки/горизонтального overflow и видимый Tab-фокус Cancel.
App off и эмуляция OS reduced motion сохраняют целую неподвижную кассету
с реальным значением progressbar. Компактный вариант имеет 400 px области
чтения; после прокрутки на 480 px текст виден, поиск остаётся на прежнем месте.
Скриншоты `.codex-tmp/tape-open-*.png`. Новые ASR-запуски, NVDA и native resize
в этой визуальной итерации не проводились; прежние ограничения приёмки остаются.
Версия/текущие docs синхронизированы с α.279, release delta по-прежнему от
последней закоммиченной α.277. Ручная приёмка пользователя и коммит ожидаются.

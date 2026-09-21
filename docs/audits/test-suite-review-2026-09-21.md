# Ревизия тестового сюита — находки от 2026-09-21

**Статус:** только зафиксировано, сюит не менялся. Удаления/слияния — позже.
Метод: статический разбор (без запусков), сверка перекрытий по содержимому,
проверка хрупких паттернов.

**Инвентарь (статический подсчёт):** pytest — 1170 `def test_*` верхнего
уровня (+19 `parametrize`-меток, что правдоподобно даёт заявленные 1203 в
рантайме); frontend — 23 файла, 474 `test()` (в `README.md:386-390` заявлены
22/521 — дрейф, см. P5 в
[`bug-hunt-2026-09-21.md`](bug-hunt-2026-09-21.md)). Сабтестов вида `t.test(`
нет — проверено. Крупнейшие: `test_web_api_settings.py` (68),
`test_web_api_misc.py` (57), `test_web_api_analysis.py` + `test_web_api_glossary.py`
(по 52); frontend — `primitives.test.mjs` (88), `models.test.mjs` (61),
`calendar.test.mjs` (55), `glossary.test.mjs` (46).

## Вердикт коротко

Реально лишних — **два frontend-файла** (ниже). Всё остальное нужно, включая
похожее на дубли.

## Удалить позже

### 1. `frontend/tests/dedupe.test.mjs`
Проверяет собранный `dist/` (без билда молча скипается — в dev-прогоне это
no-op) и считает вхождения строки `start_recording` в минифицированном бандле
(`assert.equal(count, 1)`). Инвариант «один in-flight Start» уже покрыт на
правильном уровне: `recorder.test.mjs:152` («concurrent Start actions share one
bridge request») + бэкенд admission lock
(`test_only_one_transcription_can_run_at_a_time` в `test_web_api_misc.py`).
Ломается от легитимного второго вызова и от переименования минификатором.
Удаление — без потери покрытия.

### 2. `frontend/tests/exit-dialog.test.mjs`
Все 3 теста (`firstActionableIndex` / `focusCycleIndex` / `restoreFocus` из
`focus-trap.js`) полностью покрыты `primitives.test.mjs:72-112` (10 тестов тех
же функций, кейсов строго больше: пустой список, out-of-range,
null/undefined). Сверено построчно — новых кейсов нет. В `primitives` ничего
не добавлять.

## Ложные дубли — оставить

- `test_live.py` vs `test_live_streaming.py`: разные слои — Periodic-chunks
  (`transcribe_live_chunk`, оффсеты каналов, пул) против нативного
  streaming-координатора (флаши, паузы, rate-limit). Максимум — переименовать
  `test_live.py` → `test_live_chunks.py`, тестов не трогать.
- `test_prewarm_policy.py` vs prewarm-тесты в `test_web_api_models.py`: чистая
  политика (`_local_engine_idle_at_startup`) против интеграции через бридж.
- `test_web_api_live_streaming.py` (3): тонкий бридж-слой (refuse-before-capture,
  прогресс, validate) — оставить.
- `test_import_nemotron.py` (4): отдельный движковый путь (replay + отказ
  диаризации на импорте/батче). Слияние в `test_nemotron_stop.py` — churn ради
  churn, оставить.
- `test_web_api_misc.py` (57): не «ненужные тесты», а файл-ящик (clipboard,
  export, exit-confirm, update, meeting-audio) — всё легитимные контрактные
  тесты. Разбивка на 2–3 файла — реорганизация, отдельным решением.

## Хрупкие, но оставить (с путём миграции)

- `frontend/tests/workspace-tabs.test.mjs` (untracked, 41 строка): source-regex
  ассерты (`doesNotMatch /status-pill/`, точные `class:ready={...}`,
  `dlPlate = ...`) ломаются от любого рефактора. Но проверено: `dlPlate`-правило
  (`RightSidebar.svelte:60-70`) и chip-delete wiring (`dispatch('delete',
  quant)`) больше ничем не покрыты (`live-sidebar.test.mjs` — только Sidebar +
  lag-полоса; `models.test.mjs:685-725` — лишь `mergeEngineSelection`). Путь —
  перевести на mount-тесты в духе `settings-dialog-mount`, не удалять в лоб.
- `compiled-lock.test.mjs`: тестирует инфру самих тестов (межпроцессный лок,
  спавн 3 процессов). Оставить — цена маленькая.
- `test_live_streaming_latency.py` (2): часы виртуальные (`clock[0]` вручную),
  `sleep` нет — быстрый и детерминированный, фиксирует регрессию latency
  (before/after). Оставить.
- `test_live_worker.py` (33, `sleep(1.2)` ×3 + bounded `wait(timeout=5..10)`):
  самый медленный/шаткий файл, но покрывает критичное (Stop-гейты,
  зомби-воркеры, generation-fencing). При флейках чинить конкретные ожидания.

## Точно оставить (страховки с историей)

`reference-check.test.mjs` (ловил shipped ReferenceError),
`settings-dialog-mount.test.mjs` (mount всего диалога — ground truth),
`contrast.test.mjs` (WCAG-флор палитры), `i18n.test.mjs` (паритет 15 локалей —
требование AGENTS.md), `recorder.test.mjs`, `calendar.test.mjs` (чистые функции),
`test_output.py` (48 — сюда лягут тесты P0-фикса), `test_nemotron_stop.py` +
`test_offline_decode.py` (контракт error/cancel).

## План на потом

1. Удалить `dedupe.test.mjs` + `exit-dialog.test.mjs` (убедиться, что
   `recorder.test` и `primitives` зелёные).
2. Пересчитать сюит прогоном и синхронизировать `README.md` + `AGENTS.md`
   (файлы/тесты). Версия: чистый test/docs-патч без user-visible эффекта bump'а
   не требует (AGENTS.md, «Versioning»).
3. Опционально, отдельно: `test_live.py` → `test_live_chunks.py`; разбить
   `test_web_api_misc.py`; перевести `workspace-tabs` на mount-based.

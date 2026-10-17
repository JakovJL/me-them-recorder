# Аудит тестового сюита — 2026-10-17

**Статус:** завершён 2026-10-17. Чекпойнты пройдены строго по порядку:
после каждой категории — отчёт, верификация пользователя и правки малым
коммитом. Финальный полный прогон обоих сюитов — зелёный; итог — в конце
документа. Baseline — шаг K0.

**Метод:** динамический, в отличие от прошлой ревизии (2026-09-21) — каждая
категория сначала прогоняется, затем файлы читаются целиком. Вердикт по
каждому проблемному тесту:

| Вердикт | Что значит | Действие |
|---|---|---|
| слабая логика | тавтология, assert по моку самого SUT, нет проверки эффекта | усилить |
| дубль | то же поведение проверяется в другом файле (файл-двойник указан) | слить или удалить дубль |
| лишний | нулевая регрессионная ценность, нет связи с требованием | удалить |
| сломан-флак | падает / skip / xfail / assert не выполняется | починить или решить судьбу |
| дрейф | тестирует исчезнувшее или изменённое поведение | переписать или удалить |
| пробел | важное поведение категории без теста | добавить |

В отчёт по категории попадают: сводка по каждому файлу (N из M — OK) и
подробно каждый не-OK тест с причиной.

**Контекст прошлого аудита:** `test-suite-review-2026-09-21` (удалён при
консолидации; полный текст в git — коммит `32db758`). Был статическим, без
прогонов. Оттуда:

- Сделано в α.241: `dedupe.test.mjs`, `exit-dialog.test.mjs` удалены.
- Перепроверяется в этом аудите: перенос `test_live.py` →
  `test_live_chunks.py`; разбивка `test_web_api_misc.py`; перевод
  `workspace-tabs.test.mjs` на mount-тесты; «хрупкие но нужные»
  (`compiled-lock.test.mjs`, `test_live_streaming_latency.py`,
  `test_live_worker.py`).
- Инвентарь тогда: pytest 1170 `def test_` / frontend 23 файла, 474 `test()`;
  сейчас: pytest 1447 / frontend 37 файлов, 752 (grep-оценка; точные числа —
  из прогона runner'ов).

**Ограничение baseline:** полный прогон выполнялся параллельно со сборкой
Live Runtime (cmake/ninja в `build/live-runtime`) — времена завышены, на
pass/fail не влияет. Файловых пересечений нет: билд не трогает `.venv`,
pip, `tests/` и исходники; ни один тест не исполняет и не читает
`build/live-runtime`.

## K0. Baseline (полный прогон до правок)

| Сюит | Команда | Результат | Время |
|---|---|---|---|
| pytest | `.venv\Scripts\python.exe -m pytest tests -q` | **1498 passed**, 1 warning, 0 fail/skip | 65.0s (под сборкой); контрольный прогон 45.8s |
| node | `node --test --test-concurrency=1 frontend/tests/*.test.mjs` | **811 passed** (151 suite), 0 fail/skip/cancel | 90.7s (под сборкой) |

**Находки baseline:**

- **F-K0-1 (высокая):** `tests/test_host.py::test_run_builds_window_with_api`
  строит настоящий `WebApi` (мокается всё окружение, кроме него) → в его
  `__init__` (`gui/web_api.py:505`) вызывается `_prewarm_at_startup()` →
  запускается настоящий демон-поток `model-prewarm` →
  реальный `whisperx.load_model` на настройках и моделях разработчика
  (`gui/webapi/models.py:1201` → `transcribe/whisperx_engine.py:294`).
  Поток живёт дольше теста: в первом baseline-прогоне (под сборкой) загрузка
  не успела завершиться к выходу pytest — после summary напечатаны logging
  errors. Поведение зависит от окружения (без скачанных моделей prewarm
  молча скипается), поэтому дефект наблюдался не в каждом прогоне.
  Подтверждено инструментированным прогоном (временный зонд старта потока в
  `conftest.py`, сразу откачен — `git diff` пуст). Правка — в K11B
  (host): замокать `_prewarm_local_engine`/`get_engine` в этом тесте.
- **F-K0-2 (низкая, окружение):** предупреждение `torchcodec ... not
  installed correctly` (pyannote `audio/core/io.py`) в
  `test_web_api_recording.py::test_clear_recordings_age_filter_deletes_only_old_files`.
  Тест проходит; судьба предупреждения решается на K11B.

## Категории

| # | Категория | Файлы (def) | Прогон | Находки | Статус |
|---|---|---|---|---|---|
| K1 | Настройки и фундамент | settings (75), credentials (9), credentials_verify (19), storage (3), system_proxy (9) | 120 passed, 1.9s | F-K1-1…6 закрыто | выполнено |
| K2 | Захват аудио | audio_io (8), capture_sync (14), mic_test (2), media_server (11), silence (3) | 41 passed, 6.5s | F-K2-1…3 закрыто | выполнено |
| K3 | Пайплайн транскрипции (offline) | pipeline (30), whisperx_engine (21), native_engine (17), engine_pool (8), engine_prompt (4), preprocess_robust_normalize (9), offline_decode (19), import_nemotron (4) | 123 passed, 4.2s | F-K3-1 закрыто | выполнено |
| K4 | Live-стриминг (Nemotron) | live (16), live_streaming (31), live_streaming_latency (4), live_lag (15), live_worker (39), live_benchmark (4), nemotron_stop (13), live_question (9) | 137 passed, 8.0s | F-K4-1 закрыто | выполнено |
| K5 | Runtime и модели | runtime_manager (29), model_manager (27), live_model_manager (8), live_runtime_manager (6), live_runtime_client (5), live_runtime_client_offline (5), local_runtime_client (4), live_runtime_source (5) | 96 passed, 2.0s | F-K5-1/2 закрыто | выполнено |
| K6 | Диаризация и спикеры | diarize (15), speaker_names (14) | 29 passed, 0.5s | F-K6-1 закрыто | выполнено |
| K7 | Анализ (AI-бэкенды) | analysis (33), analysis_groq (21), analysis_cerebras (24), analysis_cancel (7), analysis_usage (12), custom_api (29), openrouter_stream (15), sse (9), groq_mock (16) | 177 passed, 7.4s | F-K7-1 закрыто | выполнено |
| K8 | Глоссарий и шаблоны | glossary (44), glossary_draft (16), templates (25) | 85 passed, 3.4s | F-K8-1 закрыто | выполнено |
| K9 | Интервью | interview (32), interview_bridge (28), interview_output (9), interview_settings (10) | 84 passed, 1.0s | F-K9-1 закрыто | выполнено |
| K10 | Вывод/история/экспорт | output (58), output_isolation (3), v4_contracts (11) | 72 passed, 1.3s | F-K10-1 закрыто | выполнено |
| K11A | Bridge: настройки/модели | web_api_settings (85), web_api_models (20), web_api_first_run (12), web_api_misc (67) | 184 passed, 10.4s | F-K11A-1/2 закрыто | выполнено |
| K11B | Bridge: анализ/запись/импорт | web_api_analysis (69), web_api_glossary (52), web_api_recording (44), web_api_import (34), web_api_qa_persistence (13), web_api_transcription_cancel (12), web_api_live_streaming (3), web_api_mcp (3), host (5) | 240 passed, 4.4s | F-K0-1, F-K11B-1 закрыто; фикстуры — оставить | выполнено |
| K12 | Платформа и инструменты | updater (22), release (13), single_instance (4), hotkey (4), window_placement (8), prewarm_policy (6), req_tool (9) | 66 passed, 2.0s | F-K12-1/2 закрыто | выполнено |
| K13 | MCP | mcp_server (9), mcp_registration (22), mcp_queries (12), mcp_main (3) | 46 passed, 0.9s | находок нет | выполнено |
| F1 | Frontend: lib/данные/локаль | format (9), i18n (39), audio (7), ai-providers (12), models (63), calendar (63), glossary (46), counter-compact (3), phases (35), progress (23), recent-questions (16), messages (12), sound (15), reference-check (1), compiled-lock (3) | 350 passed, 23s | находок нет | выполнено |
| F2 | Frontend: UI рекордера/live | recorder (36), live-sidebar (23), live-qa (5), transcription (23), transcription-tape (12), speaker (7), fullscreen (8), workspace-tabs (7), guide (7), summary-footer (5), feedback (12) | 146 passed, 11s | находок нет | выполнено |
| F3 | Frontend: интервью/настройки/дизайн | interview (42), interview-ui (21), settings-dialog-mount (1), primitives (120), contrast (56), appearance-animations (14), participation (14), participation-motion (13), questions-motion (9), summary-motion (9), transcription-tape-motion (16) | 315 passed, 27s | находок нет | выполнено |

## Журнал находок по категориям

Заполняется по мере прохождения. Формат: вердикт → тест → причина → действие →
статус (подтверждено пользователем / отклонено / исправлено).

### K1. Настройки и фундамент

Прогон: 117 passed (1.7s). Файлы: test_settings.py (75 def), test_credentials.py
(9), test_credentials_verify.py (19), test_storage.py (3), test_system_proxy.py
(9).

**Сводка:** test_settings.py — 72/75 OK; test_credentials.py — 8/9 OK;
test_credentials_verify.py — 19/19 OK (плотная матрица провайдеров);
test_storage.py — 2/3 OK; test_system_proxy.py — 9/9 OK.

**Находки (верифицировано пользователем; выполнено 2026-10-17):**

- **F-K1-1 (дубль, test_settings.py).** `test_save_keeps_one_generation_backup`
  (α.244) ⊂ `test_backups_keep_two_generations_and_skip_noops` (α.247): более
  новый тест повторяет ту же последовательность и проверяет строго больше
  (.bak2 + noop), у старого уникален лишь ассерт главного файла. План:
  перенести этот ассерт в новый тест, старый удалить.
- **F-K1-2 (частичный дубль, test_credentials.py).**
  `test_delete_token_removes_from_env` и
  `test_delete_token_is_atomic_and_keeps_others` одинаково удаляют
  `GROQ_API_KEY` и проверяют «остальные целы + нет `.tmp`»; уникальны:
  у первого — `current_tokens()` и патч `config.ENV_FILE`, у второго —
  спай `Path.replace`. План: слить в один (добавить ассерт `current_tokens`
  в атомарный тест).
- **F-K1-3 (имя↔логика, test_storage.py).**
  `test_data_dir_override_wins_in_all_modes` проверяет только `frozen=False`.
  План: добавить кейс `frozen=True`; заодно покрыть непокрытую ветку
  `config.resolve_data_dir` (frozen без LOCALAPPDATA → fallback на `home`).
- **F-K1-4 (пробел, storage).** `_legacy_candidates()` (env-override,
  frozen exe-dir, cwd, дедуп, self-exclusion) и `writable_paths()` не покрыты.
  План: один тест на дедуп/self-exclusion, один smoke на `writable_paths`.
- **F-K1-5 (пробел, credentials).** `load_tokens()` — стартовый парсер `.env`
  (`app.py:22`) — не покрыт ни одним тестом, при том что write/delete/save
  закрыты плотно. План: валидный `.env`, кавычки/пробелы, повреждённые строки.
- **F-K1-6 (тривиальные, test_settings.py).**
  `test_settings_accepts_nemotron_engine` — проверка константы `ENGINES` без
  логики (неявно дублируется везде); `test_room_mode_uses_display_label` —
  жёстко зашита RU-строка лейбла. План: первый — удалить (по решению),
  второй — оставить (единственная проверка `_label_for`).

**Кросс-заметка для K11A:** в test_settings.py живут бридж-проверки
(`_label_for`, `_choice_info`, `set_devices` — строки 449–489); при разборе
K11A сверить перекрытие с test_web_api_settings.py.

**Итог K1:** F-K1-1 — ассерт главного файла перенесён в сильный тест, слабый
удалён; F-K1-2 — слито в `test_delete_token_is_atomic_and_keeps_others`
(ассерт `current_tokens` добавлен); F-K1-3/4/5 — тесты добавлены (frozen и
home-ветки `resolve_data_dir`, `_legacy_candidates` дедуп/self-exclusion,
`writable_paths`, три теста `load_tokens`); F-K1-6 — тривиальный тест удалён.
Прогон категории: 120 passed; полный сюит: 1501 passed. Счётчики тестов в
`AGENTS.md`/`README.md` синхронизированы. Коммит: см. git log.

### K2. Захват аудио

Прогон: 40 passed (6.6s). Файлы: test_audio_io.py (8 def / 10 collected),
test_capture_sync.py (14), test_mic_test.py (2), test_media_server.py (11),
test_silence.py (3).

**Сводка:** test_audio_io.py — 10/10 OK (форматы, непрерывность bounded-drain,
контракт `SessionSaveError`); test_capture_sync.py — 13 OK, 1 тривиальный;
test_mic_test.py — 1 OK, 1 со слабой проверкой; test_media_server.py — 11/11 OK
(включая traversal, невалидный Range, не-ASCII токен); test_silence.py — 3/3 OK
(привязаны к инциденту α.281).

**Находки (верифицировано пользователем; выполнено 2026-10-17):**

- **F-K2-1 (тривиальный, test_capture_sync.py).**
  `test_captured_stream_bookkeeping` читает обратно дефолты dataclass
  (`label/chunks/sample_rate`), которые и так конструируются десятками других
  тестов. План: удалить.
- **F-K2-2 (слабый, test_mic_test.py).** `test_mic_test_start_twice_is_noop`
  по комментарию обещает «не открывает второй stream», но проверяет лишь
  отсутствие исключения. План: считать созданные `FakeStream` и утверждать
  ровно один.
- **F-K2-3 (пробел, audio/devices.py, средний).** Не покрыты:
  `_pyaudiowpatch_loopback_devices` — нормализация одиночного dict в список,
  отсев битых записей (не-dict, без `name`/`index`), применение
  default-loopback индекса и `terminate()` в `finally`; fallback на Stereo Mix
  в `list_loopback_devices` (подсказки имён, флаг `is_loopback`). План: 2 теста
  с FakePyAudio через `sys.modules` (паттерн уже есть в файле:
  `test_pyaudio_initialization_error_is_wrapped`).
- **Кросс-ссылка K3:** `resample_quality`/`robust_normalize` из
  `audio/preprocess.py` покрываются `test_preprocess_robust_normalize.py`
  (категория K3) — при разборе K3 убедиться, что оба реально покрыты.

**Итог K2:** F-K2-1 — тривиальный тест и осиротевший импорт удалены;
F-K2-2 — тест усилен счётчиком открытых потоков (+ проверка повторного
открытия после stop); F-K2-3 — добавлены два теста FakePyAudio
(перечисление с отсевом и default-порядком, Stereo-Mix fallback). Прогон
категории: 41 passed; полный сюит: 1502 passed. Счётчики синхронизированы.

**Наблюдение (код, не тесты):** ветка `isinstance(loopbacks, dict)` в
`audio/devices.py:202` недостижима — `_get_loopback_list` всегда возвращает
список (`list(dict)` дал бы строковые ключи, которые отсеиваются ниже по
циклу). Кандидат на удаление как мёртвый код; вне рамок тестового аудита.

### K3. Пайплайн транскрипции (offline)

Прогон: 123 passed (4.7s). Файлы: test_pipeline.py (30),
test_whisperx_engine.py (21), test_native_engine.py (17), test_engine_pool.py
(8), test_engine_prompt.py (4), test_preprocess_robust_normalize.py (9),
test_offline_decode.py (19), test_import_nemotron.py (4).

**Сводка:** все 123 OK. Плотное, инцидент-привязанное покрытие:
`merge_fragments` (7 кейсов), VRAM-освобождение перед pyannote
(whisperx, 3 кейса), tokenizer-кэш, конкурентная загрузка «ровно один раз»,
raw-level гейтинг тишины (α.280/α.281 регрессии), порядок feed/release и
математика прогресса в offline-replay, cancel на пяти фазах.

**Находки (верифицировано пользователем; выполнено 2026-10-17):**

- **F-K3-1 (гигиена env, низкий).** `configure_model_cache_environment`
  (`model_manager.py:214`) пишет `HF_HOME`/`TORCH_HOME`/`PYANNOTE_CACHE` в
  `os.environ`, а два теста —
  `test_ensure_model_concurrent_loads_exactly_once` и
  `test_ensure_model_emits_loading_stage_only_when_cold` — сбрасывают только
  первые две (в отличие от теста на строке 61–63). `PYANNOTE_CACHE`
  переживает teardown: остаётся указывать на удалённый tmp (или затирает
  значение разработчика до конца сюита) — order-dependent утечка. План:
  добавить `monkeypatch.delenv("PYANNOTE_CACHE", raising=False)` в оба.

**Кросс-заметки:**

- Фикстура `_import_nemotron_api` (test_import_nemotron.py:37–104) дублирует
  крупный блок инициализации полей `WebApi` из `_import_api`
  (test_web_api_import.py) — кандидат на общий conftest-хелпер; решение — на
  K11B.
- `probe_cloud` покрыт только в test_pipeline.py (размещение в чужом файле,
  но покрытие полное: 401/403/200/5xx/connection/key-missing).
- `split_silence_spans` покрыт в native_engine (геометрия спанов) и в
  test_silence (политика floor) — дополняющие, не дубли; аналогично
  «quiet dynamic track» покрыт по разу в каждом из трёх движков — осознанное
  per-implementation покрытие.

**Итог K3:** F-K3-1 — `monkeypatch.delenv("PYANNOTE_CACHE")` добавлен в оба
теста; прогон категории 123 passed, полный сюит не менялся (правка без
изменения числа тестов). Коммит: см. git log.

### K4. Live-стриминг (Nemotron)

Прогон: 137 passed (8.7s). Файлы: test_live.py (16),
test_live_streaming.py (31), test_live_streaming_latency.py (4),
test_live_lag.py (15), test_live_worker.py (39), test_live_benchmark.py (4),
test_nemotron_stop.py (13), test_live_question.py (9). Прочитаны целиком
(5604 строки).

**Сводка:** качество очень высокое — почти каждый тест привязан к реальной
регрессии с документированным инцидентом (per-channel offsets/rates,
timeline-онсеты, deep-pause flush однословных реплик, гейтинг тишины,
capture-cursor лаг, зомби-воркеры с generation-fencing, Stop-исчерпание
бэклога). Кросс-файловые «похожие» тесты подтверждены как дополняющие:
`test_live.py` (chunked-фундамент) ≠ `test_live_streaming.py`
(стриминг-координатор); `test_live_lag.py` (legacy-метрика) × capture-ends
тесты в test_live_streaming.py; test_live_worker — бридж-слой.

**Находки (верифицировано пользователем; выполнено 2026-10-17):**

- **F-K4-1 (тавтология, test_live_streaming.py:100).**
  `test_live_runtime_manager_offline_context_capability` —
  `assert live_runtime_manager.supports_offline_context() in (True, False)`:
  проверяет только тип возврата, всегда проходит. Настоящая логика
  (`"offline-context" in snapshot(...).get("capabilities", [])`,
  `live_runtime_manager.py:142`) не покрыта нигде (K5-файл
  test_live_runtime_manager.py её не трогает). План: заменить на настоящий
  тест с monkeypatch `snapshot` (capabilities со/без `offline-context` →
  True/False). **Выполнено:** тест заменён (3 кейса: capability есть, нет,
  пустой snapshot); прогон категории 137 passed.

**Наблюдения (фиксируются, правок не требуют):**

- Пара legacy-sim тестов в test_live_streaming_latency.py (`after` и
  `stranded under old policy`) — намеренная before/after канарейка с честной
  пометкой в docstring; faithful-путь покрыт отдельным тестом ниже. Оставить.
- В test_live_streaming.py ~10 inline fake-client классов с однотипным
  протоколом — бойлерплейт, не дублирование покрытия; консолидация
  возможна, но риск churn'а выше выгоды (решение YAGNI — не трогать).
- Три теста test_live_worker с `time.sleep(1.2)` — реальные потоки с
  bounded-join; вердикт прошлого аудита «оставить, при флаках чинить
  конкретные ожидания» остаётся в силе (сюит: 137 passed стабильно).

### K5. Runtime и модели

Прогон: 95 passed (1.4s). Файлы: test_runtime_manager.py (29),
test_model_manager.py (27), test_live_model_manager.py (8),
test_live_runtime_manager.py (6), test_live_runtime_client.py (5),
test_live_runtime_client_offline.py (5), test_local_runtime_client.py (4),
test_live_runtime_source.py (5).

**Сводка:** все 95 OK. Сильные места: реальный tar.zst multipart-раундтрип
с sha-проверкой, retry-на-зеркало и cleanup-семантика (cancel vs network),
маркер-семантика is_whisper_downloaded/is_pyannote_downloaded (включая
v3→v4 community-1 переключение), traversal-защита обоих менеджеров,
протокол-десинк клиента (несколько вариантов stdout), shutdown_soon против
долгого lock'а. Source-pin тесты live-runtime — намеренно жёсткие гвозди
контракта нативного сайдкара (сам сайдкар запинован).

**Находки (верифицировано пользователем; выполнено 2026-10-17):**

- **F-K5-1 (дублирование хелпера, test_model_manager.py).** Локальная
  `_make_whisper_cache` (стр. 31–50) — байт-в-байт та же семантика, что у
  `conftest.make_whisper_cache` (которым уже пользуется
  test_web_api_models.py), включая сигнатуру и запись маркера. План:
  импортировать из conftest, локальную копию удалить (`_mark_complete`
  остаётся — её использует `_make_pyannote_cache`).
- **F-K5-2 (пробел).** Логика `live_runtime_manager.supports_offline`
  (`"offline" in snapshot(...).get("capabilities", [])`,
  live_runtime_manager.py:147) не покрыта: во всех тестах функция только
  мокается на стороне bridge. План: один тест с monkeypatch `snapshot`
  (2 кейса) рядом с остальными в test_live_runtime_manager.py.
  **Выполнено:** F-K5-1 — локальный хелпер удалён, используется
  `conftest.make_whisper_cache`; F-K5-2 — тест `test_supports_offline_capability`
  добавлен. Прогон категории 96 passed; полный сюит 1503 passed.

### K6. Диаризация и спикеры

Прогон: 29 passed (0.5s). Файлы: test_diarize.py (15), test_speaker_names.py
(14).

**Сводка:** 28 OK. Сильные: чистые функции merge/assign с привязанными
регрессиями (tie-break, total-vs-single-turn), in-process waveform для
pyannote, assign_speaker_ids-варианты (unknown/unlabeled/online me-role),
интеграция set_speaker_names с сохранённым транскриптом, round-trip
speaker_name через json/txt.

**Находки (верифицировано пользователем; выполнено 2026-10-17):**

- **F-K6-1 (слабый regression-тест, test_diarize.py:197).**
  `test_interleaved_tiebreak_picks_earliest_speaker` по имени/докстрингу
  пиннит interleaved-баг («B выигрывал, несмотря на то что A заговорил
  первым»), но данные — смежные turn'ы A(0–5), B(5–10): при старом
  алгоритме («последний вклад»: A last=0, B last=5) результат был бы тем же
  (A), т.е. тест регрессию не различает и фактически повторяет
  `test_tiebreak_earliest_start`. План: заменить turn'ы на действительно
  interleaved (A 0–1, B 1–2, пауза, B 5–6, A 6–7 при сегменте 0–7: totals
  2s/2s, A earliest=0; старый алгоритм дал бы B) — тогда тест начнёт падать
  на старом коде и останется зелёным на текущем.
  **Выполнено:** turn'ы заменены на истинно interleaved (A 0–1, B 1–2,
  B 5–6, A 6–7 при сегменте 0–7); прогон категории 29 passed.

### K7. Анализ (AI-бэкенды)

Прогон: 177 passed (3.5s). Файлы: test_analysis.py (33),
test_analysis_groq.py (21), test_analysis_cerebras.py (24),
test_analysis_cancel.py (7), test_analysis_usage.py (12),
test_custom_api.py (29), test_openrouter_stream.py (15), test_sse.py (9),
test_groq_mock.py (16). Прочитано целиком (3933 строки).

**Сводка:** покрытие плотное и инцидент-привязанное: SSE-сборка/дельты/cancel
во всех четырёх транспортах, retry-матрицы (429/400-strip/транкейт),
usage-аккумуляция и правила cost-drop, loopback/proxy-развязка Custom API
(включая реальный локальный mock-server smoke), VAD-чанкинг Groq-движка
(регрессия «speech не привязан к 0»), chunk-cap/timeout формулы. Пара
groq/cerebras — намеренные per-provider контрактные близнецы, не дубли.

**Находки (верифицировано пользователем; выполнено 2026-10-17):**

- **F-K7-1 (инфра-дублирование, 4 копии).** Классы
  `FakeStreamResponse`/`_SseResponse`, `ReadOnlyResponse`/`_ReadOnlyResponse`
  и фабрика `_install_urlopen` продублированы почти дословно в
  test_analysis_groq.py (27–117), test_analysis_cerebras.py (29–113),
  test_openrouter_stream.py (24–115), test_custom_api.py (567–634).
  Различия невелики: захват headers (groq/cerebras), цель патча
  (`urllib.request.urlopen` vs `custom_api._urlopen`), у openrouter —
  сабклассы Stall/ConnectionReset. План: вынести общий
  `FakeStreamResponse(lines, *, headers=None)`, `ReadOnlyResponse(body, *,
  headers=None)` и `install_urlopen(monkeypatch, responses, *, capture=...,
  target=...)` в conftest (там уже живут `captured_stream`,
  `make_whisper_cache`, `ImmediateThread`), файлы оставляют только свои
  скрипты и сабклассы. Альтернатива — оставить как есть (варианты слегка
  расходятся, churn на 4 файла). **Выполнено:** общие
  `FakeStreamResponse`, `ReadOnlyResponse` и `install_urlopen(monkeypatch,
  responses, *, module=None)` добавлены в conftest; 4 файла переведены на
  них (groq/cerebras/openrouter — алиас `_install_urlopen`; custom_api —
  2-строчный шим с `module=custom_api`, два вызова `_ReadOnlyResponse`
  передают bytes). Прогон категории 177 passed.

### K8. Глоссарий и шаблоны

Прогон: 85 passed (3.4s). Файлы: test_glossary.py (44),
test_glossary_draft.py (16), test_templates.py (25).

**Сводка:** 84 OK. Сильные: нормализация терминов/вариантов со всеми капами
(80 символов, 8 вариантов, 250 записей, casefold-дедуп), apply_entries с
границей слова и регистром (C++/C++11), prompt_budget-зеркало
build_glossary_prompt, draft-схема со strict JSON schema и адаптивным
retry при reasoning-starvation, валидация стора шаблонов и merge с local-wins.

**Находки (верифицировано пользователем; выполнено 2026-10-17):**

- **F-K8-1 (косметика, test_templates.py:71).** В фикстуре
  `test_load_sanitizes_bad_templates_and_keeps_good_ones` два разных
  template-дикта склеены в одну строку (`...],"dup"]},   {"name": "Acme",
  "terms": ["dup"]},   # duplicate name -> dropped`); читается как мусор,
  хотя тест корректен. План: разбить на две строки, комментарий — над
  нужной записью. **Выполнено:** строка разбита; прогон 85 passed.

### K9. Интервью

Прогон: 84 passed (1.2s). Файлы: test_interview.py (32),
test_interview_bridge.py (28), test_interview_output.py (9),
test_interview_settings.py (10).

**Сводка:** 83 OK. Сильные: полный lifecycle бриджа (frozen snapshots,
stale-worker fencing, Stop-drain в sidecar, персистенция-фейл блокирует
Start/load/exit, restore битого sidecar, delete только после успеха),
privacy-инварианты (CV/инструкции не уходят в экспорт; ключи не попадают в
снапшоты), streaming-preview без утечки JSON, automatic-режим «без вопроса».
Тесты называют требование (INT-00x) в docstring — хорошая трассируемость.
Слойность перекрытий (core vs bridge) подтверждена как дополняющая.

**Находки (верифицировано пользователем; выполнено 2026-10-17):**

- **F-K9-1 (мелочь, test_interview_output.py:144).** В
  `test_accepts_segment_objects` переменная `loaded` вычисляется условным
  выражением и нигде не используется (проверяется только
  `load_interview_session(...) is not None`) — мёртвая строка. План:
  удалить её. **Выполнено:** строка и осиротевший импорт `load_saved_meeting`
  удалены; прогон 84 passed.

### K10. Вывод/история/экспорт

Прогон: 72 passed (1.1s). Файлы: test_output.py (58),
test_output_isolation.py (3), test_v4_contracts.py (11). Прочитано целиком.

**Сводка:** 71 OK. Сильные: atomic-write контракт (спай `Path.replace`,
sibling tmp, выживание WAV при провале записи), QUICK/improved/final
provenance в общем `.meta.json` (schema_version 2, legacy-чтение), mistimed
healing (P0 bug-hunt 2026-09-21: своп транспонированных пар + одно
предупреждение на процесс), mtime-fallback в локальной зоне, sidecar-сканы
(.meta/.qa/.analysis/.interview не транскрипты), isolation-гварды сюита.
v4-контракты: community-1, token=, DiarizeOutput unwrap, smoke-импорты.

**Находки (верифицировано пользователем; выполнено 2026-10-17):**

- **F-K10-1 (мелкое дублирование, test_v4_contracts.py:89).** Локальный
  класс `_Resp(payload)` — мини-копия `test_model_manager._Resp`, при том
  что файл уже импортирует оттуда `_patch_requests` и `_tree`
  (test_v4_contracts.py:74) и использует `_Resp` ровно один раз. План:
  добавить `_Resp` в тот же импорт, локальный класс удалить.
  **Выполнено:** импорт `_Resp` добавлен, локальный класс удалён;
  прогон 72 passed.

### K11A. Bridge: настройки/модели

Прогон: 185 passed (7.9s). Файлы: test_web_api_settings.py (85),
test_web_api_models.py (20), test_web_api_first_run.py (12),
test_web_api_misc.py (67). Прочитано целиком (4490 строк).

**Сводка:** 183 OK. Сильные: матрица consent-bypass (promised model /
whisper-id / no-model / room-exception / runtime-missing — все пять решений
различаются), локальный setup-plan и его download-ветки по движкам,
coupling при смене движка, frozen-generation защиты, exit-wait с autosave
и bounded timeout, provenance-метаданные и meeting-context бриджа,
enumerable-гвард `get_initial_state` на дрейф ключей.

**Находки (верифицировано пользователем; выполнено 2026-10-17):**

- **F-K11A-1 (дубль).** `test_tray_exit_confirmation_covers_question_worker`
  (test_web_api_misc.py:1308) и
  `test_tray_exit_confirmation_does_not_destroy_window` (:1526) — literal
  дубли: одинаковые FakeApi/FakeWindow, тот же вызов и те же три ассерта
  (confirmed=1, closed=0, destroyed=0). «Question worker» в имени первого —
  иллюзия: FakeApi.analysis_in_flight замокан булевым значением, реальное
  покрытие «question тоже in_flight» живёт в
  `test_analysis_in_flight_includes_live_question_worker`. План: удалить
  дубль :1308 (или :1526), оставив один tray-тест.
  **Выполнено:** :1308 удалён (остался
  `test_tray_exit_confirmation_does_not_destroy_window`).
- **F-K11A-2 (имя↔логика, мелочь).**
  `test_get_initial_state_includes_ui_language_for_both_values` (:1634)
  проверяет одно значение `ui_language == "ru"`; «both values» в имени ни на
  что не ссылается. План: переименовать в
  `test_get_initial_state_includes_ui_language`.
  **Выполнено:** переименован; прогон категории 184 passed (минус 1 тест),
  полный сюит 1502 passed; счётчики синхронизированы.

### K11B. Bridge: анализ/запись/импорт

Прогон: 240 passed (5.8s). Файлы: test_web_api_analysis.py (69),
test_web_api_glossary.py (52), test_web_api_recording.py (44),
test_web_api_import.py (34), test_web_api_qa_persistence.py (13),
test_web_api_transcription_cancel.py (12), test_web_api_live_streaming.py
(3), test_web_api_mcp.py (3), test_host.py (5). Прочитано целиком
(7028 строк).

**Сводка:** 238 OK. Сильные: publish/cancel-гонки анализа (событие cancel
ставится под локом — happens-before), stale-worker fencing и autosave в
исходную встречу, контракт Stop (сохранение при провале, восстановление
сессии, защита draft-аудио от очистки), batch-импорт с изоляцией файлов и
восстановлением состояния при отказе старта, privacy-инварианты Custom API
(сохранение профиля без сервера, ключи не в интерфейсах), safe-stem для
Windows-резервированных имён файлов.

**Находки (верифицировано пользователем; выполнено 2026-10-17):**

- **F-K0-1 (выполнено здесь, по итогам K0).** В `test_host.py` добавлен
  стаб `WebApi._prewarm_at_startup` — реальный `whisperx.load_model` из
  конструктора WebApi в тесте больше не запускается; прогон файла 6 passed.
- **F-K11B-1 (тавтологический assert, qa_persistence:227).** Строка
  `assert ok is True or ok is False  # return value is not the point here`
  и осиротевшее присваивание удалены; реальные проверки ниже сохранены.
  Прогон категории 240 passed.

**Решение по фикстурам (опрос из K3; верифицировано пользователем).**
Найдено ~15 per-file фабрик WebApi (`_make_api` / `_api` / `_import_api` /
`_worker_api` / `_stale_api` / `_cancel_api` / `_phase_api` /
`_quick_stop_api` и др.), 2 кросс-импорта хелперов между тест-файлами
(test_web_api_recording → test_web_api_models; test_v4_contracts →
test_model_manager) и 1 буквальная копия (фикстура test_web_api_first_run с
комментарием «copied from tests/test_web_api_glossary.py»). **Решено:
оставить как есть** — каждая фабрика сеет свой поднабор полей и документирует
зависимости своего флоу; ценность точечной/полной консолидации ниже риска
churn'а. Кросс-импорты признаны нормальной практикой переиспользования.

### K12. Платформа и инструменты

Прогон: 68 passed (1.7s). Файлы: test_updater.py (22), test_release.py (13),
test_single_instance.py (4), test_hotkey.py (4), test_window_placement.py
(8), test_prewarm_policy.py (6, прочитан в K0), test_req_tool.py (9).

**Сводка:** 66 OK. Сильные: update-канал (SemVer-выбор alpha/stable,
resumable Range-докачка, keep-partial vs terminal cleanup, sha/размер/
insecure-url/диск-гейты), launcher-скрипт с разбором содержимого PowerShell,
release-pins (installer.iss/ps1 гейты + реальный запуск фрагмента манифеста
через subprocess), single-instance через настоящие kernel-объекты,
window_placement с геометрией и retry, req-tool на синтетическом и реальном
реестре.

**Находки (верифицировано пользователем; выполнено 2026-10-17):**

- **F-K12-1 (дубль, test_updater.py).**
  `test_download_rejects_insufficient_space` (:311) ⊂
  `test_download_rejects_insufficient_space_removes_partial` (:296): тот же
  мок `disk_usage(free=0)` и та же проверка message_key; второй дополнительно
  держит stale partial и проверяет его удаление. План: удалить :311.
  **Выполнено:** :311 удалён.
- **F-K12-2 (тривиальный, test_hotkey.py:4).**
  `test_hotkey_manager_can_be_imported` — import-smoke, полностью покрытый
  остальными тремя тестами файла (каждый импортирует `hotkey`). План:
  удалить. **Выполнено:** удалён. Прогон категории 66 passed, полный сюит
  1500 passed; счётчики синхронизированы.

### K13. MCP

Прогон: 46 passed (0.9s). Файлы: test_mcp_server.py (9),
test_mcp_registration.py (22), test_mcp_queries.py (12),
test_mcp_main.py (3).

**Сводка: 46/46 OK, находок нет.** Протокол stdio (handshake, notifications,
ping, ошибки -32700/-32601/-32602), регистрация во всех пяти клиентах с
сохранением соседних настроек и бэкапами, отказ при нечитаемом конфиге,
идемпотентный disconnect, legaсу-очистка ZCode; read-only запросы с
provenance/ролями/draft; кадрирование loop с восстановлением после
crash/parse-error. Слойные перекрытия (server×queries) подтверждены как
дополняющие.

### F1. Frontend: lib/данные/локаль

Прогон: 350 passed (23s). Файлы: format (9), i18n (39), audio (7),
ai-providers (12), models (63), calendar (63), glossary (46),
glossary-counter-compact (3), phases (35), progress (23),
recent-questions (16), messages (12), sound (15), reference-check (1),
compiled-lock (3). Прочитано целиком.

**Сводка: 350/350 OK, находок уровня «дефект теста» нет.** Сильные:
`reference-check` (статический анализатор undeclared-идентификаторов по всем
компонентам), `i18n` (паритет 15 локалей + скан backend `_msg(`-ключей),
`calendar` (Intl-формулы для всех локалей + mounted HistoryView-поиск с
tr-фолдингом и «расширяющимся» периодом), `sound` (мотивы/гейтинг/
cooldown + e2e через applyEvent), `ai-providers` (mount-панели с моком,
повторяющим правила бэкенда), `models` (constructors/view/recommendQuant).
Source-regex пины (audio stage 4, ai-providers stage 4, models tab contract)
— намеренные контракты, отмечавшиеся и прошлым аудитом.

**Наблюдения (без правок):**

- В i18n feature-ключевые тесты гоняют 15 локалей на фиксированный список
  ключей, хотя паритет локалей уже доказан тестом «identical key sets» —
  избыточно, но дёшево и служит регресс-пином «забыли добавить ключ».
- Sidebar-плитки (download plates) присутствуют в `recent-questions` —
  кросс-проверка с `live-sidebar` (F2) на перекрытие.

### F2. Frontend: UI рекордера/live

Прогон: 146 passed (11s). Файлы: recorder (36), live-sidebar (23),
live-qa (5), transcription (23), transcription-tape (12), speaker (7),
fullscreen (8), workspace-tabs (7), guide (7), summary-footer (5),
feedback (12). Прочитано целиком.

**Сводка: 146/146 OK, находок уровня «дефект теста» нет.** Сильные:
recorder (дедупликация Start, состояния Stop/save_error/retry, generation
fencing live-дельт, rAF-цикл кольца уровня с spy на записи), live-sidebar
(auto-follow со wheel/pointerdown/возвратом, lag-полоса, mode-dropdown
hints), transcription-tape (инварианты кинематики ленты: сохранение
материала, касательные соединения, скорости катушек), feedback
(a11y-анонсы: дедупликейт urgent, пауза таймеров по pointer+focus,
вложенные диалоги/inert, 100-апдейтные каденции), transcription
(decode-формулы фаз + i18n-проверки по 15 локалям).

**Наблюдения (без правок):**

- `workspace-tabs.test.mjs` остаётся source-regex набором (прошлый аудит
  2026-09-21 рекомендовал миграцию на mount-тесты, отложена); пины (dlPlate
  правила, roving tabindex, skip-link) ценны и живые.
- Плитки загрузок покрыты дважды: поведенчески в `recent-questions` (F1) и
  source-пином в `workspace-tabs` (F2, добавляет error-плитку и
  retryLiveDownload). Признано дополняющим.

### F3. Frontend: интервью/настройки/дизайн

Прогон: 315 passed (27s). Файлы: interview (42), interview-ui (21),
settings-dialog-mount (1), primitives (120), contrast (56),
appearance-animations (14), participation (14), participation-motion (13),
questions-motion (9), summary-motion (9), transcription-tape-motion (16).
Прочитано целиком (4175 строк). Перепроверено на `.only`/`.skip`/`todo` —
нет. Числа в таблице категории приведены к фактическим: `contrast` — 3
test-сайта в циклах по стилям × темам дают 56 тестов; `questions-motion` и
`summary-motion` — по 8 сайтов + `${state}`-циклы, итого по 9.

**Сводка: 315/315 OK, находок уровня «дефект теста» нет.** Сильные:

- `interview` (42): валидация профиля (пустой сендабельный, оверлимиты
  отклоняются по полю, язык — только auto и коды), нормализация снапшотов
  (конверт `{ok, session}`, мусор → пустая сессия, повторный retry не плодит
  дубли), fencing дельт и событий (чужой job/сессия не матчатся, отменённый
  task не оживает, numeric Python job id), извлечение вопроса по последнему
  непрерывному them-блоку, concurrency-гарды (параллельные Get → один
  запрос; отложенные ответы не перезаписывают reset / authoritative event /
  cancel / new-meeting clear), ручная правка вопроса выживает
  pause/resume/remount, i18n 15 локалей.
- `interview-ui` (21): замороженный вопрос в подписи ответа, stable ask slot
  вне скроллера, Cancel в том же слоте, двойное нажатие → один запрос,
  Ctrl+Enter не стреляет в IME-композиции, 95 обновлений транскрипта без
  авто-запросов, stale/empty вопросы падают на committed them, битые
  дубликаты history id рендерятся без падения.
- `primitives` (120): фокус-механика диалогов (trap, nested + restore
  opener, inert, disabled close, backdrop не tab-stop), listbox (type-ahead,
  disabled skip, Escape-слои), Collapsible, Space-гейтинг, nav настроек,
  плюс слой source-контрактов дизайн-системы (рецепты рельса/кольца/полей,
  тональные палитры, токены, «legacy `.card` убран»).
- `contrast` (56): WCAG-контрасты по стилям × темам — фокус против
  dialog/field/page поверхностей, пары fg/bg и tone-on-notice-fill.
- `appearance-animations` (14): mount-фейды и reduced-motion гарды, включая
  «one-shot не переигрывается» и dual static variants.
- `participation` (14): честная математика (сумма долей 100, перекрытие —
  один раз в тишину и per-speaker в доли), unreliable-фильтр, палитра.
- `participation-motion` (13): entrance-политика (hidden mount, Animations
  off, reduced motion), одна временная ось + accessible table, hatched
  unreliable с одним объяснением, 15 локалей с native-процентами,
  keyboard/Space не запускает запись, cleanup подписок, Svelte-scoping без
  a11y-warning.
- `questions-motion` (9): completion-политика (только новый ответ, no replay
  в hidden pane, restore истории не празднует), indeterminate vs процент,
  история на 50 ответов.
- `summary-motion` (9): сцена и focus Cancel переживают стриминг, completion
  только для нового успеха, без фейковой reasoning-фазы, tracking соединений
  под rotate/scale + cleanup.
- `transcription-tape-motion` (16): парковка часов без catch-up, continuity
  катушек при обмене, blur при перемотке, zero-width mount, уникальные
  gradient id, один accessible owner прогресса, optimistic admission с
  rollback, batch per-file сессии и очередь как единственный владелец
  отмены.

**Наблюдения (без правок):**

- `primitives.test.mjs` (1574 строки, 120 тестов) смешивает mounted-тесты
  поведения компонентов (~40) и source-пины дизайн-системы (~80). Разбивка —
  кандидат (`design-contract.test.mjs`), но пины дешёвые и живые; прошлый
  аудит уже оставлял аналогичную рекомендацию для `workspace-tabs` без
  миграции.
- Кросс-категорийные перекрытия признаны дополняющими: плитки загрузок —
  поведение в F1 (`recent-questions`), fade-контракт в
  `appearance-animations`; темы — пин в `primitives` + расчёт в `contrast`.
- `settings-dialog-mount` — единственный mount-smoke диалога настроек
  (открытие на вкладке Models с инвентарём); внутренности покрыты
  `primitives` и backend-тестами. Оставить как есть.

## Итог аудита (2026-10-17)

Финальный полный прогон после всех правок:

| Сюит | Команда | Результат | Время |
|---|---|---|---|
| pytest | `.venv\Scripts\python.exe -m pytest tests -q` | **1500 passed**, 0 fail/skip | 50.9s |
| node | `node --test --test-concurrency=1 frontend/tests/*.test.mjs` | **811 passed** (151 suite), 0 fail/skip/todo | 67.6s |

Динамика pytest: 1498 (K0) → 1501 (K1) → 1502 (K2) → 1503 (K5) → 1502
(K11A) → 1500 (K12, финал); node — 811 без изменений. Счётчики в
`AGENTS.md`/`README.md` синхронизированы по ходу; финальная сверка
подтвердила актуальность (1500 / 811).

Закрыто 23 находки точечными правками; K13, F1, F2, F3 — чистые категории.
Ключевые: F-K0-1 (реальный `whisperx.load_model` из конструктора WebApi в
`test_host` — prewarm замокан), F-K7-1 (4 копии транспортных стабов →
conftest, −143 строки), F-K6-1 (tiebreak-тест не различал регрессию), F-K4-1
(тавтология capabilities → реальный тест), F-K1-6/F-K2-1/F-K12-1/2
(тривиальные и дубли удалены), пробелы load_tokens / devices / storage /
supports_offline закрыты новыми тестами. F-K0-2 (torchcodec warning)
оставлен как окруженческое предупреждение — тест зелёный, дефекта теста нет.

Пункты прошлой ревизии `test-suite-review-2026-09-21` перепроверены:
rename `test_live.py` и split `test_web_api_misc.py` — оставлены как есть
(правок не вносилось), `workspace-tabs` mount-миграция отложена повторно,
«хрупкие но нужные» (`compiled-lock`, `live_streaming_latency`,
`live_worker`) подтверждены стабильно зелёными прогонами.

Наблюдения без правок (зафиксированы): per-file фикстуры WebApi — оставить
(решение K11B); мёртвая ветка `isinstance(loopbacks, dict)` в
`audio/devices.py` — кандидат вне тестового аудита (K2); `primitives.test.mjs`
— кандидат на split mounted/source (~40/~80).

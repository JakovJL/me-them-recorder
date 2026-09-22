# Аудит хвостов — функции, удалённые из приложения, но оставшиеся в коде

**Дата:** 2026-09-22.
**Статус:** ИСПОЛНЕНО в v0.1.0-alpha.245 (ярус 1: `transcribeFile`,
`save_stream_wav`, `peak_normalize`) и v0.1.0-alpha.246 (ярус 2: все
мост-методы, алиасы, `apply_mapping`, цепочка `estimate_analysis`, i18n
`status.remapDone`, моки и строки доков). Ярус 3 (превентивная проверка в
`tools/`) не выполнялся. Правка аудита при верификации:
`error.retranscribeNoAudio` — НЕ сирота, его возвращает живой
`improve_transcript` (`gui/web_api.py`), ключ оставлен; тест-кейсы
`diarization_available` пикера и снапшота шаблонов перенесены на живые
пути вместо удаления. Ниже — исходный текст аудита.

**Метод.** Метод считается хвостом, если во всём `frontend/src/`
(компоненты + `lib/`) нет ни одного вызова `call('<method>')` / `api.<method>()`,
а остаются только: dev-мок в `frontend/src/lib/bridge.js` (`installDevApi`),
питоновские тесты в `tests/` и упоминания в доках. Для питоновских хелперов —
та же логика относительно прод-вызовов (выживает только тестовый импорт).
Номера строк — ориентир на 2026-09-22.

**Почему это важно.** Хвост — не просто «мёртвые строки». Это: (а) публичная
поверхность моста, которую FRONTEND.md обещает и которую приходится
тестировать и описывать вечно; (б) поверхности для регрессий (любой рефактор
должен сохранять контракт, которым никто не пользуется); (в) счётчики тестов
и i18n-ключи, которые носим с собой; (г) ложные ориентиры для агентов и
новых людей — «для чего этот метод?».

## Сводка

| Категория | Сколько | Уровень риска удаления |
|---|---|---|
| Мост-методы без вызовов из фронтенда | 10 | BREAKING по правилам AGENTS.md (SemVer, prerelease-счётчик) |
| Алиасы обратной совместимости | 2 | То же |
| Питоновские хелперы без прод-вызовов | 3 | PATCH (внутренние символы) |
| Мёртвые обёртки фронтенда | 1 | PATCH |
| Хвосты-спутники (моки, i18n, доки) | — | убираются вместе с хозяином |

## 1. Мост-методы, которые фронтенд больше не вызывает

Проверка: `rg "call\('<имя>'|api\.<имя>\("` по `frontend/src/` даёт только
совпадения в dev-моке `bridge.js`.

| Метод | Где живёт | Тесты | Комментарий |
|---|---|---|---|
| `remap_speakers` | `gui/web_api.py:4324` | **нет вообще** | Самый сильный кандидат. Старый диалог переназначения спикеров; заменён на `set_speaker_names` (редактор имён в TranscriptView). Остался от него i18n-ключ `status.remapDone` ×15 локалей. Внутри использует легаси-`diarize/assign.apply_mapping`. Внимание: `error.noSegmentsRemap` — **живой**, его использует `set_speaker_names` (web_api.py:995) |
| `re_transcribe_with_template` | `gui/webapi/glossary.py:458` | 4 (`test_web_api_glossary.py:497-546`) | Re-transcribe по шаблону. UI использует только `apply_template_to_transcript` + `undo_template_apply` + Improve. Задокументирован в FRONTEND.md и `docs/design/GLOSSARY_TEMPLATES.md`. Отдельный ключ `error.retranscribeNoAudio` ×15 |
| `get_analysis_estimate` | `gui/webapi/analysis.py:1293` | 3-4 | Осознанный хвост: FRONTEND.md сам пишет «kept on the bridge; the Summary UI no longer calls it», а спека `docs/superpowers/specs/2026-09-14-summary-generation-phases-design.md` решила «removing a public bridge method is breaking; revisit at 1.0». Держит на себе всю цепочку `estimate_analysis` (`analysis/core.py:540`, `analysis/openrouter.py:279`, экспорт в `analysis/__init__.py`) и большой фейковый блок в dev-моке |
| `save_custom_api` | `gui/webapi/analysis.py:546` | 1 | «Исторический путь» check-каталог→pick-model→enable. Заменён профилями (`save_custom_profile`). PLANS.md предлагал оставить для совместимости, но UI его уже не зовёт |
| `list_custom_profiles` | `gui/webapi/analysis.py:371` | 0 (только фронт-мок `ai-providers.test.mjs`) | UI читает профили из `$settings.custom_api_profiles` (initial state + эхо save/select/delete). Кандидат на удаление вместе с `save_custom_api` |
| `activate_model` | `gui/webapi/models.py:1111` | 3 (`test_web_api_models.py:240-277`) | Нод-тест `primitives.test.mjs:1027` прямо запрещает компонентам его вызывать («models section offers no activation — the sidebar is the one place»). Единственный живой путь смены модели — `set_engine(engine, model)` / `set_model` |
| `get_models_state` | `gui/webapi/models.py:295` | 3 | Данные приходят событием `models_state` и через `get_initial_state`; прямого JS-вызова нет |
| `list_glossary_templates` | `gui/webapi/glossary.py:161` | 5 | Аналогично: только событие `glossary_templates` + initial state |
| `pick_audio_file` | `gui/web_api.py:2471` | 1 (`test_web_api_import.py`) | Кнопка импорта ушла на мульти-пикер `pick_audio_files` ещё и для одного файла (Recorder.svelte `pickAudioFile`). Комментарий в `pick_audio_files` («the single-file method stays for the one-file card flow») сам стал дрейфом |
| `get_live_streaming_setup` | `gui/webapi/models.py:108` | да | Как JS-вызов мёртв, но внутри бэкенда живой (старт записи, prewarm, `_models_snapshot`). Удалять можно только «публичную поверхность» — сделать приватным хелпером, а не выпиливать |

Смежный пограничный случай: `save_stream_wav`/`_write_silence` — не мост, но
та же семья, см. раздел 3.

## 2. Алиасы обратной совместимости

- `open_telegram_contact` / `open_email_contact` (`gui/web_api.py:4304`,
  `4311`) — docstring прямо говорит «Backward-compatible alias: … now copies
  to clipboard». UI зовёт только `copy_telegram_contact` / `copy_email_contact`
  (SettingsDialog `copyContact`). Обе ветки покрыты тестом
  (`test_web_api_misc.py:208-210`), т.е. тесты алиасов тоже тянем зря.

## 3. Питоновские легаси-хелперы (прод-вызовов нет, только тесты)

- `audio/io.save_stream_wav` (`audio/io.py:166`) — «Backward-compatible WAV
  writer used by older callers and tests»; реальный код пишет через
  `save_stream_audio`. Вызывается только из `tests/test_audio_io.py`.
- `audio/preprocess.peak_normalize` (`audio/preprocess.py:100`) — BACKEND.md
  честно пишет «the legacy peak_normalize remains». Вызывается только из
  `tests/test_preprocess_robust_normalize.py`.
- `diarize/assign.apply_mapping` (`diarize/assign.py:82`) — единственный
  прод-вызов — внутри мёртвого `remap_speakers`. Умрёт вместе с ним. Есть
  прямые тесты (`test_diarize.py`), которые тоже уйдут.

## 4. Мёртвые обёртки фронтенда

- `transcribeFile()` (`frontend/src/lib/recorder.js:164`) — обёртка
  одноразового `pick_audio_file`. После перехода импорта на
  `transcribeFiles()` (мульти-пикер на все случаи) не вызывается ни одной
  кнопкой. Кандидат на удаление без всякого SemVer-вопроса.

## 5. Хвосты-спутники (умрут вместе с хозяином)

- **Dev-мок `bridge.js`:** блок `get_analysis_estimate` (строка ~533),
  `remap_speakers`, `save_custom_api`, `list_custom_profiles`, `activate_model`,
  `re_transcribe_with_template`, `pick_audio_file`, `open_*_contact`,
  `list_glossary_templates`, `get_models_state`, `get_live_streaming_setup`.
- **i18n-ключи-сироты** (в каждом из 15 локалей):
  `status.remapDone` — только для `remap_speakers`;
  `error.retranscribeNoAudio` — только для `re_transcribe_with_template`.
  Осторожно: `error.noSegmentsRemap` НЕ сирота (используется
  `set_speaker_names`).
- **Доки:** строки «Bridge contract» в FRONTEND.md (для каждого метода),
  `docs/design/GLOSSARY_TEMPLATES.md` (таблица + раздел про
  `re_transcribe_with_template`), `docs/STAGE1_FULL_REFERENCE.md` (списки
  методов), BACKEND.md (упоминания `estimate_analysis`, `save_custom_api`).

## 6. Проверено — НЕ хвосты (не удалять)

- `list_custom_models` — жив: кнопка Load models в Custom API панели
  (`SettingsAiSection.svelte`), плюс внутренний вызов из `save_custom_api`.
- `improve_transcript` — вызывается через обёртку `improveTranscript`
  (TranscriptView → Improve dialog).
- `transcribe_imported_file` / `transcribe_imported_batch` — живы
  (обёртки `transcribeImportedFile` / `transcribeImportedBatch`,
  Recorder.svelte:211 / recorder.js:215).
- `save_stream_audio`, `transcribe_live_chunk`, `first_speaker`,
  `default_speaker_label`, `transcribe_room(with_diarization=False)` —
  у всех есть живые прод-потребители.
- `formatBytes` в RightSidebar — находка P3 из
  [`bug-hunt-2026-09-21.md`](bug-hunt-2026-09-21.md) уже устранена
  (импорт вычищен, RightSidebar импортирует только `formatDuration`).

## 7. План удаления

Правило версии: удаление **публичного** мост-метода проект считает breaking
(«removing a public bridge method is breaking», спека 2026-09-14). Пока идёт
альфа, пользовательски заметного изменения нет, поэтому по правилам
AGENTS.md «Versioning» это тот же prerelease-счётчик: bump
`0.1.0-alpha.244` → `0.1.0-alpha.245`. Удаление только внутренних
питоновских символов и фронтенд-обёрток — PATCH-уровень, тоже живёт под тем же
счётчиком (в альфе любое изменение — bump).

Двухъярусный порядок (безопасное сначала):

1. **Ярус 1 — без вопросов о совместимости:**
   - удалить `transcribeFile()` из `frontend/src/lib/recorder.js`;
   - удалить `save_stream_wav` (перенести полезный тест-кейс на
     `save_stream_audio`) и `peak_normalize` (аналогично) — заодно правятся
     BACKEND.md и счётчики тестов в README/AGENTS;
   - прогнать `pytest` + `node --test`, пересчитать счётчики, bump
     `-alpha.N`, синхрон Frontend/Backend-док, коммит `refactor:`.
2. **Ярус 2 — мост-методы (одним коммитом, одним bump):**
   - `remap_speakers` (+ `apply_mapping` + его тесты + `status.remapDone`),
   - `re_transcribe_with_template` (+ `error.retranscribeNoAudio` +
     раздел в design/GLOSSARY_TEMPLATES.md),
   - `get_analysis_estimate` (+ `estimate_analysis` в
     `analysis/core.py`/`openrouter.py`/`__init__.py`, фейковый блок мока),
   - `save_custom_api` + `list_custom_profiles`,
   - `activate_model`, `get_models_state`, `list_glossary_templates`,
     `pick_audio_file`, `get_live_streaming_setup` (последний — понизить до
     приватного `_live_setup_snapshot`, прод-вызовы сохранить),
   - `open_telegram_contact` / `open_email_contact`,
   - их питоновские тесты (в т.ч. тесты алиасов), dev-моки, строки FRONTEND.md,
     docstrings; проверка, что `docs/STAGE1_FULL_REFERENCE.md` — помечен
     архивным или правится.
   - Прогнать оба сюита, пересчитать «1256 tests» в README + AGENTS
     (см. «Tests» там), bump, `docs:`/`refactor:`-коммит, review gate.
3. **Ярус 3 — превентив:** добавить в `tools/` проверку (или vulture +
   кастомное правило), которая падает, когда мост-метод не имеет вызовов из
   `frontend/src/`, а i18n-ключ не имеет потребителя, кроме своей локали.
   Тогда следующая чистка не потребует ручного обхода по 15 локалям.

## 8. Не делать

- Не удалять `error.noSegmentsRemap` (живой).
- Не удалять `_import_diarization_available`, `import_audio_exts`,
  `import_dialog_filter` — используются обоими пикерами.
- Не трогать `get_meeting_audio`, `test_microphone_*`, `defer_local_setup`,
  `download_local_setup`, `complete_first_run_guide` — все имеют живые
  вызовы из FirstRunGuide / AudioPlayer / LocalSetupDialog.

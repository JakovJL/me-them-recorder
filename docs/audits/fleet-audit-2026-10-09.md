# Аудит: параллельная перекрёстная проверка (2026-10-09)

Статус: **передан исполнителю** — чинить раздел 1, НЕ «чинить» раздел 2.
Метод: 45 read-only агентов (13 + 32) по независимым задачам, затем 6
адверсариальных агентов перепроверяли каждую кандидатку-находку с задачей
«опровергни». Все прогоны на момент аудита зелёные: pytest 1469/1469,
node 771/771, `npm run build` ок, i18n-паритет 1133 ключа × 15 локалей,
`tools/req.py --check` exit 0.

Контекст дерева: ветка `codex/interview-and-live-transcription-fixes`
(interview-фича α.286–288 закоммичена в `5404cd5`; `main` — α.285
`13ed6e0`), исходник `config.APP_VERSION = 0.1.0-alpha.289`.

---

## 1. Подтверждённые находки — чинить

### 1.1 Непереведённые UI-строки: 6 ключей × 13 локалей (пользовательски видимо)

Ключи: `settings.hotkeyStart`, `settings.hotkeyStop`, `status.draftSaved`,
`workspace.export`, `workspace.exportSuccess`, `workspace.exportFailed`.

- Значение = английский оригинал во **всех** локалях, кроме ru (переведена
  полностью) и uk (переведены только hints, `uk.js:434-435`). Не только
  de/ja/zh, как казалось изначально.
- Файлы: `frontend/src/lib/i18n/locales/*.js`, строки ~38–43
  (hotkeyStart/Stop, export*) и ~246 (draftSaved).
- Референсы-переводы: `ru.js:66`, `ru.js:246-247`, `ru.js:745-747`.
- Правило репозитория: UI-строки во все 15 локалей, никаких хардкодов.
- **Не трогать** `summary.tokenOne` в zh — «token» в китайских UI
  легитимно не переводится (`zh.js:288,291,309,314,422`).

### 1.2 Белые иконки Play/Pause невидимы в светлой теме (настоящий баг)

`frontend/src/components/Recorder.svelte:897` (`.transport-pause`): lucide
Play/Pause с жёстким `color="#fff"` на фоне `var(--bg-elev-2)` — это
поднятая карточка, не заливка. Светлая тема: фон `#e2ded4`, текст
`#26221b`, иконки белые → почти невидимы.

- Фикс: убрать `color` с иконок — lucide наследует `currentColor`
  (= `var(--text)`).
- **Важно:** остальные 7 мест с `#fff` НЕ менять
  (`Recorder.svelte:837/1406/1427/1493`, `TopBar.svelte:175`,
  `Sidebar.svelte:568`, `ExitConfirmDialog.svelte:55`) — там белое на
  record/danger-заливках намеренно; замена на `var(--on-accent)`
  сломала бы вид (см. раздел 2).

### 1.3 Дублированные константы — 3 группы на консолидацию

a) **MODEL_SAMPLE_RATE 16000 — самый опасный дрейф.** Владелец
   `config.py:176`; захардкоженные копии: `transcribe/streaming.py:16`,
   `transcribe/silence.py:27`, `transcribe/native_engine.py:32`,
   `transcribe/offline.py:36`. Все четыре считают окна/фид поверх аудио,
   уже ресемпленного по config-значению: смена конфига молча ломает их.
   Фикс: импорт из config (config.py импорт-лёгкий, os/sys; pipeline.py:188
   и groq_engine.py его уже импортируют).

b) **User-Agent `MeThemRecorder/{APP_VERSION}`** — один концепт, 5 копий:
   `analysis/groq.py:33`, `analysis/cerebras.py:31`,
   `transcribe/fallback.py:29` (её комментарий: «Same rule as
   analysis/groq.py») + инлайн f-string `updater.py:154`,
   `credentials.py:346`. Фикс: один источник (config или маленький
   http-утилит).

c) **Interview-потолок 128k:** `analysis/interview.py:29`
   `DEFAULT_MAX_PROMPT_CHARS` vs `gui/webapi/interview.py:53`
   `_INTERVIEW_MAX_PROMPT_CHARS` — чистое зеркало (собственный комментарий
   gui: «core INT-003 rule»); gui уже импортирует core (`_interview_core`,
   :40), параметр core-функции и так имеет этот дефолт
   (`analysis/interview.py:416`). Фикс: использовать имя константы core.

**НЕ консолидировать:**
- −50 dBFS: `transcribe/pipeline.py:34-37` = `gui/webapi/_common.py:24`
  — равенство намеренное (комментарий «Match the capture-health
  boundary»; правило слоёв «transcription never imports gui» —
  `transcribe/fallback.py:36`). `transcribe/silence.py:29` `FLOOR_ABS_DB`
  — независимый верхний кламп адаптивного пола [−60,−50], тюнинг α.281.
- `analysis/core.py:26` `MAX_CHUNK_CEILING = 128_000` — ДРУГОЙ концепт
  (чанк-потолок транскрипта, ограничен context//2, `core.py:53-58`);
  совпадение с interview-потолком случайно.

### 1.4 Мёртвые i18n-ключи: ~50 (не 215!) + мёртвый `confirmClearQuick`

Реально мёртвых ~50 из 1133 (~4,4%). Выборочно подтверждены:
`quick.improvingTitle`, `settings.liveModel*`, `settings.liveMethodStreaming(+Desc)`,
`liveLanguageBeta*`, `sidebar.liveModelBlocked`, `glossary.autoApply`,
`interview.questionLabel`, `transcript.retranscribe*`,
`summary.phaseSend/Write/Merge/Finalize` (базовые варианты; используются
только `*Title` — `SummaryProgress.svelte:36-37`), `workspace.*`,
`templates.variantsCount`, `error.interviewBusy/NoApiKey`,
`settings.badgeLive`.

**Ловушка при чистке:** 165 «подозрительных» ключей ЖИВЫ — бэкенд шлёт
литеральные i18n-ключи (`updater.py:230`, `gui/web_api.py:2320/2376`,
`gui/webapi/analysis.py:1238`, `credentials.py:213-380`), фронтенд
переводит их в рантайме (`bridge.js:1135/1142` → `Toasts.svelte:59` →
`feedback.js:20`); плюс plural-алиасы (`i18n/index.js:37-41`) и
динамические префиксы (`assistants./feedback./language./localSetup.stage./
mode./rightbar.`). Не удалять `error.*/warn.*/status.*/credentials.*`
без сверки с бэкенд-эмиттерами.

`sidebar.confirmClearQuick` (`live-feature.js`: en L176, ru L192, ещё 13
локалей) — мёртв с `753e3c5` (15.09, рефакторинг очистки source-audio),
вызовов ноль. Удалить из всех 15 секций `live-feature.js`. Перед любым
удалением ключа: grep по всему репо (включая `*.py`) на точное имя.

### 1.5 `output_dir` — мёртвая настройка, задокументированная как работающая

`BACKEND.md:47` документирует `settings.output_dir` как «опциональный
пользовательский override» (`settings.py:318-319`, «None =
config.OUTPUT_DIR»). Фактически **никто не читает**: ни frontend, ни
production-бэкенд — `output.py` использует `config.OUTPUT_DIR` напрямую
(`output.py:20,107`).

Решение за владельцем, одно из двух:
1. реализовать чтение override в `output.py` (новая возможность →
   пререлиз-бамп), или
2. удалить ключ из `settings.py` + строку из `BACKEND.md` (честнее по
   YAGNI; PATCH).

### 1.6 Док-дрейф: `pytest.ini` нет в карте AGENTS.md

`pytest.ini` — tracked-файл, но отсутствует в «Repository map»
(`AGENTS.md:282+`) и в README; сосед `requirements-build.txt` в карте
есть. Добавить строку.

**НЕ дрейф (проверено, scoping корректен):** `set_window_placement`
(`gui/web_api.py:4437`, docstring «not exposed to JavaScript»,
вызывается только из `gui/host.py:243`) — FRONTEND.md правильно держит
его вне JS-контракта, документируя при этом расширитель
(`FRONTEND.md:41-42`) и sibling `set_tray_controller`
(`FRONTEND.md:251`). Метадоки `HEARTBEAT/IDENTITY/SOUL/TOOLS/USER.md` —
git-ignored локальные файлы (`.gitignore:86-90`), карта корректно их
не упоминает. `requirements.txt` покрыт прозой README (`README.md:109-110`).

---

## 2. Опровергнутые утверждения — НЕ чинить

Первоначальный список находок частично не пережил адверсариальную
перепроверку. Чтобы исполнитель не вернул ложные срабатывания:

1. **«`confirmClearQuick` без плейсхолдеров — баг плейсхолдеров в 13
   локалях»** → ключ мёртв (раздел 1.4), а `interpolate.js:17-19` молча
   игнорирует переданные, но отсутствующие в шаблоне плейсхолдеры —
   никакого пользовательского эффекта.
2. **«9× `#fff` → `var(--on-accent)`»** → посылка неверна: `--on-accent`
   в дефолтной кассетной теме — тёмная туш `#26221b` (`theme.css:34`),
   белая только в индиго (`theme.css:189`). Сайты сидят на
   record/danger-заливках, для которых ink-токена нет вовсе.
   Единственное реальное исключение — 1.2 (один сайт на `bg-elev-2`).
3. **«215 мёртвых i18n-ключей (~19%)»** → 165 из них живы через
   бэкенд-эмиттеры и plural-алиасы; реально ~50 (раздел 1.4).
4. **«22 мёртвых экспорта lib»** → выборочная проверка: 4 из 5
   используются внутри своих модулей (`lerp` в `tape-mechanics.js:31` —
   единственный по-настоящему мёртвый из выборки); лишним является
   только само слово `export`. Кандидат на мелкую чистку, не «22 мёртвых».
5. **«Слить −50 dBFS в одну константу»** → равенство намеренное,
   разделение слоёв задокументировано в коде (раздел 1.3).
6. **«FRONTEND.md не знает `set_window_placement` — дрейф контракта»** →
   метод host-only, scoping документа корректен (раздел 1.6).
7. **«`summary.tokenOne` в zh непереведён»** → легитимный англицизм
   (раздел 1.1).

---

## 3. Проверено чистым — не ре-аудитить вслепую

- **Бридж:** все 110 вызовов frontend→backend резолвятся в реальные
  методы (bridge.js ↔ web_api.py + webapi/*). События: `hotkey-start/stop`
  — единственный push-канал (`gui/host.py:148-149`), слушатели сходятся
  (`App.svelte:63-64`).
- **Атомарная запись** (tmp + same-dir `replace`) без байпасов:
  `output.py:403` (helper, все записи вывода), `settings.py:597-602`,
  `templates.py:290-296`, `credentials.py:52-75`. Каверзы: нет fsync
  (потеря — да, порча — нет), `.bak`-ротация не атомарна (бэкапы only).
- **Безопасность:** секретов в коде нет; `.env` в gitignore
  (`.gitignore:43`); стем-синки ограждены `_safe_stem`
  (`output.py:27-32`); 2 намеренных unguarded read-синка аудио-импорта
  (`web_api.py:2674,2820`) — приемлемо для локального приложения;
  eval/exec/pickle/shell=True — ноль.
- **Требования:** APP-001..010 и TRN-001..012 — все с кодовыми
  доказательствами. `tools/req.py --check` — exit 0, 61 требование.
- **Доки:** 44/44 md-ссылки резолвятся; RELEASE_HISTORY подлинна
  (10/10 версий = коммиты); версия α.289 синхронна в 4 местах;
  счётчики тестов в документах точны (1420 defs + 49 параметризация =
  1469; 712 регистраций + 59 циклов = 771).
- **Прочее:** SemVer-логика апдейтера корректна и покрыта тестами
  (`updater.py:65-134`, `tests/test_updater.py:76-96`); каталоги моделей
  консистентны с BACKEND.md; все пути из единого `DATA_DIR`; упаковка
  резолвится (stale `build/windows-version-info.txt` — норма,
  регенерируется сборкой); метаданные движков совпадают с AGENTS.md;
  ноль TODO/FIXME; ноль случайных print/console.log.

## 4. Сигналы (не ошибки)

- Толстые файлы: `gui/web_api.py` 4607 строк, `gui/webapi/analysis.py`
  1829, `frontend/src/lib/bridge.js` 1826, `Recorder.svelte` 1694 —
  при следующем касании думать о разрезании.
- `.env` без ограничительных ACL (полагается на Default ACL) —
  опционально выставлять icacls при записи токена.
- Главный JS-бандл 1,77 МБ — vite предлагает `manualChunks`.

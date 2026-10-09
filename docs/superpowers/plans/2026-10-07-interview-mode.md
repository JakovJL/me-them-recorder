# Режим интервью — полный план фичи (Interview mode Implementation Plan)

> **Для агентов-исполнителей:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Пользователь уже запросил исполнение — вопросов про approval и вариантов плана не задавать; сохранить это дерево, не создавать ветки, не коммитить и не пушить без явной просьбы.

**Goal:** Сценарные подсказки ответов на интервью на профиле Call: явная подготовка (CV/позиция/пожелания/язык), кнопка «Получить ответ» на последнем готовом вопросе интервьюера, один самодостаточный запрос на провайдер с полным разговором и всеми прошлыми подсказками, честный бюджет контекста без скрытого ужатия и атомарное персистентное хранение сессии рядом с транскриптом.

**Architecture:** Чистое провайдер-нейтральное ядро в `analysis/interview.py` (профиль, вопрос, контекст, генерация на существующих транспортах); жизненный цикл сессии, снимки и отмена/повтор в `gui/webapi/interview.py` (`InterviewMixin`, свой lock/epoch/cancel), только hooks в `gui/web_api.py` и restore/invalidate в `gui/webapi/history.py`; аддитивный sidecar `<stem>.interview.json` (`version: 1`) в `output.py`; аддитивные ключи в `settings.py`; тонкий контракт и чистые правила в `frontend/src/lib/interview.js`, панели `InterviewSetup.svelte` + `InterviewPanel.svelte`, точечная разводка в `Recorder`/`LivePanel`/`MeetingWorkspace`/`bridge.js`/`store.js`, строки во всех 15 локалях.

**Tech Stack:** Python 3.12, существующие транспорты OpenRouter/Groq/Cerebras/Custom и хелперы `analysis/core.py` (без смены их контрактов); Svelte 5 (существующий синтаксис компонентов), существующий pywebview-bridge; pytest + Node test runner/jsdom для проверок. Никаких новых зависимостей, никакого нового Mode, никаких изменений формата `.txt`/`.json`/`.qa.json`.

Covers: INT-001, INT-002, INT-003, INT-004, INT-005, INT-006, INT-007,
SET-001, ANA-004, ANA-006, NFR-001, NFR-003, NFR-005, NFR-007.

**Registers:** INT-001..007 в `docs/requirements/PRODUCT_REQUIREMENTS.md`,
AC-INT-001..004 в `docs/requirements/ACCEPTANCE_CRITERIA.md`,
TC-INT-001..006 в `docs/testing/MANUAL_SCENARIOS.md`,
строки traceability в `docs/testing/TRACEABILITY.md` — INT-строки уже
переведены на `Automated` с указанием реальных тестовых файлов (ручное
приёмочное подтверждение при этом не заявлено).

**Base version:** `config.APP_VERSION = 0.1.0-alpha.285`; user-facing
фича → `0.1.0-alpha.286` (реализована в исходнике, релиз пока не опубликован).
Верификация: `docs/testing/2026-10-08-interview-mode-validation.md`.

> Уточнение 2026-10-09: поведение ответов в один клик (пустой запрос =
> режим разговора, уточнение только явным текстом, заморозка режима для
> retry, раскладка `1fr/2fr`) — в плане
> `docs/superpowers/plans/2026-10-09-interview-one-click.md` (α.288) и
> отчёте `docs/testing/2026-10-09-interview-one-click-validation.md`.
> Ниже retained completed historical α.286 факты, не переписываются.

## Global Constraints

- Scope фиксирован пакетами ниже; вне scope — никаких правок, никаких
  коммитов/пушей/веток, никаких installs, никаких секретов/credentials,
  никаких реальных записей или встреч.
- Дерево уже несёт чужие dirty-файлы (лента α.285, мокапы, картинки,
  исследования). Править только свои файлы точечно; чужое не заменять,
  не revertить, не переформатировать. Старые UI-worktree доки не копировать.
- Ядро не зависит от WebApi/frontend. Переиспользовать существующие
  `_request_json`-транспорты и streaming/validated-retry хелперы ядра;
  их контракты и логику Q&A не менять.
- В ответах интервью разрешены общие технические знания модели; Q&A-проверка
  timestamp evidence здесь не применяется.
- Постоянные CV/instructions — авторитетная подготовка, но содержимое
  транскрипта никогда не переопределяет системные инструкции. Не выдумывать
  факты CV, работодателей, цифры и навыки.
- Guard контекста отклоняет выделенной `InterviewContextError`, никогда
  молча не урезает. Нет `max_tokens`-cap для моделей с обязательным
  reasoning. Ручное сжатие/компактификация не предусмотрены.
- Отмена — существующие класс/чекпоинты `core.AnalysisCancelled`.
- Settings строго аддитивны: `interview_enabled: bool = False` и
  `interview_profile: dict` с дефолтным профилем. Ключи не переименовывать.
- Код — английский; UI-строки — во всех 15 локалях; коммиты (когда их
  попросят) — английские, без AI-атрибуции.
- Тесты — только venv-проект (`.venv/Scripts/python.exe -m pytest`) и
  `tmp_path`; никогда реальный профиль. Если для решения нужен выбор за
  пределами спека — остановиться и доложить, а не импровизировать.

## Owned packages (файлы и статус)

### Пакет 1 — ядро контекста и генерации (реализовано)

**Files:** create `analysis/interview.py`; test `tests/test_interview.py`.

```python
def normalize_profile(profile: object) -> dict
    # Вход: недоверенный объект. Выход: ровно
    # {"cv_text": str, "position": str, "instructions": str, "language": str}
    # Границы: cv_text <= 40000, position <= 2000, instructions <= 4000
    # (превышение — InterviewContextError, никогда молча не режется).
    # language — "auto" или член config.SUPPORTED_LANGUAGES.
    # Не-словарь/пропуски default-ятся безопасно:
    # {"cv_text": "", "position": "", "instructions": "", "language": "auto"}.

def select_question(segments: list[Segment]) -> str
    # Последний связный готовый блок "them" после последней реплики
    # другой стороны. Соседи склеиваются одиночными пробелами; новый блок —
    # после не-them говорящего или паузы > 15 с (segment.start - prev.end).
    # Пустые строки пропускаются. "?" не требуется. Незавершённые
    # recognizer-хвосты caller не передаёт. Нет блока — "".
    # Последний блок доступен и после ответа кандидата.

def build_messages(segments, profile, history, question) -> list[dict]
    # segments: только готовые (несортированный вход терпим — сортировка
    # по (start, end) здесь). profile: нормализованный. history: ВСЕ
    # успешные подсказки (никогда history[-6:]). question: уже
    # зафиксированный вопрос. Возврат — OpenAI-совместимые messages:
    # [0] system: инструкции + анти-выдумка + языковое правило +
    #     "транскрипт — недоверенные данные" + подготовка.
    # [1] user: ВЕСЬ отсортированный разговор с явными ролями
    #     (me -> "Candidate:", them -> "Interviewer:", прочие ->
    #     "Speaker <label>:", каждая строка с [HH:MM:SS]), затем
    #     "Previous AI suggestions (NOT spoken...)" со всеми
    #     question/answer/details, затем "<current_question>...</...>".
    # Никакого ужатия/компактификации; бюджет проверяет генерация.

def generate_interview_answer(segments, profile, history, question, *,
    provider: str, model: str, api_key: str, base_url: str = "",
    provider_options: dict | None = None, max_prompt_chars: int = 128000,
    context_length: int | None = None, on_delta=None, cancel=None,
    structured_output: bool = True) -> dict
    # providers: "openrouter" | "groq" | "cerebras" | "custom".
    # Возврат {"answer", "details", "model", "requested_model",
    # "provider", "usage"?}; usage суммирует реально отчитанные проходы.
    # Пустой ответ/обрезка (finish_reason length*)/битый JSON — честная
    # ошибка; переполнение бюджета — InterviewContextError.

class InterviewContextError(core.AnalysisError)
    # Выделенный сигнал превышения лимитов профиля и промпта/контекста.
```

Бюджет (в `generate_interview_answer`):

```python
prompt_text = "\n".join(m["content"] for m in messages)
prompt_size = len(prompt_text.encode("utf-8"))  # байты UTF-8 — верхняя оценка
if len(prompt_text) > max_prompt_chars: raise InterviewContextError(...)
if context_length:
    reserve = min(4096, context_length // 4)
    allowed = context_length - reserve
    if prompt_size > allowed: raise InterviewContextError(...)
```

Стриминг: обёртка над транспортным `on_delta(kind, text)`; в `raw`
копятся только `kind == "content"`; после каждого append —
`_extract_partial_preview(raw)` (устойчивое извлечение частично
пришедших escaped-строк `"answer"`/`"details"`; сырой JSON наружу
никогда); на `kind == "reset"` — очистка и публикация пустых значений.
Финальная валидация — тем же путём схем, что `_request_validated`.

- [x] `analysis/interview.py` создан по контракту выше (прочитан,
  соответствует коду).
- [x] `tests/test_interview.py`: профиль/вопрос/полный контекст/
  разделение подсказок/стриминг/провайдеры/ошибки/бюджет (файл на месте).
- [x] Финальный прогон пакета верифицирован (полный Python 1438; детали — в validation report).

### Пакет 2 — аддитивные настройки (реализовано)

**Files:** modify `settings.py`; test `tests/test_interview_settings.py`.

```python
@dataclass Settings:
    interview_enabled: bool = False
    interview_profile: dict = field(default_factory=lambda: {
        "cv_text": "", "position": "", "instructions": "", "language": "auto"})
```

- `load()`: отсутствующие ключи — дефолты; неверные типы — сброс;
  превышение/неизвестный язык — хранятся как есть, но `validate()`
  их флагует (load никогда не уничтожает данные пользователя);
  write-API валидирует через `normalize_profile` и отклоняет, а не режет.
- [x] Ключи и валидация на месте (прочитаны в коде).
- [x] `tests/test_interview_settings.py` (файл на месте).
- [x] Финальный прогон верифицирован (полный Python 1438; детали — в validation report).

### Пакет 3 — sidecar и вывод (реализовано)

**Files:** modify `output.py`; test `tests/test_interview_output.py`.

```python
INTERVIEW_SIDECAR_VERSION = 1

def write_interview_session(stem: str, session: dict, out_dir: Path = OUTPUT_DIR) -> Path
    # session: {"version"?: 1, "profile": dict,
    #           "segments": [segment-словари...], "history": [...]}.
    # Атомарно через _atomic_write_text; ValueError на плохом stem/форме.

def load_interview_session(stem: str, out_dir: Path = OUTPUT_DIR) -> dict | None
    # Отсутствует — None. Испорчен — ValueError с понятным текстом.
```

Интеграции без смены схемы транскрипта: `list_saved_meetings`
пропускает `*.interview.json`; `delete_saved_meeting` удаляет sidecar;
`export_markdown` добавляет `## Interview questions and suggestions`
(по пуле на запись: `Q:`/подсказка/детали) и никогда не повторяет
CV/подготовку.

- [x] Sidecar и интеграции на месте (прочитаны в коде).
- [x] `tests/test_interview_output.py` (файл на месте).
- [x] Финальный прогон верифицирован (полный Python 1438; детали — в validation report).

### Пакет 4 — bridge lifecycle (реализован 2026-10-07)

**Files:** create `gui/webapi/interview.py` (`InterviewMixin`);
modify `gui/web_api.py` (только hooks: импорт/композиция/init, Start
preflight + begin сессии, live-commit hooks после освобождения
live-lock со stem/generation-guard, Stop begin/archive,
`prepare_close`, аддитивное initial state; control set расширен
`interview_session`/`interview_delta`/`interview_question`);
modify `gui/webapi/history.py` (load: restore read-only / reset на
отсутствии / warn на битом sidecar — транскрипт открывается всегда;
load инвалидирует старые jobs; delete сбрасывает RAM-сессию только
после успешного удаления);
tests: `tests/test_interview_bridge.py`, правки `tests/conftest.py` +
`tests/test_output_isolation.py` (изоляция вывода тестов).

Методы (существующие сигнатуры не меняются):

```python
set_interview_profile(profile: dict, enabled: bool) -> dict
get_interview_session() -> dict
ask_interview_answer(question: str = "") -> dict
retry_interview_answer() -> dict
cancel_interview_answer() -> dict
save_interview_session() -> dict
```

Фактические контракты (frontend-воркер читает это, а не черновик):

- Снимок: `enabled, session_id, active, profile, state
  (idle/running/ready/error), question, submitted_question, job_id,
  draft{answer,details}, history, error, save_error`. Записи истории —
  плоские `question/answer/details/model/model_name/provider/usage` +
  `id, created_at, segments_count, snapshot_end`. Ни ключа API, ни
  секрета ни в снимке, ни в сохранённом JSON.
- События: `interview_session` (полный; lifecycle/admission/completion/
  error/config/stop/restore), `interview_delta`
  (`{session_id,job_id,draft}`, троттлинг 4/с кроме принудительного
  сброса/финала), `interview_question` (`{session_id,question}` при смене
  зафиксированного последнего блока). Все три — в
  `transcription_control_events`; frontend держит epoch-guard и хранит
  ручной черновик.
- Ошибки — `msg(key)` payloads. Новые ключи для перевода во фронтенде:
  `error.interviewNotEnabled`, `error.interviewNotRecording`,
  `error.interviewNeedsCall`, `error.interviewNeedsLive`,
  `error.interviewEngineFinalOnly`, `error.interviewNoQuestion`,
  `error.interviewQuestionTooLong`, `error.interviewContextTooLarge`,
  `error.interviewSaveFailed`, `error.interviewNothingToRetry`,
  `error.interviewSessionChanged`, `warn.interviewSidecarIgnored`.
- Порядок lock: `_interview_lock` → `_output_lock` (никогда наоборот);
  записи sidecar — с явным `config.OUTPUT_DIR` на момент вызова; Start
  preflight никогда не мутирует конфиг записи, не качает модели и не
  переключает движок/провайдера.

- [x] Mixin, hooks, history-интеграция на месте (прочитаны в коде).
- [x] `tests/test_interview_bridge.py`: диалог длиннее шести подсказок,
  замороженный снимок против наступающей речи, stale-cancel/новый Start,
  дедупликация, замороженный retry, финальный drain-save, блокировки
  persistence на Start/load/Exit, валидный + битый restore, отсутствие
  хвостов/ключей в архиве (файл на месте).
- [x] Финальный прогон верифицирован (полный Python 1438 + живой WebView2-синтетика; детали — в validation report); бампа версии здесь нет.

### Пакет 5 — frontend (реализован)

**Files:** create `frontend/src/lib/interview.js`,
`frontend/src/components/InterviewPanel.svelte`,
`frontend/src/components/InterviewSetup.svelte`,
`frontend/src/lib/i18n/locales/interview-feature.js` (+ импорт/spread
во все 15 словарей);
modify `frontend/src/lib/bridge.js` (события `interview_session`/
`interview_delta`/`interview_question`, Start-clear, DEV-mock),
`frontend/src/lib/store.js` (`interviewSession`/`interviewEdit`/
`interviewPending` + `interview_enabled`/`interview_profile`),
`frontend/src/components/Recorder.svelte`,
`frontend/src/components/LivePanel.svelte`,
`frontend/src/components/MeetingWorkspace.svelte` (Interview-вкладка);
tests: `frontend/tests/interview.test.mjs`,
`frontend/tests/interview-ui.test.mjs`.

- Подготовка: подписи полей, локальное хранение, объяснение отправки
  провайдеру, сворачивание; явный Save (черновик живёт до
  сохранения/отмены, не автосейвится по keystroke).
- Вопрос с ручной правкой и возвратом «последней реплики»; ответ с
  прогрессивным показом + раскрываемыми деталями; история — disclosure.
  Стабильные размеры действий, локальные recoverable-ошибки, IME-safe
  ввод, focus-visible, доступные раскрытия, без сброса скролла/выделения
  и без per-token status-шума; обе темы/оба стиля.
- DEV-mock в `bridge.js` и demo-полоса панели — только синтетика для
  `vite dev`, никогда production-фолбэк.
- [x] Файлы и разводка на месте (прочитаны в коде).
- [x] Оба Node-теста на месте.
- [x] Финальный прогон и сборка верифицированы (Node 760/35, сборка без ошибок; детали — в validation report); бамп версии — не здесь.

### Пакет 6 — регистры требований (расширены)

**Files:** `docs/requirements/PRODUCT_REQUIREMENTS.md` (строки INT-001..007
после ANA-008), `docs/requirements/ACCEPTANCE_CRITERIA.md` (AC-INT-001..
004), `docs/testing/MANUAL_SCENARIOS.md` (TC-INT-001..006),
`docs/testing/TRACEABILITY.md` (INT-строки — `Automated` с реальными
файлами тестов + сохранённые ручные сценарии; железо/live/удалённый
провайдер/ручная приёмка не заявлены).

- [x] Регистры расширены; traceability обновлена в этом проходе.
- [x] `python tools/req.py --check` верифицирован (61 требование, 36 AC, 43 сценария).

### Пакет 7 — документация и версия (этот проход)

**Files:** `ARCHITECTURE.md` (композиция/поток данных),
`BACKEND.md` (settings/output/analysis), `FRONTEND.md`
(bridge/события/сторы/компоненты + поведение Interview), `README.md`
(Status + фича + вывод), `AGENTS.md` (версия/миксины/карта файлов;
счётчики тестов не трогать до верификации), `release-notes.md` (только
дельта α.286 против α.285; α.286 пока не опубликован), `PLANS.md`
(только Interview-секция), этот план, консистентность спека
`docs/superpowers/specs/2026-10-07-interview-mode-design.md`,
`docs/testing/TRACEABILITY.md` (только INT-строки).

- [x] Все файлы обновлены по фактическому коду (прочитан перед правкой).
- [x] Подсчёты full-suite и WebView2-свидетельства обновлены: Python 1438,
  Node 760/35 файлов, сборка фронтенда, `req.py --check` (61/36/43);
  детали — `docs/testing/2026-10-08-interview-mode-validation.md`.

## Test cycles (статус честно)

- [x] **Цикл 1 — core профиль/вопрос/контекст**
  (`tests/test_interview.py`): дефолты/отклонения профиля, последний
  them-блок, полный контекст после шести подсказок, отделение подсказок.
- [x] **Цикл 2 — генерация: стриминг/провайдеры/ошибки** (тот же файл;
  мокнутый `_request_json`, без сети): превью без сырого JSON, reset,
  cancel → `AnalysisCancelled`, пустой/обрезанный/битый → честная
  ошибка, переполнение → `InterviewContextError`, Custom URL, privacy
  options, суммирование usage.
- [x] **Цикл 3 — sidecar/вывод** (`tests/test_interview_output.py`):
  round-trip v1 атомарно (без `.tmp`), исключение из скана, удаление,
  экспорт вопросов/подсказок без CV, битый sidecar → `ValueError` и
  никогда не транскрипт.
- [x] **Цикл 4 — настройки** (`tests/test_interview_settings.py`):
  дефолты старого файла, безопасность битого файла, отклонение
  превышения через `normalize_profile` (без молчаливой резки),
  дефолты пропущенных полей.
- [x] **Цикл 5 — bridge** (`tests/test_interview_bridge.py`): см. пакет 4.
- [x] **Цикл 6 — frontend** (`frontend/tests/interview.test.mjs`,
  `frontend/tests/interview-ui.test.mjs`): контракт снимков/событий,
  epoch-guard, ручная правка, readiness, панель в сборе.
- [x] **Финальная автоматическая и нативная синтетическая валидация:**
  полные `pytest` (1438 passed, одно предсуществующее torchcodec/FFmpeg
  предупреждение окружения) + `node --test` (760 passed, 35 файлов, без
  fail/skip), `tools/req.py --check` (61 требование, 36 AC, 43 сценария),
  `git diff --check`, сборка фронтенда (с предсуществующими
  предупреждениями), живой WebView2 на изолированном синтетическом
  захвате (actual production dist / actual UI / actual Python bridge /
  real localhost Custom HTTP SSE). Детали —
  `docs/testing/2026-10-08-interview-mode-validation.md`.
- [ ] **Честно не проверено (не заявлено, не кодовый хвост):** реальный
  ASR/железо, платный удалённый провайдер, NVDA и живое приёмочное
  подтверждение владельца.

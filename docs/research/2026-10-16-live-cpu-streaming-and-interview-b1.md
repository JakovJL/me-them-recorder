# Live-стриминг на CPU-only машинах + уровень английского в интервью

Дата: 2026-10-16. Исследование по двум жалобам владельца:

1. **Стриминговая модель (nemotron live) отстаёт на машине без NVIDIA GPU**
   (подруга, Intel Core i7-12700U: 2 P-ядра + 8 E-ядер, 12 логических CPU,
   Iris Xe iGPU, 15 Вт). На машине владельца (RTX 3050 / 3050 Ti) работает
   нормально.
2. **Ответы интервью приходят сложным английским** — владелец просит простой
   английский уровня B1 (CEFR).

Исследование: 3 субагента (Python-сторона, C++-обёртка через opencode,
веб-ресёрч llama.cpp/transcribe.cpp) + ручная верификация upstream-исходников
transcribe.cpp. Все утверждения имеют `file:line` или URL; измеренное
помечено [M], документированное [D], экстраполяция [S].

---

## Часть 1. Отставание live-транскрипции на CPU-only машине

### 1.1 Полная цепочка сегодня (факты)

Запуск рантайма — единственный CLI-аргумент, никаких env:

- `live_runtime_client.py:120-130`: `Popen([exe, "--model-root", root])`.
  Обёртка `MeThemLiveRuntime.exe` принимает **только** `--model-root`
  (`live-runtime/src/main.cpp:649-659`); прочие флаги → usage + exit 2.

Всё остальное — JSON-протокол (версия 1):

- `load_model {path, backend}` — Python на **всех** 4 call-сайтах шлёт
  `backend="auto"` (`gui/web_api.py:2079-2081`, `transcribe/offline.py:110`,
  `transcribe/streaming.py:319`, `transcribe/native_engine.py:115`).
  Рантайм принимает `auto|cpu|vulkan` (`main.cpp:318-323`); **Python никогда
  не шлёт `cpu`/`vulkan`, хотя протокол это умеет**.
- `begin {stream, language, context_right?}` — R=13 при capability
  `offline-context` в манифесте (`gui/web_api.py:2085`,
  `live_runtime_manager.py:142-144`), иначе ключ опускается (R=0).
- `feed {stream, pcm16}` — распознавание выполняется **синхронно внутри
  feed** (`transcribe/streaming.py:253-258`); каналы me/them кормятся
  последовательно (`gui/web_api.py:2124-2125`), батчи по 320 мс
  (`transcribe/streaming.py:17-18`).

Обёртка не выставляет **ни одного** параметра производительности:
`transcribe_session_init(model, nullptr, …)` — чистые дефолты
(`main.cpp:438`); из load_params переопределяется только `backend`
(`main.cpp:416-423`). Никаких threads/n_ctx/KV/flash-attn в протоколе нет
(полный аудит поверхностей — opencode-отчёт, 2026-10-16).

### 1.2. Дефолт потоков в upstream = ВСЕ логические CPU процесса [M]

Upstream transcribe.cpp (закреплён `63a44d9`, `live-runtime/CMakeLists.txt:10`)
разрешает `n_threads == 0` («library picks a sensible default») так:

- `src/transcribe-batch-util.cpp`, `usable_cpu_count()` (Windows):
  `GetProcessAffinityMask(...)` → popcount маски процесса; fallback
  `std::thread::hardware_concurrency()`.
- `default_n_threads()` = `usable_cpu_count()` без капа;
  `configure_sched_n_threads(sched, 0)` = этот дефолт
  (`src/arch/parakeet/model.cpp:1360` — семейство nemotron/parakeet).
- CLI upstream подтверждает намерение: `--threads` «default: all cores».

Следствия:

- **На i7-12700U рантайм по умолчанию создаёт 12 потоков** — работа делится
  поровну между 2 P-ядрами (4 логических) и 8 E-ядрами (8 логических).
- Гибридное деление в llama.cpp-стеке измеренно катастрофично: i7-12700H
  7B q4_0 — 481.99 мс/вып против 201.83 мс при пине на P-ядра → **×2.4**
  ([llama.cpp discussion #572](https://github.com/ggml-org/llama.cpp/discussions/572));
  i7-12700F — eval в 2-3 раза медленнее с E-ядрами (#842); Mozilla:
  на 2P+8E (i3-1220P, тот жеlayout, что 12700U) верное число потоков ≈
  число **физических P-ядер** ([blog](https://blog.mozilla.org/en/firefox/firefox-ai/what-is-the-best-hardware-concurrency-for-running-inference-on-cpu/)).
- **Внутрипроектное подтверждение**: диагностический прогон α.291 — R=3,
  90 с аудио: без пина 97.7 с; дочерний процесс на 2 логических CPU —
  **44.3 с (×2.2)** на 4-ядерном рабочем ноутбуке
  (`docs/testing/2026-10-09-native-live-throughput-validation.md:60-63`).
  Тогда пин сознательно не внесён в продукт («No CPU affinity … in the
  shipped fix» — ограничение скоупа того фикса, не вечный запрет).

### 1.3. Backend auto на машине с iGPU [D + M]

- Сборка рантайма компилирует CPU (всегда) и Vulkan (ON,
  `live-runtime/CMakeLists.txt:6,18`); CUDA/HIP OFF. На целевой машине
  `auto` выбирает из {Vulkan-on-Iris-Xe, CPU}.
- Upstream-док `transcribe.h:1032-1036`: AUTO «probes every discrete GPU
  before integrated GPUs and finally falls back» — т.е. на ноутбуке только
  с Iris Xe **вероятен выбор Vulkan на iGPU** (точный порядок — upstream,
  из этого репо UNVERIFIED).
- Vulkan на Iris Xe для GGUF-инференса обычно **медленнее CPU** в
  token-generation (1.5-2.5 t/s против 4-6 t/s,
  [reddit](https://www.reddit.com/r/LocalLLaMA/comments/17gf824/llamacpp_is_slower_on_iris_xe_gpu_than_on_cpu));
  но prefill до ×2 быстрее ([medium](https://medium.com/@techhara/llama-cpp-benchmark-cpu-vs-igpu-93b3cc40ece5));
  внутри самого transcribe.cpp на i5-12500H iGPU: ×1.76-2.01 на клипах
  ≥15 с, **×0.71 (регрессия) на 2-с клипах**
  ([issue #156](https://github.com/handy-computer/transcribe.cpp/issues/156)) —
  короткие стриминговые чанки не амортизируют оффлоад энкодера.
- Итог: какой backend выбрался у подруги — неизвестно; **единственный
  след — строка лога** `"live: streaming model loaded backend=%s arch=%s
  … power_plugged=%s context_right=%s"` (`gui/web_api.py:2268-2270`).
  На целевой машине в `logs/app.log` она есть — это первая диагностическая просьба.

### 1.4. Масштаб задачи: потянет ли 12700U модель вообще [M + S]

- nemotron-3.5-asr-streaming-0.6b: **8-10× реального времени чистым CPU**
  на Ryzen 7 4750U (8 однородных ядер ~15 Вт)
  ([FUTO voice-input #168](https://github.com/futo-org/voice-input/issues/168)).
- В каталоге приложения только три стриминговых кванта этой же 0.6B модели
  (Q4_K_M 495 МБ — дефолт, Q5 560 МБ, Q8 751 МБ;
  `live_model_manager.py:65-112`, `config.py:211`). **Легче нет**: другие
  стриминговые семейства upstream (moonshine-tiny/small, parakeet-streaming,
  voxtral-4b) en-only или крупнее — для ru/mixed замены не существует
  без расширения каталога.
- [S] На 2P+8E@15Вт с дефолтом «12 потоков на все ядра» запас 8-10×
  сжимается как минимум в 2-3 раза (п. 1.2) и дальше — частоты/питание
  (2 P-ядра против 8 ядер 4750U). Ниже ×1.0 — «отставание сильное».
  Точный RTF на целевой машине не измерен; после пина на P-ядра прогноз
  ≈ околореального времени, не гарантирован.

### 1.5. Что уже есть/не хватает в продукте

- Индикатор lag честный (`transcribe/streaming.py:247-307`), растёт без
  потолка; **механизма сброса/пропуска voiced-аудио нет** — единственный
  сброс нагрузки: silence gate (−60 dBFS, `streaming.py:560-570`).
- После Stop — исчерпывающий drain (`gui/web_api.py:2138-2153`):
  итоговый транскрипт полный, страдает именно live-вид.
- Детекта «CPU-only» на live-пути нет вовсе (есть только `has_nvidia_gpu()`
  для WhisperX-рантайма, `runtime_manager.py:189-230`). FirstRunGuide
  завозит пользователя без NVIDIA **на немотрон** («works on the
  processor», `frontend/src/lib/guide.js:21-24`) — на слабом CPU это
  невыполнимое обещание плавного live.
- Поле `power_plugged` пишется в лог; на батареях dGPU-ноутбук может
  упасть в CPU без всякого UI-сигнала (`gui/web_api.py:2217-2248`).
- Открытый хвост α.291: у владельца на RTX 3050 Ti (Vulkan, R=13, от
  сети) был field-сбой peak/final 41.7 с, replay-и не воспроизвели
  (`docs/testing/2026-10-10-live-capture-throughput.md:5-17`);
  наблюдалась сопутствующая нагрузка (браузер ~2 логических CPU).
  Пин потоков (P-core affinity / n_threads) уменьшает чувствительность
  к такой конкуренции.

### 1.6. Upstream C API уже всё умеет [M, проверено по исходникам]

`include/transcribe.h` (main на 2026-10-16):

- `transcribe_session_params`: **`n_threads`** («0 = library picks a
  sensible default»), `kv_type` (AUTO→f16 для квантов), `n_ctx` (только
  потолок памяти).
- Обёртка передаёт `nullptr` → дефолты. Значит:
  - **Tier 1, без пересборки**: дефолт читает *маску аффинити процесса*
    (`usable_cpu_count`, Windows `GetProcessAffinityMask`) → Python может
    задать число потоков, выставив аффинити дочернему `MeThemLiveRuntime.exe`.
  - **Tier 2, livefix4**: опциональный `threads` в `begin` → session_params;
    capabilities-флаг в манифесте по образцу `offline-context`.

### 1.7. Рекомендации (ранжировано по «эффект/стоимость»)

| # | Мера | Стоимость | Ожидание | Основание |
|---|---|---|---|---|
| R1 | **Диагностика у подруги**: её `logs/app.log` (строка `backend=… context_right=…`) + версия приложения (α≥291 = R=13) | 0 | Определяет, Vulkan-ли-на-iGPU и какой R | п. 1.3 |
| R2 | **Настройка `live_backend`** (auto/cpu/vulkan) на всех 4 call-сайтах + индикация выбранного backend в UI | Python-only, малая | Снимает ловушку Vulkan-на-Iris-Xe; даёт A/B у подруги за минуты | протокол уже принимает cpu/vulkan, Python не шлёт |
| R3 | **Пин дочернего процесса на P-ядра** (Windows: `GetLogicalProcessorInformationEx`, EfficiencyClass; ctypes, без новых зависимостей) при CPU-backend или без NVIDIA | Python-only, средняя | ×2-3 на гибридном Intel | upstream читает аффинити [M]; llama.cpp #572 ×2.4 [M]; внутрипроектно ×2.2 [M] |
| R4 | **livefix4: `threads` в протоколе** (begin→session_params) + capability в манифесте | пересборка рантайма | Точнее R3, работает и без аффинити-хаков; фиксирует и число потоков при GPU+CPU-миксе | `transcribe.h` n_threads [M] |
| R5 | **Честный CPU-UX**: бейдж/предупреждение при backend=cpu («live будет отставать, полный транскрипт после Stop»), пересмотр подсказки FirstRunGuide для CPU-only (final-only native: GigaAM-ru / Parakeet-en — быстрее CPU-realtime [M: parakeet.cpp RTFx≈27-81]), предупреждение при уходе dGPU на батарею | малая | Управляет ожиданиями; ловит случаи «почему тормозит» | п. 1.5 |
| R6 | (опционально) Расширение каталога лёгкими стриминговыми моделями для en (moonshine-streaming-tiny) | каталог+манифесты | Только для en-записей; ru-замены нет | п. 1.4 |

Не рекомендуются: KV-квант/q8-CPU-flash-attn (не暴露 upstream-CLI, для
0.6B-декодера выигрыш ~0), SYCL (не собирается), смена модели для ru
(легче нет).

### 1.8. Открытые вопросы

- Реальный RTF на 12700U до/после R2+R3 — измерить на целевой машине (локальный лог +
  один A/B-прогон). Прогноз: R3 возвращает в район real-time, но не
  гарантирован запас на два канала (Call = me+them ×2 нагрузки).
- Порядок AUTO (iGPU vs CPU) в закреплённом `63a44d9` — сверить с
  upstream `src/transcribe-backend.cpp` при внедрении R2.
- Field-хвост 41.7 с у владельца (GPU) — отдельное расследование;
  R3/R4 снижают чувствительность к фоновой нагрузке, но не закрывают его.

---

## Часть 2. Сложный английский в ответах интервью (B1)

### 2.1. Текущий промпт (факты)

`analysis/interview.py`:

- `_SYSTEM_BASE` (:43-48): правила честности/формата JSON; стиль — только
  «short first-person text (usually 2-5 sentences)». **Уровня языка/
  простоты нет нигде.**
- `_interview_system_prompt` (:167-192): добавляет язык ответа — `auto`
  («Answer in the language of the current question») или пиннутый UI-язык;
  затем Position, CV и **`instructions` пользователя дословно**.
- User-промпт (`build_messages` :220-273): вся беседа + ВСЕ прошлые
  подсказки + вопрос (или авто-фолбэк «answer the most recent interviewer
  question»); один self-contained запрос за нажатие.

Т.е. при `language=auto` на англоязычном интервью модель отвечает языком
интервьюера без какого-либо ограничения сложности — отсюда C1-слова.

### 2.2. Рабочее решение СЕГОДНЯ (без кода)

Поле **«Ответ preferences»** (Answer preferences, `interview.instructionsLabel`,
`interview-feature.js:13`) уже доходит до модели дословно. Вставить туда:

```
Answer in simple English at B1 CEFR level: short sentences
(max ~12 words), common everyday words, no idioms or jargon.
```

### 2.3. Что говорит ресёрч о надёжном B1-промптинге [M]

«Let's Simplify Step by Step» ([arXiv 2602.07499](https://arxiv.org/html/2602.07499v1)):
голая инструкция «write at B1» даёт лишь ~26% точного уровня; работает
комбинация: (1) явно названный уровень CEFR + (2) дескриптор уровня +
(3) 1-2 примера-пары (few-shot). Каждая часть поднимает точность
(26%→46%, ρ 0.45→0.68); плата — лёгкая потеря семантической точности.
Практический консенсус гайдов: кап длины предложения, «common everyday
vocabulary», запрет идиом/жаргона/пассива.

### 2.4. Рекомендация (продуктовая, ожидает «внедряем»)

- В диалог подготовки интервью (InterviewSetup.svelte, рядом с выбором
  языка ответа :220-231) — селектор **уровня языка ответа**:
  `Обычный / B1 / B2` (по умолчанию «Обычный» — поведение не меняется).
- Ключ в `interview_profile` (например `answer_level: "default"|"b1"|"b2"`),
  персист в settings + сайдкар `.interview.json`; нормализация в
  `settings.py` по образцу `language`.
- В `_interview_system_prompt` при B1 добавлять строку с доказательной
  формулировкой: явный уровень + дескриптор + короткие предложения +
  бытовая лексика + запрет идиом/жаргона (+ опц. мини-пример). B2 —
  мягче. `details` (объяснение для пользователя) можно оставить
  свободным или упрощать тоже — вопрос вкуса, по умолчанию упрощать оба.
- i18n: 15 словарей в `frontend/src/lib/i18n/locales/interview-feature.js`;
  тесты-ассерты промпта в `tests/test_interview.py` (по образцу
  `test_build_messages_sorts_segments_and_pins_language` :217).
- Версия: MINOR (новый settings-ключ, совместимо со старыми файлами);
  по текущей политике — ждать «внедряем».

Скоуп только интервью: summary/Q&A имеют отдельные системные промпты
(`analysis/core.py:352-360`, `:489-496`) и не затрагиваются.

---

## Приложения

- Opencode-отчёт (full): `%USERPROFILE%\AppData\Local\Temp\oc-report-liveruntime.md`
  (временный; ключевые факты перенесены выше).
- Веб-ресёрч: полный отчёт субагента с URL — воспроизведён в п. 1.2-1.4.
- Проверка upstream вручную: `include/transcribe.h` (session_params),
  `src/transcribe-batch-util.cpp` (usable_cpu_count/default_n_threads/
  configure_sched_n_threads), `src/arch/parakeet/model.cpp:1360` — fetched
  с main 2026-10-16; закреплённый коммит `63a44d9` тех же файлов не
  отличается в этих местах ревизионно (проверить при внедрении R4).

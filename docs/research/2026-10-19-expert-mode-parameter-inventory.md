# «Экспертный режим»: инвентарь параметров моделей и движков (research)

Дата: 2026-10-19. Версия кода: `0.1.0-alpha.334`. Запрос: №4 от
2026-10-17 (PLANS.md → «экспертный режим» — параметры моделей и движков).
Код не менялся — это research-инвентарь перед спекой.

Метод: пять параллельных разборов кода (WhisperX-стек; Nemotron/стриминг;
native+Groq+захват; анализ-транспорты; диаризация+поверхность настроек) с
выборочной проверкой ключевых `file:line` (§13). Все ссылки — по рабочему
дереву α.334.

## 0. Как читать документ

Колонка «Поверхность» означает, чем значение управляется сегодня:

- **HC** — hardcoded-константа (пользовательского пути нет);
- **SJ** — ключ `settings.json`;
- **ENV** — переменная окружения;
- **CAT** — поле каталога моделей (`config.py`, `live_model_manager.py`);
- **WIRE** — поле wire-протокола (Local/Live Runtime);
- **UI** — уже видимая пользователю настройка.

Где важно — указано, читается значение «на импорте» или «на вызов»: это
определяет, можно ли менять его без перезапуска/перезагрузки движка.

Три системных факта, проходящих через весь документ:

1. **Decode-параметры WhisperX фиксируются при загрузке модели.**
   `asr_options` (пороги anti-hallucination, beam, temperatures) передаются
   в `whisperx.load_model` один раз (`transcribe/whisperx_engine.py:287-305`);
   смена значения требует пересоздания движка. Исключения — `language` и
   `initial_prompt` (применяются на каждый вызов).
2. **Параметры анализа самодостаточны per-request**: читаются из settings
   в момент admis'а задачи; идущий запрос замораживает свои значения.
3. **Гейты тишины и anti-hallucination — safety-critical зона**: класс
   багов α.280/α.282 (галлюцинации на тихом канале) и приоритетный хвост
   «Nemotron-реплей» родились ровно здесь. Их вынос в UI требует честных
   предупреждений (§12).

## 1. TL;DR — что найдено

- Инвентаризировано ~110 параметров в 8 подсистемах. Уже настраиваемых
  пользователем — 57 ключей `settings.json` (§10.1), но это почти всё выбор
  модели / устройства / формата, а не тонкая настройка.
- Ни один decode-порог распознавания (WhisperX/Groq), ни один числовой
  параметр стриминга, гейтов тишины, таймаутов и лимитов чанков в UI не
  вынесен. У `compute_type` нет даже ключа настроек.
  В анализе вынесены только переключатели (reasoning, Cerebras effort,
  focus, провайдер/модель) — числовые лимиты и таймауты hardcoded.
- Кандидаты PLANS.md подтверждены с поправками:
  - `vad_filter` — мёртвый параметр: единственная ссылка на него — само
    определение (`transcribe/params.py:27`); реальный VAD WhisperX
    настраивается через `vad_onset/vad_offset` при загрузке (§2.2).
  - Константы −50 dBFS живут теперь в `transcribe/silence.py` (после α.326);
    ссылки PLANS.md на `pipeline.py:37` и `native_engine.py:24` устарели.
  - Nemotron: lookahead 1040 мс и шаг энкодера 1120 мс — внутренние
    константы модели/рантайма (комментарий `streaming.py:19-21`); по WIRE
    настраивается только `context_right` из набора {0, 3, 6, 13}.
- Есть готовый прецедент независимого стора — `templates.json`
  (`templates.py`): version-поле, silent repair, атомарная запись,
  bundled-seed bootstrap (§10.3).
- Найдены области, о которых PLANS.md не знал: адаптивный пол гейта тишины
  (`silence.py`), финализация декодера Nemotron (1920 мс + 3 неизменных
  апдейта), бюджеты интервью-контекста (128k симв. + резерв), adaptive-retry
  стратегии анализа (plain/length/compact), лимиты JSON-схем, VAD-параметры
  Groq (окна 60 с, перцентили), таймауты и queue-механика оба рантайма.

## 2. WhisperX (локальный GPU-движок)

### 2.1 Decode-параметры — `TranscribeParams`

Определение: `transcribe/params.py:18-40` (frozen dataclass). Все значения
применяются при загрузке модели; per-call только `language`/`initial_prompt`.

| Параметр | Дефолт | Смысл | Потребление | Поверхность |
|---|---|---|---|---|
| `language` | `None` = auto; "auto"→None | язык прогона | `whisperx_engine.py:299,387,415` | SJ `language` (UI) |
| `vad_filter` | `True` | strip non-speech | **нет потребителя** — вестигиальный | HC (dataclass) |
| `no_speech_threshold` | `0.6` | порог вероятности речи | `whisperx_engine.py:290` (load) | HC |
| `compression_ratio_threshold` | `2.4` | отброс «зацикленных» сегментов | `:291` (load) | HC |
| `log_prob_threshold` | `-1.0` | отброс низковероятных сегментов | `:292` (load) | HC |
| `temperatures` | `(0.0 … 1.0)`, 6 шагов | лестница temperature-fallback | `:288` (load); Groq берёт только `[0]` | HC |
| `beam_size` | `5` | beam search | `:287` (load) | HC |
| `condition_on_previous_text` | `False` | условная генерация по прошлому тексту | `:289` (load) | HC |
| `initial_prompt` | `""` (пусто = нет промпта) | glossary-подсказка | `:424-444` (per-call) | строится из SJ `glossary` (UI) |

Смежное (реальный VAD WhisperX): `vad_options={"vad_onset": 0.5,
"vad_offset": 0.363}` — `whisperx_engine.py:303`, HC, load-time.

Бюджет промпта (глоссарий): `MAX_PROMPT_CHARS=1024`, `MAX_TERMS=250`,
`MAX_TERM_CHARS=80`, `MAX_VARIANTS=8` — `transcribe/glossary.py:6-11`, HC;
live-вариант добавляет контекст 200 симв. последних 2 реплик
(`glossary.py:311-328`). Всё это уже управляется через UI глоссария.

### 2.2 Модель, compute type, VRAM-политика

| Параметр | Дефолт | Где | Поверхность |
|---|---|---|---|
| `whisper_model` | `"large-v3-turbo"` | `config.py:235`; SJ `whisper_model` | CAT/UI |
| `DEFAULT_COMPUTE_TYPE` | `"int8_float16"` | `config.py:241`; `whisperx_engine.py:129` | **HC — нет ключа настроек** |
| `MIN_VRAM_BYTES` | 2 GiB свободной VRAM | `whisperx_engine.py:33`; выбор в `pick_device` `:107` | HC |
| CPU-fallback | device=`cpu`, compute=`int8` | `:99-115` (нет CUDA или VRAM < порога) | HC |
| `DIARIZATION_MIN_FREE_BYTES` | 4 GiB | `:41` — выгрузка ASR + выравнивания перед pyannote, re-warm после | HC |
| `DIARIZATION_LOW_VRAM_TOTAL_BYTES` | 6 GiB | `:51` — порог каппинга батчей pyannote | HC |
| `DIARIZATION_LOW_VRAM_BATCH_CAP` | `8` | `:52-53` — `embedding_batch_size`/`segmentation_batch_size` | HC |
| Модель диаризации (fused-путь) | `pyannote/speaker-diarization-3.1` | `whisperx_engine.py:629` | HC |
| `return_char_alignments` | `False` | `:522` (align) | HC |
| `max_speakers` | `None`=auto, кламп 2..10 | `gui/webapi/_common.py:35-36`; `gui/web_api.py:1284-1298` | Параметр записи (UI), не SJ |
| `min_speakers` | `None`=auto | `diarize/pyannote_diar.py:119-132` | WIRE; **production-вызовов нет** |

`pick_device` решает один раз на инстанс движка; OOM-ретрая и mid-run
переключения на CPU в коде нет. Замер «~2.5 GB» в докстринге
(`whisperx_engine.py:10-11`) — устаревший, фактический порог 2 GiB.

### 2.3 Гейт тишины (общий) — `transcribe/silence.py`

Общий для WhisperX-финального, Nemotron-offline replay и native. Все
константы — module-level, import-time, HC.

| Параметр | Дефолт | Где | Смысл |
|---|---|---|---|
| `SILENCE_WINDOW_SECONDS` | 1.0 с | `silence.py:39` | зерно RMS-окон |
| `FLOOR_ABS_DB` | −50 dBFS | `:40` | абсолютный пол + верхний кламп адаптивного |
| `FLOOR_MIN_DB` | −60 dBFS | `:41` | нижний кламп адаптивного пола |
| `FLOOR_HEADROOM_DB` | +10 дБ | `:42` | над p20 RMS окна |
| Перцентиль адаптивного пола | 20-й | `:117` (в теле функции) | floor = clamp(p20 + 10 дБ, −60, −50) |
| `MIN_SPAN_SECONDS` | 0.5 с | `:43` | минимальный речевой спан |
| `QUIET_SPEECH_DYNAMIC_RANGE_DB` | 15 дБ | `:48` | ниже — трек «плоский» (шум/тишина) → честный пустой транскрипт |
| `TRACK_MIN_SPEECH_RATIO` | 1% окон | `:53` | coarse-preflight (Call/Online admission) |
| `TRACK_MIN_SPEECH_SECONDS` | 5.0 с | `:54` | альтернативный порог preflight |
| `MAX_SPAN_SECONDS` | 3600 с | `:173` | защита от бесконечного спана |
| `SPAN_TAIL_PAD_S` | 1.5 с | `:177` | дожатие хвоста сегмента через вырезанную паузу |

Смежные независимые гейты:

| Гейт | Значение | Где | Смысл |
|---|---|---|---|
| Chunked-live gate | `rms < 64.0` (~−54 dBFS int16) | `transcribe/live.py:118-122` | отброс тихих live-окон (WhisperX/Groq) |
| Streaming voice | `_VOICE_RMS = 300.0` (~−40 dBFS) | `streaming.py:44` | onset/pause-детектор Nemotron |
| Streaming live-gate | −60 dBFS ×4 peak guard | `streaming.py:70-71` | opt-in гейт Nemotron |
| UI-предупреждения | −50 / −80 dBFS, 15/3/60 с | `gui/webapi/_common.py:22-31` | health-варнинги (silent/empty/stall) |

### 2.4 Склейка финальных строк — `transcribe/pipeline.py`

| Параметр | Дефолт | Где |
|---|---|---|
| `_MERGE_PAUSE_SECONDS` | 0.8 с (пауза → новая строка) | `pipeline.py:41` |
| `_MERGE_MAX_SECONDS` | 30.0 с (кап длительности строки) | `:42` |
| `_MERGE_OVERLAP_TOLERANCE` | 0.2 с (перехлёст, который ещё клеим) | `:46` |
| Слияние confidence | взвешенное по длительности среднее | `:49-65` |

### 2.5 Пул движков и жизненный цикл

- Кэш `(engine_key, model) → engine`, process-wide, без TTL/LRU/лимита
  размера — `transcribe/engine_pool.py:35-69`. Одна операция на движок
  (per-engine RLock, `:72-89`).
- `release_auxiliary_models()` — чистка align-кэша + `empty_cache` перед/после
  shared-операций (`whisperx_engine.py:143-178`, вызовы `pipeline.py:118-142`).
- `release_local_engines()` — при уходе с local: сброс пула + остановка
  внешнего воркера + `gc.collect`/`cuda.empty_cache` (`engine_pool.py:110-145`).
- Преварм при старте: `gui/webapi/models.py:1115-1166` (пропускается для
  Nemotron-only/keep-quick конфигураций); без таймаута.
- Stop-грейс live: chunked 2.0 с, streaming 8.0 с (`gui/web_api.py:2691`).

### 2.6 Runtime wire / worker (замороженная сборка)

| Параметр | Значение | Где |
|---|---|---|
| `RUNTIME_PROTOCOL_VERSION` | `1` | `runtime_manager.py:45` |
| Timeout на строку ответа | 300.0 с (прогресс-события его сбрасывают; общего дедлайна нет) | `local_runtime_client.py:28,197-206` |
| Shutdown wait | 5 с → `terminate()` | `:332-349` |
| `transcribe_array` | temp `.npy` вне data-root | `:257-283` |

### 2.7 `runtime_cpu.py` — диагностика CPU-топологии

Политики affinity: `("physical", "performance", "performance-ht")`
(`runtime_cpu.py:19`), лимит 64 CPU на группу (`:18`). Продуктовое
приложение affinity **не применяет** (только `tools/live_benchmark.py`);
`LiveRuntimeClient(cpu_affinity=None)` по умолчанию (`live_runtime_client.py:35`).

## 3. Nemotron (нативный стриминг + offline replay)

### 3.1 Режим контекста (R=13 / R=0)

| Параметр | Значение | Где |
|---|---|---|
| `LIVE_CONTEXT_RIGHT` | `13` | `streaming.py:22`; выбор при наличии manifest-capability `offline-context` (`gui/web_api.py:2212`) |
| Offline default | `13` | `transcribe/offline.py:37,53,65` |
| Допустимый набор на рантайме | `{0, 3, 6, 13}` | `live-runtime/src/main.cpp:466-469` |
| Ненастраиваемое | шаг энкодера 80 мс (R=0) / 1120 мс (R=13), lookahead 1040 мс — внутренние константы модели | комментарий `streaming.py:19-21` |

### 3.2 Транспорт, очереди, потоки

| Параметр | Значение | Где |
|---|---|---|
| `BATCH_MS` / `BATCH_SAMPLES` | 320 мс / 5120 сэмплов @16k | `streaming.py:17-18` |
| Блок захвата `BLOCK_FRAMES` | 1024 кадра (~21 мс @48k) | `audio/capture.py:51-53` |
| Слив за проход | один канал, целые батчи 320 мс, чередование me/them | `gui/web_api.py:2406-2446` |
| Поллинг воркера | 0.01 с (есть звук) / 0.10 с (idle) | `web_api.py:2257` |
| Обновление lag | 1.0 с | `web_api.py:2232` |
| Очереди | без bound'ов: `CapturedStream.chunks` растёт неограниченно; pre-roll-список max 2 | `capture.py:83`, `streaming.py:74` |

### 3.3 Live-гейт тишины (α.289/α.292)

| Параметр | Значение | Где |
|---|---|---|
| `_LIVE_GATE_FLOOR_RMS` | −60 dBFS (raw PCM16) | `streaming.py:70` |
| `_LIVE_GATE_PEAK` | floor × 4 | `:71` |
| Pre-roll | 2 батча = 640 мс | `:74` |
| Trailing quiet | 6 батчей = 1920 мс | `:75` |
| Опциональность | `enable_live_gate` default False; live включает, offline replay — нет | `streaming.py:200,208`; `offline.py:62` |
| Lag-формула | backlog + stalled vs pending + stalled; cap по capture-end (фикс α.292) | `streaming.py:247-307` |

### 3.4 Разбиение на строки и бюджет эмита

| Параметр | Значение | Где |
|---|---|---|
| `_SENTENCE_END` | regex по `.!?…。！？` | `streaming.py:39` |
| `_MAX_BUFFER_WORDS` | 20 слов (аварийный флаш) | `:40` |
| `_PAUSE_MS` / `_PAUSE_DEEP_MS` | 700 / 1400 мс | `:45,55` |
| `_MIN_PAUSE_WORDS` | 2 | `:49` |
| `_COMMIT_TAIL_PAD_S` | 1.5 с | `:64` |
| Emit-бюджет | 1 обновление / 0.25 с на стрим (4/с), force-bypass, скип идентичного хвоста | `:688-729` |

### 3.5 Финализация/рестарт декодера

- Условие: `trailing_quiet ≥ 6 батчей` **и** `≥ 3 неизменных апдейта`
  (`streaming.py:587-592`); затем `finalize` + commit-флаш, префикс
  сохраняется (`:505-519`), при новой речи — `begin` заново (`:496-503`).
- Runtime-константы C++: `kStableHypothesisCount=3`, `stable_prefix_agreement_n=1`
  (`main.cpp:24,452`), word-boundary commit.

### 3.6 Offline-replay (post-Stop Nemotron)

| Параметр | Значение | Где |
|---|---|---|
| `_FEED_SECONDS` | 1.0 с | `offline.py:36` |
| Гейт фида | `prepare_speech_feed` (спаны + пер-спан нормализация) | `offline.py:97`; `silence.py:180-213` |
| Буфер рантайма | 4 ч (`kMaxOfflineSamples`) | `main.cpp:26` |
| Отмена | event между файлами/чанками | `offline.py:71,88,93,113,133` |

### 3.7 Клиент рантайма (`live_runtime_client.py`)

| Параметр | Значение | Где |
|---|---|---|
| Timeout на запрос | 30.0 с; любое другое поведение — force-close + ошибка | `:20,236-240` |
| `offline_run` timeout | `max(30, dur×2 + 30)` с | `:304-306` |
| Shutdown/close | 5.0 с → terminate → kill | `:308-324` |
| Спавн | `MeThemLiveRuntime.exe --model-root`, CREATE_NO_WINDOW; env `GGML_VK_VISIBLE_DEVICES` — только если передан `vulkan_devices` (продукт не передаёт) | `:130-138,156-211` |
| Affinity | пробрасывается только бенчмарком | `:186-195` |

### 3.8 Build-time (не кандидаты экспертного режима)

Vulkan ON, pinned upstream commit, SIMD-тир AVX2/FMA/F16C/BMI2/SSE4.2 без
AVX-512, CUDA/HIP OFF, OpenMP OFF, статический MSVC-рантайм, delay-load
`vulkan-1.dll` — `live-runtime/CMakeLists.txt:6-70`. Меняются только
пересборкой рантайма (процесс `BuildLiveRuntime.cmd`).

## 4. Native (Parakeet/GigaAM)

Final-only движок на том же Live Runtime (offline-протокол). Live для него
запрещён дизайном (`gui/webapi/settings.py:568-572`).

| Параметр | Значение | Где | Поверхность |
|---|---|---|---|
| `_FEED_SECONDS` | 20.0 с | `native_engine.py:33` | HC |
| `_MAX_SPAN_SECONDS` | 120.0 с (кап спана; OOM-защита Vulkan 4 GiB) | `:39` | HC |
| Catalog `chunk_seconds` | GigaAM 20; Parakeet 0 → 120 | `live_model_manager.py:45,231` | CAT |
| Гейт по сырому + span-normalize | `robust_normalize` пер-спан: target −3 dBFS, p99.9, max +30 дБ | `audio/preprocess.py:100-116`; вызов `native_engine.py:145` | HC |
| `backend` | `"auto"` (GPU/CPU решает рантайм) | `native_engine.py:115` | HC |
| Language-гейт | мультиязычный Parakeet v3 фильтрует по `languages` CAT, fallback `""` + `fell_back` | `native_engine.py:55-72` | SJ `language` + CAT |
| Timeout offline-запроса | `max(30, dur×2 + 30)` | `live_runtime_client.py:304-306` | HC |

## 5. Groq (облако STT)

| Параметр | Значение | Где | Поверхность |
|---|---|---|---|
| `GROQ_MODELS` | turbo, large-v3 | `config.py:245` | CAT/UI (`groq_model`) |
| `GROQ_CHUNK_SECONDS` | 600 с | `config.py:250`; `groq_engine.py:217-226` | HC |
| `GROQ_CHUNK_OVERLAP_SECONDS` | 2 с | `config.py:251` | HC |
| `GROQ_MAX_RETRIES` | 5 | `config.py:252`; `:354-391` | HC |
| Backoff | `min(2^n, 32)`: 1/2/4/8 с | `:387-390` | HC |
| SDK timeout | default Groq SDK 60 с total / 5 с connect; SDK сам ретраит (2, 0.5–8 с) | `groq_engine.py:169`; SDK `_constants.py:9-14` | HC (SDK) |
| App-VAD | окно 20 мс, merge gap 0.35 с, min span 0.4 с; окна 60 с, floor p10 / ceiling p99.5, порог `max(1e-4, floor + 0.10×dynamic)` | `groq_engine.py:240-291` | HC |
| Speech pad | 0.30 с | `:210` | HC |
| Запрос | `verbose_json`, `timestamp_granularities=["segment"]`, `temperature=temperatures[0]` (0.0), `prompt=initial_prompt` | `:361-368` | SJ `language`/glossary |
| Кодеки | OGG/OPUS → FLAC → WAV | `:327-341` | HC |
| Дедуп чанков | старт в пределах overlap+0.25 с и (равный текст или containment ≥6 слов) | `:443-480` | HC |
| Лив-путь | cadence из SJ `live_chunk_seconds` (30 с, кламп 1–600) | `gui/web_api.py:2488` | SJ/UI |

Докстринг «~25 MB / 30 min caps» — только текст, явной проверки размера нет
(косвенно ограничено 600 с + Opus).

## 6. Захват и аудио-IO

| Параметр | Значение | Где | Поверхность |
|---|---|---|---|
| `CAPTURE_SAMPLE_RATE` | 48000 | `config.py:187` | HC |
| `CAPTURE_CHANNELS` | 1 | `config.py:192` | HC |
| `BLOCK_FRAMES` | 1024 кадра | `audio/capture.py:53` | HC |
| Loopback rate/ch | rate устройства; каналы `max(1,min(2,…))`, downmix в моно | `capture.py:222,232-234,272-273` | device-dependent |
| Clock-политика | первый блок — по времени прихода, далее — по кадрам; дрейф ~50 мс/ч не компенсируется | `capture.py:13-17,347-378` | HC |
| Pause | блоки дропаются, пауза исключается из таймлайна | `:175-182,380-395` | UI-кнопка |
| Health-пороги | silent −50 dBFS/15 с, missing 3 с, stall 60 с, empty −80 dBFS | `gui/webapi/_common.py:22-31` | HC (UI-варнинги) |
| Health-поллинг | 200 мс | `_common.py:21` | HC |
| Mic test | 16k, float32, уровень `min(1, rms×4)` (+12 дБ display) | `audio/mic_test.py:25-38` | UI вкл/выкл |
| `MODEL_SAMPLE_RATE` | 16000 | `config.py:182` | HC |
| Resampler | soxr `quality="HQ"`, linear fallback | `audio/preprocess.py:73-97` | HC |
| `robust_normalize` (общий) | −3.0 dBFS, p99.9, макс +30 дБ | `preprocess.py:100-116` | HC |
| `load_audio_mono(normalize=)` | `False` (α.326) | `audio/io.py:228` | HC-дефолт |
| Форматы записи | `("opus","flac","wav")`, default opus; Opus rate snap 8/12/16/24/48k | `config.py:196-197`; `io.py:33-64` | SJ `recording_audio_format` (UI) |
| Storage limit | 5 GiB — **только индикатор**, авто-удаления нет | `config.py:166`; `_common.py:218-253` | UI-индикатор |

## 7. Анализ (LLM-транспорты)

### 7.1 Каталоги и модели

| Параметр | Значение | Где | Поверхность |
|---|---|---|---|
| `ANALYSIS_PROVIDERS` | openrouter, groq, cerebras, custom | `config.py:258` | HC (UI-сегмент) |
| Каталоги Groq/Cerebras | `max_chunk_chars` 24k/12k, `context_length` 131k, `strict_tpm`, `reasoning_off`, цены | `config.py:268-356` | CAT |
| OpenRouter | каталог live (`/models`), free-детект, цены | `analysis/openrouter.py:58-130` | UI-дропдаун |
| Custom | `GET {base}/models`, 15 с timeout; модель ≤512 симв. без control-символов | `custom_api.py:297-347,476-480` | UI-профили |
| Кэш каталогов | TTL 300 с | `gui/web_api.py:270-274` | HC |

### 7.2 Чанкинг и потолки

| Параметр | Значение | Где |
|---|---|---|
| `MAX_CHUNK_CHARS` | 24 000 симв. | `analysis/core.py:22` |
| `MAX_CHUNK_CEILING` | 128 000 симв. | `:26` |
| `chunk_cap_for_context` | `min(128k, max(24k, context//2))`; неизвестный контекст → 24k | `:53-58` |
| Резолвер caps | per-model: CAT Groq/Cerebras; OpenRouter по live-каталогу; custom/free → 24k | `gui/webapi/analysis.py:591-621` |
| Алгоритм нарезки | по границам сегментов, жадно; без overlap; **без guard'а на число частей** | `core.py:519-537` |
| Merge-проход | +1 запрос при >1 части; merge не нарезается повторно | `core.py:1297-1304` |

### 7.3 Таймауты, ретраи, стриминг, отмена

| Параметр | Значение | Где |
|---|---|---|
| `request_timeout_for(payload)` | 120 с + 30 с за каждые 24k симв. промпта | `core.py:61-77` |
| `IDLE_TIMEOUT_S` | 90 с (на чтение сокета в стриме) | `core.py:32` |
| `MAX_RETRIES` | 3; статусы {429,500,502,503,504}; `Retry-After` ≤10 с, иначе `2^n` (1/2 с) | `core.py:33`; транспорты |
| `MAX_RESULT_RETRIES` | 3 адаптивные попытки: plain_json → length → compact; backoff 0.5/1.0 с | `core.py:34,903-924,1023` |
| `MAX_RESULT_TOKENS` | 12 000 (только в defensive length-ретрае; приложение max_tokens не ставит) | `core.py:41,887-893` |
| SSE | `stream: True` + `include_usage`; парсер `data:`/`[DONE]` | `core.py:106-112,80-215` |
| Отмена | cooperative Event; блокирующий `urlopen` не прерывается (до 120 с) | `core.py:222-231,142-152`; `gui/webapi/analysis.py:1786-1843` |
| Exit-wait анализа | 120.0 с | `gui/webapi/_common.py:54` |
| Phase/reasoning-эмит | интервал 0.25 с; окно reasoning 350 симв. | `_common.py:58,61` |

### 7.4 Сэмплинг и reasoning

| Параметр | Значение | Где | Поверхность |
|---|---|---|---|
| `temperature` (summary/QA/interview) | 0.1 | `core.py:562`; `interview.py:394-402` | HC (в adaptive-retry — 0) |
| `temperature` (glossary draft) | 0.4 | `glossary_draft.py:160` | HC |
| `max_tokens`/`top_p` | не отправляются | `core.py:563-568` | HC (отсутствие) |
| Reasoning off | OpenRouter `reasoning:{enabled:false}`; custom `thinking:{type:disabled}`; groq/cerebras `reasoning_effort` (qwen→none, gpt-oss→low) | `core.py:570-590` | SJ `analysis_reasoning` (UI, только Summary) |
| Cerebras effort | low/medium/high, default medium | `config.py:362-363` | SJ + UI-select |
| Draft | reasoning всегда off | `glossary_draft.py:178-198` | HC |

### 7.5 Схемы и лимиты вывода

- Summary-схема: `summary ≤1500 симв.`, `decisions ≤12`, `tasks ≤20`
  (`assignee`/`deadline` ≤200), `questions ≤12`, `chapters ≤16`
  (`summary ≤600`), item `text ≤500`, `icon ∈ 8 id` — `core.py:250-326`.
- Q&A: `answer ≤4000`, `evidence ≤5×(excerpt ≤300)` — `core.py:328-350`.
- Interview: `answer`/`details` без maxLength — `interview.py:33-41`.
- Glossary draft: `entries ≤250`, `term ≤80`, `variants ≤8×80` —
  `glossary_draft.py:59-82`.
- Downgrade на plain JSON (без strict-schema) — при
  `StructuredOutputUnsupported`; temp 0, схема в промпт — `core.py:903-924`.
- Truncation: `{length, max_tokens, max_output_tokens}` → ретрай → честный
  `AnalysisTruncatedError` (`core.py:42,986-1008`).

### 7.6 Бюджеты контекста

| Параметр | Значение | Где |
|---|---|---|
| Summary focus | ≤500 симв.; sections/emphasis | `core.py:423`; SJ `analysis_focus` (UI) |
| Q&A вопрос | ≤2000 симв. (3 точки) | `core.py:1378`; UI maxlength |
| Q&A история в контексте | **последние 6 обменов** (двойное окно: webapi тоже режет `[-6:]`) | `core.py:1061-1074` |
| Q&A persisted cap | 50 записей | `gui/webapi/analysis.py:1484,1669` |
| Недавние вопросы | ring 10, sidecar `recent_questions.json` | `settings.py:193-201` |
| Interview CV / позиция / инструкции | 40 000 / 2 000 / 4 000 симв. (reject, не clip) | `interview.py:24-26` |
| Interview ручной вопрос | ≤4000; пусто → ответ по разговору | `interview.py:27,440-447` |
| Interview prompt budget | 128 000 симв. + reserve `min(4096, ctx//4)`; проверка перед каждым проходом; честный отказ | `interview.py:29,276-309,507-512` |
| Interview история | **весь** committed-разговор + все подсказки, без сжатия | `interview.py:220-273` |
| Interview gap вопроса | 15.0 с | `interview.py:31` |
| Glossary description / target | ≤500 симв. (clip); target default 100, clamp 10..250; generate-more default 50 | `glossary_draft.py:37,42,94-113` |
| Glossary prompt (транскрипция) | 1024 симв. | `glossary.py:8` |
| Interview autosave/delta | sidecar 1.0 с; preview 0.25 с | `gui/webapi/interview.py:48,51` |

### 7.7 Токены/стоимость

- `_usage_of`: prompt/completion/total + `cost_usd` только если провайдер
  прислал числовой cost (`core.py:683-712`); агрегация — сумма + `requests`,
  cost только если **все** проходы его вернули (`:715-730`).
- Q&A usage **не агрегируется** (`answer_question` без обёртки).
- OpenRouter-цены — из live-каталога; Cerebras-цены — статические поля
  каталога, но потребителя в UI не найдено (UNVERIFIED).

## 8. Диаризация

| Параметр | Значение | Где | Поверхность |
|---|---|---|---|
| Модель | `pyannote/speaker-diarization-3.1` (комментарий: алиас community-1) | `diarize/pyannote_diar.py:23`; дубль `whisperx_engine.py:629` | HC |
| Device (standalone) | auto cuda/cpu по `torch.cuda.is_available()` | `pyannote_diar.py:42-47` | HC; `settings.local_device` **не** консультируется |
| Кэш pipeline | один инстанс на процесс | `:38-63` | HC |
| `min_speakers` | None=auto | `:119-132` | WIRE, production-вызовов нет |
| `max_speakers` | None=auto; UI-кламп 2..10 | `gui/webapi/_common.py:35-36` | UI записи (не SJ) |
| Кластерные пороги pyannote | **не переопределяются** (только batch caps при малой VRAM) | WhisperX: `whisperx_engine.py:51-53` | HC |
| Merge (фьюжн) | `min_overlap=0.05` с; доминанта по суммарному перекрытию; tie-break — ранний старт | `diarize/merge.py:44,58-76` | HC |
| Failure-policy | `DiarizationFailure` с непроименованным текстом, без ретрая | `pipeline.py:417-418,462-464` | честный fallback (UI-варнинг) |

## 9. Пул общих таймаутов и грейсов (сводно)

| Таймаут | Значение | Где |
|---|---|---|
| Local Runtime запрос | 300 с | `local_runtime_client.py:28` |
| Live Runtime запрос | 30 с (offline_run — динамический) | `live_runtime_client.py:20,304-306` |
| Groq SDK | 60 с / 5 с connect | SDK default |
| Cloud-preflight (`probe_cloud`) | 6 с join / 3 с HTTP | `transcribe/fallback.py:24,52` |
| Анализ-запрос | 120 с + 30 с/24k | `analysis/core.py:61-77` |
| Анализ idle | 90 с | `core.py:32` |
| Exit-wait анализа | 120 с | `gui/webapi/_common.py:54` |
| Stop-грейс live | 2 с chunked / 8 с streaming | `gui/web_api.py:2691` |
| Runtime shutdown | 5 с | оба клиента |

## 10. Поверхность хранения и API (что уже есть)

### 10.1 settings.json — 57 ключей

Дефолты — поля dataclass `Settings` (`settings.py:204-378`), не отдельный
DEFAULTS-дикт. Ключи, релевантные экспертному режиму (полный список — в
`settings.py`): `mode`, `engine`, `whisper_model`, `groq_model`,
`openrouter_model`, `groq_analysis_model`, `cerebras_model`,
`cerebras_reasoning_effort`, `analysis_provider`, `analysis_focus`,
`custom_api_*`, `openrouter_allow_data_collection`, `language`,
`ui_language`, устройства (`input_device`, `loopback_device`,
`loopback_auto`), `recording_audio_format`, `delete_wav_after`,
`auto_save_*`, `glossary_auto_apply`, `analysis_reasoning`, тема/звук,
`live_transcription*`, `live_streaming_model`, `native_model`,
`live_chunk_seconds`, `post_stop_transcription`, hotkeys, `local_device`,
`glossary`, `me_name`, `interview_*`.

Механика записи: атомарная (tmp → `.bak`/`.bak2` ring → replace,
`settings.py:1072-1089`); silent repair при загрузке + clobber-guard
(`SettingsClobberError`, rescue-копия); ревизий нет; дебаунса нет — каждый
сеттер пишет сразу под `_settings_save_lock`.

Смежный sidecar-прецедент: `recent_questions.json` (ring 10, атомарно,
`settings.py:193-201,560-608`).

### 10.2 Гейт изменений — `_configuration_locked`

Блокирует изменения конфигурации при записи/транскрипции/анализе;
`_reject_locked_configuration` → `warn.settingsLocked`, прямой вызов →
`error.waitCurrentOp` (`gui/webapi/settings.py:61-86,100-107`). Анализ-модели
разрешено менять при идущем анализе (`ignore_analysis_jobs=True`).

### 10.3 Прецедент отдельного стора — `templates.json`

- Файл `DATA_DIR/templates.json` + bundled seed + local overlay
  (`config.py:79-89`); version-поле `{"version":1,"templates":[...]}`,
  normalize-repair, strict validate, атомарная запись, load никогда не
  бросает (`templates.py:23-304`).
- В `settings.py` есть `_extra` — стэш неизвестных ключей, переживает
  round-trip (`settings.py:549-557,1027`): значит «отдельный стор» не
  обязателен даже для схемной эволюции.

## 11. Факты для спеки (классификация кандидатов)

По сценариям запроса (качество / железо / диагностика / продукт):

**Качество распознавания (самый чувствительный класс):**
- WhisperX: `no_speech_threshold`, `compression_ratio_threshold`,
  `log_prob_threshold`, `temperatures`, `beam_size`,
  `condition_on_previous_text`, `vad_onset/offset` — все load-time.
- Гейты: `silence.py` (FLOOR_ABS/MIN/HEADROOM, percentile), live-гейт
  Nemotron (−60 dBFS), streaming voice (−40), chunked-live (−54), Groq-VAD.
- Merge/flush: паузы 0.8/0.7/1.4 с, капы 30 с/20 слов, `SPAN_TAIL_PAD`.
- Native: span-кап 120 с, `robust_normalize` (−3 dBFS/p99.9/+30 дБ).
- Риск-профиль: прямое поле багов α.280/α.282 и приоритетного хвоста
  «Nemotron-реплей». Вынос — только с предупреждениями и, вероятно,
  «экспериментальным» ярлыком.

**Железо/производительность:**
- `compute_type` (нет ключа!), VRAM-пороги (2/4/6 GiB), diar-batch cap 8,
  span-кап native 120 с, `BATCH_MS` 320, cadence live 30 с, prewarm-политика.
- Потоков/affinity в продукте нет (OpenMP OFF в рантайме; affinity — только
  в бенчмарке) — если сценарий «подстройка под железо» хочет треды, это
  новая функциональность рантайма, а не вынос константы.

**Диагностика/прозрачность:**
- Таймауты (300/30/120+30/90/6/8/2/5 с), ретраи (5 Groq, 3 анализ, 3
  result-retry), emit-бюджеты (0.25 с ×2), поллинг 1 с/200 мс, lag-формула.
- Многое из этого уже видно в логах; вынос в UI — вопрос ценности, не
  готовности кода.

**Облако/стоимость:**
- Groq chunk 600 с + overlap 2 с; retry/backoff; cap'ы чанков анализа
  (24k/12k/128k, формула ctx//2); merge-проход; temperature 0.1/0.4;
  reasoning-переключатели (уже UI).

**Готовность к выносу (интеграционные факты):**
- Легко выносимо (per-call): cadence/live, пороги, таймауты, бюджеты
  анализа, interview-лимиты, retry-параметры.
- Сложнее (load-time): decode-параметры WhisperX — смена требует
  пересоздания движка (пул умеет; UI должен знать про «перезагрузку
  модели»); compute type — перезагрузка рантайма.
- Опасно (safety): гейты тишины и anti-hallucination пороги; при внедрении
  нужны «сброс к дефолтам» и честные предупреждения (класс α.280).

## 12. Найденные расхождения и устаревшие ссылки

- PLANS.md (кандидаты №4): `vad_filter` указан как параметр WhisperX — он
  не читается нигде (`transcribe/params.py:27` — единственное вхождение);
  реальный VAD — `vad_onset/vad_offset` (`whisperx_engine.py:303`).
- PLANS.md: `_SILENCE_FLOOR_DBFS` −50 в `transcribe/pipeline.py:37` и
  `transcribe/native_engine.py:24` — устарело: консолидация α.326, всё в
  `transcribe/silence.py:39-56`; `docs/audits/fleet-audit-2026-10-09.md`
  ссылка на `transcribe/fallback.py:36` — тоже устарела.
- `config.py:233-234` — комментарий «medium», фактический дефолт
  `large-v3-turbo` (`config.py:235`).
- Докстринг `whisperx_engine.py:10-11` — «~2.5 GB», фактический
  `MIN_VRAM_BYTES` = 2 GiB (`:33`).
- Докстринг `transcribe/live.py` — «~60 s window» против фактической
  cadence 30 с (дефолт `LIVE_CHUNK_SECONDS`).

## 13. Выборочная верификация (spot check)

Проверено прямым чтением/`rg` после отчётов агентов: `vad_filter`
(единственное вхождение), `streaming.py:17-75` (полный набор констант),
`silence.py:39-56`, `native_engine.py:33,39`, `whisperx_engine.py:33,41,51-53`,
`core.py:22-41,562`, `glossary_draft.py:37,42,160`, интервью-лимиты
(`interview.py:24-31,286,442`), Groq-VAD (`groq_engine.py:210-247`),
`merge.py:44`, `_resolve_chunk_cap`/`MAX_PROMPT_CHARS`/эмит-константы,
`analysis/core.py` temperature-retry. Расхождений с отчётами не найдено.

UNVERIFIED (перенесено из отчётов): точные library-defaults
(WhisperX batch size, libsndfile Opus bitrate); фактическое измерение
lookahead/шага энкодера (только комментарии); поведение SDK-ретраев Groq
на upload; наличие потребителя Cerebras-цен; отсутствие таймаута
in-process pyannote (не найдено, но не доказано); консультирует ли
`pick_device` ключ `local_device` (вероятно нет — рантайм-вариант да).

## 14. Открытые вопросы к спеке (обновлено фактами)

1. **Название и место.** Факты: настройки уже живут одним `SettingsDialog`
   с секциями; гейт `_configuration_locked` единый для всех сеттеров;
   секция «Модели» — download/management only. Кандидат: отдельная
   секция/вкладка внутри Настроек, скрытая за режимом.
2. **Хранение.** Факты: `settings.json` имеет `_extra`-стэш и silent
   repair, но **нет ревизий**; `templates.py` даёт полный прецедент
   версионированного отдельного стора с overlay; sidecar-прецедент —
   `recent_questions.json`.
3. **Политика безопасных значений.** Факты: опасный класс — гейты тишины
   и пороги anti-hallucination (α.280/α.282); безопасный дефолт = текущие
   константы; для load-time параметров нужна явная семантика «применить =
   перезагрузить модель».
4. **Объём v1 (новый вопрос от research).** Кандидаты делятся на:
   (а) «дёшево и безопасно» — cadence, бюджеты, таймауты, retry,
   интервью-лимиты; (б) «качество, с предупреждением» — пороги и гейты;
   (в) «только диагностика» — emit/poll/lag; (г) вне зоны (build-time
   рантайма, affinity). Спека должна выбрать подмножество v1.
5. **Обратная связь и откат.** Факты: сброс к дефолтам тривиален (все
   дефолты — константы в коде); аудит изменений — новая надобность
   (сеттеры пишут сразу, без истории).

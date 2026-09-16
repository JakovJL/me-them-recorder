# Аудит: факты о нативном рантайме — 2026-09-16

Зафиксированные факты из исследования нативной зависимости
(live-runtime / transcribe.cpp) и зафиксированное решение о замещении
pyannote (§5). Источники внешних чисел — в конце документа.

## 1. Нативная зависимость

- `live-runtime/CMakeLists.txt` тянет `handy-computer/transcribe.cpp`
  через FetchContent, пин `63a44d9239d610b3908e8a66b384924cd4a77217`
  (тот же коммит закодирован в `config.LIVE_RUNTIME_VERSION`).
- Пин — коммит релиза **v0.2.3** (2026-08-30, PGP-подписан); на 2026-09-16
  остаётся последним тегнутым релизом upstream.
- Своих патчей в библиотеке нет; свой код сайдкара —
  `live-runtime/src/main.cpp` (~700 строк, JSON-lines протокол:
  `stream`, `offline_begin/feed/run`).
- Состав пина v0.2.3 по самоописанию upstream: **16 семейств,
  60+ вариантов**, в том числе `diar_streaming_sortformer_4spk-v2.1`,
  Whisper (12 вариантов), Moonshine Streaming (EN, ext MSST),
  Granite Speech 4/4.1, Voxtral Realtime (стриминг, ext VRST).
- Веса моделей качаются с Hugging Face организации handy-computer
  (URL в `live_model_manager.py`):
  - `handy-computer/nemotron-3.5-asr-streaming-0.6b-gguf`
  - `handy-computer/parakeet-tdt-0.6b-v3-gguf`
  - `handy-computer/parakeet-tdt-0.6b-v2-gguf`
  - `handy-computer/parakeet-tdt_ctc-110m-gguf`
  - `handy-computer/gigaam-v3-e2e-rnnt-gguf`

## 2. Отставание upstream (проверено compare API 2026-09-16)

- ahead_by 6, behind_by 0. Коммиты после пина:

| Коммит | Сообщение | Дата |
|---|---|---|
| `e2f82cb` | patch offline voxtral | 02.09 |
| `92fc36d` | update descriptions | 10.09 |
| `585b98f` | Granite 5.0 (#159); не первое семейство Granite — Speech 4/4.1 уже были на пине | 12.09 |
| `139869c` | slim down parakeet memory usage (#161) | 13.09 |
| `9eed7f0` | default itn on for sensevoice, pnc for canary (#157) | 13.09 |
| `83a75c1` | source of truth catalog file (#160) | 15.09 |

- Критичных исправлений (краши, security, ABI) в списке нет.

## 3. Альтернативы, найденные поиском (не проверены локально)

- **sherpa-onnx** (k2-fsa): ASR/VAD/диаризация, в т.ч. ONNX-экспорт
  `pyannote-segmentation-3-0`; есть Rust-crate (`sherpa-onnx` / `sherpa-rs`).
- **pyannote-rs**: диаризация через onnxruntime на Rust.
- **onnx-asr**: чистый Python поверх onnxruntime (Parakeet, GigaAM, Whisper).
- **FluidAudio** (Swift): референс-продукт Parakeet TDT v3 + диаризация.

## 4. Sortformer на пине v0.2.3

- Семейство `diar_streaming_sortformer_4spk-v2.1` (диаризатор, до 4
  спикеров, без транскрипта). F16 237 МБ / Q8_0 139 МБ.
- DER на AMI IHM test (16 встреч, ~9 ч; forced-alignment RTTM, collar 0.0,
  overlap-scored, точка VERY_HIGH_LATENCY ~30 с lookahead):
  **F32 14.59% / F16 14.23% / Q8_0 14.73%** (референс NeMo на том же
  протоколе — 14.83%). K-кванты отозваны: ошибки весов могут
  детерминированно переставлять метки спикеров.
- Стриминговый режим (LOW_LATENCY ~1 с lookahead, существенно дороже
  по CPU) через run-экстеншен `TRANSCRIBE_EXT_KIND_SORTFORMER_STREAM`
  (`include/transcribe/sortformer.h`, слот RUN); результат читается через
  `transcribe_n_speaker_segments` / `transcribe_get_speaker_segment`.

## 5. Двухфазное замещение pyannote (зафиксировано 2026-09-16)

**Фаза 1 — интеграция sortformer:** Room/Online/импорт с разделением
до 4 спикеров работают на нативной диаризации без CUDA-рантайма и без
gated HF-токена (pyannote — gated-бандл Hugging Face); pyannote
остаётся для сценариев >4 спикеров и существующих установок.

**Фаза 2 — удаление pyannote из deps: отдельное решение, не следствие
фазы 1.** Предусловия:

- A/B-сравнение качества на согласованном корпусе реальных записей.
- Истёкший срок совместимости: в проде рантаймы cu121-v1/v3, где
  диаризация работает через pyannote.
- Учёт cap: у pyannote диапазон 2–10 спикеров, у sortformer —
  архитектурно 4.

## Источники (снято 2026-09-16, тег v0.2.3; повторно верифицированы в тот же день)

- <https://raw.githubusercontent.com/handy-computer/transcribe.cpp/v0.2.3/README.md>
- <https://raw.githubusercontent.com/handy-computer/transcribe.cpp/v0.2.3/docs/models/diar_streaming_sortformer_4spk-v2.1.md>
- <https://raw.githubusercontent.com/handy-computer/transcribe.cpp/v0.2.3/docs/models/whisper.md>
- <https://raw.githubusercontent.com/handy-computer/transcribe.cpp/v0.2.3/docs/extension-kinds.md>
- <https://api.github.com/repos/handy-computer/transcribe.cpp/compare/63a44d9239d610b3908e8a66b384924cd4a77217...main>

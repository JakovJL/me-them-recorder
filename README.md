# Me/Them Recorder

Приложение в духе **Granola** / **Tactiq**: записывает звук (микрофон + системный
звук или один микрофон), транскрибирует и сохраняет текст в формате `me/them`.

## Возможности

- **Запуск / Стоп / Пауза** — запись с таймером
- Два режима:
  - **Звонок** — микрофон = `me`, системный звук = `them` (100% точное разделение)
  - **Комната** — один микрофон, диаризация (кто сказал что) через pyannote
- Два движка транскрипции:
  - **Локально** (WhisperX, GPU) — приватно, офлайн
  - **Groq API** (whisper-large-v3-turbo) — быстро, но аудио уходит в облако
- Язык: `auto` / `ru` / `en` (выбор в GUI)
- Ручное переназначение спикеров после диаризации
- Вывод: `.txt` (`[00:00:03] me: ...`) + `.json` с таймстампами и confidence
- Опциональное удаление WAV после транскрипции (как Granola)

## Установка

Требуется **Python 3.12** (не 3.14 — у torch/whisperx/pyannote нет под него wheels)
и NVIDIA GPU с CUDA 12.1 (RTX 3050 и старше достаточно).

```bash
# 1. Виртуальное окружение на Python 3.12
py -3.12 -m venv .venv
.venv\Scripts\activate

# 2. Сначала torch с CUDA 12.1 (важно — отдельный index):
pip install --index-url https://download.pytorch.org/whl/cu121 \
    torch==2.4.1+cu121 torchaudio==2.4.1+cu121

# 3. Остальные зависимости:
pip install -r requirements.txt

# 4. (Опционально) если sounddevice не видит WASAPI loopback на вашей машине:
pip install PyAudioWPatch
```

### Токены (в `.env`, копия из `.env.example`)

```
GROQ_API_KEY=...      # https://console.groq.com/keys  (только для движка Groq)
HF_TOKEN=...          # https://huggingface.co/settings/tokens  (для диаризации)
```

Для **pyannote/WhisperX диаризации** один раз примите условия моделей:
- https://huggingface.co/pyannote/speaker-diarization-3.1
- https://huggingface.co/pyannote/segmentation-3.0

## Запуск

```bash
python app.py
```

## Использование

1. Выберите **режим** (Звонок / Комната) и **движок** (Локально / Groq)
2. Выберите **микрофон** (и **системный звук** для режима «Звонок»)
3. Выберите **язык** (`auto` / `ru` / `en`)
4. Нажмите **● Запуск** — пойдёт запись, таймер тикает
5. **■ Стоп** — запись сохранится в `recordings/`; если включён чекбокс
   «Транскрибировать после стопа», запустится расшифровка
6. После расшифровки нажмите **💾 Сохранить** — `.txt` + `.json` появятся в `output/`
7. В режиме «Комната» после расшифровки предложат переназначить спикеров

## Формат вывода

`output/meeting_2026-07-14_14-30.txt`:
```
[00:00:03] me   : Привет, как дела?
[00:00:07] them : Хорошо, спасибо. А у тебя?
[00:00:10] me   : Тоже неплохо.
```

`output/meeting_2026-07-14_14-30.json`:
```json
[
  {"start": 3.0, "end": 5.4, "speaker": "me", "text": "Привет, как дела?", "confidence": 0.92}
]
```

## Структура

```
app.py              GUI (CustomTkinter)
config.py           пути, частоты, дефолты
settings.py         settings.json (load/save)
worker (в app.py)   фоновый поток транскрипции (queue + root.after)
logger.py           ротируемое логирование (logs/app.log, 5MB × 3)
audio/              устройства, запись, препроцессинг, WAV-IO
transcribe/         WhisperX, Groq, анти-галлюц. параметры, pipeline, fallback
diarize/            pyannote, merge, me/them assignment
output.py           .txt + .json, удаление WAV
tests/              smoke-тесты (35 шт.)
```

## Рабочая связка версий (проверено)

Платформа: **Windows 11, Python 3.12.0, NVIDIA RTX 3050 Ti Laptop (CUDA 12.1)**.

| Компонент | Версия |
|---|---|
| torch | 2.4.1+cu121 |
| torchaudio | 2.4.1+cu121 |
| faster-whisper | 1.1.0 (тянет whisperx) |
| whisperx | 3.3.1 |
| ctranslate2 | 4.4.0 |
| pyannote.audio | 3.3.2 |
| transformers | 5.13.1 |
| numpy | 2.5.1 |
| sounddevice | 0.5.5 |
| soundfile | 0.12.1 |
| customtkinter | 6.0.0 |
| groq | 1.5.0 |
| matplotlib | 3.11.0 (нужен pyannote.audio при импорте) |

Все версии зафиксированы в `requirements.txt`.

## Разработка

**Ревью-гейт перед коммитом** (через `cmdc`):
```bash
git add ...
tools/review.sh          # ревью staged diff → LGTM или список замечаний
git commit -m "..."
```

**Тесты:**
```bash
pytest tests/ -v         # 35 smoke-тестов
```

## Дистрибуция (PyInstaller) — не сделано

Сборка в один `.exe` вынесена отдельно: бандл с torch+CUDA будет ~1.5–2 ГБ,
что создаёт проблемы с переносом CUDA-dll на машину без CUDA-Toolkit. Пока
рекомендуется запуск из venv. Если нужен standalone — отдельная задача.

## Ограничения

- **Стриминг/реалтайм** не делается — запись и расшифровка последовательны.
  Реалтайм-транскрипция — возможное следующее расширение.
- **Clock drift**: mic и loopback — независимые часы; для встреч час+ возможен
  дрейф до ~50 мс. Компенсируется по таймстампам чанков, но не идеально.
- **Bluetooth HFP**: руки-свободные гарнитуры не дают loopback — программа
  предупредит при выборе такого устройства.
- **Groq overlap**: чанкование идёт с 2-секундным перекрытием; дубликаты на
  швах убираются эвристикой (`_dedupe_overlap`), но не идеально.

## Статус

✅ Этапы 0–4 готовы (запись, транскрипция, диаризация, вывод).
🚧 Этап 5: версии зафиксированы, тесты зелёные (35/35). PyInstaller — отдельно.

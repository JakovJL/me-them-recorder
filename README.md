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
- Вывод: `.txt` (`[00:00:03] me: ...`) + `.json` с таймстампами и confidence
- Ручное переназначение спикеров после диаризации

## Установка

Требуется **Python 3.12** (не 3.14 — у torch/whisperx/pyannote нет под него wheels).

```bash
py -3.12 -m venv .venv
.venv\Scripts\activate

# 1. Сначала torch с CUDA (CUDA 12.1):
pip install --index-url https://download.pytorch.org/whl/cu121 \
    torch==2.4.1 torchaudio==2.4.1

# 2. Остальные зависимости:
pip install -r requirements.txt
```

### Токены (в `.env`, копия из `.env.example`)

```
GROQ_API_KEY=...      # https://console.groq.com/keys
HF_TOKEN=...          # https://huggingface.co/settings/tokens
```

Для **pyannote/WhisperX диаризации** один раз примите условия моделей:
- https://huggingface.co/pyannote/speaker-diarization-3.1
- https://huggingface.co/pyannote/segmentation-3.0

## Запуск

```bash
python app.py
```

## Структура

```
app.py              GUI (CustomTkinter)
config.py           пути, частоты, дефолты
settings.py         settings.json (load/save)
worker.py           фоновый поток записи+транскрипции
logger.py           ротируемое логирование
audio/              устройства, запись, препроцессинг
transcribe/         WhisperX, Groq, анти-галлюц. параметры
diarize/            pyannote, merge, me/them assignment
output.py           .txt + .json, удаление WAV
tests/              smoke-тесты
```

## Разработка

Pre-commit ревью-гейт через `cmdc`:

```bash
git add ...
tools/review.sh          # ревью staged diff → LGTM или список замечаний
git commit -m "..."
```

## Рабочая связка версий

Финализируется на Этапе 5 после первой удачной установки.

## Статус

🚧 В разработке. Этап 0: скаффолд готов.

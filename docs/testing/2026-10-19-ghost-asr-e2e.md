# Ghost: синтетическая речь → Nemotron → Quick/Full → экспорт

Covers: INT-008, INT-009, INT-010, INT-013.

Проверено на alpha.336, Windows 10 Pro 22H2, без микрофона, loopback и
воспроизведения звука. Это дополнительная сквозная проверка реальных ASR и
провайдера; ручная приёмка живого Call остаётся открытой.

## Вход и реальные участники цепочки

Две публичные английские фразы синтезированы установленным Windows SAPI в
моно WAV 16 кГц, 16 бит: «What is an HTTP status code?» и «I would test
successful and failed requests.». Использован один установленный голос.
Добавлена цифровая тишина перед/после реплик для штатного live silence gate.
Файлы подавались блоками по 320 мс в разные каналы `them` и `me`.

Использованы настоящий `LiveRuntimeClient`, runtime livefix4, Nemotron Q4 на
CPU и `StreamingCoordinator` с production-настройкой правого контекста.
События готовых реплик передавались в настоящий `WebApi` и его Interview
hooks. `ask_interview_answer("", "quick")` запустил оба реальных запроса
Cerebras; во время их работы обрабатывалась речь кандидата. После завершения
использованы штатные Stop/archive hooks, quick-commit и Markdown export.

Профиль изолирован в отдельном временном каталоге. CV и позиция пустые;
инструкция требует общих примеров без выдуманного личного опыта. Ключ
провайдера прочитан только в память дочернего процесса. Основной профиль и
подготовленный owner preview не изменялись.

## Результат

| Проверка | Наблюдение |
| --- | --- |
| Вопрос до Stop/finalize | Готовая реплика `What is an HTTP status code?` уже присутствовала в committed transcript |
| Оба аудиоканала | Пять итоговых сегментов, присутствуют `me` и `them`; 12 live events |
| Ответы | Завершились `quick` и `full`, оба от реального Cerebras и с одним `request_id=1` |
| Сохранение | Записаны `.txt`, transcript `.json`, `.meta.json`, `.interview.json` и Markdown export |
| Sidecar и экспорт | В sidecar два ответа с разными tier; Markdown содержит Quick и Full; строка API-ключа отсутствует в обоих файлах |
| Захват | `RecordingSession` не создавался; микрофон и loopback не запускались |
| Завершение | `passed=true`; принадлежащий проверке native child закрыт |

Весь диагностический прогон занял 4,907 с. Аудио подавалось быстрее реального
времени, поэтому это **не** измерение задержки живого интервью или скорости
распознавания на физическом Call. Проверка не монтирует интерфейс и не
заменяет ранее выполненный отдельный production-host smoke.

## Артефакты и границы

Каталог `%TEMP%/ghost-asr-e2e-20261019-8c6d1d41`: `run.py`, `question.wav`,
`reply.wav`, `result.json`; созданные материалы — в `data/output/`.
`result.json` содержит `question_committed_before_stop=true`,
`capture_started=false`, `cv_empty=true`, `passed=true`.

Настоящий `RecordingSession`, устройства, длинный разговор/CV, физические
горячие клавиши и изображение у получателя Meet/Teams/Zoom этим прогоном не
проверялись. Продолжение ручной приёмки:
[отдельный запуск Ghost](2026-10-19-ghost-preview.md).

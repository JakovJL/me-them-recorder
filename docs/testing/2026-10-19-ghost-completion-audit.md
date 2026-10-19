# Ghost: аудит завершённости alpha.337

Covers: INT-008, INT-009, INT-010, INT-011, INT-012, INT-013.

Проверены текущие исходники ветки `codex/interview-ghost-mode` на коммите
`e73dff1`, [спека](../superpowers/specs/2026-10-15-interview-ghost-mode-design.md)
и [план](../superpowers/plans/2026-10-18-interview-ghost-mode.md). Этот аудит
отделяет реализованный и локально проверенный каркас от незавершённой приёмки.
Готовность всей фичи не доказана: открытые пункты ниже не закрываются зелёными
unit-тестами или синтетическими данными.

## Сверка всех разделов спеки

| § | Требование и текущее подтверждение | Незакрытая часть |
| --- | --- | --- |
| 1 | Основная цепочка: реальная синтетическая речь → Nemotron → ручной Quick → оба реальных Cerebras ответа → Stop/archive/export. [ASR E2E](2026-10-19-ghost-asr-e2e.md). Отдельный настоящий host проверил отображение тиров. | Живой звонок и весь сценарий владельца в одном прогоне. |
| 2 | Отдельный Interview Mode, подготовка, streaming-engine readiness и явный Call adapter реализованы. Owner preview возвращает `setup_ready=true`, без запущенного захвата. [Preview](2026-10-19-ghost-preview.md). | Физические устройства в живом звонке. |
| 3 | Native HWND, tray, заголовок, стили, тихие звуки, ошибка отказа и восстановление проверены отдельными scoped/native прогонами. [Framework](2026-10-18-interview-ghost-mode.md), [recovery](2026-10-19-ghost-native-recovery.md), [GDI/DXGI](2026-10-19-ghost-capture-paths.md). | Картинка у получателя Meet/Teams/Zoom; Windows 11. |
| 4 | Один компактный HWND, 900×540 по умолчанию, native минимум 560×320, UI-thread minimum restore, отдельные области прокрутки/история/Help. Реальный bundle показан в host smoke. | Визуальная приёмка владельца, несколько мониторов/смешанный DPI. |
| 5 | Пара тиров, один замороженный контекст, ручной Full со свежим контекстом, отмена старой пары и защита request/job ID. `tests/test_interview_tiers.py`, frontend Ghost/interview tests, реальный Cerebras E2E. | Прерывание/удобство чтения во время живого звонка. Quick latency — best effort; универсальные 2–3 с не заявлены. |
| 6 | Отдельные primary/reserve, одна попытка до content, запрет подмешивания после частичного content; тесты и реальный Groq 403 → Cerebras reserve. [Provider smoke](2026-10-19-ghost-real-provider-smoke.md). | Доступ аккаунта/маршрута Groq не подтверждён; длинный реальный контекст/CV. |
| 7 | Шесть remappable Ghost hotkeys, RegisterHotKey/dispatch, восстановление регистраций при pending native exit; прежние Start/Stop сохранены. `tests/test_hotkey.py` и native reports. | Физические нажатия и конфликты на рабочем окружении владельца. |
| 8 | Background alpha 100/85/20 измерена при неизменном непрозрачном foreground; настоящий hit-test меняется на нижний HWND при click-through. Hidden state отказывает click-through, restart/activation снимает его. | Разные DPI/мониторы и визуальная удобочитаемость для владельца. |
| 9 | Per-recording save choice, RAM-only Stop и запрет последующих writer-вызовов после смены настроек/режима покрыты `tests/test_interview_tiers.py`; реальное сохранение v1 tier/request sidecar и Markdown прошло в E2E. | Живой Call с сохранением аудио и отдельный Call без сохранения. |
| 10 | Список streaming engines в config, Interview mapped to Call на границах capture/pipeline. Настоящий Nemotron CPU load и streaming прошли. | Физический live capture; будущие движки не считаются реализованными. |
| 11 | Additive Ghost/tier/hotkey settings, defaults и валидация реализованы. Existing settings/Interview tests прошли в framework-проверках; opacity 85 не округляется. | Нет отдельного решения владельца, блокирующего код этих ключей. |
| 12 | Все перечисленные Ghost/tier API присутствуют в `gui/webapi/ghost.py`, `interview_tiers.py`, `interview.py`; legacy-вызовы имеют прежние defaults, новые аргументы optional. Bridge/epoch/retry tests и production-host вызовы выполнены. | Реальная пользовательская приёмка совместно с UI. |
| 13 | Последний locale guard: 82 ключа в 15 локалях, без missing/empty; поздние native fixes новых строк не добавили. | Ручная лингвистическая приёмка не заявлена. |
| 14 | Context refusal, stale jobs, retry/fallback, volatile click-through, pending restore, повторная активация и capture errors покрыты scoped проверками; BUG-022/023 воспроизведены и исправлены. | Физический escape-hatch в сценарии владельца и внешний capture matrix. |
| 15 | Не добавлены автоответы, screenshot feature, Room removal, пер-приложенческие conferencing integrations или маскировка под системные процессы. Диагностические capture scripts находятся вне продукта. | Новые не-цели не вводились. |
| 16 | Neutral window title проверен; `tools/write_version_info.py` уже задаёт FileDescription/ProductName `Me/Them`. | Имя `MeThemRecorder.exe` остаётся решением владельца. Собранный PE/Setup не проверялся и не выпускался. |
| 17 | Сравнение уточнено по первичным источникам: Natively/Electron используют тот же API; внутренний API Cluely публичными материалами не доказан. [Источники](2026-10-19-ghost-capture-paths.md). | Нет необходимости переносить неподтверждённые обещания конкурентов. |
| 18 | Full framework suites/build и последующие scoped проверки документированы с точными границами; последние native изменения: 96 backend tests passed. Popup дополнительно проверен ниже. | Ручная приёмка владельца из §18 остаётся открытой; NVDA/прокторинг не заявлены. |
| 19 | Оба этапа каркаса собраны локально; версия alpha.337 синхронизирована, контрактные docs обновлялись вместе с кодом. PR/Hoplite/push/релиз не выполнялись. | Release notes и выпуск отложены владельцем; самостоятельного разрешения на них этот аудит не даёт. |
| 20 | Chroma-key отвергнут измеренным WebView2/DWM решением; native minimum и default geometry определены. | Имя exe и окончательная визуальная приёмка требуют ответа владельца. Направление opacity hotkeys можно оценить при ней. |

## Дополнительная проверка popup/tooltip

На alpha.337 в настоящем production host проверены весь прямоугольник
Ghost 900×540 над собственным однотонным фоном и четыре состояния:
обычный Ghost, открытый provider dropdown, открытый Help, настоящий hover над
кнопкой Help. GDI и DXGI получили только фон во всех четырёх состояниях.
В отличие от более раннего 32×32 probe, здесь сравнивалась вся эта область.

При hover наблюдалось отдельное окно `Chrome_WidgetWin_1` в дочернем
WebView2-процессе: его собственный readback affinity равен `0x11`.
Наличие отдельного HWND подтверждено, его покрытие не выводится только из
флага родительского окна. Dropdown и Help остались DOM-поверхностями. Менять
код из-за гипотетической утечки этих элементов не потребовалось.

Артефакты: `%TEMP%/ghost-popup-check-20261019/driver.py`, `run.py`,
`result.json`; последний содержит `passed=true`, `all_backdrop=true` и
`dxgi_all_backdrop=true` во всех четырёх фазах. Для перечисления только
семейства процессов использован штатный Toolhelp32; первая попытка
остановилась на отсутствующем psutil, пакет не устанавливался. После
замены на Win32 проверка завершилась, окно закрыто, курсор восстановлен.
Ни аудио, ни провайдеры не запускались; screenshot-файлы не сохранялись.

Эта проверка не охватывает все будущие native surfaces: например, системный
file picker или иные диалоги. Не переносим её вывод на Meet/Teams/Zoom,
Windows 11, другие версии WebView2 или прокторинг.

## Условие продолжения

Оставшиеся обязательные подтверждения зависят от владельца/внешнего
окружения: живой Call и изображение у получателя, Windows 11/DPI,
физические хоткеи и визуальная приёмка. Решение имени было открыто на checkpoint
alpha.337; владелец затем выбрал `MeThem.exe`, реализованный в alpha.338 с
[проверкой frozen запуска и диагностического installer](2026-10-19-ghost-executable-name.md).
После коммита изменения имени отдельно прошёл обычный source startup через
настоящий `app.py`/`__main__` и production host: Ghost готов, запись не
начиналась, native exit восстановил исходный HWND. Это не закрывает живой Call.
Для совместной
проверки уже подготовлен [изолированный запуск](2026-10-19-ghost-preview.md).
Запись или внешняя демонстрация автоматически не начинаются. Открытый вопрос
о времени ручной приёмки остаётся без ответа; отсутствие ответа не является
командой паузы или подтверждением успешной приёмки.

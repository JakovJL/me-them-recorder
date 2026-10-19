# Ghost: имя MeThem.exe и совместимость старых запусков

Covers: INT-011, APP-010.

Владелец 2026-10-19 выбрал `MeThem.exe`. Изменение подготовлено локально в
alpha.338. Основной EXE, InternalName/OriginalFilename, installer shortcut/run
и uninstall icon используют новое имя. Стабильные installation/data roots,
AppId, AppUserModelID/single-instance, Setup asset prefix и MCP helper
сохраняют существующие пути обновления и регистрации внешних клиентов.

## Реализация

Сборка создаёт `MeThem.exe` и byte-identical совместимую копию
`MeThemRecorder.exe`. Вход последней запускает соседний `MeThem.exe` и
завершается до импорта GUI, settings или credentials. Передаются исходные
аргументы, рабочая директория и окружение. Обычный запуск через старый ярлык
не оставляет второй GUI-процесс.

В специальном build-only режиме `--release-smoke-test` совместимый запуск
ожидает результат дочернего процесса и возвращает его код. Ожидание ограничено
285 с, ниже внешнего предела 300 с; при timeout завершается только созданный
дочерний процесс. Это позволяет штатной сборке проверять оба имени в bundle
и после установки. Удаление проверяет отсутствие обоих файлов.

Installer preparation обрабатывает оба имени процесса; `RELEASESMOKE`
выходит до этих действий. Кэш WebView2 возле exe удаляется при деинсталляции
для обоих исторических имён. Текущий профиль WebView2 живёт в data root.
Frozen MCP registration проверена для обоих имён GUI и ведёт на прежний
`MeThemRecorder-mcp.exe`, поэтому существующие клиентские конфигурации
не требуют автоматической перезаписи.

Дополнительно исправлен BUG-024: `requirements-build.txt` существовал только
локально и попадал под `*.txt` ignore. В Git добавлены исключение и исходные
pins PyInstaller 6.21.0 / hooks-contrib 2026.6. Это устраняет отсутствующий
обязательный input канонического preflight в чистой рабочей копии.

## Проверки

| Проверка | Подтверждение |
| --- | --- |
| Source tests | 77 passed: launcher, release tooling, MCP registration, storage, single-instance и updater; 1684 Python tests collected |
| Реальный Windows PE | PyInstaller 6.21.0 собрал windowed диагностический `MeThem.exe` с копией настоящего `app.py`; SHA-256 исходного snapshot совпал с текущим entry |
| Версионный ресурс | Actual PE: OriginalFilename `MeThem.exe`, InternalName `MeThem`, ProductName/FileDescription `Me/Them`, ProductVersion alpha.338 |
| Прямой запуск | Реальный process image `MeThem.exe`; argv, cwd и profile override совпали |
| Старое имя | Родитель legacy завершился, работающий дочерний image — `MeThem.exe`; переданы пустой аргумент, кавычки, trailing backslash, пробелы и Unicode |
| Код ошибки | `--release-smoke-test` через старое имя вернул настоящий child exit 17 |
| Inno Setup 7 | Настоящий `packaging/installer.iss` с диагностическим payload успешно скомпилирован, 3,969 с |
| Install/uninstall | В отдельном каталоге и `RELEASESMOKE` AppId установлены оба PE; неактивный старый placeholder заменён; оба запуска прошли; оба PE и smoke registration удалены |
| Профиль | Синтетический внешний settings sentinel сохранён; нормальная installer registration совпала до/после |
| PowerShell | `build_release.ps1` разобран native parser без ошибок |
| Реальный source entry | После коммита `4a5fa22` настоящий `app.py` запущен как `__main__`: logger/proxy/storage/credentials/host прошли обычный startup, production Ghost загрузился без записи |

При проверке настоящего entry `runpy` запрещал импорты logger/storage/
credentials/gui.host: legacy guard завершился раньше них. Timeout-регрессия
проверяет ожидание/kill именно принадлежащего launcher дочернего процесса.
Список провайдеров/моделей, frontend и capture pipeline не менялись.

Первая попытка минимального frozen probe не включила `__future__`, потому что
`app.py` был добавлен как data и загружался динамически. Диагностика показала
ModuleNotFoundError; для probe добавлен hidden import. Это не изменение
продукта: основной PyInstaller spec анализирует `app.py` как entry script.
Финальные frozen/installer результаты — `passed=true`.

OpenCode/DeepSeek подготовил шесть packaging/test файлов в отдельном worktree;
Codex проверил и интегрировал diff, реализовал ранний forwarding entry и провёл
независимые проверки. Отдельное read-only ревью прочитало diff/исходники, но
не успело выдать ответ за 240 с. После подтверждения завершения CLI та же
сессия получила команду финализировать уже прочитанное без новых tool calls;
нормальный final `stop` вернул LGTM. Повторного полного review не было.

Условные вопросы ревью проверены Codex: MCP helper нигде в `mcp/` не выводится
из stem GUI exe; pin-файл прочитан отдельно и совпадает с установленными
PyInstaller/hooks. Forwarder без обязательного соседнего `MeThem.exe` честно
отказывает; новый bundle содержит оба файла. Прежний onedir PE тоже требовал
свой `_internal`, поэтому одиночный exe не является поддержанным portable
форматом. Последняя entry-path регрессия добавлена после snapshot ревью и
независимо прошла в 77-test наборе.

Отдельный source-entry smoke использовал пустой профиль, пустой legacy root
и настоящее чтение Settings из этого профиля; `host.load` и `app.main` не
подменялись. Наблюдались `Ready to record`, Interview mode, фактический
affinity `0x11`, скрытый tray и выключенный click-through. `RecordingSession`
не создан, output/recordings пусты, CV пустой, файл credentials отсутствует.
При закрытии восстановлен affinity 0 и очищен оригинальный native snapshot.
Это проверяет обычный source startup после добавления legacy guard, отдельно
от frozen forwarding probe; физический live Call по-прежнему не запускался.

## Граница доказательства

Это диагностический PE с настоящим forwarding entry и минимальным payload,
а не полный frozen GUI/audio/cloud bundle. Изолированный Setup подтверждает
компиляцию installer, файловые имена, замену старого пути, установку,
запуск и удаление этого payload. Его smoke path не выполняет остановку
реальных пользовательских процессов и не создаёт Start-menu/Desktop icons.
Полная каноническая сборка, её smoke, публикация и live Call/conferencing
acceptance остаются отдельными действиями; релиз не создавался.
Удаление созданного диагностического Setup после проверки было отклонено
автоматической проверкой инструмента (`blocked by policy`), поэтому файл
остаётся в тестовом TEMP-каталоге. Он содержит минимальный diagnostic payload;
это не полная сборка приложения. SHA-256 фиксируется отдельно с логами.

Артефакты: `%TEMP%/ghost-name-smoke-20261019/` — `freeze.log`,
`version-info.txt`, `pe-version.json`, `source/app_entry.py`, `verify.py`,
`result.json`, `inno-compile.log`, `install.py`, `installer-result.json`,
`install.log`, `uninstall.log`. Данные только синтетические; микрофон,
loopback, провайдеры и профиль владельца не запускались/не переносились.
Source-entry артефакты: `%TEMP%/ghost-app-entry-check-20261019/run.py` и
`result.json`; финальный `passed=true`, версия alpha.338.

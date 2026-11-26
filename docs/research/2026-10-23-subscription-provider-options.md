# Подписка Codex / Claude как провайдер анализа

Дата: 2026-10-23. Статус: исследование; код приложения не менялся.

## Вопрос

Можно ли использовать подписку (ChatGPT/Codex или Claude) как провайдер для
summary, Q&A и ответов Interview Ghost вместо оплаты по API-ключу?

## Короткий ответ

- **Для релиза — нет по Claude.** Anthropic прямо запрещает сторонним
  разработчикам пускать запросы своих продуктов через учётные данные подписок
  Free/Pro/Max. Haiku в продукте = API-ключ (Console или OpenRouter).
- **Для Codex — серая зона.** OpenAI рекомендует API-ключи для автоматизации.
  Вход через ChatGPT для скриптов описан как продвинутый путь для доверенных
  личных раннеров; про сторонние приложения официального текста я не нашёл.
  Технически `codex exec` работает с вашим уже сохранённым входом.
- **Рабочий путь уже сейчас — API-ключи** (оплата по токенам). Для Haiku и GPT
  это Anthropic API, OpenAI API или OpenRouter (провайдер уже в приложении).

## Что уже есть в приложении

- Бэкенд принимает четыре провайдера: `config.py:258`
  `ANALYSIS_PROVIDERS = ("openrouter", "groq", "cerebras", "custom")`.
  Проверка выбора: `gui/webapi/analysis.py:173`.
- Диспетчер запуска анализа: `gui/webapi/analysis.py:1045-1092` (custom → Custom
  API, groq, cerebras; всё остальное уходит в OpenRouter).
- Ghost выбирает провайдера только из этих четырёх:
  `frontend/src/components/GhostSettings.svelte:51-53`.
- **Недоделка в UI:** меню «ИИ-модели» показывает семь строк
  (`frontend/src/lib/analysis-providers.js:4-12`): OpenRouter, Groq, Cerebras,
  **OpenAI**, **DeepSeek API**, **Ollama**, Custom API. Панели есть только у
  OpenRouter, Groq, Cerebras и Custom (`SettingsAiSection.svelte`, ветки
  `p.key` на строках 694, 854, 908, 976). Строки OpenAI, DeepSeek и Ollama
  открываются пустыми, а бэкенд их отклоняет.
- Custom API (`analysis/custom_api.py`) — любой OpenAI-совместимый endpoint с
  ключом и профилями (`settings.py:78-86`). OpenAI API и Ollama по протоколу
  должны подходить через него. Это не проверено запуском.
- Ядро анализа ждёт OpenAI-совместимый транспорт с SSE-стримом
  (`analysis/core.py:1-6`). Провайдер на основе CLI потребует отдельного
  адаптера, который отдаёт ту же форму ответа и дельты.

## Что проверено на этой машине

- `codex` 0.162.0 установлен (`%USERPROFILE%\AppData\Local\Programs\OpenAI\Codex\bin\codex.exe`).
- `codex login status` → `Logged in using ChatGPT`. То есть вход по подписке
  уже сохранён локально. Какой у вас план и какие лимиты, из этого не видно.
- `claude` установлен (WinGet, Anthropic.ClaudeCode). Состояние входа не
  проверял.
- Живых запросов к моделям не делал: они тратят лимит подписки. Задержку и
  качество `codex exec` не замерял.

## Что написано в официальных источниках

**Anthropic** ([legal and compliance](https://code.claude.com/docs/en/legal-and-compliance)):

- «Developers building products or services that interact with Claude's
  capabilities, including those using the Agent SDK, should use API key
  authentication …»
- «Anthropic does not permit third-party developers to offer Claude.ai login
  into their own applications, or to route requests through Free, Pro, or Max
  plan credentials on behalf of their users.»
- «developers may not collect, store, or intermediate Claude.ai credentials or
  session tokens».
- «Anthropic reserves the right to take measures to enforce these restrictions
  and may do so without prior notice.»
- Разрешено: конечный пользователь входит в **неизменённый** Claude Code своей
  подпиской. Это не то же самое, что приложение, которое гоняет запросы через
  чужую подписку.

**OpenAI** ([authentication](https://learn.chatgpt.com/docs/auth), [non-interactive mode](https://learn.chatgpt.com/docs/non-interactive-mode)):

- «API keys are still the recommended default for automation.»
- «Use API key authentication for programmatic Codex CLI workflows, such as CI/CD jobs.»
- Вход ChatGPT для автоматизации: «Use this path only if you specifically need
  to run as your Codex account»; токены «intended for trusted scripts,
  schedulers, and private CI runners»; «Do not use this workflow for public or
  open-source repositories»; «Don’t expose Codex execution in untrusted or public
  environments».
- Оплата: «ChatGPT sign-in draws on your subscription. API-key use is billed at
  regular API pricing rather than against the credits your ChatGPT plan
  includes.»
- `codex exec`: по умолчанию статус в stderr, в stdout только финальный ответ;
  `--json` даёт JSON Lines событий; `-o` пишет ответ в файл; песочница по
  умолчанию read-only; запуск внутри git-репозитория, либо
  `--skip-git-repo-check`.
- Про сторонние приложения с логином ChatGPT в документах не сказано.
- Вторичные источники (не официальные): в новостях и гайдах
  ([AlternativeTo](https://alternativeto.net/news/2026/2/anthropic-officially-bans-using-subscription-authentication-for-third-party-claude-use))
  описан запрет subscription OAuth в сторонних инструментах. Формулировка шире
  официального текста, поэтому опираюсь на сам документ Anthropic.

## Варианты

| Вариант | Как работает | Политика | Для Ghost | Вердикт |
|---|---|---|---|---|
| A. API-ключ (Anthropic, OpenAI, OpenRouter) | HTTP, оплата по токенам | Прямо разрешено | Подходит: SSE-стрим по HTTP | **Основной путь** |
| B. `codex exec` с вашим входом ChatGPT | Подпроцесс на каждый запрос, лимиты подписки | OpenAI рекомендует ключи; вход для автоматизации — продвинутый путь; для публичного приложения не подходит | Вероятно медленно (старт процесса, не замерено); стрим по событиям `--json` — гранулярность не описана | Личный эксперимент; не для релиза |
| C. Подписка Claude через `claude -p` | Подпроцесс, вход Claude Code | Запрещено продуктам (см. выше), может быть применено без предупреждения | — | Не делать |
| D. Читать `~/.codex/auth.json` и звать ChatGPT напрямую | Токены из файла | Документ OpenAI: файл «like a password»; прямого API по подписке нет | — | Не делать |
| E. Ollama через Custom API | Локальный OpenAI-совместимый `/v1` | Без ограничений | Подходит по протоколу, не проверено | Вариант на время; строка Ollama в UI пустая |

## Что потребуется для варианта B (если всё же делать)

- Новый транспорт `analysis/codex_cli.py`: запуск `codex exec --json
  --sandbox read-only --skip-git-repo-check` с промптом через stdin, разбор
  JSON Lines, сборка формы ответа, которую ждёт `analysis/core.py`, отмена
  через завершение процесса, таймауты, перевод ошибок входа и лимитов.
- Проводка по образцу Cerebras: около двадцати файлов кода, тесты и 15
  локалей.
- Изоляция от вашей конфигурации Codex: `~/.codex/config.toml`, AGENTS.md и
  MCP-серверы могут менять ответ. Нужен отдельный `CODEX_HOME` или оверрайды
  `-c`.
- Приложение не должно читать `auth.json`: вызывает только CLI.
- Лимиты подписки на длинные встречи (сотни вызовов на chunk) не оценены.

## Не проверено

- Официальный текст OpenAI Terms / Usage Policy про сторонние приложения,
  которые вызывают Codex CLI по входу ChatGPT.
- Задержка и гранулярность стрима `codex exec --json` на этой машине.
- План подписки, лимиты и доступность Haiku 5.5 в каталоге OpenRouter.
- Работает ли строка Custom API с OpenAI API на практике.

## Рекомендация

1. Для релиза опираться на API-ключи. Для Haiku: API Anthropic (новый адаптер)
   или OpenRouter (уже есть). Для GPT: OpenAI API через Custom (проверить).
2. Строки OpenAI, DeepSeek и Ollama в меню «ИИ-модели» либо дописать, либо
   убрать. Сейчас они пустые: это недоделка, которую стоит закрыть отдельно.
3. Если нужна именно подписка Codex, сначала короткий эксперимент с
   `codex exec` вне приложения: замер задержки и качества на одном вопросе.
   Он тратит лимит подписки, поэтому делать его стоит с вашего разрешения.
4. Если Haiku по подписке важен, спросить Anthropic напрямую (ссылка «contact
   sales» в legal-странице).

## Источники

- [Anthropic: Legal and compliance (Claude Code)](https://code.claude.com/docs/en/legal-and-compliance)
- [OpenAI: Authentication (Codex)](https://learn.chatgpt.com/docs/auth)
- [OpenAI: Non-interactive mode (Codex)](https://learn.chatgpt.com/docs/non-interactive-mode)
- [AlternativeTo: Anthropic bans subscription auth for third-party use (вторичный источник)](https://alternativeto.net/news/2026/2/anthropic-officially-bans-using-subscription-authentication-for-third-party-claude-use)

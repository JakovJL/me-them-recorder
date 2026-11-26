# Подготовка к интервью: проверка новых промптов и что упростить — 2026-11-10

Статус: анализ завершён. В α.385 реализованы предложения 1–4 раздела
«В программе» (кнопка проверки, готовый формат `by-question`, раздел «Стиль
ответа» убран, переключатель про опыт). Предложение 6 (резерв для Full) не сделано;
предложение 5 (база знаний без ручного индекса) ждёт решения владельца.
Таблица и выводы ниже описывают состояние до α.385.
Запрос владельца: подготовка должна настраиваться проще; промпты в подготовке
недавно переписаны и не проверены; ответы должны быть полными, попадать в
вопрос, звучать от первого лица и иметь структуру, а не идти сплошным текстом.
Связанные требования: INT-002, INT-009, INT-015.

## Что проверено

Использован закрытый набор из интервью (`recording-A029`, 19 вопросов,
α.384). Те же вопросы с тем же разговором и теми же файлами базы знаний
отправлены заново с другой подготовкой, по цепочке, как в живой сессии
(каждый вопрос видит подсказки этого же варианта на прошлые вопросы).

В публичной версии варианты настроек обозначены A/B/C, имена файлов базы
знаний заменены примерами, а личные инструкции и реплики пересказаны.
Измерения относятся к исходной проверке и не выдаются за новые прогоны.

| Вариант | Что это |
|---|---|
| Вариант A | Исходные ответы: готовый формат «Разговорные пункты», пользовательский стиль и дополнительные ограничения |
| Вариант B | Пользовательский формат, стиль STAR и конфликтующая с системным запретом политика неподтверждённого опыта |
| Вариант C | Предложенные общие тексты ниже, стиль пустой, согласованное правило про пробелы в опыте |

Отправлено 124 запроса: 86 Quick на Cerebras (qwen-3.8-27b) и 38 Full на
OpenRouter (DeepSeek v4.1 flash, $0,15). Полные ответы и исходная подготовка
хранятся в локальных материалах проверки и не публикуются.

## Результат в цифрах

| Что измерено | Вариант A | Вариант B | Вариант C |
|---|---|---|---|
| Длина Quick, слов (медиана; от и до) | 89; 70–93 | 113; 37–207 | 69; 28–80 |
| Quick одним куском из 4+ предложений | 0 из 19 | 18 из 19 (до 16 предложений подряд) | 1 из 19 |
| Quick с выделенными словами | 18 из 19 | 0 из 19 | 19 из 19 |
| Quick со списком | 19 из 19 (всегда 2–4 пункта) | 0 из 19 | 14 из 19 |
| Quick начинается с «I don't have…» | 3 | 2 | 0 |
| Full начинается с «For example,» | 18 из 18 | 17 из 17 | 0 из 17 |
| Full повторяет уже рассказанную историю | 2 | 1 | 0 |
| Понят ли вопрос | 19 из 19 | 19 из 19 | 19 из 19 |

## Выводы

1. **Новый формат даёт сплошной текст.** В варианте B 18 из 19
   ответов Quick — один абзац без выделений и списков, до 207 слов. Причина в
   самих текстах формата, а не в стиле: с прежними стилем и правилами выходит
   то же самое (6 из 6). В «Общих правилах» пропали абзацы про выделение
   ключевых слов и про живую речь, в «Quick: начало ответа» пропало
   ограничение числа слов и осталось необязательное указание на абзацы или
   списки. Модель выбирает абзац, а упрощение языка дробит его на короткие
   рубленые фразы. Quick к тому же рассказывает историю сам, и Full остаётся
   либо искать вторую историю, либо повторяться.
2. **Стиль STAR действует на все вопросы.** Он выбран один на всё интервью, а
   вопросы разные. К техническим ответам дописывается мораль («This taught me
   to…», «I learned to check…»). Шаблоны стиля описывают типы вопросов
   («Техническое», «STAR», «HR»), но выбрать можно только один.
3. **Конфликт локальной политики опыта с системной не разрешается.** В неизменяемой части
   запроса запрет на выдуманный опыт повторён в четырёх местах, и он сильнее
   локального правила: на вопросы об инструментах вне подготовки модель снова
   начинает с отрицания личного примера. Согласованное правило, допускающее
   описание подхода без приписывания опыта, дало 0 таких начал из 19.
4. **Готовый формат варианта A был однообразным.** Даже простой вопрос получал
   около 90 слов, фразу-связку и три пункта. 18 продолжений из 18 начинались
   с одного шаблонного перехода. Один сюжет использован три раза, в том числе
   на вопрос другой категории.
5. **Вопрос понимается правильно**, включая сильно искажённую распознаванием
   речь. Проверенные названия инструментов в ответах присутствовали в замороженном
   разговоре. При такой проверке важно учитывать весь снимок, а не только CV.
6. **Часть готовых ответов не подключена к базе знаний.** В `index.md`
   перечислены три файла (условные `background.md`, `projects.md`, `process.md`). Файл `technical-notes.md`
   (17 234 символа, больше лимита 15 000, на русском) в индекс не попал. В нём
   есть готовые ответы про deep links, различия Android и iOS, сессии
   BrowserStack, параллельный запуск. В исходной проверке один вопрос получил
   отрицание примера при наличии материала вне индекса, а другой — ни одного
   файла базы знаний. Исходные реплики не воспроизводятся.
7. **Скорость.** В исходной сессии первый текст Quick появлялся через 3,6 с
   после нажатия (медиана), худший случай 6,9 с. Уровень размышления Quick
   стоит «высокий»: модель тратит 2–7 тысяч скрытых токенов на ответ в 90 слов.
   В одном повторном запросе она исчерпала лимит вывода и ответа не дала.
   На «среднем» первый текст приходит через 1,3 с (худший 2,3 с), структура
   сохраняется, но фразы длиннее заданного ограничения. На «низком» — 1,0 с,
   но формат соблюдается хуже и один вопрос из 19 понят неточно:
   контекст прошлого проекта был принят за текущий. Full в повторной проверке занимал от 1
   до 22 с; резервный провайдер для Full не задан.

## Что предлагаю

### Сейчас, без изменений в программе

1. В разделе «Quick и Full» вставить тексты из раздела «Готовые тексты» в
   свой формат (или в его копию): «Общие правила», «Quick: начало ответа»,
   «Full: что добавить после Quick».
2. «Стиль ответа» очистить: про структуру и длину всё сказано в формате.
3. «Личные правила» заменить текстом из раздела «Готовые тексты».
4. Файл `technical-notes.md` разделить на две части до 15 000 символов
   и добавить в `index.md`. Лучше перевести на английский: русский текст на
   Cerebras считается вдвое тяжелее.
5. Уровень размышления Quick попробовать «средний» на тренировке.

### В программе, по убыванию пользы

1. **Кнопка «Проверить подготовку».** Отправляет 3–5 пробных вопросов (простой,
   про опыт, технический, про инструмент, которого нет в CV) с текущим
   черновиком подготовки и показывает ответы Quick и Full прямо в окне. Именно
   этого не хватило сейчас: формат переписан, а увидеть результат можно было
   только на интервью.
2. **Предложенный формат сделать готовым форматом** и основным, если владелец
   согласится после тренировки.
3. **Один раздел «Как отвечать» вместо трёх.** Сейчас на звучание ответа
   влияют четыре места: «Стиль ответа», «Quick и Full», «Личные правила»,
   «Язык» (уровень английского), и они спорят между собой. Предложение: убрать
   раздел «Стиль ответа» и его шаблоны, оставить формат (текст по-прежнему весь
   на экране) и одно поле «Личные правила».
4. **Переключатель «Если опыта нет в подготовке».** Два положения: «сказать,
   как делаю или сделал бы» (проверено, работает) и «отвечать как о своём
   опыте». Второе требует ослабить неизменяемые запреты в запросе; риск —
   уточняющий вопрос по выдуманной детали.
5. **База знаний без ручного индекса.** Если в папке нет `index.md`, брать все
   `.md` и `.txt` из неё, описанием считать заголовки. Файл больше лимита не
   отбрасывать, а делить по заголовкам `##`/`###` и подгружать нужные разделы.
6. **Резерв для Full** и подсказка в подготовке, если он не задан.

## Как это устроено у других

- Final Round AI: резюме файлом и текст вакансии, больше ничего; ответы в виде
  структурированных тезисов.
- Parakeet AI: резюме и одно поле «Instructions».
- cheating-daddy (открытый код): одно поле «контекст» и выбор профиля; ответ
  1–3 предложения, ключевое выделено, только слова для произнесения.
- Natively (открытый код): резюме, вакансия, заметки до 8 000 символов, файлы
  PDF/DOCX/TXT подключаются без индекса; готовые формы ответа (коротко,
  разговорно, списком); кнопки «сократить» и «что ответить».

Общее: файлы просто добавляются, инструкция одна, форма ответа выбирается из
короткого списка. Тексты промптов пользователю не показывают; здесь владелец
решил иначе (α.384), и это решение сохраняется.

Источники: [unite.ai, обзор Final Round AI](https://www.unite.ai/final-round-ai-review),
[ophyai.com, Cluely и Parakeet](https://ophyai.com/blog/career-advice/cluely-vs-parakeet-ai),
[cheating-daddy, prompts.js](https://github.com/sohzm/cheating-daddy/blob/master/src/utils/prompts.js),
[Natively](https://github.com/evinjohnn/natively-cluely-ai-assistant).

## Чего не проверено

- Предложенный формат проверен на одном интервью и одной паре моделей, один
  прогон. В живом разговоре не проверен.
- Две последние правки текстов (ответ не начинается со списка; уточнённое
  правило про инструмент, которого нет в CV) проверены только на 4 вопросах
  Quick, а не на всех 19. Таблица выше посчитана до этих правок.
- Режимы «Продолжает по кнопке» и «Отдельный ответ» не отправлялись.
- Ответы на русском языке не проверялись.
- Подключение файла `08` и автоматический индекс не проверялись, это
  предложения.

## Готовые тексты

Общие правила для Quick и Full:

```text
Sound like a real person talking in an interview, not like a report: first person, calm, direct and confident. Answer the actual question in the first sentence, then give only what supports that answer. Join ideas with natural linking words (because, so, but, after that) and never open with filler such as "Great question". Contractions such as I'm or didn't are fine.
The candidate reads the answer aloud straight from the screen, so every sentence must be sayable as written. A speaker never joins parts of a sentence with a dash (— or –), a semicolon or brackets, so never use them: say an added explanation as its own short sentence, or join it with a spoken word such as and, so, which or for example. Write a range with "to", for example "3 to 5". The "- " that starts a bullet line and a hyphen inside a word are fine.
Lay the text out so the eye finds the next thing to say. Never write one long block: after two or three sentences start a new short paragraph (an empty line between paragraphs) or a bullet. Put the one or two key words of each paragraph or bullet in **bold**, never a whole sentence. No headings, tables, code blocks or HTML; a short method or command name may go in `backticks`. "resolved_question" stays plain text.
Let the shape follow the question. A yes or no, either-or or one-fact question gets one to three sentences and no list. A how, why or what-is question gets the direct answer first and then two to four "- " bullets, each a complete first-person sentence the candidate can say as written. A question about my experience, or a "tell me about a time" question, gets a short story in two or three small paragraphs: the situation, what I did, and the result. Bullets continue the sentence before them naturally: do not announce them with a sentence such as "The main parts are these.", and do not reuse an opening that an earlier suggestion already used. The answer never starts with a bullet.
Put the spoken reply in "answer" and only genuinely optional extra material in "details", unless the tier rules below assign the parts differently.

Spoken form check, over every preference above: the candidate reads the answer aloud, so no dash (— or –), semicolon or brackets join parts of a sentence anywhere in it, even where the preparation above is written that way, and no bullet is a label with a colon. No block of text is longer than three sentences. A simple question has a short answer without a list.
```

Quick: начало ответа:

```text
This is the QUICK tier and a FULL continuation will follow it: give the core answer the candidate starts saying within seconds, complete in its own right. It is usually 40 to 80 words, and a simple question needs less. Follow the shape rules above. Use a concrete fact from the preparation only when it is about the question's subject. Leave the longer example or story to the continuation, except when the question itself asks for a case or a story: then give its short version here. Leave "details" empty.
```

Full: что добавить после Quick:

```text
This is the FULL tier and the candidate is already saying the <quick_draft>, the core answer to this question. Do not answer the question again and do not summarize the quick draft. "story": what the candidate says next, 3 to 6 first-person sentences (about 60 to 100 words) in one or two short paragraphs without bullets, with the key action and the result in **bold**. Choose what adds most to this answer: a concrete case from the preparation about the same subject as the question that neither the quick draft nor an earlier suggestion has used, or, for a technical question, the reasoning or a small practical illustration of the question's own subject. A case that only shares a general theme does not fit. Open it the way a speaker moves on, with words that fit this content, and do not begin every continuation with "For example,". Never retell a case from an earlier suggestion. Every sentence must add something new. Leave "story" empty when the quick draft already answers a simple, organizational or repeat question, or when the quick draft already tells the story.
```

Для режима «Отдельный ответ» (сейчас не используется). Quick: короткий ответ целиком:

```text
This is the QUICK tier: give the core answer the candidate starts saying within seconds, complete in its own right. It is usually 40 to 80 words, and a simple question needs less. Follow the shape rules above. Use a concrete fact from the preparation only when it is about the question's subject. Leave "details" empty.
```

Full: полный ответ на вопрос:

```text
This is the FULL tier: give the complete spoken answer the candidate can keep speaking as "answer", usually 120 to 180 words, and less for a simple question. Follow the shape rules above, then add one concrete case from the preparation about the question's own subject, or for a technical question the reasoning or a small practical illustration, as one or two short paragraphs. Put one or two extra facts the candidate can add if asked more in "details" as statements, never as questions.
```

Пример дополнительных правил для подготовки, не экспорт личного профиля:

```text
Base the answers on my CV and my knowledge files.
When the question asks whether I used a tool or practice that my CV and files do not mention, do not deny it and do not claim it. Never open with "I don't have experience with ..." or "I don't have an example". Start with the closest thing I really do in that area, then say plainly how I use or would use the thing asked about on my current project.
Keep technical terms, tool names and code in English.
```

## Как повторить

`scratch/interview-prep-analysis-2026-11-10/` (в git не входит): `run.py`
отправляет вопросы (`run ВАРИАНТ`), `variants.py` задаёт варианты подготовки,
`analyze.py` считает таблицу. Отправка — только с согласия владельца.

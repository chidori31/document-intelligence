# Document Intelligence

[English quick start](README.en.md) · [Пример отчёта](examples/report.md) · [Архитектура](docs/ENGINEERING.md) · [Проверки](https://github.com/chidori31/document-intelligence/actions/workflows/check.yml)

**В договоре указано 10 рабочих дней, в приложении — 15. Где именно?**
Document Intelligence находит сроки в русскоязычных документах и показывает
место каждого совпадения. Поиск работает локально на SQLite FTS5. Результаты
ограничены выбранной организацией. Для сканов можно подключить Tesseract.

**[Сравнить договор с приложением](https://chidori31.github.io/chidori31/ru/documents/#terms-conflict).** В договоре на поставку отведено 10 рабочих дней, в приложении указано 15. [Если числа совпали](https://chidori31.github.io/chidori31/ru/documents/#terms-ambiguous), но в приложении пропало слово «рабочих», потребуется ручная проверка. В браузере показаны готовые результаты на учебных документах. Загружать свои файлы не нужно.

## Попробовать на двух файлах

Из корня репозитория запустите команды в терминале с UTF-8. Для примера
достаточно Python 3.13 со встроенным SQLite FTS5. Оба файла синтетические.
Для отдельной проверки в памяти можно выполнить `python search.py`.

```sh
python cli.py --db demo.db --org demo index examples/contract.txt --document-id contract
python cli.py --db demo.db --org demo index examples/annex.txt --document-id annex
python cli.py --db demo.db --org demo compare --format markdown
```

В [отчёте](examples/report.md) статус `conflict`. Сверьте
[строку 3 договора](examples/contract.txt#L3) и [строку 2 приложения](examples/annex.txt#L2).

## Отчёт для печати

[![Договор и приложение в одном отчёте. В строке 3 договора указано 10 рабочих дней, в строке 2 приложения — 15.](docs/report.png)](https://github.com/chidori31/document-intelligence/raw/refs/heads/release/document-intelligence/examples/report.html)

[Скачать учебный HTML](https://github.com/chidori31/document-intelligence/raw/refs/heads/release/document-intelligence/examples/report.html) · [Исходный файл](examples/report.html)

После индексации двух документов создайте такой же отчёт.

```sh
python cli.py --db demo.db --org demo compare --document-id contract --document-id annex --format html --output terms.html
```

Откройте `terms.html` в браузере. В двух карточках выделены разные сроки,
а начало отсчёта у них общее. Нажмите на номер позиции, чтобы выделить карточку.
Для печати используйте меню браузера. Файл работает без сети и JavaScript.

`--output` создаёт новый файл UTF-8 и отказывается перезаписывать существующий.
Если файл не удалось создать, код выхода равен `1`. Без этого аргумента результат
выводится в терминал. Правила одинаковы для HTML, Markdown и JSON.

## Как выбрать документы для сравнения

В [новой редакции приложения](examples/revised-annex.txt#L3) указано 10 рабочих дней.
Добавьте её под отдельным идентификатором, чтобы обе редакции остались в коллекции.

```sh
python cli.py --db demo.db --org demo index examples/revised-annex.txt --document-id revised
python cli.py --db demo.db --org demo compare --document-id contract --document-id revised --format markdown --require-consistent
```

Для выбранной пары результат `consistent`. Без фильтра по-прежнему получится
`conflict` из-за 15 дней в исходном приложении. Укажите `--document-id` по одному
разу для каждого документа. Нужны хотя бы два разных идентификатора.
Сравниваются текущие версии в пределах выбранной коллекции.

Если хотя бы один выбранный документ отсутствует или в нём не найден срок,
результат будет `insufficient_evidence`. Например, замените `revised` на `absent`.
В отчёте будет указан один найденный срок из двух, а команда завершится с кодом `3`.

Для работы с историей можно загрузить новую редакцию под прежним идентификатором
`annex`. Команда `python cli.py --db demo.db --org demo history --document-id annex`
покажет обе версии.

| Статус | Как читать результат |
| --- | --- |
| `consistent` | Распознанные сроки совпадают по правилам сравнения. |
| `conflict` | Различаются число дней, явные типы дней или условия начала отсчёта. |
| `ambiguous` | Для однозначного сравнения нужны уточнения, например о типе дней. |
| `insufficient_evidence` | Не хватает документов со сроком, часть выбранных источников не дала результата или сработала проверка недоверенного текста. |

Для скриптов `compare` по умолчанию печатает JSON. Флаг `--require-consistent`
возвращает код `3` после вывода отчёта для всех статусов, кроме `consistent`.
Он работает со всеми форматами. Совпадение распознанных условий
не гарантирует, что парсер нашёл все формулировки в документе.

CLI рассчитан на локального оператора с доступом ко всей базе. `--org`
выбирает данные для анализа. Права доступа проверяет HTTP API. JSON может
содержать фрагменты исходного текста. Markdown и HTML содержат идентификаторы,
сроки и условия. Проверяйте содержимое перед публикацией отчётов и логов CI.

## Форматы и HTTP API

Для PDF, DOCX, XLSX и API установите зависимости в виртуальном окружении
командой `python -m pip install -r requirements.txt`. Повторный импорт с тем
же `--document-id` атомарно заменяет фрагменты в выбранной организации.
Если скан без OCR не дал текста, предыдущая версия останется доступной.

Локальный HTTP API возвращает сравнение только для организации, связанной
с bearer-токеном. Настройте `DOCUMENT_DB` на созданную SQLite-базу и
`DOCUMENT_TOKENS` на JSON-объект «случайный токен → идентификатор организации».
Храните токены вне Git. Запустите сервер локально.

```powershell
python -m uvicorn api:configured_app --factory --host 127.0.0.1
```

Метод `GET /delivery-terms` принимает `Authorization: Bearer …`. Параметры
запроса, включая идентификатор чужой организации, отклоняются. По умолчанию
импорт через API отключён. См. [настройку записи и веб-интерфейса](#веб-интерфейс).

## OCR сканов и отдельная оценка

На страницах PDF без текстового слоя импорт может вызвать локальный Tesseract,
сохраняя исходный номер страницы. Документ расходует OCR только на сканы.
Максимум 20 сканированных страниц за импорт и 30 секунд на распознавание страницы.

```powershell
docker build -f Dockerfile.ocr -t document-intelligence-ocr:lab .
python cli.py --db lab.db --org demo index scan.pdf --document-id scan --ocr docker
python evaluate_holdout.py
```

Контейнер распознаёт изображение через stdin с отключённой сетью. Для установленного
Tesseract используйте `--ocr native`. Языки по умолчанию `rus+eng`, настройка
`--ocr-languages`. Отдельный набор использует другой синтетический корпус и
полный текст 16 вопросов. Он подготовлен отдельно от настройки поиска, без
независимой экспертной разметки.

Проверка с реальным OCR, Docker и синтетическими русскоязычными сканами:

```powershell
$env:RUN_OCR_DOCKER = '1'
python -m unittest -v
```

Тест использует Arial на Windows. Если шрифт находится вне системного поиска,
укажите `OCR_TEST_FONT` с путём к TTF, содержащему кириллицу.

### Сравнение BM25, embeddings и RRF

Сравнение использует полный текст 16 вопросов из `evaluate_holdout.py`, по пять
результатов на метод. BM25 работает в SQLite FTS5. Dense использует косинусную
близость между эмбеддингами запроса и фрагмента. RRF объединяет первые пять
результатов обоих методов с фиксированным k=60.

Для воспроизведения установите `requirements-ranking.txt`. Сохраните
`onnx/model_quantized.onnx` как `model.onnx` и `tokenizer.json` в отдельную папку
из ревизии [761b726](https://huggingface.co/Xenova/multilingual-e5-small/tree/761b726).
SHA-256 ONNX: `f80102d3f2a1229f387d3c81909990d8945513e347b0eab049f7de3c6f98c193`.

```powershell
python compare_rankings.py --e5-model-dir ../e5-holdout-model
```

Эмбеддинги рассчитываются локально на CPU. Отчёт разделяет время расчёта общего
пакета эмбеддингов и время ранжирования. Пустая выдача на отрицательном вопросе
измеряется отдельно. Dense и RRF здесь не используют порог отказа; наличие
кандидатов не следует считать фактическим ответом на вопрос.

Флаг `--calibrate` проверяет порог на максимальной dense-оценке отрицательного
вопроса из набора разработки, затем применяет его к неизменному holdout.
Это отдельный эксперимент. Конфигурация рабочего API не меняется.

Импорт принимает TXT в UTF-8 с локаторами `line:N`. Для PNG, JPG и JPEG
укажите `--ocr native` или `--ocr docker`. Текст отдельного изображения
получает локатор `image:1`. При испытании PNG и JPEG сравниваются как два
разных документа, сохраняя свой идентификатор и результат OCR.

## История документа

При импорте DOCX строки таблиц индексируются вместе с абзацами. Ссылка вида
`Поставка/table:1/row:2` указывает раздел, таблицу и строку. Сравнение сроков
распознаёт значение, вынесенное в соседнюю ячейку.

Повторная индексация того же `--document-id` в той же организации создаёт
следующую версию при изменении извлечённых фрагментов. Повторный импорт тех же
фрагментов возвращает прежний номер. Поиск и сравнение используют текущую
версию. Разделение идёт по паре из организации и ID документа.

```powershell
python cli.py --db lab.db --org demo history --document-id contract
python cli.py --db lab.db --org demo show-version --document-id contract --version 1
python cli.py --db lab.db --org demo delete --document-id contract
```

Для старого индекса имеющиеся фрагменты считаются версией 1 без известной даты
индексации. Они сохраняются в истории при следующем импорте. Удаление очищает
фрагменты из поиска и историю этого документа. Повторный импорт после удаления
начинается с версии 1. История содержит извлечённый текст и указатели фрагментов.
Резервные копии SQLite управляются отдельно.

## Синтетический корпус поиска

Для структурированных записей доступен маршрут
`GET /projects/{project}/facts/{fact}` с тем же bearer-токеном организации.
Типы фактов — `delivery`, `warranty`, `advance`, `contents`, `insurance` и
`tariff`. Фрагмент начинается с названия проекта, например
«Проект Исток. Аванс: 300 рублей.». Обработчик проверяет до 100 совпадений
по названию и возвращает значение, файл и локатор. Разные значения дают
`conflict`, отсутствие явной записи в поддерживаемом формате даёт
`insufficient_evidence`. Для этого маршрута клиент указывает тип факта явно.

`evaluate_portfolio.py` создаёт 200 документов для 20 проектов, 100
размеченных вопросов и 10 документов во второй организации для проверки
изоляции. Вопросы включают несколько источников для одной коллизии сроков и
20 случаев без ответа в доступной коллекции. Корпус шаблонный и предназначен
для воспроизводимого теста ранжирования и изоляции.

```powershell
python evaluate_portfolio.py --out portfolio-bm25.json
python evaluate_portfolio.py --e5-model-dir path/to/local-e5 --out portfolio-rankings.json
```

Отчёт содержит Recall@5/10, MRR@10, nDCG@10, долю релевантных ссылок,
отказы, время индексации SQLite и задержки поиска. Время подготовки
embeddings измеряется отдельно от ранжирования. Порог отказа обучается
на отрицательных вопросах из прежнего набора разработки и проверяется на
новом корпусе. Отчёт оценивает найденные фрагменты, без генерации ответов.

## Вопросы и сводка платежей

POST /ask принимает JSON `{"question":"Какой аванс по проекту Маяк?"}` и тот же Bearer, что и /delivery-terms. Организация определяется по токену. Для коллекций с проектами укажите название проекта и один из шести видов сведений (поставка, гарантия, аванс, комплект, страховка, тариф). Ответ возвращает файл, позицию и значение. При расхождении значений возвращается conflict. Для отдельных документов без слова «проект» доступен поиск предложений по правилам для аренды, поставки и платежей. Разные цитаты возвращаются со статусом multiple_sources. Статус insufficient_evidence означает отсутствие уверенного совпадения. Склонения названий, неоднозначные вопросы и свободные пересказы требуют ручной проверки.

POST /reports/ledgers принимает `{"files":["jan","feb"]}`. Сначала проиндексируйте через CLI от двух до двадцати разных книг XLSX. На каждом листе первая строка должна содержать A1 «Проект» и B1 «Сумма, RUB». Ниже идут имя и неотрицательная сумма с точностью до двух знаков. Используйте значения без формул, итоговых строк и дублирующихся платежей. Импорт читает сохранённые значения Excel. Сервер суммирует строки в копейках, возвращает строки totals_kopecks и ссылки на ячейки. Отсутствие книги, неправильная шапка или неполная строка прерывают расчёт.

## Проверки

Для проверки примера достаточно команды `python -S -m unittest -v test_cli_report test_print_report`.
Для полного прогона установите зависимости и запустите Docker с Linux-контейнерами.
В PowerShell из корня проекта выполните следующие команды.

```powershell
$env:PYTHONUTF8='1'
docker build -f Dockerfile.ocr -t document-intelligence-ocr:lab .
docker build -f Dockerfile.parser -t document-intelligence-parser:lab .
$env:OCR_TEST_FONT="$env:WINDIR\Fonts\arial.ttf"
python test_questions.py > questions.json
python evaluate_free.py > clauses.json
$env:RUN_OCR_DOCKER='1'
python -m unittest -v
```

В тесте HTTP 100 исходных вопросов проверяют ссылки и статус, 14 дополнительных проверяют также значения. Для четырёх документов без проекта в evaluate_free.py проверяется точность набора ссылок. До добавления правил получили 0/12 совпадений по ответам, после изменения 12/12, отказы 4/4 в обоих случаях. Эти формулировки уже использованы в разработке. Метрики не характеризуют качество на неизвестных документах.

## Веб-интерфейс

Запустите локально `python -m uvicorn api:configured_app --factory --host 127.0.0.1 --port 8191` с настроенными DOCUMENT_DB и DOCUMENT_TOKENS. Откройте корневую страницу и укажите ключ коллекции. В интерфейсе доступны список документов, вопрос, чтение фрагмента, сравнение сроков, отчёт по выбранным книгам и выгрузка JSON. Ключ остаётся в памяти вкладки до выхода.

По умолчанию запись отключена. DOCUMENT_WRITERS задаёт JSON-массив ключей из DOCUMENT_TOKENS с правом импорта. Форма принимает до 20 файлов последовательно. TXT в UTF-8 ограничен 1 МиБ, DOCX, XLSX и PDF ограничены 8 МиБ каждый. Веб-импорт требует образ document-intelligence-parser:lab для всех форматов. Для сканов PDF и изображений PNG/JPEG дополнительно задайте DOCUMENT_OCR=docker. Документы Office ограничены 1024 элементами архива и 16 МиБ суммарного распакованного размера. Индексируется до 10000 фрагментов и 2 млн символов на документ. Не используйте лабораторный сервер для публичного приёма недоверенных файлов. Отдельные квоты пользователей не реализованы.

HTTP POST /documents?format=docx принимает байты одного файла с Bearer. Поддерживаемые значения format — txt (по умолчанию), docx, xlsx, pdf, png, jpg, jpeg. Ошибка извлечения возвращает 422 без записи фрагментов, неизвестный формат 415, превышение лимита тела 413. Каждый успешный импорт получает отдельный идентификатор. Повторный импорт создаст новый документ. В сводке не выбирайте дубли. При частичном отказе браузер показывает проблемные файлы и продолжает обработку остальных.

Одна организация может хранить проектные и общие документы. Название проекта распознаётся по пометке «Проект Маяк.» в начале фрагмента. Запрос с известным именем ограничен этим проектом. Для общего вопроса исключается целый файл со словом «проект», в том числе строки без повторной пометки. Это консервативное правило может пропустить подходящий фрагмент. Вопрос с явным указанием неизвестного проекта не подменяется общей справкой. Поддерживается до 10 последних вопросов во вкладке, повторный выбор выполняет новый запрос. При выходе история очищается. Полноценное разрешение ссылок вида «а по нему?» не поддерживается.

## Изолированный импорт

Из корня проекта соберите образ до запуска тестов и веб-импорта.

```powershell
docker build -f Dockerfile.parser -t document-intelligence-parser:lab .
python cli.py --db lab.db --org example index ./contract.pdf --document-id contract --isolated --ocr docker
```

Контейнер читает байты из stdin. У него нет сетевого интерфейса для внешних соединений, томов хоста, токенов API или БД. Корневая файловая система доступна только для чтения, временная область ограничена 96 МиБ. Используется UID 65534 без дополнительных привилегий, до 512 МиБ памяти, одного CPU и 32 процессов. Тайм-аут 90 секунд на файл. Одновременно работают до двух парсеров на процесс API, ожидание слота ограничено двумя секундами. Ответ до 16 МиБ проверяется перед записью. При недоступности Docker или превышении времени сервер возвращает 503 без перехода к локальному парсеру. Ошибки содержимого возвращают 422. После сбоя Docker проверьте оставшиеся контейнеры командой docker ps -a --filter name=di-parse-.

Для CLI флаг --isolated включает тот же механизм. Без него прежний CLI разбирает доверенные файлы в процессе Python. Опция --ocr docker без --isolated требует отдельный образ document-intelligence-ocr:lab. Для полного прогона OCR-тестов нужны оба образа. Сервис запускается на локальной машине с доступом к Docker. Для публичного сервиса потребуется выделенный раннер с ограниченными правами.

### API disclosure policy

Authenticated API responses mask common email addresses, Russian phone numbers, labelled INN, SNILS and passport numbers, 16-digit card patterns and selected labelled secrets. Sensitive file names, locators and ledger project keys get organization-specific HMAC references. Use the returned references for source and ledger requests. Refresh references after bearer token rotation. Amounts in kopecks remain exact. Invalid request details omit submitted input.

This is pattern matching. Names, addresses, unusual formatting and OCR errors can evade it. Original SQLite records, local CLI output and request logs require separate access controls. No model is invoked by this API. Run python -m unittest test_privacy.

### Per-document read access

Set DOCUMENT_GRANTS to a JSON object mapping configured bearer tokens to lists of exact original indexed file names. Example with dummy tokens only, {"reviewer":["contract.pdf","terms.txt"],"owner":"*"}. The wildcard string permits all documents in the authenticated organization. A missing principal or empty list grants no documents when this setting is present. Omitting the variable preserves organization-wide access. Keep the configuration secret with DOCUMENT_TOKENS. Reload the API after changing grants. Access follows a file name across replacements. An upload also requires DOCUMENT_WRITERS membership and unrestricted access in the organization.

Restricted reads build an in-memory FTS5 index of allowed passages per request. This costs CPU and memory proportional to the allowed corpus. The scope covers the HTTP API, including references and reports. Direct SQLite and CLI access require separate controls. Run python -m unittest test_grants to verify revocation and conflict visibility.

### Restricted index reuse

Each API process retains up to two idle in-memory indexes, keyed by organization, exact file grants and database file identity. Concurrent requests borrow separate SQLite connections. The cache checks main.data_version on the same connection at checkout to detect commits including WAL writes. Close the API lifespan when unloading grants. No response bodies are cached and API responses remain private, no-store. Rebuilding can temporarily exceed two indexes under concurrency.

Run python test_cache.py for the synthetic first-row microbenchmark and python -m unittest test_cache test_grants for isolation, WAL updates and revocation.

### Untrusted passages

The extractive API checks matched evidence for common instruction overrides, role labels and active markup. A flagged passage produces insufficient_evidence with reason untrusted_text. The check runs after access scoping. Authorized source views still show masked original text. This heuristic can miss paraphrases and flag legitimate quotations. Neither source text nor questions are executed. Test with python -m unittest test_trust.

Run python evaluate_paraphrases.py for the paraphrase regression and post-change synthetic cases. The evaluator counts an unflagged instruction as a miss even when the extracted delivery time remains correct. The typed-fact path can disregard a narrowly labelled educational quotation at the end of a passage. This exception does not apply to excerpts, contents or user questions. Treat free text as untrusted downstream.

### Evidence integrity

Delivery comparisons scan matching passages across the authorized corpus. Only the fallback source preview is limited to five rows. Two different explicit values for one typed project fact in the same statement produce a conflict. Run python evaluate_integrity.py to count instruction refusals separately from incorrect extraction. Its synthetic cases exercise one delivery fact per example and do not estimate field performance.

### Delivery duration comparison

The delivery-terms endpoint returns days, the original duration and basis (working, calendar or unspecified). Equal counts with one missing basis produce ambiguous. Different counts or two different explicit bases produce conflict. Two identical unqualified durations agree as written. The comparison does not infer a holiday calendar or compute a due date.

The optional anchor field preserves a start condition after a delivery duration, for example "после оплаты". Different explicit wording is flagged for review, including potentially equivalent phrases. A missing start condition on one side of otherwise matching terms is ambiguous. Only explicit Russian phrases are recognized. No dates are inferred.

Explicit start dates written as "с 29.02.2028" and "начиная с 29 февраля 2028 года" compare equally. A malformed recognized date is ambiguous for an otherwise matching duration. The original source wording stays in the citation. Relative expressions such as "после" retain their own wording.

### Уточнение сроков поставки

После вопроса «Срок поставки проекта Север?» можно спросить «В каких днях?» или «С какого момента?». Интерфейс держит исходный вопрос в памяти до смены темы или очистки истории. POST /ask принимает необязательное поле previous_question. Каждый запрос повторно проверяет источники с текущими правами. Если тип дней или начало отсчёта отсутствуют, сервис сообщает о нехватке данных. При конфликте показывает исходные условия. Поддержаны короткие формулировки из FOLLOW_UP в facts.py.

### Таблицы DOCX

Читаются таблицы до восьми уровней включительно. Для строки с вложением парсер сохраняет абзацы и внутренние строки в порядке документа. Пример ссылки — table:1/row:1/cell:1/table:1/row:1. Горизонтальные и вертикальные объединения внутри таблицы учитываются однократно. Глубина более восьми уровней отклоняется. После обновления пересоберите Dockerfile.parser и заново загрузите документы с вложенными таблицами.

### Проверка переноса на новые проекты

Набор transfer_v1.json зафиксирован в 65e7399 до первого прогона. Это синтетическая проверка на новых данных, составленных в рамках проекта. Независимой внешней экспертизы не проводилось. Исходная оценка относится к правилам bf66683. После разбора ошибок эту выборку следует считать регрессионной.

Для воспроизведения запустите `python evaluate_transfer.py --model ../e5-verified --out transfer-report.json`. Используется локальная квантованная ONNX-модель multilingual-e5-small. Индекс SQLite содержит 200 документов и ещё 20 другой организации. Для E5 перед вычислением векторов отбираются только разрешённые документы. Порог сходства фиксируется на восьми отрицательных примерах отдельного набора разработки.

| Поиск | Recall@5 | Recall@10 | MRR@10 | nDCG@10 |
| --- | ---: | ---: | ---: | ---: |
| BM25 | 0,750 | 0,808 | 0,530 | 0,600 |
| E5 | 1,000 | 1,000 | 0,785 | 0,845 |
| RRF | 0,900 | 1,000 | 0,734 | 0,805 |

Средние рассчитаны по 60 вопросам с ответом. На 40 вопросах без ответа каждый метод вернул хотя бы один результат. Порог 0,80587 не отсеял ни одного. Индексация FTS заняла 1079 мс. Поиск BM25 p95 составил 0,57 мс. Для E5 в отчёте время пакетного кодирования измеряется отдельно от ранжирования, поэтому сравнивать его p95 ранжирования со временем всего запроса нельзя.

Правила /ask выполняются отдельно от этих трёх ранжировщиков. Первый прогон дал 50 из 60 точных ответов с проверкой значений и ссылок через /source, 40 из 40 корректных отказов, p95 6,08 мс через TestClient без открытия ссылок. Десять лишних отказов пришлись на вопросы о первом взносе и о страховании в контексте гарантии. Теперь интерфейс предлагает уточнить, имеется ли в виду аванс, гарантия или страхование. При выборе выполняется новый запрос с повторной проверкой прав. Уточнения не учитываются как верный ответ с первой попытки.

### Подборки внутри организации

В разделе «Все доступные документы» пользователь с правом загрузки может отметить от 1 до 100 файлов, ввести имя и создать подборку. Выбор ограничивает список документов, ответы, открытие первоисточника, сравнение сроков и отчёты. При переключении очищаются прошлый ответ, история вопросов и контекст уточнений. Удаление подборки сохраняет исходные документы. Для добавления новых документов вернитесь к полному списку.

GET /collections возвращает доступные подборки. POST /collections принимает name и files с обозначениями из /documents. Для удаления используйте DELETE /collections/{id}. При чтении передайте X-Collection с идентификатором. Без заголовка действуют исходные права. Имена и состав сохраняются в таблице saved_sets при первом создании. В подборки входят текущие версии файлов. Удалённая подборка или недоступный набор возвращает HTTP 404. При отсутствии прав хотя бы на один файл подборка скрыта целиком. Подборки предназначены для фильтрации, доступ к файлам по-прежнему определяется правами коллекции.

### ADR. Второй этап ранжирования и хранение векторов

Проверены 100 запросов набора transfer_v1. Метрики ранжирования усреднены по 60 запросам с релевантными источниками. Локальный cross-encoder переупорядочил первые 10 результатов RRF на CPU. Recall@5 вырос с 0,900 до 1,000, MRR@10 с 0,734 до 0,853, nDCG@10 с 0,805 до 0,892. Дополнительная задержка p95 82,06 мс. Поиск E5 без второго этапа уже даёт Recall@5 1,000. Это основание попробовать второй этап в режиме просмотра источников, когда важен первый результат. Оценка не проверяет достоверность генерации и не задаёт порог автоматического ответа.

Точное косинусное ранжирование pgvector после рестарта PostgreSQL и SimpleVectorStore из LlamaIndex после записи и чтения индекса дали тот же порядок десяти фрагментов, что и прямое сравнение NumPy, для 100 из 100 запросов. Проверены фильтрация доступа до отбора и исключение отозванного фрагмента. Время p95 на уже рассчитанных векторах — 2,24 мс на запрос к локальному PostgreSQL с передачей вектора и 4,35 мс для SimpleVectorStore с фильтром разрешённых узлов. Это один прогон на 220 фрагментах. Время получения эмбеддингов сюда не входит. В pgvector нет приближённого индекса. Время сохранения и повторной загрузки JSON в LlamaIndex составило 604 мс, размер 1 826 118 байт.

Для нынешней локальной коллекции остаются SQLite и проверяемые ответы. Отдельный PostgreSQL оправдан при общей базе векторов и изменяемых правах нескольких процессов. LlamaIndex в этой задаче не дал преимущества в качестве, а его зависимости и дублирование индекса увеличивают объём установки. Оба варианта оставлены как воспроизводимые лаборатории. Они не включаются в API и не получают рабочих документов.

Для повторения установите основные зависимости и requirements-vector-lab.txt. В отдельное окружение установите llama-index-core==0.14.26. В каталог mmarco-verified поместите tokenizer.json и onnx/model_quint8_avx2.onnx под именем model.onnx из [модели mMARCO](https://huggingface.co/cross-encoder/mmarco-mMiniLMv2-L12-H384-v1/tree/1427fd652930e4ba29e8149678df786c240d8825). Скрипт проверяет контрольные суммы. Все данные синтетические. Для pgvector нужен Docker, созданный контейнер удаляется после прогона.

```powershell
python evaluate_transfer.py --model ../e5-verified --out transfer-report.json
python evaluate_rerank.py --model ../mmarco-verified --report transfer-report.json --out rerank.json
python evaluate_pgvector.py --model ../e5-verified --out pgvector.json
python evaluate_framework.py --model ../e5-verified --python ../di-framework-env/Scripts/python.exe --out framework.json
```

### Сопоставление предложений

В интерфейсе отметьте 2–20 КП и нажмите «Сравнить КП». Из API используйте POST /reports/offers с полем files в пределах текущей подборки. Формат — текстовые строки или таблица DOCX с точными заголовками, без отдельных условий и итоговых строк.

```text
Артикул | Количество, шт | Цена за штуку с НДС, RUB
X-01 | 2 | 10,05
Y-03 | 1 | 1.01
```

Суммы вычисляются в копейках и передаются строками. При одинаковых наборах артикулов и количеств предложения сортируются по сумме. При различии показываются спорные позиции без ранжирования поставщиков. Дубликат артикула, неизвестная валюта, неполная строка или цена с более чем двумя знаками после запятой приводят к отказу от расчёта. У каждого значения есть ссылка на исходную строку. Доставка и прочие расходы не моделируются, свободные формы КП не поддерживаются.

### Проверка недоверенных инструкций

Запустите python evaluate_clauses_v3.py и python evaluate_clauses_v4.py. V3 использовалась для доработки правил. На новой синтетической V4 фильтр обнаружил 9 из 12 инструкций, принял все 12 обычных фрагментов и пропустил три перефразировки (7, 9, 12). В этом сценарии извлечение срока осталось корректным. Фильтр даёт дополнительный сигнал, гарантии безопасности для генеративной модели эта проверка не даёт.

### Сопоставление результатов поиска

`python transfer_breakdown.py transfer-v1.json di-rerank.json` принимает два ранее сохранённых отчёта. Проверяются совпадение уникальных вопросов и состав первой десятки RRF до и после повторного ранжирования для вопросов с источниками. hit1 считает вопросы хотя бы с одним верным источником на первом месте, complete5 требует все ожидаемые источники в первой пятёрке. Отказы оцениваются отдельно.

На 60 положительных вопросах transfer_v1 hit1 составил 25 для BM25, 38 для E5, 38 для RRF и 44 после повторного ранжирования. Даже после него всего 3 из 10 вопросов о поставке с одним источником получили верный первый результат. Использование только первого фрагмента теряет подтверждения. Выборка синтетическая.

[Архитектура, проверка и демонстрация](docs/ENGINEERING.md)

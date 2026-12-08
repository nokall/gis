# Конвейер обработки данных ГИС

Проект обрабатывает замеры геофизических исследований скважин в LAS 2.0 с `WRAP NO`. Он очищает данные, выравнивает замеры одной скважины по глубине и отмечает аномалии. Результаты можно просмотреть в Flask или выгрузить в CSV для 1С.

## Слои

| Слой | Модули | Результат |
| --- | --- | --- |
| Разбор и очистка | `app/las_reader.py`, `app/validate.py` | Метаданные LAS, проверенные точки, список отбракованных строк |
| Сопоставление по глубине | `app/depth_match.py`, `app/pipeline.py` | Общая сетка в метрах и оценка сдвига относительно первого замера |
| Поиск аномалий | `app/anomalies.py`, `app/detect.py` | Отмеченные точки и интервалы на выровненных кривых |
| Хранение | `app/ingest.py`, `app/storage.py`, `app/db.py`, `db/init.sql` | Реестр скважин и замеров, данные, причины брака, аномалии |
| Интерфейсы | `app/main.py`, `app/web.py`, `app/report.py`, `app/exchange.py` | CLI, веб-интерфейс и два CSV для 1С |

`dbo.well` хранит соответствие кода скважины её схеме, например `A10 → w_A10`. `dbo.run` хранит имя исходного файла, исходную единицу, шаг сетки, сдвиг и статус анализа. В каждой схеме есть таблицы `sample`, `rejected` и `anomaly`. Для выборки по всем скважинам используется `dbo.v_anomaly_all`. Повторная загрузка файла с тем же именем для той же скважины пропускается.

## Запуск

Нужны Docker Compose и локальный файл `.env` на основе `.env.example`. Укажите пароль `MSSQL_SA_PASSWORD` для SQL Server и секрет `FLASK_SECRET_KEY` для Flask.

```text
docker compose up -d db
docker compose run --rm app python -m app.main init
docker compose up -d app
```

Веб-интерфейс доступен на `http://localhost:5000`. Для существующей базы со старой структурой `init` выдаст подсказку. Команда `python -m app.main reset --yes` удаляет данные конвейера и схемы скважин. Используйте её только для базы, которую можно очистить.

## Команды CLI

Перед каждой командой укажите `python -m app.main`. В Docker запустите её через `docker compose run --rm app`.

| Команда | Действие |
| --- | --- |
| `init` | Создать базу, реестр и представление |
| `reset --yes` | Очистить таблицы и схемы, затем потребуется `init` |
| `simulate [--src FILE] [--shift 1.5] [--noise 0.02] [--seed 42] [--no-defects]` | Создать второй замер и файл `<имя>_sim.las.truth.json` в `data/raw` |
| `ingest [FILE]` | Очистить, выровнять и загрузить замер |
| `detect [--well КОД] [--force]` | Найти аномалии в ещё не проверенных замерах или пересчитать все с `--force` |
| `run [FILE]` | Выполнить `ingest` и `detect` для скважины загруженного файла |
| `report [--well КОД]` | Напечатать сводку и сохранить её в CSV |
| `export1c [--well КОД]` | Выгрузить сводку и аномалии в `exchange/out` |

`export1c --well A10` создаёт `anomalies_A10.csv` и `well_summary_A10.csv`. Без параметра создаются `anomalies.csv` и `well_summary.csv` для всех скважин. Формат обмена использует UTF-8 с BOM, разделитель `;`, десятичную точку и дату `ГГГГ-ММ-ДД`. Файл без аномалий содержит заголовок.

## Демонстрация

На чистой базе выполните команды после `init`. Если в `data/raw` есть `A10.las`, используйте его первым замером.

```text
docker compose run --rm app python -m app.main simulate --src data/raw/A10.las
docker compose run --rm app python -m app.main run data/raw/A10.las
docker compose run --rm app python -m app.main run data/raw/A10_sim.las
docker compose run --rm app python -m app.main report
docker compose run --rm app python -m app.main export1c --well A10
docker compose run --rm app python -m app.main export1c
docker compose run --rm app python -m app.main ingest data/raw/A10.las
```

Ожидаемый сдвиг второго замера составляет около +1,5 м при параметрах по умолчанию. Если каталог пуст, команда `simulate` без `--src` создаёт `SIM-1.las` и `SIM-1_sim.las`. Подставьте эти имена в команды загрузки, а для выборочной выгрузки используйте `--well SIM-1`.

```text
python -m pytest -q
docker compose run --rm --no-deps app python -m pytest -q
```

Тесты с метками `boundary` и `edge` работают без БД. Предметные ограничения и параметры описаны в [методах поиска аномалий](docs/anomalies.md), результаты приёмки приведены в [журнале изменений](docs/CHANGES.md).

Поддерживаются метры и футы, числовые, угловые и категориальные кривые. Сопоставление оценивает общий сдвиг между замерами одной скважины. CSV передаются в 1С односторонне. Пороги задаются локально в `config/reference/limits.csv` и требуют калибровки для новых наборов данных.

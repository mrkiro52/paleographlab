# «Палеограф-детектив» — поиск искажений через статистические эмбеддинги в `pgvector`

Групповая лабораторная работа по дисциплине «Базы данных» (PostgreSQL + `pgvector`).  
В проекте реализована система на чистом **PL/pgSQL**, которая строит 128-мерные статистические эмбеддинги русскоязычных текстов, индексирует их с помощью **HNSW** и оценивает степень палеографического искажения 10 копий относительно оригинала, а также сравнивает результаты с нейросетевой моделью **`all-MiniLM-L6-v2`**.

---

## Сводка по результатам

| Показатель | Значение | Комментарий |
|---|---|---|
| Оригинальный текст | **144 слова** (1102 символа) | Историко-палеографический фрагмент на русском языке |
| Искажённые копии | **10 версий** (`dist_01`–`dist_10`) | `error_rate` от `0.1181` до `0.5000` (5 типов ошибок + комбинации) |
| Эмбеддинг в БД | **`vector(128)`** (PL/pgSQL) | 33 буквы + 64 биграммы + 22 триграммы + 9 макро-статистик |
| Индексы | **HNSW** (`Cosine` и `L2`) | `m = 16`, `ef_construction = 64` |
| Корреляция с `error_rate` | **Pearson `r = 0.9371`** (Cosine) | `L2: r = 0.9042`; без перестановки слов — **`r = 0.9503`**, `Spearman ρ = 0.9268` |
| Самая «дорогая» ошибка | **Замена букв (`×1.8` к пропуску)** | При равной интенсивности `error_rate = 0.25` (`dist_07` vs `dist_06`) |
| Сбои статистики | **`dist_05`** и **`dist_04 ↔ dist_08`** | Перестановка слов на 1-м месте (`0.000217`); пара вставок ближе друг к другу на **28.5%**, чем к оригиналу |
| Сравнение с `all-MiniLM-L6-v2` | **`vector(128)` точнее** (`0.937` vs `0.727`) | `Spearman ρ = 0.576`; англоязычный WordPiece режет кириллицу на лимите 256 токенов |

---

## Структура репозитория

```text
├── TZ.md                                 # Техническое задание (все 5 этапов)
├── docker-compose.yml                    # PostgreSQL 16 + pgvector в Docker
├── requirements.txt                      # Python-зависимости для анализа и презентации
├── sql/
│   └── paleo_detective.sql               # Единый SQL-скрипт: схема, 11 текстов, text_to_vector, HNSW, запросы
├── scripts/
│   ├── generate_texts.py                 # Генератор 10 искажённых версий (seed = 42)
│   ├── build_sql.py                      # Сборщик sql/paleo_detective.sql
│   ├── export_pg_results.sql             # Выгрузка таблиц из PostgreSQL в CSV
│   └── analyze_and_plot.py               # Корреляции, all-MiniLM-L6-v2 и построение 4 графиков
├── results/
│   ├── REPORT.md                         # Полный отчёт: ответы на 4 вопроса, матрица 11×11, вывод (2 абзаца)
│   ├── texts_table.md                    # Таблица 11 текстов и метаданных (error_type, error_rate)
│   ├── texts.json                        # Исходные и искажённые тексты в JSON
│   ├── analysis_summary.json             # Все метрики, корреляции и ранги (Stat vs MiniLM)
│   ├── pg_*.csv                          # Выгрузки расстояний и аномальных пар из PostgreSQL
│   └── charts/                           # 4 графика высокого разрешения (PNG)
├── presentation/
│   ├── paleo_detective_itmo.pptx         # Готовая редактируемая презентация в стиле ИТМО (14 слайдов)
│   ├── deck.json                         # Исходная спецификация слайдов для itmo-slides
│   ├── heatmap_itmo.png                  # Тепловая карта 11×11 в фирменной палитре ИТМО
│   └── presentation.html                 # Резервная HTML-версия презентации для браузера
└── itmo-slides/                          # Генератор презентаций в стиле ИТМО (шрифты, макеты, скрипты)
```

---

## Инструкция по запуску и воспроизведению

### 1. Клонировать репозиторий и установить Python-окружение
```bash
git clone https://github.com/mrkiro52/paleographlab.git
cd paleographlab
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Запустить PostgreSQL + `pgvector` и выполнить SQL-скрипт

**Вариант А — через Docker (рекомендуется):**
```bash
docker compose up -d
docker exec -i paleo_pgvector psql -U paleo -d paleo_db -v ON_ERROR_STOP=1 < sql/paleo_detective.sql
```

**Вариант Б — локально на macOS (Homebrew PostgreSQL 18 + `pgvector`):**
```bash
brew install postgresql@18 pgvector
brew services start postgresql@18
/opt/homebrew/opt/postgresql@18/bin/createdb paleo_db
/opt/homebrew/opt/postgresql@18/bin/psql -d paleo_db -v ON_ERROR_STOP=1 -f sql/paleo_detective.sql
```

### 3. Пересчитать анализ, графики и сравнение с `all-MiniLM-L6-v2`
```bash
# Если меняли SQL/тексты — сначала обновить CSV-выгрузки из БД:
/opt/homebrew/opt/postgresql@18/bin/psql -d paleo_db -v ON_ERROR_STOP=1 -f scripts/export_pg_results.sql

# Запустить анализ и генерацию графиков в results/charts/:
python3 scripts/analyze_and_plot.py
```

### 4. Редактирование и пересборка презентации (ИТМО)
1. Один раз установить фирменные шрифты (`Unbounded`, `Golos Text`, `JetBrains Mono`):
   ```bash
   sh itmo-slides/scripts/install_fonts.sh
   ```
2. Вписать ФИО участников, группу и преподавателя в `presentation/deck.json` (или отредактировать готовый `presentation/paleo_detective_itmo.pptx` напрямую в PowerPoint / Keynote).
3. Пересобрать `.pptx` из `deck.json`:
   ```bash
   python3 itmo-slides/scripts/itmo_slides.py presentation/deck.json -o presentation/paleo_detective_itmo.pptx
   ```

---

## Чек-лист перед защитой
- [ ] Заполнить ФИО участников, группу и преподавателя на 1-м и 14-м слайдах (`presentation/deck.json` → пересобрать `.pptx`).
- [ ] Экспортировать `presentation/paleo_detective_itmo.pptx` в PDF (через Keynote / PowerPoint / Google Slides) на случай демонстрации на чужом ПК.
- [ ] Распределить 14 слайдов между участниками (ориентир: 5–7 минут выступления + ответы по `results/REPORT.md`).

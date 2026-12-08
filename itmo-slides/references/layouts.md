# Каталог макетов

Спецификация презентации — JSON: `{"meta": {...}, "slides": [{"layout": "...", ...}, ...]}`.
Полный рабочий пример — `examples/lab-demo.json`, его результат — `examples/lab-demo.pdf`.
Во всех текстовых полях работает разметка `**жирный**` и `==акцент==`. У любого слайда можно
указать `notes_text` — заметки докладчика.

## meta

| Поле | Пример | Где используется |
|---|---|---|
| `course` | «Алгоритмы и структуры данных» | обложка, рядом с логотипом |
| `lab` | «Лабораторная работа №3» | тег на обложке |
| `author`, `group`, `teacher` | «Иванов Иван», «P3210», «Петров П. П.» | обложка; author/group — финал |
| `date` | «Санкт-Петербург, 2026» | низ обложки |

## Макеты

| layout | Когда | Поля | Аналог в референсе |
|---|---|---|---|
| `cover` | первый слайд | `title`, `subtitle`, `tag` (иначе meta.lab), `course`, `author`, `group`, `teacher`, `date`, `decor` | 208 №1 (сферы), 215 №1 (лого + год) |
| `goal` | цель и задачи | `title` = «Цель и задачи», `goal`, `tasks[]`, `note`, `tag` | 208 №3 (фиолетовый + лаймовый блок) |
| `section` | разделитель | `number` («01»), `title`, `subtitle`, `decor` = `section` | 208 №7 (кольцо справа) |
| `bullets` | список тезисов | `title`, `items[]` (строка или `{"text","level":1}`), `tag`, `subtitle` (фиолетовый H2), `columns` 1–2, `aside {title,text|items,color}`, `decor` | 208 №5, №8 |
| `cards` | 2–4 сравнения или варианта | `title`, `cards[] {title, text?, items?, rows? [[метка,значение]], foot?, color?}`, `tag`, `decor` = `ring-bl` | 208 №9 (СТП), №6 (роли) |
| `stats` | 2–8 ключевых чисел | `title`, `stats[] {value, label, color: purple|orange|ink}`, `note`, `decor` | 215 №5, №13 |
| `table` | сводка результатов | `title`, `columns[]`, `rows[][]`, `highlight_row`, `highlight_col`, `caption`, `aside`, `col_widths[]`, `size` | 208 №8 (метрики), №3 («Динамика») |
| `chart` | график + вывод | `title`, `chart {...}`, `takeaway {title, text|items, color: dark|lime|purple|white}`, `caption`, `tag` | 208 №3 (карточка «Динамика») |
| `code` | листинг | `title`, `code`, `language` (pygments), `filename`, `notes {title, text|items, color}`, `size`, `tag` | 208 №4 (окно ProAGI) |
| `image` | скриншот, схема, фото стенда | `title`, `image` (путь от JSON), `caption`, `side_title`, `items[]`, `frame` true/false | 208 №4, 215 №21 |
| `diagram` | широкая схема или скриншот и тезисы под ним | `title`, `image`, `cards[] {title, text|items, color}` (2–4), `caption`, `frame` (окно для скриншота), `tag` | 208 №4 (схема) |
| `process` | 3–5 шагов алгоритма или пайплайна | `title`, `steps[] {title, text, color?}`, `note`, `decor` | 208 №1 (стрелка), №4 (схема) |
| `conclusions` | выводы | `title` = «Выводы», `subtitle`, `items[]` (3–6), `decor` = `ring-right` | 208 №7 (лаймовые плашки на кольце) |
| `end` | финал | `title`, `subtitle` (тег), `contacts[]`, `decor` = `end` | 215 №24 |

### chart

```json
{"type": "column|bar|line|stacked|area|pie|scatter",
 "categories": ["A", "B"],
 "series": [{"name": "Время, мс", "values": [1, 2], "color": "purple"}],
 "highlight": 0,
 "labels": true,
 "number_format": "0.0",
 "x_title": "n", "y_title": "мс",
 "y_min": 0, "y_max": 100}
```

Для `scatter` вместо `categories`/`values` у серии задаются `x` и `y`, а `"lines": true` соединяет
точки. `pie` рисуется кольцевой диаграммой. Диаграмма — нативная диаграмма PowerPoint: данные
редактируются через «Изменить данные».

## Рекомендуемый порядок для защиты лабораторной

1. `cover`
2. `goal` — цель и задачи (обязательно)
3. `section` «Теория» или «Методика» — только если слайдов больше 8
4. `bullets` или `process` — постановка, метод, условия эксперимента
5. `code` — 1–2 ключевых фрагмента, не весь код
6. `section` «Результаты»
7. `chart` / `table` / `image` — по одному результату на слайд, всегда с выводом
8. `stats` — главное в цифрах (по желанию)
9. `cards` — сравнение подходов (по желанию)
10. `conclusions` — 3–6 выводов, отвечающих на задачи со слайда 2
11. `end`

Обычный объём — 8–14 слайдов на 5–7 минут защиты.

## Свой макет (Python)

Если ни один макет не подходит, собери слайд из примитивов той же библиотеки. Отступы и цвета при этом сохраняются:

```python
import sys; sys.path.insert(0, "<skill>/scripts")
from itmo_slides import Deck, C, ML, W, MR, GAP, CONTENT_BOTTOM
d = Deck({"author": "..."})
d.new_slide(); top = d.content_top(d.title("Архитектура", tag="v2"))
d.block(ML, top, 400, color="lilac", head="Клиент", items=["REST", "WebSocket"])
d.image("schema.png", 480, top, w=430)
d.finish_chrome()            # логотип + номер; вызывать последним
d.save("out.pptx")
```

Примитивы: `title`, `text`, `pill`, `box`, `block` (`h=None` — по содержимому, `dry=True` —
только измерить), `side`, `add_chart`, `code_window`, `image`, `decor`, `shape`.

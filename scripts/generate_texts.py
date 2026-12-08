#!/usr/bin/env python3
"""
Этап 1. Генератор палеографических искажений для лабораторной работы
«Палеограф-детектив».

Генерирует 10 искажённых версий оригинального текста (100-200 слов),
сохраняет их в JSON, Markdown-таблицу и SQL INSERT-скрипт.
"""

import json
import os
import random
import re
from pathlib import Path

RANDOM_SEED = 42

# Оригинальный текст в стиле исторического/палеографического описания (ровно ~150 слов)
ORIGINAL_TEXT = (
    "Древняя летопись хранилась в каменной библиотеке северного монастыря более трёх столетий. "
    "Каждую зиму опытные писцы переносили выцветшие строки на новые пергаментные листы, стараясь "
    "сохранить точность каждого слова и знака. Однако при тусклом свете восковых свечей рука "
    "переписчика нередко уставала, и в текст незаметно проникали мелкие огрехи. Иногда мастер "
    "пропускал безударную гласную в длинном слове, иногда путал схожие по начертанию буквы "
    "или случайно менял местами соседние знаки. Встречались и более сложные случаи, когда "
    "переписчик дважды выводил один и тот же слог либо переставлял целые слова в предложении, "
    "полагаясь на собственную память. Спустя несколько поколений разные списки одной и той же "
    "рукописи начинали заметно отличаться друг от друга. Современному исследователю предстоит "
    "сопоставить уцелевшие фрагменты, измерить степень искажения каждого списка и восстановить "
    "хронологию переписывания древнего памятника письменности. Точный математический анализ "
    "частот символов и буквенных сочетаний позволяет обнаружить скрытые следы каждого переписчика "
    "и отделить ранние копии от поздних."
)

# Пары визуально/фонетически похожих букв для палеографических замен
SIMILAR_LETTERS = {
    "о": "а", "а": "о",
    "е": "и", "и": "е",
    "п": "н", "н": "п",
    "ш": "щ", "щ": "ш",
    "т": "п", "г": "т",
    "с": "е", "в": "б",
    "л": "д", "д": "л",
    "м": "н", "р": "в",
    "у": "и", "я": "а",
}

RUSSIAN_LETTERS = "абвгдеёжзийклмнопрстуфхцчшщъыьэюя"
WORD_RE = re.compile(r"[А-Яа-яЁё]+")


def tokenize(text: str):
    """Разбивает текст на последовательность токенов (слова и не-слова)."""
    tokens = []
    pos = 0
    for m in WORD_RE.finditer(text):
        if m.start() > pos:
            tokens.append((text[pos:m.start()], False))
        tokens.append((m.group(0), True))
        pos = m.end()
    if pos < len(text):
        tokens.append((text[pos:], False))
    return tokens


def reconstruct(tokens) -> str:
    return "".join(t for t, _ in tokens)


def preserve_case(orig_char: str, new_char: str) -> str:
    return new_char.upper() if orig_char.isupper() else new_char.lower()


def distort_delete(word: str, rng: random.Random) -> str:
    """Пропуск 1–2 букв в слове."""
    if len(word) <= 2:
        return word
    chars = list(word)
    n_del = 2 if (len(word) >= 7 and rng.random() < 0.45) else 1
    for _ in range(n_del):
        if len(chars) <= 2:
            break
        # Не удаляем первую букву, если слово с заглавной, чтобы сохранить структуру предложений
        start_idx = 1 if chars[0].isupper() else 0
        idx = rng.randrange(start_idx, len(chars))
        chars.pop(idx)
    return "".join(chars)


def distort_substitute(word: str, rng: random.Random) -> str:
    """Замена 1–2 похожих букв (о/а, е/и, п/н, ш/щ и т.д.)."""
    chars = list(word)
    candidate_indices = [
        i for i, ch in enumerate(chars) if ch.lower() in SIMILAR_LETTERS
    ]
    if not candidate_indices:
        return word
    n_sub = 2 if (len(candidate_indices) >= 4 and rng.random() < 0.35) else 1
    chosen = rng.sample(candidate_indices, k=min(n_sub, len(candidate_indices)))
    for idx in chosen:
        old_ch = chars[idx]
        new_ch = SIMILAR_LETTERS[old_ch.lower()]
        chars[idx] = preserve_case(old_ch, new_ch)
    return "".join(chars)


def distort_swap_letters(word: str, rng: random.Random) -> str:
    """Перестановка двух соседних букв в слове."""
    if len(word) < 3:
        return word
    chars = list(word)
    start_idx = 1 if chars[0].isupper() else 0
    valid_pairs = [
        i for i in range(start_idx, len(chars) - 1)
        if chars[i].lower() != chars[i + 1].lower()
    ]
    if not valid_pairs:
        return word
    idx = rng.choice(valid_pairs)
    chars[idx], chars[idx + 1] = chars[idx + 1], chars[idx]
    return "".join(chars)


def distort_insert(word: str, rng: random.Random) -> str:
    """Вставка лишней буквы (удвоение существующей или вставка соседней)."""
    if len(word) < 2:
        return word
    chars = list(word)
    idx = rng.randrange(1, len(chars))
    if rng.random() < 0.7:
        # Типичная палеографическая ошибка — удвоение буквы («текст» -> «текстт»)
        ins_char = chars[idx].lower()
    else:
        ins_char = rng.choice("оаеинтсрвл")
    chars.insert(idx, ins_char)
    return "".join(chars)


def apply_word_level_distortion(
    text: str,
    target_rate: float,
    ops: list,
    rng: random.Random,
):
    """
    Применяет заданные пословные искажения к доле target_rate слов текста.
    Возвращает (искажённый_текст, фактический_error_rate, число_изменённых_слов).
    """
    tokens = tokenize(text)
    word_positions = [
        i for i, (tok, is_w) in enumerate(tokens) if is_w and len(tok) >= 3
    ]
    total_words = sum(1 for _, is_w in tokens if is_w)
    target_count = round(total_words * target_rate)
    target_count = min(target_count, len(word_positions))

    # Перемешиваем позиции и применяем операции, пока не наберём target_count реально изменённых слов
    shuffled = word_positions[:]
    rng.shuffle(shuffled)

    changed = 0
    for pos in shuffled:
        if changed >= target_count:
            break
        orig_word = tokens[pos][0]
        op = rng.choice(ops)
        new_word = op(orig_word, rng)
        if new_word != orig_word:
            tokens[pos] = (new_word, True)
            changed += 1

    actual_rate = round(changed / total_words, 4)
    return reconstruct(tokens), actual_rate, changed


def apply_word_swap_distortion(text: str, target_rate: float, rng: random.Random):
    """
    Перестановка соседних слов в предложении (не меняет состав букв и частоту униграмм!).
    Каждая перестановка затрагивает 2 слова.
    """
    tokens = tokenize(text)
    # Находим пары соседних слов, разделённых только пробелом (без знаков препинания)
    word_indices = [i for i, (_, is_w) in enumerate(tokens) if is_w]
    total_words = len(word_indices)

    swappable_pairs = []
    for k in range(len(word_indices) - 1):
        i1, i2 = word_indices[k], word_indices[k + 1]
        if i2 == i1 + 2 and tokens[i1 + 1][0] == " ":
            w1, w2 = tokens[i1][0], tokens[i2][0]
            # Не трогаем слова с заглавной буквы в начале предложения
            if not w1[0].isupper() and not w2[0].isupper() and w1 != w2:
                swappable_pairs.append((i1, i2))

    rng.shuffle(swappable_pairs)
    target_words = round(total_words * target_rate)
    used_indices = set()
    changed_words = 0

    for i1, i2 in swappable_pairs:
        if changed_words >= target_words:
            break
        if i1 in used_indices or i2 in used_indices:
            continue
        tokens[i1], tokens[i2] = tokens[i2], tokens[i1]
        used_indices.add(i1)
        used_indices.add(i2)
        changed_words += 2

    actual_rate = round(changed_words / total_words, 4)
    return reconstruct(tokens), actual_rate, changed_words


def sql_escape(s: str) -> str:
    return s.replace("'", "''")


def main():
    rng = random.Random(RANDOM_SEED)
    words = WORD_RE.findall(ORIGINAL_TEXT)
    print(f"Оригинальный текст: {len(words)} слов, {len(ORIGINAL_TEXT)} символов.")
    assert 100 <= len(words) <= 200, f"Ожидалось 100-200 слов, получено {len(words)}"

    records = [
        {
            "label": "original",
            "content": ORIGINAL_TEXT,
            "error_type": "Оригинал (без искажений)",
            "error_rate": 0.0000,
            "changed_words": 0,
        }
    ]

    # 10 продуманных искажённых версий:
    # - dist_01..04: базовые 4 типа ошибок при одинаковой низкой интенсивности (0.12)
    # - dist_05: перестановка соседних слов (0.15) — проверка "слепого пятна" статистики
    # - dist_06, dist_07: пропуск vs замена при одинаковой средней интенсивности (0.25)
    # - dist_08: вставка лишних букв (средне-сильная, 0.30)
    # - dist_09: комбинация (пропуск + замена, сильная, 0.38)
    # - dist_10: комбинация всех пословных ошибок (очень сильная, 0.50)
    specs = [
        ("dist_01", "Пропуск 1–2 букв (лёгкий)", 0.12, [distort_delete], "word"),
        ("dist_02", "Замена похожих букв (лёгкий)", 0.12, [distort_substitute], "word"),
        ("dist_03", "Перестановка соседних букв (лёгкий)", 0.12, [distort_swap_letters], "word"),
        ("dist_04", "Вставка лишней буквы (лёгкий)", 0.12, [distort_insert], "word"),
        ("dist_05", "Перестановка соседних слов", 0.15, [], "word_swap"),
        ("dist_06", "Пропуск 1–2 букв (средний)", 0.25, [distort_delete], "word"),
        ("dist_07", "Замена похожих букв (средний)", 0.25, [distort_substitute], "word"),
        ("dist_08", "Вставка лишней буквы (сильный)", 0.30, [distort_insert], "word"),
        (
            "dist_09",
            "Комбинация: пропуск + замена (сильная)",
            0.38,
            [distort_delete, distort_substitute],
            "word",
        ),
        (
            "dist_10",
            "Комбинация всех типов ошибок (очень сильная)",
            0.50,
            [distort_delete, distort_substitute, distort_swap_letters, distort_insert],
            "word",
        ),
    ]

    for label, err_type, rate, ops, mode in specs:
        if mode == "word":
            dist_text, actual_rate, changed = apply_word_level_distortion(
                ORIGINAL_TEXT, rate, ops, rng
            )
        else:
            dist_text, actual_rate, changed = apply_word_swap_distortion(
                ORIGINAL_TEXT, rate, rng
            )
        records.append(
            {
                "label": label,
                "content": dist_text,
                "error_type": err_type,
                "error_rate": actual_rate,
                "changed_words": changed,
            }
        )
        print(f"  {label}: rate={actual_rate:.4f} ({changed} слов) | {err_type}")

    base_dir = Path(__file__).resolve().parent.parent
    results_dir = base_dir / "results"
    sql_dir = base_dir / "sql"
    results_dir.mkdir(exist_ok=True)
    sql_dir.mkdir(exist_ok=True)

    # 1. Сохраняем JSON
    json_path = results_dir / "texts.json"
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(records, f, ensure_ascii=False, indent=2)

    # 2. Сохраняем Markdown-таблицу текстов и метаданных
    md_path = results_dir / "texts_table.md"
    with open(md_path, "w", encoding="utf-8") as f:
        f.write("# Таблица текстов и метаданных (`paleo_texts`)\n\n")
        f.write(f"Всего слов в оригинале: **{len(words)}**.\n\n")
        f.write("| label | error_type | error_rate | измен. слов | фрагмент (первые 95 символов) |\n")
        f.write("|---|---|---:|---:|---|\n")
        for r in records:
            preview = r["content"][:95].replace("|", "\\|") + "…"
            f.write(
                f"| `{r['label']}` | {r['error_type']} | {r['error_rate']:.4f} | "
                f"{r['changed_words']} | {preview} |\n"
            )

    # 3. Сохраняем SQL INSERT-фрагмент для включения в основной скрипт
    insert_sql_path = sql_dir / "01_insert_texts.sql"
    with open(insert_sql_path, "w", encoding="utf-8") as f:
        f.write("-- Вставка 11 текстов (1 оригинал + 10 искажённых версий)\n")
        f.write("TRUNCATE TABLE paleo_texts RESTART IDENTITY;\n\n")
        f.write("INSERT INTO paleo_texts (label, content, error_type, error_rate) VALUES\n")
        rows = []
        for r in records:
            rows.append(
                f"(\n"
                f"    '{r['label']}',\n"
                f"    '{sql_escape(r['content'])}',\n"
                f"    '{sql_escape(r['error_type'])}',\n"
                f"    {r['error_rate']:.4f}\n"
                f")"
            )
        f.write(",\n".join(rows) + ";\n")

    print(f"\nСохранено:\n  - {json_path}\n  - {md_path}\n  - {insert_sql_path}")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Собирает единый воспроизводимый SQL-скрипт sql/paleo_detective.sql."""

from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
INSERT_PATH = BASE_DIR / "sql" / "01_insert_texts.sql"
OUT_PATH = BASE_DIR / "sql" / "paleo_detective.sql"

HEADER_SQL = """-- ============================================================================
-- Лабораторная работа: «Палеограф-детектив»
-- Поиск искажений через статистические эмбеддинги в PostgreSQL + pgvector
-- ============================================================================

-- 0. Подключение расширения pgvector
CREATE EXTENSION IF NOT EXISTS vector;

-- ============================================================================
-- ЭТАП 1. Таблица для текстов и загрузка данных (1 оригинал + 10 искажений)
-- ============================================================================

DROP TABLE IF EXISTS paleo_texts;

CREATE TABLE paleo_texts (
    id bigserial PRIMARY KEY,
    label text NOT NULL UNIQUE,  -- 'original', 'dist_01', ..., 'dist_10'
    content text NOT NULL,
    error_type text NOT NULL,    -- описание искажений
    error_rate numeric NOT NULL  -- доля искажённых слов (0.0-0.5)
);

"""

BODY_SQL = """
-- ============================================================================
-- ЭТАП 2. Функция построения статистического эмбеддинга text_to_vector -> vector(128)
-- ============================================================================
-- Архитектура 128-мерного статистического вектора:
--   [1..33]   (33 признака): нормированные частоты букв русского алфавита (а..я, ё)
--   [34..97]  (64 признака): хешированные частоты символьных биграмм (Feature Hashing)
--   [98..119] (22 признака): хешированные частоты символьных триграмм (Feature Hashing)
--   [120..128] (9 признаков): макро-статистики текста (масштабированы * 0.1 для баланса):
--       120: средняя длина слова / 15
--       121: СКО длины слова / 10
--       122: доля гласных среди всех букв
--       123: доля коротких слов (<= 3 букв)
--       124: доля средних слов (4..7 букв)
--       125: доля длинных слов (>= 8 букв)
--       126: лексическое разнообразие (Type-Token Ratio = unique_words / total_words)
--       127: доля удвоенных подряд букв (чувствительно к вставкам)
--       128: доля пробелов в очищенном тексте (плотность разбиения на слова)
-- ============================================================================

CREATE OR REPLACE FUNCTION text_to_vector(input_text text)
RETURNS vector(128)
LANGUAGE plpgsql
IMMUTABLE
STRICT
AS $$
DECLARE
    alphabet CONSTANT text := 'абвгдеёжзийклмнопрстуфхцчшщъыьэюя';
    vowels   CONSTANT text := 'аеёиоуыэюя';

    cleaned text;
    clean_len int;
    vec float8[] := array_fill(0.0::float8, ARRAY[128]);

    i int;
    ch text;
    prev_ch text := '';
    letter_idx int;
    total_letters int := 0;
    vowel_count int := 0;
    double_letter_count int := 0;
    space_count int := 0;

    bg text;
    tg text;
    bucket int;
    total_bigrams int := 0;
    total_trigrams int := 0;

    words text[];
    total_words int := 0;
    unique_words int := 0;
    avg_wlen float8 := 0.0;
    std_wlen float8 := 0.0;
    short_w int := 0;
    med_w int := 0;
    long_w int := 0;
    w text;
    wl int;
BEGIN
    -- 1. Нормализация текста: нижний регистр, оставляем кириллицу и одиночные пробелы
    cleaned := trim(regexp_replace(lower(input_text), '[^а-яё]+', ' ', 'g'));
    clean_len := char_length(cleaned);

    IF clean_len = 0 THEN
        RETURN vec::vector(128);
    END IF;

    -- 2. Подсчёт частот букв [1..33], гласных, пробелов и удвоенных букв
    FOR i IN 1..clean_len LOOP
        ch := substr(cleaned, i, 1);
        IF ch = ' ' THEN
            space_count := space_count + 1;
        ELSE
            letter_idx := strpos(alphabet, ch);
            IF letter_idx > 0 THEN
                vec[letter_idx] := vec[letter_idx] + 1.0;
                total_letters := total_letters + 1;
                IF strpos(vowels, ch) > 0 THEN
                    vowel_count := vowel_count + 1;
                END IF;
                IF ch = prev_ch THEN
                    double_letter_count := double_letter_count + 1;
                END IF;
            END IF;
        END IF;
        prev_ch := ch;
    END LOOP;

    IF total_letters > 0 THEN
        FOR i IN 1..33 LOOP
            vec[i] := vec[i] / total_letters;
        END LOOP;
    END IF;

    -- 3. Хешированные частоты символьных биграмм [34..97] (64 бакета)
    IF clean_len >= 2 THEN
        total_bigrams := clean_len - 1;
        FOR i IN 1..total_bigrams LOOP
            bg := substr(cleaned, i, 2);
            bucket := ((hashtext(bg) % 64) + 64) % 64; -- 0..63
            vec[34 + bucket] := vec[34 + bucket] + 1.0;
        END LOOP;
        FOR i IN 34..97 LOOP
            vec[i] := vec[i] / total_bigrams;
        END LOOP;
    END IF;

    -- 4. Хешированные частоты символьных триграмм [98..119] (22 бакета)
    IF clean_len >= 3 THEN
        total_trigrams := clean_len - 2;
        FOR i IN 1..total_trigrams LOOP
            tg := substr(cleaned, i, 3);
            bucket := ((hashtext(tg) % 22) + 22) % 22; -- 0..21
            vec[98 + bucket] := vec[98 + bucket] + 1.0;
        END LOOP;
        FOR i IN 98..119 LOOP
            vec[i] := vec[i] / total_trigrams;
        END LOOP;
    END IF;

    -- 5. Макро-статистики текста [120..128]
    words := regexp_split_to_array(cleaned, ' ');
    total_words := coalesce(array_length(words, 1), 0);

    IF total_words > 0 THEN
        SELECT
            count(DISTINCT u_w),
            avg(char_length(u_w)),
            coalesce(stddev_pop(char_length(u_w)), 0.0)
        INTO unique_words, avg_wlen, std_wlen
        FROM unnest(words) AS u_w;

        FOREACH w IN ARRAY words LOOP
            wl := char_length(w);
            IF wl <= 3 THEN
                short_w := short_w + 1;
            ELSIF wl <= 7 THEN
                med_w := med_w + 1;
            ELSE
                long_w := long_w + 1;
            END IF;
        END LOOP;

        vec[120] := (avg_wlen / 15.0) * 0.1;
        vec[121] := (std_wlen / 10.0) * 0.1;
        vec[122] := (CASE WHEN total_letters > 0 THEN vowel_count::float8 / total_letters ELSE 0.0 END) * 0.1;
        vec[123] := (short_w::float8 / total_words) * 0.1;
        vec[124] := (med_w::float8 / total_words) * 0.1;
        vec[125] := (long_w::float8 / total_words) * 0.1;
        vec[126] := (unique_words::float8 / total_words) * 0.1;
        vec[127] := (CASE WHEN total_letters > 0 THEN double_letter_count::float8 / total_letters ELSE 0.0 END) * 0.5;
        vec[128] := (space_count::float8 / clean_len) * 0.1;
    END IF;

    RETURN vec::vector(128);
END;
$$;

-- ============================================================================
-- ЭТАП 3. Построение векторов, HNSW-индекс и запросы сравнения
-- ============================================================================

-- 3.1. Добавляем колонку embedding vector(128) и заполняем через text_to_vector
ALTER TABLE paleo_texts ADD COLUMN embedding vector(128);

UPDATE paleo_texts
SET embedding = text_to_vector(content);

-- 3.2. Создаём HNSW-индексы (для косинусной и L2 метрик)
CREATE INDEX paleo_texts_embedding_hnsw_cos_idx
    ON paleo_texts USING hnsw (embedding vector_cosine_ops)
    WITH (m = 16, ef_construction = 64);

CREATE INDEX paleo_texts_embedding_hnsw_l2_idx
    ON paleo_texts USING hnsw (embedding vector_l2_ops)
    WITH (m = 16, ef_construction = 64);

-- 3.3. Запрос 1: Расстояние каждого искажённого текста до оригинала (Cosine и L2)
--      Таблица для Этапа 4 (вопрос 1): label, error_type, error_rate, distance_to_original
SELECT
    t.label,
    t.error_type,
    t.error_rate,
    round((t.embedding <=> o.embedding)::numeric, 6) AS cosine_dist_to_orig,
    round((t.embedding <-> o.embedding)::numeric, 6) AS l2_dist_to_orig,
    rank() OVER (ORDER BY t.embedding <=> o.embedding) AS cosine_rank,
    rank() OVER (ORDER BY t.embedding <-> o.embedding) AS l2_rank
FROM paleo_texts t
CROSS JOIN (SELECT embedding FROM paleo_texts WHERE label = 'original') o
WHERE t.label <> 'original'
ORDER BY cosine_dist_to_orig ASC;

-- 3.4. Запрос 2: Коэффициенты корреляции Пирсона между error_rate и расстоянием
SELECT
    round(corr(t.error_rate::float8, (t.embedding <=> o.embedding)::float8)::numeric, 4) AS pearson_corr_cosine,
    round(corr(t.error_rate::float8, (t.embedding <-> o.embedding)::float8)::numeric, 4) AS pearson_corr_l2
FROM paleo_texts t
CROSS JOIN (SELECT embedding FROM paleo_texts WHERE label = 'original') o
WHERE t.label <> 'original';

-- 3.5. Запрос 3: Попарное сравнение всех 11 текстов (полная таблица попарных расстояний)
SELECT
    a.label AS text_a,
    b.label AS text_b,
    round((a.embedding <=> b.embedding)::numeric, 6) AS cosine_distance,
    round((a.embedding <-> b.embedding)::numeric, 6) AS l2_distance
FROM paleo_texts a
JOIN paleo_texts b ON a.id < b.id
ORDER BY cosine_distance ASC;

-- 3.6. Запрос 4: Поиск «аномальных» пар (Этап 4, вопрос 3 — где статистика ломается)
--      Пары искажённых текстов (a, b), которые ближе друг к другу, чем один из них к оригиналу
WITH orig AS (
    SELECT embedding FROM paleo_texts WHERE label = 'original'
)
SELECT
    a.label AS text_a,
    a.error_type AS type_a,
    b.label AS text_b,
    b.error_type AS type_b,
    round((a.embedding <=> b.embedding)::numeric, 6) AS dist_a_b,
    round((a.embedding <=> o.embedding)::numeric, 6) AS dist_a_orig,
    round((b.embedding <=> o.embedding)::numeric, 6) AS dist_b_orig,
    round((GREATEST(a.embedding <=> o.embedding, b.embedding <=> o.embedding) - (a.embedding <=> b.embedding))::numeric, 6) AS closer_by
FROM paleo_texts a
JOIN paleo_texts b ON a.id < b.id
CROSS JOIN orig o
WHERE a.label <> 'original'
  AND b.label <> 'original'
  AND (a.embedding <=> b.embedding) < GREATEST(a.embedding <=> o.embedding, b.embedding <=> o.embedding)
ORDER BY closer_by DESC;
"""


def main():
    insert_sql = INSERT_PATH.read_text(encoding="utf-8")
    OUT_PATH.write_text(HEADER_SQL + insert_sql + BODY_SQL, encoding="utf-8")
    INSERT_PATH.unlink()  # оставляем один чистый мастер-скрипт
    print(f"Собран единый скрипт: {OUT_PATH}")


if __name__ == "__main__":
    main()

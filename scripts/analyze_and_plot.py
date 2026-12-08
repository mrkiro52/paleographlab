#!/usr/bin/env python3
"""
Этапы 4 и 5: Статистический анализ результатов из PostgreSQL + pgvector,
сравнение с нейросетевыми эмбеддингами all-MiniLM-L6-v2 и построение графиков.
"""

import csv
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from scipy.stats import pearsonr, spearmanr

BASE_DIR = Path(__file__).resolve().parent.parent
RESULTS_DIR = BASE_DIR / "results"
CHARTS_DIR = RESULTS_DIR / "charts"
CHARTS_DIR.mkdir(parents=True, exist_ok=True)


def load_csv(path: Path):
    with open(path, "r", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def cosine_distance(a: np.ndarray, b: np.ndarray) -> float:
    denom = np.linalg.norm(a) * np.linalg.norm(b)
    if denom == 0:
        return 1.0
    return float(1.0 - np.dot(a, b) / denom)


def l2_distance(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.linalg.norm(a - b))


def compute_minilm_embeddings(texts_records):
    """Вычисляет эмбеддинги all-MiniLM-L6-v2 и расстояния до оригинала."""
    try:
        from sentence_transformers import SentenceTransformer
    except ImportError:
        print("WARN: sentence-transformers не установлен, пропускаем all-MiniLM-L6-v2.")
        return None

    print("Загрузка модели all-MiniLM-L6-v2...")
    model = SentenceTransformer("all-MiniLM-L6-v2")
    contents = [r["content"] for r in texts_records]
    labels = [r["label"] for r in texts_records]
    embs = model.encode(contents, normalize_embeddings=False)

    orig_emb = embs[0]
    dist_to_orig = {}
    for idx, label in enumerate(labels):
        if label == "original":
            continue
        dist_to_orig[label] = {
            "minilm_cos": round(cosine_distance(embs[idx], orig_emb), 6),
            "minilm_l2": round(l2_distance(embs[idx], orig_emb), 6),
        }

    # Попарная матрица для MiniLM
    n = len(labels)
    pairwise = np.zeros((n, n))
    for i in range(n):
        for j in range(n):
            pairwise[i, j] = cosine_distance(embs[i], embs[j])

    return {"dist_to_orig": dist_to_orig, "pairwise": pairwise, "labels": labels}


def plot_distance_vs_error_rate(dist_rows):
    """График 1: Зависимость distance_to_original от error_rate (Cosine и L2)."""
    rates = np.array([float(r["error_rate"]) for r in dist_rows])
    cos_d = np.array([float(r["cosine_dist_to_orig"]) for r in dist_rows])
    l2_d = np.array([float(r["l2_dist_to_orig"]) for r in dist_rows])
    labels = [r["label"] for r in dist_rows]

    fig, axes = plt.subplots(1, 2, figsize=(13, 5.2), dpi=160)
    fig.suptitle(
        "Зависимость расстояния до оригинала от доли искажённых слов (error_rate)",
        fontsize=13,
        fontweight="bold",
    )

    for ax, y, title, color in [
        (axes[0], cos_d, "Косинусное расстояние (<=>)", "#1f5a99"),
        (axes[1], l2_d, "Евклидово расстояние L2 (<->)", "#c0392b"),
    ]:
        # Отдельно выделяем dist_05 (перестановка слов)
        for x_i, y_i, lbl in zip(rates, y, labels):
            if lbl == "dist_05":
                ax.scatter(x_i, y_i, color="#e67e22", s=95, marker="D", zorder=5,
                           label="dist_05 (перестановка слов)")
            else:
                ax.scatter(x_i, y_i, color=color, s=75, zorder=4)
            ax.annotate(
                lbl,
                (x_i, y_i),
                textcoords="offset points",
                xytext=(6, 5),
                fontsize=8.5,
            )

        # Линия тренда (по всем точкам)
        coef = np.polyfit(rates, y, 1)
        x_line = np.linspace(rates.min() - 0.02, rates.max() + 0.02, 100)
        ax.plot(x_line, np.polyval(coef, x_line), "--", color="gray", alpha=0.75, label="Линейный тренд")

        r_p, _ = pearsonr(rates, y)
        r_s, _ = spearmanr(rates, y)
        ax.set_title(f"{title}\nPearson r = {r_p:.3f} | Spearman ρ = {r_s:.3f}", fontsize=10.5)
        ax.set_xlabel("Доля искажённых слов (error_rate)")
        ax.set_ylabel("Расстояние до оригинала")
        ax.grid(True, linestyle=":", alpha=0.6)
        ax.legend(fontsize=8.5, loc="upper left")

    plt.tight_layout()
    out = CHARTS_DIR / "01_distance_vs_error_rate.png"
    plt.savefig(out, bbox_inches="tight")
    plt.close()
    print(f"График сохранён: {out}")


def plot_pairwise_heatmap(pairwise_rows, all_labels):
    """График 2: Тепловая карта попарных косинусных расстояний (11x11)."""
    idx_map = {lbl: i for i, lbl in enumerate(all_labels)}
    n = len(all_labels)
    mat = np.zeros((n, n))
    for r in pairwise_rows:
        i, j = idx_map[r["text_a"]], idx_map[r["text_b"]]
        d = float(r["cosine_distance"])
        mat[i, j] = d
        mat[j, i] = d

    fig, ax = plt.subplots(figsize=(9.5, 8), dpi=160)
    im = ax.imshow(mat, cmap="YlOrRd", aspect="auto")
    cbar = plt.colorbar(im, ax=ax, fraction=0.046, pad=0.04)
    cbar.set_label("Косинусное расстояние (<=>)")

    ax.set_xticks(range(n))
    ax.set_yticks(range(n))
    ax.set_xticklabels(all_labels, rotation=45, ha="right", fontsize=9)
    ax.set_yticklabels(all_labels, fontsize=9)

    max_val = mat.max() if mat.max() > 0 else 1.0
    for i in range(n):
        for j in range(n):
            val = mat[i, j]
            txt_color = "white" if val > max_val * 0.6 else "black"
            ax.text(j, i, f"{val:.4f}", ha="center", va="center", color=txt_color, fontsize=7.2)

    ax.set_title("Матрица попарных косинусных расстояний (11×11)", fontsize=12.5, fontweight="bold", pad=12)
    plt.tight_layout()
    out = CHARTS_DIR / "02_pairwise_heatmap.png"
    plt.savefig(out, bbox_inches="tight")
    plt.close()
    print(f"График сохранён: {out}")


def plot_error_type_comparison(dist_rows):
    """График 3: Сравнение типов ошибок при одинаковой интенсивности (0.12 и 0.25)."""
    by_label = {r["label"]: r for r in dist_rows}

    fig, axes = plt.subplots(1, 2, figsize=(12.5, 4.8), dpi=160)
    fig.suptitle(
        "Сравнение «стоимости» типов ошибок при одинаковой интенсивности",
        fontsize=13,
        fontweight="bold",
    )

    # Левый: rate ≈ 0.12 (dist_01..04)
    grp1 = [
        ("Пропуск\n(dist_01)", by_label["dist_01"]),
        ("Замена\n(dist_02)", by_label["dist_02"]),
        ("Перест. букв\n(dist_03)", by_label["dist_03"]),
        ("Вставка\n(dist_04)", by_label["dist_04"]),
    ]
    x1 = np.arange(len(grp1))
    cos1 = [float(r["cosine_dist_to_orig"]) for _, r in grp1]
    l2_1 = [float(r["l2_dist_to_orig"]) for _, r in grp1]

    ax = axes[0]
    w = 0.36
    b1 = ax.bar(x1 - w / 2, cos1, w, label="Cosine (×10)", color="#1f5a99")
    # Чтобы обе метрики были видны на одном графике, покажем нормализованные доли от макс., или 2 оси
    ax.clear()
    ax2 = ax.twinx()
    bars_cos = ax.bar(x1 - w / 2, cos1, w, label="Cosine (<=>)", color="#1f5a99")
    bars_l2 = ax2.bar(x1 + w / 2, l2_1, w, label="L2 (<->)", color="#c0392b", alpha=0.85)
    ax.set_xticks(x1)
    ax.set_xticklabels([g[0] for g in grp1], fontsize=9)
    ax.set_ylabel("Cosine distance", color="#1f5a99")
    ax2.set_ylabel("L2 distance", color="#c0392b")
    ax.set_title("Интенсивность error_rate ≈ 0.12 (17 слов)", fontsize=10.5)
    ax.grid(axis="y", linestyle=":", alpha=0.5)
    lines1, labels1 = ax.get_legend_handles_labels()
    lines2, labels2 = ax2.get_legend_handles_labels()
    ax.legend(lines1 + lines2, labels1 + labels2, loc="upper left", fontsize=8.5)

    # Правый: rate = 0.25 (dist_06 vs dist_07)
    grp2 = [
        ("Пропуск букв\n(dist_06)", by_label["dist_06"]),
        ("Замена букв\n(dist_07)", by_label["dist_07"]),
    ]
    x2 = np.arange(len(grp2))
    cos2 = [float(r["cosine_dist_to_orig"]) for _, r in grp2]
    l2_2 = [float(r["l2_dist_to_orig"]) for _, r in grp2]

    ax = axes[1]
    ax2 = ax.twinx()
    ax.bar(x2 - w / 2, cos2, w, label="Cosine (<=>)", color="#1f5a99")
    ax2.bar(x2 + w / 2, l2_2, w, label="L2 (<->)", color="#c0392b", alpha=0.85)
    ax.set_xticks(x2)
    ax.set_xticklabels([g[0] for g in grp2], fontsize=9.5)
    ax.set_ylabel("Cosine distance", color="#1f5a99")
    ax2.set_ylabel("L2 distance", color="#c0392b")
    ax.set_title("Интенсивность error_rate = 0.25 (36 слов)", fontsize=10.5)
    ax.grid(axis="y", linestyle=":", alpha=0.5)
    lines1, labels1 = ax.get_legend_handles_labels()
    lines2, labels2 = ax2.get_legend_handles_labels()
    ax.legend(lines1 + lines2, labels1 + labels2, loc="upper left", fontsize=8.5)

    plt.tight_layout()
    out = CHARTS_DIR / "03_error_type_comparison.png"
    plt.savefig(out, bbox_inches="tight")
    plt.close()
    print(f"График сохранён: {out}")


def plot_stat_vs_minilm(dist_rows, minilm_data):
    """График 4: Сравнение ранжирования статистического вектора и all-MiniLM-L6-v2."""
    if not minilm_data:
        return

    # Сортируем по error_rate для наглядности
    ordered = sorted(dist_rows, key=lambda r: (float(r["error_rate"]), r["label"]))
    labels = [f"{r['label']}\n({float(r['error_rate']):.2f})" for r in ordered]

    stat_cos = np.array([float(r["cosine_dist_to_orig"]) for r in ordered])
    mini_cos = np.array([minilm_data["dist_to_orig"][r["label"]]["minilm_cos"] for r in ordered])

    # Нормируем в [0, 1] для визуального сопоставления профилей
    stat_norm = stat_cos / stat_cos.max() if stat_cos.max() > 0 else stat_cos
    mini_norm = mini_cos / mini_cos.max() if mini_cos.max() > 0 else mini_cos

    rho, _ = spearmanr(stat_cos, mini_cos)

    x = np.arange(len(labels))
    w = 0.38
    fig, ax = plt.subplots(figsize=(12, 5.0), dpi=160)
    ax.bar(x - w / 2, stat_norm, w, label="Статистический vector(128) (pgvector)", color="#1f5a99")
    ax.bar(x + w / 2, mini_norm, w, label="Нейросетевой all-MiniLM-L6-v2", color="#27ae60")

    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=8.5)
    ax.set_ylabel("Нормированное косинусное расстояние (0..1)")
    ax.set_title(
        f"Сравнение статистического вектора и all-MiniLM-L6-v2 (Spearman ρ = {rho:.3f})",
        fontsize=12,
        fontweight="bold",
    )
    ax.grid(axis="y", linestyle=":", alpha=0.6)
    ax.legend(fontsize=9.5)

    plt.tight_layout()
    out = CHARTS_DIR / "04_stat_vs_minilm.png"
    plt.savefig(out, bbox_inches="tight")
    plt.close()
    print(f"График сохранён: {out}")


def main():
    texts_records = json.loads((RESULTS_DIR / "texts.json").read_text(encoding="utf-8"))
    dist_rows = load_csv(RESULTS_DIR / "pg_distances_to_orig.csv")
    pairwise_rows = load_csv(RESULTS_DIR / "pg_pairwise.csv")
    all_labels = [r["label"] for r in texts_records]

    # Корреляции по всем 10 и без dist_05 (перестановка слов)
    rates_all = np.array([float(r["error_rate"]) for r in dist_rows])
    cos_all = np.array([float(r["cosine_dist_to_orig"]) for r in dist_rows])
    l2_all = np.array([float(r["l2_dist_to_orig"]) for r in dist_rows])

    no_swap = [r for r in dist_rows if r["label"] != "dist_05"]
    rates_ns = np.array([float(r["error_rate"]) for r in no_swap])
    cos_ns = np.array([float(r["cosine_dist_to_orig"]) for r in no_swap])
    l2_ns = np.array([float(r["l2_dist_to_orig"]) for r in no_swap])

    summary = {
        "correlations_all_10": {
            "cosine_pearson": round(float(pearsonr(rates_all, cos_all)[0]), 4),
            "cosine_spearman": round(float(spearmanr(rates_all, cos_all)[0]), 4),
            "l2_pearson": round(float(pearsonr(rates_all, l2_all)[0]), 4),
            "l2_spearman": round(float(spearmanr(rates_all, l2_all)[0]), 4),
        },
        "correlations_excl_word_swap": {
            "cosine_pearson": round(float(pearsonr(rates_ns, cos_ns)[0]), 4),
            "cosine_spearman": round(float(spearmanr(rates_ns, cos_ns)[0]), 4),
            "l2_pearson": round(float(pearsonr(rates_ns, l2_ns)[0]), 4),
            "l2_spearman": round(float(spearmanr(rates_ns, l2_ns)[0]), 4),
        },
    }

    # Нейросетевые эмбеддинги all-MiniLM-L6-v2
    minilm_data = compute_minilm_embeddings(texts_records)
    if minilm_data:
        mini_cos_all = np.array([minilm_data["dist_to_orig"][r["label"]]["minilm_cos"] for r in dist_rows])
        mini_l2_all = np.array([minilm_data["dist_to_orig"][r["label"]]["minilm_l2"] for r in dist_rows])
        summary["minilm_correlations_all_10"] = {
            "cosine_pearson": round(float(pearsonr(rates_all, mini_cos_all)[0]), 4),
            "cosine_spearman": round(float(spearmanr(rates_all, mini_cos_all)[0]), 4),
            "l2_pearson": round(float(pearsonr(rates_all, mini_l2_all)[0]), 4),
            "l2_spearman": round(float(spearmanr(rates_all, mini_l2_all)[0]), 4),
        }
        summary["stat_vs_minilm_spearman"] = round(float(spearmanr(cos_all, mini_cos_all)[0]), 4)
        summary["minilm_distances"] = minilm_data["dist_to_orig"]

        # Сохраняем объединённую таблицу сравнения
        combined_rows = []
        # Ранги для MiniLM
        mini_sorted = sorted(dist_rows, key=lambda r: minilm_data["dist_to_orig"][r["label"]]["minilm_cos"])
        mini_rank_map = {r["label"]: i + 1 for i, r in enumerate(mini_sorted)}
        for r in dist_rows:
            lbl = r["label"]
            combined_rows.append({
                "label": lbl,
                "error_type": r["error_type"],
                "error_rate": float(r["error_rate"]),
                "stat_cos": float(r["cosine_dist_to_orig"]),
                "stat_l2": float(r["l2_dist_to_orig"]),
                "stat_cos_rank": int(r["cosine_rank"]),
                "stat_l2_rank": int(r["l2_rank"]),
                "minilm_cos": minilm_data["dist_to_orig"][lbl]["minilm_cos"],
                "minilm_cos_rank": mini_rank_map[lbl],
            })
        summary["combined_table"] = combined_rows

    out_json = RESULTS_DIR / "analysis_summary.json"
    out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Сводка сохранена: {out_json}")
    print(json.dumps(summary["correlations_all_10"], indent=2))

    # Строим графики
    plot_distance_vs_error_rate(dist_rows)
    plot_pairwise_heatmap(pairwise_rows, all_labels)
    plot_error_type_comparison(dist_rows)
    plot_stat_vs_minilm(dist_rows, minilm_data)


if __name__ == "__main__":
    main()

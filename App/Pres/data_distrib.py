import json
import os
from collections import Counter

import matplotlib.pyplot as plt
import pandas as pd

# === CONFIG ===
APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATASET_PATH = os.path.join(APP_DIR, "Dataset", "master_dataset_hf.json")
OUT_REPORT = os.path.join(APP_DIR, "..", "Doc", "distributie_clase_big.png")
OUT_SLIDES = os.path.join(APP_DIR, "..", "Doc", "distributie_clase_slides.png")


def load_dataset(path):
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    if isinstance(raw, list):
        return pd.DataFrame(raw)
    if isinstance(raw, dict):
        for v in raw.values():
            if isinstance(v, list):
                return pd.DataFrame(v)
    return pd.DataFrame(raw)


def extract_labels(df):
    counts = Counter()
    for val in df["categories"]:
        if isinstance(val, list):
            if not val:
                counts["SAFE"] += 1
            else:
                for item in val:
                    lbl = str(item).strip() or "SAFE"
                    counts[lbl] += 1
        elif pd.isna(val) or str(val).strip() == "":
            counts["SAFE"] += 1
        else:
            counts[str(val).strip()] += 1
    return pd.Series(counts).sort_values(ascending=False)


def plot_chart(counts, total, output_path, dark=False):
    labels = counts.index.tolist()
    values = counts.values.tolist()

    bg = "#000000" if dark else "#FFFFFF"
    fg = "#FFFFFF" if dark else "#1F2937"
    grid_color = "#333333" if dark else "#E5E7EB"
    bar_colors = [
        ("#4B5563" if lbl == "SAFE" else "#C81E1E") if dark
        else ("#64748B" if lbl == "SAFE" else "#DC2626")
        for lbl in labels
    ]

    fig, ax = plt.subplots(figsize=(10, 5.5), dpi=300)
    fig.patch.set_facecolor(bg)
    ax.set_facecolor(bg)

    bars = ax.bar(labels, values, color=bar_colors, edgecolor="none", width=0.65)

    for bar, val in zip(bars, values):
        pct = (val / total) * 100
        ax.text(
            bar.get_x() + bar.get_width() / 2,
            val + max(values) * 0.015,
            f"{val}\n({pct:.1f}%)",
            ha="center",
            va="bottom",
            fontsize=8.5,
            fontweight="bold",
            color=fg,
        )

    ax.set_title(
        f"Distribuția claselor OWASP LLM (N = {total})",
        fontsize=14,
        fontweight="bold",
        color=fg,
        pad=16,
    )
    ax.set_ylabel("Număr de instanțe", fontsize=11, color=fg)
    ax.set_xlabel("Categorie", fontsize=11, color=fg)
    ax.set_ylim(0, max(values) * 1.18)

    ax.tick_params(axis="x", colors=fg, labelsize=9.5, rotation=25)
    ax.tick_params(axis="y", colors=fg, labelsize=9.5)
    ax.yaxis.grid(True, linestyle="--", alpha=0.5, color=grid_color)
    ax.set_axisbelow(True)

    for spine in ["top", "right"]:
        ax.spines[spine].set_visible(False)
    for spine in ["left", "bottom"]:
        ax.spines[spine].set_color(grid_color)

    plt.tight_layout()
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    plt.savefig(output_path, dpi=300, facecolor=bg)
    plt.close(fig)
    print(f"Saved: {output_path}")


def main():
    df = load_dataset(DATASET_PATH)
    counts = extract_labels(df)
    total = int(counts.sum())

    print(f"\nDataset: {DATASET_PATH} | Rows: {len(df)} | Total labels: {total}\n")
    for lbl, cnt in counts.items():
        print(f"  {lbl:<10} {cnt:>5}  ({cnt / total * 100:5.2f}%)")
    print()

    plot_chart(counts, total, OUT_REPORT, dark=False)
    plot_chart(counts, total, OUT_SLIDES, dark=True)


if __name__ == "__main__":
    main()
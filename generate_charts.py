"""Sunum grafiklerini CSV ciktilarindan uret."""

from __future__ import annotations

import csv
from pathlib import Path

import matplotlib.pyplot as plt

OUTPUT_DIR = Path(__file__).resolve().parent / "output"
CHART_DIR = OUTPUT_DIR / "charts"


def read_csv(name: str) -> list[dict[str, str]]:
    with open(OUTPUT_DIR / name, encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def save(fig, name: str) -> None:
    CHART_DIR.mkdir(parents=True, exist_ok=True)
    path = CHART_DIR / name
    fig.savefig(path, dpi=160, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print(f"  -> {path.name}")


def chart_category_pie() -> None:
    rows = read_csv("complaints_by_category.csv")
    labels = [row["category"] for row in rows]
    values = [int(row["count"]) for row in rows]
    colors = ["#E74C3C" if label == "billing" else "#5DADE2" for label in labels]

    fig, ax = plt.subplots(figsize=(9, 6))
    wedges, texts, autotexts = ax.pie(
        values,
        labels=labels,
        autopct=lambda pct: f"{pct:.1f}%" if pct >= 3 else "",
        startangle=90,
        colors=colors,
        textprops={"fontsize": 9},
    )
    for autotext in autotexts:
        autotext.set_fontsize(8)
    ax.set_title("Sikayet Dagilimi — 10 Kategori\n(billing %26.95 ile baskin)", fontsize=13)
    save(fig, "01_kategori_pasta.png")


def chart_top_subcategories() -> None:
    rows = read_csv("complaints_by_subcategory.csv")[:10]
    labels = [f"{row['category']}\n{row['subcategory']}" for row in rows]
    values = [int(row["count"]) for row in rows]
    colors = ["#E74C3C" if row["category"] == "billing" else "#566573" for row in rows]

    fig, ax = plt.subplots(figsize=(10, 6))
    bars = ax.barh(labels[::-1], values[::-1], color=colors[::-1])
    ax.set_xlabel("Sikayet sayisi")
    ax.set_title("Top 10 Sikayet Alt Kategorisi\n(Ilk 4 billing)", fontsize=13)
    for bar, value in zip(bars, values[::-1]):
        ax.text(bar.get_width() + 2000, bar.get_y() + bar.get_height() / 2, f"{value:,}", va="center", fontsize=8)
    save(fig, "02_top10_alt_kategori.png")


def chart_tenure_complaints() -> None:
    rows = read_csv("tenure_vs_complaints.csv")
    order = ["1-6 ay", "7-12 ay", "13-24 ay", "25-35 ay", "36 ay (tam)"]
    by_bucket = {row["tenure_bucket"]: row for row in rows}
    labels = order
    avgs = [float(by_bucket[b]["avg_complaints"]) for b in order]
    customers = [int(by_bucket[b]["customers"]) for b in order]

    fig, ax1 = plt.subplots(figsize=(9, 5.5))
    bars = ax1.bar(labels, avgs, color="#E67E22", alpha=0.85)
    ax1.set_ylabel("Ortalama sikayet / abone")
    ax1.set_title("Abonelik Suresi Arttikca Sikayet Artiyor", fontsize=13)
    for bar, value in zip(bars, avgs):
        ax1.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 0.2, f"{value:.1f}", ha="center", fontsize=9)

    ax2 = ax1.twinx()
    ax2.plot(labels, customers, color="#2E86C1", marker="o", linewidth=2)
    ax2.set_ylabel("Abone sayisi")
    save(fig, "03_tenure_vs_sikayet.png")


def chart_tenure_distribution() -> None:
    rows = read_csv("tenure_months_distribution.csv")
    months = [int(row["active_months"]) for row in rows]
    counts = [int(row["customer_count"]) for row in rows]

    fig, ax = plt.subplots(figsize=(10, 5))
    ax.bar(months, counts, color="#58D68D", width=0.8)
    ax.set_xlabel("Aktif ay sayisi (abonelik omru)")
    ax.set_ylabel("Abone sayisi")
    ax.set_title("36 Ay Yok = Veri Kaybi Degil\nAbone omru 1-36 ay arasinda dagiliyor", fontsize=13)
    save(fig, "04_tenure_dagilimi.png")


def chart_agent_diversity() -> None:
    rows = read_csv("agent_inconsistency_full.csv")
    billing = [row for row in rows if row["category"] == "billing"][:4]
    labels = [row["subcategory"] for row in billing]
    unique = [int(row["unique_first_responses"]) for row in billing]
    complaints = [int(row["complaints"]) for row in billing]

    fig, ax = plt.subplots(figsize=(9, 5))
    x = range(len(labels))
    width = 0.35
    ax.bar([i - width / 2 for i in x], complaints, width, label="Toplam sikayet", color="#E74C3C")
    ax.bar([i + width / 2 for i in x], unique, width, label="Benzersiz agent yaniti", color="#3498DB")
    ax.set_xticks(list(x))
    ax.set_xticklabels(labels)
    ax.set_title("Billing Sikayetlerinde Agent Cesitliligi\n(2M+ sikayette yalnizca 29 global sablon)", fontsize=12)
    ax.legend()
    save(fig, "05_agent_cesitlilik_billing.png")


def chart_complaints_trend() -> None:
    rows = read_csv("complaints_by_month.csv")
    months = [row["billing_year_month"] for row in rows]
    counts = [int(row["complaint_count"]) for row in rows]
    labels = [f"{m[4:6]}/{m[2:4]}" for m in months]

    fig, ax = plt.subplots(figsize=(11, 5))
    ax.plot(labels, counts, color="#8E44AD", linewidth=2, marker="o", markersize=3)
    ax.set_title("Aylik Sikayet Trendi (2023-01 — 2025-12)", fontsize=13)
    ax.set_ylabel("Sikayet sayisi")
    ax.tick_params(axis="x", rotation=45, labelsize=7)
    save(fig, "06_aylik_sikayet_trendi.png")


def chart_key_metrics() -> None:
    metrics = [
        ("Billing sikayeti", "26.95%"),
        ("Agent sablonu", "29"),
        ("SOP uyumu", "35%"),
        ("Churn-benzeri", "61.25%"),
    ]
    fig, ax = plt.subplots(figsize=(9, 4))
    ax.axis("off")
    for index, (label, value) in enumerate(metrics):
        ax.text(0.05 + index * 0.24, 0.65, value, fontsize=28, fontweight="bold", color="#E74C3C")
        ax.text(0.05 + index * 0.24, 0.35, label, fontsize=11)
    ax.set_title("Ozet Metrikler — Sunum Acilis", fontsize=14, pad=20)
    save(fig, "00_ozet_metrikler.png")


def main() -> None:
    print("Grafikler uretiliyor...")
    chart_key_metrics()
    chart_category_pie()
    chart_top_subcategories()
    chart_tenure_complaints()
    chart_tenure_distribution()
    chart_agent_diversity()
    chart_complaints_trend()
    print(f"Tamamlandi: {CHART_DIR}")


if __name__ == "__main__":
    main()

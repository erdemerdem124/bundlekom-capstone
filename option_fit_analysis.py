"""Dokumandaki tum capstone seceneklerini veri sinyalleriyle puanla."""

from __future__ import annotations

import gzip
import json
import math
import re
from collections import Counter, defaultdict
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent / "data"
OUTPUT_DIR = Path(__file__).resolve().parent / "output"


def jsonl(path: Path):
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                yield json.loads(line)


def load_reference_docs(path: Path) -> list[dict]:
    text = gzip.open(path, "rt", encoding="utf-8").read()
    docs: list[dict] = []
    buf = ""
    depth = 0
    for char in text:
        buf += char
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                docs.append(json.loads(buf.strip()))
                buf = ""
    return docs


def pearson(xs: list[float], ys: list[float]) -> float:
    if not xs:
        return 0.0
    mx = sum(xs) / len(xs)
    my = sum(ys) / len(ys)
    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    den = math.sqrt(sum((x - mx) ** 2 for x in xs) * sum((y - my) ** 2 for y in ys))
    return num / den if den else 0.0


def score_option(
    name: str,
    group: str,
    business: int,
    data_ready: int,
    doc_fit: int,
    feasibility: int,
    differentiator: int,
    notes: str,
) -> dict:
    total = business + data_ready + doc_fit + feasibility + differentiator
    return {
        "option": name,
        "group": group,
        "business_value": business,
        "data_readiness": data_ready,
        "document_alignment": doc_fit,
        "feasibility": feasibility,
        "differentiation": differentiator,
        "total_score": total,
        "notes": notes,
    }


def main() -> None:
    OUTPUT_DIR.mkdir(exist_ok=True)

    customers = {row["customer_id"]: row for row in jsonl(DATA_DIR / "customer.json.gz")}

    spend: dict[int, list[tuple[str, float, float]]] = defaultdict(list)
    sample_usage: list[float] = []
    sample_bill: list[float] = []
    for row in jsonl(DATA_DIR / "customer_spending.json.gz"):
        spend[row["customer_id"]].append(
            (row["billing_year_month"], row["bill_amount"], row["data_usage"])
        )
        if len(sample_usage) < 50_000:
            sample_usage.append(row["data_usage"])
            sample_bill.append(row["bill_amount"])

    for customer_id in spend:
        spend[customer_id].sort()

    churn_like = sum(1 for rows in spend.values() if max(month for month, _, _ in rows) != "202512")
    active_dec_2025 = len(spend) - churn_like
    bill_usage_corr = pearson(sample_usage, sample_bill)

    billing_complaints = {
        (row["customer_id"], row["billing_year_month"])
        for row in jsonl(DATA_DIR / "customer_complaints.json.gz")
        if row["problem_category"] == "billing"
    }

    bill_jumps = 0
    bill_jumps_with_billing_complaint = 0
    for customer_id, rows in list(spend.items())[:80_000]:
        for index in range(1, len(rows)):
            previous = rows[index - 1]
            current = rows[index]
            if current[1] > previous[1] * 1.25 and (current[1] - previous[1]) > 5:
                bill_jumps += 1
                if (customer_id, current[0]) in billing_complaints:
                    bill_jumps_with_billing_complaint += 1

    quarter_categories: dict[tuple[int, str], set[str]] = defaultdict(set)
    category_counts: Counter[str] = Counter()
    subcategory_counts: Counter[str] = Counter()
    agent_first: Counter[str] = Counter()
    seen = 0
    for row in jsonl(DATA_DIR / "customer_complaints.json.gz"):
        year_month = row["billing_year_month"]
        quarter = year_month[:4] + "Q" + str((int(year_month[4:6]) - 1) // 3 + 1)
        quarter_categories[(row["customer_id"], quarter)].add(row["problem_category"])
        category_counts[row["problem_category"]] += 1
        subcategory_counts[row["problem_subcategory"]] += 1
        for turn in row["chat_history"]:
            if turn["site"] == "agent":
                agent_first[turn["text"]] += 1
                break
        seen += 1
        if seen >= 100_000:
            break

    multi_category_quarters = sum(1 for values in quarter_categories.values() if len(values) >= 2)
    avg_categories_per_quarter = (
        sum(len(values) for values in quarter_categories.values()) / len(quarter_categories)
        if quarter_categories
        else 0
    )

    docs = load_reference_docs(DATA_DIR / "reference_material.json.gz")
    subcategory_to_doc: Counter[str] = Counter()
    for doc in docs:
        match = re.search(r"'([^']+)' sorununun", doc["content"])
        if match:
            subcategory_to_doc[match.group(1)] += 1

    complaint_subcategories = set(subcategory_counts)
    mapped_subcategories = complaint_subcategories.intersection(subcategory_to_doc)
    top5_agent_share = sum(count for _, count in agent_first.most_common(5)) / sum(agent_found.values()) if (agent_found := agent_first) else 0

    signals = {
        "customers": len(customers),
        "churn_like_pct": round(churn_like / len(spend) * 100, 1),
        "active_dec_2025": active_dec_2025,
        "bill_usage_correlation": round(bill_usage_corr, 3),
        "bill_jumps_sample": bill_jumps,
        "bill_jump_billing_complaint_overlap": bill_jumps_with_billing_complaint,
        "multi_category_quarters": multi_category_quarters,
        "avg_categories_per_customer_quarter": round(avg_categories_per_quarter, 2),
        "top_complaint_category": category_counts.most_common(1)[0],
        "reference_docs": len(docs),
        "subcategories_with_doc": len(mapped_subcategories),
        "unique_agent_templates_100k": len(agent_first),
        "agent_top5_share_pct": round(top5_agent_share * 100, 1),
    }

    options = [
        score_option(
            "RAG Evaluation Harness (precision@k)",
            "RAG",
            business=8,
            data_ready=10,
            doc_fit=10,
            feasibility=9,
            differentiator=8,
            notes="39 alt kategori + 1000 dokuman + ground-truth etiket var. Dokumanin RAG icin en net baslangic noktasi.",
        ),
        score_option(
            "Agent Copilot (SOP-grounded cevap)",
            "LLM + RAG",
            business=10,
            data_ready=9,
            doc_fit=9,
            feasibility=7,
            differentiator=9,
            notes="Agent yanitlari cok tekrarli (~29 sablon). SOP ile zenginlestirme acik is degeri.",
        ),
        score_option(
            "Billing / Bundle kok neden EDA + kohort",
            "Classical / EDA",
            business=10,
            data_ready=10,
            doc_fit=8,
            feasibility=10,
            differentiator=6,
            notes="Billing sikayetleri baskin. Is birimine en hizli sunulabilir; teknik derinlik dusuk.",
        ),
        score_option(
            "Churn prediction (ML tabular)",
            "ML",
            business=9,
            data_ready=9,
            doc_fit=8,
            feasibility=8,
            differentiator=7,
            notes=f"Churn-benzeri oran %{signals['churn_like_pct']}. Tenure + sikayet + harcama feature'lari guclu.",
        ),
        score_option(
            "Anomali: fatura sicramasi -> billing sikayeti",
            "ML",
            business=9,
            data_ready=8,
            doc_fit=7,
            feasibility=8,
            differentiator=8,
            notes="Bill jump sonrasi billing sikayeti overlap var; bundle/fatura hikayesine oturuyor.",
        ),
        score_option(
            "Complaint auto-summarizer (LLM)",
            "LLM",
            business=7,
            data_ready=10,
            doc_fit=7,
            feasibility=8,
            differentiator=5,
            notes="2M chat var ama is etkisi ozetten tek basina dusuk; copilot/triage'a gore zayif.",
        ),
        score_option(
            "Auto-triage & routing (LLM/classifier)",
            "LLM / ML",
            business=8,
            data_ready=10,
            doc_fit=8,
            feasibility=8,
            differentiator=6,
            notes="Ground-truth category/subcategory mevcut; iyi benchmark ama capstone'ta sürpriz dusuk.",
        ),
        score_option(
            "Sentiment / frustration -> churn risk (LLM)",
            "LLM",
            business=8,
            data_ready=9,
            doc_fit=7,
            feasibility=6,
            differentiator=7,
            notes="Tenure arttikca sikayet artiyor; LLM maliyeti ve subjektif skor zayif taraf.",
        ),
        score_option(
            "Support assistant (full RAG bot)",
            "RAG",
            business=9,
            data_ready=9,
            doc_fit=10,
            feasibility=6,
            differentiator=7,
            notes="Evaluation harness'in uzerine insa edilir; tek basina capstone icin genis kapsam.",
        ),
        score_option(
            "Self-service FAQ bot + deflection",
            "RAG",
            business=8,
            data_ready=8,
            doc_fit=8,
            feasibility=6,
            differentiator=6,
            notes="KB var ama deflection olcum verisi yok; etki iddia etmek zor.",
        ),
        score_option(
            "Complaint text classifier (transformer)",
            "ML",
            business=7,
            data_ready=10,
            doc_fit=7,
            feasibility=7,
            differentiator=4,
            notes="Veri bol ama bootcamp'te cok gorulen, is hikayesi zayif proje.",
        ),
        score_option(
            "Customer segmentation (embeddings)",
            "ML",
            business=7,
            data_ready=8,
            doc_fit=6,
            feasibility=7,
            differentiator=5,
            notes="200K musteri iyi ama is karari net degil; EDA'dan turetilmeli.",
        ),
        score_option(
            "Regression: bill_amount ~ usage + city + age",
            "Classical",
            business=5,
            data_ready=9,
            doc_fit=7,
            feasibility=9,
            differentiator=3,
            notes=f"Korelasyon {signals['bill_usage_correlation']} — bundle fiyatlandirmayi aciklamaz, egzersiz gibi kalir.",
        ),
        score_option(
            "Logistic regression churn baseline",
            "Classical",
            business=8,
            data_ready=9,
            doc_fit=8,
            feasibility=9,
            differentiator=5,
            notes="Yorumlanabilir baseline; modern churn modelinin altina konabilir.",
        ),
        score_option(
            "Time-series forecasting (usage/bill)",
            "Classical",
            business=6,
            data_ready=7,
            doc_fit=7,
            feasibility=7,
            differentiator=4,
            notes="Irregular time series (eksik aylar) nedeniyle ekstra is; is hikayesi orta.",
        ),
        score_option(
            "Association analysis (category co-occurrence)",
            "Classical / EDA",
            business=7,
            data_ready=9,
            doc_fit=8,
            feasibility=9,
            differentiator=6,
            notes=f"Ayni ceyrekte coklu kategori: {multi_category_quarters:,} vaka — bundle etkisini destekler.",
        ),
        score_option(
            "Agent tutarlilik denetimi (SOP uyum skoru)",
            "Custom / Analytics",
            business=10,
            data_ready=10,
            doc_fit=8,
            feasibility=8,
            differentiator=10,
            notes="Dokumanda adi gecmese de verinin en guclu gizli problemi: 29 agent sablonu, SOP uygulanmiyor.",
        ),
    ]

    options.sort(key=lambda row: row["total_score"], reverse=True)

    with open(OUTPUT_DIR / "option_fit_scores.json", "w", encoding="utf-8") as handle:
        json.dump({"signals": signals, "options": options}, handle, ensure_ascii=False, indent=2)

    print("VERI SINYALLERI")
    for key, value in signals.items():
        print(f"  {key}: {value}")

    print("\nDOKUMANDAKI SECENEKLER — UYGUNLUK SIRASI\n")
    for index, row in enumerate(options, start=1):
        print(
            f"{index:2}. [{row['group']}] {row['option']} — {row['total_score']}/50"
        )
        print(f"    {row['notes']}")


if __name__ == "__main__":
    main()

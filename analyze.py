"""Capstone: Hayali Operator — is birimi problem tablosu ve analiz."""

from __future__ import annotations

import gzip
import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent / "data"
OUTPUT_DIR = Path(__file__).resolve().parent / "output"


def load_jsonl_gz(path: Path):
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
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


@dataclass
class ProblemFrame:
    title: str
    why_it_matters: str
    evidence: str
    what_to_do: str


def main() -> None:
    OUTPUT_DIR.mkdir(exist_ok=True)

    customers = list(load_jsonl_gz(DATA_DIR / "customer.json.gz"))
    unique_customers = {row["customer_id"] for row in customers}

    spend_by_customer: dict[int, set[str]] = defaultdict(set)
    for row in load_jsonl_gz(DATA_DIR / "customer_spending.json.gz"):
        spend_by_customer[row["customer_id"]].add(row["billing_year_month"])

    months_per_customer = {cid: len(months) for cid, months in spend_by_customer.items()}
    full_tenure = sum(1 for count in months_per_customer.values() if count == 36)

    complaints_by_subcat: Counter[tuple[str, str]] = Counter()
    complaints_by_month: Counter[str] = Counter()
    agent_first_responses: dict[str, set[str]] = defaultdict(set)
    complaints_by_customer: Counter[int] = Counter()
    billing_by_customer: Counter[int] = Counter()

    for row in load_jsonl_gz(DATA_DIR / "customer_complaints.json.gz"):
        key = (row["problem_category"], row["problem_subcategory"])
        complaints_by_subcat[key] += 1
        complaints_by_month[row["billing_year_month"]] += 1
        complaints_by_customer[row["customer_id"]] += 1
        if row["problem_category"] == "billing":
            billing_by_customer[row["customer_id"]] += 1
        for turn in row["chat_history"]:
            if turn["site"] == "agent":
                agent_first_responses[row["problem_subcategory"]].add(turn["text"])
                break

    docs = load_reference_docs(DATA_DIR / "reference_material.json.gz")
    subcat_to_doc: dict[str, list[str]] = defaultdict(list)
    for doc in docs:
        match = re.search(r"'([^']+)' sorununun", doc["content"])
        if match:
            subcat_to_doc[match.group(1)].append(doc["document_id"])

    tenure_buckets = {
        "1-6 ay": [],
        "7-12 ay": [],
        "13-24 ay": [],
        "25-35 ay": [],
        "36 ay (tam)": [],
    }
    for customer_id, month_count in months_per_customer.items():
        complaint_count = complaints_by_customer.get(customer_id, 0)
        if month_count == 36:
            tenure_buckets["36 ay (tam)"].append(complaint_count)
        elif month_count <= 6:
            tenure_buckets["1-6 ay"].append(complaint_count)
        elif month_count <= 12:
            tenure_buckets["7-12 ay"].append(complaint_count)
        elif month_count <= 24:
            tenure_buckets["13-24 ay"].append(complaint_count)
        else:
            tenure_buckets["25-35 ay"].append(complaint_count)

    billing_subcats = [
        (cat, sub, count)
        for (cat, sub), count in complaints_by_subcat.most_common()
        if cat == "billing"
    ]

    agent_diversity = [
        {
            "subcategory": subcat,
            "complaints": complaints_by_subcat[(cat, subcat)],
            "unique_first_agent_responses": len(agent_first_responses[subcat]),
        }
        for cat, subcat in complaints_by_subcat
    ]
    agent_diversity.sort(key=lambda row: row["complaints"], reverse=True)

    summary = {
        "customers_total": len(unique_customers),
        "billing_months_expected": 36,
        "billing_month_range": ["202301", "202512"],
        "customers_with_full_36_months": full_tenure,
        "customers_with_partial_history": len(months_per_customer) - full_tenure,
        "complaint_records_total": sum(complaints_by_subcat.values()),
        "complaint_subcategories": len(complaints_by_subcat),
        "complaint_categories": len({cat for cat, _ in complaints_by_subcat}),
        "reference_documents": len(docs),
        "reference_subcategories_covered": len(subcat_to_doc),
        "unique_agent_response_templates_global": len(
            {text for texts in agent_first_responses.values() for text in texts}
        ),
    }

    problems = [
        ProblemFrame(
            title="1. Bundle / faturalama sikayeti domine ediyor",
            why_it_matters="Musteri 'bundle tek parca, cikinca hepsi gidiyor, prepare calismiyor' diyor; gelir ve churn riski burada.",
            evidence=f"4 billing alt kategori toplam sikayetlerin ~%27'si ({sum(c for _, _, c in billing_subcats):,} kayit).",
            what_to_do="Bundle sozlesme, fatura kalemi ve sikayet metnini ayni dilde eslestir; plan_mismatch ve unexpected_fee icin standart cozum yolu.",
        ),
        ProblemFrame(
            title="2. Agent tutarsizligi — ayni soruna farkli muamele",
            why_it_matters="Kimine teknik ekip, kimine iade, kimine modem reseti; musteri deneyimi adaletsiz ve tekrar arama yaratiyor.",
            evidence=f"Tum veride yalnizca {summary['unique_agent_response_templates_global']} farkli ilk agent yaniti var; billing'de alt kategori basina ~29 sablon.",
            what_to_do="Abone + ay + alt kategori bazinda 'hangi agent ne dedi' matrisi; 1000 dokumanla uyum skoru.",
        ),
        ProblemFrame(
            title="3. 36 ay veri yok sanilmasi — eksik veri degil, omur",
            why_it_matters="Yanlis analiz 'kayip veri' diye alarm uretir; gercekte churn ve yeni abonelik.",
            evidence=f"{summary['customers_with_partial_history']:,} abonede 36 ay yok; {full_tenure:,} abonede tam 36 ay var. Ay dagilimi 1-36 arasi yayili.",
            what_to_do="Tenure-normalize metrik: sikayet/abone/aktif ay; kohort analizi.",
        ),
        ProblemFrame(
            title="4. Bilgi tabani var ama sahada uygulanmiyor",
            why_it_matters="1000 markdown SOP disari verilmiyor; agentlar serbest konusuyor.",
            evidence=f"{len(docs)} dokuman, {len(subcat_to_doc)} alt kategori eslemesi; chat'lerde prosedur disi genel cumleler.",
            what_to_do="Her sikayet icin 'uygun dokuman + uygun adim' onerisi; agent KPI: SOP uyumu.",
        ),
    ]

    with open(OUTPUT_DIR / "executive_summary.json", "w", encoding="utf-8") as handle:
        json.dump(summary, handle, ensure_ascii=False, indent=2)

    with open(OUTPUT_DIR / "complaints_by_subcategory.csv", "w", encoding="utf-8") as handle:
        handle.write("category,subcategory,count\n")
        for (cat, sub), count in complaints_by_subcat.most_common():
            handle.write(f"{cat},{sub},{count}\n")

    with open(OUTPUT_DIR / "tenure_vs_complaints.csv", "w", encoding="utf-8") as handle:
        handle.write("tenure_bucket,customers,avg_complaints\n")
        for bucket, values in tenure_buckets.items():
            avg = sum(values) / len(values) if values else 0
            handle.write(f"{bucket},{len(values)},{avg:.2f}\n")

    with open(OUTPUT_DIR / "agent_response_diversity.csv", "w", encoding="utf-8") as handle:
        handle.write("subcategory,complaints,unique_first_responses\n")
        for row in agent_diversity[:20]:
            handle.write(
                f"{row['subcategory']},{row['complaints']},{row['unique_first_agent_responses']}\n"
            )

    print("=" * 70)
    print("HAYALI OPERATOR — CAPSTONE IS PROBLEMI OZETI")
    print("=" * 70)
    for key, value in summary.items():
        print(f"  {key}: {value:,}" if isinstance(value, int) else f"  {key}: {value}")

    print("\n--- ONCELIKLI PROBLEM TABLOSU (IS BIRIMI) ---\n")
    for problem in problems:
        print(problem.title)
        print(f"  Neden onemli : {problem.why_it_matters}")
        print(f"  Kanit        : {problem.evidence}")
        print(f"  Onerilen adim: {problem.what_to_do}\n")

    print("--- TENURE vs SIKAYET ---")
    for bucket, values in tenure_buckets.items():
        avg = sum(values) / len(values) if values else 0
        print(f"  {bucket:12} | abone: {len(values):>6} | ort. sikayet: {avg:.2f}")

    print("\n--- TOP 10 SIKAYET ALT KATEGORISI ---")
    for (cat, sub), count in complaints_by_subcat.most_common(10):
        print(f"  {cat}/{sub}: {count:,}")

    print(f"\nCikti dosyalari: {OUTPUT_DIR}")


if __name__ == "__main__":
    main()

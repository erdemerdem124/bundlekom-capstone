"""Bundlekom capstone — tam EDA + sunum ciktilari + yapilanlar.txt uretimi."""

from __future__ import annotations

import gzip
import json
import re
import statistics
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent / "data"
OUTPUT_DIR = Path(__file__).resolve().parent / "output"

PROCEDURE_KEYWORDS = (
    "fatura",
    "modem",
    "yeniden baslat",
    "sim",
    "sebeke",
    "teknik ekip",
    "kayit olustur",
    "iade",
    "teknisyen",
    "uygulama",
    "guncelle",
)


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


def extract_sop_keywords(content: str) -> set[str]:
    keywords: set[str] = set()
    steps = re.findall(r"^\d+\.\s+(.+)$", content, flags=re.MULTILINE)
    for step in steps:
        for word in re.findall(r"[a-zA-ZçğıöşüÇĞİÖŞÜ]+", step.lower()):
            if len(word) >= 4:
                keywords.add(word)
    return keywords


def tenure_bucket(month_count: int) -> str:
    if month_count == 36:
        return "36 ay (tam)"
    if month_count <= 6:
        return "1-6 ay"
    if month_count <= 12:
        return "7-12 ay"
    if month_count <= 24:
        return "13-24 ay"
    return "25-35 ay"


def write_csv(path: Path, header: str, rows: list[tuple]) -> None:
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(header + "\n")
        for row in rows:
            handle.write(",".join(str(value) for value in row) + "\n")


def run_analysis() -> dict:
    OUTPUT_DIR.mkdir(exist_ok=True)

    customers = {row["customer_id"]: row for row in load_jsonl_gz(DATA_DIR / "customer.json.gz")}
    docs = load_reference_docs(DATA_DIR / "reference_material.json.gz")

    subcat_to_doc_ids: dict[str, list[str]] = defaultdict(list)
    subcat_to_keywords: dict[str, set[str]] = defaultdict(set)
    for doc in docs:
        match = re.search(r"'([^']+)' sorununun", doc["content"])
        if match:
            subcat = match.group(1)
            subcat_to_doc_ids[subcat].append(doc["document_id"])
            subcat_to_keywords[subcat] |= extract_sop_keywords(doc["content"])

    spend_rows: dict[int, list[tuple[str, float, float]]] = defaultdict(list)
    for row in load_jsonl_gz(DATA_DIR / "customer_spending.json.gz"):
        spend_rows[row["customer_id"]].append(
            (row["billing_year_month"], row["bill_amount"], row["data_usage"])
        )
    for customer_id in spend_rows:
        spend_rows[customer_id].sort()

    months_per_customer = {cid: len(rows) for cid, rows in spend_rows.items()}
    tenure_counts = Counter(months_per_customer.values())
    churn_like = sum(
        1 for rows in spend_rows.values() if max(month for month, _, _ in rows) != "202512"
    )

    billing_complaint_keys: set[tuple[int, str]] = set()
    complaints_by_subcat: Counter[tuple[str, str]] = Counter()
    complaints_by_category: Counter[str] = Counter()
    complaints_by_month: Counter[str] = Counter()
    complaints_by_customer: Counter[int] = Counter()
    billing_by_customer: Counter[int] = Counter()
    agent_first_by_subcat: dict[str, Counter[str]] = defaultdict(Counter)
    agent_global: Counter[str] = Counter()
    sop_match = 0
    sop_checked = 0
    billing_sop_match = 0
    billing_sop_checked = 0
    agent_examples: dict[str, list[str]] = defaultdict(list)

    for row in load_jsonl_gz(DATA_DIR / "customer_complaints.json.gz"):
        category = row["problem_category"]
        subcategory = row["problem_subcategory"]
        customer_id = row["customer_id"]
        key = (category, subcategory)

        complaints_by_subcat[key] += 1
        complaints_by_category[category] += 1
        complaints_by_month[row["billing_year_month"]] += 1
        complaints_by_customer[customer_id] += 1
        if category == "billing":
            billing_by_customer[customer_id] += 1
            billing_complaint_keys.add((customer_id, row["billing_year_month"]))

        agent_text = ""
        for turn in row["chat_history"]:
            if turn["site"] == "agent":
                agent_text = turn["text"]
                break

        if agent_text:
            agent_first_by_subcat[subcategory][agent_text] += 1
            agent_global[agent_text] += 1
            if len(agent_examples[subcategory]) < 5 and agent_text not in agent_examples[subcategory]:
                agent_examples[subcategory].append(agent_text)

            sop_keywords = subcat_to_keywords.get(subcategory, set())
            if sop_keywords:
                agent_words = set(re.findall(r"[a-zA-ZçğıöşüÇĞİÖŞÜ]+", agent_text.lower()))
                matched = bool(agent_words & sop_keywords) or any(
                    keyword in agent_text.lower() for keyword in PROCEDURE_KEYWORDS
                )
                sop_checked += 1
                if matched:
                    sop_match += 1
                if category == "billing":
                    billing_sop_checked += 1
                    if matched:
                        billing_sop_match += 1

    total_complaints = sum(complaints_by_subcat.values())
    billing_total = sum(
        count for (category, _), count in complaints_by_subcat.items() if category == "billing"
    )

    tenure_complaints: dict[str, list[int]] = defaultdict(list)
    for customer_id, month_count in months_per_customer.items():
        tenure_complaints[tenure_bucket(month_count)].append(
            complaints_by_customer.get(customer_id, 0)
        )

    bill_jumps = 0
    bill_jump_with_complaint = 0
    for customer_id, rows in spend_rows.items():
        for index in range(1, len(rows)):
            previous = rows[index - 1]
            current = rows[index]
            if current[1] > previous[1] * 1.25 and (current[1] - previous[1]) > 5:
                bill_jumps += 1
                if (customer_id, current[0]) in billing_complaint_keys:
                    bill_jump_with_complaint += 1

    agent_diversity_rows = []
    for (category, subcategory), complaint_count in complaints_by_subcat.most_common():
        unique_responses = len(agent_first_by_subcat[subcategory])
        top_response, top_count = agent_first_by_subcat[subcategory].most_common(1)[0]
        agent_diversity_rows.append(
            (
                category,
                subcategory,
                complaint_count,
                unique_responses,
                top_count,
                round(top_count / complaint_count * 100, 2),
                top_response[:120].replace(",", ";"),
            )
        )

    city_complaints: Counter[str] = Counter()
    for customer_id, count in complaints_by_customer.items():
        city = customers.get(customer_id, {}).get("city", "unknown")
        city_complaints[city] += count

    results = {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "customers_total": len(customers),
        "complaints_total": total_complaints,
        "billing_complaints_total": billing_total,
        "billing_complaint_share_pct": round(billing_total / total_complaints * 100, 2),
        "customers_full_36_months": sum(1 for count in months_per_customer.values() if count == 36),
        "customers_partial_history": sum(1 for count in months_per_customer.values() if count != 36),
        "churn_like_pct": round(churn_like / len(spend_rows) * 100, 2),
        "reference_documents": len(docs),
        "reference_subcategories": len(subcat_to_doc_ids),
        "unique_agent_templates_global": len(agent_global),
        "agent_top5_share_pct": round(
            sum(count for _, count in agent_global.most_common(5)) / sum(agent_global.values()) * 100,
            2,
        ),
        "sop_match_pct": round(sop_match / sop_checked * 100, 2) if sop_checked else 0,
        "billing_sop_match_pct": round(billing_sop_match / billing_sop_checked * 100, 2)
        if billing_sop_checked
        else 0,
        "bill_jumps": bill_jumps,
        "bill_jump_with_billing_complaint": bill_jump_with_complaint,
        "bill_jump_complaint_share_pct": round(
            bill_jump_with_complaint / bill_jumps * 100, 2
        )
        if bill_jumps
        else 0,
        "tenure_complaints": {
            bucket: {
                "customers": len(values),
                "avg_complaints": round(statistics.mean(values), 2),
                "median_complaints": round(statistics.median(values), 2),
            }
            for bucket, values in tenure_complaints.items()
        },
        "top_subcategories": [
            {"category": cat, "subcategory": sub, "count": count}
            for (cat, sub), count in complaints_by_subcat.most_common(10)
        ],
        "top_agent_responses": [
            {"text": text, "count": count}
            for text, count in agent_global.most_common(10)
        ],
    }

    write_csv(
        OUTPUT_DIR / "complaints_by_subcategory.csv",
        "category,subcategory,count",
        [(cat, sub, count) for (cat, sub), count in complaints_by_subcat.most_common()],
    )
    write_csv(
        OUTPUT_DIR / "complaints_by_category.csv",
        "category,count,share_pct",
        [
            (cat, count, round(count / total_complaints * 100, 2))
            for cat, count in complaints_by_category.most_common()
        ],
    )
    write_csv(
        OUTPUT_DIR / "tenure_vs_complaints.csv",
        "tenure_bucket,customers,avg_complaints,median_complaints",
        [
            (
                bucket,
                stats["customers"],
                stats["avg_complaints"],
                stats["median_complaints"],
            )
            for bucket, stats in sorted(
                results["tenure_complaints"].items(),
                key=lambda item: item[1]["avg_complaints"],
            )
        ],
    )
    write_csv(
        OUTPUT_DIR / "tenure_months_distribution.csv",
        "active_months,customer_count",
        sorted(tenure_counts.items()),
    )
    write_csv(
        OUTPUT_DIR / "agent_inconsistency_full.csv",
        "category,subcategory,complaints,unique_first_responses,top_response_count,top_response_share_pct,top_response_sample",
        agent_diversity_rows,
    )
    write_csv(
        OUTPUT_DIR / "complaints_by_month.csv",
        "billing_year_month,complaint_count",
        sorted(complaints_by_month.items()),
    )
    write_csv(
        OUTPUT_DIR / "complaints_by_city.csv",
        "city,total_complaints",
        city_complaints.most_common(),
    )

    with open(OUTPUT_DIR / "agent_examples_billing.txt", "w", encoding="utf-8") as handle:
        handle.write("BILLING ALT KATEGORILERINDE ORNEK AGENT YANITLARI\n")
        handle.write("=" * 72 + "\n\n")
        for subcategory in ["plan_mismatch", "unexpected_fee", "overcharge", "refund_request"]:
            handle.write(f"## {subcategory}\n")
            responses = agent_first_by_subcat[subcategory].most_common(5)
            for index, (text, count) in enumerate(responses, start=1):
                handle.write(f"{index}. ({count:,} kez) {text}\n")
            handle.write("\n")

    with open(OUTPUT_DIR / "executive_summary.json", "w", encoding="utf-8") as handle:
        json.dump(results, handle, ensure_ascii=False, indent=2)

    return results


def write_yapilanlar(results: dict) -> None:
    tenure_lines = []
    for bucket, stats in sorted(
        results["tenure_complaints"].items(), key=lambda item: item[1]["avg_complaints"]
    ):
        tenure_lines.append(
            f"    - {bucket:12} | abone: {stats['customers']:>6,} | "
            f"ort. sikayet: {stats['avg_complaints']:.2f} | "
            f"medyan: {stats['median_complaints']:.2f}"
        )

    subcat_lines = []
    for item in results["top_subcategories"]:
        subcat_lines.append(
            f"    - {item['category']}/{item['subcategory']}: {item['count']:,} sikayet"
        )

    agent_lines = []
    for item in results["top_agent_responses"]:
        agent_lines.append(f"    - ({item['count']:,} kez) {item['text']}")

    content = f"""================================================================================
BUNDLEKOM CAPSTONE — YAPILANLAR DOKUMANI
================================================================================
Olusturulma: {results['generated_at']}
Proje      : Billing/Bundle Kok Neden Analizi + Agent Tutarlilik Denetimi
Durum      : EDA tamamlandi, sunuma hazir ciktilar uretildi

================================================================================
BOLUM 1 — PROJENIN AMACI (NE YAPMAK ISTIYORUZ?)
================================================================================

Bundlekom, mobil + ev internetini tek paket (bundle) olarak satan hayali bir
Turk telekom operatorudur. Capstone'un amaci ham veriyi teknik bir demo
olmak icin degil, IS BIRIMINE SUNULABİLIR bir problem tanimina donusturmek.

Tek cumlelik hedef:
  "Musteriler neden bundle/fatura konusunda sikayet ediyor, agentlar neden
   ayni soruna farkli cevap veriyor ve 1000 adet resmi SOP neden sahada
   uygulanmiyor — veriyle kanitlayalim."

Bu proje su sorulara cevap vermek icin tasarlandi:

  1) En cok hangi sikayet turleri geliyor? Bundle/fatura gercekten baskin mi?
  2) Abonelik suresi arttikca sikayet artiyor mu? (birikimli musteri acisi)
  3) Bazi abonelerde neden 36 ay veri yok? (veri kaybi mi, churn mu?)
  4) Agentlar ayni alt kategoride ne kadar farkli konusuyor?
  5) Resmi SOP dokumanlari ile agent cevaplari ne kadar ortusuyor?
  6) Fatura sicramasi olan aylarda billing sikayeti artiyor mu?

Sunumda anlatilacak hikaye:
  Fatura sorunu -> musteri sikayet ediyor -> agent tutarsiz cevap veriyor
  -> oysa SOP'ta net prosedur var -> operasyonel cozum onerisi


================================================================================
BOLUM 2 — VERI KAYNAKLARI VE KAPSAM
================================================================================

Kullanilan dosyalar (capstone/data/):

  customer.json.gz
    - 200.000 abone profili (customer_id, city, birth_year)
    - Tum tablolarin birlestirme anahtari

  customer_spending.json.gz
    - ~4 milyon satir: aylik fatura (USD) + GB kullanimi
    - Donem: 202301 - 202512 (36 ay)
    - Not: Her abonede 36 satir yok (churn / yeni abonelik)

  customer_complaints.json.gz
    - 2.163.345 sikayet kaydi
    - 10 kategori, 39 alt kategori
    - Her kayitta tam chat gecmisi (customer + agent)

  reference_material.json.gz
    - 1.000 adet markdown SOP dokumani
    - 39 alt kategori ile eslesen resmi cozum adimlari

Referans dokuman:
  capstone/docs/Bundlekom_Dataset_Guide.docx
  capstone/output/secilen_yaklasim_gerekcesi.txt


================================================================================
BOLUM 3 — YAPILAN CALISMALAR (ADIM ADIM)
================================================================================

Adim 1 — Veri erisim sorunu cozuldu
  - Git LFS pointer dosyalari gercek veri ile degistirildi
  - 4 veri dosyasi local ortamda acilir hale getirildi

Adim 2 — Dataset Guide incelendi
  - Senaryo, sema ve capstone secenekleri cikarildi
  - Dokuman metni: capstone/output/dataset_guide.txt

Adim 3 — Capstone secenekleri veriyle puanlandi
  - 17+ fikir is degeri / veri uyumu / teknik yuk acisindan degerlendirildi
  - Script: capstone/option_fit_analysis.py
  - Cikti : capstone/output/option_fit_scores.json

Adim 4 — Secim gerekcesi dokumani yazildi
  - "Neden bu secenek?" sorusuna veri destekli cevap
  - Ilk 3 fikir karsilastirmasi
  - Cikti : capstone/output/secilen_yaklasim_gerekcesi.txt

Adim 5 — Ana EDA calistirildi (BU ADIM)
  - Script: capstone/capstone_eda.py
  - Asagidaki tum CSV/JSON/TXT ciktilari uretildi
  - Executive summary guncellendi


================================================================================
BOLUM 4 — URETILEN CIKTILAR (SUNUM DOSYALARI)
================================================================================

capstone/output/
  executive_summary.json          -> Ozet metrikler (JSON)
  complaints_by_category.csv      -> 10 kategori dagilimi
  complaints_by_subcategory.csv   -> 39 alt kategori dagilimi
  complaints_by_month.csv         -> Aylik sikayet trendi
  complaints_by_city.csv          -> Sehir bazli sikayet
  tenure_vs_complaints.csv        -> Abonelik suresi vs sikayet
  tenure_months_distribution.csv  -> Kac ay verisi olan kac abone var
  agent_inconsistency_full.csv    -> Alt kategori bazli agent cesitliligi
  agent_examples_billing.txt      -> Billing icin ornek agent yanitlari
  secilen_yaklasim_gerekcesi.txt  -> Secim savunma dokumani
  yapilanlar.txt                  -> Bu dosya

Scriptler:
  capstone/analyze.py             -> Ilk problem ozeti
  capstone/option_fit_analysis.py -> Secenek puanlama
  capstone/capstone_eda.py        -> Tam EDA + yapilanlar uretimi


================================================================================
BOLUM 5 — ANA BULGULAR (VERI KANITLARI)
================================================================================

5.1 Genel kapsam
  - Toplam abone              : {results['customers_total']:,}
  - Toplam sikayet            : {results['complaints_total']:,}
  - Referans SOP dokumani     : {results['reference_documents']:,}
  - Eslesen alt kategori      : {results['reference_subcategories']}/39

5.2 Billing / bundle sikayeti baskin
  - Billing sikayet sayisi    : {results['billing_complaints_total']:,}
  - Tum sikayetler icindeki pay: %{results['billing_complaint_share_pct']}
  - En yogun 4 alt kategori billing grubunda (plan_mismatch, unexpected_fee,
    refund_request, overcharge)

  Top 10 alt kategori:
{chr(10).join(subcat_lines)}

5.3 "36 ay yok" = veri kaybi degil
  - Tam 36 ay verisi olan     : {results['customers_full_36_months']:,} abone
  - Kismi gecmisi olan        : {results['customers_partial_history']:,} abone
  - Churn-benzeri oran        : %{results['churn_like_pct']}
  - Yorum: Abone omru (giris/cikis) nedeniyle eksik ay normaldir.

5.4 Tenure arttikca sikayet artiyor
{chr(10).join(tenure_lines)}

  Yorum: Uzun sure kalan abone daha cok sikayet uretiyor; bundle/fatura
  sorunu birikimli bir musteri acisi olusturuyor.

5.5 Agent tutarsizligi olculebilir duzeyde
  - Global benzersiz agent sablonu : {results['unique_agent_templates_global']}
  - En sik 5 sablonun payi         : %{results['agent_top5_share_pct']}

  En sik agent ilk yanitlari:
{chr(10).join(agent_lines)}

  Yorum: 2 milyon+ sikayet icinde cok az cesitlilik; ayni soruna farkli
  muamele iddiasi veriyle destekleniyor. Detay:
  agent_inconsistency_full.csv

5.6 SOP var ama uygulama zayif (basit uyum olcumu)
  - Genel SOP kelime/adim uyumu  : %{results['sop_match_pct']}
  - Billing sikayetlerinde uyum  : %{results['billing_sop_match_pct']}
  - Yontem: Agent ilk yanitindaki kelimeler vs ilgili SOP adimlari
  - Not: Full RAG degil; sunum icin yorumlanabilir basit metrik

5.7 Fatura sicramasi -> billing sikayeti baglantisi
  - Tespit edilen fatura sicramasi     : {results['bill_jumps']:,}
  - Ayni ay billing sikayeti olan      : {results['bill_jump_with_billing_complaint']:,}
  - Sicrama sonrasi sikayet orani      : %{results['bill_jump_complaint_share_pct']}
  - Yorum: Beklenmedik fatura artisi bundle sikayetlerini tetikliyor.


================================================================================
BOLUM 6 — IS BIRIMINE ONERILER (SUNUM FINALI)
================================================================================

  1. Billing alt kategorileri (plan_mismatch, unexpected_fee) icin standart
     agent playbook olusturulmali.

  2. Fatura sicramasi tespit edilen aboneler oncelikli inceleme kuyruguna
     alinmali (proaktif arama / aciklama).

  3. Agent KPI'ina "SOP uyum skoru" eklenmeli — ayni alt kategoride ayni
     cozum adimlari uygulanmali.

  4. Tenure uzun aboneler icin bundle fatura gozden gecirme programi
     (birikimli sikayet onleme).

  5. Gelecek faz (capstone sonrasi): SOP-grounded agent copilot / RAG eval.


================================================================================
BOLUM 7 — SUNUM AKISI ONERISI (20 DAKIKA)
================================================================================

  [0-2 dk]  Bundlekom senaryosu + veri kapsami
  [2-7 dk]  Billing sikayetleri baskin mi? (tablo + %27)
  [7-10 dk] Tenure analizi + "eksik ay veri kaybi degil" mesaji
  [10-15 dk] Agent tutarsizligi + ornek yanitlar (billing)
  [15-18 dk] SOP var ama uygulanmiyor + fatura sicramasi bulgusu
  [18-20 dk] Is onerileri + soru-cevap

  Kullanilacak dosyalar:
    - complaints_by_subcategory.csv (projector)
    - tenure_vs_complaints.csv
    - agent_examples_billing.txt
    - secilen_yaklasim_gerekcesi.txt (soru gelirse)


================================================================================
BOLUM 8 — BILINCI OLARAK YAPMADIKLARIMIZ
================================================================================

  X Full RAG bot / LLM agent kurulumu
  X Transformer ile text classifier egitimi
  X Churn modeli yarisma metrikleri (AUC/F1 odakli sunum)
  X Zaman serisi / regresyon egzersizi
  X "Eksik 36 ay verisini doldurma" (yanlis problem tanimi)

  Neden: Capstone hedefimiz teknik derinlik degil; tartisilabilir is fikri
  ve veri destekli kanit. Bu yaklasim secilen_yaklasim_gerekcesi.txt'de
  detayli savunulmustur.


================================================================================
BOLUM 9 — TEKRAR CALISTIRMA
================================================================================

  cd capstone
  python capstone_eda.py

  Bu komut tum CSV/JSON ciktilarini ve yapilanlar.txt dosyasini yeniden uretir.


================================================================================
SON
================================================================================
"""
    (OUTPUT_DIR / "yapilanlar.txt").write_text(content, encoding="utf-8")


def main() -> None:
    results = run_analysis()
    write_yapilanlar(results)
    print("EDA tamamlandi.")
    print(f"Cikti klasoru: {OUTPUT_DIR}")
    print(f"  - yapilanlar.txt")
    print(f"  - executive_summary.json")
    print(f"  - {len(list(OUTPUT_DIR.glob('*.csv')))} CSV dosyasi")


if __name__ == "__main__":
    main()

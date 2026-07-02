# Bundlekom Capstone

Hayali Turk telekom operatoru **Bundlekom** icin capstone analizi:
billing/bundle sikayetleri, agent tutarsizligi ve SOP uyumu.

## Hizli baslangic

```bash
git lfs install
git lfs pull

pip install matplotlib   # grafikler icin (istege bagli)

python capstone_eda.py
python generate_charts.py
```

## Klasor yapisi

| Klasor / dosya | Aciklama |
|----------------|----------|
| `data/` | Ham veri (Git LFS, ~170 MB) |
| `docs/` | Bundlekom Dataset Guide |
| `capstone_eda.py` | Ana analiz scripti |
| `generate_charts.py` | Sunum grafikleri |
| `output/` | CSV, JSON, TXT ciktilar ve `charts/` |

## Okunmasi gereken dokumanlar

1. `output/yapilanlar.txt` — ne yaptik, bulgular
2. `output/secilen_yaklasim_gerekcesi.txt` — neden bu yaklasim
3. `output/sunum_slayt_taslagi.txt` — sunum metni

## Ana bulgular (ozet)

- Billing sikayetleri: ~%27
- Agent sablon cesitliligi: 29
- SOP uyum skoru (basit olcum): ~%35
- 36 ay eksik veri = churn, veri kaybi degil

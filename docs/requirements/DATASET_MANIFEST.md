# Dataset, Model & License Manifest

**Document ID:** `DATA-001`  
**Version:** `0.1.0` (Milestone 4 Baseline)  
**Storage Policy:** Place large public dataset archives on `D:\invoice_intel_data` (**206.30 GB free**) rather than `C:\` (**64.31 GB free**). Never commit raw PDFs/images or real/private invoices to Git.

---

## 1. Public Benchmark Datasets (Opt-In Only — No Auto-Download)

| Dataset | Purpose | Official Source URL | Version / Identifier | License | Permitted Usage | Download Date | Checksum (SHA-256) | Notes & Constraints |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **FATURA** | Multi-layout invoice parsing & template-disjoint extraction tests | https://zenodo.org/record/8261508 | DOI `10.5281/zenodo.10371464` (10,000 images, 50 layouts) | **CC BY 4.0** | Share & adapt (including commercial) with attribution | *Not downloaded* | *Record upon download* | Use small subset on Kaggle/Colab Free first. |
| **CORD-v2** | Real scanned receipt & line-item extraction benchmark | https://huggingface.co/datasets/naver-clova-ix/cord-v2 | `naver-clova-ix/cord-v2` | **CC BY 4.0** | Share & adapt (including commercial) with attribution | *Not downloaded* | *Record upon download* | Supplementary line-item robustness dataset. |
| **DocILE** | Real-world business invoice KILE & line-item extraction | https://docile.rossum.ai/ (Code: https://github.com/rossumai/docile) | Official portal release | **Code: MIT**; **Dataset: portal terms** | Verify & accept dataset-specific license on official Rossum portal before downloading | *Not downloaded* | *Record upon download* | Do not redistribute raw dataset; keep access-controlled. |
| **SROIE (ICDAR 2019)** | Noisy scanned receipt OCR & key-value robustness | https://rrc.cvc.uab.es/?ch=13 | ICDAR 2019 RRC Task 1–3 | **CC BY 4.0** | Share & adapt (including commercial) with attribution | *Not downloaded* | *Record upon download* | Use small subset for OCR noise stress tests. |

> **Verification note:** Sources and license metadata above were checked on `2027-01-01`. Before running batch downloads or commercial redistribution, re-verify the upstream page terms and fill in the exact **Download Date** and **SHA-256 checksum** columns.

---

## 2. Synthetic India-First AP Dataset (Generated Locally)

Generated reproducibly via `scripts/generate_synthetic_ap.py` using fictional company names, synthetic GSTINs, masked bank account identifiers, and independent seeds/templates.

| Split | Seed | Vendor Pool | PDF Templates | Purpose |
| --- | --- | --- | --- | --- |
| `dev` | `202701` (default) | `DEV_VENDORS` (6 fictional Indian suppliers) | `classic_corporate`, `modern_sidebar` | Baseline engineering, rule extraction dev, matching/duplicate/risk testing. |
| `golden_eval` | `909901` (default, independent) | `GOLDEN_VENDORS` (4 **disjoint** fictional Indian suppliers) | `compact_ledger` (**disjoint** layout!) | Held-out final evaluation — **never** tune rules or prompts repeatedly on this split. |

### Covered Business Scenarios (16 Classes)
1. `NORMAL_INTRA_STATE` — valid CGST + SGST invoice, perfect 3-way match
2. `NORMAL_INTER_STATE` — valid IGST invoice, perfect 3-way match
3. `INCORRECT_TOTAL` — Problem B (inflated grand total vs deterministic arithmetic)
4. `GST_RATE_VARIATION` — mixed Indian GST slabs (`5%`, `12%`, `18%`, `28%`)
5. `CREDIT_NOTE` — signed negative credit note referencing an original invoice
6. `EXACT_DUPLICATE` — byte-identical PDF duplicate submission
7. `NORM_DUPLICATE` — re-rendered PDF with punctuation-altered invoice number (different SHA-256!)
8. `PRICE_VARIANCE` — unit price exceeds PO price beyond tolerance
9. `QTY_SHORTAGE` — billed quantity exceeds accepted GRN quantity
10. `MISSING_PO` — invoice references absent/unmatched PO
11. `MISSING_GRN` — valid PO exists, no GRN recorded yet
12. `PARTIAL_DELIVERY` — multiple partial GRNs aggregated cumulatively
13. `BANK_ACCOUNT_CHANGE` — invoice payout details differ from verified Vendor Master
14. `DISCOUNT_AND_FREIGHT` — allowance + freight charge + rounding adjustment + prepayment
15. `MULTIPAGE_TABLE` — 2-page GST invoice with line-item table spanning pages
16. `REVERSE_CHARGE` — Indian RCM invoice excluding tax payable by recipient from grand total

---

## 3. Split & Leakage Rules

- **Vendor-disjoint:** No `vendor_code` or `tax_id` (GSTIN) may appear in both `dev` and `golden_eval`.
- **Template-disjoint:** PDF layout templates used in `golden_eval` must never appear in `dev`.
- **Automated enforcement:** `invoice_intel.datasets.quality.validate_dataset_dir()` verifies zero leakage, checksum integrity, valid PDF readability, and expected deterministic validation outcomes (`NORMAL*` pass, `INCORRECT_TOTAL` fails `HDR_004`).

---

## 4. Software & Model License Manifest (Placeholder Updated Per Milestone)

| Component Type | Artifact | License | Local / Cloud |
| --- | --- | --- | --- |
| Software (M1–M4) | Pydantic, FastAPI, SQLAlchemy, Alembic, psycopg, pypdfium2, Pillow, psutil, ReportLab, PyYAML, Ruff, pytest | Permissive OSS (MIT / BSD / Apache-2.0) | Local (`VINCENZO`) |
| Extraction Models (M5+) | *None downloaded yet* | Track license + hardware reqs here before use | Kaggle / Colab Free |
| Embedding Models (M7+) | *Planned: `sentence-transformers/all-MiniLM-L6-v2` (Apache-2.0)* | Verify at M7 | Cloud or small CPU test |

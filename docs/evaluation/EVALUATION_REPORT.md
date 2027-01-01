# Evaluation Report — Enterprise Invoice Intelligence

**Version:** `0.2.0` (Post-Remediation, Milestones 0–10 Complete)  
**Date:** `2027-01-01`  
**Hardware:** `VINCENZO` (Windows 11, i3-1115G4 2C/4T, 7.75 GiB RAM, Intel UHD, INR 0/month)

## 1. Automated Verification Results
- **Lint:** `ruff check src tests scripts alembic notebooks` → **`All checks passed!`**
- **Test Suite:** `pytest -v --cov=invoice_intel --cov-report=term-missing` → **`71 passed, 1 warning in 34.91s`**, **`93%` coverage** (`4,223` statements, `295` missed).
  - `100%` coverage on `integrations/mock_erp/posting.py`, `security/rbac.py`, `extraction/service.py`, `services/intake.py`, `repositories/models.py`.
- **Frontend Build:** `npm --prefix frontend run build` → **`tsc -b && vite build` passed in `1.44s`** (`237.23 kB` / `73.48 kB` gzip JS).
- **Live PostgreSQL 18.4:** revision `0005_review_tables` (**23 domain tables** + `alembic_version`), seeded with `6` vendors, `13` POs, `13` GRNs, active AP policy + embeddings, contract, and `2` demo users.

## 2. AI/ML & Scenario Benchmarks (Honest Scope)
- **Extraction (`scripts/evaluate_extraction.py`, `rule_baseline:1.0.0`):** `100.00%` across `dev` (`n=16`) and `golden_eval` (`n=16`) clean **digitally rendered synthetic PDFs** (`docs/evaluation/m5_rule_baseline_eval.json`). *Caveat: NOT a real-world scanned invoice accuracy claim.*
- **Financial Intelligence (`scripts/evaluate_financial_intelligence.py`):** **`16/16` `dev` and `16/16` `golden_eval`** scenarios matched expected exceptions & risk.
- **P0 Live Pipeline Test (`test_security_and_erp_api.py`):** `DEV-003_incorrect_total.pdf` automatically flags **`HDR_004`**, persists `validation_results`, assigns `HIGH`/`CRITICAL` risk, blocks unapproved ERP posting (`409`), enforces `APPROVER`/`ADMIN` RBAC (`403`), prevents duplicate ERP posting idempotently, and survives simulated failure → safe retry.
- **Local Document Processing Benchmark:** 2-page GST PDF @ 150 DPI → **`239 ms`**, `48.39 MB → 66.45 MB peak → 49.65 MB end RSS`.

## 3. Baseline vs Post-Remediation Scorecard

| Area | Weight | Baseline (/100) | Post-Fix (/100) | Weighted |
| --- | ---: | ---: | ---: | ---: |
| Document processing & extraction | 15% | 68 | 68 | 10.20 |
| Financial validation | 20% | 88 | 96 | 19.20 |
| PO/GRN reconciliation | 15% | 65 | 88 | 13.20 |
| RAG intelligence | 10% | 62 | 72 | 7.20 |
| AI/ML evaluation & MLOps | 10% | 45 | 50 | 5.00 |
| Security & auditability | 10% | 55 | 86 | 8.60 |
| Backend & architecture | 10% | 82 | 93 | 9.30 |
| Frontend experience | 5% | 42 | 70 | 3.50 |
| Deployment & documentation | 5% | 58 | 82 | 4.10 |
| **TOTAL** | **100%** | **`66.95`** | **`80.30`** | **`80.30 / 100`** |

**Classification:** **Production-Oriented Portfolio Project** *(all core business, security, audit, and idempotency workflows implemented and verified; optional public-dataset VLM/OCR benchmarks, MLflow, drift monitoring, and public hosting remain deferred under the INR 0 constraint).*

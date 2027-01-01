# 00 — Executive Summary (Pre-Remediation Baseline Audit)

**Project:** Enterprise Invoice Intelligence  
**Audit Date:** 2027-01-01  
**Audit Mode:** Read-only evidence-based verification (no code or DB mutated prior to this baseline)  
**Target Hardware:** `VINCENZO` — Windows 11 64-bit, Intel Core i3-1115G4 (2C/4T), 7.75 GiB RAM (~737 MB free during audit), Intel UHD Graphics (no NVIDIA GPU)  
**Cloud Budget:** INR 0/month

## Verdict

- **Overall Weighted Score:** **`66.95 / 100` (rounded: `67 / 100`)**
- **Release Classification:** **Integrated End-to-End MVP (Pre-Auth / Pre-Production)**

## What Actually Works Today (Verified)
- Python 3.12.10 virtual environment, Ruff (`All checks passed!`), and **`69/69` pytest passing (`93%` coverage across `3,794` statements)**.
- Live **PostgreSQL 18.4** (`127.0.0.1:5432`) migrated to `0005_review_tables` with all **23 domain tables** (+ `alembic_version`).
- Live uploaded & processed PDFs (`invoices=3`, `invoice_pages=3`, `invoice_fields=56`, `invoice_line_items=10`, `invoice_taxes=10`, `review_cases=3`, `approval_events=5`, `audit_events=32`).
- Deterministic `Decimal`-only financial validation (`IN-GST-v1`, `INTL-BASE-v1`, `EN16931-v1`), duplicate detection, 2W/3W ERP matcher, vendor/bank guard, and transparent rule-based risk engine (`16/16` scenarios on both `dev` and `golden_eval`).
- Access-filtered hybrid RAG (BM25 + zero-download hashing embedder + RRF + prompt-injection guard + abstention).
- Lightweight React + TypeScript reviewer console (`vite build`: `72.49 kB` gzip JS) with live bounding-box highlight overlays.

## Critical Gaps Found (Addressed in Next Phase)
1. **P0 — No authentication/JWT/RBAC:** `users` table has `0` rows; `X-Organization-Code`, `actor_label`, and `actor_role` are caller-supplied.
2. **P0 — Disconnected DB intelligence pipeline:** `/extract` stops at `VALIDATING` without automatically running/persisting `validation_results`, `duplicate_candidates`, `match_results`, or real `risk_category` into `review_cases` (confirmed live: `DEV-003_incorrect_total.pdf` was approved!).
3. **P1 — Missing Mock ERP posting (`M9`):** No idempotent simulated ERP posting endpoint/service yet.
4. **P1 — Zero Git commits:** Repository initialized with no commit history yet.
5. **P2 — No real-world dataset benchmark & single-screen UI:** Public datasets (FATURA, CORD-v2, DocILE, SROIE) not downloaded/evaluated; React UI covers ~5 of 15 target views.

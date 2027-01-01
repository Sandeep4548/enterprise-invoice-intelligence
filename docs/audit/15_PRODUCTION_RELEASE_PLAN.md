# 15 — Production-Oriented Release Plan

## Execution Order (Approved)
1. **Audit baseline documentation** (`docs/audit/00..15`) — *done*.
2. **P0 Fix #1 + M9 Security:** `src/invoice_intel/security/` (`scrypt` password hashing, HMAC-SHA256 bearer tokens, redaction helper, RBAC + tenant-enforced auth dependencies, `/api/v1/auth/register`, `/login`, `/me`).
3. **P0 Fix #2 — Auto-wired DB Financial Intelligence Pipeline:** `src/invoice_intel/services/pipeline.py` running `validate_invoice()` + `detect_duplicates()` + `verify_vendor_and_bank()` + `match_invoice_to_erp()` + `assess_invoice_risk()` **automatically after `/extract`** (and on demand via `POST /api/v1/invoices/{id}/analyze`), persisting `validation_results`, `duplicate_candidates`, `match_results`, and real `review_cases`.
4. **P1 — Mock ERP Idempotent Posting (`M9`):** `src/invoice_intel/integrations/mock_erp/` + `POST /api/v1/erp/invoices/{id}/post` + retry/failure simulation + immutable audit events.
5. **P2 — Demo Seed Script & Upgraded Frontend Console:** `scripts/seed_demo_erp.py` + `GET /api/v1/dashboard/summary` + `GET /api/v1/suppliers` + Login, Dashboard KPIs, Validation/Match/Dup/RAG/ERP UI views.
6. **M10 — Operational Polish & Final Docs:** CORS config, `.github/workflows/ci.yml`, `SECURITY.md`, `MODEL_CARD.md`, `API_SPECIFICATION.md`, `TESTING_STRATEGY.md`, `EVALUATION_REPORT.md`, `CHANGELOG.md`, full regression test + coverage + Vite build verification.
7. **Post-Release Optional Track (Kaggle/Colab Free):** Small `CORD-v2`/`FATURA`/`SROIE` VLM benchmark imported via `CloudVLMImportAdapter`, optional Docling memory test, MLflow experiment logging.

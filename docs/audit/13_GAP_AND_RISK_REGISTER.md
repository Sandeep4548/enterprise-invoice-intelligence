# 13 — Gap & Risk Register (Prioritized P0–P4)

| ID | Priority | Category | Gap / Risk | Smallest Safe Fix |
| --- | --- | --- | --- | --- |
| GAP-01 | **P0** | Security | No authentication; caller spoofs `X-Organization-Code`, `actor_label`, `actor_role` | Implement `src/invoice_intel/security/` (`scrypt` + HMAC-SHA256 bearer JWT + RBAC deps + `/api/v1/auth/*`). |
| GAP-02 | **P0** | Financial Control | `/extract` doesn't auto-validate/dedup/match/risk into DB (`DEV-003` approved live!) | Build `FinancialIntelligencePipeline` persisting `validation_results`, `duplicate_candidates`, `match_results`, and real `review_cases`; auto-run after `/extract` + expose `POST /invoices/{id}/analyze`. |
| GAP-03 | **P1** | Business Flow | Missing Mock ERP posting (`M9`) | Implement `integrations/mock_erp/` with approved-only guard, idempotency key, failure simulation, safe retry, audit log. |
| GAP-04 | **P1** | Source Control | `0` Git commits | Run clean initial commit after remediation (respecting `.gitignore`). |
| GAP-05 | **P2** | Data Integration | Live PG has `0` vendors, POs, GRNs, contracts, policies | Add idempotent `scripts/seed_demo_erp.py`. |
| GAP-06 | **P2** | Frontend UX | Missing login, KPI dashboard, validation/match/dup/RAG/ERP views | Upgrade `frontend/src/App.tsx` cleanly with auth, real DB dashboard KPIs, Validation/Match/Dup/RAG/ERP tabs. |
| GAP-07 | **P2** | AI/ML Eval | No public dataset / VLM comparison run yet | Execute Kaggle/Colab notebook on small `CORD-v2`/`FATURA`/`SROIE` subset; keep honest caveats until measured. |
| GAP-08 | **P3** | Ops / Docs | Missing CORS, CI workflow, `MODEL_CARD.md`, `SECURITY.md`, `API_SPECIFICATION.md`, `EVALUATION_REPORT.md`, `TESTING_STRATEGY.md`, `CHANGELOG.md` | Deliver in Milestone 10. |
| GAP-09 | **P4** | Optional Research | Docling benchmark, FAISS+MiniLM index, MLflow tracking, drift monitoring, LoRA | Keep optional outside INR 0 core. |

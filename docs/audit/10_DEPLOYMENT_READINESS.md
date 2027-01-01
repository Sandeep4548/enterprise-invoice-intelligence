# 10 — Deployment Readiness Audit

| Item | Status | Notes |
| --- | --- | --- |
| Environment-based config (`.env.example`) | **PASS** | Non-secret template committed; `.env` ignored |
| Controlled Python deps (`pyproject.toml`) | **PASS** | Bounded versions; optional `[docling]` isolated |
| Reversible Alembic migrations (`0001`–`0005`) | **PASS** | Tested up/down/up + live on PG 18.4 |
| Backend `/health` endpoint | **PASS** | Checks DB (`connect_timeout=3`), no secret leakage |
| Frontend production build (`dist/`) | **PASS** | `tsc -b && vite build` clean (`72.49 kB` gzip) |
| Git commits / CI workflow | **NOT IMPLEMENTED** | `0` commits; no `.github/workflows/ci.yml` |
| CORS configuration | **NOT IMPLEMENTED** | Needed when UI/API run on separate origins |
| Structured logging & error monitoring | **NOT IMPLEMENTED** | Standard uvicorn logs only |
| DB backup / restore runbook | **NOT IMPLEMENTED** | Add `pg_dump`/`pg_restore` instructions |
| Production hosting (₹0 budget) | **Local / Demo Only** | Free Kaggle/Colab notebooks cannot host continuous API inference |

## Deployment Classification Matrix
- **Locally verified:** FastAPI, PG 18.4, `pypdfium2`, `rule_baseline`, review console, React build.
- **Simulated:** ERP master/PO/GRN data (mock ERP posting to be added in M9).
- **Cloud-notebook template only:** VLM extraction harness (not yet run).
- **Not yet deployable publicly:** Pending P0 auth/JWT, CORS, CI, backups, and secrets rotation.

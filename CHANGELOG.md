# Changelog

## [0.2.0] — 2027-01-01 (Milestones 9 & 10 + P0 Audit Remediation)
### Added
- Complete 16-file baseline audit report suite (`docs/audit/00..15`).
- `src/invoice_intel/security/`: stdlib `scrypt` password hashing, HS256 JWT tokens, RBAC helpers, and sensitive-field redaction.
- Auth API routes: `POST /api/v1/auth/register`, `POST /api/v1/auth/login`, `GET /api/v1/auth/me` with `REQUIRE_AUTH` toggle and JWT-bound tenant/role enforcement.
- `src/invoice_intel/services/pipeline.py`: auto-wired DB-backed validation, duplicate detection, vendor/bank verification, 2W/3W ERP matching, and risk scoring executed automatically after `/extract` (and via `POST /api/v1/invoices/{id}/analyze`).
- `src/invoice_intel/integrations/mock_erp/`: simulated idempotent ERP posting with approved-only guard, failure simulation, safe retry, and immutable audit events.
- `scripts/seed_demo_erp.py`: idempotent PostgreSQL demo seeder (vendors, bank accounts, POs, GRNs, active AP policy, contract, demo users with env/random passwords).
- Dashboard KPIs (`GET /api/v1/dashboard/summary`), suppliers (`GET /api/v1/suppliers`), CORS middleware, and upgraded React console (Login, KPI strip, Checks tab, Mock ERP button).
- CI workflow (`.github/workflows/ci.yml`), `SECURITY.md`, `MODEL_CARD.md`, `API_SPECIFICATION.md`, `TESTING_STRATEGY.md`, and `EVALUATION_REPORT.md`.

## [0.1.0] — 2027-01-01 (Milestones 0–8)
- Requirements, architecture, 23-table PostgreSQL 18 schema (`0001`–`0005`), canonical `Decimal` contracts, deterministic validation, intake API, `pypdfium2` document processor, synthetic India-first AP generator, rule-based extractor + cloud VLM adapter, duplicate/PO/GRN/risk engines, access-filtered hybrid RAG, dual-control review workflow, and React+TS bbox reviewer console.

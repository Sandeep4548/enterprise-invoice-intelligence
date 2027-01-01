# 04 — Backend API Audit

Verified routes loaded from `invoice_intel.api.main:app` (21 total including OpenAPI):

| Method | Path | Auth (Baseline) | DB Persistence | Status |
| --- | --- | --- | --- | --- |
| GET | `/health` | Public | Read check (`SELECT 1`) | **PASS** |
| POST | `/api/v1/invoices/upload` | Header only (`X-Organization-Code`) | `invoices`, `audit_events`, disk | **PASS** (needs JWT) |
| GET | `/api/v1/invoices` | Header only | Read `invoices` | **PASS** (needs JWT) |
| GET | `/api/v1/invoices/{invoice_id}` | Header only | Read `invoices`, `audit_events` | **PASS** (needs JWT) |
| GET | `/api/v1/invoices/{invoice_id}/file` | Header only | Read disk + tenant check | **PASS** (needs JWT) |
| POST | `/api/v1/invoices/{invoice_id}/process` | Header only | `invoice_pages`, JSON checkpoint, audit | **PASS** |
| GET | `/api/v1/invoices/{invoice_id}/pages` | Header only | Read `invoice_pages` | **PASS** |
| GET | `/api/v1/invoices/{invoice_id}/pages/{page_number}/image` | Header only | On-demand PNG render | **PASS** |
| POST | `/api/v1/invoices/{invoice_id}/extract` | Header only | `model_versions`, `invoice_fields`, `invoice_line_items`, `invoice_taxes`, audit | **PARTIAL** (doesn't auto-validate/match) |
| GET | `/api/v1/invoices/{invoice_id}/extracted` | Header only | Read extracted tables | **PASS** |
| POST | `/api/v1/intelligence/analyze` | None | **Stateless** (no DB write) | **PARTIAL** |
| POST | `/api/v1/rag/query` | None | **Stateless** (docs in body) | **PARTIAL** |
| GET | `/api/v1/review/queue` | Header only | Read `review_cases` | **PASS** |
| POST | `/api/v1/invoices/{invoice_id}/review-cases` | Header only | Write `review_cases` | **PASS** |
| PATCH | `/api/v1/invoices/{invoice_id}/fields` | Body `actor_role` (spoofable) | Update `invoice_fields`, audit | **PARTIAL** (`P0` auth) |
| POST | `/api/v1/invoices/{invoice_id}/decisions` | Body `actor_role` (spoofable) | `approval_events`, `review_cases`, audit | **PARTIAL** (`P0` auth) |
| GET | `/api/v1/invoices/{invoice_id}/reviews` | Header only | Read `review_cases`, `approval_events` | **PASS** |

Missing routes at baseline: `/api/v1/auth/*`, `/api/v1/invoices/{id}/analyze`, `/api/v1/erp/invoices/{id}/post`, `/api/v1/dashboard/summary`, `/api/v1/suppliers`, `/api/v1/rag/documents`.

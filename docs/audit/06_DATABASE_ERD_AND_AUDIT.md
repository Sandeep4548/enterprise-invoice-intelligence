# 06 — Database ERD & Live PostgreSQL 18.4 Integrity Audit

Verified live on `127.0.0.1:5432`, database `invoice_intel`, Alembic revision **`0005_review_tables`**.

## Live Table & Row Audit (24 Tables Total)

| Table | Rows | FKs | CHECKs | UNIQUEs | Indexes |
| --- | ---: | ---: | ---: | ---: | ---: |
| `alembic_version` | 1 | 0 | 0 | 0 | 0 |
| `organizations` | 1 | 0 | 0 | 1 | 1 |
| `users` | 0 | 1 | 1 | 1 | 1 |
| `suppliers` | 0 | 1 | 0 | 1 | 2 |
| `supplier_bank_accounts` | 0 | 3 | 1 | 0 | 1 |
| `invoices` | 3 | 2 | 2 | 2 | 5 |
| `invoice_pages` | 3 | 2 | 1 | 1 | 1 |
| `invoice_fields` | 56 | 4 | 0 | 0 | 1 |
| `invoice_line_items` | 10 | 2 | 0 | 1 | 1 |
| `invoice_taxes` | 10 | 2 | 0 | 0 | 0 |
| `purchase_orders` | 0 | 2 | 0 | 1 | 1 |
| `purchase_order_lines` | 0 | 2 | 0 | 1 | 1 |
| `goods_receipts` | 0 | 2 | 0 | 1 | 1 |
| `goods_receipt_lines` | 0 | 3 | 0 | 0 | 0 |
| `validation_results` | 0 | 2 | 0 | 0 | 1 |
| `duplicate_candidates` | 0 | 4 | 2 | 1 | 1 |
| `match_results` | 0 | 3 | 0 | 0 | 0 |
| `contracts` | 0 | 2 | 0 | 1 | 1 |
| `policy_documents` | 0 | 1 | 0 | 0 | 0 |
| `document_embeddings` | 0 | 1 | 0 | 0 | 1 |
| `review_cases` | 3 | 3 | 1 | 0 | 1 |
| `approval_events` | 5 | 4 | 1 | 0 | 1 |
| `audit_events` | 32 | 1 | 1 | 0 | 1 |
| `model_versions` | 1 | 0 | 0 | 1 | 1 |

## Integrity Findings
- **Strengths:** Every tenant-owned table has `organization_id` FK (`RESTRICT`); all monetary columns use `NUMERIC(18,4)` / `NUMERIC(18,6)`; `JSONB` variant active on PostgreSQL; append-only `audit_events` and `approval_events`; `erp_posting_idempotency_key` has a `UNIQUE` constraint.
- **Finding:** 13 of 23 domain tables have `0` rows live because M6/M7/M9 workflows are not yet seeded/wired to persistent DB pipelines.

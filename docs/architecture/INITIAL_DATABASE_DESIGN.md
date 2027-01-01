# Initial Database Design — Enterprise Invoice Intelligence

**Document ID:** `DB-001`  
**Version:** `0.1.0` (Milestone 0 Baseline)  
**Target Engine:** PostgreSQL 18.4 (`127.0.0.1:5432`, verified running)  
**ORM / Migrations (M2+):** SQLAlchemy 2.x + Alembic

---

## 1. Design Conventions

- **Primary Keys:** UUIDv4 (`UUID`) for externally exposed entities to avoid ID enumeration; safe across distributed imports/notebooks.
- **Tenant Isolation:** Every tenant-scoped table includes `organization_id UUID NOT NULL REFERENCES organizations(id)`. Composite unique constraints and indexes lead with `organization_id`.
- **Financial Precision:** All monetary columns use `NUMERIC(18, 4)` (or `NUMERIC(18, 6)` for unit prices/quantities/rates). Never `FLOAT` or `DOUBLE PRECISION`.
- **Timestamps:** `TIMESTAMPTZ NOT NULL DEFAULT now()` for `created_at` and `updated_at`. Append-only tables (`audit_events`, `approval_events`) omit `updated_at`.
- **Status Fields:** `VARCHAR(50)` with PostgreSQL `CHECK` constraints (easier to evolve via migrations than rigid Postgres `ENUM` types).
- **Sensitive Data:** Supplier bank account numbers store masked display strings plus encrypted/protected value references (full encryption-at-rest implemented in M9). Never log raw bank numbers.
- **Transactions:** State transitions (approval → mock ERP posting, bank-account activation, duplicate confirmation) execute inside explicit PostgreSQL transactions.

---

## 2. Entity-Relationship Overview (Core Domain)

```mermaid
erDiagram
    organizations ||--o{ users : "has"
    organizations ||--o{ suppliers : "owns"
    organizations ||--o{ invoices : "owns"
    organizations ||--o{ purchase_orders : "issues"
    organizations ||--o{ goods_receipts : "records"
    organizations ||--o{ contracts : "manages"
    organizations ||--o{ policy_documents : "manages"

    suppliers ||--o{ supplier_bank_accounts : "has"
    suppliers ||--o{ invoices : "submits"
    suppliers ||--o{ purchase_orders : "receives"
    suppliers ||--o{ contracts : "bound_by"

    invoices ||--o{ invoice_pages : "contains"
    invoices ||--o{ invoice_fields : "extracts"
    invoices ||--o{ invoice_line_items : "details"
    invoices ||--o{ invoice_taxes : "summarizes"
    invoices ||--o{ validation_results : "checked_by"
    invoices ||--o{ duplicate_candidates : "flagged_as"
    invoices ||--o{ match_results : "reconciled_by"
    invoices ||--o{ review_cases : "reviewed_in"

    purchase_orders ||--o{ purchase_order_lines : "contains"
    purchase_orders ||--o{ goods_receipts : "fulfilled_by"
    goods_receipts ||--o{ goods_receipt_lines : "contains"

    review_cases ||--o{ approval_events : "tracks"
    contracts ||--o{ document_embeddings : "indexed_in"
    policy_documents ||--o{ document_embeddings : "indexed_in"
    model_versions ||--o{ invoice_fields : "produced_by"
```

---

## 3. Initial Table Catalog (23 Tables)

### A. Tenancy, Users & Master Data
| # | Table | Purpose | Key Columns / Constraints |
| --- | --- | --- | --- |
| 1 | `organizations` | Tenant root entity. | `id PK`, `code UNIQUE`, `name`, `default_country` (`'IN'`), `default_currency` (`'INR'`), `validation_profile`, `is_active`, timestamps. |
| 2 | `users` | Authenticated platform users with role scope. | `id PK`, `organization_id FK`, `email`, `full_name`, `role` (`CHECK` in AP/Reviewer/Approver/Procurement/Auditor/Admin), `password_hash`, `is_active`; `UNIQUE (organization_id, email)`. |
| 3 | `suppliers` | Vendor master record. | `id PK`, `organization_id FK`, `vendor_code`, `legal_name`, `normalized_name`, `tax_id` (GSTIN/VAT), `country_code`, `state_code`, `status`, `is_verified`; `UNIQUE (organization_id, vendor_code)`, index on `(organization_id, tax_id)`. |
| 4 | `supplier_bank_accounts` | Verified & pending supplier payout accounts. | `id PK`, `organization_id FK`, `supplier_id FK`, `account_holder_name`, `bank_name`, `ifsc_or_bic`, `account_number_masked`, `account_number_hash`, `account_number_encrypted`, `status` (`PENDING_REVIEW`, `ACTIVE`, `REJECTED`, `SUPERSEDED`), `verified_by FK users`, `verified_at`; index `(organization_id, supplier_id, status)`. |

### B. Invoice Document, Extraction & Evidence
| # | Table | Purpose | Key Columns / Constraints |
| --- | --- | --- | --- |
| 5 | `invoices` | Canonical invoice header & lifecycle state. | `id PK`, `organization_id FK`, `supplier_id FK NULL`, `source_file_sha256 CHAR(64)`, `storage_key`, `original_filename`, `mime_type`, `file_size_bytes`, `page_count`, `invoice_number`, `normalized_invoice_number`, `invoice_type`, `jurisdiction_profile`, `invoice_date`, `due_date`, `currency CHAR(3)`, `subtotal_amount NUMERIC(18,4)`, `discount_amount NUMERIC(18,4)`, `charge_amount NUMERIC(18,4)`, `tax_total_amount NUMERIC(18,4)`, `rounding_amount NUMERIC(18,4)`, `grand_total_amount NUMERIC(18,4)`, `prepaid_amount NUMERIC(18,4)`, `amount_due NUMERIC(18,4)`, `po_reference`, `related_invoice_number`, `irn`, `is_reverse_charge BOOL`, `status`, `risk_level`, `erp_posting_idempotency_key`, `erp_posting_status`, `erp_reference_id`, `erp_posted_at`, `created_at`, `updated_at`; index `(organization_id, source_file_sha256)`, index `(organization_id, supplier_id, normalized_invoice_number)`. |
| 6 | `invoice_pages` | Per-page metadata & perceptual hash for duplicate checks. | `id PK`, `organization_id FK`, `invoice_id FK`, `page_number INT`, `width_px`, `height_px`, `has_embedded_text BOOL`, `perceptual_hash VARCHAR(64)`, `extracted_text_key`; `UNIQUE (invoice_id, page_number)`. |
| 7 | `invoice_fields` | Field-level extracted values **with mandatory evidence**. | `id PK`, `organization_id FK`, `invoice_id FK`, `model_version_id FK NULL`, `field_path VARCHAR(120)`, `raw_value TEXT`, `normalized_value TEXT`, `page_number INT`, `bbox_json JSONB`, `source_text TEXT`, `extraction_method`, `confidence NUMERIC(5,4)`, `xml_element_path`, `is_reviewer_override BOOL`, `updated_by FK users NULL`, timestamps; index `(invoice_id, field_path)`. |
| 8 | `invoice_line_items` | Structured line items. | `id PK`, `organization_id FK`, `invoice_id FK`, `line_number INT`, `description`, `hsn_sac_code`, `sku`, `quantity NUMERIC(18,6)`, `unit_code`, `unit_price NUMERIC(18,6)`, `discount_amount NUMERIC(18,4)`, `charge_amount NUMERIC(18,4)`, `taxable_amount NUMERIC(18,4)`, `tax_rate NUMERIC(7,4)`, `tax_amount NUMERIC(18,4)`, `line_total_amount NUMERIC(18,4)`, `po_line_ref`, `evidence_json JSONB`; `UNIQUE (invoice_id, line_number)`. |
| 9 | `invoice_taxes` | Tax breakdown rows (`CGST`, `SGST`, `IGST`, `UTGST`, `CESS`, `VAT`). | `id PK`, `organization_id FK`, `invoice_id FK`, `tax_type`, `tax_rate NUMERIC(7,4)`, `taxable_amount NUMERIC(18,4)`, `tax_amount NUMERIC(18,4)`, `exemption_reason`, `evidence_json JSONB`. |

### C. Mock ERP Procurement Records
| # | Table | Purpose | Key Columns / Constraints |
| --- | --- | --- | --- |
| 10 | `purchase_orders` | Simulated ERP PO headers. | `id PK`, `organization_id FK`, `supplier_id FK`, `po_number`, `currency CHAR(3)`, `issue_date`, `status`, `total_amount NUMERIC(18,4)`, `contract_id FK NULL`; `UNIQUE (organization_id, po_number)`. |
| 11 | `purchase_order_lines` | PO line items. | `id PK`, `organization_id FK`, `purchase_order_id FK`, `line_number INT`, `item_code`, `description`, `hsn_sac_code`, `ordered_qty NUMERIC(18,6)`, `unit_code`, `unit_price NUMERIC(18,6)`, `tax_rate NUMERIC(7,4)`, `line_total NUMERIC(18,4)`; `UNIQUE (purchase_order_id, line_number)`. |
| 12 | `goods_receipts` | Simulated ERP GRN headers. | `id PK`, `organization_id FK`, `purchase_order_id FK`, `grn_number`, `received_date`, `status`, `warehouse_code`; `UNIQUE (organization_id, grn_number)`. |
| 13 | `goods_receipt_lines` | Received quantities supporting partial/multi deliveries. | `id PK`, `organization_id FK`, `goods_receipt_id FK`, `po_line_id FK`, `received_qty NUMERIC(18,6)`, `accepted_qty NUMERIC(18,6)`, `rejected_qty NUMERIC(18,6)`. |

### D. Deterministic Intelligence & Exceptions
| # | Table | Purpose | Key Columns / Constraints |
| --- | --- | --- | --- |
| 14 | `validation_results` | Versioned deterministic rule results. | `id PK`, `organization_id FK`, `invoice_id FK`, `profile_id`, `rule_code`, `severity` (`INFO`, `WARNING`, `ERROR`, `CRITICAL`), `passed BOOL`, `expected_value TEXT`, `actual_value TEXT`, `difference_value TEXT`, `message`, `details_json JSONB`, `created_at`; index `(invoice_id, passed)`. |
| 15 | `duplicate_candidates` | Candidate duplicate pairings & signals. | `id PK`, `organization_id FK`, `invoice_id FK`, `matched_invoice_id FK`, `classification` (`EXACT_DUPLICATE`, `LIKELY_DUPLICATE`, `POSSIBLE_DUPLICATE`), `signals_json JSONB`, `similarity_score NUMERIC(5,4)`, `resolution_status` (`OPEN`, `CONFIRMED_DUPLICATE`, `DISMISSED`), `resolved_by FK users NULL`, timestamps; `UNIQUE (invoice_id, matched_invoice_id)`. |
| 16 | `match_results` | Explainable 2-way / 3-way match outcomes. | `id PK`, `organization_id FK`, `invoice_id FK`, `purchase_order_id FK NULL`, `match_type` (`TWO_WAY`, `THREE_WAY`), `overall_status`, `line_matches_json JSONB`, `exceptions_json JSONB`, `tolerance_profile`, `created_at`. |

### E. RAG Knowledge Base
| # | Table | Purpose | Key Columns / Constraints |
| --- | --- | --- | --- |
| 17 | `contracts` | Supplier procurement contracts. | `id PK`, `organization_id FK`, `supplier_id FK`, `contract_number`, `title`, `version`, `effective_from`, `effective_to`, `payment_terms_days`, `status`, `storage_key`, `access_scope`, timestamps; `UNIQUE (organization_id, contract_number, version)`. |
| 18 | `policy_documents` | AP policies, tax guidance, SOPs, approved resolutions. | `id PK`, `organization_id FK`, `doc_type`, `title`, `version`, `jurisdiction_code`, `effective_from`, `effective_to`, `status`, `storage_key`, `access_scope`, timestamps. |
| 23 | `document_embeddings` | Metadata mapping chunks to FAISS vector IDs & BM25 docs. | `id PK`, `organization_id FK`, `source_type` (`CONTRACT`, `POLICY`), `source_id UUID`, `supplier_id UUID NULL`, `chunk_index INT`, `page_number INT`, `section_heading`, `chunk_text TEXT`, `embedding_model`, `faiss_vector_id BIGINT`, `access_scope`, `is_active BOOL`, `created_at`; index `(organization_id, source_type, is_active)`. |

### F. Human Review, Governance & Model Registry
| # | Table | Purpose | Key Columns / Constraints |
| --- | --- | --- | --- |
| 19 | `review_cases` | Exception/approval queue record per invoice. | `id PK`, `organization_id FK`, `invoice_id FK`, `assigned_to FK users NULL`, `priority`, `risk_category`, `exception_codes_json JSONB`, `recommended_action`, `status` (`OPEN`, `IN_REVIEW`, `ESCALATED`, `APPROVED`, `REJECTED`), `requires_dual_approval BOOL`, `opened_at`, `closed_at`. |
| 20 | `approval_events` | Append-only decision trail. | `id PK`, `organization_id FK`, `review_case_id FK`, `invoice_id FK`, `actor_user_id FK users`, `actor_role`, `decision` (`APPROVE`, `REJECT`, `ESCALATE`, `REQUEST_INFO`, `BANK_CHANGE_APPROVE`), `comment TEXT`, `snapshot_hash CHAR(64)`, `created_at`. |
| 21 | `audit_events` | Immutable system & user audit log. | `id PK`, `organization_id FK`, `entity_type`, `entity_id UUID`, `event_type`, `actor_type` (`USER`, `SYSTEM`), `actor_id UUID NULL`, `correlation_id`, `payload_json JSONB` (redacted!), `created_at`; index `(organization_id, entity_type, entity_id, created_at)`. |
| 22 | `model_versions` | Registered extraction/embedding/reranker adapters. | `id PK`, `name`, `version`, `provider`, `task_type`, `license_name`, `config_json JSONB`, `eval_summary_json JSONB`, `is_active BOOL`, `created_at`; `UNIQUE (name, version)`. |

---

## 4. Incremental Migration Strategy

- **M1:** No database tables created yet (pure Pydantic schemas & validation tests).
- **M2:** Core intake tables (`organizations`, `users`, `suppliers`, `invoices`, `invoice_pages`, `audit_events`).
- **M5:** Extraction & provenance tables (`model_versions`, `invoice_fields`, `invoice_line_items`, `invoice_taxes`).
- **M6:** ERP master & intelligence tables (`supplier_bank_accounts`, `purchase_orders`, `purchase_order_lines`, `goods_receipts`, `goods_receipt_lines`, `validation_results`, `duplicate_candidates`, `match_results`).
- **M7:** RAG tables (`contracts`, `policy_documents`, `document_embeddings`).
- **M8/M9:** Review & posting workflow tables (`review_cases`, `approval_events` + idempotent posting columns/guards).

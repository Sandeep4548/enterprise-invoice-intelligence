# System Architecture — Enterprise Invoice Intelligence

**Document ID:** `ARCH-001`  
**Version:** `0.1.0` (Milestone 0 Baseline)  
**Hardware Envelope:** Windows 11 64-bit (`VINCENZO`), Intel i3-1115G4 (2C/4T), 7.75 GiB RAM (~788 MB free during baseline inspection), Intel UHD Graphics (no NVIDIA GPU), Python 3.12.10, PostgreSQL 18.4.

---

## 1. Architectural Principles

1. **Modular Monolith First, Service-Ready Boundaries:** All 12 domain services live as cleanly decoupled packages inside `src/invoice_intel/` with explicit interfaces. No premature microservices, Docker swarms, or Kubernetes overhead on an 8 GB laptop.
2. **Domain Purity:** Financial schemas, `Decimal` accounting validation, duplicate scoring heuristics, ERP matching rules, and risk evaluation remain pure Python modules free of FastAPI/SQLAlchemy/LLM I/O.
3. **Deterministic Core Around Probabilistic AI:** LLMs/VLMs propose structured extractions and RAG explanations; deterministic Python rules validate money, dates, GST math, duplicates, and PO/GRN balances.
4. **Evidence-First Traceability:** Every extracted field carries provenance back to its document ID, page number, snippet, extraction method, and bounding box (when available).
5. **Resource-Conscious Execution:** Lazy imports for optional heavy packages (`docling`, `sentence_transformers`, `faiss-cpu`, `paddleocr`), single-worker local processing, and offload of VLM/embedding experiments to Kaggle/Colab Free notebooks.
6. **Zero-Trust Untrusted Content:** Invoice contents and retrieved RAG passages are isolated data inputs—never trusted system instructions.
7. **Tenant Isolation from Day One:** Every table, storage path, query, and RAG filter requires `organization_id`.

---

## 2. High-Level System Architecture

```mermaid
flowchart TD
    User["AP User / Reviewer / Auditor"] --> UI["React + TypeScript Review UI (M8)"]
    UI --> API["FastAPI Gateway & Intake Service (S1)"]

    subgraph CorePlatform["Enterprise Invoice Intelligence Core (src/invoice_intel)"]
        API --> Storage["Tenant-Isolated Local Storage (UUID paths)"]
        API --> DB["PostgreSQL 18 (SQLAlchemy + Alembic)"]
        API --> DocProc["Document Processing Service (S2: pypdfium2 / Docling*)"]
        DocProc --> Extract["AI Extraction Service (S3: Adapter Pattern)"]
        Extract --> Contract["Canonical Data Contract (S4: Pydantic v2 + Decimal)"]
        Extract --> Evidence["Evidence Management (S5: Page + BBox + Snippet)"]
        Contract --> Validate["Financial Validation Engine (S6: IN-GST-v1 / EN16931*)"]
        Contract --> Dup["Duplicate Detection (S7: Hash + Norm + Perceptual)"]
        Contract --> Match["ERP Matching Engine (S8: 2-Way / 3-Way)"]
        Match --> MockERP["Mock ERP Repository & Posting (S12: Idempotent)"]
        Validate --> Risk["Risk & Decision Engine (S10: Transparent Rules)"]
        Dup --> Risk
        Match --> Risk
        RAG["RAG Intelligence (S9: BM25 + FAISS*, Pre-Filtered)"] -.->|"Citations & Policy Context"| Risk
        Risk --> Review["Human Review Workflow (S11: RBAC + Dual Control)"]
        Review -->|"Approved + Idempotency Key"| MockERP
    end

    subgraph CloudLab["Free Cloud Compute (INR 0 Budget)"]
        Notebooks["Kaggle / Colab Free Notebooks"]
        Notebooks -.->|"Offline Eval / Extraction JSON / Adapters"| Extract
    end

    Review --> DB
    MockERP --> DB
    Audit["Immutable Audit Events"] --- DB
```

*\*Optional heavy components (`Docling`, `PaddleOCR`, `Sentence Transformers`, `FAISS`) are lazy-imported and introduced only in their dedicated milestones after memory checks.*

---

## 3. Invoice Processing Lifecycle

```mermaid
stateDiagram-v2
    [*] --> UPLOADED: Intake validates file + SHA-256
    UPLOADED --> DUPLICATE_EXACT: Matching SHA-256 in tenant
    UPLOADED --> PROCESSING_DOC: Queued (1 worker local)
    PROCESSING_DOC --> EXTRACTING: Pages, text, tables, bboxes ready
    PROCESSING_DOC --> FAILED_PROCESSING: Corrupt/encrypted/OOM error
    FAILED_PROCESSING --> PROCESSING_DOC: Safe retry
    EXTRACTING --> VALIDATING: Canonical Invoice + EvidenceRef saved
    VALIDATING --> MATCHING: Deterministic validation completed
    MATCHING --> RISK_SCORING: Dup check + 2W/3W match completed
    RISK_SCORING --> IN_REVIEW: Exceptions / high risk / bank change
    RISK_SCORING --> READY_FOR_APPROVAL: Clean match & low risk
    IN_REVIEW --> READY_FOR_APPROVAL: Reviewer edits & clears exceptions
    IN_REVIEW --> REJECTED: Reviewer rejects
    READY_FOR_APPROVAL --> APPROVED: Authorized approver signs off
    READY_FOR_APPROVAL --> REJECTED: Approver rejects
    APPROVED --> POSTING_TO_ERP: Idempotency key issued
    POSTING_TO_ERP --> POSTED: Mock ERP confirms
    POSTING_TO_ERP --> POST_FAILED: Simulated failure
    POST_FAILED --> POSTING_TO_ERP: Retry (same idempotency key)
    POSTED --> [*]
    REJECTED --> [*]
    DUPLICATE_EXACT --> IN_REVIEW: Human confirms/archives
```

---

## 4. Service Boundaries (12 Modular Services)

| Service | Module Path | Responsibility | Milestone |
| --- | --- | --- | --- |
| **S1. Invoice Intake** | `api/`, `services/intake.py` | Upload API, MIME/size checks, SHA-256, idempotency, safe storage. | M2 |
| **S2. Document Processing** | `document_processing/` | `pypdfium2` rendering, text/layout/table extraction, optional Docling/PaddleOCR. | M3 |
| **S3. AI Extraction** | `extraction/` | Provider-independent `ExtractionAdapter`, rule baseline, VLM JSON import/adapter. | M5 |
| **S4. Canonical Data Contract** | `core/schemas/invoice.py` | Extensible Pydantic v2 invoice contract (`Decimal`-only, India-first + EN 16931 optional). | M1 |
| **S5. Evidence Management** | `core/schemas/evidence.py` | Field-level provenance (`page`, `bbox`, `raw_text`, `method`, `confidence`, `xml_path`). | M1/M3 |
| **S6. Financial Validation** | `validation/` | Deterministic versioned rules (`IN-GST-v1`, future `EN16931-v1`). | M1/M6 |
| **S7. Duplicate Detection** | `matching/duplicates.py` | Exact SHA-256, normalized IDs, supplier/amount/date, perceptual hash. | M6 |
| **S8. ERP Matching** | `matching/erp_matcher.py` | 2-way (PO) & 3-way (PO+GRN) matching, variance explanations, partial deliveries. | M6 |
| **S9. RAG Intelligence** | `rag/` | Docling/text chunking, BM25 + FAISS hybrid search, pre-filtered ACLs, citations. | M7 |
| **S10. Risk & Decision Engine** | `risk/` | Rule-based risk category, exception codes, recommended next action. | M6 |
| **S11. Human Review** | `workflows/`, `frontend/` | Review queues, field editing, bank-change escalation, React UI. | M8 |
| **S12. Mock ERP** | `integrations/mock_erp/` | Simulated posting, idempotency keys, retry/failure simulation, audit logs. | M9 |

---

## 5. Planned Repository Structure

```text
enterprise-invoice-intelligence/
|-- docs/
|   |-- requirements/
|   |   |-- REQUIREMENTS.md
|   |-- architecture/
|   |   |-- ARCHITECTURE.md
|   |   |-- PROJECT_PLAN.md
|   |   |-- INITIAL_DATABASE_DESIGN.md
|   |-- api/
|   |-- database/
|   |-- decisions/
|   |   |-- ADR-001-technology-stack.md
|   |-- evaluation/
|-- configs/
|   |-- base.yaml
|   |-- local.yaml
|   |-- cloud_experiments.yaml
|-- data/                  # Git-ignored payloads; only manifests/tiny samples tracked
|   |-- samples/
|   |-- synthetic/
|   |-- processed/
|   |-- golden_eval/
|-- notebooks/
|   |-- kaggle/
|   |-- colab/
|-- scripts/
|-- src/
|   |-- invoice_intel/
|       |-- core/          # Config, logging, exceptions, canonical schemas (M1)
|       |-- validation/    # Deterministic financial validation profiles (M1/M6)
|       |-- api/           # FastAPI routes & middleware (M2)
|       |-- services/      # Orchestration services (M2+)
|       |-- repositories/  # SQLAlchemy repositories (M2+)
|       |-- document_processing/  # M3
|       |-- extraction/    # M5
|       |-- matching/      # M6
|       |-- rag/           # M7
|       |-- risk/          # M6
|       |-- workflows/     # M8
|       |-- integrations/  # M9 (Mock ERP)
|       |-- security/      # M9 (Auth, RBAC, redaction)
|-- frontend/              # React + TypeScript (M8)
|-- tests/
|   |-- unit/
|   |-- integration/
|   |-- api/
|   |-- evaluation/
|-- .env.example
|-- .gitignore
|-- pyproject.toml
|-- README.md
```

*Modules are created strictly when their milestone starts—no empty placeholder trees.*

---

## 6. Local vs. Cloud Compute Split (8 GB RAM Strategy)

| Workload | Execution Environment | Notes |
| --- | --- | --- |
| Schema design, validation, matching, risk rules, FastAPI, PostgreSQL 18, pytest, Ruff | **Local (`VINCENZO`)** | Low RAM footprint (<300–500 MB added). |
| PDF page rendering (`pypdfium2`), lightweight text extraction | **Local (`VINCENZO`)** | Controlled batches, 1 worker. |
| Docling / PaddleOCR parsing | **Local only after memory benchmark**, else **Kaggle/Colab Free** | Save parsed JSON checkpoints before closing notebook. |
| Small VLM evaluation, Qwen/open-weight vision trials, embedding benchmarks | **Kaggle / Colab Free ONLY** | Never install 8B+ VLMs locally. |
| Heavy RAG embedding index build | **Colab/Kaggle Free** (or small local CPU subset) | Persist FAISS index + metadata to disk / Drive. |

### Disk Allocation Note (Verified)
- `C:` drive has **64.31 GB free** (workspace lives here). Keep `.venv` and source lightweight.
- `D:` drive has **206.30 GB free**. When Milestone 4 introduces larger datasets or cached indices, configure `STORAGE_ROOT` / `DATA_CACHE_DIR` via `.env` to point to `D:\invoice_intel_data` if desired.

---

## 7. Security Boundaries & Trust Zones

1. **Untrusted External Zone:** Uploaded PDFs/images, OCR strings, extracted text, supplier-supplied policy references.
2. **Validation & Isolation Zone:** Magic-byte validation, file size limits, PDF page/object limits, tenant-scoped UUID storage paths, prompt-delimiter wrapping in RAG/LLM prompts.
3. **Trusted Deterministic Zone:** Pydantic v2 `Decimal` schemas, versioned validation rules, SQL-backed PO/GRN matching, duplicate checks, RBAC enforcement, idempotent mock ERP state transitions.
4. **Privileged Action Zone:** Bank-account updates, high-value approvals, mock ERP posting—always gated by explicit human authorization and logged immutably.

---

## 8. API Design Preview (Implemented Starting Milestone 2)

| Method & Path | Purpose | Milestone |
| --- | --- | --- |
| `GET /health` | Liveness & dependency readiness (DB optional check) | M2 |
| `POST /api/v1/invoices/upload` | Multipart upload, validation, SHA-256, idempotency | M2 |
| `GET /api/v1/invoices` | Tenant-scoped list with status/risk/date filters | M2 |
| `GET /api/v1/invoices/{invoice_id}` | Metadata, extracted canonical fields, evidence refs | M2/M5 |
| `GET /api/v1/invoices/{invoice_id}/file` | Stream original PDF/image (RBAC + tenant checked) | M2 |
| `POST /api/v1/invoices/{invoice_id}/process` | Trigger single-worker doc parsing/extraction pipeline | M3/M5 |
| `POST /api/v1/invoices/{invoice_id}/validate` | Run deterministic financial validation profile | M6 |
| `POST /api/v1/invoices/{invoice_id}/match` | Run duplicate check + 2W/3W ERP matching | M6 |
| `POST /api/v1/rag/query` | Access-filtered hybrid retrieval with citations | M7 |
| `PATCH /api/v1/invoices/{invoice_id}/fields` | Audited reviewer field edits | M8 |
| `POST /api/v1/invoices/{invoice_id}/decisions` | Approve / reject / escalate (RBAC + dual control) | M8 |
| `POST /api/v1/erp/invoices/{invoice_id}/post` | Idempotent mock ERP posting | M9 |

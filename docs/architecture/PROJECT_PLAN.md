# Project Plan & Milestone Roadmap

**Document ID:** `PLAN-001`  
**Version:** `0.1.0`  
**Status:** Milestones 0–10 Complete (v0.2.0 — Post-Audit Score: `80.30 / 100`)

All milestones follow the rule: **no milestone is marked complete until tests execute and pass with verified output.**

---

## Milestone Overview

| Milestone | Name | Status | Primary Deliverables | Exit Criteria / Tests |
| --- | --- | --- | --- | --- |
| **M0** | Requirements & Architecture | **Complete** | Requirements, Architecture, Project Plan, Initial DB Design, ADR-001, README, `.gitignore`, `.env.example`, environment audit. | Design & M1 command plan approved by user. |
| **M1** | Engineering Foundation | **Complete** | Python 3.12 `.venv`, `pyproject.toml`, config (`base.yaml`/`local.yaml`), Pydantic v2 canonical invoice + evidence schemas (`Decimal`), deterministic financial validation (`IN-GST-v1` + `INTL-BASE-v1`), unit tests. | Verified: `ruff check` passed; `pytest tests/unit` 27/27 passed, 96% coverage (1.32s). |
| **M2** | Invoice Ingestion | **Complete** | FastAPI app, upload endpoint, magic-byte/MIME/size validation, SHA-256, tenant-isolated local storage, SQLAlchemy models + Alembic initial migration (`0001_initial_intake`), status lifecycle. | Verified: `ruff check` passed; `pytest` 41/41 passed (95% coverage); **live PostgreSQL 18.4 migration (`0001_initial_intake`), `/health` (`database: connected`), and `/api/v1/invoices` verified.** |
| **M3** | Document Understanding | **Complete** | `pypdfium2` page rendering, embedded-text bbox extraction (top-left normalized), line & table clustering, Pillow `dHash` perceptual hashing, lazy optional Docling adapter, `POST /process` & `GET /pages`, JSON artifact checkpoints, RAM/latency profiling. | Verified: `ruff check` passed; `pytest` 48/48 passed (94% coverage); 2-page PDF benchmark: 239 ms (48.39 MB start → 66.45 MB peak → 49.65 MB end RSS). |
| **M4** | Dataset Engineering | **Complete** | `DATASET_MANIFEST.md` (verified FATURA/CORD-v2/DocILE/SROIE sources & licenses), opt-in `download_datasets.py`, seeded India-first synthetic PDF + Vendor/PO/GRN generator (16 scenarios, 3 templates), vendor/template-disjoint `dev` & `golden_eval` splits, automated leakage/checksum/validation quality gate. | Verified: `ruff check` passed; `test_datasets.py` 3/3 passed (2.23s); `generate_synthetic_ap.py` quality check `True` (16 dev + 16 golden samples, zero leakage, multi-page PDF >= 2 pages). |
| **M5** | AI Extraction | **Complete** | Provider-independent `ExtractionAdapter`, `RuleBaselineExtractor` (bbox evidence), `CloudVLMImportAdapter`, Kaggle/Colab checkpoint template, Alembic `0002_extraction_tables`, `POST /extract` & `GET /extracted`, `scripts/evaluate_extraction.py`. | Verified: `ruff check` passed; M5 tests 5/5 passed (4.20s); `0001 ↔ 0002` roundtrip verified; **synthetic** baseline eval `100%` on clean generated PDFs (caveat: real-world scanned benchmarks pending cloud VLM trials). |
| **M6** | Financial Intelligence | **Complete** | `EN16931-v1` optional profile, multi-signal duplicate detector (`auto_reject=False`), explainable 2W/3W ERP matcher (multi-GRN partial delivery, price/qty/missing PO/GRN/supplier/currency checks), vendor/bank-change guard, rule-based risk engine, Alembic `0003_intelligence_tables`, `POST /api/v1/intelligence/analyze`. | Verified: `ruff check` passed; M6 tests 4/4 passed; `0002 ↔ 0003` roundtrip verified; `evaluate_financial_intelligence.py` **16/16 dev & 16/16 golden_eval** scenarios matched (with advisory `TAX_003` noted on doc-level discount/freight). |
| **M7** | RAG Intelligence | **Complete** | Structure-aware chunker, Okapi BM25 + zero-download `HashingDenseEmbedder` (lazy optional `SentenceTransformers`), RRF hybrid retrieval, pre-retrieval tenant/ACL/supplier/version filter, prompt-injection guard, `RAG_DESIGN.md`, Alembic `0004_rag_tables`, `POST /api/v1/rag/query`. | Verified: `ruff check` passed; `test_rag.py` 5/5 passed (2.94s); `0003 ↔ 0004` roundtrip verified; active-version-only, tenant/supplier isolation, missing-evidence abstention, and prompt-injection tests green. |
| **M8** | Human Review | **Complete** | `ReviewWorkflowService` (queue, audited field overrides, sensitive bank-field role check, dual-control approval, SHA-256 snapshot hash), Alembic `0005_review_tables` (**all 23 initial tables complete**), on-demand page PNG renderer, lightweight React + TypeScript reviewer console (`frontend/`) with bounding-box highlight overlays. | Verified: `ruff check` passed; `test_review_api.py` 2/2 passed (4.27s); `0004 ↔ 0005` roundtrip verified; `tsc -b && vite build` succeeded in 932 ms (72.32 kB gzip JS). |
| **M9** | ERP & Security Integration | **Complete** | `security/` (`scrypt`, HS256 JWT, RBAC, redaction), `/api/v1/auth/*`, `REQUIRE_AUTH` guard, auto-wired DB `FinancialIntelligencePipeline` after `/extract` (**P0 fixed**), `integrations/mock_erp/` idempotent posting + failure sim + retry, `scripts/seed_demo_erp.py`. | Verified: `test_security_and_erp_api.py` green (`401`/`403`/`404`/`409` + `HDR_004` + idempotent replay); live PG seeded (`6` vendors, `13` POs, `13` GRNs, `2` users). |
| **M10** | Evaluation & Final Release | **Complete** | 16-file `docs/audit/` suite, `SECURITY.md`, `MODEL_CARD.md`, `API_SPECIFICATION.md`, `TESTING_STRATEGY.md`, `EVALUATION_REPORT.md`, `CHANGELOG.md`, CORS middleware, `.github/workflows/ci.yml`, upgraded React console (Login, KPI strip, Checks tab, Mock ERP button). | Verified: `ruff check` passed; **`pytest` 71/71 passed (93% coverage)**; `npm run build` passed (`1.44s`, `73.48 kB` gzip). |

---

## Detailed Scope: Milestone 1 (Immediate Next Step)

Only lightweight, pure-Python + Pydantic dependencies are installed in Milestone 1:
- **Runtime:** `pydantic>=2.7,<3`, `pydantic-settings>=2.2,<3`, `pyyaml>=6.0,<7`
- **Dev/Test:** `pytest>=8.0,<9`, `pytest-cov>=5.0,<6`, `ruff>=0.6,<1`

No FastAPI, SQLAlchemy, Docling, PyTorch, Transformers, FAISS, or dataset downloads yet. Those enter strictly at M2+.

### Planned M1 Files
- `pyproject.toml`
- `configs/base.yaml`
- `configs/local.yaml`
- `src/invoice_intel/__init__.py`
- `src/invoice_intel/core/config.py`
- `src/invoice_intel/core/exceptions.py`
- `src/invoice_intel/core/schemas/__init__.py`
- `src/invoice_intel/core/schemas/evidence.py`
- `src/invoice_intel/core/schemas/invoice.py`
- `src/invoice_intel/core/schemas/validation.py`
- `src/invoice_intel/validation/__init__.py`
- `src/invoice_intel/validation/profiles.py`
- `src/invoice_intel/validation/engine.py`
- `tests/unit/test_invoice_schema.py`
- `tests/unit/test_evidence_schema.py`
- `tests/unit/test_financial_validation.py`

---

## Resource & Risk Controls

| Risk | Likelihood | Mitigation |
| --- | --- | --- |
| Local OOM on 8 GB RAM (only ~788 MB free during inspection) | High | Never run Docker, heavy notebooks, Docling, and DB stress tools together; keep local concurrency = 1; offload VLMs to Kaggle/Colab Free. |
| Python version mismatch (`python` = Anaconda 3.13.9, `py` = 3.14) | High | Always invoke `py -3.12` (or `C:\Users\Subha\AppData\Local\Programs\Python\Python312\python.exe`) to build `.venv`. |
| `C:` disk space growth (64.31 GB free) | Medium | Keep datasets, FAISS indices, and caches under `D:\` (206.30 GB free) via `.env` config starting M4. |
| Cloud notebook disconnect | High | Save experiment manifests, raw JSON predictions, and checkpoints to Drive/GitHub artifact releases per batch. |
| Scope creep into premature ML/UI | Medium | Enforce milestone gates strictly; keep core accounting/matching deterministic and tested first. |

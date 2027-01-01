# 01 — Project Structure Audit

## Verified Active Layout
- `src/invoice_intel/`:
  - `core/`: `config.py`, `exceptions.py`, `schemas/{evidence,invoice,intake,validation}.py`
  - `validation/`: `profiles.py`, `engine.py`
  - `repositories/`: `db.py`, `models.py`, `invoice_repo.py`
  - `services/`: `file_validation.py`, `storage.py`, `intake.py`
  - `document_processing/`: `base.py`, `factory.py`, `hashing.py`, `layout.py`, `pypdfium2_processor.py`, `docling_processor.py`, `schemas.py`, `service.py`
  - `datasets/`: `schemas.py`, `generator.py`, `quality.py`
  - `extraction/`: `base.py`, `factory.py`, `rule_baseline.py`, `vlm_adapter.py`, `evaluator.py`, `service.py`
  - `matching/`: `duplicates.py`, `erp_matcher.py`
  - `risk/`: `vendor_check.py`, `engine.py`
  - `rag/`: `chunker.py`, `bm25.py`, `embeddings.py`, `security.py`, `retriever.py`
  - `workflows/`: `review.py`
  - `api/`: `deps.py`, `main.py`
- `alembic/versions/`: `0001_initial_intake`, `0002_extraction_tables`, `0003_intelligence_tables`, `0004_rag_tables`, `0005_review_tables`
- `configs/`: `base.yaml`, `local.yaml`, `cloud_experiments.yaml`
- `scripts/`: `download_datasets.py`, `generate_synthetic_ap.py`, `evaluate_extraction.py`, `evaluate_financial_intelligence.py`
- `notebooks/kaggle/`: `README.md`, `vlm_extraction_template.py`
- `frontend/`: React 19 + TypeScript + Vite (`src/App.tsx`, `src/types.ts`, `src/styles.css`, `src/main.tsx`)
- `tests/`: 9 unit modules + 4 API modules (**69 tests**)

## Missing Directories (Baseline)
- `src/invoice_intel/integrations/` (Mock ERP — scheduled M9)
- `src/invoice_intel/security/` (Auth/JWT/RBAC/redaction — scheduled M9)
- `.github/workflows/` (CI automation — scheduled M10)
- Git commits: `0` commits present on `master`.

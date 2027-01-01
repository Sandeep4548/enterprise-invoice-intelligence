# Testing Strategy — Enterprise Invoice Intelligence

| Layer | Suite Path | Coverage Scope |
| --- | --- | --- |
| Unit — Config & Schemas | `tests/unit/test_{config,evidence_schema,invoice_schema}.py` | YAML/env layering, `Decimal`-only parsing, `EvidenceRef` invariants |
| Unit — Financial Math | `tests/unit/test_financial_validation.py` | Totals, GST splits, RCM, discounts, freight, rounding, credit notes, dates, EN 16931 |
| Unit — Security & Files | `tests/unit/test_{file_validation,storage}.py` | Magic bytes, traversal blocking, atomic writes, sanitization |
| Unit — Doc & Extraction | `tests/unit/test_{document_processing,extraction}.py` | Multi-page PDFs, bboxes, tables, `dHash`, Docling guard, VLM JSON strict import |
| Unit — Datasets | `tests/unit/test_datasets.py` | Reproducibility, vendor/template-disjoint splits, leakage detection |
| Unit — Intelligence & RAG | `tests/unit/test_{financial_intelligence,rag}.py` | 16 scenarios on both splits, `auto_reject=False`, ACL/version/injection RAG tests |
| API & Migrations | `tests/api/test_{intake,processing,extraction,review,security_and_erp}_api.py` | Full HTTP pipeline, Alembic `0001..0005`, dual control, `401`/`403`/`404`/`409`, Mock ERP idempotency & retry, P0 `HDR_004` auto-detection |

Run locally:
```powershell
.\.venv\Scripts\python.exe -m ruff check src tests scripts alembic notebooks
.\.venv\Scripts\python.exe -m pytest -v --cov=invoice_intel --cov-report=term-missing
npm --prefix frontend run build
```

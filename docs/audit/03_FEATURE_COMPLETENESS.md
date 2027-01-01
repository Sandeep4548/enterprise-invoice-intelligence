# 03 — Feature Completeness Matrix (10 Milestones)

| Feature | Expected | Actual | Evidence | Status |
| --- | --- | --- | --- | --- |
| PDF / Image upload | Validated & stored | Working live on PG 18.4 + UUID disk storage | `test_intake_api` (8/8), 3 live rows | **PASS** |
| Magic-byte & traversal security | Spoofed files rejected | Rejects `415`/`413`/`400` + `nosniff` | `test_file_validation`, `test_storage` | **PASS** |
| Digital PDF parsing & tables | Multi-page text + bboxes | Working (`239 ms`, `66.45 MB` peak) | `test_document_processing`, live `invoice_pages` | **PASS** |
| Scanned PDF / Image OCR | OCR fallback | Warns OCR required; no engine installed | `pypdfium2_processor.py` | **PARTIAL** |
| Docling integration | Optional benchmark | Lazy availability check only | `docling_processor.py` | **PARTIAL** |
| Synthetic AP dataset | 12+ scenarios, disjoint | 16 scenarios × 2 disjoint splits (`352.2 KB`) | `test_datasets` (3/3), `quality.py` | **PASS** |
| Public datasets (FATURA/CORD/DocILE/SROIE) | Verified & evaluated | Manifest + dry-run CLI only | `DATASET_MANIFEST.md` | **PARTIAL** |
| Rule-based extraction | Header/lines/evidence | Works live (56 fields in PG) | `m5_rule_baseline_eval.json` | **PASS** |
| Cloud VLM extraction | Real eval comparison | Adapter + template skeleton only | `vlm_adapter.py`, `vlm_extraction_template.py` | **PARTIAL** |
| GST / EN 16931 validation | `Decimal`-only rules | All unit tests green; not auto-wired on `/extract` | `test_financial_validation` (11/11) | **PARTIAL** |
| Duplicate detection | SHA/norm/dHash/amount | Verified pure module; not auto-wired to DB | `test_financial_intelligence` | **PARTIAL** |
| PO / GRN 2W & 3W matching | Multi-GRN + variance | Verified 16/16; ERP tables empty in live PG | `evaluate_financial_intelligence.py` | **PARTIAL** |
| Hybrid RAG | Pre-filtered + safe | Stateless API + hash embedder; no persisted DB corpus | `test_rag` (5/5) | **PARTIAL** |
| Human review & dual control | Audited + 2-person guard | Working live on PG + React bbox viewer | `test_review_api` (4/4), live DB | **PASS** |
| Auth / JWT / RBAC | Backend enforced | Missing at baseline (`users=0`) | Audit inspection | **NOT IMPLEMENTED** |
| Mock ERP posting | Idempotent + retry | Missing at baseline | Audit inspection | **NOT IMPLEMENTED** |
| MLflow / Drift monitoring | Tracked experiments | Missing at baseline | Audit inspection | **NOT IMPLEMENTED** |

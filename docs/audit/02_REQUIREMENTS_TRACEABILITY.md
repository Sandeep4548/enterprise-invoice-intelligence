# 02 — Requirements Traceability Matrix

Mapped from `docs/requirements/REQUIREMENTS.md` (`BP-A`..`BP-F`, `FR-001`..`FR-033`) to actual verified implementation.

| Req ID | Summary | Implementation | Status |
| --- | --- | --- | --- |
| FR-001..005 | Intake upload, magic bytes, size limit, SHA-256, safe storage, status | `services/{file_validation,storage,intake}.py`, `api/main.py` | **PASS** |
| FR-006..009 | `pypdfium2` render, bboxes, tables, multi-page, 1 worker | `document_processing/` | **PARTIAL** (no real OCR engine for scans/images) |
| FR-010..012 | Pydantic v2 `Decimal`, `IN-GST-v1`, optional `EN16931-v1` | `core/schemas/invoice.py`, `validation/profiles.py` | **PASS** |
| FR-013..016 | Provider-independent adapter, `EvidenceRef` bbox, model version | `extraction/`, `core/schemas/evidence.py`, `model_versions` | **PARTIAL** (no executed VLM run yet) |
| FR-017 | Deterministic accounting/tax/rounding/credit-note/RCM validation | `validation/engine.py` | **PASS** (pure module; DB auto-wire pending) |
| FR-018..020 | Multi-signal duplicate detection, `auto_reject=False` | `matching/duplicates.py` | **PASS** (pure module; DB auto-wire pending) |
| FR-021..023 | 2W/3W PO/GRN matching, partial/multi GRN, variance explanations | `matching/erp_matcher.py` | **PASS** (pure module; DB auto-wire pending) |
| FR-024..029 | Pre-filtered hybrid RAG, citations, abstention, injection guard | `rag/` | **PARTIAL** (stateless API; no persisted corpus) |
| FR-030 | Transparent rule-based risk engine | `risk/engine.py`, `risk/vendor_check.py` | **PASS** (pure module; DB auto-wire pending) |
| FR-031..032 | Human review UI, field edits, dual-control bank-change guard | `workflows/review.py`, `frontend/` | **PARTIAL** (~5/15 views; no JWT auth) |
| FR-033 | Idempotent simulated ERP posting | *Missing at baseline* | **NOT IMPLEMENTED** |

# 08 — RAG & Risk Intelligence Audit

## RAG (`src/invoice_intel/rag/`)
- **Strengths verified by `tests/unit/test_rag.py` (5/5):**
  - Structure-aware chunking preserving `page_number`, `section_heading`, `version`, `status`, `supplier_id`, `access_scope`.
  - Pre-retrieval ACL filtering: `organization_id`, `allowed_scopes`, `ACTIVE` status only, and strict supplier contract scoping.
  - Okapi BM25 + `HashingDenseEmbedder(dim=256)` fused with Reciprocal Rank Fusion (`k=60`).
  - Missing-evidence abstention (`has_sufficient_evidence=False`).
  - Prompt-injection detection & `<untrusted_source>` delimiter sandboxing.
- **Gaps (Baseline):**
  - `/api/v1/rag/query` is stateless (caller passes docs in request body); `contracts`, `policy_documents`, `document_embeddings` have `0` rows live.
  - No real `SentenceTransformers` / `FAISS` index evaluated yet.
  - No Retrieval `Recall@k` / `MRR` / `nDCG` benchmark dataset yet.

## Risk Engine (`src/invoice_intel/risk/`)
- **Strengths verified:** Transparent additive `rule_points` (`0–100`, explicitly documented as *not* calibrated probability); maps findings to `LOW`/`MEDIUM`/`HIGH`/`CRITICAL`; sets `requires_dual_approval=True` for `BANK_ACCOUNT_CHANGED` and `SUPPLIER_MISMATCH`; never auto-rejects on approximate duplicate similarity.
- **Gap (Baseline):** Not automatically invoked after `POST /api/v1/invoices/{id}/extract` in the live pipeline.

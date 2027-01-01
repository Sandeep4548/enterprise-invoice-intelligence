# RAG Intelligence Design — Enterprise Invoice Intelligence

**Document ID:** `RAG-001`  
**Version:** `0.1.0` (Milestone 7)

## 1. Strict Allowed vs Prohibited Scope

- **Allowed:** Procurement contracts, AP policies, tax guidance, payment terms, exception-resolution SOPs, approved historical resolutions.
- **Explicitly Prohibited:** OCR, financial arithmetic verification, exact duplicate checks, SQL PO/GRN matching, and final payment approval.

## 2. Pipeline & Pre-Retrieval Access Control

1. **Structure-aware chunking** (`chunker.py`): splits on headings, `--- PAGE N ---` markers, and paragraphs; attaches `organization_id`, `access_scope`, `supplier_id`, `version`, `status`, `page_number`, `section_heading`.
2. **Pre-retrieval ACL filter** (`retriever.py`): filters **before** scoring by:
   - `organization_id` (zero cross-tenant leakage)
   - `access_scope` (RBAC-aligned visibility)
   - `status == "ACTIVE"` (excludes superseded policy versions by default)
   - `supplier_id` (global policies `supplier_id=None` + matching supplier contract only)
3. **Hybrid ranking:** Okapi BM25 + L2-normalized dense cosine similarity fused via **Reciprocal Rank Fusion (RRF)** (`k=60`).
4. **Local vs Cloud embeddings:** Default local `HashingDenseEmbedder(dim=256)` needs **0 MB downloads** on 8 GB RAM; optional lazy `SentenceTransformersEmbedder` (`all-MiniLM-L6-v2`) plugs in cleanly on Kaggle/Colab Free or opt-in local installs.
5. **Abstention gate:** If no active accessible passage meets minimum relevance, returns `has_sufficient_evidence=False` with zero fabricated claims.
6. **Prompt-injection defense:** `detect_prompt_injection()` flags override patterns and `build_grounded_prompt()` wraps every retrieved passage in `<untrusted_source>` data tags.

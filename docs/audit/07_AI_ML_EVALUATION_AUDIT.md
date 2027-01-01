# 07 — AI/ML & Evaluation Audit

## Actual Active Components vs Experimental Stubs

| Stage | Actual Implementation | Runs Where | Model Type | Real-World Eval? |
| --- | --- | --- | --- | --- |
| PDF Layout & Text | `PyPDFium2Processor` + `layout.py` | Local CPU | Deterministic geometry | Synthetic PDFs only |
| OCR (scanned/images) | *None installed* | — | Missing (warns user) | No |
| Structured Extraction | `RuleBaselineExtractor` | Local CPU | Regex + table clustering | Synthetic clean PDFs (`100%` on `n=16+16`) |
| VLM Extraction | `CloudVLMImportAdapter` + template | Kaggle/Colab Free | Skeleton only (NOT executed) | No |
| Financial Validation | `validation/engine.py` | Local CPU | Deterministic `Decimal` rules | Synthetic matrix (`16/16`) |
| Duplicate Detection | `matching/duplicates.py` | Local CPU | SHA-256 + norm + `dHash` | Unit + matrix tests |
| Embeddings / RAG | `HashingDenseEmbedder(dim=256)` + BM25 | Local CPU | Deterministic hash + Okapi BM25 | Unit tests only (`SentenceTransformers` lazy stub) |
| Risk Scoring | `risk/engine.py` | Local CPU | Additive rule points (`0-100`, uncalibrated) | Synthetic matrix (`16/16`) |
| MLflow / Drift Monitoring | *Not implemented* | — | Missing | No |

## Honest Caveat
The `100.00%` metric in `docs/evaluation/m5_rule_baseline_eval.json` reflects **clean digitally rendered synthetic PDFs** across 3 templates (`classic_corporate`, `modern_sidebar`, `compact_ledger`). It MUST NOT be presented as real-world scanned invoice accuracy.

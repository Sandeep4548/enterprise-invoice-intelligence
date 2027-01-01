# Model Card — Enterprise Invoice Intelligence

**Version:** `1.0.0` (Milestone 10)

## Active Local Components
1. **`pypdfium2_baseline`** (`document_processing/pypdfium2_processor.py`) — deterministic PDF rendering, embedded-text bounding-box extraction, geometry table clustering, Pillow `dHash`. Runs on CPU (`239 ms` / `66.45 MB` peak RSS on 2-page PDF). **Limitation:** no OCR engine for scanned images.
2. **`rule_baseline:1.0.0`** (`extraction/rule_baseline.py`) — deterministic regex + table extractor preserving field-level `EvidenceRef`. License: internal deterministic code. **Limitation:** evaluated only on clean synthetic PDFs; requires cloud VLM/OCR comparison on real scanned benchmarks (`FATURA`, `CORD-v2`, `DocILE`, `SROIE`).
3. **`local-hashing-256` + Okapi BM25** (`rag/`) — zero-download hybrid retriever with RRF and pre-retrieval ACL filters. **Limitation:** lexical/n-gram hashing embedder (lazy `SentenceTransformers` ready for cloud semantic benchmarks).
4. **Risk Rule Engine** (`risk/engine.py`) — transparent additive `rule_points` (`0–100`). **Explicitly NOT a calibrated probability of fraud.**

## Deferred / Cloud-Notebook Components (INR 0 Budget)
- **`CloudVLMImportAdapter`**: validates JSON predictions exported from Kaggle/Colab Free GPU notebooks against `CanonicalInvoice` (`Decimal`-only). No 8B+ models run locally.
- **`DoclingDocumentProcessor`**: lazy opt-in adapter (not installed by default on 8 GB RAM).

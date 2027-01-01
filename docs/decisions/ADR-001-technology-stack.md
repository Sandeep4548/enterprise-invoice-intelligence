# ADR-001: Core Technology Stack & Hardware-Constrained Architecture

- **Status:** Proposed (Milestone 0)
- **Date:** 2027-01-01
- **Decision Makers:** Project Owner / Engineering Lead

---

## 1. Context

We are building **Enterprise Invoice Intelligence**, a production-oriented Accounts Payable Intelligence platform with:
- Zero monthly cloud/API budget (**INR 0**).
- Local development machine **`VINCENZO`**:
  - Windows 11 Home Single Language (64-bit, `10.0.26300`)
  - Intel Core i3-1115G4 (2 cores / 4 threads)
  - 7.75 GiB usable RAM (~788 MB free during baseline inspection)
  - Intel UHD integrated graphics (no NVIDIA/CUDA GPU)
  - `C:` 64.31 GB free; `D:` 206.30 GB free
  - Python 3.12.10 installed explicitly (alongside Anaconda 3.13.9 on PATH and Python 3.14 as default `py` launcher)
  - PostgreSQL 18.4 already installed and running on `127.0.0.1:5432`
  - Git 2.54.0 installed

The stack must prioritize financial correctness, auditability, maintainability, and low local memory consumption while preserving a clean path to cloud notebook AI/ML experiments (Kaggle/Colab Free).

---

## 2. Decisions

| Layer | Choice | Rationale | Alternatives Considered |
| --- | --- | --- | --- |
| **Runtime** | Python **3.12.10** inside project `.venv` (invoked via `py -3.12`) | Broadest wheel compatibility for document/AI libs (`pypdfium2`, `pydantic`, `docling`, `faiss-cpu`, `scikit-learn`); avoids Python 3.14 wheel gaps and Anaconda global env pollution. | System Anaconda 3.13.9 (risk of dependency bloat/conflicts); Python 3.14 (immature ML ecosystem wheels). |
| **Architecture** | Modular Monolith (`src/invoice_intel/`) | Clean package boundaries across 12 services without Docker/K8s/RPC RAM overhead. | Microservices with Docker Compose (unsuitable for 8 GB RAM). |
| **Canonical Contracts & Config** | **Pydantic v2** + `pydantic-settings` + `Decimal` | Fast strict validation, JSON schema export for LLM structured outputs, native `Decimal` support for accounting precision. | Dataclasses + manual validators (boilerplate); `float` (unacceptable rounding errors). |
| **Backend API (M2+)** | **FastAPI** + Uvicorn (1 worker locally) | Async upload handling, OpenAPI spec generation, native Pydantic v2 integration, low RAM footprint. | Django (heavier defaults); Flask (manual validation/OpenAPI). |
| **Database** | Existing local **PostgreSQL 18.4** + SQLAlchemy 2.x + Alembic | Already running locally (no container overhead), strong ACID transactions, `NUMERIC(18,4)`, JSONB for evidence/signals, composite tenant indexes. | SQLite (weak concurrency/type fidelity for financial apps); Docker Postgres (wasted RAM). |
| **Document Processing (M3+)** | **pypdfium2** + lazy **Docling** (optional PaddleOCR after profiling) | Lightweight PDF rendering with CPU efficiency; Docling deferred until memory benchmarked on `VINCENZO`. | Mandatory multi-engine OCR (excessive RAM & latency). |
| **AI Extraction (M5+)** | Provider-independent `ExtractionAdapter` + rule baseline + Kaggle/Colab Free VLMs | Zero vendor lock-in; never loads 8B+ VLMs locally. | Local Qwen3-VL 8B (impossible on 8 GB RAM / no CUDA); mandatory paid LLM API (violates INR 0 budget). |
| **RAG Stack (M7+)** | BM25 + **FAISS CPU** + Sentence Transformers (lazy, small model or cloud-computed) | Zero external vector DB service needed; hybrid keyword + semantic retrieval excels on contract numbers, GST clauses, and policy codes. | External Qdrant/Milvus/Weaviate container (extra RAM overhead). |
| **Frontend (M8)** | **React + TypeScript** (lightweight UI library) | Industry standard for document/evidence review UIs with strong type safety for financial schemas. | Streamlit (poor precision for bbox evidence highlighting & enterprise workflows). |
| **Testing & Quality** | **pytest**, **pytest-cov**, **Ruff** | Fast, minimal footprint, modern single-tool lint + formatting. | Heavy multi-tool stacks (flake8 + black + isort + pylint). |
| **Storage (M2+)** | Tenant-isolated local filesystem (configurable via `.env`, e.g., `D:\` for large datasets) | Zero background daemon RAM usage; abstract storage interface allows optional MinIO later. | Always-on MinIO container (unnecessary overhead now). |

---

## 3. Consequences

### Positive
- Milestone 1 starts with **6 tiny packages** (`pydantic`, `pydantic-settings`, `pyyaml`, `pytest`, `pytest-cov`, `ruff`).
- Zero Docker containers required during core development.
- Existing PostgreSQL 18.4 service is reused cleanly.
- Clear separation allows offloading VLM/embedding experiments to Kaggle/Colab Free while keeping deterministic code locally tested.

### Trade-offs & Mitigations
- **Single-worker local execution:** Heavy document processing runs sequentially locally; async job abstraction allows scaling workers later.
- **No live GPU inference locally:** Local extraction relies on rule-based/text baselines or cached notebook outputs; provider-independent adapters decouple local dev from cloud GPUs.
- **Developer must manage `py -3.12`:** Documented explicitly in `README.md` so `.venv` is never accidentally created with 3.13 or 3.14.

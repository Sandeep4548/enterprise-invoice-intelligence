# Enterprise Invoice Intelligence

AI-powered **Accounts Payable (AP) Intelligence and Automation Platform** — built with an India-first invoice profile (`IN-GST-v1`), an extensible international canonical data model (EN 16931-compatible optional fields), deterministic financial verification, explainable 2-way/3-way ERP reconciliation, access-filtered RAG, human approval workflows, and a **simulated ERP**.

> **Status:** Milestone 0 (Requirements & Architecture) drafted for review.  
> **Note:** This platform integrates with a **mock ERP only** and never executes real supplier payments.

---

## Core Lifecycle

```text
Supplier invoice upload
  → document processing (pypdfium2 / optional Docling)
  → structured AI extraction (provider-independent adapter)
  → field-level evidence preservation
  → deterministic financial verification (Decimal arithmetic)
  → duplicate detection (hash + normalized + perceptual)
  → PO/GRN reconciliation (2-way / 3-way)
  → contract & policy retrieval (access-filtered hybrid RAG)
  → transparent risk assessment
  → human review & approval (dual control for sensitive changes)
  → idempotent simulated ERP posting
  → immutable audit & evaluation
```

---

## Documentation Index

- [Requirements](docs/requirements/REQUIREMENTS.md)
- [System Architecture](docs/architecture/ARCHITECTURE.md)
- [Project Plan & Milestones](docs/architecture/PROJECT_PLAN.md)
- [Initial Database Design (23 tables)](docs/architecture/INITIAL_DATABASE_DESIGN.md)
- [ADR-001: Technology Stack](docs/decisions/ADR-001-technology-stack.md)

---

## Development Machine Constraints

Designed to run cleanly on **8 GB RAM / Intel i3-1115G4 (no NVIDIA GPU) / Windows 11** with an **INR 0/month cloud budget**:
- **Do NOT** install 8B+ vision-language models locally (e.g., Qwen3-VL 8B).
- **Do NOT** run unnecessary Docker containers locally.
- Heavy OCR/VLM/embedding experiments run on **Kaggle Notebooks** or **Google Colab Free** with checkpointed outputs.
- Existing local **PostgreSQL 18.4** is reused starting in Milestone 2.
- Optional large datasets/caches can live on `D:\` (more free disk space than `C:\`) via `.env` settings.

---

## Local Setup (Python 3.12 Explicit)

> On this machine, `python` points to Anaconda **3.13.9** and `py` defaults to **3.14**. Always create the virtual environment explicitly with **Python 3.12**.

```powershell
# 1. Create virtual environment with Python 3.12
py -3.12 -m venv .venv

# 2. Activate virtual environment
.\.venv\Scripts\Activate.ps1

# 3. Verify Python version inside venv (must be 3.12.x)
python --version

# 4. Install Milestone 1 lightweight dependencies only (after pyproject.toml is created)
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"

# 5. Copy environment template
Copy-Item .env.example .env

# 6. Run tests and linter
pytest
ruff check .
```

### Low-RAM / Out-of-Memory Troubleshooting
- Close unused browser tabs or heavy desktop apps before running Docling or large pytest/data batches.
- Keep `MAX_CONCURRENT_WORKERS=1` in `.env`.
- Run database checks, parsing, and notebook experiments one at a time.
- If a document fails parsing due to memory pressure, switch `DOC_PROCESSOR_BACKEND=pypdfium2_baseline` or process the batch in Kaggle/Colab Free and import the JSON checkpoint.

---

## Security & Financial Safety Defaults

- Never commit `.env`, credentials, raw supplier invoices, or bank details.
- Never use floating-point numbers (`float`) for accounting amounts.
- Treat invoice text and retrieved policy documents as **untrusted data**.
- Never auto-reject solely on approximate similarity scores.
- Never claim unverified accuracy or Straight-Through Processing (STP) percentages.

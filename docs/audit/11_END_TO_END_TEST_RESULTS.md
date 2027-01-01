# 11 — End-to-End Test Results (Baseline Verification)

## Automated Suite Run (`2027-01-01`)
- **Ruff:** `.\.venv\Scripts\python.exe -m ruff check src tests scripts alembic notebooks` → **`All checks passed!`**
- **Pytest:** `.\.venv\Scripts\python.exe -m pytest -v --cov=invoice_intel --cov-report=term-missing` → **`69 passed, 1 warning in 26.24s`**, **`93%` total coverage** (`3,794` statements, `252` missed).
  - Only warning: upstream Starlette deprecation notice (`httpx` vs `httpx2` in `TestClient`).

## Business Scenario Coverage (A–I)

| Scenario | Pure Unit / Matrix | Live DB End-to-End | Baseline Verdict |
| --- | --- | --- | --- |
| A — Clean invoice | PASS | Uploaded/extracted/approved live (`DEV-001`) | **PARTIAL** (no auto-match/ERP post yet) |
| B — Incorrect total (`+₹60,000`) | PASS (`HDR_004`) | **FAIL live:** `DEV-003` approved as `MEDIUM`! | **FAIL (`P0`)** |
| C — Duplicate invoice | PASS (SHA/norm/dHash) | Upload SHA idempotency works | **PARTIAL** (no DB `duplicate_candidates` persistence) |
| D — PO price mismatch | PASS (`PO_PRICE_VARIANCE`) | Not seeded/wired in PG | **PARTIAL** |
| E — GRN qty shortage | PASS (`GRN_QTY_SHORTAGE`) | Not seeded/wired in PG | **PARTIAL** |
| F — Bank-detail change | PASS (dual control) | Tested via API fixture (`test_review_api`) | **PASS (API test)** |
| G — Missing contract evidence | PASS (abstains) | Stateless API only | **PARTIAL** |
| H — Failed extraction/parse | PASS (`422` + `FAILED_PROCESSING`) | Verified via API test | **PASS** |
| I — Approved invoice → ERP post | *Not implemented* | *Not implemented* | **NOT IMPLEMENTED (`P1`)** |

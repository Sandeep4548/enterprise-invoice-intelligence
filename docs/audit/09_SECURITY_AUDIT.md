# 09 — Security & Financial Controls Audit (Baseline)

| Control | Baseline Status | Evidence / Risk |
| --- | --- | --- |
| Upload extension & magic-byte check | **PASS** | `file_validation.py`, rejects spoofed PDFs (`415`) |
| Path-traversal & atomic storage | **PASS** | `storage.py`, UUID paths, `is_relative_to(root)` |
| Download hardening headers | **PASS** | `X-Content-Type-Options: nosniff`, `Content-Disposition: attachment` |
| Secrets handling | **PASS** | `.env` git-ignored; `SecretStr` used in `AppSettings` |
| Masked bank details in canonical model | **PASS** | `PaymentDetails` omits plaintext account number |
| Prompt-injection isolation | **PASS** | `rag/security.py` flags & wraps untrusted passages |
| Dual-control approval & terminal lock | **PASS** | `workflows/review.py` + regression tests |
| **Authentication / JWT / Sessions** | **FAIL (`P0`)** | No login endpoint; `users=0` |
| **Backend-derived tenant & role** | **FAIL (`P0`)** | `X-Organization-Code`, `actor_label`, `actor_role` are caller-supplied |
| **Automatic math validation gate before approval** | **FAIL (`P0`)** | `DEV-003_incorrect_total.pdf` could be approved live without triggering `HDR_004` |
| **Idempotent Mock ERP posting** | **NOT IMPLEMENTED (`P1`)** | Missing `integrations/mock_erp/` |
| **Sensitive-field log redaction** | **NOT IMPLEMENTED (`P3`)** | Add redaction filter utility in M9 |
| **CORS allowlist** | **NOT IMPLEMENTED (`P3`)** | Dev Vite proxy hides CORS today |

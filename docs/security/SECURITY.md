# Security & Financial Controls — Enterprise Invoice Intelligence

**Version:** `1.0.0` (Milestone 9/10)

## Authentication & Authorization
- Passwords hashed with stdlib **`scrypt`** (`n=16384, r=8, p=1`, random 16-byte salt) and verified via `hmac.compare_digest`.
- Signed **HS256 JWT** bearer tokens issued by `POST /api/v1/auth/login` and `/register`.
- Set **`REQUIRE_AUTH=true`** and a strong random **`SECRET_KEY`** in production `.env`.
- Verified JWT strictly supplies `organization_id`, `email`, and `role` — preventing header/body spoofing of `X-Organization-Code`, `actor_label`, or `actor_role`.
- Dual-control approval enforced on `CRITICAL` risk and `BANK_ACCOUNT_CHANGED` cases; non-privileged roles blocked from editing `payment.*` fields or posting to Mock ERP.

## Data, Upload & AI Safety
- Magic-byte signature inspection (PDF, PNG, JPEG, TIFF, WebP), size cap (`max_bytes + 1` bounded read), filename sanitization, UUID storage paths, `X-Content-Type-Options: nosniff`, `Content-Disposition: attachment`.
- Sensitive keys redacted via `redact_sensitive_dict()`.
- All invoice text and retrieved RAG passages treated as **untrusted data** (`<untrusted_source>` delimiters + injection pattern scanner).
- No real bank payments executed; Mock ERP posting enforces approved-only transitions and unique `erp_posting_idempotency_key`.
- Database backup & restore (PostgreSQL 18):
  ```powershell
  & "C:\Program Files\PostgreSQL\18\bin\pg_dump.exe" -h 127.0.0.1 -U postgres -Fc invoice_intel > backup_invoice_intel.dump
  & "C:\Program Files\PostgreSQL\18\bin\pg_restore.exe" -h 127.0.0.1 -U postgres -d invoice_intel --clean backup_invoice_intel.dump
  ```
